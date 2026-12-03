// Synthetic calendar UI checks. No family API, external service or persistent data.
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm');
const {readFileSync}=require('node:fs'),{randomUUID}=require('node:crypto');
const source=readFileSync(__dirname+'/calendar.js','utf8');
const clean=x=>JSON.parse(JSON.stringify(x));
const escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function harness(){
 const elements=new Map(),handlers={},h={calls:[],notices:[],renders:0,width:1440};
 const names=['id','version','title','category','day','start_time','end_time','location','note','status','repeat','until','repeat_monthdays'];
 const get=id=>{if(!elements.has(id))elements.set(id,{innerHTML:'',textContent:'',value:'',disabled:false,open:false,classList:{toggle(){}},setAttribute(){},addEventListener(){},showModal(){this.open=true},close(){this.open=false},focus(){h.focus=id},select(){this.selectionStart=0;this.selectionEnd=this.value.length},setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end},reset(){},querySelectorAll(){return[]},elements:Object.fromEntries(names.map(n=>[n,{value:'',disabled:false}]))});return elements.get(id)};
 h.reply=async()=>({ok:true,status:200,json:async()=>({events:[],timetables:[],source_error:''})});
 const ctx=vm.createContext({data:{today:'2026-09-08',token:'synthetic-first-token',children:[{id:'child-a',name:'小溪'},{id:'child-b',name:'小岚'}],tasks:[]},page:'calendar',child:'小溪',currentChild:()=>ctx.data.children.find(c=>c.name===ctx.child),selectChild:id=>{const selected=ctx.data.children.find(c=>c.id===id);if(!selected)return false;ctx.child=selected.name;return true},window:{addEventListener(){}},matchMedia:q=>{const m=/\(min-width:\s*(\d+)px\)/.exec(q);return {media:q,matches:!!m&&h.width>=Number(m[1])}},document:{addEventListener(k,f){const prior=handlers[k];handlers[k]=e=>{prior?.(e);f(e)}},querySelectorAll(){return[]}},$:get,esc:escape,sourceCoverageHTML:()=>'<div data-synthetic-source-state>虚构读取状态</div>',currentSources:()=>[],currentSourceStatus:()=> '最近读取成功',schoolProcessingHTML:()=>'',endpoint:p=>'/family/'+p.replace(/^\//,''),status:t=>t.update.status,taskDismissed:t=>['不参加','不适用'].includes(t.update.status),taskStatusLabel:v=>v==='不适用'?'无需处理':v,taskReviewDue:t=>!!t?.focus?.review_on&&t.focus.mode!=='next'&&t.focus.review_on<='2026-09-08',render:()=>h.renders++,toast:s=>h.notices.push(s),crypto:{randomUUID},AbortController,setTimeout,clearTimeout,apiFetch:async(p,o)=>{h.calls.push({path:p,...o});return h.reply(p,o)},load:async()=>{},FormData:class{constructor(){return Object.entries(Object.fromEntries(names.map(n=>[n,get('#calendarForm').elements[n].value])))} }});
 Object.assign(ctx,{URL,location:{href:'https://family.example/family/?child=child-a#week'},navigator:{clipboard:{async writeText(value){h.copied=value}}}});
 const app=readFileSync(__dirname+'/app.js','utf8');vm.runInContext(app.slice(app.indexOf('function exactTaskDay('),app.indexOf('function todayChildHTML(')),ctx);
 vm.runInContext(source,ctx);ctx.calendarHTML();Object.assign(h,{ctx,get,state:()=>vm.runInContext('calendarState',ctx),pending:()=>vm.runInContext('calendarPending',ctx),click:handlers.click});return h;
}
const event=(extra={})=>({id:'a'.repeat(32),version:1,child_ids:['child-a','child-b'],title:'虚构共同阅读',category:'family',day:'2026-09-12',series_day:'2026-09-05',start_time:'',end_time:'',location:'',note:'',status:'tentative',repeat:'weekly',until:'',editable:true,source:'',task_id:'',...extra});
test('new notices do not hide older or undated pending administrative requirements',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.agendaItemHTML=x=>`<article data-notice="${x.id}">${x.title}</article>`;
 const row=(id,published,extra={})=>({id,task_id:'',kind:'school',child_ids:['child-a'],title:id,closed:false,agenda:{category:'todo',box:'inbox',published_on:published,due_on:'',scheduled_on:''},...extra});
 const older=row('print-and-sign','2026-09-02'),unknown=row('unknown-publication',''),newer=row('activity-receipt','2026-09-07');
 const excluded=[row('sibling','2026-09-07',{child_ids:['child-b']}),row('closed','2026-09-07',{closed:true}),row('wish','2026-09-07',{agenda:{...older.agenda,box:'wish'}}),row('future-plan','2026-09-07',{agenda:{...older.agenda,scheduled_on:'2026-09-09'}}),row('future-publication','2026-09-09')];
 d.today_calendar={inbox:[older],events:[],timetables:[]};assert.match(h.ctx.todayTasksHTML().split('id="subject-科目待定"')[1].split('</section>')[0],/data-notice="print-and-sign"/);
 d.today_calendar.inbox.push(newer,unknown,...excluded);const before=JSON.stringify(d.today_calendar),html=h.ctx.todayTasksHTML(),todo=html.split('id="subject-科目待定"')[1].split('</section>')[0];
 for(const id of ['print-and-sign','activity-receipt','unknown-publication']){assert.match(todo,new RegExp('data-notice="'+id+'"'),'received pending administration is directly visible: '+id);assert.equal((html.match(new RegExp('data-notice="'+id+'"','g'))||[]).length,1)}
 // No subject in their own words: one 科目待定 section, never a parallel type section or a folded backlog; type stays on each card.
 assert.match(todo,/科目待定 · 0/);assert.match(todo,/待核对 3/);assert.equal((todo.match(/data-subject-item="[^"]+" data-category="todo"/g)||[]).length,3,'three pending cards, each typed as a todo');assert.equal((todo.match(/class="subject-item-kind" data-category="todo"/g)||[]).length,1,'consecutive todo cards share one type label, which is not a card');assert.doesNotMatch(html,/id="task-group-|today-backlog/);
 for(const x of excluded)assert.doesNotMatch(html,new RegExp('data-notice="'+x.id+'"'));
 assert.ok(todo.indexOf('data-notice="activity-receipt"')<todo.indexOf('data-notice="print-and-sign"'));assert.ok(todo.indexOf('data-notice="print-and-sign"')<todo.indexOf('data-notice="unknown-publication"'));
 assert.equal(JSON.stringify(d.today_calendar),before,'rendering preserves original dates, states and requirements');
 assert.equal(h.ctx.todayTasksHTML(),html,'reopening retains the complete pending list');
 h.ctx.child='小岚';const sibling=h.ctx.todayTasksHTML();assert.match(sibling,/data-notice="sibling"/);assert.doesNotMatch(sibling,/data-notice="print-and-sign"|data-notice="activity-receipt"|data-notice="unknown-publication"/);
});
test('a teacher check day reads as the check; deadline, handback and event keep their own labels',()=>{
 const h=harness(),m={published_at:'2026-10-21T16:10:00+08:00',published_on:'2026-10-21',complete_on:'2026-10-21',due_on:'2026-10-22',due_kind:'inspection'};
 const html=h.ctx.agendaDateHTML(m,'2026-10-21');
 assert.match(html,/今天完成：2026-10-21/);assert.match(html,/检查：2026-10-22/);assert.doesNotMatch(html,/(?:截止|交回)：2026-10-22/);assert.match(html,/发布：2026-10-21 16:10/);
 assert.match(h.ctx.agendaDateHTML({...m,due_kind:'deadline'},'2026-10-21'),/截止：2026-10-22/);
 assert.match(h.ctx.agendaDateHTML({...m,due_kind:'handback'},'2026-10-21'),/交回：2026-10-22/);
 assert.match(h.ctx.agendaDateHTML({...m,due_kind:'event'},'2026-10-21'),/活动日期：2026-10-22/);
});
test('a saved "none given" teacher day asks nothing to check; any other missing day still does, and known days keep their labels',()=>{
 const h=harness(),none=h.ctx.agendaDateHTML({published_on:'2026-10-21',due_on:'',scheduled_on:'2026-10-23'},'2026-10-22',false,true);
 assert.doesNotMatch(none,/截止/,'the teacher gave no day: no deadline and nothing to check');assert.match(none,/发布：2026-10-21/);assert.match(none,/计划：2026-10-23/,'a family plan stays a plan');
 assert.match(h.ctx.agendaDateHTML({published_on:'2026-10-21',due_on:'',scheduled_on:'2026-10-23'},'2026-10-22'),/截止待核对/,'an unread, ambiguous or old-cache missing day stays to check');
 const kept={published_on:'2026-10-15',complete_on:'2026-10-24',due_on:'2026-10-27',due_kind:'handback'};
 assert.match(h.ctx.agendaDateHTML(kept,'2026-10-22',false,true),/完成：2026-10-24[\s\S]*交回：2026-10-27/,'a known day is never hidden');
 assert.match(h.ctx.agendaDateHTML({...kept,complete_on:'',due_on:'2026-10-20',due_kind:'inspection'},'2026-10-22',false,true),/已过 · 检查：2026-10-20/);
 assert.match(h.ctx.agendaDateHTML({...kept,complete_on:'',due_on:'2026-10-20',due_kind:'deadline'},'2026-10-22',false,true),/逾期 · 截止：2026-10-20/);
 assert.match(h.ctx.agendaDateHTML({...kept,complete_on:'',due_on:'2026-10-25',due_kind:'event'},'2026-10-22',false,true),/活动日期：2026-10-25/);
});
test('the child and after-school cards read the same teacher check day as the parent card',()=>{
 const child=readFileSync(__dirname+'/child.js','utf8'),study=readFileSync(__dirname+'/study.js','utf8'),ctx=vm.createContext({});
 vm.runInContext(child.slice(child.indexOf('function studyDays('),child.indexOf('\n// The same read-only projection')),ctx);
 const line=study.slice(study.indexOf('const taskDays='));vm.runInContext(line.slice(0,line.indexOf('\n')),ctx);
 const c01={source_task_complete_on:'2026-10-21',source_task_due:'2026-10-22',source_task_handback_on:'',source_task_inspection_on:'2026-10-22'};
 for(const days of [vm.runInContext('studyDays',ctx),vm.runInContext('taskDays',ctx)]){
  assert.equal(days(c01),'完成：2026-10-21 · 检查：2026-10-22');
  // An older payload without the field, a plain deadline, a handback and a parent's own date keep their own labels.
  assert.equal(days({...c01,source_task_inspection_on:undefined}),'完成：2026-10-21 · 原截止：2026-10-22');
  assert.equal(days({...c01,source_task_inspection_on:''}),'完成：2026-10-21 · 原截止：2026-10-22');
  assert.equal(days({...c01,source_task_inspection_on:'',source_task_handback_on:'2026-10-22'}),'完成：2026-10-21 · 交回：2026-10-22');
  assert.equal(days({source_task_complete_on:'',source_task_due:'2026-10-23',source_task_handback_on:'',source_task_inspection_on:''}),'原截止：2026-10-23');
 }
});
test('a teacher handback day equal to the saved due reads once on the child and after-school cards',()=>{
 const child=readFileSync(__dirname+'/child.js','utf8'),study=readFileSync(__dirname+'/study.js','utf8'),ctx=vm.createContext({});
 vm.runInContext(child.slice(child.indexOf('function studyDays('),child.indexOf('\n// The same read-only projection')),ctx);
 const line=study.slice(study.indexOf('const taskDays='));vm.runInContext(line.slice(0,line.indexOf('\n')),ctx);
 const receipt={source_task_complete_on:'2026-10-21',source_task_due:'2026-10-22',source_task_handback_on:'2026-10-22',source_task_inspection_on:''};
 for(const days of [vm.runInContext('studyDays',ctx),vm.runInContext('taskDays',ctx)]){
  assert.equal(days(receipt),'完成：2026-10-21 · 交回：2026-10-22');
  // A different saved due still shows; an older payload without the role keeps its old fallback.
  assert.equal(days({...receipt,source_task_due:'2026-10-23'}),'完成：2026-10-21 · 交回：2026-10-22 · 原截止：2026-10-23');
  assert.equal(days({source_task_complete_on:'2026-10-21',source_task_due:'2026-10-22'}),'完成：2026-10-21 · 原截止：2026-10-22');
 }
});
test('the parent after-school card reads the same requirement lines as Today and the child card',()=>{
 const study=readFileSync(__dirname+'/study.js','utf8'),ctx=vm.createContext({});
 const line=study.slice(study.indexOf('const taskRequirement='));vm.runInContext(line.slice(0,line.indexOf('\n')),ctx);
 const requirement=vm.runInContext('taskRequirement',ctx);
 const raw='今晚将课本第20页的对话朗读三遍；请家长听完后在这一页签字；明天早读检查。\n提交要求：家长听完后在第20页签字，明天早读检查。';
 const lines=['今晚将课本第20页的对话朗读三遍；请家长听完后在这一页签字；明天早读检查。'];
 const shown=requirement({source_task_action:raw,source_task_action_lines:lines});
 assert.equal(shown,lines[0]);assert.equal((shown.match(/签字/g)||[]).length,1);assert.equal((shown.match(/早读检查/g)||[]).length,1);
 // An older payload without the lines keeps the saved action; N08's two materials stay exactly as the shared projection gives them.
 assert.equal(requirement({source_task_action:raw}),raw);
 const n08=['朗读课本第20页；家长在听写本本页签字。','提交要求：家长在听写本第20页签字。'];
 assert.equal(requirement({source_task_action:n08.join('\n'),source_task_action_lines:n08}),n08.join('\n'));
 // The card's 行动要求 consumes it, under the existing next-step and unavailable-source rules.
 assert.match(study,/行动要求：\$\{esc\(taskRequirement\(item\)\)\}/);
 assert.match(study,/item\.source_task_action===null\?'<p class="study-warning">原事项暂时无法核对/);
});
test('date navigation crosses month/year and leap day without local timezone shifts',()=>{
 const h=harness();assert.equal(h.ctx.calendarMonday('2027-01-01'),'2026-12-28');assert.equal(h.ctx.calendarAdd('2024-02-28',1),'2024-02-29');assert.equal(h.ctx.calendarAdd('2026-12-31',1),'2027-01-01');
 h.ctx.calendarNavigate('2027-01-03');assert.deepEqual(clean(h.ctx.calendarDays()),['2026-12-28','2026-12-29','2026-12-30','2026-12-31','2027-01-01','2027-01-02','2027-01-03']);
});
test('shared activities appear once per selected child; read-only schools link to current task',()=>{
 const h=harness(),s=h.state(),items=[event(),event({id:'b'.repeat(32),child_ids:['child-b']})];h.ctx.child='小溪';s.childID='child-a';assert.equal(h.ctx.calendarItems(items,'2026-09-12').length,1);h.ctx.child='小岚';s.childID='child-b';assert.equal(h.ctx.calendarItems(items,'2026-09-12').length,2);h.ctx.child='未知档案';s.childID='invalid-child';assert.equal(h.ctx.calendarItems(items,'2026-09-12').length,0,'invalid child cannot expand the view to all children');
 h.ctx.data.tasks=[{id:'X1',child:'小溪',update:{status:'不适用'}}];const html=h.ctx.calendarEventHTML(event({id:'source:x',task_id:'X1',editable:false,status:'confirmed'}));assert.match(html,/核对原事项/);assert.match(html,/小溪：无需处理/);assert.match(html,/calendar-confirmed/);assert.doesNotMatch(html,/小岚：无需处理|学校已取消/);assert.doesNotMatch(html,/data-calendar-edit/);h.ctx.data.tasks[0].update.status='不参加';assert.match(h.ctx.calendarEventHTML(event({task_id:'X1'})),/小溪：不参加/);h.ctx.data.tasks[0].child='未知归属';assert.doesNotMatch(h.ctx.calendarEventHTML(event({task_id:'X1'})),/家庭决定|：不参加/);
});
test('calendar has no all-children choice and new plans start with the current child',()=>{
 const h=harness();assert.doesNotMatch(h.ctx.calendarHTML(),/data-calendar-child=""/);assert.match(h.ctx.calendarHTML(),/data-calendar-child="child-a" aria-pressed="true"/);h.ctx.calendarOpen();assert.match(h.get('#calendarChildChoices').innerHTML,/value="child-a" checked/);assert.doesNotMatch(h.get('#calendarChildChoices').innerHTML,/value="child-b" checked/);h.ctx.selectChild('child-b');h.ctx.calendarOpen();assert.match(h.get('#calendarChildChoices').innerHTML,/value="child-b" checked/);assert.doesNotMatch(h.get('#calendarChildChoices').innerHTML,/value="child-a" checked/);assert.equal(h.calls.length,0,'opening an arrangement never saves it');
});
test('one day files its lessons, family plans and items under their own subjects instead of a plans-and-lessons section',()=>{
 const h=harness(),day='2026-09-08',lesson=(slot,title)=>({slot,title});
 h.state().result={source_error:'',events:[event({id:'b'.repeat(32),title:'虚构数学补习',day,repeat:'none'}),event({id:'c'.repeat(32),title:'虚构游泳',day,repeat:'none'})],
  timetables:[{id:'synthetic-tt',child_id:'child-a',day,title:'虚构课表',sessions:[lesson('第1节','数学'),lesson('第2节','美术史'),lesson('第3节','班会')],note:'',source:'',uploads:[]}],
  inbox:[{id:'calendar:'+'b'.repeat(32),kind:'event',title:'虚构数学补习',child_ids:['child-a'],agenda:{subjects:['数学'],subject_state:'known'}},{id:'calendar:'+'c'.repeat(32),kind:'event',title:'虚构游泳',child_ids:['child-a'],agenda:{subjects:[],subject_state:'general'}}]};
 const html=h.ctx.calendarAgendaHTML(),heads=[...html.matchAll(/<section class="card agenda-group"><h2>([^<]+)<\/h2>/g)].map(m=>m[1]);
 assert.deepEqual(heads,['数学','美术史','班会','综合事务']);  // A custom course keeps the timetable's own name; never cut to 美术.
 assert.match(html,/<h2>数学<\/h2><p class="subject-lesson"><span class="chip">课表 第1节<\/span> <strong>数学<\/strong><\/p>[^]*虚构数学补习/);
 assert.doesNotMatch(html,/手动计划与课程|作业与待办/);
 assert.match(html,/calendar-day-timetables[^]*data-query-target="timetable:synthetic-tt:2026-09-08"[^]*3 个节次/);  // The record, its slots and correction stay reachable.
});
test('source/title fields are escaped and the selected day keeps missing timetable explicit',()=>{
 const h=harness();h.state().result={events:[],timetables:[],source_error:''};assert.match(h.ctx.calendarAgendaHTML(),/当天课表尚未提供/);assert.match(h.ctx.calendarAgendaHTML(),/2026-09-08/);
 const html=h.ctx.calendarEventHTML(event({title:'<img src=x onerror="bad()">',note:'<script>bad()</script>',source:'"<&',status:'cancelled'}));assert.doesNotMatch(html,/<img|<script>/);assert.match(html,/已取消/);assert.match(html,/&lt;img/);assert.match(html,/时间未填写/);
});
test('preparation stays outside collapsed metadata, even without a source',()=>{
 const h=harness(),note='先领取材料\n带上水杯和已经签字的回执',html=h.ctx.calendarEventHTML(event({note,source:'虚构通知'}));
 assert.ok(html.indexOf('class="source calendar-requirements"')<html.indexOf('<details>'));
 assert.ok(html.indexOf(note)<html.indexOf('<details>'));
 assert.ok(html.indexOf('出处：虚构通知')>html.indexOf('<details>'));
 assert.match(html,/2026-09-12/);
 const ordinary=h.ctx.calendarEventHTML(event({note,repeat:'none',source:''}));assert.match(ordinary,/calendar-requirements/);assert.doesNotMatch(ordinary,/<details>/);
 assert.match(h.ctx.calendarEventHTML(event({note:'',source:''})),/起点 2026-09-05/,'weekly rules remain reachable without a source');
});
test('editing a weekly instance starts at the series date and weekend suggestions only open a tentative draft',async()=>{
 const h=harness();h.ctx.calendarOpen(event());assert.equal(h.get('#calendarForm').elements.day.value,'2026-09-05');assert.match(h.get('#calendarEditNote').textContent,/修改未单独处理的重复日期/);assert.equal(h.calls.length,0);
 h.get('#calendarWeekendDay').value='2026-09-13';const b={dataset:{calendarDraft:'运动'},hasAttribute(){return false}};await h.click({target:{closest:s=>s==='button'?b:null}});assert.equal(h.get('#calendarForm').elements.day.value,'2026-09-13');assert.equal(h.get('#calendarForm').elements.status.value,'tentative');assert.equal(h.calls.length,0);
});
test('a material card shows its saved page scope, keeps a missing resource apart from an unclear reading, and 360 is not the wide layout',()=>{
 const h=harness();h.width=360;assert.equal(h.ctx.groveWide(),false);h.width=1440;assert.equal(h.ctx.groveWide(),true);
 const card=h.ctx.groveMaterialHTML({source:{type:'upload',id:'u-pdf'},name:'虚构春游通知.pdf',origin:'school',role_label:'学校消息原件',state:'ready',label:'已整理全部2页',
  summary:'周五带水壶。',unclear:[],missing:['听力音频未随附'],scope:'共2页，已整理第1–2页',explanation:''});
 assert.match(card,/data-material-state="ready"/);assert.match(card,/共2页，已整理第1–2页/);assert.match(card,/执行还缺：听力音频未随附/);assert.doesNotMatch(card,/看不清/);
 const saved=h.ctx.groveMaterialHTML({source:{type:'upload',id:'u-img'},name:'虚构回执.png',role_label:'这项作业里上传的',state:'saved',label:'原件已保存'});
 assert.match(saved,/原件已保存/);assert.doesNotMatch(saved,/data-material-scope|data-material-missing/);
});
test('a late response from a previous week cannot replace the selected week',async()=>{
 const h=harness(),pending=[];h.reply=()=>new Promise(resolve=>pending.push(resolve));const first=h.ctx.calendarRead();h.ctx.calendarNavigate('2026-09-15');const second=h.ctx.calendarRead();
 pending[1]({ok:true,json:async()=>({events:[event({title:'new week'})],timetables:[],source_error:''})});await second;
 pending[0]({ok:true,json:async()=>({events:[event({title:'old week'})],timetables:[],source_error:''})});await first;assert.equal(h.state().result.events[0].title,'new week');assert.equal(h.state().range,'2026-09-14/2026-09-20');
});
test('lost save response preserves body and id; after token refresh retry uses the same body',async()=>{
 const h=harness(),payload={id:'a'.repeat(32),version:0,child_ids:['child-a'],title:'虚构散步'};h.reply=async()=>{throw Error('lost reply')};await assert.rejects(h.ctx.calendarRequest(payload));const body=h.calls[0].body;assert.equal(h.pending(),body);
 h.reply=async()=>({ok:false,status:403,json:async()=>({error:'synthetic auth expired'})});await assert.rejects(h.ctx.calendarRequest({...payload,title:'must not replace pending'}));assert.equal(h.pending(),body);
 // Closing the dialog leaves the pending operation intact. Global load updates data.token.
 h.get('#calendarDialog').close();h.ctx.data.token='synthetic-refreshed-token';h.reply=async()=>({ok:true,status:200,json:async()=>({event:{id:payload.id,version:1}})});await h.ctx.calendarRequest(payload);
 assert.ok(h.calls.every(c=>c.body===body));assert.equal(h.calls.at(-1).headers['X-Family-Token'],'synthetic-refreshed-token');assert.equal(h.pending(),null);
});
test('a definite validation/conflict response permits correction and failed reads can be retried',async()=>{
 const h=harness();for(const status of [400,409]){h.reply=async()=>({ok:false,status,json:async()=>({error:'synthetic rejection'})});await assert.rejects(h.ctx.calendarRequest({id:'a'.repeat(32),version:0}));assert.equal(h.pending(),null)}
 h.reply=async()=>{throw Error('synthetic unavailable')};await h.ctx.calendarRead();assert.match(h.state().error,/unavailable/);h.ctx.calendarInvalidate();h.reply=async()=>({ok:true,json:async()=>({events:[],timetables:[],source_error:'synthetic source gap'})});await h.ctx.calendarRead();assert.equal(h.state().error,'');assert.match(h.ctx.calendarAgendaHTML(),/synthetic source gap/);
});
test('phone subscription keeps HTTPS deployment prefix without page filters or credentials',async()=>{
 const h=harness();h.ctx.location.href='https://synthetic-user:synthetic-password@family.example/family/?child=child-a#week';
 h.ctx.calendarSyncOpen();assert.equal(h.get('#calendarSyncURL').value,'https://family.example/family/calendar.ics');assert.equal(h.get('#calendarSyncAddress').hidden,false);
 await h.ctx.calendarSyncCopy();assert.equal(h.copied,'https://family.example/family/calendar.ics');assert.match(h.get('#calendarSyncStatus').textContent,/已复制/);assert.equal(h.calls.length,0,'opening/copying does not download or modify calendars');
 h.ctx.location.href='http://127.0.0.1:8765/';h.ctx.calendarSyncOpen();assert.equal(h.get('#calendarSyncURL').value,'');assert.equal(h.get('#calendarSyncAddress').hidden,true);assert.equal(h.get('#calendarSyncCopy').disabled,true);assert.match(h.get('#calendarSyncStatus').textContent,/已登录的 HTTPS/);
 h.copied=null;await h.ctx.calendarSyncCopy();assert.equal(h.copied,null,'loopback secure context is still not a mobile HTTPS source');
});
test('clipboard failure selects the address, but an old failure cannot take focus after reopening',async()=>{
 const h=harness();h.ctx.calendarSyncOpen();h.ctx.navigator.clipboard=undefined;await h.ctx.calendarSyncCopy();
 const field=h.get('#calendarSyncURL');assert.equal(h.focus,'#calendarSyncURL');assert.equal(field.selectionStart,0);assert.equal(field.selectionEnd,field.value.length);assert.match(h.get('#calendarSyncStatus').textContent,/手动复制/);assert.equal(h.get('#calendarSyncCopy').disabled,false);
 let reject;h.ctx.navigator.clipboard={writeText:()=>new Promise((_,r)=>reject=r)};const pending=h.ctx.calendarSyncCopy();assert.equal(h.get('#calendarSyncCopy').disabled,true);
 h.get('#calendarSyncDialog').close();h.ctx.calendarSyncOpen();h.focus='new-dialog-focus';const message=h.get('#calendarSyncStatus').textContent;reject(Error('synthetic denied'));await pending;
 assert.equal(h.focus,'new-dialog-focus');assert.equal(h.get('#calendarSyncStatus').textContent,message);assert.equal(h.get('#calendarSyncCopy').disabled,false);
});

test('inbox separates completion, dismissal and known-date overdue without changing records',()=>{
 const h=harness(),row=(id,extra={})=>({id,kind:'task',status:'待跟进',closed:false,child_ids:['child-a'],agenda:{category:'todo',box:'inbox',due_on:'',scheduled_on:''},...extra});
 const dated=(id,due,scheduled='')=>row(id,{agenda:{category:'todo',box:'inbox',due_on:due,scheduled_on:scheduled}});
 const rows=[row('open'),dated('late','2026-09-07'),dated('today','2026-09-08'),dated('future','2026-09-09'),dated('planned-late','','2026-09-07'),dated('deadline-priority','2026-09-10','2026-09-07'),dated('invalid','2026-02-30'),dated('unknown','稍后核对'),row('done',{closed:true,status:'已完成'}),row('declined',{closed:true,status:'不参加'}),row('ignored',{closed:true,status:'不适用'}),row('archived',{closed:true,status:'已归档'}),row('wish',{agenda:{box:'wish',due_on:'2026-09-01',scheduled_on:'2026-09-02'}}),row('study-parent',{kind:'study',closed:true,result:'完成',result_actor:'parent'}),row('study-child',{kind:'study',result:'完成',result_actor:'child'}),row('event-done',{kind:'event',closed:true,event:{status:'completed'}}),row('event-cancelled',{kind:'event',closed:true,event:{status:'cancelled'}}),{...dated('weekly','','2026-09-01'),kind:'event',event:{repeat:'weekly',status:'confirmed'}},row('sibling',{closed:true,status:'已完成',child_ids:['child-b']})];
 h.ctx.data.today_calendar={inbox:rows};const before=JSON.stringify(rows),boxes=clean(h.ctx.taskBoxes()),ids=name=>boxes[name].map(x=>x.id);
 assert.deepEqual(ids('已完成'),['done','study-parent','event-done']);assert.deepEqual(ids('已搁置'),['declined','ignored','archived','event-cancelled']);assert.deepEqual(ids('已逾期'),['late','planned-late']);assert.deepEqual(ids('计划'),['planned-late','deadline-priority','weekly']);assert.deepEqual(ids('Wish'),['wish']);assert.ok(ids('Inbox').includes('planned-late'));assert.ok(ids('Inbox').includes('study-child'));assert.equal(ids('全部').length,rows.length-1);assert.equal(JSON.stringify(rows),before,'filters do not alter completion or plans');
 assert.equal(h.ctx.taskBoxes()['已完成'].some(x=>x.id==='sibling'),false,'all filters respect the current child');h.ctx.child='小岚';assert.deepEqual(clean(h.ctx.taskBoxes()['已完成']).map(x=>x.id),['sibling']);h.ctx.child='未知档案';assert.equal(h.ctx.taskBoxes()['全部'].length,0,'invalid child cannot expose another child tasks');
});

// Optional real-browser check: node test_calendar_ui.js --browser
// Reuses test_calendar_draft_ui.cjs's disposable demo startup. HTTPS is a routed
// synthetic origin; this tests the UI, not TLS, Basic Auth or an actual iPhone.
if(process.argv.includes('--browser'))test('phone subscription dialog works at mobile and desktop widths',async()=>{
 const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright'),net=require('node:net');
 const {spawn}=require('node:child_process'),{once}=require('node:events'),{setTimeout:delay}=require('node:timers/promises'),fs=require('node:fs/promises'),path=require('node:path');
 async function eventually(check,label){const end=Date.now()+12000;while(Date.now()<end){if(await check())return;await delay(40)}throw Error('Timed out: '+label)}
 const socket=net.createServer();socket.listen(0,'127.0.0.1');await once(socket,'listening');const port=socket.address().port;await new Promise(r=>socket.close(r));
 const env={...process.env};for(const key of Object.keys(env))if(key.startsWith('FAMILY_'))delete env[key];
 const proc=spawn(process.env.FAMILY_TEST_PYTHON||'python3',['demo.py','--port',String(port)],{cwd:__dirname,env,stdio:['ignore','pipe','pipe']});let error='',browser;
 proc.stdout.resume();proc.stderr.on('data',x=>error+=String(x));proc.on('error',e=>error=e.message);
 const local='http://127.0.0.1:'+port+'/',remote='https://family-calendar.example/family/',results=[];
 const proof=async(p,name)=>{if(process.env.CALENDAR_SYNC_UI_PROOF_DIR){await fs.mkdir(process.env.CALENDAR_SYNC_UI_PROOF_DIR,{recursive:true});await p.screenshot({path:path.join(process.env.CALENDAR_SYNC_UI_PROOF_DIR,name+'.png')})}};
 try{
  await eventually(async()=>{if(proc.exitCode!==null||error)throw Error(error||'Demo exited');try{return(await fetch(local,{signal:AbortSignal.timeout(500)})).ok}catch{return false}},'synthetic demo ready');
  browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHANNEL?{channel:process.env.PLAYWRIGHT_CHANNEL}:{})});
  for(const width of [360,1440]){
   const p=await browser.newPage({viewport:{width,height:900}}),errors=[],unexpected=[];
   try{
    p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.method()!=='GET'||new URL(r.url()).pathname.endsWith('/calendar.ics'))unexpected.push(r.method()+' '+new URL(r.url()).pathname)});
    await p.route('https://family-calendar.example/**',async r=>{const u=new URL(r.request().url());assert.ok(u.pathname.startsWith('/family/'));await r.fulfill({response:await r.fetch({url:local+u.pathname.slice('/family/'.length)+u.search})})});
    await p.addInitScript(()=>{window.__copied=[];window.__copyDenied=false;Object.defineProperty(navigator,'clipboard',{configurable:true,value:{async writeText(text){if(window.__copyDenied)throw Error('synthetic clipboard rejection');window.__copied.push(text)}}})});
    const dialog=p.locator('#calendarSyncDialog'),address=p.locator('#calendarSyncURL'),copy=p.locator('#calendarSyncCopy'),entry=p.locator('[data-calendar-sync]');
    const fit=async()=>{assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'page fits '+width);assert.equal(await dialog.evaluate(x=>x.scrollWidth>x.clientWidth),false,'dialog fits '+width);assert.equal(await dialog.locator('button:visible,summary:visible').evaluateAll(xs=>xs.some(x=>x.getBoundingClientRect().height<44)),false,'44px dialog controls '+width)};
    const open=async()=>{await entry.focus();await p.keyboard.press('Enter');await eventually(()=>dialog.isVisible(),'subscription dialog')};
    await p.goto(remote+'?child=example#week');await eventually(()=>p.locator('body[data-page="home"] #task-groups').isVisible(),'synthetic home');await p.locator('nav [data-page="calendar"]').click();await p.locator('.calendar-tools > summary').click();await eventually(()=>entry.isVisible(),'calendar settings');
    await open();assert.equal(await address.inputValue(),remote+'calendar.ics');assert.equal(await address.getAttribute('readonly'),'');assert.equal(await p.locator('#calendarSyncHelp').getAttribute('open'),null);assert.equal(await p.locator('#calendarSyncStatus').getAttribute('role'),'status');await fit();await proof(p,'https-'+width);
    await copy.click();assert.deepEqual(await p.evaluate(()=>window.__copied),[remote+'calendar.ics']);assert.match(await p.locator('#calendarSyncStatus').innerText(),/已复制/);
    await p.evaluate(()=>window.__copyDenied=true);await copy.click();await eventually(async()=>/手动复制/.test(await p.locator('#calendarSyncStatus').innerText()),'manual copy fallback');
    assert.equal(await address.evaluate(x=>document.activeElement===x&&x.selectionStart===0&&x.selectionEnd===x.value.length),true,'failed copy selects whole URL');await fit();await proof(p,'manual-copy-'+width);
    await p.locator('#calendarSyncHelp summary').click();assert.match(await dialog.innerText(),/夫妻各自订阅/);assert.match(await dialog.innerText(),/不是 Apple／iCloud 密码/);assert.match(await dialog.innerText(),/不保证即时/);await fit();await proof(p,'help-'+width);
    await p.keyboard.press('Escape');await eventually(async()=>!await dialog.isVisible(),'Escape closes dialog');assert.equal(await entry.evaluate(x=>document.activeElement===x),true,'Escape restores opener focus');
    await open();assert.equal(await p.locator('#calendarSyncHelp').getAttribute('open'),null);await p.locator('[data-close="calendarSyncDialog"]').click();await eventually(async()=>!await dialog.isVisible(),'shared close handler');assert.equal(await entry.evaluate(x=>document.activeElement===x),true,'close button restores opener focus');
    await p.goto(local);await eventually(()=>p.locator('body[data-page="home"] #task-groups').isVisible(),'HTTP home');await p.locator('nav [data-page="calendar"]').click();await p.locator('.calendar-tools > summary').click();await eventually(()=>entry.isVisible(),'HTTP calendar settings');await open();
    assert.equal(await p.locator('#calendarSyncAddress').isVisible(),false);assert.equal(await address.inputValue(),'');assert.equal(await copy.isDisabled(),true);assert.match(await p.locator('#calendarSyncStatus').innerText(),/已登录的 HTTPS/);await fit();await proof(p,'http-'+width);
    assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[],'subscription setup never fetches ICS or posts data');results.push({width,httpsSubpath:true,copyAndFallback:true,nativeCloseAndFocus:true,noOverflow:true,httpUnavailable:true,pageErrors:0});
   }finally{await p.close()}
  }
  console.log(JSON.stringify({calendarSyncUI:results,syntheticOnly:true,clipboardStubbed:true,httpsRoutedToLocalDemo:true,phoneAuthenticationTested:false}));
 }finally{
  await browser?.close();if(proc.exitCode===null&&proc.signalCode===null){const ended=once(proc,'exit');proc.kill('SIGINT');await Promise.race([ended,delay(2500)]);if(proc.exitCode===null&&proc.signalCode===null){proc.kill('SIGKILL');await ended}}
 }
});

