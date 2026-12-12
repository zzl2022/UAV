"""精简版数据表的内容感知列宽与孤字行控制，不改文字、字号及页面宽度。"""
from functools import lru_cache
import math
import re
import unicodedata

from PIL import ImageFont

PT_PER_CM = 72 / 2.54
CELL_PADDING_PT = .24 * PT_PER_CM
SAFETY_PT = 2.5
STEP_CM = .05
_NUMERIC = re.compile(r'^[+−-]?\d+(?:[.:/]\d+)*(?:%)?$')
_MISSING = {'缺失', '未记录', '未评估', '—', '-', ''}
_CLOSING = '，。、：？！）】》”.,:!?%'
_OPENING = '（【《“('


@lru_cache(maxsize=2)
def _face(western):
    paths = (('C:/Windows/Fonts/times.ttf', '/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf') if western else
             ('C:/Windows/Fonts/simsun.ttc', '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
              '/usr/share/fonts/google-noto-cjk/NotoSerifCJK-Regular.ttc'))
    for path in paths:
        try:
            return ImageFont.truetype(path, 256)
        except OSError:
            pass
    return None


@lru_cache(maxsize=8192)
def text_width(text, size=10.5):
    text = str(text)
    total = 0.0
    for part in re.findall(r'[\x00-\xff]+|[^\x00-\xff]+', text):
        face = _face(ord(part[0]) < 256)
        total += (face.getlength(part) * size / 256 if face else
                  sum(size if unicodedata.east_asian_width(c) in 'FW' else size * .5 for c in part))
    # Word/LibreOffice add spacing at Chinese/Latin and Chinese/digit joins.
    # Include it in measurements rather than disabling existing typography.
    return total + sum(_boundary_gap(a, b, size) for a, b in zip(text, text[1:]))


def _boundary_gap(left, right, size):
    chinese_left = left.isalnum() and unicodedata.east_asian_width(left) in 'FW'
    chinese_right = right.isalnum() and unicodedata.east_asian_width(right) in 'FW'
    western_left = left.isascii() and left.isalnum()
    western_right = right.isascii() and right.isalnum()
    return size * .25 if (chinese_left and western_right) or (western_left and chinese_right) else 0.0


def capacity(width_cm):
    return max(1.0, width_cm * PT_PER_CM - CELL_PADDING_PT - SAFETY_PT)


def _meaningful(text):
    return sum(c.isalnum() for c in text)


@lru_cache(maxsize=8192)
def _tokens(text, size):
    atoms = re.findall(r'\d+(?:\.\d+)?%?|[A-Za-z]+|.', text)
    return tuple((atom, text_width(atom, size)) for atom in atoms)


def _greedy(text, room, size):
    lines, line, used = [], '', 0.0
    for atom, width in _tokens(text, size):
        # Only exceptionally long words/numbers need character-level wrapping.
        pieces = [(atom, width)] if width <= room else [(c, text_width(c, size)) for c in atom]
        for piece, width in pieces:
            gap = _boundary_gap(line[-1], piece[0], size) if line else 0.0
            if line and used + gap + width > room + 1e-6:
                lines.append(line)
                line, used = '', 0.0
                gap = 0.0
            line += piece
            used += gap + width
    return lines + ([line] if line else [])


def _orphan(lines):
    return len(lines) > 1 and _meaningful(lines[-1]) <= 2


def _balanced(text, room, size):
    lines = _greedy(text, room, size)
    if not _orphan(lines):
        return text
    atoms = list(_tokens(text, size))
    if any(width > room for _, width in atoms):
        atoms = [(c, text_width(c, size)) for c in text]
    widths, counts, gaps = [0.0], [0], []
    for index, (atom, width) in enumerate(atoms):
        gap = _boundary_gap(atoms[index-1][0][-1], atom[0], size) if index else 0.0
        gaps.append(gap)
        widths.append(widths[-1] + gap + width)
        counts.append(counts[-1] + _meaningful(atom))
    n, target = len(atoms), widths[-1] / len(lines)
    states = {0: (0.0, [])}
    for line_index in range(len(lines)):
        following = {}
        for start, (score, cuts) in states.items():
            for end in range(start + 1, n + 1):
                length = widths[end] - widths[start] - gaps[start]
                if length > room + 1e-6:
                    break
                if counts[end] - counts[start] < 3:
                    continue
                if atoms[start][0][0] in _CLOSING or atoms[end-1][0][-1] in _OPENING:
                    continue
                if n-end < len(lines)-line_index-1:
                    continue
                value = score + (length-target) ** 2
                if end not in following or value < following[end][0]:
                    following[end] = value, cuts + [end]
        states = following
    if n not in states:
        return text
    start, result = 0, []
    for end in states[n][1]:
        result.append(''.join(atom for atom, _ in atoms[start:end]))
        start = end
    return '\n'.join(result)


