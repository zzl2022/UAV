import {TYPES} from '../sensors/presets.js';
import {TASK3_DEFAULT_SETTINGS as defaults} from './scope.js';

// Preserve edits across inventory changes by saved profile, including custom models.
export function equipmentInputs(summary,fields){
 const prices=new Map();
 function render(snapshot){
  const selected=snapshot.selectedEquipment??[];
  summary.replaceChildren();
  fields.replaceChildren();
  for(const {presetId,profileId=presetId,type,name} of selected){
   const row=document.createElement('div');
   row.className='task3-equip';
   row.dataset.presetId=presetId;
   row.dataset.profileId=profileId;
   row.textContent=TYPES[type]+' · '+name;
   summary.append(row);

   const label=document.createElement('label'),input=document.createElement('input');
   label.textContent=name;
   Object.assign(input,{type:'number',min:'0.1',max:'100',step:'any',required:true});
   Object.assign(input.dataset,{cost:type,presetId,profileId});
   input.value=prices.get(profileId)??defaults.costs[type];
   input.setAttribute('aria-label',name+' 成本');
   input.oninput=()=>{
    prices.set(profileId,input.value);
    input.setAttribute('aria-invalid',String(!input.validity.valid));
   };
   label.append(input);fields.append(label);
  }
  if(!selected.length){
   summary.textContent='装备库中没有可用于攻防仿真推演的装备。';
   fields.textContent='加入可推演的装备后，在这里填写型号成本。';
  }
  const inactive=snapshot.inactiveEquipment??[];
  if(inactive.length){
   const details=document.createElement('details'),title=document.createElement('summary');
   title.textContent='未参与推演的装备（'+inactive.length+'）';details.append(title);
   for(const {name,reason} of inactive){
    const row=document.createElement('div');row.textContent=name+' · '+reason;details.append(row);
   }
   summary.append(details);
  }
 }
 function read(snapshot){
  const costs={...defaults.costs},modelCosts={};
  const inputs=fields.querySelectorAll('input');
  if(inputs.length!==snapshot.selectedEquipment.length)throw Error('装备清单已更新，请重新核对型号成本。');
  for(const [i,input] of inputs.entries()){
   const {presetId,profileId=presetId,type,name}=snapshot.selectedEquipment[i];
   if(input.dataset.profileId!==profileId||input.dataset.presetId!==presetId||input.dataset.cost!==type)
    throw Error('型号成本与装备清单不一致，请重新核对。');
   if(!input.validity.valid){
    input.setAttribute('aria-invalid','true');
    throw Error(name+' 的相对成本必须在 0.1 至 100 之间。');
   }
   modelCosts[presetId]=input.valueAsNumber;
   if(snapshot.selectedEquipment.filter(item=>item.type===type).length===1)costs[type]=input.valueAsNumber;
  }
  return {costs,modelCosts};
 }
 return {render,read,reset(snapshot){prices.clear();render(snapshot);}};
}
