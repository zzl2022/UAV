"""精简版的中文展示名称；内部标识与原始数据不作改写。"""
import re

ORGANIZATION = "中国人民公安大学信息网络安全学院"
TYPE_NAMES = {"radar": "雷达", "radio": "无线电侦测", "optical": "光电", "acoustic": "声学", "5g": "通信感知一体化", "electrostatic": "静电感知"}
CONDITIONS = {"nominal": "理想基线情况", "silent": "无人机无线电静默", "interference": "环境电磁干扰", "weather": "气象与噪声干扰"}
STATES = {"covered": "当前采样盲点已消除", "partial": "部分完成", "scheduled": "排班完成", "empty": "无待处理任务", "cancelled": "已取消", "infeasible": "无可行方案", "failed": "未完成", "not_run": "未运行", "not_evaluated": "未评估"}
MODELS = {"radar-02c": "02C 三坐标雷达", "radar-03d": "03D 三坐标雷达", "radio-tdoa": "TDOA-X1B", "radio-mini": "OA-X1Bmini", "radio-x1c": "X1C 侦测设备", "optical-nvt": "NVT-951 双光谱光电", "acoustic-cry": "CRY8500 声学相机"}


def scene_name(value):
    text = " ".join(str(value or "当前场景").split())
    text = re.sub(r'[（(][^()（）]*举办地[）)]', '', text)
    parts = re.split(r"——|—|·|[|/：:]", text)
    generic = {"复杂城市", "简单城市", "城市", "城区", "核心区域", "三维城市", "场景", "自定义场景", "仿真场景", "默认场景", "内置场景", "机场区域", "港口区域", "开阔区域", "自定义区域"}
    parts = [part.strip() for part in parts if part.strip() and part.strip() not in generic]
    if not parts:
        return "当前场景"
    if len(parts) == 1:
        return parts[0]
    head, tail = parts[0], "".join(parts[1:])
    # Do not invent an administrative suffix for a scene category or a campus.
    return tail if tail.startswith(head) else head + tail


def title(ctx):
    return scene_name(ctx["sceneName"]) + "区域反无装备优化部署方案"


def condition(value):
    if not value:
        return "未记录工况"
    return CONDITIONS.get(value, str(value) if not re.search(r"[A-Za-z]", str(value)) else "其他评估工况")


def state(value):
    return STATES.get(value, "未记录状态" if not value or re.search(r"[A-Za-z]", str(value)) else str(value))


def device_label(device, index):
    code = str(device.get("code") or "").strip()
    return code or f"第{index + 1}号{TYPE_NAMES.get(device.get('type'), '感知')}设备"


def model_label(device):
    if device.get("presetId") in MODELS:
        return MODELS[device["presetId"]]
    name = str(device.get("name") or "")
    if name and not re.search(r"[A-Za-z]", name):
        return name
    return TYPE_NAMES.get(device.get("type"), "感知") + "设备（自定义型号）"


def model_key(device):
    return device['type'], device.get('presetId') or device.get('name')


def model_aliases(devices):
    """不同自定义型号不得因移除英文代码而混为同一个中文名称。"""
    unique = {}
    for device in devices:
        unique.setdefault(model_key(device), model_label(device))
    counts = {name: list(unique.values()).count(name) for name in unique.values()}
    seen, result = {}, {}
    for key, name in unique.items():
        seen[name] = seen.get(name, 0) + 1
        result[key] = (name.replace('（自定义型号）', f'（自定义型号{seen[name]}）') if '（自定义型号）' in name else name+f'（型号{seen[name]}）') if counts[name]>1 else name
    return result
