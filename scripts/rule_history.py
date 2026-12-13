"""Summarize historical study records, counting each map once across sources."""


def summarize_maps(sources):
    groups = []
    maps = {}
    for source in sources:
        group = {}
        for row in source.get('perMapEvidence') or []:
            key = row.get('mapId')
            if not key:
                continue
            maps[key] = None
            group[key] = None if key in group else row
        groups.append(group)
    summary = {}
    for key in maps:
        rows = [group.get(key) or {} for group in groups]
        if any(r.get('eligible') is True and r.get('pass') is False for r in rows):
            result = 'disagree'
        elif any(r.get('eligible') is False for r in rows):
            result = 'excluded'
        elif all(r.get('eligible') is True and r.get('pass') is True for r in rows):
            result = 'support'
        else:
            result = 'unknown'
        summary[key] = result
    return summary