test('task inbox does not replace attachment inbox in the shared bundle',()=>{
 const core=readFileSync(__dirname+'/app.js','utf8'),calendar=readFileSync(__dirname+'/calendar.js','utf8');
 assert.match(core,/html=taskInboxHTML\(\)/);assert.match(core,/function inboxHTML\(\)/);
 assert.match(calendar,/function taskInboxHTML\(\)/);assert.doesNotMatch(calendar,/function inboxHTML\(\)/);
});

test('today lists undated homework, excludes wishes, and inbox boxes retain the same task',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>`<article>${t.title}</article>`;h.ctx.taskClosed=t=>false;h.ctx.taskActionHTML=t=>t.action;h.ctx.taskView='Inbox';
 d.tasks=[{id:'todo',title:'虚构未定期作业',child:'小溪',focus:{box:'inbox'}},{id:'wish',title:'虚构心愿',action:'想留下的成果',child:'小溪',focus:{box:'wish'}}];
 d.today_calendar={inbox:d.tasks.map(t=>({id:t.id,task_id:t.id,kind:'task',child_ids:['child-a'],closed:false,agenda:{category:'homework',box:t.focus.box,scheduled_on:''}})),agenda:[],events:[]};
 const today=h.ctx.todayTasksHTML();assert.match(today,/虚构未定期作业/);assert.doesNotMatch(today,/虚构心愿/);
 assert.equal(h.ctx.taskBoxes().Wish.length,1);assert.equal(h.ctx.taskBoxes().Inbox.length,1);
 h.ctx.taskView='Wish';const wish=h.ctx.taskInboxHTML();assert.match(wish,/转成计划/);assert.doesNotMatch(wish,/type="checkbox"/);
 h.ctx.child='小岚';assert.equal(h.ctx.taskBoxes().Wish.length,0);
});
test('task card puts completion goal before optional advice',()=>{
 const core=readFileSync(__dirname+'/app.js','utf8'),start=core.indexOf('function taskActionHTML'),end=core.indexOf('function taskHTML',start),ctx=vm.createContext({esc:escape,taskFocus:t=>t.focus,taskReviewDue:()=>false});
 vm.runInContext(core.slice(start,end),ctx);const html=ctx.taskActionHTML({action:'虚构成果目标',focus:{mode:'next',next_action:'虚构可选做法'}});
 assert.ok(html.indexOf('要做什么')<html.indexOf('操作建议'));assert.ok(html.indexOf('虚构成果目标')<html.indexOf('虚构可选做法'));
});
test('task card reads a requirement identical to its title once and keeps every differing condition',()=>{
 const core=readFileSync(__dirname+'/app.js','utf8'),slice=(a,b)=>core.slice(core.indexOf(a),core.indexOf(b,core.indexOf(a))),ctx=vm.createContext({esc:escape,taskFocus:t=>t.focus||{mode:'next'},taskReviewDue:()=>false});
 vm.runInContext(slice('function requirementHTML','function taskFocus')+slice('function taskActionHTML','function taskHTML'),ctx);
 const long='朗读材料'.repeat(16),cases=[
  ['读三段并回答','读三段并回答',['读三段并回答']],
  ['写生词','写生词10个，每个3遍；家长签字',['10个','每个3遍','家长签字']],
  ['复习第3课','复习第3课，不用抄写；口头回答后家长签字',['不用抄写','口头回答','家长签字']],
  ['读三段并回答','读三段并回答\n每题写出依据，不少于20字\n提交要求：交纸质稿',['每题写出依据','不少于20字','交纸质稿']],
  ['英语：第2项选做','阅读第3课并回答问题',['第2项选做','阅读第3课并回答问题']],
  ['打印试卷','10月19日前只打印附件第2页，双面；签字后交回',['10月19日前','只打印附件第2页','双面','签字后交回']],
  [long+'A组',long+'B组；录音只交B组',['A组','B组','录音只交B组']],
  ['数学：完成同步练习第3课','完成同步练习第3课，周四交\n提交要求：交同步练习第3课作业',['第3课','周四交','提交要求：交同步练习第3课作业']]];
 for(const [title,action,required] of cases)for(const compact of [false,true]){
  const t={title,action,focus:{mode:'next',next_action:'虚构可选做法'}},before=JSON.stringify(t),html=ctx.taskActionHTML(t,compact),shown='<h3>'+escape(title)+'</h3>'+html;
  assert.equal(JSON.stringify(t),before,'original title and action stay unchanged');assert.doesNotMatch(html,/完成目标待明确|具体要求尚未明确/);
  for(const x of required)assert.ok(shown.includes(escape(x)),title.slice(0,8)+' keeps '+x);
  if(title===action){assert.equal(shown.split(escape(action)).length-1,1,'identical requirement is read once');assert.doesNotMatch(html,/要做什么/)}
  else for(const line of action.split('\n'))assert.ok(html.includes(escape(line)),'the complete differing requirement stays under the title: '+line);
  assert.equal(html.includes('虚构可选做法'),!compact,'optional advice keeps its original place');
 }
 assert.match(ctx.taskActionHTML({title:'虚构',action:''}),/完成目标待明确/);assert.match(ctx.taskActionHTML({title:'虚构',action:'请核对这条通知是否适用：虚构'}),/完成目标待明确/);
});

