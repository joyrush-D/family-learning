'use strict';
// VM logic over the actual calendar.js grove code (NOT a browser click; the 360/1440 clicks are run separately). The real
// groveSelect, groveShowDetail, groveCloseDetail, groveOpenOn, groveOpenCancel, groveLoadDay and the real grove click and popstate
// listeners run here; only DOM, history, render, detail markup and the /api/day transport are minimal fictional collaborators.
// Two same-title items with different original IDs each open their own original by exact ID; undated stays 日期未定; an upcoming
// card opens by its exact ID on its own known day; a failed read keeps the list and is retried by ID and day; a pending upcoming
// open belongs to the click that started it: a newer selection, close, collection/scope/tab change, leaving home, back or a child
// switch before its reply means that late reply navigates and opens nothing. No model, network or real data.
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const cal=fs.readFileSync(path.join(__dirname,'calendar.js'),'utf8');
const cut=(a,b)=>{const i=cal.indexOf(a),j=cal.indexOf(b,i+1);assert(i>=0&&j>i,'slice '+a);return cal.slice(i,j)};
const prelude=`var groveOpenWant=null,groveOpenNote=null,groveDay='',groveSelected='',groveScope='open',groveDetailOpen=false,groveLearningFocus=null,groveTab='calendar',page='home';
var child='child-1',renders=0,pending=[],listeners={},classes=new Set();const groveDays=new Map(),groveMaterials=new Map();
var detail={innerHTML:'',dataset:{},focus(){}},root={classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),toggle(){}},dataset:{},querySelector:()=>null};
var document={addEventListener:(t,f)=>{(listeners[t]=listeners[t]||[]).push(f)},querySelector:s=>s==='.grove3'?root:null,getElementById:i=>i==='groveDetail'?detail:null,querySelectorAll:()=>[]};
var window={addEventListener:(t,f)=>{(listeners['w:'+t]=listeners['w:'+t]||[]).push(f)},innerWidth:1440};
var history={state:null,pushState(s){this.state=s},back(){this.state=null}},location={pathname:'/',search:''},AbortSignal={timeout:()=>undefined};
function requestAnimationFrame(){return 0}function currentChild(){return {id:child}}function esc(s){return String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')}
function groveSubjectDot(){return ''}function groveTitleText(r){return r.title}function groveCardSource(r){return r.source||''}function groveRelativeDay(d){return d}
function render(){renders++}function calendarAdd(d){return d}function groveLoadMaterials(){}
function groveDetailHTML(r){return r?'detail:'+r.id+':'+(r.lines||[]).join('|'):'detail:none'}
function apiFetch(url){return new Promise(res=>pending.push({url,res}))}
var same='数学：完成《星河练习》第26页';
var data={today:'2026-11-04',today_view:{'child-1':{groups:[{items:[{id:'AGENT-B',title:same,lines:['B的要求']}]}],
 undated:[{items:[{id:'AGENT-U1',title:same,lines:['U1的要求']},{id:'AGENT-U2',title:same,lines:['U2的要求']}]}],closed:[]}}};
`;
const ctx={};vm.createContext(ctx);
vm.runInContext(prelude+[cut('function groveScopeOf(view,id)','\n'),cut('function groveToday(){','function groveClock('),cut('function groveRows(view){','\n'),
 cut('function groveLaterCardHTML(r,kind){','function groveColumnHTML('),cut('function groveSelect(id,user){','function todayTasksHTML(){')].join('\n'),ctx);
const run=s=>vm.runInContext(s,ctx);
const el=attrs=>{const dataset={};for(const [k,v] of Object.entries(attrs))dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=v;
 return {dataset,closest(sel){return sel.split(',').some(p=>{const m=p.trim().match(/^\[([a-z-]+)\]$/);return !!m&&m[1] in attrs})?this:null}}};
