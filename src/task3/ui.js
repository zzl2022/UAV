import * as THREE from 'three';
import {PRESETS,TYPES,WEATHER_ENV_KEYS} from '../sensors/presets.js';
import {BLIND_COLORS,BLIND_CATEGORIES,TASK3_VERSION,METRIC_WEIGHTS,THREAT_SCENARIOS,DEFAULT_THREAT_CONFIGS,EQUIPMENT_FACTS} from './constants.js';
import {STAGE_NAMES,resolveTask3EquipmentSelection} from './pipeline.js';
import {equipmentInputs} from './equipment-inputs.js';
import {parseTask3Spacing,resolveTask3Settings,TASK3_DEFAULT_SETTINGS} from './scope.js';
import {createTask3RequestSnapshot,createTask3RunScheduler} from './live-optimization.js';
import {createRuleComparisonSnapshot} from './rule-matches.js';
import {renderRuleBook,renderEmcReview} from './review-panels.js';
import {policeMarker} from './fleet-vehicle.js';
import {mountFleetPanel} from './fleet-panel.js';
import {createPlanChatSummary} from './plan-chat-context.js';
import {resolvePlanChatDevice} from './device-chat-context.js';
import {createDeviceDisplayMap} from './device-display.js';
import {createDeviceHover} from './device-hover.js';
import {createTask3DeviceDemo} from './device-demo.js';
import {recordedScenariosForPlan,recordedDuration,resolvePlaybackAvailability} from './playback-availability.js';
import {applyMobileRepairResult,restoreMobileRepairSnapshot} from './mobile-repair.js';
import {captureDeviceEvidence,capturePlatformPanel,captureReportView} from './report-views.js';
import {exportDeviceExplanationPdf} from './deployment-pdf.js';
import {briefPlanDisplayName,buildPlanExportPayload,downloadBlob,orderedBriefPlanIds,planExportFilename,planExportResponseFilename,postPlanExport,representativeDeviceIds,selectBriefDevicePair} from './plan-export-payload.js';
import {mountBuildingSelector} from './building-selector.js';
import {recordedConflict} from './route-review.js';
import {createSceneQuery} from '../sensors/scene.js';
import {normalizeThreatConfig} from './threats.js';
import {advanceRecordedFrame,createRecordedPlaybackVisuals,seekRecordedFrame} from './recorded-playback.js';
import {flightTelemetry} from '../planning/telemetry.js';
import {bindDetectionVoice} from '../planning/voice.js';
import './ui.css';

const COLORS={radar:0x70d6ff,radio:0xb89aff,optical:0xffd783,acoustic:0x69e2bd};
const HUD_INTERVAL_MS=100,DIAGNOSTICS_INTERVAL_MS=200;
const percent=x=>`${(x*100).toFixed(1)}%`;
const VERDICT={pass:'通过',degraded:'降额',fail:'不通过'};
const EMC_KIND={'co-channel':'同频干扰','adjacent-channel':'邻频提示','receiver-overlap':'发射信号落入接收频段','frontend-block':'前端阻塞','co-site':'同点过密'};
const EMC_SEVERITY={fail:'严重',warning:'提示'};
const formatEmcDistance=value=>{const distance=Number(value);if(!Number.isFinite(distance)||distance<0)return '—';if(distance===0)return '0（同点部署）';return distance<1?distance.toFixed(2):distance.toFixed(1);};
const friendlyError=text=>{
 if(/有限正数/.test(text))return '范围尺寸必须是大于 0 的有效数字。';
 if(/无法安全采样/.test(text))return '范围过大，无法安全计算。请缩小东西宽度或南北深度。';
 if(/超出 DEM 数据边界/.test(text))return '所选范围超出地形数据，无法计算。请缩小或移动范围。';
 if(/没有可用空域采样点/.test(text))return '所选范围内没有可用采样点，请调整范围或网格间距。';
 return text;
};
const formatCoordinate=value=>Number.isFinite(value)?`${value.toFixed(1)} m`:'未提供';
function formatWorkingBand(device){
 const facts=EQUIPMENT_FACTS[device.presetId],tuned=device.parameters?.frequencyGHz;
 if(Number.isFinite(tuned))return `${facts?.band?`${facts.band} 波段 · `:''}当前模型频点 ${tuned} GHz`;
 if(facts?.receiveRangeGHz)return `${facts.receiveRangeGHz.join('–')} GHz（接收）`;
 if(facts?.receiveDiscreteGHz)return `${facts.receiveDiscreteGHz.join(' / ')} GHz（接收）`;
 if(facts?.emissionGHz?.length)return `${facts.band?`${facts.band} 波段 · `:''}${facts.emissionGHz.join(' / ')} GHz`;
 if(facts&&!facts.emissionGHz?.length&&!facts.receiveGHz?.length)return '不适用（无射频工作频段）';
 return '未提供';
}
function formatDeviceEmc(emc,deviceId){
 if(!emc)return '未提供';
 const conflicts=emc.conflicts.filter(c=>c.a===deviceId||c.b===deviceId),fail=conflicts.filter(c=>c.severity==='fail').length,warning=conflicts.filter(c=>c.severity==='warning').length;
 if(fail)return `不通过（严重 ${fail} · 提示 ${warning}）`;
 if(warning)return `降额（提示 ${warning}）`;
 return '通过（未发现涉及该设备的冲突）';
}