def _column_cost(values, width_cm, base_cm, numeric, size):
    room = capacity(width_cm)
    score = .002 * ((width_cm-base_cm) * PT_PER_CM) ** 2
    for index, text in enumerate(values):
        for piece in text.split('\n'):
            lines = _greedy(piece, room, size)
            if not lines:
                continue
            score += 14 * (len(lines)-1)
            score += 240 if _orphan(lines) else 0
            if numeric and index and _NUMERIC.fullmatch(piece) and len(lines)>1:
                score += 2000
            if len(lines)==1:
                slack = room-text_width(piece, size)
                score += max(0.0, 1-slack/(size*.6)) ** 2
    return score


def prepare_table(rows, widths, size=10.5, total_cm=17.2):
    """全表优化列宽，数字列保留完整数值的宽度，长文本列使用可用余量。"""
    data = [[str(cell) for cell in row] for row in rows]
    base = [width * total_cm / sum(widths) for width in widths]
    columns = [list(dict.fromkeys(row[i] for row in data)) for i in range(len(widths))]
    numeric, minimum, maximum = [], [], []
    needs_layout = False
    for index, values in enumerate(columns):
        body = [row[index] for row in data[1:]]
        is_numeric = bool(body) and any(_NUMERIC.fullmatch(s) for s in body) and all(_NUMERIC.fullmatch(s) or s in _MISSING for s in body)
        numeric.append(is_numeric)
        header_width = max((text_width(s, size) for s in data[0][index].split('\n')), default=0)
        short_width = max((text_width(s, size) for value in values for s in value.split('\n') if _meaningful(s)<=5),default=0)
        needed = max(short_width, min(header_width, 3*size))
        if is_numeric:
            needed = max(needed, max((text_width(s,size) for s in body), default=0))
        floor = max(1.2, (needed+CELL_PADDING_PT+SAFETY_PT)/PT_PER_CM)
        widest = max(text_width(s, size) for value in values for s in value.split('\n'))
        orphan = any(_orphan(_greedy(s,capacity(base[index]),size)) for value in values for s in value.split('\n'))
        tight = any(0 <= capacity(base[index])-text_width(s,size) < size*.6 for value in values for s in value.split('\n'))
        overflow = any(text_width(s,size) > capacity(base[index]) for value in values for s in value.split('\n'))
        needs_layout |= orphan or tight or overflow or base[index] < floor
        # Do not "solve" a short equipment-name orphan by narrowing its column.
        if orphan and widest < total_cm*PT_PER_CM*.4:
            floor = max(floor, base[index])
        minimum.append(floor)
        maximum.append(max(base[index],(widest+CELL_PADDING_PT+SAFETY_PT+size*.6)/PT_PER_CM))
    fitted = base
    if needs_layout:
        total = round(total_cm / STEP_CM)
        lows = [math.ceil(value/STEP_CM-1e-7) for value in minimum]
        if sum(lows)>total:
            lows = [math.ceil((3*size+CELL_PADDING_PT+SAFETY_PT)/PT_PER_CM/STEP_CM)]*len(widths)
        highs = [min(total-sum(lows)+lows[i], math.ceil(maximum[i]/STEP_CM)) for i in range(len(widths))]
        states = {0: (0.0, [])}
        for index, values in enumerate(columns):
            costs = {units:_column_cost(values,units*STEP_CM,base[index],numeric[index],size) for units in range(lows[index],highs[index]+1)}
            following = {}
            for used, (score, chosen) in states.items():
                for units, cost in costs.items():
                    end = used+units
                    if end+sum(lows[index+1:])>total:
                        break
                    value = score+cost
                    if end not in following or value<following[end][0]:
                        following[end] = value, chosen+[units*STEP_CM]
            states = following
        if total in states:
            fitted = states[total][1]
    formatted = []
    for row in data:
        formatted.append(['\n'.join(_balanced(piece,capacity(fitted[i]),size) for piece in text.split('\n')) for i,text in enumerate(row)])
    assert all(''.join(new.split('\n'))==''.join(old.split('\n')) for row,new_row in zip(data,formatted) for old,new in zip(row,new_row))
    return fitted, formatted