const click=attrs=>{for(const f of ctx.listeners.click)f({target:el(attrs),preventDefault(){}})};
const popstate=()=>{for(const f of ctx.listeners['w:popstate'])f({})};
const flush=async()=>{for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r))};
const answer=async(ok,out)=>{const p=ctx.pending.shift();assert(p,'a day read is in flight');p.res({ok,json:async()=>out});await flush()};
const day=(d,items)=>({child_id:'child-1',day:d,groups:[{items}]});
const F=(id,d)=>({'data-grove-open':id,'data-grove-open-day':d});
const state=()=>({day:ctx.groveDay,selected:ctx.groveSelected,detail:ctx.detail.innerHTML,open:ctx.classes.has('is-detail')});
const today=()=>click({'data-grove-day':'2026-11-04'});
const same=ctx.same;
// Undated, not cancelled: each card opens its own original ID; the flag stays 日期未定 (never today or done).
for(const id of ['AGENT-U1','AGENT-U2']){
 const html=run(`groveLaterCardHTML(${JSON.stringify({id,title:same,subject:'数学',source:'虚构班级群'})},'undated')`);
 assert.match(html,new RegExp(`data-grove-later="${id}"`));assert.match(html,new RegExp(`<button[^>]*data-grove-open="${id}"`));
 assert.match(html,/日期未定/);assert.doesNotMatch(html,/今天|已完成/);
}
assert.match(run(`groveLaterCardHTML({id:'AGENT-C1',title:same},'cancelled')`),/data-grove-open="AGENT-C1"/,'cancelled path unchanged');
// Upcoming brief (id/day/title): the button carries the exact original ID and its known day; no id or day keeps the plain card.
const up=run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'2026-11-06',title:same,subject:'数学'})`);
assert.match(up,/<button[^>]*data-grove-open="AGENT-F2"[^>]*data-grove-open-day="2026-11-06"/);assert.match(up,/data-grove-upcoming-card="AGENT-F2"/);
assert.doesNotMatch(run(`groveUpcomingCardHTML({day:'2026-11-06',title:same})`),/data-grove-open/);
assert.doesNotMatch(run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'unknown',title:same})`),/data-grove-open/);
(async()=>{
 // Real clicks on the two same-title undated cards: each detail is its own original; the day stays unknown (no day is set).
 click({'data-grove-open':'AGENT-U1'});assert.deepEqual(state(),{day:'',selected:'AGENT-U1',detail:'detail:AGENT-U1:U1的要求',open:true});
 assert.equal(ctx.groveScope,'undated');
 click({'data-grove-open':'AGENT-U2'});assert.deepEqual(state(),{day:'',selected:'AGENT-U2',detail:'detail:AGENT-U2:U2的要求',open:true});
 click({'data-grove-detail-close':''});assert.equal(state().open,false);
 // A failed read: nothing opened, still the current day, a short note under that one card only; clicking again retries.
 click(F('AGENT-F2','2026-11-06'));await answer(false,{error:'这一天暂时读不到'});
 assert.deepEqual([ctx.groveDay,ctx.groveSelected,ctx.groveOpenNote.id,ctx.groveOpenNote.text],['','AGENT-U2','AGENT-F2','这一天暂时读不到；记录未更改，可以重试。']);
 assert.match(run(`groveUpcomingCardHTML({id:'AGENT-F2',day:'2026-11-06',title:same})`),/role="alert" data-grove-open-error="AGENT-F2"/);
 assert.doesNotMatch(run(`groveUpcomingCardHTML({id:'AGENT-F1',day:'2026-11-06',title:same})`),/role="alert"/,'another same-title card shows no error');
 click(F('AGENT-F2','2026-11-06'));assert.equal(ctx.pending.length,1,'the retry reads that day again');
 await answer(true,day('2026-11-06',[{id:'AGENT-F1',title:same,lines:['第1—3题']},{id:'AGENT-F2',title:same,lines:['第1—4题']}]));
 assert.deepEqual(state(),{day:'2026-11-06',selected:'AGENT-F2',detail:'detail:AGENT-F2:第1—4题',open:true});assert.equal(ctx.groveOpenNote,null);
 // The other same-title ID on that (read) day opens its own original.
 today();click(F('AGENT-F1','2026-11-06'));await flush();
 assert.deepEqual(state(),{day:'2026-11-06',selected:'AGENT-F1',detail:'detail:AGENT-F1:第1—3题',open:true});
 // That day read, but without this original ID: never the same-title neighbour.
 today();click(F('AGENT-F3','2026-11-07'));await answer(true,day('2026-11-07',[{id:'AGENT-N',title:same,lines:['别的事项']}]));
 assert.deepEqual([ctx.groveDay,ctx.groveOpenNote.id],['','AGENT-F3']);assert.notEqual(ctx.groveSelected,'AGENT-N');
 // Delayed F, then the parent selects B on the current day (real groveSelect): F's reply keeps B and the day.
 click({'data-grove-detail-close':''});click(F('AGENT-F4','2026-11-08'));click({'data-grove-open':'AGENT-B'});
 await answer(true,day('2026-11-08',[{id:'AGENT-F4',title:same,lines:['F4']}]));
 assert.deepEqual(state(),{day:'',selected:'AGENT-B',detail:'detail:AGENT-B:B的要求',open:true});
 // Delayed F, then close: nothing opens and the closed detail stays closed.
 click(F('AGENT-F5','2026-11-09'));click({'data-grove-detail-close':''});await answer(true,day('2026-11-09',[{id:'AGENT-F5',title:same,lines:['F5']}]));
 assert.deepEqual(state(),{day:'',selected:'AGENT-B',detail:'detail:AGENT-B:B的要求',open:false});
 // Delayed F, then a scope part, a tab or a collection set: nothing navigates.
 for(const [attrs,d] of [[{'data-grove-scope':'closed'},'2026-11-10'],[{'data-grove-tab':'wrong'},'2026-11-11'],[{'data-grove-set':'later'},'2026-11-12']]){
  click(F('AGENT-F-'+d,d));click(attrs);await answer(true,day(d,[{id:'AGENT-F-'+d,title:same,lines:['x']}]));
  assert.deepEqual([ctx.groveDay,ctx.groveSelected],['','AGENT-B'],JSON.stringify(attrs));
 }
 // Delayed F, then leaving home (and coming back before its reply), or still away at its reply, or back: nothing navigates.
 click(F('AGENT-F13','2026-11-13'));click({'data-page':'calendar'});ctx.page='calendar';ctx.page='home';
 await answer(true,day('2026-11-13',[{id:'AGENT-F13',title:same,lines:['x']}]));assert.deepEqual([ctx.groveDay,ctx.groveSelected],['','AGENT-B']);
 click(F('AGENT-F14','2026-11-14'));ctx.page='calendar';await answer(true,day('2026-11-14',[{id:'AGENT-F14',title:same,lines:['x']}]));
 ctx.page='home';assert.deepEqual([ctx.groveDay,ctx.groveSelected],['','AGENT-B']);
 click(F('AGENT-F15','2026-11-15'));popstate();await answer(true,day('2026-11-15',[{id:'AGENT-F15',title:same,lines:['x']}]));
 assert.deepEqual([ctx.groveDay,ctx.groveSelected],['','AGENT-B']);
 // A late reply after a child switch opens nothing and keeps the new child's day.
 click(F('AGENT-F16','2026-11-16'));ctx.child='child-2';await answer(true,day('2026-11-16',[{id:'AGENT-F16',title:same,lines:['x']}]));
 assert.deepEqual([ctx.groveDay,ctx.groveSelected,ctx.groveOpenNote],['','AGENT-B',null]);ctx.child='child-1';
 // A new upcoming click after all of these still opens its exact ID on its own day (its own read completion never cancels it).
 click(F('AGENT-F17','2026-11-17'));await answer(true,day('2026-11-17',[{id:'AGENT-F16',title:same,lines:['别的']},{id:'AGENT-F17',title:same,lines:['F17的要求']}]));
 assert.deepEqual(state(),{day:'2026-11-17',selected:'AGENT-F17',detail:'detail:AGENT-F17:F17的要求',open:true});
 assert.equal(ctx.pending.length,0);
 console.log(JSON.stringify({passed:true,kind:'vm-logic-not-browser-click',model_calls:0}));
})().catch(e=>{console.error(e);process.exit(1)});