export function mountTask3UI({app,city,model,scene,camera,controls,renderer,sensors,workspace,getSite,getGroundAt,getBuildingContext,onMapPickMode,getActiveModel,toast}){
 const panel=document.createElement('div');panel.id='task3-panel';panel.hidden=true;
 panel.innerHTML=`<div class="brand"><span class="mark">◇</span> 优化部署推演</div>
 <p id="task3-result-freshness" class="task3-result-freshness" role="status" hidden></p>
 <nav class="task3-tabs" aria-label="功能类别">
  <button type="button" data-tab="input" aria-selected="true">推演输入</button>
  <button type="button" data-tab="plans" aria-selected="false">方案对比</button>
  <button type="button" data-tab="blindspots" aria-selected="false">盲区分析</button>
  <button type="button" data-tab="rules" aria-selected="false">通用规则</button>
  <button type="button" data-tab="emc" aria-selected="false">电磁兼容</button>
 </nav>
 <div class="task3-body">
  <nav class="task3-subnav" aria-label="子模块"></nav>
  <div class="task3-content"></div>
 </div>
 <div class="task3-footer">
  <button id="task3-export-pdf" hidden disabled tabindex="-1">生成详细版方案PDF</button>
  <button id="task3-export-brief" hidden disabled tabindex="-1">生成精简版方案PDF</button>
 </div>`;
 workspace.mountSidebarPanel(panel,'task3');
 const $=id=>app.querySelector('#'+id);
 const button=app.querySelector('#toggle-task3');button.disabled=false;
 const layer=new THREE.Group();layer.name='Task3_Pipeline';layer.visible=false;scene.add(layer);
 const customEditLayer=new THREE.Group();customEditLayer.name='Task3_Custom_Route_Editor';customEditLayer.visible=false;scene.add(customEditLayer);
 const view=renderer.domElement.parentElement;
 const customEditPanel=document.createElement('aside');customEditPanel.id='task3-custom-editor';customEditPanel.hidden=true;customEditPanel.setAttribute('aria-label','自定义单机轨迹编辑');
 customEditPanel.innerHTML=`<h3>自定义单机轨迹</h3><p class="task3-custom-hint task3-one-line">左键选点，拖动调整视角。</p><p class="task3-custom-help task3-one-line">单击地图加点，编辑AGL。</p><div class="task3-custom-count">已输入 <strong id="task3-custom-count">0</strong> 个路点</div><div id="task3-custom-agls" class="task3-custom-agls" aria-label="逐节点离地高度"></div><div class="task3-custom-actions"><button id="task3-custom-complete" class="primary" type="button">完成并计算</button><button id="task3-custom-clear" type="button">清除轨迹</button><button id="task3-custom-cancel" type="button">取消编辑</button></div><div id="task3-custom-status" role="status">请至少单击两个不同位置。</div>`;
 view.append(customEditPanel);
 const ce$=id=>customEditPanel.querySelector('#'+id);
 const threatHud=document.createElement('section');threatHud.id='threat-hud';threatHud.hidden=true;
 threatHud.innerHTML=`<div class="ac8-flight-block"><span class="ac8-flight-label">[场景]</span><div class="ac8-flight-target"><span id="threat-name">威胁推演</span><strong id="threat-live-state">待命</strong></div></div><div class="ac8-flight-block"><span class="ac8-flight-label">[目标]</span><div class="ac8-flight-value"><span id="threat-count">—</span><small>架</small></div></div><div class="ac8-flight-block"><span class="ac8-flight-label">[高度]</span><div class="ac8-flight-value"><span id="threat-agl">—</span><small>m</small></div></div><div class="ac8-flight-block"><span class="ac8-flight-label">[坐标]</span><div id="threat-coordinates">—</div></div><div class="ac8-flight-block"><span class="ac8-flight-label">[检出]</span><div class="ac8-flight-value"><span id="threat-detected">—</span><small>架</small></div></div><div class="ac8-flight-actions"><button id="threat-track" type="button" aria-pressed="false">跟踪目标</button><button id="threat-voice" type="button" aria-pressed="false">开启语音播报</button></div><div id="threat-voice-status" role="status">语音关闭</div>`;
 view.append(threatHud);
 const th$=id=>threatHud.querySelector('#'+id);
 const hudFields={name:th$('threat-name'),state:th$('threat-live-state'),count:th$('threat-count'),
  detected:th$('threat-detected'),agl:th$('threat-agl'),coordinates:th$('threat-coordinates')};
 let threatDetected=false;
 const threatVoice=bindDetectionVoice({toggle:th$('threat-voice'),
  status:th$('threat-voice-status'),getTarget:()=>({detected:threatDetected,telemetry:lastThreatTelemetry})});
 const contentBox=panel.querySelector('.task3-content');
 const subnav=panel.querySelector('.task3-subnav');
 const equipPane=document.createElement('div');equipPane.className='task3-pane task3-pane-top';equipPane.innerHTML=`<section class="task3-selected-equipment"><h3>已选推演装备</h3><div id="task3-equipment"></div></section>`;
 const scopePane=document.createElement('div');scopePane.className='task3-pane';scopePane.innerHTML=`<div class="task3-inputs">
  <label>东西宽度 / m<input id="task3-scope-width" type="number" min="1" step="100" value="2400"></label>
  <label>南北深度 / m<input id="task3-scope-depth" type="number" min="1" step="100" value="2400"></label>
  <label>网格间距 / m<input id="task3-spacing" type="number" min="50" max="1000" step="1" value="500" aria-describedby="task3-scope-status"></label>
  <label>预算 / 相对单位<input id="task3-budget" type="number" min="100" max="1000" step="50" value="600"></label>
  <label>设备上限<input id="task3-max-devices" type="number" min="4" max="64" step="1" value="64"></label>
  <label>核心区范围（半径 / 米）<input id="task3-core-radius" type="number" min="100" max="3000" step="any" required value="${TASK3_DEFAULT_SETTINGS.coreRadius}" aria-describedby="task3-core-radius-hint"></label>
 </div>
 <p id="task3-core-radius-hint" class="hint">核心区半径可填 100 至 3000 米，默认 ${TASK3_DEFAULT_SETTINGS.coreRadius} 米。</p>
 <div id="task3-scope-status" class="hint" role="status">默认范围：东西 2400 m × 南北 2400 m。</div><button id="task3-scope-defaults" class="task3-defaults" type="button">恢复默认</button>`;
 const weightsPane=document.createElement('div');weightsPane.className='task3-pane';weightsPane.innerHTML=`<div class="task3-inputs" id="task3-weights">
  <label>覆盖完整性<input type="number" data-weight="coverage" min="0" max="1" step="0.05" value="${METRIC_WEIGHTS.coverage}"></label>
  <label>盲区面积占比<input type="number" data-weight="blind" min="0" max="1" step="0.05" value="${METRIC_WEIGHTS.blind}"></label>
  <label>装备配置成本<input type="number" data-weight="cost" min="0" max="1" step="0.05" value="${METRIC_WEIGHTS.cost}"></label>
  <label>现场施工可行性<input type="number" data-weight="feasibility" min="0" max="1" step="0.05" value="${METRIC_WEIGHTS.feasibility}"></label>
 </div>
 <h3 class="task3-group-title">装备配置成本</h3>
 <p class="hint">按已选型号填写单台成本，范围为 0.1 至 100 相对单位。</p>
 <div class="task3-inputs" id="task3-costs"></div><section class="task3-building-settings"><h3>建筑权重</h3><button id="task3-building-select" type="button" aria-pressed="false">选择禁止部署建筑</button><button id="task3-building-clear" type="button">清空选择</button><p id="task3-building-count" role="status">已选择 0 栋 · 粉红色高亮表示禁止部署</p></section><button id="task3-weights-defaults" class="task3-defaults" type="button">恢复默认</button>`;
 const threatPane=document.createElement('div');threatPane.className='task3-pane';threatPane.innerHTML=`<label>威胁场景<select id="task3-threat"></select></label>
  <div class="task3-threat-config" id="task3-threat-config">
   <label>目标数量 / 架<input id="task3-threat-count" type="number" min="1" max="128" step="1"></label>
   <label>攻击来向方位角 / °<input id="task3-threat-azimuths" type="text" inputmode="decimal" aria-describedby="task3-threat-coordinate-hint"></label>
   <label>离地高度 AGL / m<input id="task3-threat-agl" type="text" inputmode="decimal"></label>
   <label>飞行速度 / (m/s)<input id="task3-threat-speed" type="number" min="0.1" max="100" step="0.1"></label>
   <button id="task3-custom-route" type="button">自定义轨迹</button>
   <button id="task3-threat-defaults" type="button">恢复当前场景默认配置</button>
   <p class="hint task3-one-line" id="task3-threat-coordinate-hint">正北0°，多值用逗号分隔。</p>
  </div>`;
 const mobilePane=document.createElement('div');mobilePane.className='task3-pane';mobilePane.innerHTML=`<div id="task3-mobile-note" class="task3-mobile-note"></div><label class="task3-mobile-toggle"><input id="task3-mobile-repair" type="checkbox" disabled>警车部署可移动雷达</label>
  <div id="task3-mobile-status" class="task3-mobile-status" role="status">完成推演后可启用移动补盲。</div>
  <p class="hint task3-one-line">挂载2m与路线为假设，未验证道路。</p>`;
 const generatePane=document.createElement('div');generatePane.className='task3-pane';generatePane.innerHTML=`<div class="task3-plan-types" id="task3-plan-types">
  <label><input type="checkbox" data-plan-type="economy" checked>经济型</label>
  <label><input type="checkbox" data-plan-type="balanced" checked>均衡型</label>
  <label><input type="checkbox" data-plan-type="enhanced" checked>增强型</label>
 </div>
 <div class="buttons"><button id="task3-run-side" class="primary" type="button">▶ 生成方案</button><button id="task3-cancel-side" type="button" disabled>取消</button></div>
 <progress id="task3-progress-side" max="1" value="0"></progress>
 <div id="task3-status-side" class="hint" role="status">待命</div>`;
 const plansPane=document.createElement('div');plansPane.className='task3-pane';plansPane.innerHTML=`<div id="task3-plans-table"></div><label>当前方案<select id="task3-plan"></select></label><div id="task3-plan-detail"></div><div id="task3-plan-mobile-notes"></div><details id="task3-threat-evidence" open><summary>当前方案威胁推演结果</summary><div id="task3-threat-summary"></div></details><details><summary>当前方案设备（类型 / 型号）</summary><div id="task3-device-list"></div><button id="task3-device-explanation" type="button" disabled>设备部署解释明细下载</button><p id="task3-device-explanation-status" class="hint" role="status">请勾选需要解释的设备。</p></details>`;
 const blindspotsPane=document.createElement('div');blindspotsPane.className='task3-pane';blindspotsPane.innerHTML=`<label>覆盖工况<select id="task3-condition"></select></label>
  <div id="task3-blind-compare" class="task3-blind-compare"></div>
  <div id="task3-blind-legend" class="task3-legend">${Object.entries(BLIND_CATEGORIES).map(([key,name])=>`<label><input type="checkbox" data-category="${key}" checked><i style="background:#${BLIND_COLORS[key].toString(16).padStart(6,'0')}"></i>${name}<b data-count="${key}"></b></label>`).join('')}</div>
  <div id="task3-blind-list"></div>`;
 const emcPane=document.createElement('div');emcPane.className='task3-pane';emcPane.innerHTML='<div id="task3-emc"></div>';
 const rulesPane=document.createElement('div');rulesPane.className='task3-pane';
 let ruleBook=null,bookRequest=null,previousInputs=null,ruleView=null;
 const activeBuildings=()=>((getSite?.()?getActiveModel?.()?.buildingsData?.buildings:city.buildings)??[]);
 // 规则 R1 只需建筑 id/height；导出 review 里不携带完整轮廓，避免请求体无谓膨胀。
 const activeBuildingHeights=()=>activeBuildings().map(item=>({id:item?.id,height:item?.height}));
 function loadRuleBook(){
  if(ruleBook)return Promise.resolve(ruleBook);
  return bookRequest??=fetch(new URL('data/cross-map-deployment-rules.json',document.baseURI),{cache:'no-cache'}).then(async response=>{
   if(!response.ok)throw Error('规则文件读取失败');
   const book=await response.json();
   if(book.schema!=='cross-map-deployment-rules/1'||!Array.isArray(book.acceptedRules))throw Error('规则文件格式不兼容');
   if(book.displayRules!==undefined&&(!Array.isArray(book.displayRules)||!book.displayRules.length))throw Error('规则文件 displayRules 格式不兼容');
   ruleBook=book;return book;
  }).finally(()=>{bookRequest=null;});
 }
 function refreshRules(){
  if(activeTab!=='rules'){ruleView=null;return;}
  if(!ruleBook){
   rulesPane.textContent='正在读取通用规则…';
   loadRuleBook().then(refreshRules).catch(error=>{rulesPane.textContent=error.message+'。';const retry=document.createElement('button');retry.textContent='重试';retry.onclick=refreshRules;rulesPane.append(retry);});
   return;
  }
  const current=busy||constraintsInvalid||scheduler.getState().staleResult?null:plan;
  const buildings=activeBuildings();
  if(ruleView&&ruleView.plan===current&&ruleView.report===report&&ruleView.buildings===buildings&&
    ruleView.run===run&&ruleView.runId===run?.runId&&ruleView.previous===previousInputs)return;
  ruleView={plan:current,report,buildings,run,runId:run?.runId,previous:previousInputs};
  renderRuleBook(rulesPane,ruleBook,current?report:null,current,previousInputs,run,buildings);
 }
 function mobileInput(basePlan){
  return {site:getSite?.()??null,baseURL:new URL('./',location.href).href,
   input:{plan:basePlan,sampling:report.sampling,equipment:report.equipment,settings:report.settings,environment:report.environment,target:report.target,conditionId:$('task3-condition').value,equipmentSnapshot:report.equipmentSnapshot}};
 }
 const fleet=mountFleetPanel(mobilePane,()=>{
  const basePlan=mobileSnapshots.get(plan?.id)?.plan??plan,condition=$('task3-condition').value,coverageRow=basePlan?.coverage?.[conditionIndex()];
  return {basePlan,equipment:report?.equipment,summary:plan?.derivation?.conditionId===condition?plan.derivation:null,planId:plan?.id,runId:run?.runId,
   fresh:!!report&&!busy&&!constraintsInvalid&&!mapSwitching&&!scheduler.getState().staleResult,pending:mobilePending,condition,
   name:[getSite?.()?.label??report?.sceneName??'当前地图',plan?.name,report?.conditions.find(c=>c.id===condition)?.name].filter(Boolean).join(' · '),
   blindSamples:report&&coverageRow?report.sampling.samples.filter((sample,index)=>coverageRow[index]===0).map(sample=>({id:sample.id,position:[...sample.position],core:!!sample.core,weight:sample.weight})):[],
   blindCount:coverageRow?.filter(n=>n===0).length??0};
 },mobileInput,{app,pauseThreat:pauseThreatSimulation,scene,siteId:()=>getSite?.()?.id??'recon',focus,
  visible:()=>task3WindowVisible&&mapActive&&!mapSwitching&&activeTab==='blindspots'&&activeSub==='mobile'});
 app.addEventListener('task3-fleet-update',updateDiagnostics);
 const TABS={rules:{subs:[],pane:rulesPane},input:{subs:[['scope','参数约束',scopePane],['weights','权重成本',weightsPane],['threat','威胁场景',threatPane],['generate','方案生成',generatePane]],top:equipPane},plans:{subs:[],pane:plansPane},blindspots:{subs:[['blind','盲区分析',blindspotsPane],['mobile','警车部署',mobilePane]]},emc:{subs:[],pane:emcPane}};
 let activeTab='input',activeSub='scope',task3WindowVisible=false,mapActive=true,mapSwitching=false;
 contentBox.append(equipPane,scopePane,weightsPane,threatPane,mobilePane,generatePane,plansPane,blindspotsPane,emcPane,rulesPane);
 $('task3-run-side').onclick=()=>{if(!busy&&!mapSwitching)scheduler.start('方案生成');};
 $('task3-cancel-side').onclick=()=>{
  const wasMobile=mobilePending;if(!wasMobile)scheduler.cancel();activePipelineRequest=null;worker?.terminate();worker=null;busy=false;mobilePending=false;mobileReportRequestId=null;mobileRequestId++;
  if(wasMobile){$('task3-mobile-repair').checked=false;restoreMobileRepair();setMobileStatus('已取消移动补盲，原方案与盲点保持不变。');if(report&&plan){renderAll();publishSimulation();}}
  setStatus(wasMobile?'已取消移动补盲。':report?'已取消推演，保留上一轮成功结果（非最新参数结果）。':'已取消。');controlsEnabled();updateDiagnostics();
 };
 function applyTab(){
  deviceDemo.stop();
  deviceHover.closePin();
  if(activeTab!=='input'||activeSub!=='weights')stopBuildingSelection();
  const tab=TABS[activeTab];subnav.replaceChildren();
  for(const [key,name] of tab.subs){const b=document.createElement('button');b.type='button';b.className='task3-subnav-btn';b.dataset.sub=key;b.setAttribute('aria-selected',String(key===activeSub));b.textContent=name;subnav.append(b);}
  subnav.hidden=!tab.subs.length;
  for(const btn of panel.querySelectorAll('.task3-tabs button'))btn.setAttribute('aria-selected',String(btn.dataset.tab===activeTab));
  for(const pane of contentBox.children)pane.hidden=true;
  if(tab.top)tab.top.hidden=false;
  if(tab.subs.length){const cur=tab.subs.find(s=>s[0]===activeSub);if(cur?.[2])cur[2].hidden=false;}
  else if(tab.pane)tab.pane.hidden=false;
  refreshRules();fleet.refresh();updatePdfVisibility();
  updateLayerVisibility();
  updateDiagnostics();
 }
 for(const btn of panel.querySelectorAll('.task3-tabs button'))btn.onclick=()=>{activeTab=btn.dataset.tab;activeSub=TABS[activeTab].subs[0]?.[0]??null;applyTab();};
 subnav.addEventListener('click',event=>{const b=event.target.closest('[data-sub]');if(!b)return;activeSub=b.dataset.sub;applyTab();});
 const setStatus=(text,tone='')=>{const status=$('task3-status-side');status.textContent=text;status.dataset.tone=tone;};
 const costsForm=equipmentInputs($('task3-equipment'),$('task3-costs'));
 function renderEquipmentSelection(snapshot=sensors.getEquipmentSnapshot()){costsForm.render(snapshot);}
 let report=null,run=null,originalRun=null,worker=null,busy=false,plan=null,blindMeshes={},deviceMeshes=[],deviceDisplay=createDeviceDisplayMap(),mobileSnapshots=new Map(),mobileRequestId=0,mobilePending=false,mobileReportRequestId=null,activePipelineRequest=null,lastRequestSnapshot=null,threatConfigs=structuredClone(DEFAULT_THREAT_CONFIGS);
 let task3SceneKey='recon',constraintsInvalid=false,explanationExporting=false;
 let lastPlanChatStatus;
 const buildingContexts=new Map([['recon',{sceneKey:'recon',city,model}]]);
 let buildingLoad=null,buildingError='';
 const selectedDevices=new Set(),briefPlanIds=new Set();
 let threatPlaying=false,threatFrameIndex=0,threatFrameTime=0,threatLastStamp=0,threatDuration=0,threatSpeed=10;
 document.addEventListener('visibilitychange',()=>{threatLastStamp=0;});
 let threatHudTimer=null,pendingThreatKey=null,threatGroundAt=null,threatTracking=false,lastThreatTelemetry=null;
 const playbackVisuals=createRecordedPlaybackVisuals(layer);
 const deviceById=new Map(),deviceMeshById=new Map(),activeHalos=new Map(),changedHalos=new Set();
 const trackedCameraPosition=new THREE.Vector3(),trackingOffset=new THREE.Vector3(900,1100,900);
 let hudTargetCount=0,hudDetectedCount=0,hudDirty=false,lastHudUpdate=-Infinity,playbackInvalidated=false;
 let appliedWeather=sensors.getScenarioSnapshot().environment;
 const sameWeather=(a,b)=>WEATHER_ENV_KEYS.every(key=>a?.[key]===b?.[key]);
 const weatherMismatch=()=>!!report&&!sameWeather(appliedWeather,report.environment);
 function setAppliedWeather(environment){
  if(sameWeather(appliedWeather,environment))return;
  appliedWeather={...environment};
  if(weatherMismatch()){
   playbackInvalidated=true;
   if(threatPlaying||pendingThreatKey)stopThreatPlayback();
  }
 }
 let lastDiagnosticUpdate=-Infinity,projectionDirty=true,playbackDiagnosticsDirty=false,markersById=new Map();
 const targetDiagnostics=new Map();
 const projectionScratch=new THREE.Vector3(),projectedCamera=new THREE.Matrix4(),projectedLens=new THREE.Matrix4();
 const projectionViewport=renderer.domElement.parentElement;
 let projectedWidth=0,projectedHeight=0;
 const diagnosticTimestamps=[],hudTimestamps=[];
 const playbackPerf={diagnosticsUpdates:0,diagnosticsUpdatesPerSecond:0,hudUpdates:0,hudUpdatesPerSecond:0,
  frameAdvances:0,frameAdvanceMs:0,playbackGeometryCreations:0,playbackMaterialCreations:0,
  targetMeshCount:0,detectionLineGeometryCount:0};
 const playbackAllocationStart={geometries:0,materials:0};
 controls.addEventListener('change',()=>{projectionDirty=true;});
 const routeChecks=new WeakMap();
 let customWorker=null,customPending=null,customRequestId=0,customDefaultSingles=new Map(),customDrafts=new Map();
 const customEdit={active:false,waypoints:[],waypointAgls:[],nodes:[],defaultAgl:30,applied:false,renderedCount:-1,pointer:null,scene:'recon',planId:null};
 const setMobileStatus=(text,tone='')=>{const status=$('task3-mobile-status');status.textContent=text;status.dataset.tone=tone;};
 const parseThreatList=value=>String(value).split(/[,，\s]+/).filter(Boolean).map(Number);
function renderThreatConfig(){
  const key=$('task3-threat').value,config=threatConfigs[key];if(!config)return;
  const single=key==='single',custom=single&&report?.threatsByPlan?.[plan?.id]?.single?.custom,count=$('task3-threat-count');
  $('task3-custom-route').hidden=key!=='single';
  count.readOnly=single;count.max=single?'1':'128';
  count.value=single?1:config.count;$('task3-threat-azimuths').value=config.azimuthsDeg.join(',');$('task3-threat-agl').value=config.aglM.join(',');$('task3-threat-speed').value=config.speedMps;
  $('task3-threat-azimuths').disabled=!!custom;
  $('task3-threat-speed').readOnly=!!custom;$('task3-threat-agl').readOnly=!!custom;
  if(custom){
   const record=report.threatsByPlan[plan.id].single;
   if(record.config){
    $('task3-threat-speed').value=record.config.speedMps;
    $('task3-threat-agl').value=(record.config.waypointAglM??record.config.aglM).join(',');
   }
   const state=playbackAvailability(record);
   $('task3-threat-coordinate-hint').textContent=state.status==='route-conflict'?state.message:'当前方案已选用自定义轨迹，主页按这份记录的时间和高度播放。';
   return;
  }
  $('task3-threat-coordinate-hint').textContent=(single?'单机单点入侵固定为1架目标，只设置一个来向和一个离地高度。':'多个角度、高度用逗号分隔。')+'以核心目标正北为0°，顺时针增加。自动航线从部署范围外1公里飞向核心，穿过核心至对称位置，超出地图时截至边界；手绘轨迹保留原路径。高度为离地高度，速度为轨迹标称速度。修改参数后请重新生成方案。';
}
function saveThreatConfigForm(){
  const key=$('task3-threat').value,azimuthsDeg=parseThreatList($('task3-threat-azimuths').value),aglM=parseThreatList($('task3-threat-agl').value);
  if(key==='single'&&report?.threatsByPlan?.[plan?.id]?.single?.custom)return;
  if(key==='single')$('task3-threat-count').value=1;
  threatConfigs[key]={...threatConfigs[key],count:key==='single'?1:Number($('task3-threat-count').value),directions:azimuthsDeg.length,azimuthsDeg,aglM,speedMps:Number($('task3-threat-speed').value)};
}
function resolveThreatConfigs(){saveThreatConfigForm();return Object.fromEntries(Object.keys(THREAT_SCENARIOS).map(key=>[key,normalizeThreatConfig(key,threatConfigs[key])]));}
 function setCustomStatus(text,tone=''){ce$('task3-custom-status').textContent=text;ce$('task3-custom-status').dataset.tone=tone;}
 function syncCustomEditor(){
  app.classList.toggle('task3-custom-editing',customEdit.active);customEditPanel.hidden=!customEdit.active;customEditPanel.dataset.pending=String(!!customPending);
  ce$('task3-custom-count').textContent=String(customEdit.waypoints.length);
  ce$('task3-custom-complete').disabled=!!customPending;
  for(const input of ce$('task3-custom-agls').querySelectorAll('input'))input.disabled=!!customPending;
  if(customEdit.renderedCount!==customEdit.waypoints.length){
   const rows=customEdit.waypoints.map((point,index)=>{
    const label=document.createElement('label');label.textContent=`节点 ${index+1} · AGL / m`;
    const input=document.createElement('input');input.type='number';input.min='0';input.max='100';input.step='1';input.dataset.waypointAgl=String(index);input.value=String(customEdit.waypointAgls[index]??'');input.setAttribute('aria-label',`节点 ${index+1} 离地高度`);label.append(input);return label;
   });
   ce$('task3-custom-agls').replaceChildren(...rows);customEdit.renderedCount=customEdit.waypoints.length;
   for(const input of ce$('task3-custom-agls').querySelectorAll('input'))input.disabled=!!customPending;
  }
 }
 function disposeCustomEditVisuals(){
  for(const child of [...customEditLayer.children]){child.traverse(object=>{if(object.isSprite){object.material.map?.dispose();object.material.dispose();return;}object.geometry?.dispose();if(Array.isArray(object.material))object.material.forEach(material=>material.dispose());else object.material?.dispose();});customEditLayer.remove(child);}
  customEditLayer.visible=false;
 }
 function drawCustomEdit(){
  disposeCustomEditVisuals();if(!customEdit.active&&!customEdit.applied)return;
  const records=customEdit.nodes.length?customEdit.nodes:customEdit.waypoints.map(([x,,z],index)=>{const groundM=threatGroundAt?.(x,z)??0,aglM=customEdit.waypointAgls[index];return {position:[x,groundM+(Number.isFinite(aglM)?aglM:0),z],groundM,aglM,source:'user',automatic:false,userIndex:index+1};});
  const points=records.map(record=>new THREE.Vector3(...record.position));
  const bases=records.map((record,index)=>new THREE.Vector3(record.position[0],record.groundM??threatGroundAt?.(record.position[0],record.position[2])??0,record.position[2]));
  const guides=bases.flatMap((p,i)=>[p,points[i]]);
  if(guides.length)customEditLayer.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(guides),new THREE.LineBasicMaterial({color:0xa5d9ff,depthTest:false})));
  if(bases.length>1)customEditLayer.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(bases),new THREE.LineBasicMaterial({color:0xa5d9ff,depthTest:false})));
  for(const [index,point] of points.entries()){
   const record=records[index],automatic=!!record.automatic,marker=new THREE.Mesh(automatic?new THREE.BoxGeometry(16,16,16):new THREE.SphereGeometry(12,12,8),new THREE.MeshBasicMaterial({color:automatic?0x69e2bd:0xff342e,depthTest:false}));
   marker.position.copy(point);marker.renderOrder=68;marker.name=automatic?`Custom_Auto_${index+1}`:`Custom_Waypoint_${record.userIndex??index+1}`;marker.userData={customWaypoint:true,customUserWaypoint:!automatic,index,source:record.source,automatic,aglM:record.aglM};customEditLayer.add(marker);
  }
  if(points.length>1){const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),new THREE.LineBasicMaterial({color:0xff443d,transparent:true,opacity:.95,depthTest:false}));line.renderOrder=67;line.name='Custom_Waypoint_Connections';line.userData.customConnection=true;customEditLayer.add(line);}
  customEditLayer.visible=true;customEditLayer.userData.scene=customEdit.scene;syncCustomEditor();updateDiagnostics();
 }
 ce$('task3-custom-agls').addEventListener('input',event=>{
  const input=event.target.closest('input[data-waypoint-agl]');if(!input)return;
  const index=Number(input.dataset.waypointAgl);customEdit.waypointAgls[index]=input.value.trim()===''?NaN:Number(input.value);customEdit.nodes=[];customEdit.applied=false;
  drawCustomEdit();setCustomStatus('节点高度已修改，请重新完成计算。');
 });
 function cancelCustomRequest(){
  customRequestId++;customPending=null;
  if(customWorker){customWorker.terminate();customWorker=null;}
 }
 function resetCustomEditing(){
  cancelCustomRequest();customEdit.active=false;customEdit.pointer=null;customEdit.waypoints=[];customEdit.waypointAgls=[];customEdit.nodes=[];customEdit.applied=false;customEdit.renderedCount=-1;customEdit.planId=null;
  if(renderer.domElement.dataset.buildingSelecting!=='true')renderer.domElement.style.cursor='';disposeCustomEditVisuals();syncCustomEditor();
 }
 function enterCustomEditor(){
  stopBuildingSelection();
  if(threatKey()!=='single')return;
  deviceHover.closePin();resetCustomEditing();window.__ac8DeploymentMenu?.close?.();
  const current=report?.threatsByPlan?.[plan?.id]?.single,configured=current?.custom?current.config?.waypointAglM??current.config?.aglM:threatConfigs.single.aglM,defaultAgl=Number(configured?.[0]);customEdit.defaultAgl=Number.isFinite(defaultAgl)?defaultAgl:30;
  const draft=customDrafts.get(plan?.id);
  if(draft){
   customEdit.waypoints=draft.waypoints.map(point=>[...point]);
   customEdit.waypointAgls=[...draft.aglM];
   customEdit.defaultAgl=Number.isFinite(draft.aglM[0])?draft.aglM[0]:customEdit.defaultAgl;
  }
  const mainToggle=$('ac8-main-menu-toggle');if(mainToggle?.getAttribute('aria-expanded')!=='false')mainToggle?.click();
  pauseThreatSimulation();customEdit.active=true;customEdit.scene=task3SceneKey;customEdit.planId=plan?.id??null;mapActive=true;updateLayerVisibility();
  renderer.domElement.style.cursor='crosshair';setCustomStatus(report&&plan?'请在当前地图单击至少两个不同位置，完成后后台计算自定义帧。':'可以编辑路点；完成计算前请先生成部署方案。');drawCustomEdit();
 }
 function customSurfaceAt(clientX,clientY){
  const activeModel=getActiveModel?.();if(!activeModel?.ground)return null;
  const rect=renderer.domElement.getBoundingClientRect();if(!rect.width||!rect.height)return null;
  const ray=new THREE.Raycaster();ray.setFromCamera(new THREE.Vector2((clientX-rect.left)/rect.width*2-1,-(clientY-rect.top)/rect.height*2+1),camera);ray.firstHitOnly=true;
  return ray.intersectObjects([activeModel.buildings,activeModel.ground].filter(Boolean))[0]??null;
 }
 renderer.domElement.addEventListener('pointerdown',event=>{
  if(!customEdit.active||customPending||event.button!==0)return;
  customEdit.pointer={id:event.pointerId,x:event.clientX,y:event.clientY,dragged:false};
 },true);
 renderer.domElement.addEventListener('pointermove',event=>{
  const down=customEdit.pointer;if(!customEdit.active||!down||down.id!==event.pointerId)return;
  if(Math.hypot(event.clientX-down.x,event.clientY-down.y)>5)down.dragged=true;
 },true);
 renderer.domElement.addEventListener('pointerup',event=>{
  const down=customEdit.pointer;customEdit.pointer=null;
  if(!customEdit.active||customPending||event.button!==0||!down||down.id!==event.pointerId||down.dragged||Math.hypot(event.clientX-down.x,event.clientY-down.y)>5)return;
  if(customEdit.scene!==task3SceneKey){resetCustomEditing();return;}
  const hit=customSurfaceAt(event.clientX,event.clientY);if(!hit){setCustomStatus('未选中当前模型的建筑或地表，请重新单击。','warning');return;}
  // 不可拦截 pointerup：OrbitControls 在 document 上监听 pointerup 来结束旋转，
  // 若在此吞掉事件，轨道控制器会停留在旋转状态，松开左键后镜头仍随鼠标移动。
  customEdit.waypoints.push(hit.point.toArray());customEdit.waypointAgls.push(customEdit.defaultAgl);customEdit.nodes=[];customEdit.applied=false;drawCustomEdit();setCustomStatus(customEdit.waypoints.length<2?'再单击一个不同位置后即可完成。':`已输入 ${customEdit.waypoints.length} 个路点，可继续加点、编辑各节点高度或完成计算。`);
 },true);
 renderer.domElement.addEventListener('pointercancel',()=>{customEdit.pointer=null;},true);
 ce$('task3-custom-complete').onclick=()=>completeCustomRoute();
 ce$('task3-custom-clear').onclick=()=>{if(!customEdit.active)return;cancelCustomRequest();customEdit.waypoints=[];customEdit.waypointAgls=[];customEdit.nodes=[];customEdit.applied=false;drawCustomEdit();setCustomStatus('已清除未提交的路点，请重新单击至少两个位置。');};
 ce$('task3-custom-cancel').onclick=()=>{resetCustomEditing();setStatus('已取消自定义轨迹编辑，已生成方案保持不变。');updateDiagnostics();};
 $('task3-custom-route').onclick=enterCustomEditor;
 function restoreDefaultSingle(){
  resetCustomEditing();if(!report||!plan)return false;
  const baseline=customDefaultSingles.get(plan.id);if(!baseline){setStatus('当前单机威胁已使用默认单机航线结果。');updateDiagnostics();return false;}
  report.threatsByPlan??={};report.threatsByPlan[plan.id]??={};report.threatsByPlan[plan.id].single=structuredClone(baseline);
  if(report.recommendedId===plan.id)report.threats={...report.threats,single:report.threatsByPlan[plan.id].single};
  threatConfigs.single=structuredClone(baseline.config??report.settings.threatConfigs.single);
  resetThreatVisuals();renderThreatConfig();setStatus('已恢复默认单机航线；多方向和蜂群结果保持不变。');updateDiagnostics();return true;
 }
 function failCustomRequest(requestId,text){
  if(!customPending||customPending.id!==requestId)return;
  cancelCustomRequest();customEdit.nodes=[];customEdit.applied=false;drawCustomEdit();
  const match=/第 (\d+) 段/.exec(text),index=match?Number(match[1])-1:-1;
  const markers=customEditLayer.children.filter(child=>child.userData.customUserWaypoint);
  if(markers[index]&&markers[index+1]){
   const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints([markers[index].position,markers[index+1].position]),new THREE.LineBasicMaterial({color:0xffc400,depthTest:false}));line.renderOrder=70;customEditLayer.add(line);
  }
  syncCustomEditor();setCustomStatus(`自定义帧计算失败：${friendlyError(text)}。路点已保留，可调整后重试。`,'error');setStatus(`自定义单机威胁计算失败：${friendlyError(text)}`,'error');updateDiagnostics();
 }
 function getCustomWorker(){
  if(customWorker)return customWorker;
  const instance=new Worker(new URL('./worker.js',import.meta.url),{type:'module'});customWorker=instance;
  instance.onmessage=({data})=>{
   if(instance!==customWorker)return;
   const pending=customPending;
   if(data.type==='custom-single-threat-result'){
    if(!pending||data.requestId!==pending.id)return;
    const result=data.result,valid=report===pending.report&&plan===pending.plan&&!busy&&!constraintsInvalid&&task3SceneKey===pending.scene&&report.requestId===pending.reportRequestId&&data.sceneKey===pending.scene&&data.reportRequestId===pending.reportRequestId&&plan.id===pending.planId&&result?.planId===pending.planId&&result?.scenarioKey==='single'&&result.single?.frames?.length;
    if(!valid){resetCustomEditing();setStatus('方案或场景已变化，旧自定义计算结果未应用。','warning');updateDiagnostics();return;}
    customPending=null;routeChecks.set(result.single,'');
    report.threatsByPlan??={};report.threatsByPlan[plan.id]??={};report.threatsByPlan[plan.id].single=result.single;
    if(report.recommendedId===plan.id)report.threats={...report.threats,single:result.single};
    customEdit.nodes=structuredClone(result.single.routes[0].nodes??[]);customEdit.applied=true;customEdit.active=false;customEdit.pointer=null;
    if(renderer.domElement.dataset.buildingSelecting!=='true')renderer.domElement.style.cursor='';
    drawCustomEdit();resetThreatVisuals();renderThreatConfig();
    const sim=$('ac8-sim-scenario');if(sim)sim.value='single';
    publishSimulation();updateDiagnostics();
    setStatus('自定义单机轨迹已保存并同步到主页面“仿真模拟 → 单机单点入侵”。');
   }else if(data.type==='error'&&data.operation==='custom-single-threat')failCustomRequest(data.requestId,data.message);
  };
  instance.onerror=event=>{if(instance!==customWorker)return;event.preventDefault?.();if(customPending)failCustomRequest(customPending.id,event.message||'后台自定义计算失败');};
  return instance;
 }
 function completeCustomRoute(){
  if(!customEdit.active||customPending)return;
  if(customEdit.scene!==task3SceneKey){resetCustomEditing();return;}
  if(!report||!plan){setCustomStatus('请先在“推演输入 → 方案生成”中生成方案，再完成自定义帧计算。','warning');return;}
  if(customEdit.waypoints.length<2){setCustomStatus('至少需要两个不同有效路点，请继续在当前地图单击。','warning');return;}
  let aglM,speedMps;
  try{aglM=customEdit.waypointAgls.map(Number);speedMps=Number($('task3-threat-speed').value);if(aglM.length!==customEdit.waypoints.length||aglM.some(value=>!Number.isFinite(value)||value<0||value>100))throw Error('每个自定义路点的离地高度范围均为 0 至 100 米');if(!Number.isFinite(speedMps)||speedMps<=0||speedMps>100)throw Error('自定义速度范围为大于 0 且不超过 100 米/秒');}catch(error){setCustomStatus(`无法计算：${friendlyError(error.message)}`,'error');return;}
  const baseline=report.threatsByPlan?.[plan.id]?.single??(report.recommendedId===plan.id?report.threats?.single:null);
  if(baseline&&!baseline.custom&&!customDefaultSingles.has(plan.id))customDefaultSingles.set(plan.id,structuredClone(baseline));
  const draft={waypoints:customEdit.waypoints.map(point=>[...point]),aglM:[...aglM],speedMps};
  customDrafts.set(plan.id,draft);
  const requestId=++customRequestId;
  customPending={id:requestId,plan,report,planId:plan.id,scene:task3SceneKey,reportRequestId:report.requestId,...draft};
  customEdit.planId=plan.id;customEdit.nodes=[];customEdit.applied=false;customEdit.active=false;customEdit.pointer=null;syncCustomEditor();
  const condition=report.conditions?.[0]??{};
  const input={plan,waypoints:draft.waypoints,aglM:draft.aglM,speedMps,target:{...report.target,...condition.target},environment:{...report.environment,...condition.environment},core:report.sampling.bounds.core,coreRadius:report.settings.coreRadius,interval:2};
  setStatus('自定义单机轨迹已保存，后台计算中；完成后自动同步到主页面。');updateDiagnostics();
  try{getCustomWorker().postMessage({type:'custom-single-threat',site:getSite?.()??null,requestId,reportRequestId:report.requestId,baseURL:new URL('./',location.href).href,input});}
  catch(error){failCustomRequest(requestId,error.message);}
 }
 function restoreMobileRepair(){
  if(!report||!plan)return false;const snapshot=mobileSnapshots.get(plan.id);if(!snapshot)return false;
  restoreMobileRepairSnapshot(report,snapshot);mobileSnapshots.delete(plan.id);plan=snapshot.plan;run=originalRun;return true;
 }
 const conditionIndex=()=>report?report.conditions.findIndex(c=>c.id===$('task3-condition').value):0;
 function deviceHoverDetails({deviceId,deployment}){
  const device=deviceById.get(deviceId);if(!device||!report)return null;
  const display=deviceDisplay.details(deviceId),site=device.deployment??deployment,condition=report.conditions[conditionIndex()];
  const contribution=plan.coverageContributions?.[deviceId]?.find(row=>row.condition===condition?.id),total=plan.metrics.find(row=>row.condition===condition?.id)?.total;
  const coverage=contribution?`覆盖 ${contribution.coveredSamples}${Number.isFinite(total)?`/${total}`:''} 个采样；独立覆盖 ${contribution.independentSamples} 个`:'未提供';
  return {title:display?.displayName??'未提供',rows:[
   {label:'中文类型',value:display?.typeName??'未提供'},{label:'型号',value:display?.modelName??'未提供'},
   {label:'东坐标',value:formatCoordinate(device.position?.[0])},{label:'北坐标',value:formatCoordinate(Number.isFinite(device.position?.[2])?-device.position[2]:null)},{label:'上坐标',value:formatCoordinate(device.position?.[1])},
   {label:'部署位置',value:typeof site==='string'?site:site?.name??site?.location??'未提供'},{label:'部署方式',value:typeof site==='object'?site?.installation??site?.method??'未提供':'未提供'},
   {label:'适用工作频段',value:formatWorkingBand(device)},{label:`覆盖贡献 · ${condition?.name??'当前工况'}`,value:coverage},{label:'该设备 EMC 状态',value:formatDeviceEmc(report.emc?.[plan.id],deviceId)},
  ]};
 }
 const playbackBar=app.querySelector('#ac8-simulation-bar');
 const deviceHover=createDeviceHover({
  canvas:renderer.domElement,camera,controls,getTargets:()=>deviceMeshes,getDetails:deviceHoverDetails,
  isEnabled:()=>!panel.hidden&&!busy&&layer.visible,
  pinActions:{
   canPin:()=>!customEdit.active&&!buildingSelector.active,
   getBottom:()=>playbackBar&&getComputedStyle(playbackBar).pointerEvents!=='none'?playbackBar.getBoundingClientRect().top-8:undefined,
   getObstacle:()=>deviceDemo.obstacle,
   locate:target=>focus(target.userData.actualPosition,450),
   simulate:target=>{void deviceDemo.start(target.userData.deviceId);},
   onChange(){if(window.task3Diagnostics)window.task3Diagnostics.pinnedDeviceId=deviceHover.pinnedDeviceId;},
  },
 });
 const deviceDemo=createTask3DeviceDemo({
  host:view,scene,camera,controls,renderer,getActiveModel,focus,toast,
  onChange(){deviceHover.layoutPin();updateDiagnostics();},
  getInputs:id=>({device:deviceById.get(id),report,name:deviceDisplay.nameOf(id)}),
  holdLayers(){
   sensors.stopDemo();setThreatTracking(false);pauseThreatPlayback();hideThreatHud(0);
   const markers=new Set(deviceMeshes),previous=new Map();
   for(const object of layer.children){
    if(markers.has(object))continue;
    previous.set(object,object.visible);object.visible=false;
   }
   return ()=>{for(const [object,visible] of previous)if(object.parent===layer)object.visible=visible;};
  },
 });
 function focus(position,span=700){const point=position?.isVector3?position.toArray():position;if(!Array.isArray(point)||point.length!==3)return;controls.target.fromArray(point);camera.position.fromArray(point).add(new THREE.Vector3(span*.55,span*.9,span*.75));controls.update();}
 function updateLayerVisibility(){
  layer.visible=!!report&&!!plan&&mapActive&&!mapSwitching&&!constraintsInvalid;
  if(!layer.visible){deviceHover.hide();deviceHover.closePin();}
 }
 function syncDetectedDevices(){
  for(const [id,halo] of activeHalos){
   if(playbackVisuals.detectedIds.has(id))continue;
   halo.visible=false;halo.material.opacity=0;halo.scale.setScalar(1);
   activeHalos.delete(id);changedHalos.add(id);
  }
  for(const id of playbackVisuals.detectedIds){
   if(activeHalos.has(id))continue;
   const halo=deviceMeshById.get(id)?.userData.halo;
   if(!halo)continue;
   halo.visible=true;halo.material.opacity=.78;halo.scale.setScalar(1);
   activeHalos.set(id,halo);changedHalos.add(id);
  }
 }
 function rebuildThreatGround(){threatGroundAt=null;try{threatGroundAt=getGroundAt?.()??null;}catch{}}
 function destroyLayer(){
  deviceDemo.stop();deviceHover.hide();deviceHover.closePin();resetCustomEditing();stopThreatPlayback();
  for(const child of [...layer.children]){
   child.traverse(object=>{if(object.isSprite){object.material.map?.dispose();object.material.dispose();return;}object.geometry?.dispose();if(Array.isArray(object.material))object.material.forEach(material=>material.dispose());else object.material?.dispose();});
   layer.remove(child);
  }
  blindMeshes={};deviceMeshes=[];deviceById.clear();deviceMeshById.clear();updateLayerVisibility();
 }
 function drawCommon(){
  destroyLayer();if(!report||!plan)return;
  const b=report.sampling.bounds,core=[];for(let i=0;i<=80;i++){const a=i/80*Math.PI*2;core.push([b.core[0]+Math.cos(a)*report.settings.coreRadius,b.core[1]+8,b.core[2]+Math.sin(a)*report.settings.coreRadius]);}
  layer.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(core.map(p=>new THREE.Vector3(...p))),new THREE.LineBasicMaterial({color:0xffd783,transparent:true,opacity:.7})));
  // 共址设备仅以标记小幅水平错位避免互相遮挡；详情、计算和导出始终使用设备原始坐标。
  const positionGroups=new Map();for(const [index,d] of plan.devices.entries()){const key=d.position.join(','),group=positionGroups.get(key)??[];group.push(index);positionGroups.set(key,group);}
  const markerPositions=plan.devices.map(d=>[...d.position]);
  for(const group of positionGroups.values())if(group.length>1){const radius=group.length===2?26:25/Math.sin(Math.PI/group.length);for(const [slot,index] of group.entries()){const angle=slot/group.length*Math.PI*2;markerPositions[index][0]+=Math.cos(angle)*radius;markerPositions[index][2]+=Math.sin(angle)*radius;}}
  for(const [index,d] of plan.devices.entries()){
   const display=deviceDisplay.details(d.id),deployment=d.deployment??plan.sites[index]??null,mobile=d.mobileRepair?.platform==='police-car'||deployment?.deployment==='police-car';
   const mesh=new THREE.Mesh(new THREE.SphereGeometry(22,10,7),new THREE.MeshBasicMaterial({color:COLORS[d.type],depthTest:false,visible:!mobile}));
   // Keep the same picking area and halo transform as other devices.
   if(mobile)mesh.add(policeMarker().marker);
   mesh.position.fromArray(markerPositions[index]);mesh.name=deviceDisplay.nameOf(d.id);mesh.userData={deviceId:d.id,deviceType:d.type,deployment,actualPosition:[...d.position],displayName:display.displayName,typeName:display.typeName,modelName:display.modelName,isMobile:mobile};
   const halo=new THREE.Mesh(new THREE.RingGeometry(32,43,24),new THREE.MeshBasicMaterial({color:0xff675b,transparent:true,opacity:.8,depthTest:false,side:THREE.DoubleSide}));halo.visible=false;mesh.add(halo);mesh.userData.halo=halo;layer.add(mesh);deviceMeshes.push(mesh);
   halo.material.opacity=0;deviceById.set(d.id,d);deviceMeshById.set(d.id,mesh);
  }
  drawBlindCoverage();updateLayerVisibility();
 }
 function drawBlindCoverage(){
  for(const {mesh} of Object.values(blindMeshes)){
   layer.remove(mesh);mesh.geometry.dispose();mesh.material.dispose();
  }
  blindMeshes={};
  // 盲区点：按类别分 InstancedMesh，图例开关控制可见性
  const rows=report.blindspots[plan.id]??[],row=rows[conditionIndex()]??rows[0];
  const byCat={};for(const p of row?.points??[])(byCat[p.category]??=[]).push(p);
  for(const [cat,points] of Object.entries(byCat)){
   const mesh=new THREE.InstancedMesh(new THREE.SphereGeometry(15,6,4),new THREE.MeshBasicMaterial({color:BLIND_COLORS[cat],depthTest:false,transparent:true,opacity:.85}),points.length);
   const m4=new THREE.Matrix4();points.forEach((p,i)=>{m4.makeTranslation(...p.position);mesh.setMatrixAt(i,m4);});
   mesh.visible=app.querySelector(`input[data-category="${cat}"]`)?.checked??true;layer.add(mesh);blindMeshes[cat]={mesh,points};
  }
  renderBlindList(row);renderBlindCompare();
 }
 function renderBlindList(row){
  const counts=row?.stats.byCategory??{};for(const [key] of Object.entries(BLIND_CATEGORIES)){const el=app.querySelector(`b[data-count="${key}"]`);if(el)el.textContent=counts[key]?` ${counts[key]}`:' 0';}
  const list=$('task3-blind-list');list.replaceChildren();
  if(!row?.points?.length){list.insertAdjacentHTML('beforeend','<p class="task3-empty">当前工况无盲区。</p>');return;}
  for(const p of row.points){const b=document.createElement('button');b.className='task3-blind-item';b.style.borderLeftColor=`#${BLIND_COLORS[p.category].toString(16).padStart(6,'0')}`;
   const cause=p.category==='gap'?`缝宽 ${p.cause.gapWidthM.toFixed(0)} m`:p.category==='shadow'?`遮挡距 ${p.cause.blockerDistanceM.toFixed(0)} m`:p.category==='lowFacade'?`贴楼 ${p.cause.distanceToFacadeM.toFixed(1)} m · 离地 ${p.agl} m`:p.category==='corner'?`距角部 ${p.cause.cornerDistanceM.toFixed(1)} m`:'不满足四类几何特征';
   b.textContent=`${BLIND_CATEGORIES[p.category]} · ${cause}`;b.onclick=()=>focus(p.position,500);list.append(b);}
 }
 function renderBlindCompare(){
  const box=$('task3-blind-compare');if(!box)return;
  if(!report||!plan){box.replaceChildren();return;}
  const ci=conditionIndex(),table=document.createElement('table');table.className='task3-table task3-blind-compare-table';
  const rows=report.plans.map(p=>{
   const stats=report.blindspots?.[p.id]?.[ci]?.stats,by=stats?.byCategory??{};
   return `<tr${p.id===plan.id?' class="selected-plan"':''}><td>${p.name}${p.id===report.recommendedId?' ★':''}${p.id===plan.id?' · 当前':''}</td><td>${stats?.total??'—'}</td>${Object.keys(BLIND_CATEGORIES).map(key=>`<td>${by[key]??0}</td>`).join('')}</tr>`;
  }).join('');
  table.innerHTML=`<thead><tr><th>方案</th><th>盲区</th>${Object.values(BLIND_CATEGORIES).map(name=>`<th>${name}</th>`).join('')}</tr></thead><tbody>${rows}</tbody>`;
  box.replaceChildren(table);
 }
 // 威胁场景播放：底部“单机单点入侵 / 多方向同步入侵 / 蜂群饱和攻击”共用。
 function threatKey(){return $('task3-threat').value;}
 const threatsForPlan=()=>recordedScenariosForPlan(report,plan?.id);
 const threatForPlan=()=>threatsForPlan()?.[threatKey()]??null;
 function threatLabel(){return THREAT_SCENARIOS[threatKey()]?.name??'威胁推演';}
 function showThreatHud(){
  if(threatHudTimer){clearTimeout(threatHudTimer);threatHudTimer=null;}
  threatHud.hidden=false;requestAnimationFrame(()=>threatHud.classList.add('is-visible'));
 }
 function hideThreatHud(delay=0){
  if(threatHudTimer)clearTimeout(threatHudTimer);
  const retract=()=>{threatHud.classList.remove('is-visible');threatHudTimer=setTimeout(()=>{if(!threatHud.classList.contains('is-visible'))threatHud.hidden=true;threatHudTimer=null;},560);};
  if(delay>0)threatHudTimer=setTimeout(retract,delay);else{threatHudTimer=null;retract();}
 }
 function setHudText(element,value){if(element.textContent!==value)element.textContent=value;}
 function updateThreatTelemetry(frame){
  hudTargetCount=frame.targets.length;hudDetectedCount=0;
  let primary=null;
  for(const target of frame.targets){
   if(!target.detectedBy.length)continue;
   primary??=target;hudDetectedCount++;
  }
  primary??=frame.targets[0];
  threatDetected=hudDetectedCount>0;
  lastThreatTelemetry=primary?flightTelemetry(primary.position,city.metadata?.ecefTransform,threatGroundAt):null;
  hudDirty=true;
 }
 function flushThreatHud(stamp,force=false){
  if(!hudDirty||(!force&&stamp-lastHudUpdate<HUD_INTERVAL_MS))return;
  hudDirty=false;lastHudUpdate=stamp;
  const telemetry=lastThreatTelemetry,coordinates=telemetry?.longitude!=null
   ?`东经 ${telemetry.longitude.toFixed(6)}° · 北纬 ${telemetry.latitude.toFixed(6)}°`:'未知';
  setHudText(hudFields.name,threatLabel());
  setHudText(hudFields.state,threatDetected?'发现目标 · 报警':hudTargetCount?'未检出':'待命');
  setHudText(hudFields.count,String(hudTargetCount));
  setHudText(hudFields.detected,String(hudDetectedCount));
  setHudText(hudFields.agl,telemetry?.agl==null?'未知':telemetry.agl.toFixed(1));
  setHudText(hudFields.coordinates,coordinates);
  const alarm=threatDetected?'alarm':'clear';
  if(threatHud.dataset.alarm!==alarm)threatHud.dataset.alarm=alarm;
  hudTimestamps.push(stamp);playbackPerf.hudUpdates++;
 }
 function installThreatFrame(){
  updateThreatTelemetry(playbackVisuals.install(threatFrameIndex));
  syncDetectedDevices();
 }
 function pauseThreatPlayback(publish=true){
  threatPlaying=false;threatLastStamp=0;threatVoice.stop();
  if(publish){flushThreatHud(performance.now(),true);updateDiagnostics();}
 }
 function stopThreatPlayback(){
  pauseThreatPlayback(false);playbackVisuals.clear();targetDiagnostics.clear();syncDetectedDevices();
  threatDuration=0;threatFrameIndex=0;threatFrameTime=0;threatDetected=false;lastThreatTelemetry=null;hudDirty=false;
  hideThreatHud(0);
 }
 function threatPlayLoop(stamp){
  playbackDiagnosticsDirty=true;
  const elapsed=threatLastStamp?Math.max(0,(stamp-threatLastStamp)/1000):0;
  threatFrameTime=Math.min(threatDuration,threatFrameTime+elapsed*threatSpeed);
  threatLastStamp=stamp;
  const measureStarted=performance.now();
  const index=advanceRecordedFrame(playbackVisuals.record.frames,threatFrameIndex,threatFrameTime);
  playbackPerf.frameAdvanceMs+=performance.now()-measureStarted;
  if(index!==threatFrameIndex){
   playbackPerf.frameAdvances+=index-threatFrameIndex;
   threatFrameIndex=index;installThreatFrame();
  }
  playbackVisuals.present(threatFrameTime);
  for(const drone of playbackVisuals.targets)for(const rotor of drone.userData.rotors)rotor.rotation.y+=elapsed*25.2;
  if(threatFrameTime>=threatDuration){
   pauseThreatPlayback(false);hideThreatHud(1500);
  }else threatVoice.update(threatDetected,lastThreatTelemetry);
 }
 function prepareThreatPlayback(record){
  if(playbackVisuals.record!==record)stopThreatPlayback();
  playbackVisuals.prepare(record,deviceById);
  threatDuration=recordedDuration(record);
 }
 function beginThreatPlayback(){
  const record=threatForPlan();
  if(playbackAvailability(record).status!=='ready')return false;
  if(threatPlaying&&playbackVisuals.record===record)return true;
  if(customEdit.active)resetCustomEditing();
  prepareThreatPlayback(record);
  if(threatFrameTime>=threatDuration){threatFrameTime=0;threatFrameIndex=0;}
  const {geometries,materials}=playbackVisuals.allocations;
  playbackAllocationStart.geometries=geometries;playbackAllocationStart.materials=materials;
  playbackPerf.frameAdvances=0;playbackPerf.frameAdvanceMs=0;
  showThreatHud();installThreatFrame();playbackVisuals.present(threatFrameTime);flushThreatHud(performance.now(),true);
  threatPlaying=true;threatLastStamp=0;threatVoice.update(threatDetected,lastThreatTelemetry);
  updateDiagnostics();return true;
 }
 function selectThreatScenario(key){
  if(!THREAT_SCENARIOS[key])return;
  const changed=key!==threatKey();if(changed)resetCustomEditing();
  $('task3-threat').value=key;renderThreatConfig();
  if(changed||playbackVisuals.record!==threatForPlan())resetThreatVisuals();else pauseThreatSimulation();
  updateDiagnostics();
 }
 function startThreatSimulation(key){
  if(!THREAT_SCENARIOS[key])key='single';
  const availability=playbackAvailability(threatsForPlan()?.[key]??null);
  if(availability.blocked){pendingThreatKey=null;setStatus(availability.message,'warning');return false;}
  if(key!==threatKey())stopThreatPlayback();
  if(key!=='single')resetCustomEditing();
  $('task3-threat').value=key;renderThreatConfig();
  mapActive=true;updateLayerVisibility();
  if(availability.status==='no-plan'){
   threatVoice.stop();threatDetected=false;lastThreatTelemetry=null;
   pendingThreatKey=key;threatFrameIndex=0;threatFrameTime=0;showThreatHud();
   th$('threat-name').textContent=THREAT_SCENARIOS[key].name;th$('threat-live-state').textContent='等待方案生成';th$('threat-count').textContent='—';th$('threat-detected').textContent='—';th$('threat-agl').textContent='—';th$('threat-coordinates').textContent='—';threatHud.dataset.alarm='clear';
   setStatus(availability.message,'warning');toast?.(availability.message,{tone:'info'});
   return false;
  }
  pendingThreatKey=null;
  return beginThreatPlayback();
 }
 function pauseThreatSimulation(){if(!threatPlaying){pendingThreatKey=null;hideThreatHud(0);}pauseThreatPlayback();}
 function playbackAvailability(record=threatForPlan()){
  if(record?.custom&&!mapSwitching){
   if(!routeChecks.has(record)){
    try{const active=getActiveModel?.();routeChecks.set(record,recordedConflict(record,active?.buildings?.isMesh&&active.ground?.isMesh?createSceneQuery(active):null));}
    catch{routeChecks.set(record,'当前地图的轨迹校验未通过。');}
   }
   if(routeChecks.get(record))return {status:'route-conflict',blocked:true,message:routeChecks.get(record)+' 已阻止播放。'};
  }
  if(customEdit.active&&!customEdit.applied&&threatKey()==='single')return {status:'route-editing',blocked:true,message:'完成或取消自定义轨迹编辑后可播放。'};
  return resolvePlaybackAvailability({
   custom:!!getSite?.()?.custom,mapSwitching,selectingBuildings:buildingSelector.active,
   invalidConstraints:constraintsInvalid,deviceDemo:deviceDemo.active,busy,staleResult:playbackInvalidated||weatherMismatch(),hasPlan:!!plan,record,
  });
 }
 function getThreatPlayback(){
  const record=threatForPlan(),availability=playbackAvailability(record);
  return {...availability,enabled:availability.status==='ready',playing:threatPlaying,time:threatFrameTime,duration:recordedDuration(record),speed:threatSpeed,key:threatKey()};
 }
 function getThreatResult(){
  if(constraintsInvalid)return null;
  const threat=threatForPlan();if(!threat?.summary||!plan)return null;
  const metric=plan.metrics?.[0]??{};
  return {planId:plan.id,planName:plan.name,conditionId:threatKey(),conditionName:THREAT_SCENARIOS[threatKey()]?.name??threatKey(),deviceCount:plan.devices.length,cost:plan.cost,coverageRate:metric.coverageRate,blindRate:metric.blindRate,coreCoverageRate:metric.coreCoverageRate,detectedFraction:threat.summary.meanDetectedFraction,firstDetectionTime:threat.summary.meanFirstDetectionTime,lossEvents:threat.perTarget.reduce((sum,item)=>sum+(item.lossEvents??0),0),routeDuration:threat.frames?.at(-1)?.time??0,speed:threatSpeed,createdAt:Date.now()};
 }
 function setThreatSpeed(value){threatSpeed=Math.max(1,Number(value)||10);if(window.task3Diagnostics)window.task3Diagnostics.threatSpeed=threatSpeed;}
 function setThreatProgress(value){
  const record=threatForPlan();if(playbackAvailability(record).status!=='ready')return;
  pauseThreatPlayback(false);prepareThreatPlayback(record);showThreatHud();
  threatFrameTime=Math.max(0,Math.min(1,Number(value)/1000||0))*threatDuration;
  threatFrameIndex=seekRecordedFrame(record.frames,threatFrameTime);
  installThreatFrame();flushThreatHud(performance.now(),true);updateDiagnostics();
 }
 function setThreatTracking(enabled){
  threatTracking=enabled;
  th$('threat-track').setAttribute('aria-pressed',String(enabled));
  th$('threat-track').textContent=enabled?'停止跟踪':'跟踪目标';
  if(enabled&&playbackVisuals.targets[0])focus(playbackVisuals.targets[0].position,1600);
 }
 th$('threat-track').onclick=()=>setThreatTracking(!threatTracking);
 function renderMobileNotes(){
  const notes=$('task3-plan-mobile-notes');
  notes.replaceChildren();
  for(const item of report.plans){
   const section=document.createElement('section');
   section.className='task3-mobile-note';section.dataset.planId=item.id;section.hidden=item.id!==plan.id;
   const title=document.createElement('strong'),body=document.createElement('p');
   title.textContent=item.name.split(' · ')[0]+' · 警车部署说明';
   body.textContent='普通设备计入原方案。警车是本方案的可选追加项，费用单列，不改变原排名。切换方案后需重新启用。';
   const note=document.createElement('p');
   note.textContent='补盲只统计当前工况下新增覆盖的采样点，未覆盖的点仍计为盲区。日常调度中，曾经到访的点不一定在同一时刻全部覆盖。即使剩余点为零，也只代表本次采样结果。';
   section.append(title,body,note);
   if(item.derivation?.message){
    const result=document.createElement('p');result.textContent=item.derivation.message;section.append(result);
   }
   notes.append(section);
   if(item.id===plan.id)$('task3-mobile-note').replaceChildren(...[title,body,note].map(node=>node.cloneNode(true)));
  }
 }
 function renderPlans(){
  renderMobileNotes();
  const t=report.comparison,table=document.createElement('table');table.className='task3-table';
  table.innerHTML=`<thead><tr><th>精简版导出</th><th>排名</th><th>方案</th><th>设备</th><th>覆盖完整性</th><th>盲区占比</th><th>成本*</th><th>可行性</th><th>EMC</th><th>得分</th></tr></thead>`;
  const tbody=document.createElement('tbody');
  for(const r of t.rows){const tr=document.createElement('tr');if(r.id===report.recommendedId)tr.classList.add('recommended');if(r.id===plan.id)tr.classList.add('selected-plan');const emc=mobileSnapshots.get(r.id)?.emc??report.emc[r.id];
   tr.innerHTML=`<td><input type="checkbox" data-brief-plan-id="${r.id}" aria-label="精简版导出：${r.name}"${briefPlanIds.has(r.id)?' checked':''}></td><td>${r.rank}</td><td>${r.name}${r.id===report.recommendedId?' ★':''}${r.id===plan.id?' · 当前':''}</td><td>${r.deviceCount}</td><td>${percent(r.coverage)}</td><td>${percent(r.blindRatio)}</td><td>${r.cost.toFixed(1)}</td><td>${r.feasibility.toFixed(2)}</td><td>${VERDICT[emc.verdict]}</td><td>${r.score.toFixed(3)}</td>`;
   tbody.append(tr);}
  table.append(tbody);$('task3-plans-table').replaceChildren(table);
  $('task3-plans-table').insertAdjacentHTML('beforeend','<p class="hint task3-one-line">* 相对成本单位，非人民币报价。</p><p id="task3-brief-selection-status" class="hint" role="status"></p>');
  updateBriefSelectionStatus();
  $('task3-plan').replaceChildren(...report.plans.map(p=>new Option(`${p.name}${p.derivation?' + 移动补盲':''} · ${p.devices.length} 台`,p.id,false,p.id===plan.id)));
  const s=report.scoring.plans.find(r=>r.id===plan.id),m=plan.metrics[conditionIndex()],derived=plan.derivation;
  $('task3-plan-detail').innerHTML='';const rows=[['当前工况采样覆盖',`${m.covered}/${m.total} · ${percent(m.coverageRate)}`],['采样盲区占比',percent(m.blindRate)],['核心区覆盖 / 二重覆盖',`${percent(m.coreCoverageRate)} / ${percent(m.coreRedundantRate)}`],[derived?'原方案施工可行性代理':'施工可行性代理',s.indicators.feasibility.toFixed(3)],['EMC 结论',`${VERDICT[report.emc[plan.id].verdict]}（严重 ${report.emc[plan.id].counts.fail} · 提示 ${report.emc[plan.id].counts.warning}）`]];
  if(derived)rows.push(['派生状态',`原方案 + 警车移动补盲 · 新增 ${derived.addedDeviceCount} 台`],['成本口径',`${derived.baseCost.toFixed(1)} + ${derived.addedCost.toFixed(1)} = ${derived.totalCost.toFixed(1)} 相对单位（后加，不参与原排名）`]);
  else rows.push(['方案成本',`${plan.cost.toFixed(1)} 相对单位`]);
  for(const [k,v] of rows){const d=document.createElement('div');d.className='sensor-metric';d.innerHTML=`<span>${k}</span><strong>${v}</strong>`;$('task3-plan-detail').append(d);}
  const devices=document.createElement('table');devices.className='task3-table task3-device-table';devices.innerHTML='<thead><tr><th>设备</th><th>类型</th><th>型号</th><th>部署</th></tr></thead>';
  const deviceRows=document.createElement('tbody');for(const [index,entry] of deviceDisplay.entries.entries()){const tr=document.createElement('tr'),mobile=plan.devices[index].mobileRepair?.platform==='police-car';tr.innerHTML=`<td><label class="task3-device-choice"><input type="checkbox">${entry.displayName}</label></td><td>${entry.typeName}</td><td></td><td>${mobile?'警车移动部署':'原方案'}</td>`;tr.cells[2].textContent=entry.modelName;const checkbox=tr.querySelector('input');checkbox.dataset.deviceId=plan.devices[index].id;checkbox.setAttribute('aria-label',`选择 ${entry.displayName} 部署解释`);checkbox.checked=selectedDevices.has(plan.devices[index].id);deviceRows.append(tr);}devices.append(deviceRows);$('task3-device-list').replaceChildren(devices);
  for(const id of selectedDevices)if(!plan.devices.some(d=>d.id===id))selectedDevices.delete(id);updateExplanationButton();
  const threatBox=$('task3-threat-summary');threatBox.replaceChildren();
  const threatRows=Object.entries(report.threatsByPlan?.[plan.id]??{}).filter(([,record])=>record?.summary);
  if(!threatRows.length)threatBox.textContent='当前方案尚未运行威胁推演，不生成威胁结果截图。';
  else{
   const table=document.createElement('table');table.className='task3-table';table.innerHTML='<thead><tr><th>场景</th><th>目标</th><th>平均检出</th><th>最差帧</th><th>首次发现/s</th><th>容量溢出</th></tr></thead>';
   const body=document.createElement('tbody');for(const [key,record] of threatRows){const s=record.summary,tr=document.createElement('tr');tr.innerHTML=`<td>${THREAT_SCENARIOS[key]?.name??key}</td><td>${s.targetCount??'—'}</td><td>${percent(s.meanDetectedFraction??0)}</td><td>${percent(s.minDetectedFraction??0)}</td><td>${s.meanFirstDetectionTime?.toFixed?.(2)??'—'}</td><td>${s.overflowEvents??0}</td>`;body.append(tr);}
   table.append(body);threatBox.append(table);
  }
 }
 function renderEmc(){
  const e=report.emc[plan.id],box=$('task3-emc');box.replaceChildren();
  const banner=document.createElement('div');banner.className=`task3-emc-banner ${e.verdict}`;banner.textContent=e.text;box.append(banner);
  renderEmcReview(box,e,EMC_KIND,deviceDisplay);
  if(e.conflicts.length){const t=document.createElement('table');t.className='task3-table';t.innerHTML='<thead><tr><th>设备对</th><th>类型</th><th>严重度</th><th>距离/m</th><th>建议</th></tr></thead>';const tb=document.createElement('tbody');
   for(const c of e.conflicts){const tr=document.createElement('tr');tr.innerHTML=`<td>${deviceDisplay.nameOf(c.a)} ↔ ${deviceDisplay.nameOf(c.b)}</td><td>${EMC_KIND[c.kind]??c.kind}</td><td>${EMC_SEVERITY[c.severity]??c.severity}</td><td>${formatEmcDistance(c.distanceM)}</td><td>${c.recommendation}</td>`;tb.append(tr);}t.append(tb);box.append(t);
  }
  box.insertAdjacentHTML('beforeend','<p class="hint task3-one-line">电磁兼容为工程代理规则，非频谱合规认证。</p>');
  const fixStatus=document.createElement('p');fixStatus.className='hint';fixStatus.id='task3-warning-fix-status';fixStatus.setAttribute('role','status');
  fixStatus.textContent=plan.derivation?'警车补盲结果，取消后可调整固定设备。':'';box.append(fixStatus);
  const fix=document.createElement('button');fix.type='button';fix.id='task3-repair-warnings';fix.className='task3-emc-fix';fix.textContent='修复电磁兼容提示问题';box.append(fix);
  fix.disabled=busy||constraintsInvalid||scheduler.getState().staleResult||!!plan.derivation||!e.counts.warning||!!e.remediation?.warningReview;
  fix.onclick=()=>{if(!fix.disabled)scheduler.start('修复当前方案提示');};
 }
 function planChatStatus(requestState){
  if(mapSwitching)return 'switching';
  if(busy)return 'working';
  if(!report||!plan)return 'none';
  return constraintsInvalid||requestState.staleResult?'stale':'ready';
 }
 function getPlanChatContext(){
  const status=planChatStatus(scheduler.getState());
  return {
   revision:report?.requestId,
   summary:createPlanChatSummary({status,report,activePlan:plan,conditionId:$('task3-condition').value,mobileSnapshots}),
   lookupDevice:status==='ready'?(question,previous)=>resolvePlanChatDevice({
    question,previous,report,activePlan:plan,activeDisplay:deviceDisplay,checkedIds:selectedDevices,
   }):null,
  };
 }
 function countRecent(timestamps,stamp){
  while(timestamps.length&&timestamps[0]<=stamp-1000)timestamps.shift();
  return timestamps.length;
 }
 function updateProjectionSnapshot(){
  camera.updateMatrixWorld();
  projectedWidth=projectionViewport.clientWidth;projectedHeight=projectionViewport.clientHeight;
  projectedCamera.copy(camera.matrixWorld);projectedLens.copy(camera.projectionMatrix);projectionDirty=false;
 }
 function projectMarker(mesh,marker){
  const point=projectionScratch.copy(mesh.position).project(camera);
  marker.x=(point.x+1)/2*projectedWidth;marker.y=(1-point.y)/2*projectedHeight;
  marker.visible=point.z>=-1&&point.z<=1&&Math.abs(point.x)<=1&&Math.abs(point.y)<=1;
  return marker;
 }
 function updateHaloDiagnostic(id){
  const marker=markersById.get(id),halo=deviceMeshById.get(id)?.userData.halo;
  if(!marker||!halo)return;
  marker.detected=playbackVisuals.detectedIds.has(id);
  marker.haloVisible=halo.visible;marker.haloOpacity=halo.material.opacity;marker.haloScale=halo.scale.x;
 }
 function publishPlaybackDiagnostics(diag,stamp){
  diag.threatPlaying=threatPlaying;diag.threatFrameIndex=threatFrameIndex;diag.threatFrameTime=threatFrameTime;diag.threatSpeed=threatSpeed;
  diag.threatRouteCount=playbackVisuals.routes.length;diag.threatDetectionSegments=playbackVisuals.segmentCount;
  const detected=playbackVisuals.detectedIds,listed=diag.detectedDeviceIds;
  if(listed.length!==detected.size||listed.some(id=>!detected.has(id))){
   listed.length=0;for(const id of detected)listed.push(id);listed.sort();
  }
  diag.threatTelemetry=lastThreatTelemetry;
  const targets=diag.threatTargets;targets.length=playbackVisuals.targets.length;
  let index=0;
  for(const mesh of playbackVisuals.targets){
   const id=mesh.userData.targetId;
   let target=targetDiagnostics.get(id);
   if(!target){target={id,position:[],quaternion:[]};targetDiagnostics.set(id,target);}
   playbackVisuals.copyRecordedPose(id,target.position,target.quaternion);targets[index++]=target;
  }
  for(const id of changedHalos)updateHaloDiagnostic(id);
  for(const id of activeHalos.keys())updateHaloDiagnostic(id);
  changedHalos.clear();
  lastDiagnosticUpdate=stamp;playbackDiagnosticsDirty=false;
  diagnosticTimestamps.push(stamp);playbackPerf.diagnosticsUpdates++;
  playbackPerf.diagnosticsUpdatesPerSecond=countRecent(diagnosticTimestamps,stamp);
  playbackPerf.hudUpdatesPerSecond=countRecent(hudTimestamps,stamp);
  if(threatPlaying){
   playbackPerf.playbackGeometryCreations=playbackVisuals.allocations.geometries-playbackAllocationStart.geometries;
   playbackPerf.playbackMaterialCreations=playbackVisuals.allocations.materials-playbackAllocationStart.materials;
  }
  playbackPerf.targetMeshCount=playbackVisuals.drones.size;
  playbackPerf.detectionLineGeometryCount=playbackVisuals.lines?1:0;
 }
 function updateLiveDiagnostics(stamp){
  const diag=window.task3Diagnostics,fleetPlaying=fleet.isPlaying();
  if(!diag||stamp-lastDiagnosticUpdate<DIAGNOSTICS_INTERVAL_MS)return;
  if(fleetPlaying)diag.fleetSchedule=fleet.getDiagnostics();
  if(!layer.visible&&!customEdit.active&&!buildingSelector.active&&!threatPlaying&&!fleetPlaying&&!playbackDiagnosticsDirty)return;
  const projectionChanged=projectionDirty||!projectedCamera.equals(camera.matrixWorld)||!projectedLens.equals(camera.projectionMatrix)||
   projectedWidth!==projectionViewport.clientWidth||projectedHeight!==projectionViewport.clientHeight;
  if(projectionChanged){
   updateProjectionSnapshot();camera.position.toArray(diag.cameraPosition);
   for(const mesh of deviceMeshes)projectMarker(mesh,markersById.get(mesh.userData.deviceId));
   for(const mesh of customEditLayer.children){
    if(!mesh.userData.customWaypoint)continue;
    const marker=projectMarker(mesh,diag.customEditor.markers[mesh.userData.index]);
    marker.visible=customEditLayer.visible&&marker.visible;
   }
  }
  if(threatPlaying||fleetPlaying||playbackDiagnosticsDirty||projectionChanged||activeHalos.size)publishPlaybackDiagnostics(diag,stamp);
 }
 function updateDiagnostics(){
  const requestState=scheduler.getState(),freshness=$('task3-result-freshness');
  updateProjectionSnapshot();
  freshness.hidden=!requestState.staleResult||!report;freshness.textContent=freshness.hidden?'':constraintsInvalid?'建筑禁部署约束已变化，旧设备已隐藏，请重新生成方案。':'当前展示为上一轮成功结果，非最新参数结果。';
  const selection=buildingSelector.diagnostics();
  const count=$('task3-building-count');
  count.textContent=buildingLoad?'正在加载当前地图的建筑明细…':buildingError||'已选择 '+selection.count+' 组 · 粉红色高亮表示禁止部署';
  $('task3-building-select').disabled=mapSwitching||!!buildingLoad;
  $('task3-building-clear').disabled=mapSwitching||!selection.count;
  const record=threatForPlan();
  const deviceMarkers=deviceMeshes.map(mesh=>{
   const {deviceId,isMobile,deployment}=mesh.userData;
   return projectMarker(mesh,{deviceId,isMobile,deployment:deployment?.deployment??null,scale:mesh.scale.x,
    detected:false,haloVisible:false,haloOpacity:0,haloScale:1});
  });
  markersById=new Map(deviceMarkers.map(marker=>[marker.deviceId,marker]));
  const diag={
   buildingSelection:selection,constraintsInvalid,selectedDeviceIds:[...selectedDevices],briefPlanIds:orderedBriefPlanIds(report,briefPlanIds),cameraPosition:camera.position.toArray(),pinnedDeviceId:deviceHover.pinnedDeviceId,deviceDemo:deviceDemo.diagnostics(),
   playbackStatus:playbackAvailability(record).status,
   ready:!!report,busy,mobilePending,version:TASK3_VERSION,plans:report?.plans.map(p=>({id:p.id,devices:p.devices.length,cost:p.cost})),recommendedId:report?.recommendedId,planId:plan?.id,blindStats:report&&plan?report.blindspots[plan.id]?.[conditionIndex()]?.stats:null,mobileRepair:report?.mobileRepair??null,emcVerdict:report&&plan?report.emc[plan.id].verdict:null,emcCounts:report&&plan?{...report.emc[plan.id].counts}:null,
   condition:$('task3-condition').value,threatScenario:threatKey(),threatDuration:recordedDuration(record),sceneKey:task3SceneKey,threatGroundAvailable:typeof threatGroundAt==='function',activeTab,activeSub,
   detectedDeviceIds:[],threatTargets:[],deviceMarkers,perf:playbackPerf,fleetSchedule:fleet.getDiagnostics(),
   requestId:requestState.requestId,reportRequestId:report?.requestId??null,layerVisible:layer.visible,mapActive,updateReason:requestState.updateReason,staleResult:requestState.staleResult,lastError:requestState.lastError,lastSuccessfulRequestId:requestState.lastSuccessfulRequestId,autoUpdatePending:requestState.pending,pendingUpdateReasons:requestState.pendingUpdateReasons,lastEquipmentSnapshot:lastRequestSnapshot?.equipmentSnapshot??report?.equipmentSnapshot??null,inputSummary:lastRequestSnapshot?{settings:lastRequestSnapshot.settings,weights:lastRequestSnapshot.weights,presetIds:lastRequestSnapshot.presetIds,planTypes:lastRequestSnapshot.planTypes,environment:lastRequestSnapshot.environment,target:lastRequestSnapshot.target}:null,
   customEditor:{active:customEdit.active,pending:!!customPending,requestId:customPending?.id??null,scene:customEdit.scene,planId:customEdit.planId,waypointCount:customEdit.waypoints.length,waypoints:customEdit.waypoints.map(point=>[...point]),waypointAgls:[...customEdit.waypointAgls],autoPointCount:customEdit.nodes.filter(node=>node.automatic).length,lineCount:customEditLayer.children.filter(child=>child.userData.customConnection).length,appliedCustom:!!report?.threatsByPlan?.[plan?.id]?.single?.custom,defaultAvailable:customDefaultSingles.has(plan?.id),markers:customEditLayer.children.filter(child=>child.userData.customWaypoint).map(mesh=>{
    const marker=projectMarker(mesh,{index:mesh.userData.index,position:mesh.position.toArray(),source:mesh.userData.source,automatic:mesh.userData.automatic,aglM:mesh.userData.aglM});
    marker.visible=customEditLayer.visible&&marker.visible;return marker;
   })},
  };
  publishPlaybackDiagnostics(diag,performance.now());
  window.task3Diagnostics=diag;
  // 供浏览器冒烟测试读取完整数据（替代已移除的 JSON 导出按钮）。
  window.__task3Report=report;window.__task3Run=run;window.__task3FleetSchedule=fleet.getSchedule();window.__task3Export=()=>({report,activePlanId:plan?.id,selectedPlanIds:orderedBriefPlanIds(report,briefPlanIds),deviceDisplay:deviceDisplay.toJSON(),buildings:(getSite?.()?getActiveModel?.()?.buildingsData?.buildings:city.buildings)??[]});
  const chatStatus=planChatStatus(requestState);
  if(chatStatus!==lastPlanChatStatus){
   lastPlanChatStatus=chatStatus;
   app.dispatchEvent(new CustomEvent('project-chat-plan-status',{detail:chatStatus}));
  }
 }
 let pdfExporting=false;
 let pdfController=null;
 // 完整版多方案导出时，各章优先读取该方案最近一次有效调度。
 const fleetSchedules=new Map();
 function currentFleetEstimate(){
  const estimate=fleet.getEstimate();
  if(estimate?.schema==='fleet-schedule/1'&&estimate.identity?.planId)fleetSchedules.set(estimate.identity.planId,estimate);
  return estimate;
 }
 // 车队面板每次完成有效排程时按方案缓存，供多方案完整版逐章取用。
 app.addEventListener('task3-fleet-update',()=>{
  const estimate=fleet.getEstimate();
  if(estimate?.schema==='fleet-schedule/1'&&estimate.identity?.planId)fleetSchedules.set(estimate.identity.planId,estimate);
 });
 function selectedBriefPlans(source=report){
  const ids=orderedBriefPlanIds(source,briefPlanIds),byId=new Map((source?.plans??[]).map(item=>[item.id,item]));
  return ids.map(id=>byId.get(id)).filter(Boolean);
 }
 function updateBriefSelectionStatus(){
  const status=$('task3-brief-selection-status');if(!status)return;
  const count=selectedBriefPlans().length;
  status.textContent=count===0?'请至少勾选一套方案；详细版和精简版都按本表顺序导出。':`已勾选 ${count} 套方案：详细版生成 ${count} 章；精简版${count<=3?'按固定字号自然分页':'最多勾选 3 套'}。`;
  status.dataset.tone=count>=1?'':'warning';
 }
 function updatePdfVisibility(){
  // PDF 入口只保留在“方案对比”，方案生成页不再重复展示。
  const visible=activeTab==='plans';
  const enabled=visible&&!busy&&!pdfExporting&&!!report&&!constraintsInvalid&&!scheduler.getState().staleResult;
  const count=selectedBriefPlans().length;
  const fullEnabled=enabled&&count>=1;
  const briefEnabled=enabled&&count>=1&&count<=3;
  for(const id of ['task3-export-pdf','task3-export-brief']){const button=$(id);if(!button)continue;const active=id==='task3-export-brief'?briefEnabled:fullEnabled;button.hidden=!visible;button.disabled=!active;button.tabIndex=active?0:-1;if(id==='task3-export-brief')button.title=briefEnabled?'按方案对比顺序导出全部勾选方案':'请先在方案对比表勾选 1–3 套方案';else button.title=fullEnabled?'按方案对比顺序导出全部勾选方案的详细版':'请先在方案对比表勾选至少一套方案';}
  updateBriefSelectionStatus();refreshRules();fleet.refresh();
  const fix=$('task3-repair-warnings');
  if(fix)fix.disabled=busy||constraintsInvalid||scheduler.getState().staleResult||!!plan?.derivation||!report?.emc?.[plan?.id]?.counts.warning||!!plan?.emcRemediation?.warningReview;
 }
 function controlsEnabled(){
  if(busy){deviceDemo.stop();deviceHover.closePin();}
  $('task3-run-side').disabled=busy||mapSwitching;$('task3-cancel-side').disabled=!busy;for(const id of ['task3-plan','task3-condition'])$(id).disabled=busy||!report;
  $('task3-custom-route').disabled=busy||constraintsInvalid||!!getSite?.()?.custom;$('task3-mobile-repair').disabled=busy||!report||constraintsInvalid||scheduler.getState().staleResult;updatePdfVisibility();updateExplanationButton();
 }
 function mobileFail(text){worker?.terminate();worker=null;busy=false;mobilePending=false;mobileReportRequestId=null;mobileRequestId++;$('task3-mobile-repair').checked=false;restoreMobileRepair();setMobileStatus(`移动补盲失败：${text}`,'error');setStatus('移动补盲未完成，已保留原方案。','error');controlsEnabled();renderAll();publishSimulation();}
 function clearMobileRepairState(){
  mobilePending=false;mobileReportRequestId=null;mobileRequestId++;$('task3-mobile-repair').checked=false;
  if(report){
   for(const snapshot of mobileSnapshots.values())restoreMobileRepairSnapshot(report,snapshot);
   plan=report.plans.find(p=>p.id===plan?.id)??report.plans.find(p=>p.id===report.recommendedId);run=originalRun??run;
  }else{run=null;originalRun=null;}
  mobileSnapshots=new Map();setMobileStatus('重新推演中，移动补盲及其派生状态已清理。');
 }
 function failPipeline(text,requestId){
  if(!scheduler.fail(requestId,text))return;
  activePipelineRequest=null;worker?.terminate();worker=null;busy=false;pendingThreatKey=null;stopThreatPlayback();
  const preserved=report?' 已保留上一轮成功结果（非最新参数结果）。':'';
  setStatus(`${scheduler.getState().updateReason}失败：${friendlyError(text)}${preserved}`,'error');controlsEnabled();updateDiagnostics();
 }
 function resetThreatVisuals(){
  stopThreatPlayback();
  const record=threatForPlan();
  if(playbackAvailability(record).status==='ready')playbackVisuals.select(record);
 }
 function getWorker(){
  if(worker)return worker;
  const instance=new Worker(new URL('./worker.js',import.meta.url),{type:'module'});worker=instance;
  instance.onmessage=({data})=>{
   if(instance!==worker)return;
   if(data.type==='progress'){
    const request=activePipelineRequest;if(!request||data.requestId!==request.id||!scheduler.isCurrent(request.id))return;
    const v=data.value;$('task3-progress-side').value=v.total?v.completed/v.total:0;setStatus(`${request.updateReason} · ${STAGE_NAMES[v.stage]??v.stage} ${v.completed}/${v.total}`);
   }else if(data.type==='report'){
    const request=activePipelineRequest;if(!request||data.requestId!==request.id||!scheduler.succeed(request.id))return;
    activePipelineRequest=null;busy=false;mobilePending=false;mobileReportRequestId=null;mobileRequestId++;mobileSnapshots=new Map();if(request.updateReason!=='修复当前方案提示')previousInputs=[createRuleComparisonSnapshot(report,run),...(previousInputs??[])].filter(Boolean).slice(0,12);report=data.report;run=data.run;constraintsInvalid=false;playbackInvalidated=false;appliedWeather={...sensors.getScenarioSnapshot().environment};selectedDevices.clear();
    report.requestId=request.id;report.updateReason=request.updateReason;report.equipmentSnapshot=request.snapshot.equipmentSnapshot;run.requestId=request.id;run.updateReason=request.updateReason;run.equipmentSnapshot=request.snapshot.equipmentSnapshot;
    const previousPlanId=plan?.id;originalRun=run;plan=report.plans.find(p=>p.id===previousPlanId)??report.plans.find(p=>p.id===report.recommendedId)??report.plans[0];
    briefPlanIds.clear();briefPlanIds.add(plan.id);fleetSchedules.clear();
    if(!scheduler.getState().staleResult)threatConfigs=structuredClone(report.settings.threatConfigs);
    $('task3-mobile-repair').checked=false;
    $('task3-progress-side').value=1;$('task3-condition').replaceChildren(...report.conditions.map(c=>new Option(c.name,c.id)));renderAll();publishSimulation();
    if(pendingThreatKey){const pending=pendingThreatKey;pendingThreatKey=null;startThreatSimulation(pending);}
    setMobileStatus('可勾选启用；只搜索当前方案、当前工况的盲点。');setStatus(`推演完成 · ${request.updateReason} · ${report.candidateCount} 候选 / ${report.sampling.samples.length} 采样 / ${(report.durationMs/1000).toFixed(1)} s · 推荐「${plan.name}」`);controlsEnabled();updateDiagnostics();
   }else if(data.type==='mobile-progress'){
    if(data.requestId!==mobileRequestId||!mobilePending)return;const v=data.value,label={search:'检查首批候选驻点','fine-search':'复查剩余采样点的周边地表','area-search':'检查本次建模范围内的地表网格',select:'选择驻点并复核电磁兼容',recalculate:'重算全部工况与设备贡献'}[v.stage]??'移动补盲';
    setMobileStatus(`${label} ${v.completed}/${v.total}`);setStatus(`移动补盲后台计算中：${label} ${v.completed}/${v.total}`);updateDiagnostics();
   }else if(data.type==='mobile-repair-result'){
    if(data.requestId!==mobileRequestId||!mobilePending||mobileReportRequestId!==report?.requestId)return;const result=data.result;if(result.planId!==plan.id){mobileFail('方案已变化，结果未应用');return;}
    const snapshot=applyMobileRepairResult(report,result);mobileSnapshots.set(result.planId,snapshot);plan=result.plan;busy=false;mobilePending=false;mobileReportRequestId=null;
    run={...originalRun,mobileRepair:{summary:result.summary,plan:result.plan,blindspots:result.blindspots,emc:result.emc}};
    renderAll();publishSimulation();setMobileStatus(result.summary.message,['no-radar','no-candidate','emc-unavailable'].includes(result.summary.status)?'warning':'');setStatus(result.summary.message);controlsEnabled();updateDiagnostics();
   }else if(data.type==='error'){
    if(data.operation==='mobile-repair'){if(data.requestId===mobileRequestId&&mobilePending)mobileFail(data.message);}
    else if(data.operation==='pipeline'&&activePipelineRequest?.id===data.requestId)failPipeline(data.message,data.requestId);
   }
  };
  instance.onerror=event=>{
   if(instance!==worker)return;
   if(mobilePending)mobileFail(event.message||'后台移动补盲失败');
   else if(activePipelineRequest)failPipeline(event.message||'后台计算失败',activePipelineRequest.id);
  };
  return instance;
 }
 function renderScopeStatus(){
  const scope=report?.scope??report?.sampling?.dataCoverage,status=$('task3-scope-status');if(!scope)return;
  const size=`东西 ${scope.widthM.toFixed(0)} m × 南北 ${scope.depthM.toFixed(0)} m`;status.dataset.tone=scope.clipped?'warning':'';
  status.textContent=scope.clipped?`地形数据未覆盖全部请求范围，已按有效区域裁切（${size}）；仅计算有数据的区域，不外推覆盖。`:`本次范围：${size}。采样与覆盖未外推无数据区域。`;
 }
 function renderAll(){renderThreatConfig();refreshRules();fleet.refresh();deviceDisplay=createDeviceDisplayMap(plan.devices,report.equipment);renderScopeStatus();renderPlans();renderEmc();drawCommon();updateDiagnostics();}
 // 飞行模块由 planning/ui.js 独立维护，任务三只负责推演与工况数据。
 function publishSimulation(){}
 function startPipeline({requestId,updateReason}){
  stopBuildingSelection();
  resetCustomEditing();customDefaultSingles=new Map();customDrafts=new Map();
  activePipelineRequest=null;worker?.terminate();worker=null;busy=false;clearMobileRepairState();
  if(report&&plan)renderAll();else destroyLayer();
  const weights={};
  for(const input of app.querySelectorAll('#task3-weights input'))weights[input.dataset.weight]=Number(input.value);
  const planTypes=[...app.querySelectorAll('#task3-plan-types input:checked')].map(input=>input.dataset.planType);
  if(!planTypes.length){failPipeline('请至少选择一套方案（经济型/均衡型/增强型）。',requestId);return;}
  const widthInput=$('task3-scope-width'),depthInput=$('task3-scope-depth'),spacingInput=$('task3-spacing'),widthText=widthInput.value.trim(),depthText=depthInput.value.trim(),scopeWidthM=Number(widthText),scopeDepthM=Number(depthText);
  for(const input of [widthInput,depthInput,spacingInput])input.removeAttribute('aria-invalid');
  if(!widthText||!depthText||!Number.isFinite(scopeWidthM)||!Number.isFinite(scopeDepthM)||scopeWidthM<=0||scopeDepthM<=0){
   if(!widthText||!Number.isFinite(scopeWidthM)||scopeWidthM<=0)widthInput.setAttribute('aria-invalid','true');
   if(!depthText||!Number.isFinite(scopeDepthM)||scopeDepthM<=0)depthInput.setAttribute('aria-invalid','true');
   if(updateReason.includes('手动'))(widthInput.getAttribute('aria-invalid')?widthInput:depthInput).focus();
   failPipeline('东西宽度和南北深度都必须是大于 0 的有效数字。',requestId);return;
  }
  let snapshot;
  try{
   const spacing=parseTask3Spacing(spacingInput.value),custom=scopeWidthM!==2400||scopeDepthM!==2400;
   const equipmentSnapshot=sensors.getEquipmentSnapshot(),presetIds=resolveTask3EquipmentSelection(equipmentSnapshot);
   const {costs,modelCosts}=costsForm.read(equipmentSnapshot);
   const radius=$('task3-core-radius'),coreRadius=radius.valueAsNumber;
   radius.setAttribute('aria-invalid',String(!radius.validity.valid));
   if(!radius.validity.valid)throw Error('核心区半径必须在 100 至 3000 米之间。');
   const customSite=getSite?.()?.custom;
   const normalizedThreatConfigs=customSite?DEFAULT_THREAT_CONFIGS:resolveThreatConfigs();
   if(!customSite)threatConfigs=structuredClone(normalizedThreatConfigs);
   const settings=resolveTask3Settings({buildingExclusions:buildingSelector.snapshot(),scope:custom?'custom':'core',scopeWidthM,scopeDepthM,spacing,heights:[30,60,100],siteSpacing:500,maxSites:192,maxDevices:Number($('task3-max-devices').value),budget:Number($('task3-budget').value),costs,modelCosts,threatConfigs:normalizedThreatConfigs,coreRadius,coreWeight:3,marginReserveDb:3});
   snapshot=createTask3RequestSnapshot({settings,weights,presetIds,equipmentSnapshot,scenarioSnapshot:sensors.getScenarioSnapshot(),planTypes});
  }catch(error){
   if(/网格间距/.test(error.message)){spacingInput.setAttribute('aria-invalid','true');if(updateReason.includes('手动'))spacingInput.focus();}
   failPipeline(error.message,requestId);return;
  }
  const warningPlanIds=updateReason==='修复当前方案提示'&&report&&plan?[...new Set([...report.plans.filter(p=>p.emcRemediation?.warningReview).map(p=>p.id),plan.id])]:[];
  lastRequestSnapshot=snapshot;const request={id:requestId,updateReason,snapshot};activePipelineRequest=request;busy=true;$('task3-progress-side').value=0;controlsEnabled();updateDiagnostics();
  if(updateReason==='修复当前方案提示'&&$('task3-warning-fix-status'))$('task3-warning-fix-status').textContent='正在校核提示并重算覆盖和方案评分…';
  setStatus(`${updateReason}：后台计算中，地图仍可操作。${report?' 当前展示结果为上一轮参数，完成后自动替换。':''}`);
  try{getWorker().postMessage({type:'pipeline',site:getSite?.()??null,requestId,baseURL:new URL('./',location.href).href,settings:snapshot.settings,weights:snapshot.weights,presetIds:snapshot.presetIds,equipmentSnapshot:snapshot.equipmentSnapshot,environment:snapshot.environment,target:snapshot.target,warningPlanIds,planTypes:snapshot.planTypes});}
  catch(error){failPipeline(error.message,requestId);}
 }
 const scheduler=createTask3RunScheduler({run:startPipeline,hasCurrentResult:()=>!!report});
 const buildingSelector=mountBuildingSelector({canvas:renderer.domElement,camera,controls,scene,getContext:()=>buildingContexts.get(task3SceneKey)??{sceneKey:task3SceneKey},container:view,onChange:()=>{
  activePipelineRequest=null;worker?.terminate();worker=null;scheduler.cancel();scheduler.markStale();busy=false;mobilePending=false;mobileReportRequestId=null;mobileRequestId++;
  constraintsInvalid=!!report;selectedDevices.clear();resetCustomEditing();setThreatTracking(false);stopThreatPlayback();pendingThreatKey=null;
  $('task3-mobile-repair').checked=false;
  updateLayerVisibility();controlsEnabled();updateDiagnostics();setStatus('建筑禁部署选择已更新，请点击“生成方案”应用新约束。','warning');
 },onModeChange:active=>{
  if(active){deviceDemo.stop();deviceHover.closePin();}
  $('task3-building-select').setAttribute('aria-pressed',String(active));
  $('task3-building-select').textContent=active?'退出建筑选择':'选择禁止部署建筑';
  app.classList.toggle('task3-building-selecting',active);onMapPickMode?.(active);updateDiagnostics();
  const navigation=app.querySelector('.navigation');if(navigation)navigation.textContent=active?'左键选择 / 涂选 · 右键旋转 · 滚轮缩放':'左键旋转 · 右键平移 · 滚轮缩放';
 }});
 function stopBuildingSelection(){
  if(buildingLoad){
   buildingLoad.abort();buildingLoad=null;updateDiagnostics();
  }
  buildingSelector.setActive(false);
 }
 buildingSelector.refresh();
 $('task3-building-select').onclick=async()=>{
  if(mapSwitching||buildingLoad||!task3WindowVisible||activeTab!=='input'||activeSub!=='weights')return;
  if(buildingSelector.diagnostics().active){stopBuildingSelection();return;}
  buildingError='';
  const controller=new AbortController();
  buildingLoad=controller;updateDiagnostics();
  try{
   if(!buildingContexts.has(task3SceneKey)){
    const context=await getBuildingContext(controller.signal);
    controller.signal.throwIfAborted();
    if(context.sceneKey!==task3SceneKey)throw Error('地图已切换，请重新选择建筑。');
    buildingContexts.set(task3SceneKey,context);
   }
   resetCustomEditing();setThreatTracking(false);stopThreatPlayback();pendingThreatKey=null;
   buildingSelector.setActive(true);
  }catch(error){if(!controller.signal.aborted)buildingError=error.message;}
  finally{
   if(buildingLoad===controller){buildingLoad=null;updateDiagnostics();}
  }
 };
 $('task3-building-clear').onclick=()=>{
  buildingError='';buildingSelector.clear();updateDiagnostics();
 };
 const exclusionImport=document.createElement('input');exclusionImport.type='file';exclusionImport.accept='.json';exclusionImport.id='task3-building-import';exclusionImport.setAttribute('aria-label','导入当前地图禁部署建筑清单');
 const exclusionLabel=document.createElement('label');exclusionLabel.textContent='导入禁部署清单 ';exclusionLabel.append(exclusionImport);$('task3-building-clear').after(exclusionLabel);
 exclusionImport.onchange=async()=>{try{const file=exclusionImport.files?.[0];if(file){buildingSelector.restore(JSON.parse(await file.text()));setStatus('禁部署清单已导入，请重新生成方案。');}}catch(error){setStatus(`无法导入禁部署清单：${error.message}`,'error');}finally{exclusionImport.value='';}};
 window.addEventListener('blur',stopBuildingSelection);
 function updateExplanationButton(){
  const valid=!!report&&!!plan&&!busy&&!constraintsInvalid&&!scheduler.getState().staleResult;
  $('task3-device-explanation').disabled=!valid||!selectedDevices.size||explanationExporting;
  for(const input of $('task3-device-list').querySelectorAll('input'))input.disabled=!valid||explanationExporting;
  $('task3-device-explanation-status').textContent=explanationExporting?'正在生成中文 PDF…':!valid?'请先生成当前参数下的有效方案。':`已勾选 ${selectedDevices.size} 台设备，下载包含技术说明与通俗解释的合并 PDF。`;
 }
 $('task3-device-list').addEventListener('change',event=>{const id=event.target.dataset.deviceId;if(!id)return;if(event.target.checked)selectedDevices.add(id);else selectedDevices.delete(id);updateExplanationButton();updateDiagnostics();});
 $('task3-plans-table').addEventListener('change',event=>{const id=event.target.dataset.briefPlanId;if(!id)return;if(event.target.checked)briefPlanIds.add(id);else briefPlanIds.delete(id);pdfController?.abort();updatePdfVisibility();updateDiagnostics();});
 $('task3-device-explanation').onclick=async()=>{
  if(!report||!plan||busy||constraintsInvalid||scheduler.getState().staleResult||!selectedDevices.size||explanationExporting)return;
  const input=structuredClone({report,run,activePlanId:plan.id,conditionId:report.conditions[conditionIndex()].id,deviceIds:[...selectedDevices]});
  explanationExporting=true;updateExplanationButton();
  try{const result=await exportDeviceExplanationPdf(input);setStatus(`已下载 ${result.devices.length} 台设备的部署解释明细。`);}
  catch(error){setStatus(`解释明细下载失败：${error.message}`,'error');}
  finally{explanationExporting=false;updateExplanationButton();}
 };
 const markInputsChanged=()=>{if(customPending)resetCustomEditing();playbackInvalidated=true;if(threatPlaying||pendingThreatKey)stopThreatPlayback();scheduler.markStale();controlsEnabled();updateDiagnostics();};
 sensors.subscribeEquipmentChanges(snapshot=>{renderEquipmentSelection(snapshot);markInputsChanged();});
 sensors.subscribeScenarioChanges(markInputsChanged);
 const pipelineInputSelector='#task3-scope-width,#task3-scope-depth,#task3-spacing,#task3-budget,#task3-max-devices,#task3-weights input,#task3-core-radius,#task3-costs input,#task3-plan-types input,#task3-threat-count,#task3-threat-azimuths,#task3-threat-agl,#task3-threat-speed';
 panel.addEventListener('input',event=>{
  if(event.target.id==='task3-core-radius')event.target.setAttribute('aria-invalid',String(!event.target.validity.valid));
  if(event.target.matches(pipelineInputSelector))markInputsChanged();
 });
 // 事件
 function setTask3Visibility(visible){
  task3WindowVisible=visible;fleet.refresh();
  if(!visible){deviceDemo.stop();resetCustomEditing();stopBuildingSelection();}
  updateLayerVisibility();
  deviceHover.hide();deviceHover.closePin();
 }
 button.onclick=()=>{workspace.activateView('task3');setTask3Visibility(true);};
 app.addEventListener('view-change',event=>setTask3Visibility(event.detail==='task3'));
 $('task3-threat').replaceChildren(...Object.entries(THREAT_SCENARIOS).map(([k,s])=>new Option(s.name,k)));
 $('task3-threat').onchange=()=>{
  const key=$('task3-threat').value;
  $('ac8-sim-scenario').value=key;
  selectThreatScenario(key);
 };
 for(const id of ['task3-threat-count','task3-threat-azimuths','task3-threat-agl','task3-threat-speed']){
  $(id).addEventListener('input',saveThreatConfigForm);$(id).addEventListener('change',saveThreatConfigForm);
 }
 $('task3-threat-defaults').onclick=()=>{const key=$('task3-threat').value,restored=key==='single'?restoreDefaultSingle():false;if(key!=='single')resetCustomEditing();threatConfigs[key]=structuredClone(DEFAULT_THREAT_CONFIGS[key]);renderThreatConfig();if(restored&&JSON.stringify(normalizeThreatConfig(key,report.settings.threatConfigs[key]))===JSON.stringify(normalizeThreatConfig(key,threatConfigs[key])))updateDiagnostics();else markInputsChanged();};
 $('task3-scope-defaults').onclick=()=>{
  $('task3-core-radius').value=TASK3_DEFAULT_SETTINGS.coreRadius;
  $('task3-core-radius').removeAttribute('aria-invalid');
  $('task3-scope-width').value=2400;$('task3-scope-depth').value=2400;$('task3-spacing').value=500;$('task3-budget').value=600;$('task3-max-devices').value=64;
  $('task3-scope-status').textContent='默认范围：东西 2400 m × 南北 2400 m。';markInputsChanged();
 };
 $('task3-weights-defaults').onclick=()=>{
  stopBuildingSelection();buildingSelector.clear();
  for(const input of app.querySelectorAll('#task3-weights input'))input.value=METRIC_WEIGHTS[input.dataset.weight];
  costsForm.reset(sensors.getEquipmentSnapshot());
  markInputsChanged();
 };
 $('task3-plan').onchange=()=>{resetCustomEditing();selectedDevices.clear();restoreMobileRepair();$('task3-mobile-repair').checked=false;setMobileStatus('已切换方案并清理移动补盲，可按当前方案重新启用。');plan=report.plans.find(p=>p.id===$('task3-plan').value);renderAll();publishSimulation();setStatus(`已切换到「${plan.name}」：地图、盲区、EMC、方案详情已同步更新。`);};
 $('task3-condition').onchange=()=>{
  deviceDemo.stop();deviceHover.hide();deviceHover.closePin();resetCustomEditing();fleet.refresh();
  renderPlans();drawBlindCoverage();publishSimulation();updateDiagnostics();
 };
 $('task3-mobile-repair').onchange=()=>{
  const checkbox=$('task3-mobile-repair');if(busy||!report||!plan||constraintsInvalid){checkbox.checked=mobilePending;return;}
  if(!checkbox.checked){restoreMobileRepair();renderAll();publishSimulation();setMobileStatus('已取消移动补盲，恢复原方案设备、盲点、覆盖贡献与 EMC。');setStatus('已恢复原方案。');return;}
  if(mobileSnapshots.has(plan.id))return; // 重复勾选不叠加设备或重复请求。
  busy=true;mobilePending=true;mobileReportRequestId=report.requestId;const requestId=++mobileRequestId;deviceHover.hide();setMobileStatus('正在后台搜索当前盲点附近的有效地表候选…');setStatus('移动补盲后台计算中，不会重跑整套流水线。');controlsEnabled();updateDiagnostics();
  getWorker().postMessage({type:'mobile-repair',requestId,...mobileInput(plan)});
 };
 for(const cb of app.querySelectorAll('#task3-blind-legend input'))cb.onchange=()=>{for(const [cat,{mesh}] of Object.entries(blindMeshes))mesh.visible=app.querySelector(`input[data-category="${cat}"]`).checked;};
 for(const id of ['task3-plan','task3-condition','task3-device-list']){
  $(id).addEventListener('change',()=>pdfController?.abort());
 }
 function requestExportCoverage(input,site,signal,onProgress){
  return new Promise((resolve,reject)=>{
   let instance,done=false;
   const finish=(callback,value)=>{if(done)return;done=true;signal?.removeEventListener('abort',abort);instance?.terminate();callback(value);};
   const abort=()=>finish(reject,new DOMException('导出已取消','AbortError'));
   if(signal?.aborted){abort();return;}
   try{instance=new Worker(new URL('./worker.js',import.meta.url),{type:'module'});}catch(error){finish(reject,error);return;}
   const requestId=crypto.randomUUID?.()??`export-${Date.now()}-${Math.random()}`;
   instance.onmessage=({data})=>{
    if(data.requestId!==requestId)return;
    if(data.type==='export-coverage-progress')onProgress?.(data.value);
    else if(data.type==='export-coverage-result')finish(resolve,{...data.result,sceneKey:data.sceneKey});
    else if(data.type==='error')finish(reject,Error(data.message));
   };
   instance.onerror=event=>{event.preventDefault?.();finish(reject,Error(event.message||'导出覆盖后台计算失败'));};
   signal?.addEventListener('abort',abort,{once:true});
   try{instance.postMessage({type:'export-coverage',requestId,site:site??null,baseURL:new URL('./',location.href).href,input});}
   catch(error){finish(reject,error);}
  });
 }
 async function captureCurrentPlatformViews(identity,isCurrent,includeThreats){
  const original={tab:activeTab,sub:activeSub},captures={};
  const definitions=[
   ['parameters','input','scope','当前推演输入与参数设置'],
   ['comparison','plans',null,'当前方案对比与量化结果'],
   ['blindspots','blindspots','blind','当前工况盲区分析'],
   ['mobile','blindspots','mobile','当前警车补盲与日常调度'],
   ['emc','emc',null,'当前方案电磁兼容校核'],
   ['threats','plans',null,'当前方案已运行威胁推演'],
  ];
  try{
   for(const [id,tab,sub,title] of definitions){
    if(id==='threats'&&!includeThreats)continue;
    if(!isCurrent())throw Error('当前方案已变化，请重新导出。');
    activeTab=tab;activeSub=sub;applyTab();
    const element=panel.closest('#task3-window')??panel;
    if(id==='threats')$('task3-threat-evidence').open=true;
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    setStatus(`正在采集平台截图：${title}…`);
    captures[id]=await capturePlatformPanel({element,identity,panel:id,title});
   }
   return captures;
  }finally{activeTab=original.tab;activeSub=original.sub;applyTab();}
 }
 async function exportReport(brief){
  if(!report||!run||!plan||busy||pdfExporting||constraintsInvalid||scheduler.getState().staleResult)return;
  const currentReport=report,currentRun=run,currentPlan=plan,conditionId=$('task3-condition').value;
  const siteKey=task3SceneKey,exportPlans=selectedBriefPlans(currentReport),planIds=exportPlans.map(item=>item.id);
  if(!exportPlans.length){setStatus('请先在方案对比表勾选至少一套方案。','warning');updatePdfVisibility();return;}
  if(brief&&exportPlans.length>3){setStatus('请先在方案对比表勾选 1–3 套精简版导出方案。','warning');updatePdfVisibility();return;}
  const controller=new AbortController();
  pdfController=controller;
  const isCurrent=()=>!controller.signal.aborted&&siteKey===task3SceneKey&&report===currentReport&&run===currentRun&&currentPlan===plan&&conditionId===$('task3-condition').value&&JSON.stringify(orderedBriefPlanIds(report,briefPlanIds))===JSON.stringify(planIds)&&!busy&&!constraintsInvalid&&!scheduler.getState().staleResult;
  const kind=brief?'brief':'full',suffix=brief?'精简版':'详细版';
  pdfExporting=true;updatePdfVisibility();setStatus(`正在生成 ${exportPlans.length} 套方案的${suffix} PDF…`);
  const cancelWatch=setInterval(()=>{if(!isCurrent())controller.abort();},250);
  try{
   const book=await loadRuleBook();
   if(!isCurrent())throw Error('当前方案已变化，请重新导出。');
   const site=getSite?.(),sceneId=site?.id??'recon',metadata=city.metadata??{};
   const sceneName=currentReport.sceneName??site?.label??metadata.name??'当前场景';
   const model=getActiveModel();
   if(brief){
    const briefCoverageByPlan={};
    for(const [index,modulePlan] of exportPlans.entries()){
     const pairIds=selectBriefDevicePair(modulePlan,currentReport.sampling.bounds.core).deviceIds;
     setStatus(`正在实判「${briefPlanDisplayName(modulePlan)}」设备对真实覆盖（${index+1}/${exportPlans.length}）…`);
     const coverage=await requestExportCoverage({plan:modulePlan,samples:currentReport.sampling.samples,
      settings:currentReport.settings,environment:currentReport.environment,target:currentReport.target,
      conditionId,deviceIds:pairIds,runId:currentRun.runId,reportRequestId:currentReport.requestId,
      bounds:currentReport.sampling.bounds},site,controller.signal,
      value=>{if(isCurrent())setStatus(`正在实判「${briefPlanDisplayName(modulePlan)}」设备覆盖 ${value.completed}/${value.total}…`);});
     if(!isCurrent())throw Error('当前方案已变化，请重新导出。');
     if(coverage.sceneKey!==siteKey||coverage.planId!==modulePlan.id||coverage.conditionId!==conditionId||
      coverage.runId!==currentRun.runId||coverage.reportRequestId!==currentReport.requestId||
      coverage.sampleCount!==currentReport.sampling.samples.length||JSON.stringify(coverage.deviceIds)!==JSON.stringify(pairIds))throw Error('设备覆盖计算身份与当前导出快照不一致。');
     for(const id of pairIds)if(!Array.isArray(coverage.masks?.[id])||coverage.masks[id].length!==currentReport.sampling.samples.length)throw Error(`设备 ${id} 缺少等长真实覆盖掩膜。`);
     const rays=coverage.rays;
     if(!rays||typeof rays.method!=='string'||!rays.method.includes('query.trace')||!rays.devices||
      !Number.isFinite(rays.angularStepDeg)||!Number.isFinite(rays.radialStepM)||rays.radialStepM<10||rays.radialStepM>25)
      throw Error('设备连续径向覆盖数据缺失或口径不完整。');
     if(Object.keys(rays.devices).length!==pairIds.length)throw Error('连续径向覆盖设备数与设备对不一致。');
     for(const id of pairIds){
      const meta=rays.devices[id],device=modulePlan.devices.find(item=>item.id===id);
      if(!meta||meta.deviceId!==id||!Array.isArray(meta.rays)||!meta.rays.length)throw Error(`设备 ${id} 缺少连续径向射线。`);
      if(!Number.isFinite(meta.maxRangeM)||meta.maxRangeM<=0)throw Error(`设备 ${id} 的径向最大距离无效。`);
      if(Number.isFinite(device?.parameters?.maxRange)&&meta.maxRangeM>device.parameters.maxRange+.5)throw Error(`设备 ${id} 的径向范围超过真实能力。`);
     }
     briefCoverageByPlan[modulePlan.id]={...coverage,sceneId,runId:currentRun.runId,planId:modulePlan.id,conditionId,sceneName,
      origin:[...currentReport.sampling.bounds.core]};
    }
    const review={book,previousInputs,sceneName,daily:exportPlans.some(item=>item.id===currentPlan.id)?fleet.getEstimate():null,
     buildings:activeBuildingHeights(),
     scene:{...(model.reportScene??{buildingCount:metadata.sourceFeatures,minHeight:metadata.minHeight,
      maxHeight:metadata.maxHeight,terrainModel:metadata.terrain?.rows?'地形网格':null,
      terrainResolution:metadata.terrain?.resolution,terrainCRS:metadata.terrain?.crs}),
      imagery:Boolean(model.ground?.material?.map)},briefCoverageByPlan};
    const payload=buildPlanExportPayload({report:currentReport,run:currentRun,activePlanId:currentPlan.id,conditionId,review,sceneId,sceneName,kind,selectedPlanIds:planIds});
    let filename=planExportFilename({sceneName:payload.sceneName,kind,plans:exportPlans});
    const blob=await postPlanExport(payload,{signal:controller.signal,onResponse:response=>{
     filename=planExportResponseFilename(response,filename);
    }});
    if(!isCurrent())throw Error('导出期间方案、工况或勾选已变化，请重新导出。');
    downloadBlob(blob,filename);
    setStatus(`已生成 ${exportPlans.length} 套方案的精简版 PDF（含独立封面，按内容自然分页）。`);return;
   }
   // 完整版 v3：按勾选方案分章；正文、坐标、设备表与排程由后端读取同一运行快照。
   const currentEstimate=currentFleetEstimate();
   const dailyByPlan={};
   for(const item of exportPlans){
    const estimate=fleetSchedules.get(item.id);
    if(estimate?.identity?.runId===currentRun.runId&&estimate?.identity?.planId===item.id&&
     estimate?.identity?.conditionId===conditionId)dailyByPlan[item.id]=estimate;
   }
   if(planIds.includes(currentPlan.id)&&currentEstimate?.identity?.runId===currentRun.runId&&
    currentEstimate?.identity?.planId===currentPlan.id&&currentEstimate?.identity?.conditionId===conditionId)
    dailyByPlan[currentPlan.id]=currentEstimate;
   setStatus(`正在整理 ${exportPlans.length} 套方案的设备、布设与车辆排程…`);
   const review={book,previousInputs,sceneName,daily:currentEstimate,dailyByPlan,
    buildings:activeBuildingHeights(),
    scene:{...(model.reportScene??{buildingCount:metadata.sourceFeatures,minHeight:metadata.minHeight,
     maxHeight:metadata.maxHeight,terrainModel:metadata.terrain?.rows?'地形网格':null,
     terrainResolution:metadata.terrain?.resolution,terrainCRS:metadata.terrain?.crs}),
     imagery:Boolean(model.ground?.material?.map)}};
   const payload=buildPlanExportPayload({report:currentReport,run:currentRun,activePlanId:currentPlan.id,conditionId,review,sceneId,sceneName,kind,selectedPlanIds:planIds});
   const blob=await postPlanExport(payload,{signal:controller.signal});
   if(!isCurrent())throw Error('导出期间方案、工况或勾选已变化，请重新导出。');
   downloadBlob(blob,planExportFilename({sceneName:payload.sceneName,kind,plans:exportPlans}));
   setStatus(`已生成 ${exportPlans.length} 套方案的详细版 PDF。`);
  }catch(error){
   if(!isCurrent())setStatus('当前方案、工况或方案勾选已变化，已取消 PDF 导出。');
   else setStatus(`无法生成部署方案 PDF：${error.message}`,'error');
  }finally{clearInterval(cancelWatch);pdfController=null;pdfExporting=false;controlsEnabled();}
 }
 $('task3-export-pdf').onclick=()=>exportReport(false);
 $('task3-export-brief').onclick=()=>exportReport(true);
 function setScene(site,{coreChanged=false}={}){
  const key=site?.id??'recon';if(key===task3SceneKey&&!coreChanged)return;task3SceneKey=key;
  pdfController?.abort();
  deviceDemo.clearScene();
  resetCustomEditing();customDefaultSingles=new Map();customDrafts=new Map();
  stopBuildingSelection();buildingError='';buildingSelector.refresh();constraintsInvalid=false;selectedDevices.clear();briefPlanIds.clear();fleetSchedules.clear();
  activePipelineRequest=null;lastRequestSnapshot=null;worker?.terminate();worker=null;
  mobileReportRequestId=null;mobileRequestId++;
  previousInputs=null;ruleView=null;appliedWeather=sensors.getScenarioSnapshot().environment;report=null;run=null;originalRun=null;plan=null;deviceDisplay=createDeviceDisplayMap();mobileSnapshots=new Map();mobilePending=false;busy=false;pendingThreatKey=null;threatFrameIndex=0;threatFrameTime=0;scheduler.cancel();
  setThreatTracking(false);stopThreatPlayback();destroyLayer();rebuildThreatGround();
  $('task3-mobile-repair').checked=false;setMobileStatus('完成推演后可启用移动补盲。');
  for(const id of ['task3-plans-table','task3-plan','task3-plan-detail','task3-plan-mobile-notes','task3-mobile-note','task3-device-list','task3-emc','task3-condition','task3-blind-compare','task3-blind-list'])$(id).replaceChildren();
  for(const count of panel.querySelectorAll('#task3-blind-legend [data-count]'))count.textContent='';
  const scopeStatus=$('task3-scope-status');
  scopeStatus.textContent='生成方案后显示当前场景范围。';scopeStatus.dataset.tone='';
  $('task3-progress-side').value=0;setStatus(coreChanged?'核心建筑已更新，请重新推演。':site?'场景已切换，请重新推演。':'待命');applyTab();controlsEnabled();updateDiagnostics();
 }
 rebuildThreatGround();applyTab();renderThreatConfig();renderEquipmentSelection();controlsEnabled();updateDiagnostics();
 function setMapSwitching(value){
  if(mapSwitching===value)return;
  mapSwitching=value;
  if(value){deviceDemo.stop();resetCustomEditing();stopBuildingSelection();setThreatTracking(false);stopThreatPlayback();pendingThreatKey=null;}
  fleet.refresh();
  controlsEnabled();updateLayerVisibility();updateDiagnostics();
 }
 return {panel,layer,setStatus,setScene,setMapSwitching,setAppliedWeather,getPlanChatContext,showTab(id){if(!TABS[id])return;activeTab=id;activeSub=TABS[id].subs[0]?.[0]??null;applyTab();},setMapActive(value){mapActive=!!value;fleet.refresh();if(!mapActive){deviceDemo.stop();resetCustomEditing();stopBuildingSelection();}updateLayerVisibility();updateDiagnostics();},selectThreatScenario,startThreatSimulation,pauseThreatSimulation,getThreatPlayback,getThreatResult,setThreatSpeed,setThreatProgress,renderDeviceDemo:deviceDemo.render,isPlayingRecordedFlight:()=>threatPlaying,update(stamp){
  fleet.update(stamp);
  if(threatPlaying)threatPlayLoop(stamp);
  if(layer.visible){
   if(activeHalos.size){
    const pulse=.5+.5*Math.sin(stamp*.006);
    for(const halo of activeHalos.values()){
     halo.quaternion.copy(camera.quaternion);halo.material.opacity=.35+.5*pulse;halo.scale.setScalar(1+.25*pulse);
    }
   }
   const target=playbackVisuals.targets[0];
   if(threatTracking&&target){
    controls.target.lerp(target.position,0.12);
    camera.position.lerp(trackedCameraPosition.copy(target.position).add(trackingOffset),0.06);
    controls.update();
   }
  }
  flushThreatHud(stamp);
  updateLiveDiagnostics(stamp);
 }};
}
