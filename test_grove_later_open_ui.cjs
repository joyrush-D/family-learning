'use strict';
// Actual calendar.js later/upcoming cards and groveOpenOn run in a VM (NOT a browser click; the 360/1440 click run is separate):
// two fictional same-title items with different original IDs each open their own original by exact ID; an undated one stays
// 日期未定; an upcoming one opens by its exact ID on its own known day through the existing day read; a failed read, a missing
// ID or a late reply after a child switch leaves the current child, day and list untouched and never matches by title.
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const cal=fs.readFileSync(path.join(__dirname,'calendar.js'),'utf8');
const cut=(a,b)=>{const i=cal.indexOf(a),j=cal.indexOf(b,i+1);assert(i>=0&&j>i,'slice '+a);return cal.slice(i,j)};
const prelude=`var groveOpenWant=null,groveOpenNote=null,groveDay='',groveSelected='',groveScope='open',groveDetailOpen=false,groveLearningFocus=null,page='home';
var child='child-1',renders=0,selected=[],loads=[],gate=null;const groveDays=new Map();const data={today:'2026-11-04',today_view:{}};
function currentChild(){return {id:child}}function esc(s){return String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')}
function groveSubjectDot(){return ''}function groveTitleText(r){return r.title}function groveCardSource(r){return r.source||''}function groveRelativeDay(d){return d}
function groveToday(){return null}function render(){renders++}function groveSelect(id){selected.push(id);groveSelected=id}
async function groveLoadDay(day,force){loads.push([child,day,force]);const key=child+'/'+day;groveDays.set(key,{loading:true});if(gate)await gate;groveDays.set(key,next(day))}
var next=()=>({error:'读取超时；记录未更改，可以重试。'});`;
const ctx={};vm.createContext(ctx);
vm.runInContext(prelude+cut('function groveRows(view){','\n')+'\n'+cut('function groveLaterCardHTML(r,kind){','function groveColumnHTML(')+cut('async function groveOpenOn(id,day){','// Build 318'),ctx);
const run=s=>{const v=vm.runInContext(s,ctx);return v&&typeof v==='object'&&typeof v.then!=='function'?JSON.parse(JSON.stringify(v)):v};
const same='数学：完成《星河练习》第26页';
// Undated, not cancelled: each card opens its own original ID; the flag stays 日期未定 (never today or done).
for(const id of ['AGENT-U1','AGENT-U2']){
 const html=run(`groveLaterCardHTML(${JSON.stringify({id,title:same,subject:'数学',source:'虚构班级群'})},'undated')`);
 assert.match(html,new RegExp(`data-grove-later="${id}"`));assert.match(html,new RegExp(`<button[^>]*data-grove-open="${id}"`));
 assert.match(html,/日期未定/);assert.doesNotMatch(html,/今天|已完成/);
}
assert.match(run(`groveLaterCardHTML({id:'AGENT-C1',title:'${same}'},'cancelled')`),/data-grove-open="AGENT-C1"/,'cancelled path unchanged');
// Upcoming brief (id/day/title): the button carries the exact original ID and its known day; no id or day keeps the plain card.
const up=run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'2026-11-06',title:'${same}',subject:'数学'})`);
assert.match(up,/<button[^>]*data-grove-open="AGENT-F2"[^>]*data-grove-open-day="2026-11-06"/);assert.match(up,/data-grove-upcoming-card="AGENT-F2"/);
assert.doesNotMatch(run(`groveUpcomingCardHTML({day:'2026-11-06',title:'${same}'})`),/data-grove-open/);
assert.doesNotMatch(run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'unknown',title:'${same}'})`),/data-grove-open/);
(async()=>{
 // A failed read: nothing opened, still the current day and child, a short note under that one card only.
 await run(`groveOpenOn('AGENT-F2','2026-11-06')`);
 assert.deepEqual(run('[groveDay,selected.length,groveOpenNote&&groveOpenNote.id,groveOpenNote&&groveOpenNote.text]'),['',0,'AGENT-F2','读取超时；记录未更改，可以重试。']);
 assert.match(run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'2026-11-06',title:'${same}'})`),/role="alert" data-grove-open-error="AGENT-F2"/);
 assert.doesNotMatch(run(`groveUpcomingCardHTML({id:'AGENT-F1',day:'2026-11-06',title:'${same}'})`),/role="alert"/,'another same-title card shows no error');
 // That day read, but without this original ID: never the same-title neighbour.
 run(`next=()=>({groups:[{items:[{id:'AGENT-F1',title:'${same}',lines:['第1—3题']}]}]})`);
 await run(`groveOpenOn('AGENT-F2','2026-11-06')`);
 assert.deepEqual(run('[groveDay,selected.length,groveOpenNote&&groveOpenNote.id]'),['',0,'AGENT-F2']);
 // Read and present: that day opens, the exact ID only; the other same-title ID opens its own.
 run(`next=()=>({groups:[{items:[{id:'AGENT-F1',title:'${same}',lines:['第1—3题']},{id:'AGENT-F2',title:'${same}',lines:['第1—4题']}]}]})`);
 await run(`groveOpenOn('AGENT-F2','2026-11-06')`);
 assert.deepEqual(run('[groveDay,selected.join(),groveOpenNote]'),['2026-11-06','AGENT-F2',null]);
 run(`groveDay='';selected=[]`);await run(`groveOpenOn('AGENT-F1','2026-11-06')`);assert.equal(run('selected.join()'),'AGENT-F1');
 // A late reply after a child switch (or a later click) opens nothing and keeps the new child's day.
 run(`groveDay='';selected=[];groveDays.clear();let open;gate=new Promise(r=>open=r);globalThis.release=open`);  // a real read in flight
 const pending=run(`groveOpenOn('AGENT-F2','2026-11-06')`);run(`child='child-2'`);run('release()');await pending;
 assert.deepEqual(run('[groveDay,selected.length,groveOpenNote]'),['',0,null]);
 console.log(JSON.stringify({passed:true,kind:'vm-logic-not-browser-click',model_calls:0}));
})().catch(e=>{console.error(e);process.exit(1)});
