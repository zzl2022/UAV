// 部署方案 PDF 导出的请求体组装与传输。
//
// 平台两个导出按钮使用后端 Python 排版服务（DOCX → PDF）。
// 本模块不参与任何排版，只把平台对象整理成接口约定形状，因此可脱离浏览器单测。
//
// 接口约定（后端同学并行实现）：
//   GET  /api/export/plan/health -> {"ok":true,"converters":["word"],...}
//   POST /api/export/plan        -> application/pdf | {"error":"…"}

const EXPORT_ENDPOINT = '/api/export/plan';
const HEALTH_ENDPOINT = '/api/export/plan/health';
export const DEFAULT_PLAN_EXPORT_TIMEOUT_MS = 180000;
export const DEFAULT_PLAN_EXPORT_PROBE_TIMEOUT_MS = 4000;
export const PLAN_EXPORT_TEMPLATE_VERSIONS = Object.freeze({full:'integrated-v3.0',brief:'brief-v2.0'});
export const BRIEF_PLAN_NAMES = Object.freeze({economy:'经济型',balanced:'均衡型',enhanced:'增强型'});

const FALLBACK_SCENE_NAME = '当前场景';
// Windows/POSIX 双平台都安全：去掉路径分隔符、通配符、冒号与所有控制字符。
const ILLEGAL_FILENAME_CHARACTERS = /[\\/:*?"<>|\u0000-\u001f\u007f]/g;

const isNonEmptyString = value => typeof value === 'string' && value.trim() !== '';
const trimmedOrNull = value => (isNonEmptyString(value) ? value.trim() : null);

// 站点目录名只允许普通标识符，避免把路径片段拼进后端 SITES_DIR。
function validSceneSlug(value) {
  return isNonEmptyString(value) && value.length <= 64 && /^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(value.trim());
}

/**
 * 把浏览器里的站点对象字段（`getSite()?.base`，形如
 * `./data/sites/wuxi/wuxi-gba`）映射到 `public/data/sites/<id>/` 的目录名。
 * 自定义站点（`./data/custom-sites/<slug>/…`）不在后端站点目录内，一律返回 null。
 */
export function sceneIdFromSiteBase(base) {
  if (!isNonEmptyString(base)) return null;
  const match = String(base).match(/data\/sites\/([^/\\?#]+)/i);
  return match && validSceneSlug(match[1]) ? match[1].trim() : null;
}

/**
 * 从 `location.hash` 推断场景 id。当前界面并不写 hash，这里只是接口约定的
 * 兜底路径：只认显式键（`#site=wuxi`、`#sceneId=wuxi` 等）或 `#/sites/<id>`
 * 这样的路径；单独一个 `#tab-input` 之类的片段无法区分，返回 null 不猜。
 */
export function sceneIdFromHash(hash) {
  const raw = String(hash ?? '').replace(/^#/, '').trim();
  if (!raw) return null;
  if (raw.includes('=')) {
    try {
      const params = new URLSearchParams(raw.replace(/^[/!]+/, ''));
      for (const key of ['sceneId', 'siteId', 'site', 'scene']) {
        const value = params.get(key);
        if (validSceneSlug(value)) return value.trim();
      }
    } catch {
      // 非法查询串继续走路径片段推断。
    }
  }
  const segments = raw
    .replace(/^[/!]+/, '')
    .split('/')
    .filter(Boolean);
  const sitesIndex = segments.findIndex(segment => /^sites?$/i.test(segment));
  const candidate = sitesIndex >= 0 ? segments[sitesIndex + 1] : null;
  return validSceneSlug(candidate) ? candidate.trim() : null;
}

/**
 * sceneId 解析优先级：调用方显式传入 → report.sceneId → location.hash →
 * 当前站点 base。取不到返回 null，绝不伪造。
 */
export function resolveSceneId({sceneId, report, hash = '', siteBase = ''} = {}) {
  if (isNonEmptyString(sceneId)) {
    const fromArgument = sceneIdFromSiteBase(sceneId) ?? (validSceneSlug(sceneId) ? sceneId.trim() : null);
    if (fromArgument) return fromArgument;
  }
  if (isNonEmptyString(report?.sceneId)) {
    const fromReport = sceneIdFromSiteBase(report.sceneId) ?? (validSceneSlug(report.sceneId) ? report.sceneId.trim() : null);
    if (fromReport) return fromReport;
  }
  const fromHash = sceneIdFromHash(hash);
  if (fromHash) return fromHash;
  return sceneIdFromSiteBase(siteBase);
}

export const DEVICE_EVIDENCE_KINDS = Object.freeze(['layout', 'coverage', '3d']);
const DEVICE_IDENTITY_FIELDS = ['sceneId', 'runId', 'planId', 'conditionId'];

/**
 * 生成 review.deviceEvidence[planId][deviceId] 的明确三图结构。
 * 每项可以是 JPEG data URL，也可以是带同一身份的对象；绝不补图或复用其它设备。
 */
export function createDeviceEvidence(options = {}) {
  const {identity, deviceId} = options;
  if (!identity || DEVICE_IDENTITY_FIELDS.some(key => !isNonEmptyString(identity[key]))) {
    throw new Error('设备证据需要完整的 sceneId、runId、planId 和 conditionId。');
  }
  if (!isNonEmptyString(deviceId)) throw new Error('设备证据需要 deviceId。');
  const sources = {
    layout: options.layout ?? options.departure,
    coverage: options.coverage,
    '3d': options.threeD ?? options['3d'],
  };
  const result = {};
  for (const kind of DEVICE_EVIDENCE_KINDS) {
    const source = sources[kind];
    const capture = typeof source === 'string' ? {image: source} : source;
    if (!capture || typeof capture !== 'object') {
      throw new Error(`设备 ${deviceId} 缺少 ${kind} 图件。`);
    }
    for (const [key, expected] of [...Object.entries(identity), ['deviceId', deviceId]]) {
      if (capture[key] !== undefined && capture[key] !== expected) {
        throw new Error(`设备 ${deviceId} 的 ${kind} 图件 ${key} 与当前导出身份不一致。`);
      }
    }
    if (capture.kind !== undefined && capture.kind !== kind) {
      throw new Error(`设备 ${deviceId} 的 ${kind} 图件类型不一致。`);
    }
    if (!isNonEmptyString(capture.image) || !capture.image.startsWith('data:image/jpeg;base64,')) {
      throw new Error(`设备 ${deviceId} 的 ${kind} 图件必须为 JPEG data URL。`);
    }
    result[kind] = {...capture, ...identity, deviceId, kind};
  }
  return result;
}


export function selectBriefDevicePair(plan, core) {
  const devices = plan?.devices;
  if (!Array.isArray(devices) || devices.length < 2) throw new Error('精简版需要当前方案至少两台设备。');
  if (!Array.isArray(core) || core.length < 3 || !Number.isFinite(core[0]) || !Number.isFinite(core[2])) {
    throw new Error('精简版设备对选择缺少有效的核心平面坐标。');
  }
  const inventory = devices.map(device => {
    if (!device?.id || !device.type || !Array.isArray(device.position) || device.position.length < 3
        || !device.position.every(Number.isFinite)) throw new Error('当前方案存在缺少 ID、类型或真实位置的设备。');
    const east = device.position[0] - core[0], north = core[2] - device.position[2];
    const distance = Math.hypot(east, north);
    return {device, id: device.id, type: device.type, east, north, distance};
  });
  const compareIds = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  const pairs = [];
  for (let i = 0; i < inventory.length; i++) for (let j = i + 1; j < inventory.length; j++) {
    let a = inventory[i], b = inventory[j];
    if (compareIds(a.id, b.id) > 0) [a, b] = [b, a];
    if (a.type === b.type || !(a.distance > 0 && b.distance > 0)) continue;
    const angle = Math.atan2(Math.abs(a.east * b.north - a.north * b.east), a.east * b.east + a.north * b.north);
    if (!(angle > Math.PI / 3 + 1e-12)) continue;
    pairs.push({a, b, angleDeg: angle * 180 / Math.PI,
      maxDistance: Math.max(a.distance, b.distance), distanceSum: a.distance + b.distance});
  }
  pairs.sort((left, right) => left.maxDistance - right.maxDistance || left.distanceSum - right.distanceSum
    || compareIds(left.a.id, right.a.id) || compareIds(left.b.id, right.b.id));
  if (!pairs.length) throw new Error('当前方案不存在不同类型且核心水平夹角严格大于60°的合法设备对。');
  const {a, b, angleDeg, maxDistance, distanceSum} = pairs[0];
  return {deviceIds: [a.id, b.id], devices: [a.device, b.device], angleDeg, maxDistance, distanceSum};
}


export function representativeDeviceIds(plan, conditionId, selectedIds = []) {
  if (!plan?.devices?.length) return [];
  const inventory = new Set(plan.devices.map(device => device.id));
  if (selectedIds.length) {
    if (selectedIds.length > 2 || new Set(selectedIds).size !== selectedIds.length || selectedIds.some(id => !inventory.has(id))) {
      throw new Error('代表设备须来自当前方案，去重后最多选择两台。');
    }
    return [...selectedIds];
  }
  const ranked = plan.devices.map((device, index) => {
    const row = plan.coverageContributions?.[device.id]?.find(item => item.condition === conditionId);
    return {id: device.id, type: device.type, index,
      independent: Number.isFinite(row?.independentSamples) ? row.independentSamples : 0,
      covered: Number.isFinite(row?.coveredSamples) ? row.coveredSamples : 0};
  }).sort((a, b) => b.independent - a.independent || b.covered - a.covered || a.index - b.index);
  const first = ranked[0];
  const second = ranked.slice(1).find(item => item.type !== first.type) ?? ranked[1];
  return second ? [first.id, second.id] : [first.id];
}


function normalizeBuildingExclusions(buildingExclusions, report) {
  const source = Array.isArray(buildingExclusions)
    ? buildingExclusions
    : Array.isArray(report?.settings?.buildingExclusions?.buildingIds)
      ? report.settings.buildingExclusions.buildingIds
      : [];
  const seen = new Set();
  const result = [];
  for (const item of source) {
    if (!isNonEmptyString(item)) continue;
    const id = item.trim();
    if (seen.has(id)) continue;
    seen.add(id);
    result.push(id);
  }
  return result;
}

/**
 * 把平台 report / run 整理成 POST /api/export/plan 的请求体。
 * report / run 原样透传（后端负责解析），这里只补全接口要求的上下文字段：
 * - sceneName：调用方 → report.sceneName → review.sceneName，取不到为 null；
 * - sceneId：调用方 → report.sceneId → location.hash → 当前站点 base，取不到为 null；
 * - buildingExclusions：显式清单 → report.settings.buildingExclusions.buildingIds，兜底空数组；
 * - kind：'full'（已生成方案 / 修订版）或 'brief'（精简版），缺省 'full'。
 *
 * 纯函数：不读全局状态（location.hash 仅作为 `hash` 形参的缺省值，调用方显式传参时
 * 完全由入参决定）、不修改入参、不做网络请求。
 */
export function buildPlanExportPayload({
  report = null,
  run = null,
  activePlanId = null,
  conditionId = null,
  review = null,
  sceneId,
  sceneName,
  buildingExclusions,
  kind = 'full',
  selectedPlanIds = null,
  hash = globalThis.location?.hash ?? '',
  siteBase = '',
} = {}) {
  const resolvedSceneName =
    trimmedOrNull(sceneName) ?? trimmedOrNull(report?.sceneName) ?? trimmedOrNull(review?.sceneName) ?? null;
  return {
    schemaVersion: 'plan-export/2.0',
    templateVersion: kind === 'brief' ? PLAN_EXPORT_TEMPLATE_VERSIONS.brief : PLAN_EXPORT_TEMPLATE_VERSIONS.full,
    kind: kind === 'brief' ? 'brief' : 'full',
    // 完整版 v3 也按勾选方案分章；未显式提供勾选时由后端回退到 activePlanId。
    selectedPlanIds: selectedPlanIds
      ? [...selectedPlanIds]
      : (kind === 'brief' ? (activePlanId ? [activePlanId] : []) : null),
    report: report ?? null,
    run: run ?? null,
    activePlanId: activePlanId ?? null,
    conditionId: conditionId ?? null,
    sceneId: resolveSceneId({sceneId, report, hash, siteBase}),
    sceneName: resolvedSceneName,
    review: review ?? null,
    buildingExclusions: normalizeBuildingExclusions(buildingExclusions, report),
  };
}

function filenamePart(value, fallback) {
  const cleaned = String(value ?? '')
    .replace(ILLEGAL_FILENAME_CHARACTERS, '')
    .replace(/[\s\u0085]+/gu, ' ').trim();
  const part = Array.from(cleaned).slice(0, 28).join('').replace(/[. ]+$/g, '') || fallback;
  return /^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])\./i.test(part) ? '_' + part : part;
}

const GENERIC_SCENE_WORDS = new Set(['复杂城市','简单城市','三维城市','城市','城区','场景','自定义场景','仿真场景','默认场景','内置场景']);
export function briefPlanTitle(sceneName) {
  const raw = String(sceneName ?? '').replace(/\s+/g, ' ').trim() || FALLBACK_SCENE_NAME;
  let parts = null;
  for (const separator of ['——','—','·','・','|','/','：',':']) {
    if (raw.includes(separator)) { parts = raw.split(separator).map(part => part.trim()).filter(Boolean); break; }
  }
  if (!parts) return `${raw}区域反无装备优化部署方案`;
  parts = parts.filter(part => !GENERIC_SCENE_WORDS.has(part));
  if (!parts.length) return `${raw}区域反无装备优化部署方案`;
  const label = parts.length === 1 ? parts[0]
    : /^(?:.*[市区县])$/.test(parts[0]) ? parts[0] + parts.slice(1).join('')
      : parts[0] + '市' + parts.slice(1).join('');
  return `${label}区域反无装备优化部署方案`;
}

export function briefPlanDisplayName(plan) {
  const name = BRIEF_PLAN_NAMES[plan?.id] ?? trimmedOrNull(plan?.name) ?? trimmedOrNull(plan?.id);
  if (!name) throw new Error('精简版导出方案缺少可读名称。');
  return name;
}

export function orderedBriefPlanIds(report, selectedIds) {
  const selected = selectedIds instanceof Set ? selectedIds : new Set(selectedIds ?? []);
  const comparisonIds = (report?.comparison?.rows ?? []).map(row => row?.id).filter(Boolean);
  const planIds = (report?.plans ?? []).map(plan => plan?.id).filter(Boolean);
  const order = comparisonIds.length ? [...comparisonIds, ...planIds.filter(id => !comparisonIds.includes(id))] : planIds;
  return order.filter((id, index) => selected.has(id) && order.indexOf(id) === index);
}

export function briefDocumentTitle(sceneName, plans = []) {
  const names = plans.map(briefPlanDisplayName);
  if (!names.length || names.length > 3) {
    throw new Error('精简版标题需要 1–3 个不同方案的明确名称。');
  }
  return `${briefPlanTitle(sceneName)}（精简版）（${names.join('、')}）`;
}

export function detailedDocumentTitle(sceneName, plans = []) {
  const names = plans.map(briefPlanDisplayName);
  if (!names.length || names.length > 3) {
    throw new Error('详细版标题需要 1–3 个不同方案的明确名称。');
  }
  return `${briefPlanTitle(sceneName)}（详细版）（${names.join('、')}）`;
}

function filenameTitle(value) {
  const title = String(value ?? '').replace(ILLEGAL_FILENAME_CHARACTERS, '')
    .replace(/[\s\u0085]+/gu, ' ').trim().replace(/[. ]+$/g, '') || '当前场景区域反无装备优化部署方案';
  return /^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])\./i.test(title) ? '_' + title : title;
}

// 精简版采用服务端按核心地名规范化后的文件名；历史服务缺少该头时保留后备名称。
export function planExportResponseFilename(response, fallback) {
  const disposition=response.headers?.get('Content-Disposition')??'';
  const encoded=disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if(!encoded)return fallback;
  try{
    const name=decodeURIComponent(encoded[1].trim());
    return /\.pdf$/i.test(name)?filenameTitle(name):fallback;
  }catch{return fallback;}
}

export function planExportFilename({sceneName, planName, plans, kind = 'full'} = {}) {
  if (kind === 'brief') {
    return `${filenameTitle(briefDocumentTitle(sceneName, plans ?? [{id: 'custom', name: planName ?? '当前方案'}]))}.pdf`;
  }
  const selected = plans?.length ? plans : [{id: 'custom', name: planName ?? '当前方案'}];
  return `${filenameTitle(detailedDocumentTitle(sceneName, selected))}.pdf`;
}

function httpExportError(message, status) {
  const error = new Error(message);
  error.name = 'PlanExportHttpError';
  error.status = status;
  return error;
}

function timeoutExportError(timeoutMs) {
  const error = new Error(`后端排版服务超时（${Math.round(timeoutMs / 1000)} 秒），未返回 PDF。`);
  error.name = 'PlanExportTimeoutError';
  error.status = 0;
  error.code = 'timeout';
  return error;
}

/**
 * 后端明确返回 400/422 表示请求参数有误（中文 error 文案已由后端给出）。
 * 这类错误必须把原因显示给用户，不能静默降级到浏览器端导出。
 */
export function isPlanExportParamError(error) {
  const status = Number(error?.status);
  return status === 400 || status === 422;
}

/**
 * POST /api/export/plan，成功返回 PDF 的 Blob。
 * 非 2xx 读取 JSON 的 error 抛 Error（带 status）；超时通过 AbortController 中断。
 * 外部 signal（用于方案/工况切换取消）与内部超时控制器合并。
 */
function exportRequestBody(payload) {
  if (!payload.report) return JSON.stringify(payload);
  const {report:source, activePlanId} = payload;
  const ids = payload.selectedPlanIds ?? (activePlanId ? [activePlanId] : []);
  // 完整版 v3 与精简版一样按方案对比顺序保留全部勾选方案；
  // 未提供勾选时回退到当前方案，兼容旧调用方。
  const plans = (ids ?? []).map(id => source.plans?.find(plan => plan.id === id)).filter(Boolean).map(plan => ({...plan}));
  const threatsByPlan = {}, emc = {}, blindspots = {};
  for (const id of plans.map(plan => plan.id)) {
    const threats = Object.fromEntries(Object.entries(source.threatsByPlan?.[id] ?? {}).map(
      ([scenario,result]) => [scenario,{summary:result?.summary,
        ...(payload.kind==='brief'&&Array.isArray(result?.perTarget)?{perTarget:result.perTarget.map(
          ({id,routeId,firstDetectionTime,detectedFraction})=>({id,routeId,firstDetectionTime,detectedFraction}))}:{})}],
    ));
    if (source.threatsByPlan?.[id]) threatsByPlan[id] = threats;
    if (source.emc?.[id]) emc[id] = source.emc[id];
    if (source.blindspots?.[id]) blindspots[id] = source.blindspots[id];
  }
  const report = {sceneName:source.sceneName,sceneId:source.sceneId,requestId:source.requestId,settings:source.settings,
    conditions:source.conditions, sampling:source.sampling && {...source.sampling}, plans,
    candidateCount:source.candidateCount,siteCount:source.siteCount,
    comparison:source.comparison,emc,blindspots,threatsByPlan};
  const run = payload.run && {runId: payload.run.runId, createdAt: payload.run.createdAt};
  return JSON.stringify({...payload, report, run});
}

export async function postPlanExport(payload, {signal, timeoutMs = DEFAULT_PLAN_EXPORT_TIMEOUT_MS, onResponse} = {}) {
  const controller = new AbortController();
  let timedOut = false;
  const forwardAbort = () => controller.abort(signal?.reason);
  if (signal) {
    if (signal.aborted) controller.abort(signal.reason);
    else signal.addEventListener('abort', forwardAbort, {once: true});
  }
  const timer =
    Number.isFinite(timeoutMs) && timeoutMs > 0
      ? setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, timeoutMs)
      : null;
  try {
    const response = await fetch(EXPORT_ENDPOINT, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', Accept: 'application/pdf'},
      body: exportRequestBody(payload),
      signal: controller.signal,
    });
    if (!response.ok) {
      let detail = '';
      try {
        const body = await response.json();
        detail = typeof body?.error === 'string' ? body.error : '';
      } catch {
        detail = '';
      }
      throw httpExportError(detail || `后端排版服务返回 HTTP ${response.status}。`, response.status);
    }
    if (payload.templateVersion && response.headers?.get('X-Plan-Template') !== payload.templateVersion) {
      throw httpExportError('后端返回的模板版本与所选版本不符，请检查排版服务。', response.status);
    }
    const blob = await response.blob();
    if (await blob.slice(0, 5).text() !== '%PDF-') {
      throw httpExportError('后端未返回有效的 PDF 文件。', response.status);
    }
    onResponse?.(response);
    return blob;
  } catch (error) {
    if (timedOut) throw timeoutExportError(timeoutMs);
    if (!controller.signal.aborted && error instanceof TypeError) {
      throw httpExportError('无法连接后端排版服务，请确认服务已启动。', 0);
    }
    throw error;
  } finally {
    if (timer) clearTimeout(timer);
    signal?.removeEventListener?.('abort', forwardAbort);
  }
}

/**
 * 探测后端导出服务是否可用：health 返回 ok:true 且声明了可用转换器
 * （word / soffice 任一种；未声明 converters 时按 ok 判断）。
 * 任何网络错误、超时、非 2xx 都返回 false，不抛。
 */
export async function probePlanExport({timeoutMs = DEFAULT_PLAN_EXPORT_PROBE_TIMEOUT_MS} = {}) {
  const controller = new AbortController();
  const timer =
    Number.isFinite(timeoutMs) && timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;
  try {
    const response = await fetch(HEALTH_ENDPOINT, {
      method: 'GET',
      headers: {Accept: 'application/json'},
      cache: 'no-store',
      signal: controller.signal,
    });
    if (!response.ok) return false;
    const data = await response.json();
    if (!data || typeof data !== 'object' || data.ok !== true) return false;
    if (data.templateVersions && Object.entries(PLAN_EXPORT_TEMPLATE_VERSIONS).some(
      ([kind, version]) => data.templateVersions[kind] !== version)) return false;
    if (!Array.isArray(data.converters)) return true;
    return data.converters.includes('word') || data.converters.includes('soffice');
  } catch {
    return false;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/** 创建对象 URL 触发浏览器下载，稍后释放 URL。 */
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  return url;
}