// Today's first layer is one subject list: read each card's own category and today mark instead of the removed
// 今日作业/要办的事/其他未完成作业 groups, keeping the counts they asserted. School items awaiting review are listed but,
// as in those groups' headings, not counted as confirmed work.
const todayCards=html=>[...html.matchAll(/<div class="subject-item" data-subject-item="([^"]*)" data-category="(homework|todo)" data-kind="([^"]*)"( data-today)?>/g)].map(m=>({id:m[1],category:m[2],kind:m[3],today:!!m[4]}));
const todayCounts=cards=>{const confirmed=cards.filter(c=>c.kind!=='school');return {today:confirmed.filter(c=>c.category==='homework'&&c.today).length,todo:confirmed.filter(c=>c.category==='todo').length,other:confirmed.filter(c=>c.category==='homework'&&!c.today).length}};
const firstLayer=html=>(html.split('id="task-groups">')[1]||'').split('id="today-courses"')[0].split('<details')[0];
test('today and inbox group legacy undated tasks without reopening closed items or showing future plans',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>`<article>${t.title}</article>`;h.ctx.taskView='Inbox';
 const row=(id,category,extra={})=>({id,task_id:id,kind:'task',child_ids:['child-a'],closed:false,agenda:{category,box:'inbox',scheduled_on:'',published_on:'',...extra}});
 const rows=[row('assignment','homework'),row('undated-admin','todo'),row('legacy-admin',''),{...row('closed','homework'),closed:true},row('future-plan','todo',{scheduled_on:'2026-09-15'}),row('future-notice','homework',{published_on:'2026-09-15'}),{...row('other-child','todo'),child_ids:['child-b']}];
 d.tasks=rows.map(x=>({id:x.id,title:x.id,child:x.child_ids[0]==='child-a'?'小溪':'小岚',focus:{box:'inbox'}}));d.today_calendar={inbox:rows,agenda:[],events:[],timetables:[]};h.ctx.child='小溪';
 const today=h.ctx.todayTasksHTML(),cards=todayCards(today);assert.deepEqual(todayCounts(cards),{today:0,todo:2,other:1});assert.doesNotMatch(today,/today-backlog/);for(const id of ['undated-admin','legacy-admin']){assert.match(today,new RegExp('<article>'+id+'</article>'));assert.ok(firstLayer(today).includes('<article>'+id+'</article>')&&cards.some(c=>c.id===id&&c.category==='todo'),'undated administration stays in the direct to-do list')};assert.doesNotMatch(today,/<article>(?:closed|future-plan|future-notice|other-child)<\/article>|待分类/);
 const inbox=h.ctx.taskInboxHTML(),boxed=todayCards(inbox).filter(c=>c.kind!=='school');assert.equal(boxed.filter(c=>c.category==='homework').length,2);assert.equal(boxed.filter(c=>c.category==='todo').length,3);assert.match(inbox,/<article>future-plan<\/article>/);assert.doesNotMatch(inbox,/<article>closed<\/article>|待分类/);
 rows[0].closed=true;{const after=h.ctx.todayTasksHTML();assert.equal(todayCounts(todayCards(after)).today,0);assert.doesNotMatch(after,/<article>assignment<\/article>/)}
});
test('today counts only current dated work and marks source gaps without changing the inbox',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>`<article>${t.title}</article>`;
 const row=(id,when={})=>({id,task_id:id,kind:'task',child_ids:['child-a'],closed:false,agenda:{category:'homework',box:'inbox',published_on:'2026-09-02',due_on:'',scheduled_on:'',...when}});
 const rows=[row('today',{due_on:d.today}),row('old'),row('future',{due_on:'2026-09-22'})];
 d.tasks=rows.map(x=>({id:x.id,title:x.id,child:'小溪'}));d.today_calendar={inbox:rows,events:[],timetables:[]};
 h.ctx.currentSources=()=>[{child_id:'child-a',unread_count:2,enabled:true}];h.ctx.currentSourceStatus=()=> '最近读取成功';
 const html=h.ctx.todayTasksHTML(),counts=todayCounts(todayCards(html));assert.equal(counts.today,1);assert.equal(counts.other,2);assert.deepEqual(todayCards(html).filter(c=>c.today).map(c=>c.id),['today']);assert.doesNotMatch(html,/today-backlog/);assert.match(html,/部分消息原件尚未读全。/);assert.doesNotMatch(html,/data-collection-check/);assert.equal(h.ctx.taskBoxes().Inbox.length,3);
 h.ctx.currentSourceStatus=()=> '最近读取未成功';assert.match(h.ctx.todayTasksHTML(),/消息读取有缺口，作业可能缺项。/);assert.match(h.ctx.todayTasksHTML(),/data-collection-check/);
 h.ctx.child='小岚';assert.doesNotMatch(h.ctx.todayTasksHTML(),/作业可能缺项|原件尚未读全/);
});
test('agent-classified homework and notices share their subject section while each card keeps its own type',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';
 h.ctx.agendaItemHTML=x=>`<article data-notice="${x.id}">${x.title}</article>`;
 const school=(id,published,category='homework')=>({id,kind:'school',child_ids:['child-a'],title:id,closed:false,agenda:{category,box:'inbox',published_on:published,due_on:'',scheduled_on:''}});
 const rows=[school('older','2026-09-02'),school('yesterday-a','2026-09-07'),school('yesterday-b','2026-09-07'),school('today-notice',d.today,'todo'),school('unknown','')];
 d.today_calendar={inbox:rows,events:[],timetables:[]};h.ctx.child='小溪';
 const html=h.ctx.todayTasksHTML(),group=html.split('id="subject-科目待定"')[1]?.split('</section>')[0]||'',kind=id=>group.split('data-subject-item="'+id+'"')[1]?.match(/data-category="(\w+)"/)?.[1];
 assert.match(group,/科目待定 · 0/);assert.match(group,/待核对 5/);assert.doesNotMatch(html,/id="task-group-|today-backlog|today-recent-homework/);
 for(const id of ['older','yesterday-b','yesterday-a','unknown'])assert.equal(kind(id),'homework','agent-classified homework keeps its type: '+id);
 assert.equal(kind('today-notice'),'todo');
 for(const x of rows)assert.equal((html.match(new RegExp('data-notice="'+x.id+'"','g'))||[]).length,1,'every item stays directly visible once: '+x.id);
});

