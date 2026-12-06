"""感知参数与物理链路参数的字段元数据（标签/单位/来源）。

由 `src/sensors/presets.js` 的 `fieldsFor(type)` 与 `src/sensors/physics.js` 的
`PHYSICS_FIELDS[type]` 导出，供后端生成《附录B 设备参数快照》时复用同一套中文口径。
重新生成方式（仓库根目录）：

```bash
node -e "const p='file:///.../src/sensors/'; (async()=>{const a=await import(p+'presets.js'),b=await import(p+'physics.js');
  ... 写 _tmp/param_fields.json，再用本文件的生成脚本转写成 Python 常量 })()"
```
"""

PERCEPTION_FIELDS = {
    "radar": {
        "maxRange": {"label": "标称距离上限", "unit": "m", "source": "假设"},
        "minRange": {"label": "近距盲区", "unit": "m", "source": "假设"},
        "heading": {"label": "方位指向（北为 0°）", "unit": "°", "source": "假设"},
        "pitch": {"label": "俯仰指向", "unit": "°", "source": "假设"},
        "azimuthFov": {"label": "方位覆盖角", "unit": "°", "source": "假设"},
        "elevationMin": {"label": "相对最低俯仰", "unit": "°", "source": "假设"},
        "elevationMax": {"label": "相对最高俯仰", "unit": "°", "source": "假设"},
        "thresholdDb": {"label": "判定所需信噪比", "unit": "dB", "source": "假设"},
        "capacity": {"label": "模型并发容量", "unit": "个", "source": "假设"},
        "updateSeconds": {"label": "更新周期", "unit": "s", "source": "假设"},
        "referenceSnrDb": {"label": "标称距离参考信噪比", "unit": "dB", "source": "假设"},
        "frequencyGHz": {"label": "工作频率", "unit": "GHz", "source": "假设"},
        "referenceRcs": {"label": "标称距离参考 RCS", "unit": "m²", "source": "假设"},
        "rainCoefficient": {"label": "雨衰系数 k", "unit": "dB/km", "source": "假设"},
        "rainExponent": {"label": "雨衰指数 α", "unit": "", "source": "假设"},
        "reflection": {"label": "地面反射幅度系数", "unit": "", "source": "假设"},
        "clutterDb": {"label": "城市杂波附加损耗", "unit": "dB", "source": "假设"},
        "rangeAccuracy": {"label": "参考距离误差", "unit": "m", "source": "假设"},
        "azimuthAccuracy": {"label": "参考方位误差", "unit": "°", "source": "假设"},
        "elevationAccuracy": {"label": "参考俯仰误差", "unit": "°", "source": "假设"},
    },
    "radio": {
        "maxRange": {"label": "标称距离上限", "unit": "m", "source": "假设"},
        "minRange": {"label": "近距盲区", "unit": "m", "source": "假设"},
        "heading": {"label": "方位指向（北为 0°）", "unit": "°", "source": "假设"},
        "pitch": {"label": "俯仰指向", "unit": "°", "source": "假设"},
        "azimuthFov": {"label": "方位覆盖角", "unit": "°", "source": "假设"},
        "elevationMin": {"label": "相对最低俯仰", "unit": "°", "source": "假设"},
        "elevationMax": {"label": "相对最高俯仰", "unit": "°", "source": "假设"},
        "thresholdDb": {"label": "判定所需信噪比", "unit": "dB", "source": "假设"},
        "capacity": {"label": "模型并发容量", "unit": "个", "source": "假设"},
        "updateSeconds": {"label": "更新周期", "unit": "s", "source": "假设"},
        "referenceSnrDb": {"label": "标称距离参考信噪比", "unit": "dB", "source": "假设"},
        "bandMinGHz": {"label": "最低接收频率", "unit": "GHz", "source": "文档"},
        "bandMaxGHz": {"label": "最高接收频率", "unit": "GHz", "source": "文档"},
        "pathExponent": {"label": "参考路径损耗指数", "unit": "", "source": "假设"},
        "wallLossDb": {"label": "每栋建筑穿透损耗", "unit": "dB", "source": "假设"},
        "referenceEirpDbm": {"label": "标称距离参考发射 EIRP", "unit": "dBm", "source": "假设"},
        "reflection": {"label": "地面反射幅度系数", "unit": "", "source": "假设"},
        "networkAccuracy": {"label": "参考 TDOA 网络定位误差", "unit": "m", "source": "文档"},
        "bandToleranceMHz": {"label": "离散频点接收半带宽", "unit": "MHz", "source": "假设"},
        "bearingAccuracy": {"label": "参考测向误差", "unit": "°", "source": "假设"},
    },
    "optical": {
        "maxRange": {"label": "标称距离上限", "unit": "m", "source": "假设"},
        "minRange": {"label": "近距盲区", "unit": "m", "source": "假设"},
        "heading": {"label": "方位指向（北为 0°）", "unit": "°", "source": "假设"},
        "pitch": {"label": "俯仰指向", "unit": "°", "source": "假设"},
        "capacity": {"label": "模型并发容量", "unit": "个", "source": "假设"},
        "updateSeconds": {"label": "更新周期", "unit": "s", "source": "假设"},
        "wideHfov": {"label": "宽视场水平角", "unit": "°", "source": "假设"},
        "narrowHfov": {"label": "窄视场水平角", "unit": "°", "source": "假设"},
        "imageWidth": {"label": "可见光图像宽度", "unit": "px", "source": "文档"},
        "imageHeight": {"label": "可见光图像高度", "unit": "px", "source": "文档"},
        "thermalWidth": {"label": "热成像图像宽度", "unit": "px", "source": "文档"},
        "thermalHeight": {"label": "热成像图像高度", "unit": "px", "source": "文档"},
        "thermalHfov": {"label": "热成像水平视场", "unit": "°", "source": "假设"},
        "minLux": {"label": "可见光最低照度", "unit": "lux", "source": "假设"},
        "requiredPixels": {"label": "识别所需有效像素", "unit": "px", "source": "假设"},
        "rainDbKm": {"label": "降雨每 mm/h 附加消光", "unit": "dB/km", "source": "假设"},
    },
    "acoustic": {
        "maxRange": {"label": "标称距离上限", "unit": "m", "source": "假设"},
        "minRange": {"label": "近距盲区", "unit": "m", "source": "假设"},
        "heading": {"label": "方位指向（北为 0°）", "unit": "°", "source": "假设"},
        "pitch": {"label": "俯仰指向", "unit": "°", "source": "假设"},
        "azimuthFov": {"label": "方位覆盖角", "unit": "°", "source": "假设"},
        "elevationMin": {"label": "相对最低俯仰", "unit": "°", "source": "假设"},
        "elevationMax": {"label": "相对最高俯仰", "unit": "°", "source": "假设"},
        "thresholdDb": {"label": "判定所需信噪比", "unit": "dB", "source": "假设"},
        "capacity": {"label": "模型并发容量", "unit": "个", "source": "假设"},
        "updateSeconds": {"label": "更新周期", "unit": "s", "source": "假设"},
        "minSoundDb": {"label": "最低输入声压", "unit": "dB SPL", "source": "文档"},
        "maxSoundDb": {"label": "最高输入声压", "unit": "dB SPL", "source": "文档"},
        "dynamicRangeDb": {"label": "动态范围", "unit": "dB", "source": "文档"},
        "referenceNoiseDb": {"label": "参考背景声压", "unit": "dB SPL", "source": "假设"},
        "absorptionDbKm": {"label": "空气吸收", "unit": "dB/km", "source": "假设"},
        "wallLossDb": {"label": "每栋建筑额外损耗", "unit": "dB", "source": "假设"},
        "reflection": {"label": "地面反射幅度系数", "unit": "", "source": "假设"},
        "bearingAccuracy": {"label": "参考方位误差", "unit": "°", "source": "假设"},
        "elevationAccuracy": {"label": "参考俯仰误差", "unit": "°", "source": "假设"},
    },
}

