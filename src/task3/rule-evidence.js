// Only the archived per-map results are counted. A live match is never a new observation.
export function historicalEvidence(book, rule) {
 const references = rule.sourceRuleIds?.length
  ? [...new Set(rule.sourceRuleIds)].map(id => book.acceptedRules?.find(source => source.id === id))
  : [rule];
 const maps = new Set([...(book.displayRuleGeneration?.maps ?? []),
  ...(book.validationPolicy?.discoveryMaps ?? []), ...(book.validationPolicy?.holdoutMaps ?? [])]);
 const groups = references.map(source => {
  const byMap = new Map();
  for (const row of source?.perMapEvidence ?? []) {
   if (!row?.mapId) continue;
   maps.add(row.mapId);
   // A duplicate cannot be counted as two confirmations or resolved by row order.
   byMap.set(row.mapId, byMap.has(row.mapId) ? null : row);
  }
  return byMap;
 });
 for (const row of rule.perMapEvidence ?? []) if (row?.mapId) maps.add(row.mapId);
 const counts = {support:0, disagree:0, excluded:0, unknown:0};
 const entries = [];
 for (const mapId of maps) {
  const rows = groups.map(group => group.get(mapId));
  let result = 'unknown';
  if (rows.some(r => r?.eligible === true && r.pass === false)) result = 'disagree';
  else if (rows.some(r => r?.eligible === false)) result = 'excluded';
  else if (rows.every(r => r?.eligible === true && r.pass === true)) result = 'support';
  counts[result]++;
  entries.push({mapId, name:book.studyMapNames?.[mapId] || mapId, result, rows});
 }
 counts.unknown += Math.max(0, (book.independentMaps ?? 0) - maps.size);
 const descriptive = rule.evidenceClass === 'descriptive-cross-map-statistics';
 const exploratory = references.some(r => r?.evidenceClass === 'exploratory-cross-map-comparison');
 const label = descriptive ? '历史观察' : exploratory ? '多项条件一起变化' :
  references.every(r => r?.evidenceClass === 'model-consistency-and-map-check') ? '模型核对' : '历史记录';
 const {support, disagree, excluded, unknown} = counts;
 const parts = [];
 if (support) parts.push(support + ' 张图支持');
 if (disagree) parts.push(disagree + ' 张图结果不同');
 if (excluded) parts.push(excluded + ' 张图不适用');
 if (unknown) parts.push(unknown + ' 张图记录不全');
 const summary = parts.length ? parts.join('，') + '。' : '没有可核对的逐图记录。';
 const note = disagree ? '换一张图，结果可能不同。' :
  descriptive ? '这些记录说明当时看到了什么，不能据此认定原因。' :
  exploratory ? '几项条件同时变了，无法分清每一项的影响。' :
  references.length > 1 ? '同一张图上，各项记录都支持才计一次。' : '';
 return {entries, counts, label, summary, note, references};
}