test('agent accepted details contain only the current child after switching',()=>{
 const h=harness(),core=readFileSync(__dirname+'/app.js','utf8');h.ctx.data.agent={items:[{id:'accepted-a',state:'accepted',child_id:'child-a'},{id:'accepted-b',state:'accepted',child_id:'child-b'}]};
 Object.assign(h.ctx,{schoolInboxHTML:()=>'',agentStatusHTML:()=>'',agentPending:()=>[],agentItemHTML:x=>`<article data-test-accepted="${x.id}"></article>`,empty:()=>''});vm.runInContext(core.slice(core.indexOf('function agentSubjectKey('),core.indexOf('async function agentAction(')),h.ctx);
 let html=h.ctx.agentPageHTML();assert.match(html,/最近加入的待办与依据/);assert.match(html,/data-test-accepted="accepted-a"/);assert.doesNotMatch(html,/data-test-accepted="accepted-b"/);
 h.ctx.selectChild('child-b');html=h.ctx.agentPageHTML();assert.match(html,/data-test-accepted="accepted-b"/);assert.doesNotMatch(html,/data-test-accepted="accepted-a"/);
});

test('each selected child unfinished school homework stays visible across days',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.agendaItemHTML=x=>`<article data-notice="${x.id}">${x.title}</article>`;
 const row=(id,day,kind='school',owner='child-a',due='')=>({id,task_id:kind==='task'?id:'',kind,child_ids:[owner],title:id,closed:false,agenda:{category:'homework',box:'inbox',published_on:day,due_on:due,scheduled_on:''}});
 const rows=[row('due-today','2026-09-02','task','child-a',d.today),row('collected-undated','2026-09-07','task'),...Array.from({length:5},(_,n)=>row('same-day-'+n,'2026-09-07')),row('older','2026-09-02'),row('sibling','2026-09-06','task','child-b')];
 d.tasks=rows.filter(x=>x.kind==='task').map(x=>({id:x.id,title:x.title,source:'Agent建议:synthetic-school',child:x.child_ids[0]==='child-a'?'小溪':'小岚'}));d.today_calendar={inbox:rows,events:[],timetables:[]};
 const html=h.ctx.todayTasksHTML(),cards=todayCards(html),recent=cards.filter(c=>c.category==='homework'&&!c.today).map(c=>c.id);
 assert.equal(todayCounts(cards).today,1);
 for(const id of ['older','collected-undated','same-day-0','same-day-1','same-day-2','same-day-3','same-day-4']){assert.ok(recent.includes(id)&&firstLayer(html).includes('data-notice="'+id+'"'),id);assert.equal((html.match(new RegExp('data-notice="'+id+'"','g'))||[]).length,1)}
 assert.doesNotMatch(html,/today-backlog/);assert.ok(!recent.includes('due-today')&&cards.some(c=>c.id==='due-today'&&c.today));
 assert.doesNotMatch(html,/data-notice="sibling"/);h.ctx.child='小岚';const sibling=h.ctx.todayTasksHTML();assert.equal((sibling.match(/data-notice="sibling"/g)||[]).length,1);assert.doesNotMatch(sibling,/data-notice="collected-undated"|data-notice="same-day-\d"|data-notice="due-today"|data-notice="older"/);
});

test('recent homework keeps each child confirmed work before their missing details without duplication',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.agendaItemHTML=x=>`<article data-notice="${x.id}">${x.title}</article>`;
 const row=(id,kind,owner,hour)=>({id,task_id:kind==='task'?id:'',kind,child_ids:[owner],title:id,closed:false,agenda:{category:'homework',box:'inbox',published_on:'2026-09-07',published_at:`2026-09-07T${hour}:00:00+08:00`,due_on:'',scheduled_on:''}});
 const confirmed=['confirmed-a','confirmed-b'],pending=['pending-a-18','pending-a-17'];
 const rows=[row(confirmed[0],'task','child-a','20'),row(confirmed[1],'task','child-b','19'),row(pending[0],'school','child-a','18'),row(pending[1],'school','child-a','17')];
 d.tasks=rows.filter(x=>x.kind==='task').map(x=>({id:x.id,title:x.title,source:'Agent建议:synthetic-school',child:x.child_ids[0]==='child-a'?'小溪':'小岚'}));d.today_calendar={inbox:rows,events:[],timetables:[]};
 const html=h.ctx.todayTasksHTML(),cards=todayCards(html);assert.deepEqual(cards.filter(c=>c.category==='homework'&&!c.today).map(c=>c.id).sort(),[confirmed[0],...pending].sort());assert.equal(todayCounts(cards).today,0);
 for(const id of [confirmed[0],...pending])assert.equal((html.match(new RegExp('data-notice="'+id+'"','g'))||[]).length,1,'each recent homework for this child appears once: '+id);assert.doesNotMatch(html,/data-notice="confirmed-b"/);
 for(const missing of pending)assert.ok(html.indexOf('data-notice="'+confirmed[0]+'"')<html.indexOf('data-notice="'+missing+'"'),'confirmed work stays ahead of the selected child missing details');
 h.ctx.child='小岚';const filtered=h.ctx.todayTasksHTML();assert.equal((filtered.match(/data-notice="confirmed-b"/g)||[]).length,1,'filtering the second child retains their recent homework');assert.doesNotMatch(filtered,/data-notice="confirmed-a"|data-notice="pending-a-18"|data-notice="pending-a-17"/);
});

test('a due review stays visible today even when the task is planned for a later day',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>`<article>${t.title}</article>`;
 d.tasks=[{id:'review',title:'虚构今日回看',focus:{mode:'later',review_on:d.today}},{id:'future',title:'虚构未来回看',focus:{mode:'later',review_on:'2026-09-12'}}];
 d.today_calendar={inbox:d.tasks.map(t=>({id:t.id,task_id:t.id,kind:'task',child_ids:['child-a'],closed:false,agenda:{category:'todo',box:'inbox',published_on:'2026-09-01',due_on:'',scheduled_on:'2026-09-15'}})),events:[],timetables:[]};
 const html=h.ctx.todayTasksHTML();assert.deepEqual(todayCards(html).map(c=>c.id),['review'],'the due review is listed on the first layer');assert.ok(firstLayer(html).includes('<article>虚构今日回看</article>'));assert.doesNotMatch(html,/虚构未来回看/);assert.equal((html.match(/<article>虚构今日回看<\/article>/g)||[]).length,1);
});

test('completion acknowledges both today and inbox without reloading all data',async()=>{
 const core=readFileSync(__dirname+'/app.js','utf8'),start=core.indexOf('async function postTask'),end=core.indexOf("document.addEventListener('change'",start),task={id:'synthetic-task',update:{status:'已完成',updated:'2026-09-12T18:00:00+08:00'}};
 const data={tasks:[{id:task.id}],today_calendar:{inbox:[{task_id:task.id,closed:false}],agenda:[{task_id:task.id,closed:false}]}};
 const invalidated=[];const ctx=vm.createContext({data,page:'calendar',stateLoadSequence:0,AbortSignal,apiFetch:async()=>({ok:true,json:async()=>({task})}),status:t=>t.update.status,taskClosed:t=>t.update.status==='已完成',window:{FamilyCalendar:{invalidate(keep){invalidated.push(keep)}}},load:async()=>{throw Error('Unneeded full reload')}});
 vm.runInContext(core.slice(start,end),ctx);await ctx.postTask({id:task.id,status:'已完成'});assert.ok(data.today_calendar.inbox[0].closed);assert.ok(data.today_calendar.agenda[0].closed);assert.deepEqual(invalidated,[true]);
});

