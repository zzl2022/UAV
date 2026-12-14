import test from 'node:test';
import assert from 'node:assert/strict';
import {currentRuleRecords} from '../src/task3/rule-records.js';

const plan={id:'A',devices:[{id:'a'},{id:'b'},{id:'c'}]};
const row={rule:{id:'example'},runId:'now',caseRunIds:['now'],planId:'A',status:'已匹配',
 applicableIds:['a','b','c'],deviceIds:['a','b'],basis:'共同说明',evidence:{a:'单独记录',b:' 共同说明 '}};
const view=(rows,scope=plan)=>currentRuleRecords(rows,scope,'now');

test('适用、原始关联和单台说明分别去重，不改写原始记录',()=>{
 const input={...row,applicableIds:['a','b','c','other','a'],deviceIds:['b','a','a','other']};
 const original=structuredClone(input);
 const [record]=view([input]).records;
 assert.deepEqual(record.applicableIds,['a','b','c']);
 assert.deepEqual(record.deviceIds,['b','a']);
 assert.deepEqual(record.individualIds,['a']);
 assert.deepEqual(input,original);
});

test('跨轮、跨方案、未绑定案例均不继承，保留本轮结束的对照记录',()=>{
 for(const patch of [{runId:'old'},{planId:'B'},{caseRunIds:['old']},{caseRunIds:[]}]){
  const result=view([{...row,...patch}]);
  assert.equal(result.linkedRules,0);
  assert.equal(result.records[0].status,'记录待核对');
  assert.deepEqual(result.records[0].caseRunIds,[]);
  assert.equal(result.records[0].evidence,undefined);
 }
 assert.equal(view([{...row,caseRunIds:['old','now']}]).individualDevices,1);
});

test('方案里重号的设备不按先后顺序认领记录，未匹配的旧名单不计数',()=>{
 const result=view([row],{...plan,devices:[...plan.devices,{id:'a'},{}]});
 assert.equal(result.ambiguous,1);
 assert.deepEqual(result.records[0].deviceIds,['b']);
 assert.equal(result.individualDevices,0);
 for(const patch of [{deviceIds:[]},{applicableIds:[]},{status:'本轮未触发'},{deviceIds:['elsewhere']}]){
  const v=view([{...row,...patch}]);
  assert.equal(v.linkedRules,0);
  assert.notEqual(v.records[0].status,'已匹配');
  assert.deepEqual(v.records[0].caseRunIds,[]);
 }
});

test('没有记录、集中在少数条目、全部有记录都按原数显示，跨条目总人数去重',()=>{
 for(const n of [0,1,3,9]){
  const rows=Array.from({length:9},(_,i)=>({...row,rule:{id:String(i)},status:i<n?'已匹配':'本轮未触发'}));
  const result=view(rows);
  assert.equal(result.linkedRules,n);
  assert.equal(result.individualRules,n);
  assert.equal(result.individualDevices,n?1:0);
 }
 assert.equal(view([{...row,evidence:{}}]).individualRules,0);
});
