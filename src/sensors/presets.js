import {physicsDefaults} from './physics.js';
// Equipment values transcribed from 创意二文件/创意二数据集/装备参数.doc.
// All fields absent from that document remain explicitly marked modeling assumptions.
export const EQUIPMENT_SOURCE='创意二文件/创意二数据集/装备参数.doc';
export const TYPES={radar:'雷达',optical:'光电',radio:'无线电',acoustic:'声学'};
const f=(label,unit,min,max,step,value,source='假设')=>({label,unit,min,max,step,value,source});
export const COMMON_FIELDS={
 maxRange:f('标称距离上限','m',1,30000,10,8000),minRange:f('近距盲区','m',0,30000,1,50),
 heading:f('方位指向（北为 0°）','°',0,360,1,0),pitch:f('俯仰指向','°',-90,90,1,0),
 azimuthFov:f('方位覆盖角','°',0.1,360,1,360),elevationMin:f('相对最低俯仰','°',-90,90,1,0),elevationMax:f('相对最高俯仰','°',-90,90,1,40),
 thresholdDb:f('判定所需信噪比','dB',-20,60,0.5,13),capacity:f('模型并发容量','个',1,10000,1,500),updateSeconds:f('更新周期','s',0.01,60,0.1,3),
};
export const TYPE_FIELDS={
 radar:{referenceSnrDb:f('标称距离参考信噪比','dB',-20,80,0.5,13),frequencyGHz:f('工作频率','GHz',0.1,100,0.1,10),referenceRcs:f('标称距离参考 RCS','m²',0.0001,100,0.001,0.01),rainCoefficient:f('雨衰系数 k','dB/km',0,1,0.001,0.01),rainExponent:f('雨衰指数 α','',0.1,3,0.1,1.2),reflection:f('地面反射幅度系数','',0,0.99,0.05,0.4),clutterDb:f('城市杂波附加损耗','dB',0,60,0.5,3),rangeAccuracy:f('参考距离误差','m',0.1,1000,0.1,8),azimuthAccuracy:f('参考方位误差','°',0.01,45,0.1,0.6),elevationAccuracy:f('参考俯仰误差','°',0.01,45,0.1,0.4)},
 optical:{wideHfov:f('宽视场水平角','°',0.1,170,0.1,60),narrowHfov:f('窄视场水平角','°',0.1,170,0.1,2),imageWidth:f('可见光图像宽度','px',16,16384,1,1920,'文档'),imageHeight:f('可见光图像高度','px',16,16384,1,1080,'文档'),thermalWidth:f('热成像图像宽度','px',16,16384,1,640,'文档'),thermalHeight:f('热成像图像高度','px',16,16384,1,512,'文档'),thermalHfov:f('热成像水平视场','°',0.1,170,0.1,9),minLux:f('可见光最低照度','lux',0.0001,1000,0.01,0.1),requiredPixels:f('识别所需有效像素','px',1,200,1,8),rainDbKm:f('降雨每 mm/h 附加消光','dB/km',0,10,0.01,0.03)},
 radio:{referenceSnrDb:f('标称距离参考信噪比','dB',-20,80,0.5,13),bandMinGHz:f('频谱探测范围下限','GHz',0.001,100,0.001,0.1,'文档'),bandMaxGHz:f('频谱探测范围上限','GHz',0.001,100,0.001,6,'文档'),pathExponent:f('参考路径损耗指数','',1,6,0.1,2.7),wallLossDb:f('每栋建筑穿透损耗','dB',0,100,1,15),referenceEirpDbm:f('标称距离参考发射 EIRP','dBm',-40,80,1,20),reflection:f('地面反射幅度系数','',0,0.99,0.05,0.4),networkAccuracy:f('无人机定位误差（平面）','m',0.1,1000,1,20,'文档'),bandToleranceMHz:f('离散频点接收半带宽','MHz',0.01,500,0.1,20),bearingAccuracy:f('测向精度','°',0.01,45,0.1,2),sensitivityDbm:f('探测灵敏度','dBm',-150,-20,1,-100),detectionHeightMinM:f('探测高度下限','m',0,30000,1,0),detectionHeightMaxM:f('探测高度上限','m',0,30000,1,1200),droneAltitudeAccuracyM:f('无人机定位误差（高度）','m',0.1,1000,0.1,10),pilotLocationAccuracyM:f('飞手定位误差','m',0.1,1000,0.1,10),inputVoltageMinV:f('输入电压下限','V',0,1000,1,100),inputVoltageMaxV:f('输入电压上限','V',0,1000,1,240),detectionPowerW:f('探测功耗','W',0,10000,1,130),temperatureMin:f('工作温度下限','℃',-100,100,1,-20),temperatureMax:f('工作温度上限','℃',-100,100,1,60),continuousHours:f('连续工作时长','h',0,10000,1,24),logRetentionDays:f('日志存储时长','天',0,100000,1,365)},
 acoustic:{minSoundDb:f('最低输入声压','dB SPL',0,160,1,28,'文档'),maxSoundDb:f('最高输入声压','dB SPL',0,180,1,132,'文档'),dynamicRangeDb:f('动态范围','dB',1,100,1,40,'文档'),referenceNoiseDb:f('参考背景声压','dB SPL',0,140,1,35),absorptionDbKm:f('空气吸收','dB/km',0,100,0.1,3),wallLossDb:f('每栋建筑额外损耗','dB',0,100,1,6),reflection:f('地面反射幅度系数','',0,0.99,0.05,0.3),bearingAccuracy:f('参考方位误差','°',0.01,45,0.1,3),elevationAccuracy:f('参考俯仰误差','°',0.01,45,0.1,4)},
};
export const ENV_FIELDS={
 rainMmH:f('降雨强度','mm/h',0,200,1,0),visibilityKm:f('气象能见度','km',0.05,100,0.1,20),illuminanceLux:f('环境照度','lux',0,150000,1,500),
 emNoiseDb:f('电磁底噪抬升','dB',0,80,1,0),cloudDbKm:f('雷达云雾比衰减','dB/km',0,20,0.01,0),cochannelDb:f('同频干扰损耗','dB',0,80,1,0),crosstalkDb:f('设备串扰损耗','dB',0,80,1,0),
 trafficDb:f('交通噪声','dB SPL',0,140,1,35),constructionDb:f('施工噪声','dB SPL',0,140,1,20),crowdDb:f('人群噪声','dB SPL',0,140,1,25),windNoiseDb:f('风噪','dB SPL',0,140,1,20),rainNoiseDb:f('雨噪','dB SPL',0,140,1,20),
 windSpeed:f('风速（沿传播方向）','m/s',-40,40,0.5,0),temperatureC:f('空气温度','°C',-40,60,1,20),refractionDb:f('折射附加损耗','dB',0,40,0.5,0),
 rfStations:f('参与 TDOA 的站数','个',1,32,1,4),gdop:f('网络几何误差系数','',1,20,0.1,1),
};
export const WEATHER_ENV_KEYS=['rainMmH','visibilityKm','illuminanceLux','temperatureC','windSpeed'];
export const TARGET_FIELDS={
 rcs:f('目标雷达截面积','m²',0.0001,100,0.001,0.01),size:f('等效可见尺寸','m',0.01,20,0.01,0.35),frequencyGHz:f('目标发射频率','GHz',0.001,100,0.001,2.4),eirpDbm:f('目标发射 EIRP','dBm',-40,80,1,20),sourceDb:f('目标声压 / 1 m','dB SPL',0,160,1,100),thermalContrast:f('热对比系数','',0,1,0.05,0.8),speed:f('目标速度','m/s',0,200,1,10),count:f('同时目标数','个',1,10000,1,1),
};
// 无线电型号的显示名统一采用“无人机无源探测定位设备”参数页用语；其他类型保持原命名。
const RADIO_LABELS={maxRange:'探测定位距离',azimuthFov:'水平覆盖角度',elevationMin:'俯仰覆盖角度下限',elevationMax:'俯仰覆盖角度上限',capacity:'多目标同时识别',updateSeconds:'探测响应时间'};
export const fieldsFor=type=>Object.fromEntries(Object.entries({...COMMON_FIELDS,...TYPE_FIELDS[type]}).filter(([key])=>type!=='optical'||!['thresholdDb','azimuthFov','elevationMin','elevationMax'].includes(key)).map(([key,field])=>[key,type==='radio'&&RADIO_LABELS[key]?{...field,label:RADIO_LABELS[key]}:field]));
const values=fields=>Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]));
function preset(id,type,name,overrides,documentFields,notes,source=EQUIPMENT_SOURCE,workingDefaults={}){
 const fields=fieldsFor(type);
 const parameters={...values(fields),...overrides};
 const provenance=Object.fromEntries(Object.entries(fields).map(([key,field])=>[key,documentFields.includes(key)?'文档':field.source]));
 return {id,type,name,parameters,provenance,notes,source,workingDefaults};
}
export const PRESETS=[
 preset('radar-02c','radar','02C 三坐标雷达',{frequencyGHz:9.4},['maxRange','azimuthFov','elevationMin','elevationMax','capacity','updateSeconds','rangeAccuracy','azimuthAccuracy','elevationAccuracy'],'文档距离 ≥8 km，模型保守取 8 km；新建设备接入 MATLAB 能量方程，脉冲盲区约 450 m，功率与收发参数为假设。'),
 preset('radar-03d','radar','03D 三坐标雷达',{frequencyGHz:15,elevationMax:60,updateSeconds:2,rangeAccuracy:6,azimuthAccuracy:0.3,elevationAccuracy:0.3},['maxRange','azimuthFov','elevationMin','elevationMax','capacity','updateSeconds','rangeAccuracy','azimuthAccuracy','elevationAccuracy'],'文档距离 ≥8 km；Ku 波段具体频率及噪声、雨衰参数需标定。'),
 preset('radio-tdoa','radio','TDOA-X1B',{maxRange:4000,minRange:0,elevationMin:-90,elevationMax:90,capacity:35,updateSeconds:1},['bandMinGHz','bandMaxGHz','networkAccuracy'],'文档城市半径 2–6 km，默认取中值 4 km；并发 >35，保守取 35。定位误差 <20 m 属于 TDOA 网络，单站不输出三维定位误差。'),
 preset('radio-mini','radio','OA-X1Bmini',{maxRange:1250,minRange:0,elevationMin:-90,elevationMax:90,capacity:30,updateSeconds:1},['bandMinGHz','bandMaxGHz','networkAccuracy'],'文档城市半径 0.5–2 km，默认取中值 1.25 km；并发 >30，保守取 30。'),
 preset('radio-x1c','radio','X1C 侦测设备',{maxRange:3500,minRange:0,elevationMin:-90,elevationMax:90,capacity:15,updateSeconds:1,bandMinGHz:0.9,bandMaxGHz:5.8,networkAccuracy:10},['networkAccuracy'],'文档城市半径 2–5 km，默认取中值 3.5 km。仅接收列出的 0.9/1.2/2.4/5.2/5.8 GHz，带宽容差为模型假设。'),
 preset('radio-passive','radio','无人机无源探测定位设备',{maxRange:3000,minRange:0,azimuthFov:360,elevationMin:-90,elevationMax:90,capacity:200,updateSeconds:1,bandMinGHz:0.07,bandMaxGHz:6,bearingAccuracy:1,networkAccuracy:5,sensitivityDbm:-115,detectionHeightMinM:0,detectionHeightMaxM:1200,droneAltitudeAccuracyM:3,pilotLocationAccuracyM:1,inputVoltageMinV:100,inputVoltageMaxV:240,detectionPowerW:130,temperatureMin:-40,temperatureMax:70,continuousHours:24,logRetentionDays:365},['maxRange','minRange','azimuthFov','elevationMin','elevationMax','capacity','updateSeconds','bandMinGHz','bandMaxGHz','bearingAccuracy','networkAccuracy','sensitivityDbm','detectionHeightMinM','detectionHeightMaxM','droneAltitudeAccuracyM','pilotLocationAccuracyM','inputVoltageMinV','inputVoltageMaxV','detectionPowerW','temperatureMin','temperatureMax','continuousHours','logRetentionDays'],'参数取自用户提供的“无人机无源探测定位设备”产品参数页：探测定位距离 ≥3 km（无遮挡、无强电磁干扰、目标开机条件下的门槛值，模型取 3000 m）、水平覆盖 360°、俯仰覆盖 -90°~+90°、探测响应时间 ≤1 s、多目标同时识别 ≥200 架（模型取 200）、频谱探测范围 70–6000 MHz、探测灵敏度 ≤-115 dBm（脚注对应 1000/2000 MHz 频点）、探测高度 0–1200 m、测向精度 ≤1° RMS（标准环境）、无人机定位误差平面 ≤5 m / 高度 ≤3 m、飞手定位误差 ≤1 m、供电方式市电/移动电源、输入电压 AC 100–240 V、探测功耗 ≤130 W（AC 220 V）、防护等级 IP66、工作温度 -40℃~70℃、连续工作时长 ≥24 h（市电供电）、日志存储时长 ≥365 天。定位精度与飞手定位属 AOA/TDOA 多站组网能力，单站不输出三维定位；灵敏度、探测高度、供电与防护等级作为型号参数记录，检测计算仍由噪声系数、检测带宽、参考距离与门限共同决定。','用户提供的无人机无源探测定位设备参数页图片',{powerSupply:'市电 / 移动电源',protectionRating:'IP66',positioningMode:'AOA / TDOA'}),
 preset('optical-nvt','optical','NVT-951 双光谱光电',{maxRange:2000,minRange:0,elevationMin:-90,elevationMax:90,thresholdDb:0,capacity:1,updateSeconds:0.1},['imageWidth','imageHeight','thermalWidth','thermalHeight'],'文档提供 1920×1080、640×512、48×光学变焦及 ≥35 cm 目标识别；未给最大识别距离、实际视场及最低照度，默认值均为假设。云台转动范围不等于瞬时视场。'),
 preset('acoustic-cry','acoustic','CRY8500 声学相机',{maxRange:500,minRange:0.01,azimuthFov:94,elevationMin:-38,elevationMax:38,thresholdDb:6,capacity:1,updateSeconds:0.2},['maxRange','minRange','azimuthFov','elevationMin','elevationMax'],'文档探测距离 0.01–500 m、视场 94°×76°、20 Hz–20 kHz（110 cm 阵列）。无人机声谱、测角精度及传播参数为假设；声级能力不是无人机检出保证。'),
];
export const DEFAULT_ENV=values(ENV_FIELDS);
export const DEFAULT_TARGET={position:[0,150,-200],emitting:true,opticalMode:'wide',acousticFrequencyHz:2000,...values(TARGET_FIELDS)};
export function createDevice(presetId,id,position=[0,110,0]){
 const p=PRESETS.find(p=>p.id===presetId);if(!p)throw Error('未知装备预设');
 return {id,presetId,type:p.type,name:p.name,parameters:{...p.parameters},...(physicsDefaults(presetId,p.type)?{physics:physicsDefaults(presetId,p.type)}:{}),position:[...position]};
}