test('timetable text preserves day and slot and refuses ambiguous rows',()=>{const h=harness(),week=h.ctx.timetableWeek('周一 第一节 语文\n星期三 下午第一节 英语');assert.deepEqual(clean(week),[{weekday:1,sessions:[{slot:'第一节',title:'语文'}]},{weekday:3,sessions:[{slot:'下午第一节',title:'英语'}]}]);assert.equal(h.ctx.timetableLines(week),'周一｜第一节｜语文\n周三｜下午第一节｜英语');assert.deepEqual(clean(h.ctx.timetableWeek(h.ctx.timetableLines(week))),clean(week));assert.throws(()=>h.ctx.timetableWeek('语文 数学 英语'),/每行/)});

test('daily UI keeps collection navigation in inbox and pending notifications distinct',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>`<article>${t.title}</article>`;h.ctx.taskView='Inbox';
 d.today_calendar={inbox:[],agenda:[],events:[],timetables:[]};
 assert.doesNotMatch(h.ctx.todayTasksHTML(),/data-task-box=/);assert.doesNotMatch(h.ctx.calendarHTML(),/data-task-box=/);
 assert.match(h.ctx.taskInboxHTML(),/data-task-box="Wish"/);{const courses=h.ctx.todayTasksHTML().split('id="today-courses"')[1]?.split('</section>')[0]||'';assert.match(courses,/今日课程与安排/);assert.match(courses,/data-page="calendar"/,'today courses keep the real calendar entry')}assert.match(h.ctx.todayTasksHTML(),/当前没有已整理的未完成事项/);assert.doesNotMatch(h.ctx.todayTasksHTML(),/task-group-(?:homework|todo)/,'subject is the only first-level grouping');
 const math={category:'homework',subjects:['数学'],subject_state:'known'},pending=id=>({id,kind:'school',child_ids:['child-a'],title:'虚构待核对要求',agenda:math}),confirmed={id:'synthetic-confirmed',task_id:'synthetic-confirmed',kind:'task',child_ids:['child-a'],agenda:math};d.tasks=[{id:confirmed.id,title:'虚构已确认作业'}];
 const grouped=h.ctx.taskGroupsHTML([pending('synthetic-pending'),confirmed,pending('synthetic-pending-2'),pending('synthetic-pending-3')],true);assert.match(grouped,/>数学 · 1/);assert.equal((grouped.match(/class="card agenda-group task-list subject-group"/g)||[]).length,1,'one subject, one section');assert.match(grouped,/href="#school-review-synthetic-pending">待核对 3/);assert.match(grouped,/id="school-review-synthetic-pending" data-query-target="school-review:synthetic-pending" tabindex="-1"/);assert.ok(grouped.indexOf('虚构已确认作业')<grouped.indexOf('id="school-review-synthetic-pending"'),'confirmed work remains visible before a long review queue');
 d.tasks=['poster','consent','page','english'].map(id=>({id,title:'虚构'+id}));const task=(id,agenda)=>({id,task_id:id,kind:'task',child_ids:['child-a'],agenda:{category:'homework',...agenda}});
 const mixed=h.ctx.taskGroupsHTML([task('page',{subject_state:'unknown',subjects:[]}),task('consent',{category:'todo',subject_state:'general',subjects:[]}),task('poster',{subject_state:'known',subjects:['科学','美术']}),task('english',{subject_state:'known',subjects:['英语']})]);
 assert.deepEqual([...mixed.matchAll(/data-subject="([^"]+)"/g)].map(m=>m[1]),['科学 · 美术','英语','综合事务','科目待定'],'known subjects first; general and unknown stay separate and visible');
 assert.equal((mixed.match(/<article>虚构poster<\/article>/g)||[]).length,1,'a cross-subject item is one card, counted once');assert.match(mixed,/data-category="todo">要办的事</);assert.match(mixed,/原消息没有说明科目/);
 const core=readFileSync(__dirname+'/app.js','utf8'),start=core.indexOf('function agentItemHTML'),end=core.indexOf('function agentChildHTML',start);
 const ctx=vm.createContext({data:{children:[{id:'child-a',name:'虚构孩子'}],tasks:[]},esc:escape,agendaDateHTML:h.ctx.agendaDateHTML,schoolOriginalButtons:()=>'',schoolPendingOriginalsHTML:()=>''});vm.runInContext(core.slice(core.indexOf('function requirementHTML('),core.indexOf('function taskFocus(')),ctx);vm.runInContext(core.slice(start,end),ctx);
 const title='待核对：阅读要求\n'+('很长的虚构原通知。'.repeat(40)),item={id:'synthetic-school',kind:'school',child_id:'child-a',state:'pending',title,body:'请核对这条通知是否适用',evidence:[{text:'<script>unsafe</script>',ref:'synthetic:notice'}]};
 const html=ctx.agentItemHTML(item,{compact:true,agenda:{category:'todo',published_on:'2026-09-08'}});
 assert.match(html,/通知 · 有信息待补充/);assert.match(html,/<h3>阅读要求<\/h3>/);assert.match(html,/发布：2026-09-08/);assert.match(html,/data-agent-accept="synthetic-school"/);assert.doesNotMatch(html,/type="checkbox"|<script>/);assert.match(html,/&lt;script/);assert.ok(html.includes(escape(title)),'full source title is preserved in the original notification');
 const goal='1. 阅读虚构课文\n2. 写出三句话\n3. '+('很长的虚构具体要求'.repeat(30))+'\n4. 带回原卷核对',ready={...item,plan:{school_task:{state:'ready',title:'语文：阅读与写作',goal,reason:'虚构老师要求'}}};
 const readyHTML=ctx.agentItemHTML(ready,{compact:true,agenda:{category:'homework'}});assert.match(readyHTML,/作业 · 已整理/);assert.match(readyHTML,/加入事项/);assert.doesNotMatch(readyHTML,/展开完整要求/);assert.equal((readyHTML.match(/<li>/g)||[]).length,4,'all saved requirements are directly visible');for(const line of goal.split('\n'))assert.ok(readyHTML.includes('<li>'+escape(line)+'</li>'),'long and fourth requirements remain complete without expansion');
 // A reference the model left without its own summary reads as material, never as a todo awaiting details,
 // whether saved before this wording existed (pending placeholder) or after it.
 const referenceNote='按参考资料保留，不自动加入待办或学习目标；内容以原通知为准。',why='仅提供数学练习卷答案供家长参考，无学生需完成的行动要求',quote='数学练习卷答案见群文件，仅供家长参考。';
 for(const [label,saved] of [['legacy placeholder',{title:'待核对：'+quote,body:'请核对这条通知是否适用于本孩子，以及要准备什么、何时完成；确认后可加入待办。'}],['current wording',{title:'参考资料：'+quote,body:referenceNote}]]){
  const reference={...item,...saved,evidence:[{text:quote,ref:'message:synthetic-school-b:4'}],plan:{school_task:{state:'reference',purpose:'optional',title:'',goal:'',reason:why}}};
  for(const options of [{},{compact:true,agenda:{category:'todo'}}]){
   const html=ctx.agentItemHTML(reference,options);
   assert.ok(html.includes('<h3>参考资料：'+quote+'</h3>'),label);assert.ok(html.includes(referenceNote),label);assert.ok(html.includes('参考说明 · '+why),label);assert.match(html,/资料要点/);assert.match(html,/>仍要加入待办</);
   assert.doesNotMatch(html,/<h3>待核对|尚待核对具体成果与要求|>加入事项</,label+' is not presented as a todo awaiting details');
  }
 }
 const inbox=vm.createContext({data:{token:'synthetic-token',children:[{id:'child-a',name:'虚构孩子'}],agent:{sources:[]}},currentChild:()=>({id:'child-a'}),esc:escape,agentTime:x=>x,schoolPdfDocuments:()=>[],schoolPdfProgress:()=>'',schoolPdfDraftTextHTML:()=>''});
 vm.runInContext(core.slice(core.indexOf('function requirementHTML('),core.indexOf('function taskFocus(')),inbox);vm.runInContext(core.slice(core.indexOf('let schoolInbox='),core.indexOf('async function readSchoolInbox(')),inbox);inbox.schoolInboxHTML();
 const message=(id,text,items)=>({source_id:'synthetic-school-b',message_id:id,child_id:'child-a',message:{text,time:'2026-10-07T19:15:00+08:00',kind:'text',unread:false},attachments:[],unavailable_attachment_ids:[],items});
 vm.runInContext('schoolInbox',inbox).view={child_id:'child-a',day:'2026-10-07',days:['2026-10-07'],total:2,offset:0,next_offset:'',publishers:[],groups:[{sender:'示例数学老师',source:'虚构班级群',publisher:'p',reason:'',messages:[
  message('4',quote,[{id:'reference',title:'参考资料：'+quote,goal:'',state:'pending',school_state:'reference',purpose:'optional',reason:why}]),
  message('5','数学：同步练习第3课，周四交。',[{id:'math',title:'数学：完成同步练习第3课',goal:'完成同步练习第3课，周四交',state:'accepted',school_state:'ready',purpose:'learning',reason:''}])]}]};
 const summary=inbox.schoolInboxHTML(),at=summary.indexOf('data-school-reference'),block=summary.slice(at,summary.indexOf('</div>',at));
 assert.ok(summary.includes('<h3>数学：完成同步练习第3课</h3>'),'the publication heading names its action, not the reference');
 assert.ok(at>0&&block.includes('参考资料：'+quote)&&block.includes('参考资料 · 不自动加入待办 · '+why),'the message summary carries the reference state');
 assert.doesNotMatch(block,/要做什么|具体要求尚未明确|Agent 已整理/,'reference material is not summarized as a requirement');
 assert.match(summary,/已收集为事项/);assert.ok(summary.includes('完成同步练习第3课，周四交'),'the collected action keeps its full requirement');
});

test('week overview includes every day, preserves child/status boundaries and deduplicates linked study',()=>{
 const h=harness(),state=h.state();state.week='2026-09-07';state.day='2026-09-08';state.range='2026-09-07/2026-09-13';
 const task={id:'synthetic-work',task_id:'synthetic-work',kind:'task',day:'2026-09-08',title:'<b>虚构作业</b>',child_ids:['child-a'],status:'不参加',closed:true,agenda:{category:'homework'}};
 state.result={agenda:[task],study:[{id:'linked',task_id:task.id,child_ids:task.child_ids,day:task.day,title:'不应重复的计时项',kind:'study'},{id:'oral',task_id:'',child_ids:['child-a'],day:'2026-09-09',title:'虚构口头作业',kind:'study',result:'完成',result_actor:'child'}],events:[event({title:'虚构周末安排'})],timetables:[]};
 let html=h.ctx.calendarWeekHTML();assert.equal((html.match(/data-calendar-column=/g)||[]).length,7);assert.match(html,/虚构周末安排/);assert.match(html,/&lt;b&gt;虚构作业&lt;\/b&gt;/);assert.doesNotMatch(html,/<b>虚构作业|不应重复的计时项|data-check=/);assert.match(html,/不参加/);assert.match(html,/完成 · 孩子自述/);
 assert.equal(h.ctx.calendarStudyStatus({status:'running'}),'正在计时');assert.equal(h.ctx.calendarStudyStatus({status:'paused'}),'已暂停');
 h.ctx.child='小岚';state.childID='child-b';html=h.ctx.calendarWeekHTML();assert.doesNotMatch(html,/虚构作业|虚构口头作业/);assert.match(html,/虚构周末安排/);
 state.range='2026-09-08/2026-09-08';assert.doesNotMatch(h.ctx.calendarWeekHTML(),/暂无已收录安排/,'a one-day cache is not a complete empty week');
});

test('refresh after a save preserves the loaded week while explicitly fetching fresh data',async()=>{
 const h=harness();await h.ctx.calendarRead();const cached=h.state().result;h.ctx.calendarInvalidate(true);assert.equal(h.state().result,cached);assert.equal(h.state().dirty,true);const calls=h.calls.length;await h.ctx.calendarRead();assert.equal(h.calls.length,calls+1);assert.equal(h.state().dirty,false);h.ctx.calendarInvalidate();assert.equal(h.state().result,null);
});


test('source health and goal citations keep the same child while a save is unresolved',()=>{
 const h=harness();h.ctx.data.agent={sources:[{child_id:'child-a',name:'虚构甲群',platform:'qq',enabled:true,error:'synthetic'},{child_id:'child-b',name:'虚构乙群',platform:'qq',enabled:true,error:'synthetic'}]};
 const core=readFileSync(__dirname+'/app.js','utf8');h.ctx.currentSources=()=>h.ctx.data.agent.sources;vm.runInContext(core.slice(core.indexOf('function currentSourceStatus('),core.indexOf('function currentSourceCardsHTML(')),h.ctx);
 assert.match(h.ctx.sourceCoverageHTML(),/虚构甲群/);assert.doesNotMatch(h.ctx.sourceCoverageHTML(),/虚构乙群/);h.ctx.selectChild('child-b');assert.match(h.ctx.sourceCoverageHTML(),/虚构乙群/);assert.doesNotMatch(h.ctx.sourceCoverageHTML(),/虚构甲群/);
 const app=readFileSync(__dirname+'/app.js','utf8'),handlers=[],ctx=vm.createContext({document:{addEventListener:(_,f)=>handlers.push(f)},data:{children:[{id:'child-a'},{id:'child-b'}]},page:'study',render(){throw Error('A rejected child switch must not repaint a different goal')},window:{scrollTo(){}},selectChild:()=>false});
 vm.runInContext(app.slice(app.indexOf("let goalChildID=''"),app.indexOf("document.addEventListener('click',e=>{const b=e.target.closest('[data-goal-teacher]')")),ctx);
 for(const handler of handlers)handler({target:{closest:selector=>({dataset:selector==='[data-goal-id]'?{goalId:'synthetic-goal-b',goalChild:'child-b'}:{diagnosisChild:'child-b'}})}});
 assert.equal(vm.runInContext('page',ctx),'study');assert.equal(vm.runInContext('goalSelectedID',ctx),'');assert.equal(vm.runInContext('goalFocus',ctx),'');
});