// Real renderer in a VM (not a browser click; 360/1440 clicks run separately): the actual groveDetailHTML → agendaItemHTML →
// agentItemHTML → requirementHTML render a pending unknown-material card (fictional) from the same shared day_view row lines the
// list shows. The saved goal keeps its own 提交要求 line; another child's row, another id or no row is never borrowed.
{
 const app=fs.readFileSync(path.join(__dirname,'app.js'),'utf8');
 const real=(src,name)=>{const i=src.indexOf('\nfunction '+name+'(');assert(i>=0,'real '+name);const eol=src.indexOf('\n',i+1),line=src.slice(i+1,eol);
  return line.trimEnd().endsWith('{')?src.slice(i+1,src.indexOf('\n}\n',i)+2):line};
 const ID='agent-97848c8dbb417b0de8170677173c72c6',title='语文：完成《识字小卡》练习并家长签名';
 const shared=['完成附件《识字小卡》上的练习。','完成后请家长在卡片下方签名。','明早交给语文老师。','附件具体题目、页题范围、数量和题内完成标准尚未取得。'];
 const goal=[...shared,'提交要求：明早交给语文老师，卡片下方需家长签名'].join('\n');
 const stored={id:ID,kind:'school',child_id:'child-2',title,body:goal,state:'pending',evidence:[{ref:'message:qa-qq-b2:h18-m08',text:'今晚完成附件这张《识字小卡》上的练习，明早交给我。'}],
  plan:{school_task:{change:'new',goal,state:'review',title,submission:'明早交给语文老师，卡片下方需家长签名',reason:'附件原件尚未读取，具体题目、页题范围、数量和题内完成标准未知。'}}};
 const row={id:ID,kind:'school',task_id:'',title,lines:shared,pending_review:true};
 const world={today:'2026-11-04',children:[{id:'child-1',name:'甲'},{id:'child-2',name:'乙'}],tasks:[],records:[],care:{items:[]},agent:{items:[stored]},
  today_calendar:{inbox:[{id:ID,kind:'school',title,child_ids:['child-2'],agenda:{category:'homework',complete_on:'2026-11-04',due_on:'2026-11-05',due_kind:'handback'}}]},
  today_view:{'child-2':{groups:[{items:[row]}]},'child-1':{groups:[{items:[{id:ID,title,lines:['另一孩子的行']}]}]}}};
 const before=JSON.stringify(world),box={};vm.createContext(box);
 vm.runInContext(`var kid='child-2';const groveDays=new Map();var data=${before};function currentChild(){return {id:kid}}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')}function schoolOriginalButtons(refs){return '<span data-originals="'+refs.join(' ')+'"></span>'}
function agendaDateHTML(m){return '<p class="agenda-dates">'+[m.complete_on,m.due_on].join(' ')+'</p>'}function schoolReviewGap(item){return item.plan.school_task.reason}
`+['groveRows','taskInboxItems','agendaSharedLines','agendaItemHTML','groveDetailHTML','groveFollowUpsSectionHTML','groveFollowUps'].map(n=>real(cal,n)).concat(['requirementHTML','schoolKnownBrief','agentItemHTML','schoolPendingOriginalsHTML','schoolMessageIdentity'].map(n=>real(app,n))).join('\n'),box);
 const reqs=html=>{const m=html.match(/<ul class="school-requirements">([\s\S]*?)<\/ul>/);assert(m,'requirements list');return [...m[1].matchAll(/<li>([\s\S]*?)<\/li>/g)].map(x=>x[1])};
 const detail=box.groveDetailHTML(row),listed=reqs(detail),said=listed.join('');
 assert.deepEqual(listed,shared,'the detail reads the same four shared lines the list shows');
 assert.equal(said.match(/家长/g).length,1);assert.equal(said.match(/交给语文老师/g).length,1);assert(!said.includes('提交要求'));
 assert.match(detail,new RegExp('data-agent-item="'+ID+'"'));assert.match(detail,/有信息待补充/);assert.doesNotMatch(detail,/已整理|加入事项/);
 assert.match(detail,/尚未取得/);assert.match(detail,/附件原件尚未读取/);
 assert.equal(box.groveDetailHTML(row),detail,'closing and reopening reads the same card');
 assert.deepEqual(reqs(box.agendaItemHTML(box.data.today_calendar.inbox[0])),shared,'the same calendar entry reads the same row by exact id');
 assert.equal(box.agendaSharedLines({id:'agent-same-title-other',title,child_ids:['child-2']}),null,'a same-title other id is never read');
 box.kid='child-1';assert.equal(box.agendaSharedLines(box.data.today_calendar.inbox[0]),null,'another child never lends its row');
 box.kid='child-2';box.data.today_view={};
 assert.equal(reqs(box.agendaItemHTML(box.data.today_calendar.inbox[0])).length,5,'with no shared row the saved goal reads as saved, not re-parsed in JS');
 box.data.today_view=JSON.parse(before).today_view;assert.equal(JSON.stringify(box.data),before,'goal, body, state, dates and evidence stay as saved');
 console.log('ok real renderer: pending detail, calendar entry and reopen read the shared row once');
}
