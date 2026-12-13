import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {historicalEvidence} from '../src/task3/rule-evidence.js';

const book=JSON.parse(readFileSync(new URL('../public/data/cross-map-deployment-rules.json',import.meta.url)));

test('同一张图的两项来源分别核对，后一条反例不能被前一条覆盖',()=>{
 const a={mapId:'m',eligible:true,pass:true};
 const refs=[{id:'a',perMapEvidence:[a]},{id:'b',perMapEvidence:[{...a,pass:false}]}];
 const rule={sourceRuleIds:['a','b'],perMapEvidence:[a]};
 for(const acceptedRules of [refs,[...refs].reverse()]){
  const review=historicalEvidence({acceptedRules},rule);
  assert.deepEqual(review.counts,{support:0,disagree:1,excluded:0,unknown:0});
  assert.equal(review.entries[0].rows.length,2);
 }
});

test('不适用、缺失、重复和反例分开计数，旧版规则也可查看',()=>{
 const row={mapId:'one',eligible:true,pass:true};
 const rule={perMapEvidence:[row,row,{...row,mapId:'two',eligible:false,pass:false},
  {...row,mapId:'three',pass:false},{...row,mapId:'four'}]};
 assert.deepEqual(historicalEvidence({independentMaps:5},rule).counts,
  {support:1,disagree:1,excluded:1,unknown:2});
 assert.equal(historicalEvidence({acceptedRules:[rule]},{sourceRuleIds:['missing'],perMapEvidence:[row]}).counts.unknown,1);
 assert.equal(historicalEvidence({},{}).entries.length,0);
});

test('在同一份发布数据上逐条核对地图分组，不将预留图结果套给事后观察',()=>{
 for(const rule of book.displayRules){
  const review=historicalEvidence(book,rule);
  assert.equal(review.entries.length,book.independentMaps);
  assert.equal(review.counts.unknown,0);
  assert.equal(review.counts.support,rule.supportingMaps.length);
  assert.equal(review.counts.disagree,rule.counterexampleMaps.length);
  assert.ok(review.entries.every(row=>row.name!==row.mapId));
 }
 const second=historicalEvidence(book,book.displayRules[1]);
 assert.equal(second.label,'历史观察');
 assert.match(second.summary,/4 张图支持，5 张图结果不同/);
});