test('unfinished school homework remains exposed across publication days without changing dates',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.agendaItemHTML=x=>'<article data-notice="'+x.id+'">'+x.title+'</article>';
 const row=(id,day,extra={})=>({id,kind:'school',child_ids:['child-a'],title:id,closed:false,agenda:{category:'homework',box:'inbox',published_on:day,due_on:'',scheduled_on:''},...extra});
 const rows=[row('older-undated','2026-09-02'),row('newer-undated','2026-09-07'),row('older-overdue','2026-09-03',{agenda:{category:'homework',box:'inbox',published_on:'2026-09-03',due_on:'2026-09-04',scheduled_on:''}}),row('closed','2026-09-02',{closed:true}),row('sibling','2026-09-03',{child_ids:['child-b']})];
 d.today_calendar={inbox:rows,events:[],timetables:[]};h.ctx.child='小溪';
 const html=h.ctx.todayTasksHTML(),cards=todayCards(html),received=cards.filter(c=>c.category==='homework'&&!c.today).map(c=>c.id);
 for(const id of ['older-undated','newer-undated','older-overdue']){assert.ok(received.includes(id)&&firstLayer(html).includes('data-notice="'+id+'"'),id);assert.equal((html.match(new RegExp('data-notice="'+id+'"','g'))||[]).length,1)}
 assert.doesNotMatch(html,/data-notice="closed"|data-notice="sibling"/);assert.equal(todayCounts(cards).today,0);
 assert.equal(rows[0].agenda.published_on,'2026-09-02');assert.equal(rows[0].agenda.due_on,'');assert.equal(rows[2].agenda.due_on,'2026-09-04');
});

test('unfinished school homework due for review appears once in the direct review list',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.taskHTML=t=>'<article>'+t.title+'</article>';
 d.tasks=[{id:'review-homework',title:'虚构作业订正回看',source:'Agent建议:synthetic-school',focus:{mode:'later',review_on:d.today},child:'小溪'}];
 d.today_calendar={inbox:[{id:'review-homework',task_id:'review-homework',kind:'task',child_ids:['child-a'],closed:false,agenda:{category:'homework',box:'inbox',published_on:'2026-09-02',due_on:'',scheduled_on:''}}],events:[],timetables:[]};
 const html=h.ctx.todayTasksHTML(),cards=todayCards(html);assert.deepEqual(cards.map(c=>[c.id,c.category,c.today]),[['review-homework','homework',false]],'the homework due for review is listed directly, not as due today');
 assert.ok(firstLayer(html).includes('<article>虚构作业订正回看</article>'));
 assert.equal((html.match(/<article>虚构作业订正回看<\/article>/g)||[]).length,1,'one original homework must not appear twice');
 assert.equal(todayCounts(cards).today,0);assert.equal(d.tasks[0].focus.review_on,d.today);
});

// Shared task-list contract: known completion steps stay visible; group names stay in the original-message view.
function taskListTextHarness(){
 const app=readFileSync(__dirname+'/app.js','utf8'),ctx=vm.createContext({esc:escape,schoolMessageIdentity:(ref,child)=>/^message:synthetic:/.test(ref)&&child==='child-a'});
 vm.runInContext(app.slice(app.indexOf('function requirementHTML('),app.indexOf('function taskFocus(')),ctx);
 vm.runInContext(app.slice(app.indexOf('function schoolOriginalButtons('),app.indexOf('// Show the saved preparation beside its task.')),ctx);
 return ctx;
}
test('complete requirements keep signing and checking visible without truncation',()=>{
 const h=taskListTextHarness(),long='请读完整要求。'.repeat(24)+'最后请家长签字。',text='完成第1–3题。\n第4题选做。\n对照老师答案检查。\n'+long,html=h.requirementHTML(text);
 for(const line of text.split('\n'))assert.ok(html.includes('<li>'+escape(line)+'</li>'),'each saved requirement is directly visible');
 assert.doesNotMatch(html,/<details|展开完整要求|…/);
 assert.ok(h.requirementHTML('<script>虚构文本</script>').includes('&lt;script&gt;虚构文本&lt;/script&gt;'));
});
test('publisher context omits class and group names but preserves original reference',()=>{
 const h=taskListTextHarness(),publication={ref:'message:synthetic:one',sender:'示例周老师 <昵称>',source_name:'虚构学校群 <甲班>'},html=h.schoolOriginalButtons([publication.ref],'child-a','查看作业原件',[publication]);
 assert.ok(html.includes('示例周老师 &lt;昵称&gt;'));assert.doesNotMatch(html,/发言人：|虚构学校群|甲班/);
 assert.ok(html.includes('data-school-original-ref="message:synthetic:one"'));
 assert.equal(publication.source_name,'虚构学校群 <甲班>','saved source metadata is unchanged');
 assert.ok(h.schoolOriginalButtons([publication.ref],'child-a','查看作业原件',[{...publication,sender:'   '}]).includes('发布者未记录'));
 assert.equal(h.schoolOriginalButtons([publication.ref],'child-b','查看作业原件',[publication]),'','other child source is not exposed');
});
test('multiple originals show publisher once while keeping each message entry',()=>{
 const h=taskListTextHarness(),refs=['one','two','three','four'].map(x=>'message:synthetic:'+x),publications=refs.map(ref=>({ref,sender:'示例英语发布者',source_name:'虚构班级'})),html=h.schoolOriginalButtons(refs,'child-a','查看作业原件',publications);
 assert.equal((html.match(/class="school-publication-context"/g)||[]).length,1,'one visible publication context for the saved nicknames');
 assert.ok(html.includes('school-original-group'));
 for(let i=0;i<refs.length;i++){assert.ok(html.includes('data-school-original-ref="'+refs[i]+'"'));assert.ok(html.includes('>原件 '+(i+1)+'</button>'));assert.ok(html.includes('第 '+(i+1)+' 条查看作业原件'));}
 assert.equal(h.schoolOriginalButtons(refs,'child-b','查看作业原件',publications),'','other child remains excluded');
 assert.equal(publications.length,4,'display grouping does not change saved source relations');
 assert.doesNotMatch(html,/虚构班级|发言人：/);
});
test('a later notice folded into a pending card opens its own original by identity with its own sender, source and time, never a task id',()=>{
 const h=taskListTextHarness(),first={ref:'message:synthetic:201',sender:'虚构英语老师',source_name:'虚构甲英语群',time:'2026-11-10T17:00:00+08:00'};
 const later={ref:'message:synthetic:202',sender:'虚构英语老师',source_name:'虚构甲英语群',time:'2026-11-10T20:30:00+08:00',pending:true,role:'folded_follow_up',label:'后到提醒（后续通知，未采用）'};
 const html=h.schoolPendingOriginalsHTML([first,later,{...later}],'child-a',[first.ref]);
 assert.equal((html.match(/data-school-original-ref=/g)||[]).length,1,'one button for the later notice, none for the adopted first one');
 assert.match(html,/data-school-original-ref="message:synthetic:202" data-school-original-child="child-a" data-school-original-pending="1"/);
 assert.ok(!html.includes('data-school-task-material'),'read without any task scope');
 assert.ok(html.includes('>后到提醒（后续通知，未采用） · 虚构英语老师 · 虚构甲英语群 · 2026-11-10 20:30<'),html);
 assert.equal(h.schoolPendingOriginalsHTML([later],'child-b',[]),'','another child never gets the button');
 assert.equal(h.schoolPendingOriginalsHTML([{...later,pending:false}],'child-a',[]),'','an adopted source is not listed as a later notice');
 const dated=h.schoolPendingOriginalsHTML([{...later,time:'2026-11-10'}],'child-a',[]),unknown=h.schoolPendingOriginalsHTML([{...later,time:''}],'child-a',[]);
 assert.ok(dated.includes('· 2026-11-10<')&&!dated.includes('00:00'),'a date-only time stays its date');
 assert.ok(unknown.includes('· 虚构甲英语群<'),'an unknown time is not invented');
});


test('all-date-unknown collected homework is exposed once for the selected child',()=>{
 const h=harness(),d=h.ctx.data;h.ctx.filters=()=>'';h.ctx.agendaItemHTML=x=>`<article data-notice="${x.id}">${x.title}</article>`;
 const row=(id,owner='child-a',when={})=>({id,task_id:id,kind:'task',child_ids:[owner],title:id,closed:false,agenda:{category:'homework',box:'inbox',published_on:'',due_on:'',scheduled_on:'',...when}});
 const rows=[...Array.from({length:8},(_,n)=>row('unknown-'+n)),row('other-child','child-b'),row('future-family','child-a',{scheduled_on:'2026-09-15'})];
 d.tasks=rows.map(x=>({id:x.id,title:x.title,source:'Agent建议:synthetic-school',child:x.child_ids[0]==='child-a'?'小溪':'小岚'}));d.today_calendar={inbox:rows,events:[],timetables:[]};
 const before=JSON.stringify(d),html=h.ctx.todayTasksHTML(),recent=firstLayer(html);
 assert.deepEqual(todayCounts(todayCards(html)),{today:0,todo:0,other:8});
 for(let n=0;n<8;n++){assert.equal((recent.match(new RegExp('data-notice="unknown-'+n+'"','g'))||[]).length,1);assert.equal((html.match(new RegExp('data-notice="unknown-'+n+'"','g'))||[]).length,1)}
 assert.doesNotMatch(html,/today-backlog|data-notice="other-child"|data-notice="future-family"/);assert.equal(JSON.stringify(d),before,'display never invents dates or changes work');
});