PHYSICS_FIELD_META = {
    "radar": {
        "peakPowerW": {"label": "峰值发射功率", "unit": "W", "source": "假设 · MATLAB 模型"},
        "pulseWidthUs": {"label": "脉宽", "unit": "μs", "source": "假设 · MATLAB 模型"},
        "switchTimeUs": {"label": "收发切换时间", "unit": "μs", "source": "假设 · MATLAB 模型"},
        "txGainDb": {"label": "发射增益", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "rxGainDb": {"label": "接收增益", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "noiseFigureDb": {"label": "噪声系数", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "systemLossDb": {"label": "系统损耗", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "pulses": {"label": "相参积累脉冲数", "unit": "个", "source": "假设 · MATLAB 模型"},
        "pfa": {"label": "假设虚警概率", "unit": "", "source": "假设 · MATLAB 模型"},
        "pdRequired": {"label": "模型检出概率门限", "unit": "", "source": "假设 · MATLAB 模型"},
    },
    "radio": {
        "noiseFigureDb": {"label": "噪声系数", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "rxGainDb": {"label": "接收天线增益", "unit": "dBi", "source": "假设 · MATLAB 模型"},
        "bandwidthMHz": {"label": "检测信道带宽", "unit": "MHz", "source": "假设 · MATLAB 模型"},
        "receiverLossDb": {"label": "馈线与失配损耗", "unit": "dB", "source": "假设 · MATLAB 模型"},
        "referenceFrequencyGHz": {"label": "反推参考波形频率", "unit": "GHz", "source": "假设 · MATLAB 模型"},
        "referenceEirpDbm": {"label": "反推参考波形 EIRP", "unit": "dBm", "source": "假设 · MATLAB 模型"},
        "pfa": {"label": "假设虚警概率", "unit": "", "source": "假设 · MATLAB 模型"},
        "pdRequired": {"label": "模型检出概率门限", "unit": "", "source": "假设 · MATLAB 模型"},
        "observationSeconds": {"label": "跳频观测窗口", "unit": "s", "source": "假设 · MATLAB 模型"},
        "hopSeconds": {"label": "跳频驻留周期", "unit": "s", "source": "假设 · MATLAB 模型"},
    },
}


def perception_meta(device_type, key):
    """返回 (label, unit, source)；未知字段退化为键名与空单位。"""
    meta = (PERCEPTION_FIELDS.get(device_type) or {}).get(key) or {}
    return (meta.get("label") or f"扩展参数 {key}", meta.get("unit") or "", meta.get("source") or "本轮装备快照")


def physics_meta(device_type, key):
    meta = (PHYSICS_FIELD_META.get(device_type) or {}).get(key) or {}
    return (meta.get("label") or f"扩展参数 {key}", meta.get("unit") or "", meta.get("source") or "工程假设")