test('list materials request the exact task and reject unscoped or wrong-task originals',async()=>{
 const h=harness(),c=h.ctx,core=readFileSync(__dirname+'/app.js','utf8'),ref='message:synthetic-class:notice';
 const task={id:'synthetic-task',child:'小溪',school_origin:true,source:'Agent建议:synthetic-item\n'+ref};c.data.tasks=[task];
 Object.assign(c,{schoolOriginal:null,schoolOriginalPending:()=>false,paintSchoolOriginal:()=>{},AbortSignal,URLSearchParams});
 vm.runInContext(core.slice(core.indexOf('function verifySchoolOriginal('),core.indexOf('// One click reads one address')),c);
 Object.assign(c,{schoolPdfDocuments:()=>[],schoolPageLinks:()=>[],agentTime:()=>'',uploadHTML:a=>a.id});vm.runInContext(core.slice(core.indexOf('function taskSchoolMaterialHTML('),core.indexOf('function drawTaskSchoolResources(')),c);
 const value=(extra={})=>({child_id:'child-a',source_id:'synthetic-class',message_id:'notice',message:{id:'notice'},attachments:[{id:'synthetic-own-file'}],task_id:task.id,action_material:{scoped:true,quotes:[{text:'虚构完整要求',upload_ids:['synthetic-own-file'],pages:[]}]},...extra});
 assert.throws(()=>c.taskSchoolMaterialHTML(value({action_material:undefined})),/本项资料范围尚未核明/,'both task entries reject an unscoped success response');
 assert.match(c.taskSchoolMaterialHTML(value({task_id:undefined,action_material:undefined})),/synthetic-own-file/,'the explicit full message stays readable');
 const state=()=>c.schoolOriginal={identity:{child_id:'child-a',source_id:'synthetic-class',message_id:'notice'},taskMaterialID:task.id,taskMaterialSource:task.source,view:null,busy:false,fullSource:false};
 let s=state(),calls=[];c.apiFetch=async path=>{calls.push(path);return{ok:true,json:async()=>value()}};await c.readSchoolOriginal();
 assert.equal(new URL(calls[0],'https://synthetic.invalid').searchParams.get('task_id'),task.id);assert.equal(s.view.task_id,task.id);
 for(const response of [value({task_id:'other-task'}),value({action_material:undefined}),value({action_material:{scoped:true,quotes:[]}})]){s=state();c.apiFetch=async()=>({ok:true,json:async()=>response});await c.readSchoolOriginal();assert.equal(s.view,null);assert.match(s.error,/本项资料(?:范围尚未核明|依据暂时无法核对)/)}
 s=state();c.apiFetch=async()=>({ok:false,json:async()=>({error:'虚构读取失败'})});await c.readSchoolOriginal();assert.equal(s.view,null);assert.match(s.error,/虚构读取失败/);c.apiFetch=async()=>({ok:true,json:async()=>value()});await c.readSchoolOriginal();assert.equal(s.error,'');assert.equal(s.view.task_id,task.id);
 s=state();s.fullSource=true;c.apiFetch=async path=>{assert.equal(new URL(path,'https://synthetic.invalid').searchParams.has('task_id'),false);return{ok:true,json:async()=>value({task_id:undefined,action_material:undefined,attachments:[{id:'own'},{id:'other'}]})}};await c.readSchoolOriginal();assert.equal(s.view.attachments.length,2,'full source is an explicit separate view');
 let release;s=state();c.apiFetch=()=>new Promise(resolve=>release=resolve);const read=c.readSchoolOriginal();c.child='小岚';release({ok:true,json:async()=>value()});await read;assert.equal(s.view,null,'late reply cannot cross into the next child');
 c.child='小溪';s=state();c.apiFetch=()=>new Promise(resolve=>release=resolve);const changed=c.readSchoolOriginal();task.source='Agent建议:changed';release({ok:true,json:async()=>value()});await changed;assert.equal(s.view,null,'changed task source rejects the prior material');
});
test('a legacy original without a recorded range opens on the first click as its own raw teacher words, never as task material',async()=>{
 const h=harness(),c=h.ctx,core=readFileSync(__dirname+'/app.js','utf8'),ref='message:synthetic-group:h-m04';
 const text='再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交。请组长周五收齐。';
 const task={id:'AGENT-synthetic-legacy',title:'数学：完成《每日练习》第26页第1—3题',child:'小溪',school_origin:true,source:'Agent建议:synthetic-item\n'+ref};c.data.tasks=[task];
 const dialog={innerHTML:'',open:true,close(){this.open=false},querySelectorAll(){return[]}};
 Object.assign(c,{schoolOriginal:null,schoolOriginalPending:()=>false,syntheticSchoolDialog:()=>dialog,AbortSignal,URLSearchParams});
 vm.runInContext(core.slice(core.indexOf('function verifySchoolOriginal('),core.indexOf('// One click reads one address')),c);
 Object.assign(c,{schoolPdfDocuments:()=>[],schoolPageLinks:()=>[],agentTime:t=>'T='+t,uploadHTML:a=>'FILE='+a.id});
 vm.runInContext(core.slice(core.indexOf('function taskSchoolMaterialHTML('),core.indexOf('function drawTaskSchoolResources(')),c);
 const start=core.indexOf('function paintSchoolOriginal('),paint=core.slice(start,core.indexOf('\n}\n',start)+3);
 assert.equal(paint.split("$('#schoolOriginalDialog')").length,2,'the real painter; only its dialog lookup is synthetic');
 vm.runInContext(paint.replace("$('#schoolOriginalDialog')",'syntheticSchoolDialog()'),c);
 const message={id:'h-m04',kind:'text',sender:'虚构周老师',sender_id:'fiction-math',text,time:'2026-11-04T16:00:00+08:00',unread:false};
 const view=(extra={})=>({child_id:'child-a',source_id:'synthetic-group',message_id:'h-m04',source_name:'虚构班级',message,attachments:[],unavailable_attachment_ids:[],nearby_materials:[],media:null,material_draft:null,pdf_material:null,pages:[],task_id:task.id,action_material:{scoped:false,source_message_only:true,quotes:[]},...extra});
 const state=()=>c.schoolOriginal={identity:{child_id:'child-a',source_id:'synthetic-group',message_id:'h-m04'},taskMaterialID:task.id,taskMaterialSource:task.source,view:null,busy:false,fullSource:false};
 let s=state(),calls=[];c.apiFetch=async path=>{calls.push(path);return{ok:true,json:async()=>view()}};await c.readSchoolOriginal();
 assert.equal(new URL(calls[0],'https://synthetic.invalid').searchParams.get('task_id'),task.id);assert.equal(s.error,'');assert.equal(s.view.task_id,task.id);
 let html=dialog.innerHTML;
 assert.ok(html.includes(text),'the first click shows the actual raw teacher words, the group-leader line included');assert.ok(html.includes('老师原消息（仅作出处）；当前作业要求见清单。'),'the short source label');
 for(const shown of [/<h2>数学：完成《每日练习》第26页第1—3题[^<]*老师原消息<\/h2>/,/data-task-source-only/,/<blockquote[^>]*data-task-source-text>再提醒今天那份数学《每日练习》：第26页1—4题/,/虚构周老师/,/虚构班级/,/T=2026-11-04T16:00:00\+08:00/,/data-school-task-source>查看老师完整原消息/,/data-school-original-close>返回列表/])assert.match(html,shown);
 for(const claim of [/本项资料<\/h2>/,/AI 已整理/,/以上为AI整理/,/本项没有关联附件/,/FILE=/,/data-task-material-originals/,/data-school-original-retry/])assert.doesNotMatch(html,claim);
 for(const bad of [view({attachments:[{id:'unproved-worksheet'}]}),view({unavailable_attachment_ids:['unproved-receipt']}),view({pdf_material:{upload_id:'unproved-pdf'}}),view({pages:[{url:'https://synthetic.invalid/unproved-page'}]}),view({media:{explanation:'unproved-voice'}}),view({message:{...message,unread:true}}),view({action_material:{scoped:false,source_message_only:true,quotes:[{text:'unproved-quote',upload_ids:[],pages:[]}]}}),view({action_material:{scoped:false,quotes:[]}}),view({task_id:'other-task'})]){
  s=state();c.apiFetch=async()=>({ok:true,json:async()=>bad});await c.readSchoolOriginal();
  assert.equal(s.view,null);assert.match(s.error,/本项资料范围尚未核明/);assert.doesNotMatch(dialog.innerHTML,/unproved-|FILE=|data-task-source-only/);
  if(bad.task_id===task.id)assert.throws(()=>c.taskSchoolMaterialHTML(bad),/本项资料范围尚未核明/);
 }
 s=state();c.apiFetch=async()=>({ok:true,json:async()=>view({child_id:'child-b'})});await c.readSchoolOriginal();assert.equal(s.view,null);assert.match(s.error,/原件归属暂时无法核对/);
 let release;s=state();c.apiFetch=()=>new Promise(resolve=>release=resolve);const late=c.readSchoolOriginal();c.child='小岚';release({ok:true,json:async()=>view()});await late;
 assert.equal(s.view,null,'a late source-only reply cannot cross into the next child');assert.equal(dialog.open,false);assert.equal(c.schoolOriginal,null);
 c.child='小溪';dialog.open=true;s=state();c.apiFetch=async()=>({ok:true,json:async()=>view()});await c.readSchoolOriginal();assert.equal(s.view.task_id,task.id);
 s.fullSource=true;s.view=null;c.apiFetch=async path=>{assert.equal(new URL(path,'https://synthetic.invalid').searchParams.has('task_id'),false);return{ok:true,json:async()=>view({task_id:undefined,action_material:undefined})}};await c.readSchoolOriginal();
 html=dialog.innerHTML;assert.equal(s.error,'');assert.match(html,/<h2>老师完整原消息<\/h2>/);assert.ok(html.includes(text),'the whole teacher original stays readable');assert.doesNotMatch(html,/以上为AI整理/,'the whole teacher original is not called AI output');assert.match(html,/data-school-task-source>返回本项资料/);
});
test('school processing notice stays per child and status separates a running third attempt from the exhausted global count',()=>{
 // Fictional data only; app.js slices run without network or model calls.
 const core=readFileSync(__dirname+'/app.js','utf8'),c=vm.createContext({data:null,currentChild:()=>c.data.children[0],esc:escape,sourceCoverageHTML:()=>'',agentPending:()=>[],agentTime:()=>'',currentSourceCardsHTML:()=>'',empty:s=>s,Date});
 vm.runInContext(core.slice(core.indexOf('const currentSources='),core.indexOf('function collectionCheckHTML('))+core.slice(core.indexOf('function agentStatusHTML('),core.indexOf('let schoolInbox=')),c);
 const src=(child_id,n)=>({id:'src-'+child_id,child_id,pending_message_count:n}),now=new Date().toISOString();
 const run=agent=>{c.data={children:[{id:'SYNTHETIC-A'},{id:'SYNTHETIC-B'}],agent:{enabled:true,last_run:now,...agent}};return{today:vm.runInContext('schoolProcessingHTML()',c),status:vm.runInContext('agentStatusHTML(true)',c)}};
 // Same child pending with a global exhausted count: today stays short, status keeps the scope unknown and the global retry.
 let r=run({state:'ready',failed_jobs:1,sources:[src('SYNTHETIC-A',6),src('SYNTHETIC-B',3)]});
 assert.match(r.today,/还有 6 条学校消息尚未整理，作业清单可能不完整。原消息已保存。<button data-page="agent">查看整理状态<\/button>/);
 assert.doesNotMatch(r.today,/全部孩子|自动尝试|上限|data-page="sources"/);
 assert.match(r.status,/本孩子还有 6 条学校消息尚未整理，原消息已保存；下方计数为全部孩子合计，未确认是否含这些消息。/);
 assert.match(r.status,/1 批资料已用满3次自动尝试、尚未成功（全部孩子与资料类型合计）：后续不会再自动重试；原资料保留。 <button data-agent-retry>重新尝试全部孩子未成功的资料<\/button>/);
 assert.doesNotMatch(r.status,/仍可能成功|运行状态待核对|不会自动恢复/);
 assert.doesNotMatch(r.status,/本孩子[^<]*已停止|重试本孩子/);
 // Only the other child has pending messages and a failure: the current child gets no notice.
 r=run({state:'ready',failed_jobs:2,last_error:'另一孩子失败',sources:[src('SYNTHETIC-A',0),src('SYNTHETIC-B',4)]});
 assert.equal(r.today,'');assert.doesNotMatch(r.status,/data-agent-school-pending/);assert.match(r.status,/2 批资料[^<]*全部孩子与资料类型合计/);
 // Third attempt still running: the count already includes it, so nothing claims it has stopped.
 r=run({state:'running',failed_jobs:1,sources:[src('SYNTHETIC-A',6)]});
 assert.match(r.status,/后台正在整理，本轮结果返回前仍可能成功；原资料保留。/);assert.doesNotMatch(r.status,/不会自动恢复|不会再自动重试|运行状态待核对/);
 assert.match(r.status,/下方计数为全部孩子合计，未确认是否含这些消息。/);
 // A stale running state proves neither a live attempt nor its end: the round stays unknown, only the conditional no-retry holds.
 r=run({state:'running',last_run:'2000-01-01T00:00:00Z',failed_jobs:1,sources:[src('SYNTHETIC-A',6)]});
 assert.match(r.status,/1 批资料已用满3次自动尝试、尚未成功（全部孩子与资料类型合计）：运行状态待核对，本轮是否结束尚未确认；本轮仍未成功时不会再自动重试；原资料保留。 <button data-agent-retry>重新尝试全部孩子未成功的资料<\/button>/);
 assert.doesNotMatch(r.status,/不会自动恢复|后续不会再自动重试|仍可能成功|后台正在整理/);
 // Explicit global retry accepted and processing finished: both notices disappear.
 r=run({state:'ready',failed_jobs:0,sources:[src('SYNTHETIC-A',0)]});assert.equal(r.today,'');assert.doesNotMatch(r.status,/data-agent-school-pending|data-agent-failed-jobs|data-agent-retry/);
 // Running without exhausted jobs and a disabled backend keep their own plain wording.
 assert.match(run({state:'running',failed_jobs:0,sources:[src('SYNTHETIC-A',2)]}).status,/本孩子还有 2 条学校消息尚未整理，原消息已保存；后台正在整理。/);
 c.sourceCoverageHTML=()=>'<div data-synthetic-coverage></div>';assert.match(run({enabled:false,state:'disabled',failed_jobs:0,sources:[src('SYNTHETIC-A',2)]}).status,/后台整理尚未启用。/);
});

test('a school review the model read as ready shows only the program gap on the shared card',()=>{
 // Minimal fields of the saved fictional math item: the model's own explanation restates the five listed requirements.
 const h=harness(),core=readFileSync(__dirname+'/app.js','utf8'),refs=['message:qa-ordinary-mixed-day-01:101','message:qa-ordinary-mixed-day-01:102'];
 const goal='完成《平均分练习单》第1、2题。\n答案直接写在练习单上。\n第2题要画出分组过程，不用抄题。\n第3题不用做。\n明天交给数学课代表。';
 const why='老师明确要求全班完成练习单第1、2题并明天交给数学课代表，补充消息进一步说明第2题画分组过程、不用抄题、第3题不用做。',cover=' 同一老师的关联消息或附件尚未核实，是否改变本项待核对；原文要求保留。';
 const receipt={advice:'可先让孩子口述第2题的分组思路，再动笔画在练习单上。',change:'new',goal,purpose:'learning',reason:why,state:'ready',submission:'明天交给数学课代表',target_id:'',title:'数学：完成《平均分练习单》第1、2题'};
 const math={id:'agent-dbeed3e0c7a71efb7f98e2f71f3484ae',child_id:'child-a',kind:'school',state:'pending',title:receipt.title,body:goal,due:'2026-10-23',task_id:'',
  evidence:[{ref:refs[0],text:'晴川三年级五班（纯虚构） · 2026-10-22T16:05:00+08:00\n数学：今天完成《平均分练习单》第1、2题，把答案直接写在练习单上。明天交给数学课代表。'},{ref:refs[1],text:'晴川三年级五班（纯虚构） · 2026-10-22T16:06:00+08:00\n补上刚才的练习单。第2题要画出分组过程，不用抄题。第3题不用做。'}],
  plan:{school_native_cover:{id:'native:9fd59d86a61751038898d23f',linked:[refs[1]],quote:'今天完成《平均分练习单》第1、2题，把答案直接写在练习单上。明天交给数学课代表'},school_selection_receipt:receipt,school_selection_revision:2,
   school_task:{...receipt,origin_basis:{},policy:10,reason:why+cover,state:'review'}}};
 const saved=clean(math),agenda={category:'homework',published_on:'2026-10-22',complete_on:'2026-10-22',due_on:'2026-10-23'};
 vm.runInContext(core.slice(core.indexOf('function requirementHTML('),core.indexOf('function taskFocus(')),h.ctx);vm.runInContext(core.slice(core.indexOf('function agentItemHTML'),core.indexOf('function agentChildHTML')),h.ctx);
 Object.assign(h.ctx,{esc:escape,schoolPendingOriginalsHTML:()=>'',schoolOriginalButtons:xs=>xs.map(x=>`<button data-school-original-ref="${escape(x)}">原通知与原件</button>`).join('')});h.ctx.data.agent={items:[math]};
 const split=html=>{const at=html.indexOf('<details class="task-reference task-more">');assert.ok(at>0,'the existing details remain');return [html.slice(0,at),html.slice(at)]};
 const gapText=main=>{const m=main.match(/data-school-review-gap>([^<]*)</g)||[];assert.equal(m.length,1,'exactly one gap on the card');return m[0].replace(/^data-school-review-gap>|<$/g,'')};
 const card=html=>{const [main,more]=split(html);return {main,more,gap:gapText(main)}};
 // Today, the full list and the agent page share one compact card.
 const pending={id:math.id,kind:'school',child_ids:['child-a'],title:math.title,agenda};
 for(const [label,html] of [['today',h.ctx.taskGroupsHTML([pending],true)],['list',h.ctx.taskGroupsHTML([pending])],['agent page',h.ctx.agentItemHTML(math,{compact:true,agenda})]]){
  const {main,more,gap}=card(html);
  assert.equal(gap,'待补充：'+escape(cover.trim()),label+': the unverified linked material is the visible gap');
  assert.ok(!main.includes(escape(why))&&!main.includes('补充消息进一步说明'),label+': the listed requirements are not restated');
  assert.deepEqual([...main.matchAll(/<li>([^<]*)<\/li>/g)].map(x=>x[1]),goal.split('\n').map(escape),label+': all five requirements stay one per row');
  assert.match(main,/发布：2026-10-22/,label);assert.match(main,/2026-10-23/,label);
  for(const ref of refs){assert.ok(main.includes('data-school-original-ref="'+escape(ref)+'"'),label+': both originals reachable');assert.ok(more.includes(escape(ref)),label)}
  assert.ok(more.includes(escape(why+cover)),label+': the complete saved reason stays in the existing details');
  assert.match(main,/有信息待补充/,label);assert.match(main,/>补充缺失信息</,label);assert.doesNotMatch(html,/type="checkbox"|data-check|>加入事项</,label+' remains a review, never a task');
 }
 assert.deepEqual(clean(math),saved,'rendering never rewrites the saved record');assert.equal(h.ctx.data.tasks.length,0);
 // Anything not proven to be the model's own ready explanation followed by program checks keeps its complete wording.
 const variant=(task,extra={})=>({...math,plan:{...math.plan,...extra,school_task:{...math.plan.school_task,...task}}});
 const late=' 原截止日期已过，请核对是否已处理或仍需补办；不推定完成或安排今天补做。',fix=' 更正涉及另一日期，原日期与更正日期待核对；未自动改期。';
 for(const [label,item,shown] of [
  ['unknown legacy reason',variant({},{school_selection_receipt:undefined}),why+cover],
  ['model already doubted',variant({},{school_selection_receipt:{...receipt,state:'review'}}),why+cover],
  ['truncated explanation',variant({reason:why.slice(0,20)+cover}),why.slice(0,20)+cover],
  ['changed goal',variant({goal:goal+'\n另附说明。'}),why+cover],
  ['no program check',variant({reason:why}),why],
  ['joined without a separate check',variant({reason:why+'另有说明。'}),why+'另有说明。']]){
  const {more,gap}=card(h.ctx.agentItemHTML(item,{compact:true,agenda}));
  assert.equal(gap,'待补充：'+escape(shown),label+' keeps the whole reason on the card');assert.ok(!more.includes(escape(shown)),label+' is not repeated in the details');
 }
 for(const [label,suffix] of [['past date',late+cover],['correction',fix+cover],['date only',late]]){
  const {main,more,gap}=card(h.ctx.agentItemHTML(variant({reason:why+suffix}),{compact:true,agenda}));
  assert.equal(gap,'待补充：'+escape(suffix.trim()),label+': every program check stays visible');assert.ok(!main.includes(escape(why)),label);assert.ok(more.includes(escape(why+suffix)),label);
 }
 const unsafe='<b>老师</b>要求\n照原单作答',check=' <img src=x onerror=alert(1)>关联原件待核对。',escaped=h.ctx.agentItemHTML(variant({reason:unsafe+check},{school_selection_receipt:{...receipt,reason:unsafe}}),{compact:true,agenda});
 assert.doesNotMatch(escaped,/<b>|<img/);const {gap,more}=card(escaped);assert.equal(gap,'待补充：'+escape(check.trim()));assert.ok(more.includes(escape(unsafe+check)));
});
test('subject filing keeps each wrong question, its own correction and new question, and another paper apart',()=>{
 // G02: one homework's two wrong questions on different knowledge points, a correction and an independent new question
 // for one of them only, another paper with the same question number, an unsubjected record, and another child.
 const learning=readFileSync(__dirname+'/learning.js','utf8'),ctx=vm.createContext({});
 vm.runInContext(learning.slice(learning.indexOf('function learningCases('),learning.indexOf('function learningDateGap(')),ctx);
 vm.runInContext(source.slice(source.indexOf('const subjectGeneral='),source.indexOf('function subjectFiledHTML(')),ctx);
 const learningCases=vm.runInContext('learningCases',ctx),subjectFiled=vm.runInContext('subjectFiled',ctx),recordSubjectKey=vm.runInContext('recordSubjectKey',ctx),readingSubjectKey=vm.runInContext('readingSubjectKey',ctx);
 const rows=[
  {id:11,child:'甲',day:'2026-10-20',category:'学习进展',subject:'数学',title:'练习一 第3题',note:'知识点：进位加法',task_id:'T-MATH'},
  {id:12,child:'甲',day:'2026-10-20',category:'学习进展',subject:'数学',title:'练习一 第5题',note:'知识点：单位换算',task_id:'T-MATH'},
  {id:13,child:'甲',day:'2026-10-21',category:'学习进展',subject:'数学',title:'订正第3题',related_record_id:11,followup_kind:'订正',assistance:'提示后完成'},
  {id:14,child:'甲',day:'2026-10-23',category:'学习进展',subject:'',title:'新题 38+5',related_record_id:11,followup_kind:'复测',assistance:'独立尝试',practice_relation:'相近的新题或新片段'},
  {id:15,child:'甲',day:'2026-10-22',category:'学习进展',subject:'数学',title:'练习二 第3题',note:'知识点：进位加法'},
  {id:16,child:'甲',day:'2026-10-22',category:'学习进展',subject:'',title:'完成第3页'},
  {id:17,child:'乙',day:'2026-10-22',category:'学习进展',subject:'数学',title:'练习一 第3题'}];
 ctx.data={tasks:[],records:rows};
 const before=JSON.stringify(rows),cases=learningCases(rows,'甲'),filed=subjectFiled(cases,g=>recordSubjectKey(g.root));
 // The filing runs in its own VM: compare its plain JSON values, not the other realm's Array prototype.
 assert.deepEqual(clean(filed.map(([key,list])=>[key,list.map(g=>g.root.id).sort((a,b)=>a-b)])),[['数学',[11,12,15]],['科目待定',[16]]],'one subject section, three separate lines, unknown kept apart');
 assert.ok(cases.every(g=>g.items.every(r=>r.child==='甲')),'another child never enters the filing');
 const q3=cases.find(g=>g.root.id===11);
 assert.deepEqual(clean(q3.items.map(r=>r.id)),[11,13,14],'the correction and the new question stay on question 3 only');
 assert.equal(q3.parents.get(q3.items[2]).id,11);assert.equal(q3.items[2].assistance,'独立尝试');
 assert.deepEqual(clean(cases.find(g=>g.root.id===12).items.map(r=>r.id)),[12],'question 5 borrows no correction from question 3');
 assert.deepEqual(clean(cases.find(g=>g.root.id===15).items.map(r=>r.id)),[15],'another paper with the same number is its own line');
 // Growth files the linked re-test without its own subject under its original question's 数学; the unlinked one stays 科目待定.
 assert.deepEqual(clean(subjectFiled(rows.filter(r=>r.child==='甲'),r=>recordSubjectKey(r)).map(([key,list])=>[key,list.map(r=>r.id)])),[['数学',[11,12,13,14,15]],['科目待定',[16]]]);
 assert.equal(JSON.stringify(rows),before,'filing writes no subject, note or relation back');
 // Original homework feedback -> two wrong questions -> a correction, all saved without a subject, reach the same child's
 // math task; a saved subject wins; missing, other-child, duplicated, conflicting or unknown links stay 科目待定.
 const task=(id,child,agenda)=>({id,child,agenda}),known=s=>({subject_state:'known',subjects:[s]});
 const tasks=[task('T-MATH','甲',known('数学')),task('T-OTHER','乙',known('语文')),task('T-DUP','甲',known('数学')),task('T-DUP','甲',known('英语')),task('T-GEN','甲',{subject_state:'general',subjects:[]}),task('T-UNK','甲',{subject_state:'unknown',subjects:[]})];
 const rec=(id,extra)=>({id,child:'甲',day:'2026-10-24',category:'学习进展',subject:'',title:'记录'+id,source:'',...extra});
 const linked=[rec(21,{source:'事项:T-MATH',followup_kind:'作业检查'}),rec(22,{source:'错题照片核对',linked_task_id:'T-MATH',title:'第3题'}),rec(23,{source:'错题照片核对',linked_task_id:'T-MATH',title:'第5题'}),
  rec(24,{related_record_id:22,followup_kind:'订正',linked_task_id:'T-MATH'}),rec(25,{subject:'英语',linked_task_id:'T-MATH'}),rec(26,{related_record_id:25}),
  rec(27,{linked_task_id:'T-OTHER'}),rec(28,{linked_task_id:'T-GONE'}),rec(29,{linked_task_id:'T-DUP'}),rec(30,{linked_task_id:'T-MATH',related_record_id:25}),
  rec(31,{related_record_id:99}),rec(32,{linked_task_id:'T-GEN'}),rec(33,{linked_task_id:'T-UNK'}),rec(34,{title:'数学口算'}),{...rec(99,{subject:'数学'}),child:'乙'}];
 ctx.data={tasks,records:linked};const saved=JSON.stringify(ctx.data);
 assert.deepEqual(linked.map(r=>[r.id,recordSubjectKey(r)]),[[21,'数学'],[22,'数学'],[23,'数学'],[24,'数学'],[25,'英语'],[26,'英语'],[27,'科目待定'],[28,'科目待定'],[29,'科目待定'],[30,'科目待定'],[31,'科目待定'],[32,'综合事务'],[33,'科目待定'],[34,'科目待定'],[99,'数学']]);
 assert.deepEqual(clean(subjectFiled(linked.filter(r=>r.child==='甲'&&[22,23,24].includes(r.id)),r=>recordSubjectKey(r)).map(([key,list])=>[key,list.map(r=>r.id)])),[['数学',[22,23,24]]],'the two wrong questions and the correction stay three records');
 // Reading follows its own subject, else the same child's source task; a book name in any language is never read.
 const book=(subject,source_task_id,name)=>({child:'甲',subject,source_task_id,book:name});
 assert.deepEqual([book('','T-MATH','English Reader'),book('','','英语分级读物 English'),book('','T-OTHER','语文课外读'),book('综合','T-MATH','自然观察'),book('语文','T-MATH','古诗'),book('','T-GEN','手工')].map(readingSubjectKey),['数学','科目待定','科目待定','综合事务','语文','综合事务']);
 assert.equal(JSON.stringify(ctx.data),saved,'the projection writes nothing back');
});
test('a wide day page opens only a row of the list it shows: an empty 待办 opens no hidden undated row, a dated or chosen row does',()=>{
 const h=harness(),d=h.ctx.data,state=k=>vm.runInContext(k,h.ctx);
 Object.assign(h.ctx,{filters:()=>'',revealTaskLink(){},revealRecordTopic(){},groveLoadMaterials(){}});
 const row=(id,title,extra={})=>({id,task_id:'',kind:'school',child_id:'child-a',child_ids:['child-a'],subject:'语文',title,when:'unknown',today:false,lines:[],facts:[],...extra});
 const old=row('old-undated','虚构旧未定事项'),dated=row('dated-today','虚构今天作业',{when:'today',today:true});
 const view=groups=>({'child-a':{groups,undated:[{subject:'语文',items:[old]}],closed:[],counts:{open:groups.length,today:groups.length}}});
 const detail=html=>html.split('id="groveDetail"')[1]||'';
 d.today_calendar={inbox:[],events:[],timetables:[]};d.today_view=view([]);let html=h.ctx.todayTasksHTML();
 assert.equal(state('groveSelected'),'','no automatic choice from a hidden list');
 assert.doesNotMatch(detail(html),/虚构旧未定事项/,'the old undated row stays out of the detail while 待办 is empty');
 assert.match(detail(html),/grove-empty/);assert.match(html,/data-grove-scope-list="undated" hidden/);
 // Chosen by a click or a link (both show its own list), it opens and stays chosen across a deliberate switch to 待办.
 vm.runInContext("groveSelected='old-undated';groveScope=groveScopeOf(groveView(),'old-undated')",h.ctx);html=h.ctx.todayTasksHTML();
 assert.match(detail(html),/虚构旧未定事项/);assert.doesNotMatch(html,/data-grove-scope-list="undated" hidden/);
 vm.runInContext("groveScope='open'",h.ctx);assert.match(detail(h.ctx.todayTasksHTML()),/虚构旧未定事项/,'a chosen row is not dropped by a scope switch');
 // A fresh wide page with a dated row opens that row, never the undated one.
 vm.runInContext("groveSelected='';groveScope='open'",h.ctx);d.today_view=view([{subject:'语文',items:[dated]}]);html=h.ctx.todayTasksHTML();
 assert.equal(state('groveSelected'),'dated-today');assert.match(detail(html),/虚构今天作业/);assert.doesNotMatch(detail(html),/虚构旧未定事项/);
 // The 日期未定 list chosen with nothing chosen opens its own first row; a narrow page chooses nothing.
 vm.runInContext("groveSelected='';groveScope='undated'",h.ctx);assert.match(detail(h.ctx.todayTasksHTML()),/虚构旧未定事项/);
 h.width=360;vm.runInContext("groveSelected='';groveScope='open'",h.ctx);h.ctx.todayTasksHTML();assert.equal(state('groveSelected'),'');
});
