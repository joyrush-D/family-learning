// Calendar dates are date-only values. UTC arithmetic avoids daylight-saving shifts.
const calendarKinds={school:'学校安排',activity:'课外活动',study:'学习安排',family:'家庭时光',other:'其他'};
const calendarStatuses={tentative:'暂定',confirmed:'已确定',cancelled:'已取消',completed:'已完成'};
const calendarState={week:'',day:'',childID:'',visible:false,result:null,range:'',error:'',loading:false,dirty:false,sequence:0,controller:null};
let calendarPending=null,calendarSaving=false,calendarJump=0,calendarDraftContext=null;
let calendarSyncVersion=0,calendarWeekdaysChosen=false;
let occurrenceContext=null,occurrencePending=null,occurrenceSaving=false,occurrenceConflict=false;
function calendarAdd(day,n){const d=new Date(day+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)}
function calendarMonday(day){const n=new Date(day+'T12:00:00Z').getUTCDay();return calendarAdd(day,-((n+6)%7))}
function calendarDays(){return Array.from({length:7},(_,i)=>calendarAdd(calendarState.week,i))}
function calendarNames(ids){return (ids||[]).map(id=>data.children.find(c=>c.id===id)?.name||'档案待核对').join('、')}
function calendarItems(items,day){return items.filter(x=>x.day===day&&(x.child_ids||[x.child_id]).includes(currentChild()?.id))}
function calendarInvalidate(keep=false){calendarState.sequence++;calendarState.controller?.abort();calendarState.loading=false;calendarState.dirty=true;if(!keep){calendarState.result=null;calendarState.range=''}calendarState.error=''}
window.FamilyCalendar={invalidate:calendarInvalidate,hasPending:()=>!!(calendarPending||occurrencePending),openDraft:calendarOpenAssistant,openCitation:calendarOpenCitation,leave(){if(calendarState.visible){calendarJump++;calendarState.visible=false;calendarState.sequence++;calendarState.controller?.abort();calendarState.loading=false}}};
function calendarHomeHTML(){return `<section class="calendar-entry"><span aria-hidden="true">▦</span><div><h2>把一周留给成长</h2><p>上学、探索、一起度过的时间，放在同一张日历里。</p></div><div class="calendar-entry-actions"><button class="primary" data-page="calendar">打开成长日历</button><button data-calendar-weekend-home>看看本周末</button></div></section>`}
function calendarRepeatLabel(e){const mode={none:'',daily:'每天',weekly:'每周',weekends:'周末',monthly:'每月'}[e.repeat]||'';return mode+(e.repeat_days?.length?' '+e.repeat_days.map(d=>e.repeat==='weekly'?'周'+'一二三四五六日'[d-1]:d+'日').join('、'):'')}
function calendarEventHTML(e){
 const t=e.task_id?data.tasks.find(t=>t.id===e.task_id&&e.child_ids.includes(data.children.find(c=>c.name===t.child)?.id)):null;
 return `<article tabindex="-1" data-query-target="calendar:${esc(e.id)}:${esc(e.day)}" class="calendar-event ${e.status==='cancelled'?'calendar-cancelled':''}"><div class="calendar-event-meta"><span>${esc(e.review?'家庭复习':calendarKinds[e.category]||'安排')}</span><span class="calendar-status calendar-${esc(e.status)}">${esc(calendarStatuses[e.status]||'状态待核对')}</span></div><h3>${esc(e.title)}</h3>${e.review?`<p class="small calendar-review" data-calendar-review="${esc(e.review.record_id)}">家长安排的复习，不是老师布置的作业；完成只记这次复习${e.review.basis_state==='basis_changed'?' · 原错题之后更正过，请核对':e.review.basis_state==='missing'?' · 原错题读不到，请核对':''}</p><button type="button" data-review-open="${esc(e.review.record_id)}" data-review-child="${esc(e.review.child_id)}">打开原错题与知识点</button>${e.review.task_id&&typeof openTaskFocus==='function'?`<button type="button" data-review-task="${esc(e.review.task_id)}">回原作业</button>`:''}`:''}<p class="calendar-time">${esc(e.day)} · ${e.start_time?esc(e.start_time)+(e.end_time?'–'+esc(e.end_time):''):'时间未填写'}</p><p class="calendar-who">${esc(calendarNames(e.child_ids))}${calendarRepeatLabel(e)?' · '+esc(calendarRepeatLabel(e)):''}</p>${e.location?`<p class="calendar-location">⌖ ${esc(e.location)}</p>`:''}${e.note?`<p class="source calendar-requirements">${esc(e.note)}</p>`:''}${e.source||e.repeat!=='none'?`<details><summary>出处与重复规则</summary>${e.source?`<p class="source">出处：${esc(e.source)}</p>`:''}${e.repeat!=='none'?`<p>起点 ${esc(e.series_day)}${e.until?' · 截至 '+esc(e.until):' · 未设截止'}</p>`:''}</details>`:''}${t?`<p class="calendar-task-status ${taskDismissed(t)?'calendar-family-decision':''}">${taskDismissed(t)?esc(t.child)+'：':'清单：'}${esc(taskStatusLabel(status(t)))}</p>`:''}${e.task_id?`<button class="calendar-card-action" data-calendar-task="${esc(e.task_id)}">核对原事项 →</button>`:''}${e.editable&&!e.occurrence?.series_id&&e.repeat==='none'&&!['cancelled','completed'].includes(e.status)?`<button data-calendar-complete="${esc(e.id)}">确认完成</button>`:''}${e.occurrence?.series_id?`<p class="small muted">${e.occurrence.day!==e.day?'从 '+esc(e.occurrence.day)+' 改期 · ':''}本次记录独立保留</p><button data-calendar-once="${esc(e.id)}" data-occurrence-day="${esc(e.day)}">处理本次</button>`:''}${e.editable&&(!e.occurrence?.series_id||e.repeat!=='none')?`<button class="calendar-card-action" data-calendar-edit="${esc(e.id)}">${e.repeat!=='none'?'编辑重复规则':'编辑安排'}</button>`:''}</article>`;
}
// A family review, or an eligible standalone wrong card (groveWrongTopicHTML), opens the same wrong item and topic (the existing
// record-topic dialog) or its original task; nothing is written.
if(typeof document!=='undefined'&&document.addEventListener)document.addEventListener('keydown',e=>{
 if(e.key!=='Escape')return;
 const root=document.querySelector('.grove3');if(!root||!root.classList.contains('is-detail'))return;
 e.preventDefault();groveOpenCancel();groveCloseDetail();if(history.state?.grove)history.back();
});
document.addEventListener('click',e=>{const b=e.target?.closest?.('[data-review-task]');if(b&&typeof openTaskFocus==='function')openTaskFocus(b.dataset.reviewTask);
 const o=e.target?.closest?.('[data-review-open]');if(o){recordTopicPending={id:Number(o.dataset.reviewOpen),child:o.dataset.reviewChild};revealRecordTopic()}});
function calendarTimetableHTML(t,options={}){return `<details ${options.open?'open':''} tabindex="-1" data-query-target="timetable:${esc(t.id)}:${esc(t.day)}" class="calendar-timetable"><summary><span>课表 · ${esc(calendarNames([t.child_id]))}</span><small>${t.sessions.length} 个节次</small></summary><p class="small">${esc(t.title)}</p><ol>${t.sessions.map(s=>`<li><span>${esc(s.slot)}</span><strong>${esc(s.title)}</strong></li>`).join('')}</ol>${t.note?`<p class="source small">${esc(t.note)}</p>`:''}${t.source?`<p class="source small">出处：${esc(t.source)}</p>`:''}${(t.uploads||[]).map(id=>`<a href="${endpoint('/upload/')}${encodeURIComponent(id)}" target="_blank" rel="noopener">查看课表原件</a>`).join(' ')}${t.import_id?`<button data-timetable-edit="${esc(t.import_id)}">更正课表</button>`:''}${t.attachment?`<a href="${endpoint('/attachment/')}${encodeURIComponent(t.attachment)}" target="_blank" rel="noopener">查看课表原件 ↗</a>`:''}<p class="small muted">按已提供节次展示，未填写的钟点和单双周仍待核对。</p></details>`}
function agendaDueLabel(m){return m?.due_kind==='event'?'活动日期':m?.due_kind==='handback'?'交回':m?.due_kind==='inspection'?'检查':m?.due_kind==='arranged'?'安排日':m?.due_kind==='bring'?'带来':'截止'}
// A family entry has no school publication to check, so only a known date is shown; school items keep "待核对".
// noDeadline: the item's saved date words are the stored contract for "none given" (无明确截止), shown on its own line, so there is
// no teacher day left to check. Any other missing day (unread, ambiguous, an old cache without those words) keeps 截止待核对.
function agendaDateHTML(m,day=data.today,family=false,noDeadline=false){return `<p class="agenda-dates">${m.published_at||m.published_on||!family?`<span>发布：${esc(m.published_at?m.published_at.slice(0,16).replace('T',' '):m.published_on||'待核对')}</span>`:''}${m.complete_on&&(m.complete_on!==m.due_on||m.due_kind==='handback')?`<span data-complete-on="${esc(m.complete_on)}">${m.complete_on===day?'今天':''}完成：${esc(m.complete_on)}</span>`:''}${m.due_on||!noDeadline?`<span>${m.due_on?`${m.due_on<day?(['event','inspection','arranged'].includes(m.due_kind)?'已过 · ':'逾期 · '):''}${agendaDueLabel(m)}：${esc(m.due_on)}`:'截止待核对'}</span>`:''}${m.scheduled_on?`<span>计划：${esc(m.scheduled_on)}</span>`:''}</p>`}
// The shared day projection's own lines (the day_view row the list shows) for this exact item of the current child. A pending
// school card's detail and calendar entry read them; the saved goal, its 提交要求 and every date/state stay saved as written.
function agendaSharedLines(item){
 const id=currentChild()?.id;if(!id||!(item?.child_ids||[]).includes(id))return null;
 const views=[data.today_view?.[id],...(typeof groveDays==='undefined'?[]:[...groveDays.values()].filter(v=>v?.child_id===id))];
 for(const v of views){const r=groveRows(v).find(r=>r.id===item.id);if(Array.isArray(r?.lines)&&r.lines.length)return r.lines}
 return null;
}
function agendaItemHTML(item,rowLines){
 if(item.kind==='event')return calendarEventHTML(item.event);
 if(item.kind==='study')return agendaStudyHTML(item);
 if(item.kind==='task'){const t=data.tasks.find(t=>t.id===item.task_id);if(t?.focus?.box==='wish')return wishTaskHTML(t);return t?`<div class="agenda-task">${taskHTML(t,{compact:true})}</div>`:''}
 const source=(data.agent?.items||[]).find(x=>x.id===item.id);
 return `<div class="agenda-school" id="school-review-${esc(item.id)}" data-query-target="school-review:${esc(item.id)}" tabindex="-1">${source?agentItemHTML(source,{compact:true,agenda:item.agenda,lines:Array.isArray(rowLines)?rowLines:agendaSharedLines(item)}):`<h3>${esc(item.title)}</h3><p>此条尚未载入详情，请在学校信息中核对。</p><button data-page="agent">查看学校信息</button>`}</div>`;
}
function calendarStudyStatus(item){return (item.result||(item.status==='running'?'正在计时':item.status==='paused'?'已暂停':'待开始'))+(item.result_actor==='child'?' · 孩子自述待核对':'')}
function agendaStudyHTML(item){return `<article class="task agenda-study"><span class="chip">${esc(calendarNames(item.child_ids))}</span><h3>${esc(item.title)}</h3><p>${esc(calendarStudyStatus(item))}</p><button data-agenda-study="${esc(item.child_ids[0])}" data-agenda-day="${item.day}">打开作业执行</button></article>`}
function calendarDayItems(day){
 const r=calendarState.result,items=calendarItems(r.agenda||[],day),linked=new Set(items.map(x=>x.task_id).filter(Boolean));
 return [...items,...calendarItems(r.study||[],day).filter(x=>!items.some(i=>i.id===x.id)&&(!x.task_id||!linked.has(x.task_id)))];
}
function calendarRevealDay(){
 const strip=$('.calendar-week-scroll'),column=$('[data-calendar-column="'+calendarState.day+'"]');
 if(strip&&column&&strip.scrollWidth>strip.clientWidth)strip.scrollLeft=column.offsetLeft;
}
function calendarWeekHTML(){
 if(calendarState.range!==calendarState.week+'/'+calendarAdd(calendarState.week,6))return '<p role="status">正在读取一周安排…</p>';
 const r=calendarState.result;
 return `<p class="small muted calendar-week-help">一周总览 · 可滚动查看全部事项，点击日期在下方跟进。<span>左右滑动查看整周。</span></p><div class="calendar-week-scroll" tabindex="0" role="region" aria-label="一周事项总览"><div class="calendar-week-grid">${calendarDays().map((day,i)=>{
  const rows=calendarDayItems(day),events=calendarItems(r.events,day),tables=calendarItems(r.timetables,day);
  // The week keeps its time line for plans and lessons; its items are summarised by subject, never by two type counts.
  const groups=taskSubjectGroups(rows).map(([key,list])=>[esc(key)+' · '+list.length,list]);
  const item=(title,meta,closed=false)=>`<button class="calendar-week-item${closed?' is-closed':''}" data-calendar-day="${day}" data-calendar-detail><strong>${esc(title)}</strong><small>${esc(meta)}</small></button>`;
  return `<section class="calendar-day${day===data.today?' is-today':''}" data-calendar-column="${day}"><button class="calendar-day-heading" data-calendar-day="${day}" data-calendar-detail aria-pressed="${day===calendarState.day}" ${day===data.today?'aria-current="date"':''}><span>周${'一二三四五六日'[i]}</span><strong>${Number(day.slice(5,7))}/${Number(day.slice(8))}</strong>${day===data.today?'<small>今天</small>':''}</button><div class="calendar-day-body">${groups.map(([label,list])=>list.length?`<h3>${label}</h3>${list.map(x=>item(x.title||data.tasks.find(t=>t.id===x.task_id)?.title||'事项待核对',[calendarNames(x.child_ids),x.kind==='school'?'待核对':x.kind==='study'?calendarStudyStatus(x):taskStatusLabel(x.status)].filter(Boolean).join(' · '),x.closed)).join('')}`:'').join('')}${events.length?`<h3>计划</h3>${events.map(x=>item(x.title,[x.start_time||'时间待定',calendarNames(x.child_ids),calendarStatuses[x.status]].join(' · '),['completed','cancelled'].includes(x.status))).join('')}`:''}${tables.length?`<h3>课表</h3>${tables.map(x=>calendarTimetableHTML(x)).join('')}`:''}${!rows.length&&!events.length&&!tables.length?'<p class="small muted">暂无已收录安排</p>':''}</div></section>`;
 }).join('')}</div></div>`;
}
function calendarAgendaHTML(){
 if(calendarState.loading&&!calendarState.result)return '<p role="status">正在读取安排…</p>';
 if(calendarState.error)return `<p class="error" role="alert">${esc(calendarState.error)}</p><button data-calendar-retry>重试</button>`;
 if(!calendarState.result)return '<p role="status">准备读取日历…</p>';
 const r=calendarState.result,day=calendarState.day,items=calendarDayItems(day),tables=calendarItems(r.timetables,day);
 const section=(title,html)=>`<section class="card agenda-group"><h2>${title}</h2>${html||'<p class="small muted">没有已收录的事项</p>'}</section>`;
 return `${r.source_error?`<p class="error">${esc(r.source_error)}</p>`:''}${calendarWeekHTML()}<h2 class="agenda-day-title" id="calendarDayDetails" tabindex="-1">${esc(day)}${day===data.today?' · 今天':''} · 当天详情</h2><div class="agenda-groups">${calendarDayGroups(items,calendarItems(r.events,day),tables).map(([key,g])=>section(esc(key),[...g.lessons.map(({s})=>`<p class="subject-lesson"><span class="chip">课表 ${esc(s.slot)}</span> <strong>${esc(s.title)}</strong></p>`),...g.plans.map(calendarEventHTML),...g.rows.map(subjectItemHTML)].join(''))).join('')||section('当天事项','')}</div>${tables.length?`<div class="calendar-day-timetables">${tables.map(t=>calendarTimetableHTML(t)).join('')}</div>`:'<p class="small muted">当天课表尚未提供</p>'}<p class="small muted">限期事项每天显示直到完成；逾期继续保留。未明确日期的事项在收集箱核对。</p>`;
}
// One day is filed by subject too: each lesson sits under its own course name as the timetable writes it (slot and
// repeat rules unchanged), a family plan under the subject its own title names, then that subject's tracked items. The
// timetable record itself (original, correction, unchecked slots) stays below as its own management view.
function calendarDayGroups(items,plans,tables){
 const groups=new Map(taskSubjectGroups(items).map(([key,rows])=>[key,{rows,plans:[],lessons:[]}]));
 const add=(key,kind,x)=>{if(!groups.has(key))groups.set(key,{rows:[],plans:[],lessons:[]});groups.get(key)[kind].push(x)};
 for(const t of tables)for(const s of t.sessions)add(s.title||subjectUnknown,'lessons',{t,s});
 // A plan's subject is read from its own title on the server; plans of the same title read the same.
 for(const e of plans){const x=(calendarState.result?.inbox||[]).find(x=>x.kind==='event'&&x.title===e.title);add(x?taskSubjectKey(x):subjectGeneral,'plans',e)}
 const rank=key=>key===subjectUnknown?2:key===subjectGeneral?1:0;
 return [...groups].sort(([a],[b])=>rank(a)-rank(b));
}
function calendarHTML(){
 if(!calendarState.week){calendarState.week=calendarMonday(data.today);calendarState.day=data.today;calendarState.result=data.today_calendar;calendarState.range=data.today+'/'+data.today}
 calendarState.childID=currentChild()?.id||'';calendarState.visible=true;
 return `<section class="calendar-heading"><div><h1>家庭日历</h1></div><div class="toolbar"><button class="primary" data-calendar-new="${calendarState.day}">＋ 新建计划</button><button data-calendar-ask>说一句安排</button><details class="calendar-tools"><summary>课表与设置</summary><div class="toolbar"><button data-timetable-open>导入 / 管理课表</button><button data-calendar-sync>同步到手机</button><button data-new-task="yes">收集事务</button></div></details></div></section><div class="calendar-controls"><button data-calendar-shift="-7" aria-label="上一周">‹</button><label><span class="sr-only">跳到日期</span><input type="date" data-agenda-date value="${calendarState.day}"></label><button data-calendar-shift="7" aria-label="下一周">›</button><button data-calendar-current>今天</button></div><div class="calendar-kids">${data.children.map(c=>`<button data-calendar-child="${esc(c.id)}" aria-pressed="${c.id===calendarState.childID}">${esc(c.name)}</button>`).join('')}</div>${calendarPending||occurrencePending?'<p role="status">上次保存未确认。<button data-calendar-resume>继续核对</button></p>':''}<div id="calendarAgenda">${calendarAgendaHTML()}</div>`;
}
function taskInboxItems(){return (data.today_calendar?.inbox||[]).filter(x=>x.child_ids.includes(currentChild()?.id))}
function taskItemCompleted(x){return x.closed&&(x.kind==='task'?x.status==='已完成':x.kind==='event'?x.event.status==='completed':x.kind==='study'&&x.result==='完成'&&x.result_actor==='parent')}
function taskItemOverdue(x){const day=exactTaskDay(x.agenda.due_on||x.agenda.scheduled_on);return !x.closed&&x.agenda.box!=='wish'&&(!x.event?.repeat||x.event.repeat==='none')&&!!day&&day<data.today}
function taskBoxes(){const all=taskInboxItems(),open=all.filter(x=>!x.closed);return {'Inbox':open.filter(x=>x.agenda.box!=='wish'),'Wish':open.filter(x=>x.agenda.box==='wish'),'计划':open.filter(x=>x.agenda.box!=='wish'&&x.agenda.scheduled_on),'已完成':all.filter(taskItemCompleted),'已逾期':all.filter(taskItemOverdue),'已搁置':all.filter(x=>x.closed&&!taskItemCompleted(x)),'全部':all}}
function taskBoxesHTML(){return `<div class="tasktabs task-boxes">${Object.entries(taskBoxes()).sort(([a],[b])=>a==='全部'?-1:b==='全部'?1:0).map(([name,rows])=>`<button data-task-box="${name}" aria-pressed="${page==='tasks'&&taskView===name}">${({Inbox:'收集箱',Wish:'心愿'})[name]||name} <span>${rows.length}</span></button>`).join('')}</div>`}
function wishTaskHTML(t){return `<article class="task wish-task" data-query-target="task:${esc(t.id)}"><span class="chip">${esc(t.child)} · 心愿</span><h3>${esc(t.title)}</h3>${taskActionHTML(t)}<div class="tasktools">${!taskClosed(t)?`<button class="primary" data-task-plan="${esc(t.id)}">转成计划</button><button data-task-focus="${esc(t.id)}">编辑心愿</button><button data-task-decisions="${esc(t.id)}">暂时放下</button>`:`<button data-task-restore="${esc(t.id)}">恢复心愿</button>`}</div></article>`}
function homeworkByChildHTML(items){
 return items.length?`<div class="homework-child task-list" data-homework-child="${esc(currentChild()?.id)}">${items.map(agendaItemHTML).join('')}</div>`:'';
}
// Subject is the first and only grouping: one flat section per subject that has items. Type, date and status stay on
// each card; a cross-subject item is one card in its joint section, and 综合事务 and 科目待定 never mix.
const subjectGeneral='综合事务',subjectUnknown='科目待定';
function taskSubjectKey(x){const a=x.agenda||{};return a.subject_state==='known'&&(a.subjects||[]).length?a.subjects.join(' · '):a.subject_state==='general'?subjectGeneral:subjectUnknown}
function taskSubjectID(key){return 'subject-'+key.replace(/\s+/g,'')}
function taskSubjectGroups(items){return subjectFiled([...new Set(items)],taskSubjectKey)}
// Every other tracking list files the same way: its saved subject as written, else 科目待定 (never one read from a title
// or file name), 综合事务 and 科目待定 last. Rows keep their own order, card and id inside a subject, so nothing merges.
function subjectFiled(rows,keyOf){
 const groups=new Map();for(const x of rows){const key=String(keyOf(x)||'').trim()||subjectUnknown;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(x)}
 const rank=key=>key===subjectUnknown?2:key===subjectGeneral?1:0;
 return [...groups].sort(([a],[b])=>rank(a)-rank(b));
}
// A record or reading item with no saved subject is shown, read-only, under the one original it is reliably tied to: the
// same child's existing task, or the same child's related record. A missing, other-child or conflicting link stays
// 科目待定; a saved subject always wins and nothing is written back. Titles, book names and file names are never read.
function savedSubjectKey(value){const s=String(value||'').trim();return s==='综合'?subjectGeneral:s}
function linkedTaskSubjectKey(id,childName){if(!id)return null;const t=(data.tasks||[]).filter(t=>t.id===id);return t.length===1&&t[0].child===childName?taskSubjectKey(t[0]):undefined}
function recordSubjectKey(r,seen=new Set()){
 const own=savedSubjectKey(r?.subject);if(own||!r||seen.has(r.id))return own||subjectUnknown;seen.add(r.id);
 const source=String(r.source||''),task=linkedTaskSubjectKey(source.startsWith('事项:')?source.slice(3):r.linked_task_id,r.child);
 let parent=null;if(r.related_record_id!=null){const p=(data.records||[]).filter(x=>x.id===r.related_record_id);parent=p.length===1&&p[0].child===r.child?recordSubjectKey(p[0],seen):undefined}
 const keys=new Set([task,parent].filter(k=>k&&k!==subjectUnknown));
 return task===undefined||parent===undefined||keys.size!==1?subjectUnknown:[...keys][0];
}
function readingSubjectKey(t){return savedSubjectKey(t?.subject)||linkedTaskSubjectKey(t?.source_task_id,t?.child)||subjectUnknown}
function subjectFiledHTML(rows,keyOf,rowHTML,name){return subjectFiled(rows,keyOf).map(([key,list])=>`<section class="subject-filed" data-${name}="${esc(key)}"><h3 class="subject-filed-heading">${esc(key)} · ${list.length}</h3>${list.map(rowHTML).join('')}</section>`).join('')}
// The kind is said once at the start of a run of same-kind cards; every card still carries its own kind for checks.
function taskKindLabel(x){return x.kind==='event'||x.agenda?.box==='wish'?'':x.agenda?.category==='homework'||x.kind==='study'?'作业':'要办的事'}
function taskKindHTML(x,previous){const label=taskKindLabel(x);return !label||previous&&taskKindLabel(previous)===label?'':`<p class="subject-item-kind" data-category="${label==='作业'?'homework':'todo'}">${label}</p>`}
// data-today marks the cards the subject heading counts as 今天, so the first layer stays checkable inside each subject.
function taskIsToday(x){return [x.agenda?.due_on,x.agenda?.scheduled_on,x.agenda?.complete_on].some(day=>exactTaskDay(day)===data.today)}
function subjectItemHTML(x,i,list){return `<div class="subject-item" data-subject-item="${esc(x.id)}" data-category="${x.agenda?.category==='homework'?'homework':'todo'}" data-kind="${esc(x.kind)}"${taskIsToday(x)?' data-today':''}>${taskKindHTML(x,list[i-1])}${agendaItemHTML(x)}</div>`}
function taskGroupsHTML(items,today=false,emptyText=''){
 const groups=taskSubjectGroups(items);
 if(!groups.length)return `<section class="card agenda-group task-list subject-group subject-empty"><p class="small muted">${emptyText||(today?'当前没有已整理的未完成事项。':'这里暂时没有事项。')}</p></section>`;
 return groups.map(([key,rows])=>{
  const confirmed=rows.filter(x=>x.kind!=='school'),pending=rows.filter(x=>x.kind==='school'),due=today?confirmed.filter(taskIsToday).length:0;
  return `<section class="card agenda-group task-list subject-group" id="${esc(taskSubjectID(key))}" data-subject="${esc(key)}" tabindex="-1"><div class="task-group-heading"><h2>${esc(key)} · ${confirmed.length}${due?`<span class="subject-today">今天 ${due}</span>`:''}${pending.length?` <a class="review-badge review-link" href="#school-review-${esc(pending[0].id)}">待核对 ${pending.length}</a>`:''}</h2></div>${key===subjectUnknown?`<p class="small muted">${rows.every(x=>x.agenda?.box==='wish')?'没有填写科目；编辑心愿时可以补充，未补充也照常保留。':'原消息没有说明科目；可在事项里补充，未补充也照常保留。'}</p>`:''}<div class="homework-child task-list" data-homework-child="${esc(currentChild()?.id)}">${[...confirmed,...pending].map(subjectItemHTML).join('')}</div></section>`;
 }).join('');
}
function taskInboxHTML(){
 if(!Array.isArray(data.today_calendar?.inbox))return `<h1>事务收集箱</h1><p role="alert" class="error">${esc(data.today_calendar?.source_error||'收集箱暂时无法读取，请刷新记录；不能据此判断没有待办。')}</p>`;
 const views=taskBoxes();if(!(taskView in views))taskView='Inbox';setTimeout(revealTaskLink);
 return `<header class="today-heading"><h1>${taskView==='Wish'?'心愿清单':taskView==='全部'?'所有作业与待办':'收集箱'}</h1><button class="primary" data-new-task="${taskView==='Wish'?'wish':'yes'}">${taskView==='Wish'?'＋ 记心愿':'＋ 记一件事'}</button></header>${filters()}${taskBoxesHTML()}<p class="small muted">${({'Inbox':'所有未完成事务，包含已安排和已逾期的事项。','Wish':'想做的事先留在这里，选定日期再转成计划。','计划':'已安排日期、尚未完成的事项。','已完成':'已确认完成的事项，可撤销完成。','已逾期':'截止日已过；未填截止日时按计划日判断。重复安排不计入。','已搁置':'不参加、无需处理、已取消等事项，保留原决定。','全部':'所有日期的作业与待办，包含未完成、已完成及已搁置；心愿单独标注。'})[taskView]}</p><div class="today-task-groups" id="task-groups">${taskGroupsHTML(views[taskView],false,taskView==='Wish'?'这里暂时没有心愿。':'')}</div>`;
}
function todayTaskOrder(a,b){
 const key=x=>{
  const due=exactTaskDay(x.agenda?.due_on),planned=exactTaskDay(x.agenda?.scheduled_on),published=exactTaskDay(x.agenda?.published_on);
  if(due===data.today||planned===data.today||exactTaskDay(x.agenda?.complete_on)===data.today)return [0,data.today];
  if(due&&due<data.today)return [1,due];
  if(due)return [2,due];
  if(planned&&planned<data.today)return [3,planned];
  return published?[4,x.agenda.published_at||published]:[5,''];
 };
 const [ar,ad]=key(a),[br,bd]=key(b);
 return ar-br||(ar===2?ad.localeCompare(bd):bd.localeCompare(ad));
}
// The server's one-child day (family_agenda.day_view), the same selection, order and subjects the Mac workbench reads; a
// snapshot without it (older service, or its projection failed) keeps this page's own reading below.
function todayViewItems(){const view=data.today_view?.[currentChild()?.id];if(!Array.isArray(view?.groups))return null;const byID=new Map(taskInboxItems().map(x=>[x.id,x]));const rows=view.groups.flatMap(g=>g.items||[]).map(r=>byID.get(r.id));return rows.every(Boolean)?rows:null}
// The Mac workbench opens the same original task here (#task=<id>, optionally &do=<intent>): the task is shown once; an intent
// opens that task's own existing flow — the print dialog on its original or its parent reference, the feedback/photo-check
// dialog, its original message — where every confirmation, basis check and duplicate guard still applies. Nothing is printed or saved.
let taskLinkPending='',taskLinkIntent='';
{const m=/^#task=([^&]{1,100})(?:&do=(print-original|print-reference|check|original|history))?$/.exec(location.hash);if(m){taskLinkPending=decodeURIComponent(m[1]);taskLinkIntent=m[2]||''}}
// The Mac workbench's 知识点与练习 opens one wrong question here (#wrong=<record id>&child=<child id>&do=topic): that record's own
// words, its original task (or none) and the existing topic-diagnosis panel for exactly that record and child; nothing is saved here.
let recordTopicPending=null;
{const m=/^#wrong=(\d{1,12})&child=([^&]{1,100})&do=topic$/.exec(location.hash);if(m)recordTopicPending={id:Number(m[1]),child:decodeURIComponent(m[2])}}

// Build 321：网页深链接 `?child_id=<id>&day=<YYYY-MM-DD>&task=<task_id>&checkup=1#checkup`（hash 与 query 都认，也兼容
// `#task=<id>&checkup=1`）：选中该事项所在 scope → 打开详情浮层 → 直接进「核对这份作业」第一步。找得到之前只读 /api/state
// 与 /api/day，没有任何写请求；找不到就回落今天页并在页顶给一行灰字提示，不白屏。
let groveDeep=null,groveDeepBusy=false;
{try{const q=new URLSearchParams(location.search),h=new URLSearchParams(String(location.hash||'').replace(/^#/,''));const get=k=>q.get(k)||h.get(k)||'';const task=get('task').trim(),checkup=get('checkup')==='1';if(task&&checkup)groveDeep={task,day:get('day').trim(),child:get('child_id').trim(),checkup:true,done:false,notice:''}}catch{}}
function groveDeepNoticeHTML(){return groveDeep&&groveDeep.notice?`<p class="note grove-deep-notice" role="status" data-grove-deep-notice>${esc(groveDeep.notice)}</p>`:''}
function groveDeepStripUrl(){try{const url=new URL(location.href);for(const k of ['task','checkup'])url.searchParams.delete(k);const hp=new URLSearchParams(String(url.hash||'').replace(/^#/,''));hp.delete('task');hp.delete('checkup');const hash=hp.toString();url.hash=hash?'#'+hash:'';history.replaceState(history.state,'',url.pathname+(url.search||'')+(url.hash||''))}catch{}}
function groveDeepMiss(){if(!groveDeep)return;groveDeep.done=true;groveDeep.notice='没找到这件作业';groveDeepStripUrl();if(page==='home')render()}
async function groveDeepRun(){
 if(!groveDeep||groveDeep.done)return;groveDeepBusy=true;
 try{
  if(groveDeep.child){const owner=data.children.find(c=>c.id===groveDeep.child);if(!owner){groveDeepBusy=false;return groveDeepMiss()}if(owner.name!==child){if(!selectChild(owner.id)){groveDeepBusy=false;return groveDeepMiss()}groveDeepBusy=false;return render()}}
  const day=groveDeep.day||data.today;
  if(groveDay!==day&&day!==data.today){groveDay=day;await groveLoadDay(day,true)}
  else if(groveDay!==day){groveDay=day}
  const view=groveView();
  let row=view?groveRows(view).find(r=>String(r.task_id||'')===groveDeep.task||String(r.id||'')===groveDeep.task):null,scope='open';
  if(!row&&view){const extra=[...(view.upcoming||[]).map(x=>x.item||x),...((view.undated||[]).flatMap(g=>g.items||[]))];row=extra.find(r=>String(r.task_id||'')===groveDeep.task||String(r.id||'')===groveDeep.task)||null;if(row)scope='upcoming'}
  if(!row){groveDeepBusy=false;return groveDeepMiss()}
  const phone=groveMode()!=='desktop',openCheckup=groveDeep.checkup&&typeof checkupEligible==='function'&&checkupEligible(row)&&typeof checkupOpen==='function';
  groveScope=scope;groveSelected=row.id;groveDetailOpen=!(phone&&openCheckup);render();
  if(groveDetailOpen&&typeof groveShowDetail==='function')groveShowDetail();
  if(openCheckup)checkupOpen(row.id);
  groveDeep.done=true;groveDeepStripUrl();
 }catch(e){console.error('grove deep link',e);groveDeepBusy=false;groveDeepMiss();return}
 finally{groveDeepBusy=false}
}
function groveDeepTick(){if(!groveDeep||groveDeep.done||groveDeepBusy||page!=='home'||!data)return;setTimeout(()=>{groveDeepRun()},30)}
// The original wrong record's later corrections and re-checks, each its own saved record; none is shown as none, never as corrected.
function recordTopicFollowups(r){const f=data.records.filter(x=>x.related_record_id===r.id&&['订正','复测','独立复测'].includes(x.followup_kind)).sort((a,b)=>String(a.day||'').localeCompare(String(b.day||''))||a.id-b.id);
 return `<section class="record-topic-original" data-record-topic-followups><h3>订正与复测</h3>${f.length?f.map(x=>`<p class="source" data-record-followup="${esc(x.id)}">${esc(x.day||'')} · ${esc(x.followup_kind)}：${esc(x.note||x.title||'')}</p>`).join(''):'<p class="small muted">还没有订正或复测记录。</p>'}</section>`}
function revealRecordTopic(){
 if(!recordTopicPending||!data)return;const {id,child}=recordTopicPending;recordTopicPending=null;history.replaceState(null,'',location.pathname+location.search);
 document.querySelector('dialog.record-topic')?.remove();
 const owner=data.children.find(c=>c.id===child),r=owner&&data.records.find(x=>x.id===id&&(x.child===owner.name||owner.aliases?.includes(x.child)));
 const task=r?.linked_task_id&&data.tasks.find(t=>t.id===r.linked_task_id&&t.child===r.child),close='<div class="actions"><button type="button" data-record-topic-close>关闭</button></div>';
 const d=document.createElement('dialog');d.className='record-topic';d.dataset.recordTopic=String(id);
 d.innerHTML=r?`<header class="record-topic-head"><p class="small muted">知识点与练习 · ${esc(owner.name)} · ${esc(r.subject||'科目待定')} · 记于 ${esc(r.day)}</p><h2>${esc(r.title)}</h2><p class="small">${task?'原作业：'+esc(task.title):'未关联原作业（单独记下的错题）'}</p></header><section class="record-topic-original"><h3>原题与作答</h3><p class="source">${esc(r.note||'原记录没有写题面和作答。')}</p></section>${recordTopicFollowups(r)}${window.FamilyTopicDiagnosis?FamilyTopicDiagnosis.slot(r,owner.id):'<p class="error">知识点面板没有加载；原错题和订正照常可用。</p>'}${close}`:`<p class="error">读不到这道原错题（可能已删除，或不属于所选孩子）；没有改动任何记录。</p>${close}`;
 document.body.appendChild(d);
 const unsaved=()=>!!window.FamilyTopicDiagnosis?.hasUnsaved?.()&&!confirm('还有没提交的作答，确定关闭？');
 d.querySelector('[data-record-topic-close]').addEventListener('click',()=>{if(!unsaved())d.close()});d.addEventListener('cancel',e=>{if(unsaved())e.preventDefault()});d.addEventListener('close',()=>d.remove());
 d.showModal();d.querySelector('[data-topic-open]')?.click();
}
function revealTaskLink(){
 if(!taskLinkPending||!data)return;const id=taskLinkPending;
 if(page==='home'&&groveView()){const row=groveRows(groveView()).find(r=>r.task_id===id||r.id===id);if(row&&groveSelected!==row.id){groveSelected=row.id;groveScope=groveScopeOf(groveView(),row.id);groveDetailOpen=true;return render()}}
 const target=[...document.querySelectorAll('[data-query-target]')].find(x=>x.dataset.queryTarget==='task:'+id)||[...document.querySelectorAll('[data-subject-item]')].find(x=>x.dataset.subjectItem===id);
 if(!target&&page==='home'){page='tasks';taskView='全部';return render()}
 const intent=taskLinkIntent;taskLinkPending='';taskLinkIntent='';history.replaceState(null,'',location.pathname+location.search);
 if(target){target.tabIndex=-1;target.classList.add('task-linked');target.scrollIntoView({block:'center'});target.focus({preventScroll:true})}
 const scope=page==='home'&&document.getElementById('groveDetail')||target?.closest('article')||document;
 if(intent==='print-original'||intent==='print-reference')openHomeworkPrint(id,intent==='print-reference'?'reference':'original');
 else if(intent==='check'||intent==='history')scope.querySelector('[data-task="'+CSS.escape(id)+'"]')?.click();
 else if(intent==='original')scope.querySelector('.grove-originals button,.grove-originals a')?.click();
}

// The home (今天): one child's day from the server projection (family_agenda.day_view, data.today_view), the same rows the Mac
// workbench reads. A compact subject-first list; the selected row's own detail beside it (>=900px) or in its place on a phone,
// where the browser's back returns to the list. Rows keep their original ids, task state and controllers; nothing is saved here.
// The day list shows one of its three parts at a time (待办 / 日期未定 / 已办), switched directly like the Mac app's.
let groveScope='open';
function groveScopeOf(view,id){return (view?.undated||[]).some(g=>g.items.some(r=>r.id===id))?'undated':(view?.closed||[]).some(g=>(g.items||[]).some(r=>r.id===id))?'closed':'open'}
let groveSelected='',groveDetailOpen=false,groveStamp=null,groveDay='',groveTab=(()=>{try{const t=new URLSearchParams(location.search).get('tab')||'';return ['calendar','wrong','learning'].includes(t)?t:'calendar'}catch{return 'calendar'}})(),groveCancelledOpen=false,groveArchivedOpen=false,groveLearningFocus=null,groveFocusChild='',groveOpenWant=null,groveOpenNote=null;const groveMaterials=new Map(),groveDays=new Map();
const groveWhen={later:'以后安排',overdue:'已过期限',earlier:'之前安排',unknown:'日期未写明',passed:'已过'};
// Today is data.today_view; another day of the week strip is the same server projection read once by GET /api/day (one
// request gives that day's list, lessons/plans and the week's counts). A new data load clears the cache, so a save is re-read.
function groveToday(){const v=data?.today_view?.[currentChild()?.id];return Array.isArray(v?.groups)?v:null}
function groveView(){const today=groveToday();if(!today||!groveDay||groveDay===data.today)return today;const v=groveDays.get(currentChild()?.id+'/'+groveDay);return Array.isArray(v?.groups)?v:null}
async function groveLoadDay(day,force=false){
 const id=currentChild()?.id,key=id+'/'+day;if(!id||!day||day===data.today||!force&&groveDays.has(key))return;groveDays.set(key,{loading:true});
 try{const r=await apiFetch('/api/day?child_id='+encodeURIComponent(id)+'&day='+encodeURIComponent(day),{signal:AbortSignal.timeout(20000)}),out=await r.json();
  if(!r.ok)throw Error(out.error||'这一天暂时读不到');if(!Array.isArray(out.groups)||out.child_id!==id||out.day!==day)throw Error('这一天的清单格式无法核对');groveDays.set(key,out)}
 catch(e){groveDays.set(key,{error:(e.name==='TimeoutError'?'读取超时':e.message||'这一天暂时读不到')+'；记录未更改，可以重试。'})}
 if(page==='home')render();
}
function groveClock(p){return p.start_time?(p.end_time?p.start_time+'–'+p.end_time:p.start_time):'时间未写明'}
function groveShort(d){return +d.slice(5,7)+'月'+(+d.slice(8))+'日'}
function groveTabsHTML(v){const n=(v?.wrong||[]).reduce((a,g)=>a+(g.items||[]).length,0);
 return `<nav class="grove-tabs" aria-label="日历、错题本与学习进展">${[['calendar','日历'],['wrong','错题本'+(n?' '+n:'')],['learning','学习进展']].map(([k,l])=>`<button type="button" data-grove-tab="${k}" aria-pressed="${groveTab===k}">${l}</button>`).join('')}</nav>`}
function groveWeekHTML(v,day){
 const start=calendarMonday(day),days=[...Array(7)].map((_,i)=>calendarAdd(start,i)),known=new Map((v?.week||[]).map(w=>[w.day,w]));
 return `<div class="grove-week" role="group" aria-label="本周日历"><div class="grove-week-head"><strong data-grove-week-title>${esc(groveShort(days[0]))} – ${esc(groveShort(days[6]))}</strong><span><button type="button" data-grove-week="-7" aria-label="前一周">‹</button><button type="button" data-grove-week="7" aria-label="后一周">›</button></span></div><div class="grove-week-days">`
  +days.map((d,i)=>{const w=known.get(d),on=d===day,today=d===data.today,words=(w?.today?`，当天要做${w.today}项`:'')+(w?.schedule?'，有课表或日程':'');
   return `<button type="button" class="grove-day${on?' is-on':''}${today?' is-today':''}" data-grove-day="${d}" aria-pressed="${on}" aria-label="${esc(groveShort(d)+' 周'+'一二三四五六日'[i]+words)}"><span>${today?'今天':'周'+'一二三四五六日'[i]}</span><strong>${+d.slice(8)}</strong><em>${w?.today?w.today+'项':''}${w?.schedule?'<i aria-hidden="true"></i>':''}</em></button>`}).join('')+'</div></div>';
}
function groveScheduleHTML(v){
 if(v.schedule_error)return `<section class="grove-plans today-plans" id="today-courses" data-schedule="error"><h2 class="grove-tag">课表与日程</h2><p class="error" role="status">${esc(v.schedule_error)}</p></section>`;
 const s=v.schedule;if(s===undefined)return '<section class="grove-plans today-plans" id="today-courses" data-schedule="absent"><p class="small muted">这一版后台没有提供课表与日程。</p><button data-page="calendar">查看日历</button></section>';
 if(!s||!s.lessons.length&&!s.plans.length)return `<p class="small muted grove-plans-none" id="today-courses" data-schedule="none">这天没有已存的课表或日程。<button type="button" data-page="calendar">日历 / 导入课表</button></p>`;
 const n=s.lessons.reduce((a,t)=>a+t.sessions.length,0)+s.plans.length;
 return `<section class="grove-plans today-plans" id="today-courses" data-schedule="ready"><h2 class="grove-tag">课表与日程<span>${n} 项</span></h2>`
  +s.lessons.map(t=>`<div class="grove-lessons" data-lessons="${esc(t.id)}"><p class="grove-lessons-title">${esc(t.title)}</p><ol>${t.sessions.map(x=>`<li><span>${esc(x.slot)}</span>${esc(x.title)}</li>`).join('')}</ol></div>`).join('')
  +s.plans.map(p=>{const meta=[p.location,p.status==='tentative'?'待确认':'',p.repeat?'重复安排':'',p.shared?'几个孩子共同':'',p.source?'学校来源':''].filter(Boolean).join(' · ');
   return `<div class="grove-plan" data-plan="${esc(p.id)}"><span class="grove-clock${p.start_time?'':' is-unknown'}">${esc(groveClock(p))}</span><div><strong>${esc(p.title)}</strong>${meta?`<span class="grove-meta">${esc(meta)}</span>`:''}${p.unmerged?`<span class="grove-unclear">${esc(p.unmerged)}</span>`:''}</div></div>`}).join('')
  +(s.cancelled?`<p class="small muted">另有 ${s.cancelled} 项安排已取消，未列出。</p>`:'')+'</section>';
}
// 学习进展的科目、记录日筛选与错题本的科目、日期、状态筛选都只属于当时显示的那个孩子：换了孩子就从“全部”开始，另一个孩子选过的值
// （哪怕新孩子也有同名的科目、日期或状态）不带过来。两份筛选各自独立，字段同名也互不影响。
let groveWrongFilter={child:'',subject:'',day:'',state:''};
function groveWrongFilterNow(){const id=currentChild()?.id||'';if(groveWrongFilter.child!==id)groveWrongFilter={child:id,subject:'',day:'',state:''};return groveWrongFilter}
let groveLearningFilter={child:'',subject:'',day:''};
let groveLearningGroup='subject';
let grovePendingEntryFocus='';
let groveAssistant={input:'',busy:false,confirming:false,reply:null,confirmedMsg:'',error:''};
const groveScheduledDays=new Map();
function groveScheduledDayOf(recordId){const cid=currentChild()?.id||'';return cid&&recordId?groveScheduledDays.get(cid+':'+recordId)||'':''}
function groveLearningFilterNow(){const id=currentChild()?.id||'';if(groveLearningFilter.child!==id)groveLearningFilter={child:id,subject:'',day:''};return groveLearningFilter}
function groveDueReviewsHTML(v){
 const reviews=Array.isArray(v?.due_reviews)?v.due_reviews:[];
 const diagDue=groveTab==='wrong'&&Array.isArray(v?.learning?.diagnosis_due)?v.learning.diagnosis_due:[];
 if(!reviews.length&&!diagDue.length)return '';
 const cards=reviews.map(r=>{
  const rev=r.review||{},ok=rev.basis_state==='current',tag=r.overdue?`逾期 ${r.days_overdue} 天`:'今天复习';
  const meta=[rev.subject,r.start_time?groveClock(r):'',r.day!==data.today?'原定 '+r.day:''].filter(Boolean).join(' · ');
  return `<article class="grove-due-item" data-due-review="${esc(r.id)}" data-due-record="${esc(rev.record_id||'')}">`
   +`<div class="grove-due-main"><div class="grove-due-head"><span class="grove-chip${r.overdue?' is-coral':' is-leaf'}">${esc(tag)}</span><strong>${esc(r.title)}</strong></div>`
   +(meta?`<p class="grove-meta">${esc(meta)}</p>`:'')
   +(ok?'':'<p class="small muted">原错题后来已更正或不可读，请先核对原题再重排。</p>')
   +`</div><div class="grove-due-actions">`
   +(rev.record_id?`<button type="button" data-followup="${esc(rev.record_id)}" data-followup-kind="复测">记复测</button>`:'')
   +(ok&&rev.record_id?`<button type="button" data-wrong-remediate="${esc(rev.record_id)}">短引导重做</button>`:'')
   +(ok?`<button type="button" data-review-defer="${esc(r.id)}">改到明天</button><button type="button" data-review-complete="${esc(r.id)}">完成复习</button>`:'')
   +`</div></article>`;
 }).join('');
 const diagCards=diagDue.map(d=>`<article class="grove-due-item is-diag" data-diagnosis-due="${esc(d.subject)}"><div class="grove-due-main"><div class="grove-due-head"><span class="grove-chip is-coral">7天复测到期</span><strong>${esc(d.subject)} · ${esc(d.name)}</strong></div>`
  +(d.error_type||d.suggestion?`<p class="grove-meta">${esc([d.error_type,d.suggestion].filter(Boolean).join(' · '))}</p>`:'')
  +`</div><div class="grove-due-actions">${d.record_id?`<button type="button" data-followup="${esc(d.record_id)}" data-followup-kind="复测">记复测</button><button type="button" data-wrong-remediate="${esc(d.record_id)}">短引导重做</button>`:''}</div></article>`).join('');
 const total=reviews.length+diagDue.length;
 return `<section class="grove-due-reviews" data-grove-due-reviews aria-label="到期家庭复习与复测"><h2 class="grove-tag">到期复习与复测<span>${total} 项</span></h2><div class="grove-due-list">${cards}${diagCards}</div></section>`;
}
function grovePriorityFocusHTML(v){
 const list=Array.isArray(v?.learning?.priority_focus)?v.learning.priority_focus:[];
 if(!list.length)return '';
 const rows=list.map(item=>{
  const tagBits=(item.tags||[]).map(t=>`<span class="grove-chip is-soft">${esc(t)}</span>`).join('');
  const doneDay=groveScheduledDayOf(item.record_id);
  const sched=item.basis?`<button type="button" class="${doneDay?'is-scheduled':''}" data-wrong-schedule="${esc(item.record_id)}" data-schedule-days="${esc(item.recommended_days||3)}" data-wrong-basis="${esc(item.basis)}" data-wrong-task-id="${esc(item.task_id||'')}" data-wrong-title="${esc(item.title||'')}">${doneDay?`已排期 ${esc(doneDay.slice(5))}`:`按建议 +${esc(item.recommended_days||3)}天`}</button>`:'';
  return `<article class="grove-due-item is-priority" data-priority-record="${esc(item.record_id)}"><div class="grove-due-main"><div class="grove-due-head"><span class="grove-chip${item.due_now||item.state==='待订正'?' is-coral':' is-leaf'}">${esc(item.stage_label||'建议巩固')}</span><strong>${esc(item.subject)} · ${esc(item.title)}</strong>${tagBits}</div>`
   +(item.reason?`<p class="grove-meta">${esc(item.reason)}</p>`:'')
   +`</div><div class="grove-due-actions"><button type="button" data-followup="${esc(item.record_id)}" data-followup-kind="${item.state==='待订正'?'订正':'复测'}">${item.state==='待订正'?'记订正':'记复测'}</button><button type="button" data-wrong-remediate="${esc(item.record_id)}">短引导重做</button>${sched}</div></article>`;
 }).join('');
 return `<section class="grove-priority-focus" data-grove-priority-focus aria-label="优先巩固清单"><h2 class="grove-tag">优先巩固（按遗忘曲线）<span>${list.length} 题</span></h2><div class="grove-due-list">${rows}</div></section>`;
}
function groveWrongTagsAndPlanHTML(w){
 const chips=[];
 for(const t of w.tags||[])chips.push(`<span class="grove-chip is-soft" data-wrong-tag>${esc(t.name)}</span>`);
 const p=w.review_plan;
 if(p?.stage_label)chips.push(`<span class="grove-chip${p.due_now?' is-coral':' is-soft'}" data-review-plan title="${esc(p.reason||'')}">${esc(p.stage_label)}</span>`);
 return chips.length?`<p class="grove-chips grove-wrong-clues">${chips.join('')}</p>`:'';
}
function groveWrongLoopActionsHTML(w){
 const cid=currentChild()?.id;
 if(!cid||!GROVE_TOPIC_STATES.includes(w.state||''))return '';
 const id=w.id??w.record_id;if(!id)return '';
 const p=w.review_plan,recDays=p?.recommended_days,doneDay=groveScheduledDayOf(id);
 let sched='';
 if(w.basis){
  const common=`data-wrong-schedule="${esc(id)}" data-wrong-basis="${esc(w.basis)}" data-wrong-task-id="${esc(w.task_id||'')}" data-wrong-title="${esc(w.title||'')}"`;
  if(doneDay){
   sched=`<button type="button" class="is-scheduled" ${common} data-schedule-days="${esc(recDays||7)}" title="已安排到 ${esc(doneDay)}，再点可另排一天">已排期 ${esc(doneDay.slice(5))}</button>`;
  }else if(recDays){
   const altDays=recDays===7?3:7;
   sched=`<button type="button" ${common} data-schedule-days="${esc(recDays)}" title="${esc(p.reason||'')}">建议 +${esc(recDays)}天复测</button><button type="button" ${common} data-schedule-days="${altDays}">+${altDays}天</button>`;
  }else{
   sched=`<button type="button" ${common} data-schedule-days="3">+3天复习</button><button type="button" ${common} data-schedule-days="7">+7天复测</button>`;
  }
 }
 return `<button type="button" data-wrong-remediate="${esc(id)}">短引导重做</button>${sched}`;
}
function groveSubjectDiagnosisHTML(s,diag,tagSummary){
 const hasWrong=(s.evidence||[]).length>0;
 const tags=Array.isArray(tagSummary)?tagSummary:[];
 if(!diag&&!hasWrong&&!tags.length)return '';
 const tagBlock=tags.length?`<div class="grove-tag-summary" data-subject-tags="${esc(s.subject)}"><span class="small muted">高频薄弱线索：</span>${tags.map(t=>`<span class="grove-tag-pill${t.due_count?' is-due':''}">${esc(t.name)} · ${t.count}题${t.due_count?`（${t.due_count}待巩固）`:''}</span>`).join('')}</div>`:'';
 const body=diag?`<div class="grove-diag-head"><strong>本学科错因线索</strong><span class="small muted">更新于 ${esc(diag.created||'')}${diag.evidence_changed?' · 有新错题或复测，建议重新汇总':''}</span></div>`
  +(diag.summary?`<p class="small">${esc(diag.summary)}</p>`:'')
  +((diag.components||[]).length?`<ul class="grove-diag-list">${diag.components.map(k=>`<li class="grove-diag-item"><div><strong>${esc(k.name)}</strong>${k.error_type?` <span class="grove-chip is-soft">${esc(k.error_type)}</span>`:''}${k.due?' <span class="grove-chip is-coral">复测到期</span>':k.review_on?` <span class="small muted">建议 ${esc(k.review_on)} 复测</span>`:''}${k.suggestion?`<p class="small muted">${esc(k.suggestion)}</p>`:''}</div>${k.record_id?`<div class="grove-diag-actions"><button type="button" data-followup="${esc(k.record_id)}" data-followup-kind="复测">记复测</button><button type="button" data-wrong-remediate="${esc(k.record_id)}">短引导重做</button></div>`:''}</li>`).join('')}</ul>`:'')
  :`<p class="small muted">基于已核对的 ${s.evidence.length} 道错题汇总本学科薄弱点与 7 天复测建议（不替代家长判断）。</p>`;
 return `<div class="grove-card grove-subject-diag" data-subject-diagnosis="${esc(s.subject)}">${tagBlock}${body}<div class="grove-actions"><button type="button" data-grove-diagnose="${esc(s.subject)}">${diag?'重新汇总错因':'汇总本学科错因与复测建议'}</button></div></div>`;
}
// 主卡只显示家长内容（题面、原答、订正、备注、核定）；来源与系统标注不铺在卡片上，待核时给出原因。原文与历史仍可在更正里回看。
const GROVE_SYSTEM_LINE=/^(家长人工选图记录|家长人工记录|家长从原作业直接记录|家长对照原作答记录|由照片标注生成|判断来源：|原图：|识别已更正（家长）|待核（未判定)/;
function groveWrongLines(w){const lines=String(w.note||'').split('\n'),body=lines.filter(l=>l.trim()&&!GROVE_SYSTEM_LINE.test(l)).join('\n'),pending=lines.find(l=>l.startsWith('待核（未判定，不计答错或掌握）：'));
 return (body?`<p class="grove-lines">${esc(body)}${w.note_truncated?'…':''}</p>`:'')+(w.state==='待核'&&pending?`<p class="grove-lines" data-wrong-pending>待核：${esc(pending.slice('待核（未判定，不计答错或掌握）：'.length))}（核对前不算答错）</p>`:'')}
document.addEventListener('change',e=>{
 // 只改当时显示的那个孩子的筛选；显示的已不是当前孩子（如录入区刚换了孩子、页面还没重绘）时只按当前孩子重绘，所选值不带过去。
 const f=e.target.closest('[data-grove-wrong-filter]');if(f){if(groveWrongFilter.child===(currentChild()?.id||''))groveWrongFilter[f.dataset.groveWrongFilter]=f.value;render();return}
 const l=e.target.closest('[data-grove-learning-filter]');if(l){if(groveLearningFilter.child===(currentChild()?.id||''))groveLearningFilter[l.dataset.groveLearningFilter]=l.value;render()}});
function groveWrongHTML(v){
 const f=groveWrongFilterNow(),all=v.wrong||[];if(!all.length)return '<p class="grove-empty-list" data-wrong-empty>还没有记下的错题。</p>';
 // 同一列表按科目、记录日（day）与服务端同一规则得出的状态筛选；每条原记录只显示一次。选项只取当前孩子这次读到的错题，选项值就是原值
 // （不经选项文字的空白合并，只差空白的科目各筛各的）；不在选项里的旧值不再生效，下拉显示的就是实际在用的筛选。
 const items=all.flatMap(g=>g.items),subjects=all.map(g=>g.subject),days=[...new Set(items.map(w=>w.day).filter(Boolean))].sort().reverse(),states=[...new Set(items.map(w=>w.state||'待订正'))];
 if(!subjects.includes(f.subject))f.subject='';if(!days.includes(f.day))f.day='';if(!states.includes(f.state))f.state='';
 const opt=(k,list,label)=>`<select data-grove-wrong-filter="${k}" aria-label="${label}"><option value="">${'全部'+label}</option>${list.map(x=>`<option value="${esc(x)}"${x===f[k]?' selected':''}>${esc(x)}</option>`).join('')}</select>`;
 const bar=`<div class="grove-filter-row" data-grove-wrong-filters>${opt('subject',subjects,'科目')}${opt('day',days,'日期')}${opt('state',states,'状态')}</div>`;
 const groups=all.filter(g=>!f.subject||g.subject===f.subject).map(g=>({...g,items:g.items.filter(w=>(!f.day||w.day===f.day)&&(!f.state||(w.state||'待订正')===f.state))})).filter(g=>g.items.length);
 if(!groups.length)return bar+'<p class="grove-empty-list" data-wrong-filter-empty>没有符合筛选的错题。</p>';
 return bar+groveDueReviewsHTML(v)+grovePriorityFocusHTML(v)+groups.map(g=>`<section class="grove-subject" data-wrong-subject="${esc(g.subject)}"><h2 class="grove-tag">${esc(g.subject)}<span>${g.items.length} 道</span></h2><div class="grove-rows">${g.items.map(w=>
  `<article class="grove-row grove-wrong" data-wrong-record="${esc(w.id)}" data-wrong-state="${esc(w.state||'')}"><div class="grove-wrong-body"><p class="grove-title">${esc(w.state==='待核'?w.title:String(w.title||'').replace(/^【待核】/,''))}</p>${groveWrongTagsAndPlanHTML(w)}${groveWrongLines(w)}<p class="grove-meta">${esc([w.day,w.task_title?'原作业：'+w.task_title:'未关联原作业'].filter(Boolean).join(' · '))}</p></div>`
  +`<div class="grove-wrong-side"><span class="grove-chip${w.state==='待订正'?' is-coral':' is-leaf'}">${esc(w.state||'待订正')}</span><button type="button" data-grove-recognize="${esc(w.id)}">改识别 / 核对</button><div data-grove-fix-host></div>${w.task_id?`<button type="button" data-task="${esc(w.task_id)}" data-grove-wrong-task="${esc(w.id)}">回原作业</button><button type="button" data-followup="${esc(w.id)}" data-followup-kind="订正" data-grove-wrong-correct="${esc(w.id)}">记订正 / 复测</button>`:`<button type="button" data-record="${esc(w.id)}" data-grove-wrong-record-open="${esc(w.id)}">查看 / 更正原记录</button><button type="button" data-followup="${esc(w.id)}" data-followup-kind="订正" data-grove-wrong-correct="${esc(w.id)}">记订正 / 复测</button>${groveWrongTopicHTML(v,w)}`}${groveWrongLoopActionsHTML(w)}</div></article>`).join('')}</div></section>`).join('');
}
// 知识点与练习：与原生 practiceGap、服务端 wrong_record 同一口径，只给当前孩子自己的单独数学错题——后台提供了学习进展且固定知识包已装、
// 科目写明数学、服务端按正文标注得出的状态当前仍算错题（待核含刚改过识别的、家长核定“不算错”、没有状态的都不给）。
// 打开的是日历家庭复习与原生同一个原错题面板（data-review-open → revealRecordTopic）；这里不读不写。
const GROVE_TOPIC_STATES=['待订正','已订正','已复测'];
function groveWrongTopicHTML(v,w){const cid=currentChild()?.id;
 return cid&&!w.task_id&&v.learning?.pack?.installed===true&&String(w.subject||'').includes('数学')&&GROVE_TOPIC_STATES.includes(w.state)?`<button type="button" data-review-open="${esc(w.id)}" data-review-child="${esc(cid)}" data-grove-wrong-topic="${esc(w.id)}">知识点与练习</button>`:''}
function groveLearningHTML(v){
 const l=v.learning,cid=currentChild()?.id||'';
 // 只看这份作业（原作业“核对与进展”→看学习进展）：只对点它时的那个孩子生效，换了孩子不带过去；只列这份作业自己的原错题——
 // 普通进展和课程记录都不挂在哪份作业上，不列。这时不显示科目/记录日筛选，点“全部”回到完整列表。
 const focus=groveLearningFocus&&groveLearningFocus.child_id===cid?groveLearningFocus:null;
 let bar=focus?`<div class="grove-learning-focus" data-learning-focus-bar><span>只看：<strong>${esc(focus.task_title||'这份作业')}</strong></span><button type="button" data-learning-focus-clear>全部</button></div>`:'';
 if(!l)return bar+'<p class="small muted">这一版后台还没有提供学习进展；原错题仍在错题本。</p>';
 const pack=l.pack?.installed?'':'<p class="small muted" data-learning-pack="missing">数学知识包未安装或版本不符：原错题、订正和清单照常可用，暂不能做知识点诊断。</p>';
 let subjects=l.subjects;
 if(focus){
  subjects=subjects.map(s=>({...s,evidence:(s.evidence||[]).filter(e=>String(e.task_id||'')===String(focus.task_id)),progress:[],course:[]})).filter(s=>s.evidence.length);
  if(!subjects.length)return bar+pack+'<p class="grove-empty-list" data-learning-focus-empty>这份作业还没有核对记录。</p>';
 }else if(subjects.length){
  // 科目、记录日：与错题本同一行简洁下拉，两项可同时选，各自首项“全部…”单独清除。记录日只认原记录已存的 day（卡片上写的那天），
  // 不是修改时间、照片日期或上方日历选的日子；选项只取当前孩子这次读到的原错题、进展和课程记录，三类同一规则；不在选项里的旧值不再生效。
  const f=groveLearningFilterNow(),entries=subjects.flatMap(s=>[...(s.evidence||[]),...(s.progress||[]),...(s.course||[])]);
  const names=subjects.map(s=>s.subject),days=[...new Set(entries.map(e=>e.day).filter(Boolean))].sort().reverse();
  if(!names.includes(f.subject))f.subject='';if(!days.includes(f.day))f.day='';
  const opt=(k,list,label,all)=>`<select data-grove-learning-filter="${k}" aria-label="${label}"><option value="">${all}</option>${list.map(x=>`<option value="${esc(x)}"${x===f[k]?' selected':''}>${esc(x)}</option>`).join('')}</select>`;
  const hasTasks=entries.some(e=>e.task_id);
  const groupToggle=hasTasks?`<button type="button" class="grove-quiet grove-group-toggle" data-grove-learning-group-toggle aria-pressed="${groveLearningGroup==='task'}">${groveLearningGroup==='task'?'按科目看':'按原作业看'}</button>`:'';
  bar=`<div class="grove-filter-row" data-grove-learning-filters>${opt('subject',names,'科目','全部科目')}${opt('day',days,'记录日','全部日期')}${groupToggle}</div>`;
  const keep=e=>!f.day||e.day===f.day;
  subjects=subjects.filter(s=>!f.subject||s.subject===f.subject).map(s=>({...s,evidence:(s.evidence||[]).filter(keep),progress:(s.progress||[]).filter(keep),course:(s.course||[]).filter(keep)}))
   .filter(s=>s.evidence.length||s.progress.length||s.course.length);
  if(!subjects.length)return bar+pack+'<p class="grove-empty-list" data-learning-filter-empty>没有符合筛选的学习记录；换一个科目或日期。</p>';
 }
 if(!subjects.length)return bar+pack+'<p class="grove-empty-list" data-learning-empty>还没有可核对的学习记录。记下错题或课程记录后，这里按科目列出原记录与知识点线索。</p>';
 const renderEvidenceCard=e=>`<article class="grove-card grove-learning" data-learning-record="${esc(e.record_id)}"><div class="grove-learning-head"><strong>${esc(e.title)}</strong><span class="grove-chip${e.state==='待订正'?' is-coral':' is-leaf'}">${esc(e.state||'')}</span></div>`
  +(e.topics?.length?`<p class="grove-chips">${e.topics.map(t=>{const linked=t.state==='linked',current=t.basis==='current';return `<span class="grove-chip${current&&!linked?' is-leaf':current?'':' is-soft'}" data-topic-basis="${esc(t.basis)}" data-topic-state="${linked?'linked':'diagnosed'}">${linked?(current?'已关联 ':'历史关联 '):current?'知识点 ':'历史 '}${esc(t.name)}${linked&&current?' · 待诊断':''}</span>`}).join('')}</p>`:'')
  +groveWrongTagsAndPlanHTML(e)
  +`<dl class="grove-evidence">${(e.lines||[]).map(([k,x])=>`<div><dt>${esc(k)}</dt><dd>${esc(x)}</dd></div>`).join('')}</dl>`
  +(e.task_title?`<p class="small muted">原作业：${esc(e.task_title)}</p>`:'')+(e.next?`<p class="grove-next">下一步：${esc(e.next)}</p>`:'')
  +`<div class="grove-actions">${e.task_id?`<button type="button" data-task="${esc(e.task_id)}" data-learning-task="${esc(e.record_id)}">回原作业</button>`:''}<button type="button" data-followup="${esc(e.record_id)}" data-followup-kind="复测">记订正 / 复测</button>${groveWrongLoopActionsHTML(e)}<button type="button" data-grove-tab="wrong">看原错题</button></div></article>`;
 if(!focus&&groveLearningGroup==='task'){
  const buckets=new Map();
  for(const s of subjects){
   for(const e of s.evidence||[]){
    const key=e.task_id||'__standalone__',title=e.task_id?(e.task_title||'原作业'):'单独记下的错题';
    if(!buckets.has(key))buckets.set(key,{key,title,task_id:e.task_id||'',subject:s.subject,items:[]});
    buckets.get(key).items.push(e);
   }
  }
  const taskSections=[...buckets.values()].map(b=>{
   const todo=b.items.filter(x=>x.state==='待订正').length;
   return `<section class="grove-subject" data-learning-task-group="${esc(b.key)}"><h2 class="grove-tag">${esc(b.title)}<span>${b.items.length} 道错题${todo?` · 待订正 ${todo}`:''}</span></h2>${b.items.map(renderEvidenceCard).join('')}</section>`;
  }).join('');
  return bar+pack+(taskSections||'<p class="grove-empty-list">当前筛选下没有可按原作业聚合的错题。</p>');
 }
 // 同一科目里家长记下的普通进展在先，原错题（连同知识点线索）随后，课程记录最后；各组内仍按服务端原顺序、原状态与上面的筛选。
 return bar+pack+subjects.map(s=>`<section class="grove-subject" data-learning-subject="${esc(s.subject)}"><h2 class="grove-tag">${esc(s.subject)}${s.evidence.length?`<span>${s.evidence.length} 道原错题</span>`:''}</h2>`
  +(s.progress||[]).map(p=>{const text=p.full_note||p.note||'';return `<article class="grove-card grove-learning" data-progress-record="${esc(p.record_id)}"><div class="grove-learning-head"><strong>${esc(p.title)}</strong><span class="grove-chip is-soft">进展 · ${esc(p.day)}</span></div>${text&&text!==p.title?`<p class="grove-progress-note">${esc(text)}</p>`:''}${(p.attachments||[]).length?`<div class="grove-originals" data-progress-originals="${esc(p.record_id)}">${typeof recordUploads==='function'?recordUploads({attachments:p.attachments}):''}</div>`:''}</article>`}).join('')
  +s.evidence.map(renderEvidenceCard).join('')
  +(s.course.length?`<div class="grove-card grove-course"><p class="grove-course-title">课程记录（安排与进度，不是孩子表现）</p>${s.course.map(c=>`<div data-course-record="${esc(c.record_id)}"><strong>${esc(c.title)}</strong>${c.note?`<p>${esc(c.note)}</p>`:''}<p class="small muted">${esc(c.day)} · 出处：${esc(c.source||'未写明')}</p></div>`).join('')}</div>`:'')
  +groveSubjectDiagnosisHTML(s,l.subject_diagnoses?.[s.subject],l.tag_summary?.[s.subject])+'</section>').join('');
}
// 学习进展“记一笔”到列表后的原录入表单，光标放进它的第一项（错题或进展，按表单当前所选）；“回列表”回到列表开头。
// 只滚动和移光标（尊重系统“减少动态效果”）：不重绘，不改已填内容、所选文件、草稿类型、孩子或筛选；
// 原表单正在保存或转写时输入框暂不可用，光标停在表单区本身。
function groveSpeakWord(word,slow){
 try{
  if(!window.speechSynthesis||!word){toast('当前浏览器暂不支持语音朗读，可按音节带孩子拼读');return}
  window.speechSynthesis.cancel();
  const u=new SpeechSynthesisUtterance(String(word));u.lang='en-US';u.rate=slow?0.72:0.95;
  window.speechSynthesis.speak(u);
 }catch{toast('当前浏览器暂不支持语音朗读')}
}
function groveAssistantCardHTML(res){
 if(!res)return '';
 const c=res.card||{},act=res.confirm_action;
 let body='';
 if(c.kind==='english_words'&&(c.words||[]).length){
  body=`<div class="grove-asst-words">${c.words.map(w=>`<article class="grove-asst-word"><div class="grove-asst-word-top"><strong>${esc(w.word)}</strong>${w.meaning?`<span class="small muted">${esc(w.meaning)}</span>`:''}<span class="grove-asst-syl">${esc(w.syllables)}</span><div class="grove-asst-tts"><button type="button" data-speak-word="${esc(w.word)}">🔊 读一遍</button><button type="button" data-speak-word="${esc(w.word)}" data-speak-slow="1">🐢 慢速读</button></div></div><p class="grove-asst-line">💡 ${esc(w.memory_tip)}</p><p class="grove-asst-sent">例句：${esc(w.sentence)}</p></article>`).join('')}</div>`
   +(c.schedule_hint?`<p class="small muted">${esc(c.schedule_hint)}</p>`:'');
 }else if(c.kind==='math_concept'){
  body=`<div class="grove-asst-math"><p class="grove-asst-line"><strong>先退回前置概念：</strong>${esc(c.prereq_name)}</p><p class="grove-asst-line"><strong>为什么容易卡住：</strong>${esc(c.prereq_why)}</p><p class="grove-asst-analogy">🌱 <strong>生活例子：</strong>${esc(c.life_analogy)}</p><p class="grove-asst-line"><strong>热身超小步：</strong>${esc(c.micro_step)}</p><p class="small muted">${esc(c.check_prompt)}</p></div>`;
 }else if(c.kind==='draft_wrong'){
  body=`<div class="grove-asst-draft"><span class="grove-chip is-coral">${esc(c.subject)}</span><strong>${esc(c.title)}</strong>${(c.tags||[]).map(t=>`<span class="grove-tag-pill">${esc(t)}</span>`).join('')}<p class="small muted">${esc(c.fsrs_hint||'')}</p></div>`;
 }else if(c.kind==='draft_progress'){
  body=`<div class="grove-asst-draft"><span class="grove-chip is-leaf">${esc(c.subject)} · ${esc(c.category)}</span><strong>${esc(c.title)}</strong>${c.praise_script?`<p class="grove-mot-script">💬 可这样夸孩子：${esc(c.praise_script)}</p>`:''}</div>`;
 }else if(c.kind==='lighten_plan'){
  body=`<div class="grove-asst-draft"><p class="grove-mot-script">💬 可以先这样对孩子说：${esc(c.say_to_child||'')}</p><p class="small muted">当前到期家庭复习 ${esc(c.due_review_count||0)} 项</p></div>`;
 }else if(c.kind==='quick_hints'&&(c.examples||[]).length){
  body=`<div class="grove-asst-chips">${c.examples.map(ex=>`<button type="button" class="grove-asst-chip" data-assistant-preset="${esc(ex)}">${esc(ex)}</button>`).join('')}</div>`;
 }
 const confirmBtn=act&&!groveAssistant.confirmedMsg?`<div class="grove-asst-actions"><button type="button" class="primary" data-assistant-confirm ${groveAssistant.confirming?'disabled':''}>${groveAssistant.confirming?'正在保存…':esc(act.label)}</button><button type="button" class="grove-quiet" data-assistant-clear>先不用</button></div>`:'';
 return `<div class="grove-asst-reply" data-assistant-reply><div class="grove-asst-reply-head"><p>${esc(res.reply||'')}</p><button type="button" class="grove-quiet" data-assistant-clear aria-label="收起助手回复">收起</button></div>${body}${confirmBtn}${groveAssistant.confirmedMsg?`<p class="grove-asst-ok" role="status">✓ ${esc(groveAssistant.confirmedMsg)}</p>`:''}</div>`;
}
function groveAssistantHTML(){
 const st=groveAssistant;
 const starters=[
  ['记错题','数学 42-15 算成 37 了'],
  ['记好表现','今天自己主动背完了古诗'],
  ['单词记不住','英语单词 library 记不住'],
  ['概念听不懂','数学退位减法听不懂怎么讲'],
  ['今晚太累帮减量','今晚孩子有点累，帮我减点量'],
 ];
 return `<section class="grove-asst" data-assistant-bar aria-label="成长交互小助手">`
  +`<form class="grove-asst-form" data-assistant-form><span class="grove-asst-icon" aria-hidden="true">✦</span><input type="text" data-assistant-input value="${esc(st.input)}" maxlength="500" placeholder="跟小助手说一句：记错题、记好表现、单词记不住、概念听不懂，或今晚帮减量…" aria-label="向成长小助手说一句" ${st.busy?'disabled':''}><button type="submit" class="primary" ${st.busy?'disabled':''}>${st.busy?'理解中…':'发送'}</button></form>`
  +(st.reply?'':`<div class="grove-asst-chips" aria-label="快捷示例">${starters.map(([label,ex])=>`<button type="button" class="grove-asst-chip" data-assistant-preset="${esc(ex)}">${esc(label)}</button>`).join('')}</div>`)
  +(st.error?`<p class="grove-asst-err" role="status">${esc(st.error)}</p>`:'')
  +groveAssistantCardHTML(st.reply)+`</section>`;
}
function groveMotivationGuardHTML(v){
 const m=v?.motivation;if(!m)return '';
 const g=m.overload_guard||{},sig=m.today_signals||{},helps=sig.help_requests||[];
 const hasSignal=!!(sig.mood_label||helps.length||sig.pause_count||sig.autonomy_explore);
 if((!g.level||g.level==='ok')&&!hasSignal)return '';
 const isAlert=g.level==='high'||g.level==='caution';
 const head=isAlert?(g.level==='high'?'心理负荷守护（建议减量）':'情绪与节奏提示'):'孩子营地今日状态';
 const detailParts=[];
 if(sig.mood_label)detailParts.push('心情：'+sig.mood_label);
 if(helps.length)detailParts.push('求助：'+(helps[helps.length-1].text||'请家长搭把手'));
 if(sig.pause_count)detailParts.push(`暂停放松 ${sig.pause_count} 次`);
 if(sig.autonomy_explore)detailParts.push('自主探索：'+sig.autonomy_explore);
 if(isAlert&&g.suggestion)detailParts.push(g.suggestion);
 return `<section class="grove-mot-guard is-${esc(g.level||'ok')}" data-motivation-guard role="status"><div class="grove-mot-guard-main"><strong>${esc(head)}</strong><span>${esc(detailParts.join(' · '))}</span></div><button type="button" class="grove-quiet" data-motivation-goto>看动力与反馈 ›</button></section>`;
}
function groveMotivationPanelHTML(v){
 const m=v?.motivation;if(!m)return '';
 const p=m.profile||{},g=m.overload_guard||{},sig=m.today_signals||{},helps=sig.help_requests||[];
 const cat=m.catalog||{},cues=m.praise_cues||[],wins=m.victories||[];
 const levelText=g.level==='high'?'建议先减量保休息':g.level==='caution'?'留意情绪与节奏':'负荷在舒适区间';
 const sigChips=[
  sig.mood_label?`<span class="grove-tag-pill">今日心情：${esc(sig.mood_label)}</span>`:'',
  sig.pause_count?`<span class="grove-tag-pill">暂停键放松 ${esc(sig.pause_count)} 次</span>`:'',
  helps.length?`<span class="grove-tag-pill is-due">需要搭把手：${esc(helps[helps.length-1].text||'请家长协助')}</span>`:'',
  sig.autonomy_explore?`<span class="grove-tag-pill">自主探索：${esc(sig.autonomy_explore)}</span>`:'',
  wins.length?`<span class="grove-tag-pill">成长墙已沉淀 ${esc(wins.length)} 个脚印</span>`:'',
 ].filter(Boolean).join('');
 const prefKeys=['sensitivity_care','curiosity_style','structure_need','social_energy'];
 const prefHTML=prefKeys.filter(k=>cat[k]).map(k=>{
  const spec=cat[k],cur=p[k]||'';
  return `<div class="grove-mot-pref-row" data-mot-dim="${esc(k)}"><div class="grove-mot-pref-label"><strong>${esc(spec.label)}</strong><span class="small muted">${esc(spec.hint)}</span></div><div class="grove-mot-pills">${(spec.options||[]).map(o=>`<button type="button" class="grove-mot-pill${cur===o.value?' is-on':''}" data-mot-pref-key="${esc(k)}" data-mot-pref-val="${esc(o.value)}" aria-pressed="${cur===o.value}" title="${esc(o.desc)}">${esc(o.label)}</button>`).join('')}</div></div>`;
 }).join('');
 const autoPills=(m.autonomy_suggestions||[]).map(x=>`<button type="button" class="grove-mot-pill${p.autonomy_pick===x?' is-on':''}" data-mot-pref-key="autonomy_pick" data-mot-pref-val="${esc(x)}" aria-pressed="${p.autonomy_pick===x}">${esc(x)}</button>`).join('');
 return `<section class="grove-mot-panel" id="groveMotivationPanel" data-motivation-panel tabindex="-1" aria-label="成长动力与情绪守护">`
  +`<div class="grove-mot-head"><div><h2 class="grove-tag">成长动力与情绪守护<span>隐形适配 · SDT 自决 × 成长型思维</span></h2><p class="small muted" data-mot-implicit-hint>💡 ${esc(m.implicit_hint||m.adaptations?.parent_strategy_tip||'')}</p></div><span class="grove-chip${g.level==='high'?' is-coral':g.level==='caution'?' is-soft':' is-leaf'}" data-mot-guard-level="${esc(g.level||'ok')}">${esc(levelText)}</span></div>`
  +`<div class="grove-mot-guard-box is-${esc(g.level||'ok')}">${sigChips?`<div class="grove-tag-summary">${sigChips}</div>`:''}<p class="grove-mot-suggest"><strong>负荷守护：</strong>${esc(g.suggestion||'')}（待清逾期+到期复习 ${esc(g.active_load??0)} / 舒适阈值 ${esc(g.threshold??3)}）</p></div>`
  +`<div class="grove-mot-cues"><h3>本周具体「过程型表扬」小抄</h3><p class="small muted">${esc(m.praise_rule||'')}</p><div class="grove-mot-cue-list">${cues.map(c=>`<article class="grove-mot-cue"><span class="grove-chip is-leaf">${esc(c.focus)}</span><p class="grove-mot-script">${esc(c.script)}</p><p class="small muted">${esc(c.evidence)}</p></article>`).join('')}</div></div>`
  +`<details class="grove-mot-prefs" data-motivation-prefs><summary>手动微调气质偏好（平时系统隐形适配，无需填表）</summary><div class="grove-mot-pref-grid">${prefHTML}<div class="grove-mot-pref-row" data-mot-dim="autonomy_pick"><div class="grove-mot-pref-label"><strong>每日自主探索默认推荐</strong><span class="small muted">每天留一格给孩子自己的好奇心</span></div><div class="grove-mot-pills">${autoPills}</div></div></div></details>`
  +`</section>`;
}
function groveLearningGo(toEntry,kind){
 if(kind==='motivation'){const panel=document.getElementById('groveMotivationPanel');if(!panel)return;panel.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});panel.focus({preventScroll:true});return}
 const entryId=kind==='wrong'?'groveWrongEntry':'groveLearningEntry',listId=kind==='wrong'?'groveWrongList':'groveLearningList';
 const to=document.getElementById(toEntry?entryId:listId);if(!to)return;
 to.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
 const sel=kind==='wrong'?'[data-manual-field="text"]:not(:disabled),[data-manual-field="observation"]:not(:disabled)':'[data-manual-field="observation"]:not(:disabled),[data-manual-field="text"]:not(:disabled)';
 const field=toEntry?to.querySelector(sel):null;
 (field||to).focus({preventScroll:true});
}
function groveRows(view){return [...(view?.groups||[]),...(view?.undated||[]),...(view?.closed||[])].flatMap(g=>g.items||[])}
function groveWide(){return matchMedia('(min-width: 1200px)').matches}
function groveFactWords(f){return f.state==='next_morning'?f.label+' 明天':f.state==='overdue'?'已逾期 · '+f.value:f.role==='complete'&&f.today?'今天完成':f.role==='submit'&&f.today?'今天先提交':f.role==='check'&&f.today?'今天先检查':f.label+' '+(f.known?f.value:'日期未写明')}
function groveChipsHTML(r){
 const chips=[];if(groveWhen[r.when])chips.push(`<span class="grove-chip is-soft" data-when="${esc(r.when)}">${groveWhen[r.when]}</span>`);
 for(const t of r.times||[])chips.push(`<span class="grove-chip is-leaf" data-plan-time="${esc(t.id)}">日程 ${esc(groveClock(t))}</span>`);
 for(const f of (r.facts||[]).filter(f=>f.role==='due'||f.role==='complete'||f.role==='submit'||f.role==='check'))
  chips.push(`<span class="grove-chip${f.state==='next_morning'||f.state==='overdue'?' is-coral':f.known?'':' is-soft'}" data-fact="${esc(f.role)}">${esc(groveFactWords(f))}</span>`);
 if(r.pending_review)chips.push('<span class="grove-chip is-coral">待核对</span>');
 return chips.join('');
}
function groveProgressWords(p){
 if(!p)return '';const parts=[];
 if(p.feedback)parts.push(`反馈${p.feedback}条`);if(p.wrong)parts.push(`错题${p.wrong}道`);if(p.clues)parts.push(`知识点线索${p.clues}条（不等于掌握）`);
 if(p.retries)parts.push(`独立再试${p.retries}次`);if(p.history)parts.push(`更正前的诊断${p.history}条作历史`);
 return parts.join(' · ');
}
function groveSource(r){return [r.publisher,String(r.published_at||'').slice(11,16)].filter(Boolean).join(' ')}
function groveCheckHTML(r,state){
 // Build 318 P0-1：只有一个 18px 圆点，它同时是状态点与勾选控件（未完成空心可点、已完成实心绿+✓、过期橙描边、取消灰实心不可点）。
 const t=r.task_id&&data.tasks.find(x=>x.id===r.task_id);
 const circle=(glyph='')=>`<span class="grove-state" data-state="${state}" aria-hidden="true"><i>${glyph}</i></span>`;
 const still=(word,glyph='')=>`<span class="grove-check is-static">${circle(glyph)}<span class="grove-sr">${esc(word)}</span></span>`;
 if(state==='cancelled')return still('已取消');
 if(r.pending_review)return still('学校消息待核对','?');
 if(!t)return still(state==='done'?'已完成':'未完成',r.closed?'✓':'');
 const uncertain=r.same_affair?.state==='uncertain'&&!r.closed;
 const done=!uncertain&&status(t)==='已完成',pending=pendingTask?.id===t.id;
 if(!uncertain&&taskClosed(t)&&!done)return still('已关闭，不能勾选','−');
 if(t.agenda?.category==='homework'&&t.homework_report?.needs_review)return still('作业要求待核对，暂不能确认完成','?');
 return `<label class="checkhit grove-check"><input type="checkbox" data-check="${esc(t.id)}" ${(pending?pendingTask.checked:done)?'checked':''} ${pendingTask?'aria-disabled="true"':''} aria-label="${done?'撤销完成':'确认完成'}：${esc(t.title)}">${circle()}<span class="sr-only">${done?'撤销完成':'确认完成'}</span></label>`;
}
// One affair's newer school notice on its one card (server version): a clear same-publisher update shows its latest
// requirement with one short change line; any other notice is named for review while the old requirement stays.
function groveVersionLine(v){return v?`<span class="grove-${v.state==='latest'?'version':'unclear'}" role="note" data-version="${esc(v.state)}">${esc(v.state==='latest'?'学校要求已更新：'+(v.change||''):(v.note||'有新通知待核对'))}</span>`:''}
function groveVersionHTML(v){if(!v)return '';const list=l=>`<ul class="grove-standards">${(l||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`;
 const who=n=>(n.publications||[]).map(p=>[p.sender,p.source_name].filter(Boolean).join(' · ')).filter(Boolean).join('；');
 return `<section class="grove-card" data-version-detail="${esc(v.state)}"><h3>${v.state==='latest'?'学校要求已更新':'新通知待核对'}</h3>`
  +(v.state==='latest'?`<p class="small">${esc(v.change||'')}；以上显示老师后发的最新要求。</p><p class="small muted">原要求（${esc(v.previous?.title||'')}）：</p>${list(v.previous?.lines)}`:`<p class="grove-unclear" role="note">${esc(v.note||'')}</p>`)
  +(v.notices||[]).map(n=>`<p class="small muted">${v.state==='latest'?'更新通知':'新通知（待在待核对里确认）'}：${esc(who(n))} ${esc((n.published_at||'').slice(0,16).replace('T',' '))}</p>${v.state==='latest'?'':list(n.lines)}`).join('')+'</section>'}
// A subject tag counts its dated rows and its undated ones apart (server group.undated); undated rows are never this day's.
function groveGroupCount(g){const u=g.undated??g.items.filter(r=>r.when==='unknown').length,n=g.items.length-u;return [n?n+' 项':'',u?'日期未定 '+u:''].filter(Boolean).join(' · ')}
// School material with no read action yet (server view.materials): one line naming each subject's count, not the day's work;
// every original stays in the school information page.
function groveMaterialLineHTML(view){const m=view.materials||[];return m.length?`<p class="grove-upcoming small muted" data-grove-materials>学校资料待整理，不算当天要做：${m.map(g=>`${esc(g.subject)} ${g.items.length} 条`).join('；')}。<button type="button" data-page="agent">查看原消息与整理状态</button></p>`:''}
function groveUpcomingHTML(view){const u=view.upcoming||[];return u.length?`<p class="grove-upcoming small muted" data-grove-upcoming>即将/待补：${u.map(x=>`${esc(x.day.slice(5))} ${esc(x.title)}${x.pending_review?'（待补）':''}${x.change?'（'+esc(x.change)+'）':''}`).join('；')}</p>`:''}
// Build 326: after the stock cleanup, the folded-away old messages have to stay visible and restorable — otherwise a
// parent sees three cards and cannot tell where the other several hundred went.
// Always the current child's archive: its own count and pages, never another child's parked cards.
// `child` holds the display name (app.js selectChild); the archive is keyed by the stable id, so read it through currentChild().
function groveArchivedChildID(){return (typeof currentChild==='function'&&currentChild()?.id)||''}
function groveArchivedState(){const a=data.agent||{},cid=groveArchivedChildID(),b=(cid&&a.expired_by_child&&a.expired_by_child[cid])||{},g=(cid&&a.material_gaps_by_child&&a.material_gaps_by_child[cid])||[];return {cid,n:Math.max(0,Number(b.count||0)),hidden:Math.max(0,Number(a.hidden_count||0)),items:Array.isArray(b.items)?b.items:[],gaps:Array.isArray(g)?g:[]}}
function groveArchivedLineHTML(){const st=groveArchivedState();if(!st.n&&!st.gaps.length)return '';
 return `<p class="grove-archived" data-grove-archived>${st.gaps.length?`<button type="button" class="grove-archived-open" data-archived-open data-material-gaps-open>${st.gaps.length} 份学校资料还没读全，要求未知</button>`:''}${st.n?`<button type="button" class="grove-archived-open" data-archived-open>另有 ${st.n} 条旧消息已自动收起</button>`:''}<span class="grove-archived-hint">${st.n?'只是暂时收起，不会删除；可随时放回。':'不算今天要做的作业；可打开原件核对。'}</span></p>`}
// Unread or unknown school material that stays pending: source, time, known words and originals, never a task or a wall.
function groveMaterialGapsHTML(st){if(!st.gaps.length)return '';const cid=st.cid,names=new Map((data.agent?.sources||[]).map(s=>[s.id,s.name]));
 const own=ref=>typeof schoolMessageIdentity!=='function'||schoolMessageIdentity(ref,cid);
 return `<section class="grove-material-gaps" data-material-gaps-list><h3>还没读全的学校资料 · ${st.gaps.length} 份</h3><p class="grove-archived-note">原件还没读全，具体要求未知：不算今天要做的作业，也没有替你确认。读全后会进入清单或待确认。</p><ul class="grove-archived-list">${st.gaps.map(g=>{const refs=(g.refs||[]).filter(own);
  return `<li class="grove-archived-item" data-material-gap="${esc(g.id)}"><div class="grove-archived-main"><p class="grove-archived-title">${esc(g.title&&g.title!=='待整理：学校资料'?g.title:'学校资料（要求未知）')}</p><p class="grove-archived-meta">${esc([(g.source_ids||[]).map(s=>names.get(s)||'来源待核对').join('、'),String(g.created||'').slice(5,16).replace('T',' '),g.due?'原写日期 '+g.due:'日期未知','原件未读全'].filter(Boolean).join(' · '))}</p>${g.known?`<p class="small">已知要求：${esc(g.known)}</p>`:''}${g.reason?`<p class="small muted">${esc(g.reason)}</p>`:''}</div>${refs.map((ref,i)=>`<button type="button" class="grove-quiet" data-school-original-ref="${esc(ref)}" data-school-original-child="${esc(cid)}" data-school-original-pending="1">看原件${refs.length>1?i+1:''}</button>`).join('')}</li>`}).join('')}</ul></section>`}
function groveArchivedItemHTML(x){const day=String(x.updated||'').slice(5,10);
 return `<li class="grove-archived-item" data-archived-item="${esc(x.id)}"><div class="grove-archived-main"><p class="grove-archived-title">${esc(x.title||'（没有标题）')}</p><p class="grove-archived-meta">${x.subject?esc(x.subject)+' · ':''}收起于 ${esc(day||'日期不明')}</p></div><button type="button" class="grove-quiet grove-archived-restore" data-archived-restore="${esc(x.id)}">放回待确认</button></li>`}
function groveArchivedPanelHTML(){const st=groveArchivedState();
 return `<header class="grove-archived-head"><div><h2>已自动收起的旧消息</h2><p>共 ${st.n} 条</p></div><button type="button" class="grove-checkup-close" data-archived-close aria-label="关闭">✕</button></header><div class="grove-archived-body">${groveMaterialGapsHTML(st)}<p class="grove-archived-note">只供参考、超过时限的旧消息先收在这里，免得挡住今天要做的事；必做事项不会因为时间到了被收起。放回后它回到待确认，不会自己变成任务。</p><ul class="grove-archived-list">${st.items.length?st.items.map(groveArchivedItemHTML).join(''):'<li class="grove-empty">没有可以显示的旧消息。</li>'}</ul><p class="grove-archived-note">显示最近 ${st.items.length} 条${st.n>st.items.length?`，共 ${st.n} 条`:''}。</p>${st.n>st.items.length?`<p class="grove-archived-more-row"><button type="button" class="grove-quiet" data-archived-more>再显示 ${Math.min(50,st.n-st.items.length)} 条</button></p>`:''}</div>`}
// Every parked record stays reachable page by page in the same panel; nothing is restored or re-sorted by reading more.
async function groveArchivedMore(btn){
 if(btn.dataset.busy)return;btn.dataset.busy='1';btn.disabled=true;const old=btn.textContent;btn.textContent='正在读取…';
 const owner=groveArchivedChildID(),a0=data.agent||{};if(!owner){btn.disabled=false;delete btn.dataset.busy;btn.textContent=old;return}
 try{
  const have=groveArchivedState().items;
  const r=await fetch('/api/agent/expired?child_id='+encodeURIComponent(owner)+'&offset='+have.length,{headers:{'X-Family-Token':data.token}});
  const result=await r.json().catch(()=>({}));
  if(!r.ok)throw Error(result.error||'没能读取更多，请稍后再试');
  // A page that returns after the child switched or the list reloaded belongs to another view: never append it.
  if(groveArchivedChildID()!==owner||data.agent!==a0||result.child_id!==owner)return;
  const all=a0.expired_by_child=a0.expired_by_child||{},box=all[owner]=all[owner]||{count:0,items:[]};
  const seen=new Set(box.items.map(x=>x.id));
  box.items=box.items.concat((Array.isArray(result.expired)?result.expired:[]).filter(x=>x&&x.child_id===owner&&!seen.has(x.id)));
  box.count=Math.max(Number(result.expired_count||0),box.items.length);render();
 }catch(err){if(groveArchivedChildID()!==owner||data.agent!==a0)return;btn.disabled=false;delete btn.dataset.busy;btn.textContent=old;
  const p=document.createElement('p');p.className='grove-archived-error';p.setAttribute('role','alert');p.textContent=err.message;btn.insertAdjacentElement('afterend',p)}
}
async function groveArchivedRestore(id,btn){
 if(btn.dataset.busy)return;btn.dataset.busy='1';btn.disabled=true;const old=btn.textContent;btn.textContent='正在放回…';const owner=groveArchivedChildID();
 try{
  const r=await fetch('/api/agent/action',{method:'POST',headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({action:'restore',id})});
  const result=await r.json().catch(()=>({}));
  if(!r.ok)throw Error(result.error||'没能放回，请稍后再试');
  const a=data.agent||{};a.expired_count=Math.max(0,Number(a.expired_count||1)-1);a.expired=(a.expired||[]).filter(x=>x.id!==id);
  const b=(a.expired_by_child||{})[owner];if(b){b.count=Math.max(0,Number(b.count||1)-1);b.items=(b.items||[]).filter(x=>x.id!==id)}
  {const st=groveArchivedState();if(!st.n&&!st.gaps.length)groveArchivedOpen=false;}
  render();
  // The restored card is pending again: reread so it shows in the list instead of only leaving the archive.
  try{await load(false)}catch(e){}
 }catch(err){btn.disabled=false;delete btn.dataset.busy;btn.textContent=old;
  const p=document.createElement('p');p.className='grove-archived-error';p.setAttribute('role','alert');p.textContent=err.message;
  (btn.closest('li')||btn.parentNode).appendChild(p)}
}
// The shared read-only projection (family_agenda.action_lines) already hands over a card body as complete short
// sentences, one per line. Keep one sentence per line instead of gluing them with '；' — a sentence that already ends
// with '。' or '；' would otherwise read as the mechanical "。；" / "；；" string.
function groveSentenceHTML(lines,cls='grove-lines'){
 const list=(Array.isArray(lines)?lines:[]).map(x=>String(x??'').trim()).filter(Boolean);
 return `<span class="${cls}">${list.length?list.map(esc).join('<br>'):'<em>完成标准未提供，待补充</em>'}</span>`;
}
// Family arrangements (server plan_lines) are the parent's own plan, not the teacher's requirement: keep them in
// their own labelled block, never inside the requirement paragraph. An older server sends no plan_lines, so this is empty.
function grovePlanLines(r){return (Array.isArray(r?.plan_lines)?r.plan_lines:[]).map(x=>String(x??'').trim()).filter(Boolean)}
// 家庭安排小标签：能拿到计划日（服务端 facts 里 role=scheduled）就带上，拿不到只写“家庭安排”。
function grovePlanLabel(r){const f=(Array.isArray(r?.facts)?r.facts:[]).find(x=>x&&x.role==='scheduled');const v=f?String(f.value??'').trim():'';return v?`家庭安排（计划 ${v}）`:'家庭安排'}
// —— 清单卡片：科目色条 + 去科目前缀的标题 + 最多两条完整要点 + 关键约束徽章 + 独立浅色「我家安排」块 ——
// 一行要点是共享投影给出的完整短句，句子本身怎么结束就怎么显示，不在句尾补分隔符。徽章只从原文已有的字面约束
// （lines / complete_words / facts）里提取；原文没说就不显示，不补写、不猜。
const groveSubjectClasses={语文:'chinese',数学:'math',英语:'english'};
function groveSubjectClass(r){return groveSubjectClasses[String(r?.subject||'').trim()]||'general'}
function groveTitleText(r){
 let t=String(r?.title||'').trim();const sub=String(r?.subject||'').trim();
 if(sub&&(t.startsWith(sub+'：')||t.startsWith(sub+':')))t=t.slice(sub.length+1);
 else t=t.replace(/^(语文|数学|英语|科学|道德与法治|道法|综合事务|全科|科目待定)\s*[：:]\s*/,'');
 return t.trim();
}
function groveDayDiff(value,today){const a=Date.parse(String(value||'')+'T12:00:00'),b=Date.parse(String(today||'')+'T12:00:00');return Number.isFinite(a)&&Number.isFinite(b)?Math.round((a-b)/86400000):null}
function groveRelativeDay(value,today){const n=groveDayDiff(value,today);if(n===null)return '';if(n===0)return '今天';if(n===1)return '明天';if(n===2)return '后天';return '周'+'日一二三四五六'[new Date(String(value)+'T12:00:00').getDay()]}
// 卡片正文第一行常把标题原样再说一遍：只在这一行以「整段标题原文」开头时裁掉这段标题。标题前另有任何字（今晚、明早、
// 上午、周末、“下雨的话”这类时段或条件，也包括今天/明天）就整行原样显示，不按词表猜哪些可删——连标题一起裁会把这些
// 限定丢掉，存下的日期也替代不了“今晚”。裁完为空或裁不到也原样显示，不做相似度匹配、不改写正文。
function groveStripTitlePrefix(line,title){
 const text=String(line||'').trim(),t=String(title||'').trim();if(!text||!t)return text;
 if(text.startsWith(t)){const out=text.slice(t.length).replace(/^[\s，,。.；;：:、]+/,'');if(out)return out}
 return text.replace(/^[一二三四五六七八九十]+、\s*/,'');
}
// 卡片完整列出每条有效要求（含“不用…”等例外与数量），每条只出现一次，不截断、不折进详情；原文和历史仍在详情页。
function grovePoints(r){
 const lines=(Array.isArray(r?.lines)?r.lines:[]).map(x=>String(x??'').trim()).filter(Boolean);
 if(!lines.length)return {points:[],rest:0,all:lines};
 const title=groveTitleText(r);
 const isNeg=l=>/^不/.test(l);
 const first=lines.findIndex(l=>!isNeg(l));
 const order=first>=0?[lines[first],...lines.filter((l,i)=>i!==first)]:lines;
 const seen=new Set(),shown=[];
 for(const x of order){const s=groveStripTitlePrefix(x,title),k=s.replace(/[\s，,。.；;：:、]/g,'');if(!s||seen.has(k))continue;seen.add(k);shown.push(s)}
 return {points:shown,rest:0,all:lines};
}
// 徽章只从原文已有的字面约束里提取，每条 ≤6 字；一屏最多 4 条，多的收成 +N。长句留在详情页。
// 要求序号：每条完整要求都有自己的号（①…⑳，之后 (21)…），不回到只有两个号的固定数组。
function groveMark(i){return '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳'[i]||`(${i+1})`}
function groveBadges(r){
 const text=[...(r?.lines||[]),r?.complete_words||'',...(r?.facts||[]).map(f=>[f.label,f.value].filter(Boolean).join(' '))].join('\n');
 const out=[],add=(kind,label)=>{if(label&&!out.some(b=>b.kind===kind&&b.label===label))out.push({kind,label})};
 if(/家长签字|需签名|请签名/.test(text))add('sign','需签字');
 const hand=/周五交给|周五交回|周五前交|周五交/.test(text)?'周五交':/明天(?:带去|带到|带来|带)/.test(text)?'明天带':/明早(?:带去|带到|带来|带)/.test(text)?'明天带':/明早交/.test(text)?'明天交':/后天(?:交|带)/.test(text)?'后天交':'';
 if(hand)add('bring',hand);
 if(groveWork(r)?.kind==='dictation')add('due','课堂听写');  // 带《单词听写本》 is carrying a notebook, not a dictation
 else if(/明早交/.test(text))add('due','明天交');  // 明早我抽听/明早抽听 is the teacher's own check, never the child's 交回
 if(/不(?:用|需要|需)录音|无需录音/.test(text))add('quiet','不用录音');
 if(/不用抄写/.test(text))add('quiet','不用抄写');
 if(/不(?:用|需要)上传/.test(text))add('quiet','不用上传');
 if(/不用在群里发|不用发照片|不用拍照/.test(text))add('quiet','不用发照片');
 if(/读给家长听|读给家长/.test(text))add('quiet','读给家长');
 if(/在校完成|在学校完成/.test(text))add('quiet','在校完成');
 return {shown:out.slice(0,4),extra:Math.max(0,out.length-4)};
}
// 行内日期事实：相对词、≤6 字；今天到期的截止不当灰色 chip 挂（状态点已说“今天做”），绝对日期只在详情页。
function groveRowFactWords(f,today){
 // 角色词属于事实自己：明早到期的带来/交回/检查/核对/完成不一律读成“明天交”，过期的角色日期也带上角色词；
 // next_morning 只是时间“明天”，不是动作：动作只取这条事实保存的角色/种类/标签。普通截止（截止/完成标签或只标 deadline）
 // 读“明天截止”，不替它补“交”；保存为提交（submit）的才读“明天交”；看不出动作的只说“明天”，不猜交回。过期的普通截止和提交仍是“已过期 N 天”。
 const own=f.kind==='bring'||(f.role==='due'&&f.label&&!['截止','完成'].includes(f.label))?f.label:{check:'核对',complete:'完成'}[f.role]||'';
 const kindWord={handback:'交回',inspection:'检查',bring:'带来',event:'活动日期',arranged:'安排日'}[f.kind]||'';
 if(f.state==='next_morning')return '明天'+(own||kindWord||(f.role==='submit'?'交':f.role==='due'?'截止':String(f.label||'')));
 if(f.state==='overdue'){const n=groveDayDiff(f.value,today),w=n!==null&&n<0?`已过期 ${-n} 天`:'已过期';return own?own+' '+w:w}
 if(!f.known)return `${f.label} 日期未写明`;
 const rel=groveRelativeDay(f.value,today);
 if(f.role==='check')return rel?rel+'核对':'需核对';
 if(f.role==='submit')return rel?rel+'交':'交回日期未定';
 if(f.role==='complete')return rel?rel+'完成':'完成日期未定';
 // 交回/检查/活动 keep their own role word (agenda due_kind label); only a plain work deadline reads 截止.
 if(f.role==='due'&&f.label&&!['截止','完成'].includes(f.label))return rel?rel+f.label:f.label+'日期未定';
 if(rel==='今天')return '';
 return rel?rel+'截止':'截止日期未定';
}
function groveStatusHTML(r){
 const when=r?.when||'today';
 // Open work whose own completion day is over reads overdue first, even with a later handback; 带来 keeps its own role word.
 if(when==='overdue')return '<span class="grove-status is-overdue"><i></i>已逾期</span>';
 const nm=(r?.facts||[]).find(f=>f.state==='next_morning');
 // 明早到期只说“明天”这个时间；动作沿用行内同一套保存的角色词（groveRowFactWords）：普通截止读“明天截止”，不补成“明天交”。
 if(nm)return `<span class="grove-status is-due"><i></i>${esc(groveRowFactWords(nm))}</span>`;
 if(when==='today')return '<span class="grove-status is-today"><i></i>今天做</span>';
 if(when==='unknown')return '<span class="grove-status is-undated"><i></i>未定</span>';
 if(when==='overdue')return '<span class="grove-status is-overdue"><i></i>已逾期</span>';
 return `<span class="grove-status is-later"><i></i>${esc(groveWhen[when]||'以后')}</span>`;
}
// 家庭安排是家长自己的计划，不是老师的要求：独立浅色块，标签沿用「我家安排（计划 日期）」。
function grovePlanHTML(r){
 const plan=grovePlanLines(r);if(!plan.length)return '';
 const label=grovePlanLabel(r);
 return `<span class="grove-plan"><span class="grove-plan-head" data-grove-plan="1">${esc(label)}</span><span class="grove-plan-lines" data-grove-plan-lines>${plan.map(esc).join('<br>')}</span></span>`;
}
// —— 后到原文（服务端 follow_ups）：同一事项后来的更正/补充/取消/提醒，各带发送时间与原文。旧后台没有这个键时为空，行为不变。
// 列表卡只在卡底给一行可点的短提示（不铺原文）；完整原文在详情页按时间顺序列成独立小节。
function groveFollowUps(r){
 const raw=Array.isArray(r?.follow_ups)?r.follow_ups:[];
 return raw.map(f=>{
  if(!f||typeof f!=='object')return null;
  const text=String(f.text??'').trim();if(!text)return null;
  return {label:String(f.label??'').trim()||'后续通知',time:String(f.time??'').trim(),text,sender:String(f.sender??'').trim(),ref:String(f.ref??'').trim()};
 }).filter(Boolean).sort((a,b)=>(a.time||'').localeCompare(b.time||''));
}
function groveFollowUpKind(label){
 const s=String(label||'');
 return /取消|作废/.test(s)?'cancel':/更正|修改|改正/.test(s)?'correct':/补充|追加|补发/.test(s)?'add':'notice';
}
// 列表提示与详情都只显示到分钟：2026-11-04 16:00 → 11-04 16:00；不是标准时间就照原样。
function groveFollowUpTime(t){
 const s=String(t||'').trim();if(!s)return '';
 const m=s.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
 return m?`${m[2]}-${m[3]} ${m[4]}:${m[5]}`:s;
}
function groveFollowUpsHintHTML(r){
 const n=groveFollowUps(r).length;if(!n)return '';
 return `<span class="grove-followups-hint" data-grove-followups="${n}">后续通知 ${n} 条 · 查看 ›</span>`;
}
function groveFollowUpsSectionHTML(r){
 const list=groveFollowUps(r);if(!list.length)return '';
 return `<section class="grove-card grove-followups" data-grove-followups data-follow-ups="1" aria-label="后续通知 ${list.length} 条"><h3>后续通知（${list.length}）</h3>`
  +`<ul class="grove-followups-list">${list.map(f=>`<li class="grove-followup" data-followup>`
   +`<span class="grove-followup-time">${esc(groveFollowUpTime(f.time))}</span>`
   +`<span class="grove-followup-label is-${groveFollowUpKind(f.label)}">${esc(f.label)}</span>`
   +(f.sender?`<span class="grove-followup-who">${esc(f.sender)}</span>`:'')
   // 它自己的原消息按钮只在未采用来源处一个（按自己的身份读、不带事项id），这里不重复。
   +`<span class="grove-followup-text">${esc(f.text)}</span></li>`).join('')}</ul></section>`;
}

// ———— Build 314：≥1200 三栏（集合 rail / 三列看板 / 常显详情）；900–1199 两列 + 右侧抽屉；<900 单列 + 底部拉起详情。
// 只重排现有 GET /api/day 的字段，不新增接口；所有既有 data-* 钩子留在同样的语义位置，旧后台（无投影）回退不变。
function groveMode(){const w=(typeof window!=='undefined'&&window.innerWidth)||document.documentElement?.clientWidth||0;return w>=1200?'desktop':w>=900?'medium':'phone'}
function groveIsCancelled(r){return !r?.closed&&/已取消|取消该项/.test(String(r?.title||'')+'\n'+(Array.isArray(r?.lines)?r.lines.join('\n'):''))}
function groveSubjectDot(subject){return `<i class="grove-dot subj-${esc(groveSubjectClass({subject}))}" aria-hidden="true"></i>`}
function groveCardSource(r){const who=String(r?.publisher||'').trim(),time=String(r?.published_at||'').slice(11,16);return [who,time].filter(Boolean).join(' · ')}
function groveWork(r){
 const w=r&&r.work;if(!w||typeof w!=='object'||Array.isArray(w))return null;
 const kind=String(w.kind||'').trim(),label=String(w.label||'').trim();
 if(!kind&&!label)return null;
 return {kind,label,evidence:String(w.evidence||'').trim(),needPhoto:!!w.need_photo};
}
// Build 320：科目前面的浅色类型 chip（做题/朗读/回执…）。没有 work 字段（旧后台）时整块不渲染，保持原样。
function groveWorkChipHTML(r){
 const w=groveWork(r);if(!w||!w.label)return '';
 return `<span class="grove-work-chip" data-work-chip="${esc(w.kind||w.label)}">${esc(w.label)}</span>`;
}
// 待补照片：work.need_photo 为真，但这条事项还没有带附件的反馈记录（软门，只标记不阻止完成）。
function groveWorkGap(r){
 const w=groveWork(r);if(!w||!w.needPhoto)return null;
 const records=Array.isArray(r&&r.records)?r.records:[];
 const hasPhoto=records.some(x=>Array.isArray(x&&x.attachments)&&x.attachments.length>0);
 return hasPhoto?null:w;
}
// 主按钮文案按作业类型映射；点击仍走既有 data-feedback-new 反馈/拍照流程，不新增接口。
function groveWorkAction(r){
 const w=groveWork(r);if(!w)return null;const k=w.kind;
 if(k==='practice'||k==='check')return {kind:k,text:'拍照核对'};
 if(k==='dictation')return {kind:k,text:'拍照上传'};
 if(k==='craft')return {kind:k,text:'拍照作品'};
 if(k==='read_aloud')return {kind:k,text:'听读确认'};
 if(k==='reading')return {kind:k,text:'登记读书'};
 if(k==='errand')return {kind:k,text:w.needPhoto?'拍照回执':'确认已带到'};
 return null;
}
function groveCardHeadHTML(r){
 const sub=String(r?.subject||'').trim()||'科目待定';
 const workChip=groveWorkChipHTML(r);
 return `<span class="grove-card-k">${groveSubjectDot(sub)}<span class="grove-card-who">${esc(sub)}${workChip}${groveCardSource(r)?' · '+esc(groveCardSource(r)):''}</span>${r?.pending_review?'<span class="grove-k-flag is-review">待核对</span>':''}</span>`;
}
function grovePlanBadgeHTML(r){
 const plan=grovePlanLines(r);if(!plan.length)return null;
 const m=plan.join(' ').match(/(\d{1,2}:\d{2})/);const label=m?'家里 '+m[1]:'家里安排';
 return {label,html:`<span class="grove-badge is-plan">${esc(label)}</span>`};
}
function groveCollections(view){
 const c=view?.counts||{},subs=[];let itemCount=0;
 for(const g of view?.groups||[]){const n=(g.items||[]).length;itemCount+=n;if(n)subs.push([g.subject,n])}
 const undated=(view?.undated||[]).flatMap(g=>g.items||[]),cancel=undated.filter(groveIsCancelled);
 return {today:itemCount,done:(view?.groups||[]).reduce((n,g)=>n+(g.items||[]).filter(x=>x.closed).length,0)||c.closed||0,subs,cancelled:cancel.length,later:(view?.upcoming||[]).length+(undated.length-cancel.length)};
}
// 集合计数：桌面左栏纵列；手机变一行可横滑的胶囊。只做定位/状态提示，不改变清单里显示什么。
function groveSetListHTML(view,compact){
 const n=groveCollections(view),out=[];
 if(!compact)out.push('<h6 class="grove-set-head">今天</h6>');
 out.push(`<button type="button" class="grove-set" data-grove-set="today" aria-pressed="false"><span class="grove-set-dot is-today"></span>今天${compact?'要做':''}<i>${n.today}</i></button>`);
 for(const [s,c] of n.subs)out.push(`<button type="button" class="grove-set" data-grove-set="subject" data-subject="${esc(s)}" aria-pressed="false"><span class="grove-set-dot subj-${esc(groveSubjectClass({subject:s}))}"></span>${esc(s)}<i>${c}</i></button>`);
 if(!compact)out.push('<h6 class="grove-set-head">其它</h6>');
 if(n.later)out.push(`<button type="button" class="grove-set" data-grove-set="later" aria-pressed="false"><span class="grove-set-dot is-later"></span>明后天<i>${n.later}</i></button>`);
 if(n.cancelled)out.push(`<button type="button" class="grove-set" data-grove-set="cancelled" aria-pressed="false"><span class="grove-set-dot is-cancelled"></span>已取消<i>${n.cancelled}</i></button>`);
 out.push(`<button type="button" class="grove-set" data-grove-set="done" aria-pressed="false"><span class="grove-set-dot is-done"></span>已完成<i>${n.done}</i></button>`);
 return out.join('');
}
// 桌面左栏：孩子切换 + 集合计数 + 日历块（三个 tab / 一周 7 天 / 当天课表）。测试要求 tab 在周条上方、都在同一条竖列里。
function groveRailScheduleHTML(view){
 const s=view?.schedule,empty=!!(s&&!(s.lessons||[]).length&&!(s.plans||[]).length&&!view?.schedule_error);
 if(!empty)return groveScheduleHTML(view);
 // F②：无课表时收成一行灰字，点击才展开导入入口（≤48px）。
 return `<details class="grove-rail-empty"><summary>这天没有已存的课表或日程</summary><p class="grove-rail-empty-body"><button type="button" data-page="calendar">日历 / 导入课表</button></p></details><div hidden>${groveScheduleHTML(view)}</div>`;
}
function groveRailHTML(view,day){
 return `<div class="grove-rail-who"><span class="grove-rail-label">孩子</span><div class="today-controls">${filters()}</div></div>`
  +`<nav class="grove-rail-sets" aria-label="清单集合">${groveSetListHTML(view)}</nav>`
  +`<div class="grove-rail-cal">${groveTabsHTML(view)}${groveRailScheduleHTML(view)}</div>`;  // the week is the full-width strip above the board
}
// 明后天/日期未定/已取消：设计稿是轻量卡，不带要求正文；每张卡按它自己的原事项ID点开同一孩子那件事的完整原要求与原件
// （已取消另带取消依据），从不按标题找。日期未定仍是日期未定，不算今天、不算完成。
function groveLaterCardHTML(r,kind){
 const sub=String(r?.subject||'综合事务').trim()||'综合事务',cancelled=kind==='cancelled';
 const head=`<span class="grove-card-k">${groveSubjectDot(sub)}<span class="grove-card-who">${esc(sub)}</span><span class="grove-k-flag ${cancelled?'is-cancel':'is-later'}">${cancelled?'已取消':'日期未定'}</span></span>`;
 const body=`<span class="grove-later-title">${esc(groveTitleText(r))}</span><span class="grove-later-meta">${esc(groveCardSource(r))}</span>`;
 return cancelled?`<article class="grove-later is-cancelled is-state-cancelled" data-grove-later="${esc(r?.id||'')}"><span class="grove-state" data-state="cancelled" aria-hidden="true"><i></i></span><button type="button" class="grove-later-open" data-grove-open="${esc(r?.id||'')}" aria-controls="groveDetail">${head}${body}</button></article>`:`<article class="grove-later" data-grove-later="${esc(r?.id||'')}">${r?.id?`<button type="button" class="grove-later-open" data-grove-open="${esc(r.id)}" aria-controls="groveDetail">${head}${body}</button>`:head+body}</article>`;
}
function groveUpcomingCardHTML(x){
 const sub=String(x?.subject||'科目待定').trim()||'科目待定',id=String(x?.id||''),day=String(x?.day||'');
 const inner=`<span class="grove-card-k">${groveSubjectDot(sub)}<span class="grove-card-who">${esc(sub)}</span><span class="grove-k-flag is-later">${esc(groveRelativeDay(x.day,groveDay||data.today)||String(x.day||'').slice(5))}</span></span><span class="grove-later-title">${esc(x.title)}</span>`;
 const note=groveOpenNote&&groveOpenNote.id===id&&groveOpenNote.day===day&&groveOpenNote.child===currentChild()?.id&&groveOpenNote.from===groveDay?`<p class="error" role="alert" data-grove-open-error="${esc(id)}">${esc(groveOpenNote.text)}</p>`:'';
 // 按原事项准确ID与它已存的准确日期点开（groveOpenOn）；旧后台没有ID或准确日期时保持原轻量卡。
 return `<article class="grove-later" data-grove-upcoming-card="${esc(id)}">${id&&/^\d{4}-\d{2}-\d{2}$/.test(day)?`<button type="button" class="grove-later-open" data-grove-open="${esc(id)}" data-grove-open-day="${esc(day)}" aria-controls="groveDetail">${inner}</button>`:inner}${note}</article>`;
}
function groveColumnHTML(kind,label,count,body,empty){
 return `<section class="grove-col is-${kind}" data-grove-col="${kind}" aria-label="${esc(label)}"><h2 class="grove-col-head">${esc(label)}<em>${count}</em></h2><div class="grove-col-body">${body||`<div class="grove-empty">${esc(empty)}</div>`}</div></section>`;
}


// Build 319：跨天标尺（纯前端，从 facts 读日期；start=最早 published，end=due/check 最晚，否则 complete；不编时分/日期）。
function groveDatePart(v){const m=String(v||'').match(/(\d{4}-\d{2}-\d{2})/);return m?m[1]:''}
function groveTimePart(v){const m=String(v||'').match(/[ T](\d{2}:\d{2})/);return m?m[1]:''}
function groveWeekWord(d){return '周'+'日一二三四五六'[new Date(String(d)+'T12:00:00').getDay()]}
function groveDayPlus(d,n){const x=new Date(String(d)+'T12:00:00');x.setDate(x.getDate()+n);return x.toISOString().slice(0,10)}
// The card's span is the work's own window (publish → plain deadline or completion); a handback/check day is its own
// role chip, never a longer work duration. `all` (the detail timeline) still shows every end role.
function groveSpanInfo(r,all){
 if(!r||groveIsCancelled(r))return null;
 const facts=(r.facts||[]).filter(f=>f&&f.known!==false);
 const start=facts.filter(f=>f.role==='published').map(f=>({d:groveDatePart(f.value),t:groveTimePart(f.value)})).filter(x=>x.d).sort((a,b)=>a.d<b.d?-1:1)[0]||null;
 const workEnd=f=>f.role==='due'&&(!f.label||f.label==='截止'||f.label==='完成');
 const ends=facts.filter(f=>all?['due','check'].includes(f.role):workEnd(f)).map(f=>({d:groveDatePart(f.value),t:groveTimePart(f.value),label:f.label,role:f.role})).filter(x=>x.d).sort((a,b)=>a.d<b.d?1:-1);
 const complete=facts.filter(f=>f.role==='complete').map(f=>groveDatePart(f.value)).filter(Boolean).sort().pop()||'';
 let end=ends[0]||null;
 if(!end&&complete)end={d:complete,t:'',label:'完成',role:'complete'};
 if(!start&&!end)return null;
 const today=data.today;
 const span=start&&end?groveDayDiff(end.d,start.d)+1:null;
 const remaining=end?groveDayDiff(end.d,today):null;
 const usedDays=r.closed&&start&&complete?groveDayDiff(complete,start.d)+1:null;
 return {start,end,span,remaining,complete,usedDays};
}
function groveSpanRemainWords(info,closed){
 if(closed){const used=info.usedDays;return info.span?`跨 ${info.span} 天${used?` · ${used} 天做完`:''}`:''}
 if(info.remaining===null)return '未写截止';
 if(info.remaining>1)return `还剩 ${info.remaining} 天`;
 const w=info.end&&info.end.role==='complete'?'完成':'截止';
 if(info.remaining===1)return '明天'+w;
 if(info.remaining===0)return '今天'+w;
 return `已过期 ${-info.remaining} 天`;
}
function groveSpanDotsHTML(info){
 const span=info.span;if(!span||span<2)return '';
 const n=Math.min(span,10),dots=[];
 for(let i=0;i<n;i++){
  const dayNum=Math.round(i*(span-1)/Math.max(n-1,1));
  const day=info.start?groveDayPlus(info.start.d,dayNum):'';
  const diff=day?groveDayDiff(day,data.today):null;
  const cls=['grove-span-dot'];
  if(diff!==null&&diff<=0)cls.push('is-on');
  if(day&&day===data.today)cls.push('is-today');
  if(i===n-1)cls.push('is-end');
  dots.push(`<i class="${cls.join(' ')}"></i>`);
 }
 return `<span class="grove-span-bar" data-span-bar aria-hidden="true">${dots.join('')}</span>`;
}
function groveMonthDay(d){return d?String(d).slice(5):''}
function groveSpanHTML(r){
 if(groveBadges(r).shown.some(b=>b.kind==='bring'))return '';  // a bring action's day is its 明天带 chip, not a work span
 const info=groveSpanInfo(r);if(!info)return '';
 if(!info.end)return '';
 const late=info.remaining!==null&&info.remaining<0;
 const remain=groveSpanRemainWords(info,!!r.closed);
 if(!info.start){
  // 起点未知：只显示剩余/过期（不画标尺、不写「跨 N 天」）。
  const onlyDates=info.end?`${groveMonthDay(info.end.d)} 截止`:'';
  return `<div class="grove-span is-remain${late?' is-late':''}" data-span-only><span class="grove-span-tail">${esc(remain)}</span>${onlyDates?`<span class="grove-span-dates" data-span-dates>${esc(onlyDates)}</span>`:''}</div>`;
 }
 const span=info.span||1;
 if(span<2)return '';
 const closedTxt=r.closed?`<span class="grove-span-lead">跨 <b>${span}</b> 天${info.usedDays?` · <b>${info.usedDays}</b> 天做完`:''}</span>`:`<span class="grove-span-lead">跨 <b>${span}</b> 天</span>`;
 return `<div class="grove-span${late?' is-late':''}" data-span="${span}" data-span-days="${span}">`
  +closedTxt+groveSpanDotsHTML(info)+`<span class="grove-span-tail">${esc(r.closed?'':remain)}</span>`
  +`<span class="grove-span-dates" data-span-dates>${esc(groveMonthDay(info.start.d)+' → '+groveMonthDay(info.end.d))}</span>`
  +`<span class="grove-sr">起点 ${esc(info.start.d)}，终点 ${esc(info.end.d)}，共 ${span} 天</span></div>`;
}
function groveSpanSummary(r){
 const info=groveSpanInfo(r);if(!info)return '';
 const words=[];if(info.span)words.push(`跨 ${info.span} 天`);
 if(!info.end)words.push('未写截止');
 else if(r.closed){if(info.complete)words.push(`完成于 ${groveShort(info.complete)}`)}
 else{const rem=groveSpanRemainWords(info,false);if(rem)words.push(rem)}
 return words.join(' · ');
}
function groveTimelineHTML(r){
 const info=groveSpanInfo(r,true);if(!info||groveIsCancelled(r))return '';
 const fmt=(d,t)=>d?groveShort(d)+' '+groveWeekWord(d)+(t?' '+t:''):'';
 const nodes=[];
 if(info.start)nodes.push(`<div class="grove-tl-node is-done"><b>布置</b><span>${esc(fmt(info.start.d,info.start.t))}</span></div>`);
 nodes.push(`<div class="grove-tl-node is-today"><b>今天</b><span>${esc(groveShort(data.today)+' '+groveWeekWord(data.today))}</span></div>`);
 const endLabel=info.end?(info.end.role==='check'?'检查':info.end.role==='complete'?'完成':(info.end.label||'截止')):'截止';
 nodes.push(`<div class="grove-tl-node${info.end&&info.remaining<0?' is-late':''}"><b>${esc(endLabel)}</b><span>${esc(info.end?fmt(info.end.d,info.end.t):'未写截止')}</span></div>`);
 let note='';
 if(r.closed&&info.complete)note=`完成于 ${groveShort(info.complete)}`;
 else if(!info.start)note='没有记录布置日期';
 else if(!info.end)note='未写截止';
 else if(info.remaining>0)note=`中间还有 ${Math.max(0,info.remaining-1)} 天`;
 else if(info.remaining===0)note='今天截止';
 else note=`已过期 ${-info.remaining} 天`;
 return `<section class="grove-card grove-timeline" data-timeline data-timeline-span="${info.span||''}" data-timeline-days="${info.span||''}"><h3>时间线</h3><div class="grove-tl">${nodes.join('')}</div><p class="grove-tl-note">${esc(note)}</p></section>`;
}

// Build 324 A：卡片上的「这份作业核对完沉淀了什么」（只读 item.progress；全 0 不渲染）。
function groveWorkProgressHTML(r){
 const p=r&&r.progress;if(!p)return '';
 const wrong=Number(p.wrong)||0,clues=Number(p.clues)||0,retries=Number(p.retries)||0;
 if(!(wrong||clues||retries))return '';
 const parts=[];
 if(wrong)parts.push(`已核对 ${wrong} 道错题`);
 if(clues)parts.push(`知识点线索 ${clues} 条`);
 if(retries)parts.push(`独立再试 ${retries} 次`);
 const shown=parts.slice(0,2);
 return `<span class="grove-badge is-progress" data-work-progress data-wrong="${wrong}" data-clues="${clues}" data-retries="${retries}" title="${esc(parts.join(' · '))}">${esc(shown.join(' · '))}${parts.length>2?' …':''}</span>`;
}
// Build 324 B：详情「核对与进展」节（家里安排之后、后续通知之前）。
function groveProgressSectionHTML(r){
 const p=r&&r.progress;if(!p)return '';
 const wrong=Number(p.wrong)||0,clues=Number(p.clues)||0,retries=Number(p.retries)||0,history=Number(p.history)||0;
 if(!(wrong||clues||retries||history))return '';
 const rows=[];
 if(wrong)rows.push(`<li data-progress-wrong="${wrong}"><button type="button" class="grove-progress-row" data-progress-goto="wrong"><span>错题 <b>${wrong}</b> 道</span><span class="grove-progress-more">看错题本 ›</span></button></li>`);
 if(clues)rows.push(`<li data-progress-clues="${clues}"><button type="button" class="grove-progress-row" data-progress-goto="learning"><span>知识点线索 <b>${clues}</b> 条（不等于掌握）</span><span class="grove-progress-more">看学习进展 ›</span></button></li>`);
 if(retries)rows.push(`<li data-progress-retries="${retries}">独立再试 <b>${retries}</b> 次</li>`);
 if(history)rows.push(`<li data-progress-history="${history}">更正前的诊断 <b>${history}</b> 条（作历史）</li>`);
 const taskId=String(r.task_id||''),taskTitle=String(r.title||'');
 return `<section class="grove-card grove-progress-card" data-detail-progress data-progress-task="${esc(taskId)}" data-progress-task-title="${esc(taskTitle)}"><h3>核对与进展</h3><ul class="grove-progress-list">${rows.join('')}</ul><div class="grove-progress-actions"><button type="button" data-progress-goto="learning">看学习进展</button><button type="button" data-progress-goto="wrong">看错题本</button></div></section>`;
}
function groveRowHTML(r){
 const on=r.id===groveSelected,planBadge=grovePlanBadgeHTML(r),pts=grovePoints(r),badges=groveBadges(r),today=groveDay||data.today;
 const task=r.task_id?` data-today-task="${esc(r.task_id)}" data-query-target="task:${esc(r.task_id)}"`:'';
 const times=(r.times||[]).map(t=>`<span class="grove-chip is-leaf" data-plan-time="${esc(t.id)}">日程 ${esc(groveClock(t))}</span>`).join('');
 // 徽章：行内约束 + 计划（最多 4 个，多的 +N）；日期事实仍放在 .grove-chips[data-fact] 里（既有测试/读屏依赖），
 // 视觉上与徽章同一行（CSS display:contents），并去掉与徽章重复的词，长句留给详情。
 const factChipsRaw=(r.facts||[]).filter(f=>['due','submit','check','complete'].includes(f.role))
  .map(f=>({label:groveRowFactWords(f,today),state:f.state,role:f.role,kind:f.kind||'',value:String(f.value??'').trim(),known:!!f.known&&!!String(f.value??'').trim(),
   work:f.role==='complete'||(f.role==='due'&&(!f.label||['截止','完成'].includes(f.label))&&f.kind!=='bring')})).filter(x=>x.label);
 const workProgress=groveWorkProgressHTML(r);
 const allBadges=[];
 if(planBadge)allBadges.push(planBadge);
 for(const b of badges.shown)allBadges.push({label:b.label,kind:b.kind,html:`<span class="grove-badge is-${b.kind}">${esc(b.label)}</span>`});
 const seenBadge=new Set(),capped=[];let hiddenBadges=badges.extra;
 for(const b of allBadges){if(seenBadge.has(b.label))continue;seenBadge.add(b.label);if(capped.length<4)capped.push(b);else hiddenBadges++}
 // 必要的角色日期（今天完成 / 明天交回 / 明天检查 / 明天核对…）要在清单行上看得见，不能只给读屏：未完成、未取消的卡上，
 // 日期已写明的每个角色各一枚可见小签，不进 4 个徽章的名额。只有证明是同一件事才不重复：同角色、同动作、同一天、同说法的
 // 事实只留一枚；看得见的徽章（不算 +N 里收起的、不算家里安排）字面完全相同，或同一天的“带”徽章遇上同一天的带来事实；
 // 跨天标尺已画出做完那天。只凭“明天/周五”这个日子词不能证明带=检查、交=交回/核对。未写明日期、已完成/已取消卡上的日期
 // 仍只给读屏，不变成新的提醒，也不猜日期。
 const spanShown=!!groveSpanHTML(r),dayWord=s=>(String(s||'').match(/^(今天|明天|后天|周[日一二三四五六])/)||[])[1]||'';
 const shownBadges=capped.filter(b=>b.kind==='bring'||b.kind==='due');
 const sameWords=new Set(shownBadges.map(b=>b.label));
 const bringDays=new Set(shownBadges.filter(b=>/带$/.test(b.label)).map(b=>dayWord(b.label)).filter(Boolean));
 const chipHTML=x=>`<span class="grove-chip is-fact${x.state==='next_morning'||x.state==='overdue'?' is-coral':''}" data-fact="${esc(x.role)}">${esc(x.label)}</span>`;
 const seenFact=new Set(),shownFacts=[],srFacts=[];
 for(const x of factChipsRaw){
  const key=[x.role,x.kind,x.label,x.known?x.value:'?'].join('|');
  if(sameWords.has(x.label)||seenFact.has(key))continue;seenFact.add(key);
  const show=!r.closed&&!groveIsCancelled(r)&&x.known&&!(x.work&&spanShown)&&!(x.kind==='bring'&&bringDays.has(dayWord(x.label)));
  (show?shownFacts:srFacts).push(x);
 }
 const factChips=shownFacts.map(chipHTML).join(''),srFactChips=srFacts.map(chipHTML).join('');
 const more=pts.rest?`<span class="grove-point-more">还有 ${pts.rest} 条 · 查看详情 ›</span>`:'';
 const state=r.closed?'done':groveIsCancelled(r)?'cancelled':(r.when==='overdue'||(r.facts||[]).some(f=>f.role==='due'&&f.state==='overdue'))?'overdue':'open';
 const stateWords={open:'未完成',done:'已完成',overdue:'已过期',cancelled:'已取消'}[state];
 const spanInfo=groveSpanInfo(r),spanAttrs=spanInfo&&spanInfo.span>=2?` data-span="${spanInfo.span}" data-span-days="${spanInfo.span}"`:'';
 const workW=groveWork(r),workAttr=workW&&workW.kind?` data-work-kind="${esc(workW.kind)}"`:'',workGap=groveWorkGap(r);
 return `<article class="grove-row subj-${groveSubjectClass(r)} is-state-${state}${on?' is-selected':''}${r.closed?' is-done':''}${groveIsCancelled(r)?' is-cancelled':''}" data-subject-item="${esc(r.id)}" data-category="${esc(r.category)}" data-kind="${esc(r.kind)}"${r.today?' data-today':''}${task} data-when="${esc(r.when||'')}"${workAttr}${spanAttrs}>`
  +`<span class="grove-sr">${stateWords}</span>`
  +`${groveTitleText(r)!==String(r.title||'').trim()?`<span class="grove-sr" data-grove-full-title>${esc(r.title)}</span>`:''}`
  +groveCheckHTML(r,state)
  +`<button type="button" class="grove-open" data-grove-open="${esc(r.id)}" aria-controls="groveDetail" aria-pressed="${on}">`
  +groveCardHeadHTML(r)
  +`<span class="grove-title">${esc(groveTitleText(r))}</span>`
  +(pts.points.length?`<span class="grove-points">${pts.points.map((p,i)=>`<span class="grove-point">${pts.points.length>1?groveMark(i)+' ':''}${esc(p)}</span>`).join('')}${more}</span>`:'')
  +((capped.length||workProgress)?`<span class="grove-badges">${capped.map(b=>b.html).join('')}${workProgress}${hiddenBadges?`<span class="grove-badge is-more">+${hiddenBadges}</span>`:''}</span>`:'')
  +(factChips?`<span class="grove-chips is-facts" data-row-dates>${factChips}</span>`:'')
  +(srFactChips?`<span class="grove-chips is-facts grove-sr">${srFactChips}</span>`:'')
  +(workGap?`<span class="grove-badges is-work-gap"><span class="grove-badge is-gap" data-work-gap="${esc(workGap.kind||'photo')}">待补照片</span></span>`:'')
  +groveSpanHTML(r)
  +((times||r.pending_review)?`<span class="grove-chips is-times">${times}${r.pending_review?'<span class="grove-chip is-coral">待核对</span>':''}</span>`:'')
  +(r.same_affair?.state==='uncertain'&&r.same_affair.note?`<span class="grove-unclear" role="note" data-same-affair="uncertain">${esc(r.same_affair.note)}</span>`:'')
  +groveVersionLine(r.version)
  +groveFollowUpsHintHTML(r)
  +'</button></article>';
}

function groveMaterialHTML(f){
 const tone=f.state==='ready'?' is-leaf':['unread','error'].includes(f.state)?' is-coral':'';
 return `<div class="grove-material is-${esc(f.state||'saved')}" data-material="${esc(f.source?.id||'')}" data-material-state="${esc(f.state||'saved')}">`
  +`<p class="grove-material-head"><span class="grove-chip${tone}">${esc(f.label||'原件已保存')}</span><strong>${esc(f.name)}</strong></p>`
  +`<p class="small muted">${esc(f.role_label||'原件（用途未注明）')}</p>`
  +`${f.summary?`<p class="grove-material-summary">${esc(f.summary)}</p>`:''}`
  +`${f.scope?`<p class="small muted" data-material-scope>${esc(f.scope)}</p>`:''}`
  +`${f.unclear?.length?`<p class="grove-unclear">看不清：${esc(f.unclear.join('；'))}。请看原件。</p>`:''}`
  +`${f.missing?.length?`<p class="small" data-material-missing>要求已读到，执行还缺：${esc(f.missing.join('；'))}。</p>`:''}`
  +`${!['ready','saved'].includes(f.state)&&f.explanation?`<p class="small">${esc(f.explanation)}</p>`:''}`
  +`<a class="grove-link" href="./upload/${encodeURIComponent(f.source?.id||'')}" target="_blank" rel="noopener">打开原件</a></div>`;
}
function groveMaterialsHTML(id){
 const m=groveMaterials.get(id);
 if(!m||m.loading)return '<h3>资料</h3><p class="small muted" role="status">正在读取资料…</p>';
 if(m.error)return `<h3>资料</h3><p class="error" role="alert">${esc(m.error)}</p><button type="button" data-grove-materials-retry="${esc(id)}">重新读取资料</button>`;
 const files=m.files||[],unread=files.filter(f=>['unread','error','partial'].includes(f.state)).length;
 return `<h3>资料 · ${files.length} 份${unread?`（${unread} 份尚未读清）`:''}</h3>${files.map(groveMaterialHTML).join('')||'<p class="small muted grove-empty-line">这一项没有已保存的原件。</p>'}${m.school_error?`<p class="grove-unclear">${esc(m.school_error)}</p>`:''}`;
}
async function groveLoadMaterials(id,force=false){
 if(!force&&groveMaterials.has(id))return;groveMaterials.set(id,{loading:true});
 const paint=()=>{const host=document.querySelector('[data-grove-materials="'+CSS.escape(id)+'"]');if(host)host.innerHTML=groveMaterialsHTML(id)};paint();
 try{
  const r=await apiFetch('/api/print/homework/materials?task_id='+encodeURIComponent(id),{signal:AbortSignal.timeout(20000)}),out=await r.json();
  if(!r.ok)throw Error(out.error||'资料暂时读不到');
  groveMaterials.set(id,{files:Array.isArray(out.files)?out.files:[],school_error:typeof out.school_error==='string'?out.school_error:''});
 }catch(e){groveMaterials.set(id,{error:(e.name==='TimeoutError'?'资料读取超时':e.message||'资料暂时读不到')+'；记录未更改，可以重试。'})}
 paint();
}
// A pending reminder of this same item (day row publications marked pending) is listed after the adopted originals with its own
// label, sender and time. Its button deliberately carries no task id: it reads the child's raw original by source/message
// identity, never as this task's adopted source, and an unknown identity shows no button (fails closed).
function grovePendingOriginalsHTML(r,childID,adopted){
 const own=new Set(adopted||[]);
 return (r.publications||[]).filter(p=>p&&p.pending===true&&p.ref&&!own.has(p.ref)&&schoolMessageIdentity(p.ref,childID)).map(p=>{
  const when=String(p.time||'').slice(0,16).replace('T',' '),label=String(p.label||'待核提醒（未采用）'),who=String(p.sender||'').trim()||'发言人未记录',from=String(p.source_name||'').trim();
  const text=[label,who,from,when].filter(Boolean).join(' · ');
  return `<button data-school-original-ref="${esc(p.ref)}" data-school-original-child="${esc(childID)}" data-school-original-pending="1" aria-label="${esc(text)}">${esc(text)}</button>`}).join('');
}
function groveDetailHTML(r){
 const back='<div class="grove-back"><button type="button" data-grove-back>‹ 返回清单</button></div>';
 if(!r)return `${back}<div class="grove-empty"><p>从清单里选一项，看要做什么、资料和反馈。</p></div>`;
 const item=taskInboxItems().find(x=>x.id===r.id),t=r.task_id&&data.tasks.find(t=>t.id===r.task_id);
 // 待核对卡：原卡片（含未采用后续通知的原消息按钮）之后，列出行上“后续通知 n 条 · 查看”所指的同一后续通知。
 if(!t)return back+(item?agendaItemHTML(item,r.lines)+groveFollowUpsSectionHTML(r):'<p class="small muted">此条尚未载入详情，请刷新记录。</p>');
 const uncertain=r.same_affair?.state==='uncertain'&&!r.closed;
 const open=uncertain||!taskClosed(t),done=!uncertain&&status(t)==='已完成',homework=t.agenda?.category==='homework',reportPending=open&&homework&&t.homework_report?.needs_review;
 const childID=data.children.find(c=>c.name===t.child)?.id;
 const group=typeof sameAffairTasks==='function'?sameAffairTasks(t):[t],owned=group.flatMap(m=>String(m.source||'').split('\n').filter(x=>x.startsWith('message:')).map(x=>[x,m.school_origin?m.id:'']));const originals=schoolOriginalButtons(owned.map(x=>x[0]),childID,'看原消息',group.flatMap(m=>m.agenda?.publications||[]),Object.fromEntries([...owned].reverse()));const pendingOriginals=grovePendingOriginalsHTML(r,childID,owned.map(x=>x[0]));
 // Build 318 D：相对词放独立的 em（更醒目），绝对日期仍留在 strong 里（既有测试按 span/strong 读，字符串不变）。
 const relToday=groveDay||data.today;
 const facts=(r.facts||[]).map(f=>{
  if(!f.known)return `<div class="grove-fact" data-fact="${esc(f.role)}"><span>${esc(f.label)}</span><strong>日期未写明，不猜</strong></div>`;
  const diff=groveDayDiff(f.value,relToday);
  const relWord=f.state==='next_morning'?'明天':f.state==='overdue'?(diff!==null&&diff<0?`已过期 ${-diff} 天`:'已过期'):(diff===0?'今天':diff===1?'明天':diff===2?'后天':(diff!==null&&diff>2&&diff<7?groveRelativeDay(f.value,relToday):''));
  const strongVal=f.role==='complete'&&diff===0?'今天 '+f.value:f.value;
  return `<div class="grove-fact${f.state==='next_morning'||f.state==='overdue'?' is-coral':''}" data-fact="${esc(f.role)}"><span>${esc(f.label)}</span><strong>${esc(strongVal)}</strong>${relWord?`<em class="grove-fact-rel">${esc(relWord)}</em>`:''}</div>`;
 }).join('');
 const history=[...(r.records||[]).map(x=>`<li data-grove-record="${esc(x.id)}"><span class="grove-chip">${esc(x.followup_kind||'反馈')}</span> <span class="small muted">${esc(String(x.created||'').slice(0,16).replace('T',' '))}${x.attachments?.length?` · 照片${x.attachments.length}份`:''}</span>${x.retry?retryViewHTML(x):`<p>${esc(x.note||x.title)}</p>`}</li>`),
  ...(r.wrong||[]).map(w=>`<li data-grove-wrong="${esc(w.id)}"><span class="grove-chip${w.state==='待订正'?' is-coral':' is-leaf'}">${esc(w.state||'待订正')}</span> <span>错题：${esc(w.title)}</span></li>`)].join('');
 const workAct=open?groveWorkAction(r):null;
 const workGap=groveWorkGap(r);
 const workGapNote=workGap?`<p class="grove-work-gap-note" data-work-gap-note>这件属于「${esc(workGap.label||'这一类')}」，可以加一张作业照片在这里核对；这是本应用的核对方式，不是老师的要求，没有照片不影响记完成。</p>`:'';
 const primary=reportPending?`<button class="primary" data-study-task-add="${esc(t.id)}">核对报来的功课</button>`:open?(workAct?`<button class="primary" data-task="${esc(t.id)}" data-feedback-new="${esc(t.id)}" data-work-action="${esc(workAct.kind)}">${esc(workAct.text)}</button>`:`<button class="primary" data-task="${esc(t.id)}" data-feedback-new="${esc(t.id)}">${homework?'拍照反馈 / 写反馈':'写反馈'}</button>`):`<button data-task="${esc(t.id)}">查看反馈</button>`;
 const more=(open?`<button data-task-decisions="${esc(t.id)}">不参加 / 不用做</button><button data-task-plan="${esc(t.id)}">${t.agenda?.scheduled_on?'改计划日期':'转成计划'}</button><button data-task-focus="${esc(t.id)}">修改标题 / 日期</button>`:'')
  +(open&&homework?`<button data-study-task-add="${esc(t.id)}">作业计时</button>`:'')+`<button data-school-record-task="${esc(t.id)}">留作学习记录</button>`
  +(/阅读|读书|篇目|读后感/.test(t.title+t.action)?`<button data-reading-source="${esc(t.id)}">约定阅读任务</button>`:'')+(!uncertain&&taskClosed(t)&&!done?`<button data-task-restore="${esc(t.id)}">恢复跟进</button>`:'');
 const titleText=groveTitleText(r);
 const rawLines=(r.lines||[]).map(l=>String(l||'').trim()).filter(Boolean);
 const negRaw=rawLines.filter(l=>/^不/.test(l));
 const negLines=negRaw.map(l=>groveStripTitlePrefix(l,titleText));
 const detailLines=rawLines.filter(l=>!/^不/.test(l)).map(l=>groveStripTitlePrefix(l,titleText));
 const standards=rawLines.length?`<ul class="grove-standards">${detailLines.map((l,i)=>`<li data-detail-line="${i}">${esc(l)}</li>`).join('')}</ul>`:'<p class="grove-unclear">完成标准未提供，待补充</p>';
 // 「不做什么」：原文里以「不」开头的完整否定句单独成节（数学“第4题不做”这类），不与要求混排；不进 ul.grove-standards。
 const negHTML=negLines.length?`<section class="grove-card grove-detail-neg"><h3>不做什么</h3><ul class="grove-neg-list">${negLines.map(l=>`<li>${esc(l)}</li>`).join('')}</ul></section>`:'';
 const plan=grovePlanLines(r);
 const d=groveDay||data.today,wd='日一二三四五六'[new Date(d+'T12:00:00').getDay()],dateLabel=groveShort(d)+' 周'+wd;
 const sourceRefs=(originals||pendingOriginals)?`<span class="grove-detail-refs">${originals}${pendingOriginals}</span>`:'';
 const completeBits=[r.complete_words?`<p>${esc(r.complete_words)}</p>`:'',
  (!t.agenda?.due_on&&t.due&&t.due!=='无明确截止'&&t.due!==t.agenda?.due_unproven)?`<p class="small muted">原日期要求：${esc(t.due)}</p>`:'',
  t.school_completion_needs_review?'<p class="note" data-school-completion-review>原要求已完成；更正后是否需补做、是否已完成，待家长核对。</p>':''].filter(Boolean).join('');
 // 来源消息：只列发送人/来源/这条消息自己的发送时刻，原文点“看原消息”在既有弹窗里读，不在这里重写。
 // 时刻只读p自己的time；未知如实写待核对，不借事项published_at或另一条来源。
 const pubs=(r.publications||[]).filter(p=>p&&p.ref&&p.pending!==true);
 const srcTime=p=>{const t=String(p.time||'').trim();return t?t.slice(0,16).replace('T',' '):'发送时间待核对'};
 const sourcesSection=pubs.length?`<section class="grove-card grove-sources"><h3>来源消息</h3><ul class="grove-src-list">${pubs.map(p=>`<li><span class="grove-src-who">${esc(String(p.sender||'').trim()||'发言人未记录')}</span><span class="grove-src-meta">${esc([String(p.source_name||'').trim(),srcTime(p)].filter(Boolean).join(' · '))}</span><button type="button" data-grove-src-ref="${esc(p.ref)}" data-grove-src-child="${esc(childID||'')}" data-source-open="${esc(p.ref)}">看原消息</button></li>`).join('')}</ul></section>`:'';
 const checkupBtn=open&&checkupEligible(r)?`<button type="button" class="grove-checkup-start" data-checkup-start="${esc(r.id)}">核对这份作业</button>`:'';
 const itemActions=`<div class="grove-detail-bar">${primary}${checkupBtn}${open?`<button type="button" data-grove-complete="${esc(t.id)}" data-mark-complete="${esc(t.id)}">标记完成</button>`:''}</div>`;
 const closeBtn='<button type="button" class="grove-detail-close" data-grove-detail-close aria-label="关闭详情">✕</button>';
 return back+closeBtn
  +`<header class="grove-detail-hd"><p class="grove-crumb">${esc([dateLabel,r.subject].filter(Boolean).join(' · '))}</p>`
  +`<h2 class="grove-h grove-detail-title" data-detail-title="${esc(r.id)}" aria-label="${esc(r.title)}">${(()=>{const full=String(r.title||'').trim(),pre=full.endsWith(titleText)?full.slice(0,full.length-titleText.length):'';return pre?`<span class="grove-hide">${esc(pre)}</span>`:''})()}${esc(titleText)}</h2>`
  +((groveSource(r)||r.origin_label)?`<p class="grove-detail-source">${esc([groveSource(r)&&groveSource(r)+' 发布',r.origin_label,groveSpanSummary(r)].filter(Boolean).join(' · '))}</p>`:'')
  +(facts||sourceRefs?`<div class="grove-detail-meta">${facts?`<div class="grove-facts grove-detail-badges">${facts}</div>`:''}${sourceRefs}</div>`:'')
  +'</header><div class="grove-detail-body">'
  +groveTimelineHTML(r)
  +workGapNote
  +(groveWhen[r.when]?`<p class="grove-when" data-grove-when="${esc(r.when)}">这一项${groveWhen[r.when]}，不算这一天要交的作业。</p>`:'')
  +`<section class="grove-card grove-steps"><h3>要做什么</h3>${standards}</section>`
  +negHTML
  +(completeBits?`<section class="grove-card grove-detail-standard"><h3>完成标准</h3>${completeBits}</section>`:'')
  +(plan.length?`<section class="grove-card grove-plan-card" data-grove-plan-lines data-family-plan="1"><h3>${esc(grovePlanLabel(r))}</h3><ul class="grove-plan-list">${plan.map(l=>`<li>${esc(l)}</li>`).join('')}</ul></section>`:'')
  +groveProgressSectionHTML(r)
  +groveFollowUpsSectionHTML(r)
  +(r.same_affair?.state==='uncertain'&&r.same_affair.note?`<p class="grove-unclear" role="note" data-same-affair="uncertain">${esc(r.same_affair.note)}</p>`:'')
  +groveVersionHTML(r.version)
  +sourcesSection
  +`<section class="grove-card grove-materials" data-grove-materials="${esc(t.id)}" aria-live="polite">${groveMaterialsHTML(t.id)}</section>`
  +(homework?`<div class="grove-actions grove-print">${open?`<button data-homework-print="${esc(t.id)}" data-print-intent="original">打印原卷</button><button data-homework-print="${esc(t.id)}" data-print-intent="reference">打印家长参考</button>`:''}<p class="small muted">打印先在确认里核对依据和所选资料，确认后才排队。</p></div>`:'')
  +`<section class="grove-card grove-detail-feedback"><h3>反馈与订正</h3>${taskProgressHTML(t)}${t.update?.note?`<p class="feedback task-feedback-summary">${esc(t.update.note)}</p>`:''}${history?`<ul class="grove-history">${history}</ul>`:'<p class="small muted grove-empty-line">还没有反馈；照片可以不交，写几句文字也成。</p>'}</section>`
  +`<details class="grove-more"><summary>更多操作</summary><div class="tasktools">${more}</div></details>`
  +'</div>'
  +itemActions;
}

function groveSelect(id,user){
 if(user)groveOpenCancel();  // the parent's own newer selection: a pending upcoming open (groveOpenOn) is no longer theirs
 const changed=id!==groveSelected;
 groveSelected=id;groveScope=groveScopeOf(groveView(),id);groveDetailOpen=true;
 if(user&&changed&&!history.state?.grove)history.pushState({grove:id},'',location.pathname+location.search);
 groveShowDetail();
}
// 明后天卡片：沿原事项准确ID与它已存的准确日期读那天现有的 GET /api/day（groveLoadDay 核同一孩子、同一天的回执），同一原ID
// 在那天清单里才换到那天并打开它的完整原详情。读失败、超时或那天没有这条原ID：当前孩子、当前这天的列表和已选事项都不动，
// 只在这张卡下说明，可再点；迟到的回执（已点了别的、换了孩子或换了天）什么也不打开。从不按标题找另一件事。
async function groveOpenOn(id,day){
 const child=currentChild()?.id,from=groveDay,want={child,id,day};groveOpenWant=want;groveOpenNote=null;
 const key=child+'/'+day,has=()=>{const v=day===data.today?groveToday():groveDays.get(key);return Array.isArray(v?.groups)&&groveRows(v).some(r=>r.id===id)};
 if(!has()&&day!==data.today)await groveLoadDay(day,true);  // a cached day without this ID is read again: 再点 is a real retry
 if(groveOpenWant!==want||page!=='home'||currentChild()?.id!==child||groveDay!==from)return;
 groveOpenWant=null;
 if(!has()){
  groveOpenNote={child,from,id,day,text:(day===data.today?'':groveDays.get(key)?.error)||'那天的清单里没有读到这件事；当前清单未更改，可以再点一次。'};
  if(page==='home')render();return;
 }
 groveDay=day===data.today?'':day;groveSelected='';groveScope='open';groveDetailOpen=false;groveLearningFocus=null;render();groveSelect(id,true);
}
// 待打开的明后天原事项只属于发起它的那一下：家长之后的任何点击（选别的事项、关闭详情、换集合/列表/日历/错题本、离开首页）、Esc、
// 浏览器后退或另一次真正的选择都让它作废，迟到的回执不换天也不打开；再点那张卡才是新的一次。重绘和读取完成从不调用它。
function groveOpenCancel(){groveOpenWant=null}
// Build 318：点卡片只打开浮层，列表 DOM/尺寸/滚动位置一律不动（用户抱怨“形变”的根因）。
function groveShowDetail(){
 const root=document.querySelector('.grove3');if(!root)return;
 const d=document.getElementById('groveDetail');if(!d)return;
 if(d.dataset.groveRendered!==String(groveSelected)){
  const r=groveRows(groveView()).find(x=>x.id===groveSelected);
  d.innerHTML=groveDetailHTML(r);d.dataset.groveRendered=String(groveSelected);groveLoadMaterialsFor(r);
 }
 root.classList.add('is-detail');root.dataset.view='detail';
 const bd=root.querySelector('.grove-detail-backdrop');if(bd)bd.hidden=false;
 groveSyncSelection();
 d.focus({preventScroll:true});
}
function groveLoadMaterialsFor(r){if(r?.task_id)requestAnimationFrame(()=>groveLoadMaterials(r.task_id))}
function groveCloseDetail(){
 const root=document.querySelector('.grove3');if(!root)return;
 groveDetailOpen=false;root.classList.remove('is-detail');root.dataset.view='list';
 const bd=root.querySelector('.grove-detail-backdrop');if(bd)bd.hidden=true;
 groveSyncSelection();
}
function groveSyncSelection(){
 for(const row of document.querySelectorAll('.grove3 .grove-row')){const on=row.dataset.subjectItem===groveSelected;row.classList.toggle('is-selected',on);const b=row.querySelector('[data-grove-open]');if(b)b.setAttribute('aria-pressed',String(on))}
}
document.addEventListener('click',e=>{
 groveOpenCancel();  // every newer click supersedes a pending upcoming open; clicking such a card below starts its own again
 const closeDetail=e.target.closest('[data-grove-detail-close]');if(closeDetail){groveCloseDetail();if(history.state?.grove)history.back();return}
 const open=e.target.closest('[data-grove-open]');if(open){const on=open.dataset.groveOpenDay||'';if(on&&on!==(groveDay||data.today)){groveOpenOn(open.dataset.groveOpen,on);return}groveSelect(open.dataset.groveOpen,true);return}
 // Switching the part only shows another list: no re-render, so the selected row's detail and any unsaved input there stay.
 const part=e.target.closest('[data-grove-scope]');if(part){const next=part.dataset.groveScope;if(next!==groveScope){groveScope=next;render()}return}
 const goto=e.target.closest('[data-progress-goto]');
 // 从原作业进学习进展只看这份作业：记下是哪个孩子的作业；之前的科目/记录日筛选清掉，这份作业的原错题不会被它挡住，点“全部”就是完整列表。
 if(goto){const sec=e.target.closest('[data-detail-progress]'),taskId=sec?.dataset.progressTask||'',taskTitle=sec?.dataset.progressTaskTitle||'',cid=currentChild()?.id||'';groveLearningFocus=goto.dataset.progressGoto==='learning'&&taskId?{task_id:taskId,task_title:taskTitle,child_id:cid}:null;if(groveLearningFocus)groveLearningFilter={child:cid,subject:'',day:''};groveTab=goto.dataset.progressGoto;groveDetailOpen=false;render();return}
 if(e.target.closest('[data-learning-focus-clear]')){groveLearningFocus=null;render();return}
 const jump=e.target.closest('[data-learning-add],[data-learning-back],[data-wrong-add],[data-wrong-back]');
 if(jump){const isWrong=jump.hasAttribute('data-wrong-add')||jump.hasAttribute('data-wrong-back');groveLearningGo(jump.hasAttribute('data-learning-add')||jump.hasAttribute('data-wrong-add'),isWrong?'wrong':'progress');return}
 if(e.target.closest('[data-motivation-jump]')){groveLearningGo(true,'motivation');return}
 if(e.target.closest('[data-motivation-goto]')){groveLearningFocus=null;groveTab='learning';groveDetailOpen=false;grovePendingEntryFocus='motivation';render();return}
 const motPref=e.target.closest('[data-mot-pref-key]');
 if(motPref&&!motPref.disabled){groveSaveMotivationPref(motPref.dataset.motPrefKey,motPref.dataset.motPrefVal,motPref);return}
 const speakBtn=e.target.closest('[data-speak-word]');
 if(speakBtn){groveSpeakWord(speakBtn.dataset.speakWord,speakBtn.dataset.speakSlow==='1');return}
 const presetBtn=e.target.closest('[data-assistant-preset]');
 if(presetBtn&&!groveAssistant.busy){groveAssistant.input=presetBtn.dataset.assistantPreset||'';groveAskAssistant(groveAssistant.input);return}
 if(e.target.closest('[data-assistant-clear]')){groveAssistant={input:'',busy:false,confirming:false,reply:null,confirmedMsg:'',error:''};render();return}
 if(e.target.closest('[data-assistant-confirm]')&&!groveAssistant.confirming){groveConfirmAssistant();return}
 const quick=e.target.closest('[data-quick-entry]');
 if(quick){const kind=quick.dataset.quickEntry==='wrong'?'wrong':'progress';groveLearningFocus=null;groveTab=kind==='wrong'?'wrong':'learning';groveDetailOpen=false;grovePendingEntryFocus=kind;render();return}
 const tab=e.target.closest('[data-grove-tab]');if(tab){groveLearningFocus=null;groveTab=tab.dataset.groveTab;groveDetailOpen=false;render();return}
 const recog=e.target.closest('[data-grove-recognize]');if(recog){const card=recog.closest('[data-wrong-record]'),host=card?.querySelector('[data-grove-fix-host]');if(host)window.FamilyWrongReview?.openFixInline?.(host,Number(recog.dataset.groveRecognize),card.dataset.wrongState||'');return}
 const pick=e.target.closest('[data-grove-day],[data-grove-week]');
 if(pick){const day=pick.dataset.groveDay||calendarAdd(groveDay||data.today,+pick.dataset.groveWeek);groveDay=day===data.today?'':day;groveSelected='';groveScope='open';groveDetailOpen=false;groveLearningFocus=null;render();if(groveDay)groveLoadDay(groveDay);return}
 const again=e.target.closest('[data-grove-day-retry]');if(again){groveLoadDay(groveDay,true);return}
 if(e.target.closest('[data-grove-back]')){groveCloseDetail();if(history.state?.grove)history.back();return}
 const retry=e.target.closest('[data-grove-materials-retry]');if(retry)groveLoadMaterials(retry.dataset.groveMaterialsRetry,true);
 if(e.target.closest('[data-grove-learning-group-toggle]')){groveLearningGroup=groveLearningGroup==='task'?'subject':'task';render();return}
 const rem=e.target.closest('[data-wrong-remediate]');
 if(rem&&!rem.disabled){groveStartRemediation(Number(rem.dataset.wrongRemediate),rem);return}
 const sched=e.target.closest('[data-wrong-schedule]');
 if(sched&&!sched.disabled){groveScheduleReview(sched);return}
 const deferBtn=e.target.closest('[data-review-defer],[data-review-complete]');
 if(deferBtn&&!deferBtn.disabled){groveUpdateDueReview(deferBtn.dataset.reviewDefer||deferBtn.dataset.reviewComplete,deferBtn.hasAttribute('data-review-complete')?'complete':'defer',deferBtn);return}
 const diagBtn=e.target.closest('[data-grove-diagnose]');
 if(diagBtn&&!diagBtn.disabled){groveRunSubjectDiagnosis(diagBtn.dataset.groveDiagnose,diagBtn);return}
});
document.addEventListener('input',e=>{
 const inp=e.target.closest('[data-assistant-input]');
 if(inp)groveAssistant.input=inp.value;
});
document.addEventListener('submit',e=>{
 const form=e.target.closest('[data-assistant-form]');
 if(!form)return;
 e.preventDefault();
 const inp=form.querySelector('[data-assistant-input]');
 const text=(inp?.value||groveAssistant.input||'').trim();
 if(!text){inp?.focus();return}
 groveAssistant.input=text;
 groveAskAssistant(text);
});
async function groveAskAssistant(text){
 const cid=currentChild()?.id;if(!cid||!text||groveAssistant.busy)return;
 groveAssistant.busy=true;groveAssistant.error='';groveAssistant.confirmedMsg='';render();
 try{
  const r=await apiFetch('/api/assistant/ask',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({child_id:cid,text})});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'小助手暂时没听清，请重试');
  groveAssistant.reply=out;
 }catch(err){groveAssistant.error=err.message||'小助手暂时不可用，请重试'}
 finally{groveAssistant.busy=false;render()}
}
async function groveConfirmAssistant(){
 const act=groveAssistant.reply?.confirm_action;if(!act||groveAssistant.confirming)return;
 groveAssistant.confirming=true;groveAssistant.error='';render();
 try{
  const r=await apiFetch('/api/assistant/confirm',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({action:act.action,payload:act.payload,request_key:groveReviewHex()})});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'保存失败，请重试');
  groveAssistant.confirmedMsg=out.message||'已保存。';
  groveAssistant.input='';
  await load();toast(groveAssistant.confirmedMsg);
 }catch(err){groveAssistant.error=err.message||'保存失败，请重试'}
 finally{groveAssistant.confirming=false;render()}
}
async function groveSaveMotivationPref(key,val,btn){
 const cid=currentChild()?.id;if(!cid||!key)return;
 btn.disabled=true;
 try{
  const r=await apiFetch('/api/motivation/profile',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({child_id:cid,[key]:val})});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'偏好暂未保存');
  await load();toast('已更新孩子成长动力偏好');
 }catch(err){toast(err.message||'保存偏好失败，请重试')}
 finally{if(btn.isConnected)btn.disabled=false}
}
function groveReviewHex(){const bytes=new Uint8Array(16);if(typeof crypto!=='undefined'&&crypto.getRandomValues)crypto.getRandomValues(bytes);else for(let i=0;i<16;i++)bytes[i]=Math.floor(Math.random()*256);return [...bytes].map(x=>x.toString(16).padStart(2,'0')).join('')}
async function groveStartRemediation(recordId,btn){
 const cid=currentChild()?.id;if(!cid||!recordId)return;
 const prev=btn.textContent;btn.disabled=true;btn.textContent='正在准备短引导…';
 try{
  const r=await apiFetch('/api/wrong/remediate',{method:'POST',signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({child_id:cid,record_id:recordId,request_key:crypto.randomUUID()})});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'短引导草稿暂未生成');
  const sid=out.session_id||out.session?.id;
  if(sid&&window.FamilyGuided?.openSession){await window.FamilyGuided.openSession(sid);toast(out.reused?'已打开上次准备好的短引导':'已生成短引导草稿，核对后可分享给孩子')}
  else{page='learning';render();toast('短引导草稿已准备好，可在“一起学习”中打开')}
 }catch(err){toast(err.message||'短引导准备失败，请重试')}
 finally{if(btn.isConnected){btn.disabled=false;btn.textContent=prev}}
}
async function groveScheduleReview(btn){
 const cid=currentChild()?.id,recordId=Number(btn.dataset.wrongSchedule),days=Number(btn.dataset.scheduleDays)||7,basis=btn.dataset.wrongBasis||'';
 if(!cid||!recordId||!basis)return;
 const targetDay=calendarAdd(data.today,days),rawTitle='家庭复习：'+(btn.dataset.wrongTitle||'原错题');
 const title=Array.from(rawTitle).length>200?Array.from(rawTitle).slice(0,199).join('')+'…':rawTitle;
 const prev=btn.textContent;btn.disabled=true;btn.textContent='正在安排…';
 try{
  const body={id:groveReviewHex(),version:0,child_ids:[cid],title,category:'study',day:targetDay,start_time:'',end_time:'',location:'',note:`间隔 ${days} 天复测提醒；家长安排，不替代老师作业。`,status:'confirmed',repeat:'none',until:'',
   review:{child_id:cid,record_id:recordId,topic_id:'',task_id:btn.dataset.wrongTaskId||'',basis}};
  const r=await apiFetch('/api/calendar/save',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify(body)});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'复习安排暂未保存');
  groveScheduledDays.set(cid+':'+recordId,targetDay);
  await load();toast(`已安排 ${targetDay} 家庭复习`);
 }catch(err){toast(err.message||'安排失败，请重试')}
 finally{if(btn.isConnected){btn.disabled=false;btn.textContent=prev}}
}
async function groveUpdateDueReview(eventId,mode,btn){
 const view=groveView(),item=(view?.due_reviews||[]).find(x=>x.id===eventId);if(!item)return;
 const nextDay=mode==='defer'?calendarAdd(data.today,1):item.day,nextStatus=mode==='complete'?'completed':item.status;
 const rev=item.review||{};
 const prev=btn.textContent;btn.disabled=true;btn.textContent=mode==='complete'?'正在确认…':'正在顺延…';
 try{
  const body={id:item.id,version:item.version,child_ids:item.child_ids,title:item.title,category:item.category||'study',day:nextDay,start_time:item.start_time||'',end_time:item.end_time||'',location:item.location||'',note:item.note||'',status:nextStatus,repeat:'none',until:'',
   review:{child_id:rev.child_id,record_id:rev.record_id,topic_id:rev.topic_id||'',task_id:rev.task_id||'',basis:rev.basis}};
  const r=await apiFetch('/api/calendar/save',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify(body)});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'更新未保存，请刷新核对');
  await load();toast(mode==='complete'?'已记下完成这次家庭复习；是否记复测由你决定':`已顺延到明天（${nextDay}）`);
 }catch(err){toast(err.message||'更新失败，请重试')}
 finally{if(btn.isConnected){btn.disabled=false;btn.textContent=prev}}
}
async function groveRunSubjectDiagnosis(subjectName,btn){
 const cid=currentChild()?.id;if(!cid||!subjectName)return;
 const prev=btn.textContent;btn.disabled=true;btn.textContent='正在汇总错因…';
 try{
  const r=await apiFetch('/api/diagnosis/run',{method:'POST',signal:AbortSignal.timeout(120000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({child_id:cid,subject:subjectName})});
  const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.error||'暂时无法汇总诊断，原错题保留');
  await load();toast(`${subjectName}错因线索已更新（仅供家长参考）`);
 }catch(err){toast(err.message||'汇总诊断未成功，原错题保留')}
 finally{if(btn.isConnected){btn.disabled=false;btn.textContent=prev}}
}
window.addEventListener('popstate',()=>{groveOpenCancel();if(groveDetailOpen&&!history.state?.grove)groveCloseDetail()});
function todayTasksHTML(){
 const r=data.today_calendar;if(!Array.isArray(r?.inbox))return taskInboxHTML();
 if(!groveToday())return todayTasksLegacyHTML();  // 旧后台或投影失败：保持原回退
 if(groveStamp!==data){groveStamp=data;groveMaterials.clear();groveDays.clear()}
 const day=groveDay||data.today,view=groveView(),mode=groveMode();
 if(!view){const state=groveDays.get(currentChild()?.id+'/'+day);if(!state)setTimeout(()=>groveLoadDay(day));
  return `<div class="grove grove3" data-view="list" data-tab="calendar" data-layout="${mode}"><section class="grove-board" aria-labelledby="groveListTitle">`
   +`<header class="grove-list-head grove-bar"><div class="grove-bar-main"><div class="grove-bar-title"><h1 id="groveListTitle" class="grove-bar-h">当天清单</h1><p class="grove-bar-sub">${esc(day)}</p></div></div></header>`
   +`<div class="grove-board-scroll"><div class="grove-cal">${groveTabsHTML(groveToday())}${groveWeekHTML(null,day)}</div>`
   +(state?.error?`<p class="error" role="alert" data-grove-day-error>${esc(state.error)}</p><button type="button" data-grove-day-retry>重新读取这一天</button>`:'<p class="small muted" role="status" data-grove-day-loading>正在读取这一天…</p>')+'</div></section>'
   +`<section class="grove-detail" id="groveDetail" tabindex="-1" aria-label="所选事项"></section></div>`;
 }
 const rows=groveRows(view),part=k=>(view[k]||[]).flatMap(g=>g.items||[]);
 // 宽屏自动选中“今天要做”的第一条；窄屏只在用户点过之后才打开详情。
 const shown=groveScope!=='open'&&part(groveScope).length?part(groveScope):part('groups');
 if(!rows.some(x=>x.id===groveSelected)){groveSelected='';groveDetailOpen=false}
 const selected=rows.find(x=>x.id===groveSelected),c=view.counts||{};
 setTimeout(()=>{revealTaskLink();revealRecordTopic();if(selected?.task_id)groveLoadMaterials(selected.task_id)});
 const matches=x=>(x.child_ids||[x.child_id]).includes(currentChild()?.id);
 const sources=currentSources().filter(s=>matches({child_ids:[s.child_id]}));
 const readGap=sources.some(s=>currentSourceStatus(s)!=='最近读取成功')||!!data.sync_error||(!currentSources().length&&!!data.agent?.last_error);
 const originalGap=sources.some(s=>s.unread_count>0);
 const summary=[`共 ${c.open||0} 项`,`今天要做 ${c.today||0}`,...[['later','以后安排'],['overdue','已过期限'],['earlier','之前安排'],['unknown','日期未写明'],['passed','已过'],['upcoming','即将/待补']].filter(([k])=>c[k]).map(([k,l])=>`${l} ${c[k]}`)].join(' · ');
 const closedItems=(view.closed||[]).flatMap(g=>g.items||[]);
 // Build 318：单列卡片流，不再分栏。已完成卡追加到自己科目组末尾（压灰+勾），组标题与 data-* 保留。
 const closedBySubject=new Map();
 for(const x of closedItems){const k=String(x.subject||'综合事务').trim()||'综合事务';if(!closedBySubject.has(k))closedBySubject.set(k,[]);closedBySubject.get(k).push(x)}
 const groups=[];
 for(const g of view.groups||[]){const key=String(g.subject||'').trim(),items=g.items||[],done=closedBySubject.get(key)||[];closedBySubject.delete(key);
  if(!items.length&&!done.length)continue;
  const all=[...items.filter(x=>!x.closed),...done];
  groups.push(`<section class="grove-subject subject-group" data-subject="${esc(g.subject)}" id="${esc(taskSubjectID(g.subject))}" tabindex="-1"><h2 class="grove-tag">${esc(g.subject)}<span>${esc(groveGroupCount({...g,items:all}))}</span></h2>`
   +`${g.subject===subjectUnknown?'<p class="small muted">原消息没有说明科目；可在事项里补充，未补充也照常保留。</p>':''}<div class="grove-rows homework-child" data-homework-child="${esc(currentChild()?.id)}">${all.map(groveRowHTML).join('')}</div></section>`);
 }
 for(const [k,done] of closedBySubject){if(!done.length)continue;
  groups.push(`<section class="grove-subject subject-group" data-subject="${esc(k)}" tabindex="-1"><h2 class="grove-tag">${esc(k)}<span>已完成 ${done.length}</span></h2><div class="grove-rows homework-child" data-homework-child="${esc(currentChild()?.id)}">${done.map(groveRowHTML).join('')}</div></section>`);
 }
 const groupsHTML=(groups.join('')||'<p class="grove-empty-list">今天没有要做的事，已整理的都在这了。</p>')+groveMaterialLineHTML(view)+groveArchivedLineHTML();
 const undatedItems=(view.undated||[]).flatMap(g=>g.items||[]);
 const cancelled=undatedItems.filter(groveIsCancelled),undatedOther=undatedItems.filter(x=>!groveIsCancelled(x));
 const laterHTML=[...(view.upcoming||[]).map(groveUpcomingCardHTML),...undatedOther.map(x=>groveLaterCardHTML(x,'undated'))].join('');
 const laterCount=(view.upcoming||[]).length+undatedOther.length;
 const upcomingTitles=(view.upcoming||[]).map(x=>x.title||'').filter(Boolean);
 const upcomingSum=upcomingTitles.slice(0,2).join('、')+(upcomingTitles.length>2?` 等 ${upcomingTitles.length} 件`:'');
 const upcomingStrip=(mode!=='phone'&&laterCount&&groveScope==='open')?`<div class="grove-upcoming-strip" data-grove-upcoming><span class="grove-upcoming-count">明后天 ${laterCount} 件</span>${upcomingSum?`<span class="grove-upcoming-sum">${esc(upcomingSum)}</span>`:''}<span class="grove-sr">即将/待补：${esc((view.upcoming||[]).map(x=>[x.day,x.title].filter(Boolean).join(' ')).join('；'))}</span><button type="button" class="grove-upcoming-more" data-grove-day="${esc(calendarAdd(day,1))}" aria-label="看明天">看明天 ›</button></div>`:'';
 const laterSection=(groveScope!=='open'&&laterCount)?`<section class="grove-later-list" data-grove-col="later" aria-label="明后天"><h2 class="grove-tag">明后天<span>${laterCount}</span></h2><div class="grove-rows">${laterHTML}</div></section>`:'';
 const cancelledSection=(groveScope!=='open'&&cancelled.length)?`<section class="grove-later-list is-cancelled-list" id="groveCancelled" data-grove-col="cancelled" aria-label="已取消"><h2 class="grove-tag">已取消<span>${cancelled.length}</span></h2><div class="grove-rows">${cancelled.map(x=>groveLaterCardHTML(x,'cancelled')).join('')}</div></section>`:'';
 const scopeBar=groveScope==='upcoming'?`<div class="grove-scope-bar" data-grove-scope-bar><strong>明后天</strong><span>共 ${laterCount} 件</span><button type="button" data-grove-scope="open">‹ 回今天</button></div>`:'';
 const listHTML=scopeBar+`<div class="grove-stack" data-grove-stack><div class="today-task-groups" id="task-groups" data-grove-scope-list="open"${groveScope==='open'?'':' hidden'}>${groupsHTML}</div>${laterSection}${cancelledSection}</div>`+(mode==='phone'?(groveUpcomingHTML(view)||(laterCount?`<button type="button" class="grove-upcoming grove-upcoming-phone" data-grove-set="later">明后天 ${laterCount} 件 · 查看 ›</button>`:'')):'');
 const doneHTML='';
 const gapHTML=readGap?'<p class="note today-source-gap" role="status">消息读取有缺口，清单可能缺项。<button data-page="sources" data-collection-check>检查最新消息</button></p>':originalGap?'<p class="note today-source-gap">部分消息原件尚未读全。<button data-page="sources">查看消息来源</button></p>':'';
 const errorHTML=(r.source_error?`<p class="error" role="status">${esc(r.source_error)}</p>`:'')+gapHTML+schoolProcessingHTML();
 const addBtn=data.children.filter(x=>x.name===child).map(x=>`<button class="primary grove-add" data-homework-new="${esc(x.id)}">＋ 补录口头作业</button>`).join('');
 // Build 318 A：标题数字 = 清单行数字 = 已完成分母 = 主列表实际渲染的卡片数（今天要做 + 已完成；明后天/已取消另有小节，不混算）。
 const openCards=(view.groups||[]).reduce((n,g)=>n+((g.items||[]).filter(x=>!x.closed)).length,0);
 const renderedCards=openCards+closedItems.length;
 const doneN=c.closed||0,totalN=renderedCards,pct=totalN?Math.round(doneN*100/totalN):0;
 const weekday='日一二三四五六'[new Date(day+'T12:00:00').getDay()],heroDate=groveShort(day)+' 周'+weekday;
 const summaryLine=[day===data.today?day+' 今天':day,`共 ${renderedCards} 项`,...(laterCount?[`明后天 ${laterCount}`]:[]),...(cancelled.length?[`已取消 ${cancelled.length}`]:[]),`今天要做 ${openCards}`,...(doneN?[`已完成 ${doneN}`]:[])].join(' · ');
 const legend=`<div class="grove-legend" aria-label="卡片状态图例"><span><i class="grove-legend-dot is-open"></i>未完成</span><span><i class="grove-legend-dot is-done"></i>已完成</span><span><i class="grove-legend-dot is-overdue"></i>过期</span><span><i class="grove-legend-dot is-cancelled"></i>取消</span></div>`;
 const hiddenCount=groveArchivedState().hidden;
 const countLine=`<p class="grove-count-line" data-grove-count>今天要做 · <b>${renderedCards}</b>${doneN?` · 已完成 ${doneN}`:''}${hiddenCount?`<span class="grove-hidden-note" data-grove-hidden>另有 ${hiddenCount} 条等确认暂不显示</span>`:''}</p>`;
 const progressHTML=`<span class="grove-bar-progress"><span class="grove-progress" role="progressbar" aria-valuemin="0" aria-valuemax="${Math.max(totalN,1)}" aria-valuenow="${doneN}" aria-label="一天的完成进度"><i style="width:${pct}%"></i></span></span>`;
 const barTitle=`<div class="grove-bar-title"><h1 id="groveListTitle" class="grove-bar-h">${day===data.today?'今天':'这天'} <strong>${totalN}</strong> 件事</h1><p class="grove-bar-sub">${esc(heroDate)}</p></div>`;
 // 手机：第一行孩子+日期+已完成，第二行标题+细进度；补录/看明天都在底部固定条里，顶部不放按钮（把首卡留在首屏）。
 const bar=mode==='phone'
  ?`<header class="grove-list-head grove-bar is-phone"><div class="grove-bar-kids"><div class="today-controls">${filters()}</div><span class="grove-bar-date">${esc(heroDate)}</span><span class="grove-bar-done">已完成 ${doneN}</span><button type="button" class="grove-bar-later" data-grove-day="${esc(calendarAdd(day,1))}" aria-label="看明天">明天 ${(view.upcoming||[]).length} ›</button></div><div class="grove-bar-main">${barTitle}${progressHTML}${day===data.today?'':`<button type="button" class="grove-quiet grove-bar-daybtn" data-grove-day="${esc(data.today)}">回到今天</button>`}</div><p class="grove-summary grove-sr" data-grove-summary>${esc(summaryLine)}</p></header>`
  :`<header class="grove-list-head grove-bar"><div class="grove-bar-main">${barTitle}<div class="grove-bar-side"><span class="grove-bar-done" title="已完成 / 一共">已完成 ${doneN} / ${totalN}</span>${progressHTML}${addBtn}<button type="button" class="grove-quiet" data-quick-entry="wrong">＋ 记错题</button><button type="button" class="grove-quiet" data-quick-entry="progress">＋ 记进展</button>${day===data.today?`<button type="button" class="grove-quiet" data-grove-day="${esc(calendarAdd(day,1))}">看明天 ›</button>`:`<button type="button" class="grove-quiet" data-grove-day="${esc(data.today)}">回到今天</button>`}</div></div>${legend}<div class="grove-topnav" id="groveTopNav"></div>${countLine}`
   +(mode==='desktop'?'<!--child-filters-->':`<div class="grove-bar-kids"><div class="today-controls">${filters()}</div></div>`)
   +`<p class="grove-summary grove-sr" data-grove-summary>${esc(summaryLine)}</p></header>`;
 // 手机/两列宽度：日历块放清单下方（点 tab 会自动滚到它）；桌面宽放左栏 rail，由 groveAfterRender 注入，不占看板高度。
 const cal=`<div class="grove-cal">${groveTabsHTML(view)}${groveWeekHTML(view,day)}${groveScheduleHTML(view)}</div>`;
 const chips=mode!=='desktop'?`<div class="grove-chips-row" role="group" aria-label="清单集合">${groveSetListHTML(view,true)}</div>`:'';
 const phoneBar='';
 const tabCal=mode==='desktop'?'':`<div class="grove-cal">${groveTabsHTML(view)}</div>`;
 const schedEmpty=!!(view.schedule&&!(view.schedule.lessons||[]).length&&!(view.schedule.plans||[]).length&&!view.schedule_error);
 const chipsAdd=mode==='desktop'?'':`<div class="grove-chips-row" role="group" aria-label="清单范围"><button type="button" class="grove-chip is-add" data-homework-new="${esc(currentChild()?.id)}">＋补录</button><button type="button" class="grove-chip is-add" data-quick-entry="wrong">＋记错题</button><button type="button" class="grove-chip is-add" data-quick-entry="progress">＋记进展</button>${groveSetListHTML(view,true)}${schedEmpty?`<button type="button" class="grove-chip" data-page="calendar">日历 / 导入课表</button>`:''}<span class="grove-chip is-count" data-grove-count>今天要做 · ${renderedCards}</span>${legend}</div>`;
 const phoneCal=mode==='desktop'?'':`<div class="grove-cal-top">${groveTabsHTML(view)}${schedEmpty?'':`<div class="grove-cal-sched">${groveScheduleHTML(view)}</div>`}</div>${schedEmpty?`<div hidden>${groveScheduleHTML(view)}</div>`:''}`;
 const phoneWeek=mode==='desktop'?'':`<div class="grove-cal-bottom">${groveWeekHTML(view,day)}</div>`;
 // 学习进展：已存记录和科目/记录日筛选在先；原“记一笔”录入（同一组件、同一草稿与保存）紧随列表之后，不折叠、不复制、不弹窗。
 // 标题旁“记一笔”和表单前“回列表”（该孩子已有学习记录时才有）只移动视线与光标，见 groveLearningGo。
 const body=groveTab==='wrong'?`${tabCal}<div class="grove-wrongbook" id="groveWrongList" tabindex="-1">${groveWrongHTML(view)}</div>`
   +`<section class="grove-learning-entry" id="groveWrongEntry" tabindex="-1" aria-label="记错题">${(view.wrong||[]).length?'<button type="button" class="grove-quiet grove-learning-back" data-wrong-back><span aria-hidden="true">↑</span> 回列表</button>':''}<div class="grove-manual" data-grove-manual-root data-kind="wrong"></div></section>`
  :groveTab==='learning'?`${tabCal}<div class="grove-learning-list" id="groveLearningList" tabindex="-1" aria-label="已存的学习记录">${groveLearningHTML(view)}</div>`
   +groveMotivationPanelHTML(view)
   +`<section class="grove-learning-entry" id="groveLearningEntry" tabindex="-1" aria-label="记一笔">${view.learning?.subjects?.length?'<button type="button" class="grove-quiet grove-learning-back" data-learning-back><span aria-hidden="true">↑</span> 回列表</button>':''}<div class="grove-manual" data-grove-manual-root data-kind="progress"></div></section>`
  :`${groveDeepNoticeHTML()}${mode==='desktop'?'':errorHTML}${mode==='desktop'?'':chipsAdd}${phoneCal}${mode==='desktop'?errorHTML:''}${groveAssistantHTML()}${groveMotivationGuardHTML(view)}${groveDueReviewsHTML(view)}${upcomingStrip}${listHTML}${mode==='desktop'?'':phoneWeek}`;
 const otherBar=groveTab==='wrong'||groveTab==='learning'
  ?`<header class="grove-list-head grove-bar"><div class="grove-bar-main"><div class="grove-bar-title"><h1 id="groveListTitle" class="grove-bar-h">${groveTab==='wrong'?'错题本':'学习进展'}</h1><p class="grove-bar-sub">${groveTab==='wrong'?'该孩子全部错题，按科目；订正后仍保留原题与原作业。':'按科目看原错题、知识点线索与再试；线索不等于掌握。'}</p></div><div class="grove-bar-side grove-learning-side">${groveTab==='wrong'?'<button type="button" class="primary grove-add" data-wrong-add aria-controls="groveWrongEntry"><span aria-hidden="true">＋</span> 记错题</button>':'<button type="button" class="grove-quiet" data-motivation-jump aria-controls="groveMotivationPanel">成长动力</button><button type="button" class="primary grove-add" data-learning-add aria-controls="groveLearningEntry"><span aria-hidden="true">＋</span> 记一笔</button>'}</div></div><p class="grove-summary grove-sr" data-grove-summary>${esc(day)}</p></header>`
  :bar;
 // Wide windows: the week spans the window above the board and the detail (r306 full-width top), not a narrow left rail.
 return (mode==='desktop'?`<div class="grove-weektop" data-grove-weektop>${groveWeekHTML(view,day)}</div>`:'')+`<div class="grove grove3" data-view="${groveDetailOpen?'detail':'list'}" data-tab="${esc(groveTab)}" data-layout="${mode}">`
  +`<section class="grove-board" aria-labelledby="groveListTitle">${otherBar}<div class="grove-board-scroll">${body}</div></section>`
  +`<section class="grove-detail" id="groveDetail" tabindex="-1" aria-label="所选事项">${groveDetailHTML(selected)}</section>`
  +`<div class="grove-detail-backdrop" data-grove-detail-close hidden></div>`
  +`<section class="grove-checkup" id="groveCheckup" tabindex="-1" aria-label="核对这份作业" data-step="photos" hidden></section>`
  +`<div class="grove-checkup-backdrop" data-checkup-close hidden></div>`
  +`<section class="grove-archived-panel" id="groveArchived" tabindex="-1" aria-label="已自动收起的旧消息"${groveArchivedOpen?'':' hidden'}>${groveArchivedOpen?groveArchivedPanelHTML():''}</section>`
  +`<div class="grove-archived-backdrop" data-archived-close${groveArchivedOpen?'':' hidden'}></div>`
  +phoneBar+'</div>';
}

function todayTasksLegacyHTML(){
 const r=data.today_calendar;if(!Array.isArray(r?.inbox))return taskInboxHTML();
 const matches=x=>(x.child_ids||[x.child_id]).includes(currentChild()?.id);
 const reviewDue=x=>x.kind==='task'&&data.tasks.some(t=>t.id===x.task_id&&taskReviewDue(t));
 const items=todayViewItems()||taskInboxItems().filter(x=>!x.closed&&x.kind!=='event'&&x.agenda.box!=='wish'&&(!x.agenda.published_on||x.agenda.published_on<=data.today)&&(!x.agenda.scheduled_on||x.agenda.scheduled_on<=data.today||x.agenda.due_on||reviewDue(x))).sort(todayTaskOrder);
 setTimeout(revealTaskLink);
 const sources=currentSources().filter(s=>matches({child_ids:[s.child_id]}));
 const readGap=sources.some(s=>currentSourceStatus(s)!=='最近读取成功')||!!data.sync_error||(!currentSources().length&&!!data.agent?.last_error);
 const originalGap=sources.some(s=>s.unread_count>0);
 const plans=(r.timetables||[]).filter(matches).map(t=>calendarTimetableHTML(t,{open:true})).join('')+(r.events||[]).filter(x=>matches(x)&&!['cancelled','completed'].includes(x.status)).map(calendarEventHTML).join('');
 return `<header class="today-heading"><div><h1>今天</h1><p>${esc(data.today)}</p></div><div class="toolbar">${data.children.filter(c=>c.name===child).map(c=>`<button class="primary" data-homework-new="${esc(c.id)}">＋ 记${esc(c.name)}的作业</button>`).join('')}</div></header>${r.source_error?`<p class="error" role="status">${esc(r.source_error)}</p>`:''}${readGap?'<p class="note today-source-gap" role="status">消息读取有缺口，作业可能缺项。<button data-page="sources" data-collection-check>检查最新消息</button></p>':originalGap?'<p class="note today-source-gap">部分消息原件尚未读全。<button data-page="sources">查看消息来源</button></p>':''}${schoolProcessingHTML()}<div class="today-controls">${filters()}</div><p class="small muted today-subject-note">各科按今天、逾期、以后、日期待定排列；未完成事项保留原日期，没有反馈不等于没做。</p><div class="today-task-groups" id="task-groups">${taskGroupsHTML(items,true)}</div><section id="today-courses" class="card agenda-group task-list today-plans"><h2>今日课程与安排</h2>${plans||'<p class="small muted">当天课表尚未提供。</p><button data-page="calendar">查看日历 / 导入课表</button>'}</section><details class="today-extra"><summary>其他记录与计数说明</summary><button data-new-task="yes">记其他事项</button><p class="small muted">事项按科目分区，作业和要办的事都保留原期限；未填日期不算今天到期。</p></details>`;
}
async function calendarRead(){
 const start=calendarState.week,end=calendarAdd(start,6),range=start+'/'+end;
 if(calendarState.loading||calendarState.range===range&&calendarState.result&&!calendarState.dirty)return;
 const seq=++calendarState.sequence;calendarState.controller?.abort();const controller=new AbortController();calendarState.controller=controller;calendarState.loading=true;calendarState.error='';
 const timer=setTimeout(()=>controller.abort(),20000);
 const paint=()=>{if(page==='calendar'&&calendarState.visible&&$('#calendarAgenda')){
  const pane=$('#calendarAgenda'),active=document.activeElement,ref=active?.closest?.('[data-query-target]')?.dataset.queryTarget;
  pane.innerHTML=calendarAgendaHTML();pane.setAttribute('aria-busy',String(calendarState.loading));calendarRevealDay();
  if(ref&&!active.isConnected&&!document.querySelector('dialog[open]')){const target=[...pane.querySelectorAll('[data-query-target]')].find(x=>x.dataset.queryTarget===ref);if(target){target.tabIndex=-1;target.focus({preventScroll:true})}}
 }};paint();
 try{const r=await apiFetch('/api/calendar?start='+start+'&end='+end,{signal:controller.signal}),result=await r.json();if(!r.ok)throw Error(result.error||'读取日历失败');if(!Array.isArray(result.events)||!Array.isArray(result.timetables))throw Error('日历资料格式无法读取，请重试');if(seq!==calendarState.sequence||start!==calendarState.week)return;calendarState.result=result;calendarState.range=range;calendarState.dirty=false;
 }catch(err){if(seq!==calendarState.sequence)return;calendarState.error=err.name==='AbortError'?'读取超时，请稍后重试。':['TypeError','SyntaxError'].includes(err.name)?'暂时无法读取，请检查登录或连接后重试。':err.message;
 }finally{clearTimeout(timer);if(seq===calendarState.sequence){calendarState.loading=false;paint()}}
}
function wireCalendar(){if(!calendarState.error)calendarState.reading=calendarRead();calendarRevealDay()}
function calendarSyncOpen(){
 const address=new URL(endpoint('/calendar.ics'),location.href),secure=address.protocol==='https:';
 address.username='';address.password='';calendarSyncVersion++;
 $('#calendarSyncURL').value=secure?address.href:'';$('#calendarSyncAddress').hidden=!secure;$('#calendarSyncCopy').disabled=!secure;$('#calendarSyncHelp').open=false;
 $('#calendarSyncStatus').textContent=secure?'复制地址后，在手机日历中添加订阅。':'请从已登录的 HTTPS 家庭入口打开，再获取手机订阅地址。';
 $('#calendarSyncDialog').showModal();
}
async function calendarSyncCopy(){
 const field=$('#calendarSyncURL'),button=$('#calendarSyncCopy'),dialog=$('#calendarSyncDialog'),version=calendarSyncVersion;
 if(button.disabled||!field.value)return;
 button.disabled=true;$('#calendarSyncStatus').textContent='正在复制…';
 try{await navigator.clipboard.writeText(field.value);if(dialog.open&&version===calendarSyncVersion)$('#calendarSyncStatus').textContent='已复制。请到手机日历添加订阅。'}
 catch{if(dialog.open&&version===calendarSyncVersion){field.focus();field.select();field.setSelectionRange(0,field.value.length);$('#calendarSyncStatus').textContent='未能自动复制，已选中地址。请长按或使用复制快捷键，手动复制。'}}
 finally{if(version===calendarSyncVersion)button.disabled=false}
}
$('#calendarSyncCopy').onclick=calendarSyncCopy;
$('#calendarSyncDialog').addEventListener('close',()=>calendarSyncVersion++);
function calendarNavigate(day){calendarJump++;calendarInvalidate();calendarState.week=calendarMonday(day);calendarState.day=day;page='calendar';render()}
function calendarUUID(){return crypto.randomUUID?crypto.randomUUID().replaceAll('-',''):[...crypto.getRandomValues(new Uint8Array(16))].map(n=>n.toString(16).padStart(2,'0')).join('')}
function calendarOpen(event=null,preset={}){
 if(calendarSaving||occurrenceSaving)return false;
 if(occurrencePending){$('#calendarOccurrenceDialog').showModal();return false}
 if(calendarPending){$('#calendarDialog').showModal();return false}
 calendarRememberDraft();calendarDraftContext=null;
 document.getElementById?.('calendarDraftDetails')?.remove();document.getElementById?.('calendarDraftSchedule')?.remove();
 const e=event||{id:calendarUUID(),version:0,child_ids:currentChild()?[currentChild().id]:[],title:'',category:'activity',day:calendarState.day||data.today,start_time:'',end_time:'',location:'',note:'',status:'tentative',repeat:'none',until:'',...preset};
 const f=$('#calendarForm');f.reset();for(const k of ['id','version','title','category','start_time','end_time','location','note','status','repeat','until'])f.elements[k].value=e[k]??'';f.elements.day.value=e.series_day||e.day;f.elements.id.value=e.series_id||e.id;f.elements.start_time.value=e.series_start_time??e.start_time;f.elements.end_time.value=e.series_end_time??e.end_time;
 const days=e.repeat_days||[];calendarWeekdaysChosen=e.repeat==='weekly'&&days.length>0;const weekday=new Date((e.series_day||e.day||data.today)+'T12:00:00Z').getUTCDay()||7;for(const input of f.querySelectorAll('[name=repeat_weekday]'))input.checked=(e.repeat==='weekly'&&days.length?days:[weekday]).includes(Number(input.value));f.elements.repeat_monthdays.value=e.repeat==='monthly'?days.join('、'):'';$('#calendarExtraRows').innerHTML=(e.extra_times||[]).map((slot,n)=>calendarExtraHTML(slot,n,e.id===e.series_id+'.'+slot.id)).join('');
 $('#calendarChildChoices').innerHTML=data.children.map(c=>`<label><input type="checkbox" name="child_ids" value="${esc(c.id)}" ${(e.child_ids||[]).includes(c.id)?'checked':''}><span>${esc(c.name)}</span></label>`).join('');
 $('#calendarDialogTitle').textContent=event?'编辑安排':'写下一个安排';$('#calendarEditNote').textContent=event?.review?'家庭复习：改期、取消或完成只改这条复习，不改老师作业；原错题与知识点关联保持不变。':event&&event.repeat!=='none'?'修改未单独处理的重复日期；已单独改期、完成或取消的记录保留。':'可以先暂定，和孩子商量后再确定。';$('#calendarFormError').textContent='';$('#calendarRetryNote').textContent='';calendarFormLock(false);calendarRepeat();calendarReviewMode(event?.review?e:null);$('#calendarDialog').showModal();const active=$('#calendarExtraRows').querySelector?.('.is-selected-slot');if(active){active.scrollIntoView({block:'center'});active.focus({preventScroll:true})}return true;
}
// A family review edits only its own date, time and status in this same calendar form. Owner, title, kind, place, note and repeat
// rows are hidden, not disabled: their original values still go out unchanged, so the id/version/link and same-request retry hold.
// The review's child, original wrong record, topic and task are shown read-only. Any other event gets the whole form back.
let calendarReviewRows=null;
function calendarReviewMode(e){
 const f=$('#calendarForm');
 // Undo only what review mode itself set (an ordinary event on a form never put in review mode is left exactly as before).
 if(calendarReviewRows){for(const row of calendarReviewRows)row.style.display='';calendarReviewRows=null;document.getElementById?.('calendarReviewContext')?.remove();f.classList.toggle('calendar-review-form',false)}
 if(!e)return;
 calendarReviewRows=['title','category','location','note','repeat'].map(n=>f.elements[n]?.closest('label'))
  .concat([f.querySelector('.calendar-children-field'),$('#calendarUntil'),$('#calendarWeekdays'),$('#calendarMonthdays'),$('#calendarExtraTimes'),$('#calendarRepeatNote')]).filter(Boolean);
 for(const row of calendarReviewRows)row.style.display='none';  // inline: the rows' own display rules would override [hidden]
 f.classList.toggle('calendar-review-form',true);
 const r=e.review,task=r.task_id&&data.tasks.find(t=>t.id===r.task_id),topic=/^知识点：(.+)$/m.exec(e.note||'')?.[1];
 const p=document.createElement('p');p.id='calendarReviewContext';p.className='small calendar-review-context';
 p.innerHTML=`<b>家庭复习</b> · ${esc(calendarNames(e.child_ids))} · 原错题：${esc(r.record_title||'标题读不到')} · 知识点：${esc(topic||'未确认')} · ${task?'原作业：'+esc(task.title):'独立错题，没有原作业'}`;
 $('#calendarFields').prepend(p)}
function calendarDraftMissing(context){const d=context.form||context.draft;return d?[!d.child_ids?.length?'孩子':'',!d.title?.trim()?'安排内容':'',!d.day?'日期':''].filter(Boolean).join('、'):''}
function calendarDraftSchedule(context){const d=context.form||context.draft;if(!d||d.repeat==='none')return '';const times=[d,...(d.extra_times||[])].map((p,n)=>p.start_time?p.start_time+(p.end_time?'–'+p.end_time:''):'时段'+(n+1)+'钟点待定');return (d.day?'从 '+d.day:'起点待定')+(d.until?' 至 '+d.until:' · 未设截止')+' · '+calendarRepeatLabel(d)+' · '+times.join('、')}
function calendarDraftDetails(context,id=''){const schedule=calendarDraftSchedule(context);return `${schedule?`<p class="source" ${id?'id="calendarDraftSchedule"':''}>${esc(schedule)}</p>`:''}<details class="ask-citation" ${id?`id="${esc(id)}"`:''}><summary>原话与核对说明</summary><p class="source">${esc(context.text)}</p>${context.needs_review.length?`<ul>${context.needs_review.map(x=>`<li class="source">${esc(x)}</li>`).join('')}</ul>`:''}</details>`}
function calendarDraftNote(context){const missing=calendarDraftMissing(context);return '按 '+context.reference_date+' 理解相对日期。'+(missing?'待核对：'+missing+'。':'请核对后保存。')}
function calendarRememberDraft(){if(calendarDraftContext&&!calendarSaving&&!calendarPending){calendarDraftContext.form=calendarPayload();$('#calendarEditNote').textContent=calendarDraftNote(calendarDraftContext);const schedule=document.getElementById?.('calendarDraftSchedule');if(schedule)schedule.textContent=calendarDraftSchedule(calendarDraftContext)}}
function calendarOpenAssistant(context){
 if(calendarSaving||calendarPending)return false;
 if(!context?.draft||context.saved)return false;
 const preset=context.form||{...context.draft,child_ids:context.draft.child_ids||[],day:context.draft.day||''};
 if(!calendarOpen(null,preset))return false;
 if(preset.repeat==='weekly'&&!preset.repeat_days?.length){calendarWeekdaysChosen=true;for(const input of $('#calendarForm').querySelectorAll('[name=repeat_weekday]'))input.checked=false;calendarRepeat()}
 calendarDraftContext=context;calendarRememberDraft();
 $('#calendarDialogTitle').textContent='核对一句话安排';
 $('#calendarEditNote').textContent=calendarDraftNote(context);
 $('#calendarEditNote').insertAdjacentHTML('afterend',calendarDraftDetails(context,'calendarDraftDetails'));
 return true;
}
async function calendarOpenCitation(c,childID){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(c.day||'')||!data.children.some(x=>x.id===childID)){toast('原安排的日期或孩子待核对，请重新查询。');return}
 if(!selectChild(childID))return;calendarJump++;calendarInvalidate();calendarState.week=calendarMonday(c.day);calendarState.day=c.day;calendarState.childID=childID;calendarState.visible=true;page='calendar';render();
 const seq=calendarState.sequence;
 // render starts the existing read; await that same request instead of a second one.
 if(calendarState.reading)await calendarState.reading;
 if(page!=='calendar'||calendarState.sequence!==seq)return;
 const targets=[...document.querySelectorAll('[data-query-target]')].filter(el=>el.dataset.queryTarget===c.kind+':'+c.target_id+':'+c.day),target=targets.find(el=>el.closest?.('.agenda-groups'))||targets[0];
 if(target){if(c.kind==='timetable')target.open=true;target.scrollIntoView({block:'center'});target.focus({preventScroll:true})}else toast('原安排已变化或暂时无法读取，请重新查询。');
}
function calendarExtraHTML(slot={id:calendarUUID().slice(0,16),start_time:'',end_time:''},index=0,active=false){return `<div class="formrow calendar-extra-time ${active?'is-selected-slot':''}" data-calendar-slot="${esc(slot.id)}" tabindex="-1"><strong data-slot-label>时段 ${index+2}${active?' · 正在修改的时段':''}</strong><button type="button" data-calendar-remove-slot aria-label="移除时段 ${index+2}">移除</button><label>开始<input type="time" data-slot-start required value="${esc(slot.start_time)}"></label><label>结束 · 可选<input type="time" data-slot-end value="${esc(slot.end_time)}"></label></div>`}
function calendarRepeat(){
 const f=$('#calendarForm'),mode=f.elements.repeat.value,repeats=mode!=='none',date=f.elements.day.value,weekday=date?(new Date(date+'T12:00:00Z').getUTCDay()||7):0;
 if(!calendarWeekdaysChosen&&weekday)for(const input of f.querySelectorAll('[name=repeat_weekday]'))input.checked=Number(input.value)===weekday;
 for(const [id,visible] of [['calendarUntil',repeats],['calendarWeekdays',mode==='weekly'],['calendarMonthdays',mode==='monthly'],['calendarExtraTimes',repeats]]){const el=$('#'+id);el.classList.toggle('hide',!visible);for(const input of el.querySelectorAll('input,button'))input.disabled=!visible}
 $('#calendarPrimaryLabel').textContent=repeats?'时段 1 · 开始时间':'开始时间 · 可不填';
 let note=repeats?'在起止日期内重复；单独处理过的日期保留原记录。'+(mode==='monthly'?'没有所选日期的月份会跳过。':''):'';
 const days=[...f.querySelectorAll('[name=repeat_weekday]:checked')].map(x=>Number(x.value));if(mode==='weekly'&&weekday&&days.length){const offset=Array.from({length:7},(_,n)=>n).find(n=>days.includes((weekday+n-1)%7+1));note+='首次日期：'+calendarAdd(date,offset)+'。'}
 $('#calendarRepeatNote').textContent=note;
}
$('#calendarAddTime').onclick=()=>{const rows=$('#calendarExtraRows');if(rows.children.length>=7){$('#calendarFormError').textContent='每天最多8个时段。';return}rows.insertAdjacentHTML('beforeend',calendarExtraHTML(undefined,rows.children.length));calendarRememberDraft()};
$('#calendarExtraRows').onclick=e=>{const button=e.target.closest('[data-calendar-remove-slot]');if(button){button.closest('[data-calendar-slot]').remove();for(const [n,row] of [...$('#calendarExtraRows').children].entries()){row.querySelector('[data-slot-label]').textContent='时段 '+(n+2)+(row.classList.contains('is-selected-slot')?' · 正在修改的时段':'');row.querySelector('[data-calendar-remove-slot]').setAttribute('aria-label','移除时段 '+(n+2))}calendarRememberDraft()}};
$('#calendarForm').addEventListener('change',e=>{if(e.target.name==='repeat_weekday')calendarWeekdaysChosen=true;if(['day','repeat_weekday'].includes(e.target.name))calendarRepeat()});

function calendarFormLock(locked){$('#calendarFields').disabled=locked;$('#calendarSave').disabled=calendarSaving;$('#calendarSave').textContent=calendarSaving?'正在保存…':calendarPending?'重试这次保存':'保存安排';$('#calendarCancel').disabled=calendarSaving}
function calendarPayload(){const f=$('#calendarForm'),v=Object.fromEntries(new FormData(f));return {id:v.id,version:Number(v.version),child_ids:[...f.querySelectorAll('[name=child_ids]:checked')].map(x=>x.value),title:v.title,category:v.category,day:v.day,start_time:v.start_time,end_time:v.end_time,location:v.location,note:v.note,status:v.status,repeat:v.repeat,until:v.repeat!=='none'?v.until:'',repeat_days:v.repeat==='weekly'?[...f.querySelectorAll('[name=repeat_weekday]:checked')].map(x=>Number(x.value)):v.repeat==='monthly'?(v.repeat_monthdays||'').trim().split(/[、，,\s]+/).filter(Boolean).map(Number):[],extra_times:v.repeat==='none'?[]:[...f.querySelectorAll('[data-calendar-slot]')].map(el=>({id:el.dataset.calendarSlot,start_time:el.querySelector('[data-slot-start]').value,end_time:el.querySelector('[data-slot-end]').value}))}}

async function calendarRequest(obj){
 if(!calendarPending)calendarPending=JSON.stringify(obj);
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),20000);
 try{const r=await apiFetch('/api/calendar/save',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:calendarPending}),result=await r.json();if(!r.ok){if([400,404,409].includes(r.status))calendarPending=null;throw Error((result.error||'保存失败')+(r.status===409?'。请关闭表单刷新日历，重新打开最新安排后修改。':[401,403].includes(r.status)?'。当前输入已保留；完成登录或恢复连接后，请在这里重试保存。':''))}if(!result.event?.id)throw Error('保存响应暂时无法核对，请使用原内容重试');calendarPending=null;return result.event;
 }finally{clearTimeout(timer)}
}
$('#calendarForm').onsubmit=async e=>{
 e.preventDefault();if(calendarSaving)return;const obj=calendarPending?JSON.parse(calendarPending):calendarPayload();if(!obj.child_ids.length){$('#calendarFormError').textContent='请至少选择一位孩子。';return}
 if(!calendarPending&&obj.repeat==='weekly'&&!obj.repeat_days.length){$('#calendarFormError').textContent='请至少选择每周的一天。';return}
 calendarSaving=true;calendarFormLock(true);$('#calendarFormError').textContent='';
 try{const saved=await calendarRequest(obj);if(page==='calendar'&&obj.version===0){calendarState.day=saved.day;calendarState.week=calendarMonday(saved.day)}if(calendarDraftContext){calendarDraftContext.saved=true;calendarDraftContext.form=null;calendarDraftContext=null}$('#calendarDialog').close();toast('安排已保存');calendarInvalidate(page==='calendar');try{await load()}catch{if(page==='calendar')render();toast('安排已保存，最新资料暂时无法刷新，请稍后刷新日历。')}}
 catch(err){$('#calendarFormError').textContent=['TypeError','SyntaxError'].includes(err.name)?'暂时无法核对保存结果，请检查连接后重试。':err.name==='AbortError'?'保存响应超时，请用原内容重试。':err.message;$('#calendarRetryNote').textContent=calendarPending?'保留了这次的内容与编号，重试不会新建另一条安排。可以先关闭，稍后在日历继续重试。':'';}
 finally{calendarSaving=false;calendarFormLock(!!calendarPending)}
};
$('#calendarForm').elements.repeat.onchange=calendarRepeat;
for(const type of ['input','change'])$('#calendarForm').addEventListener(type,calendarRememberDraft);
$('#calendarCancel').onclick=()=>{if(!calendarSaving){calendarRememberDraft();$('#calendarDialog').close();if(['calendar','ask'].includes(page))render()}};
$('#calendarDialog').addEventListener('cancel',e=>{if(calendarSaving)e.preventDefault();else{calendarRememberDraft();if(['calendar','ask'].includes(page))setTimeout(render,0)}});
window.addEventListener('beforeunload',e=>{if(calendarPending||calendarDraftContext&&!calendarDraftContext.saved){e.preventDefault();e.returnValue=''}});
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return;
 if(b.dataset.taskBox){taskView=b.dataset.taskBox;page='tasks';render();return}
 if(b.dataset.taskPlan){openTaskFocus(b.dataset.taskPlan);const f=$('#taskFocusForm');f.elements.box.value='inbox';f.elements.scheduled_on.required=true;if(f.elements.category.value==='unknown')f.elements.category.value='todo';$('#taskFocusScheduleLabel').textContent='计划在哪天做 · 必填';$('#taskFocusTitle').textContent='选定日期，转成计划';return}
 if(b.dataset.agendaStudy){if(!selectChild(b.dataset.agendaStudy))return;studyChildID=b.dataset.agendaStudy;studyDay=b.dataset.agendaDay;studyTaskID='';page='study';render();return}
 if(b.hasAttribute('data-calendar-sync'))calendarSyncOpen();
 if(b.hasAttribute('data-calendar-child')){calendarJump++;if(!selectChild(b.dataset.calendarChild))return;render()}
 if(b.dataset.calendarShift)calendarNavigate(calendarAdd(calendarState.day,Number(b.dataset.calendarShift)));
 if(b.hasAttribute('data-calendar-current'))calendarNavigate(data.today);
 if(b.hasAttribute('data-calendar-weekend')||b.hasAttribute('data-calendar-weekend-home')){calendarNavigate(calendarAdd(calendarMonday(data.today),5));$('#calendarWeekend')?.scrollIntoView({behavior:'auto',block:'center'})}
 if(b.dataset.calendarDay){calendarJump++;calendarState.day=b.dataset.calendarDay;const left=$('.calendar-week-scroll')?.scrollLeft||0;render();const strip=$('.calendar-week-scroll');if(strip)strip.scrollLeft=left;if(b.hasAttribute('data-calendar-detail')){$('#calendarDayDetails')?.scrollIntoView({block:'start'});$('#calendarDayDetails')?.focus({preventScroll:true})}}
 if(b.hasAttribute('data-calendar-retry')){calendarInvalidate();render()}
 if(b.hasAttribute('data-calendar-new'))calendarOpen(null,{day:b.dataset.calendarNew});
 if(b.hasAttribute('data-calendar-resume'))$(occurrencePending?'#calendarOccurrenceDialog':'#calendarDialog').showModal();
 if(b.dataset.calendarOnce){const e=occurrenceEvents().find(x=>x.id===b.dataset.calendarOnce&&x.day===b.dataset.occurrenceDay);if(e)occurrenceOpen(e);return}
 if(b.dataset.calendarComplete){const event=calendarState.result?.events.find(x=>x.id===b.dataset.calendarComplete)||(data.today_calendar?.inbox||[]).find(x=>x.kind==='event'&&x.event.id===b.dataset.calendarComplete)?.event;if(event&&calendarOpen(event)){$('#calendarForm').elements.status.value='completed';$('#calendarDialogTitle').textContent='核对后确认完成'}}
 if(b.dataset.calendarEdit){const event=calendarState.result?.events.find(x=>x.id===b.dataset.calendarEdit&&x.editable)||(data.today_calendar?.inbox||[]).find(x=>x.kind==='event'&&x.event.id===b.dataset.calendarEdit)?.event;if(event)calendarOpen(event)}
 if(b.dataset.calendarDraft){const kind=b.dataset.calendarDraft;calendarOpen(null,{day:$('#calendarWeekendDay').value,title:{'运动':'一起留一段运动时间','自由探索':'一段自由探索时间','共读':'一起读一会儿'}[kind],category:kind==='共读'?'family':'activity',status:'tentative',note:'先和孩子商量想做什么、何时开始，以及需要准备什么。'})}
 if(b.dataset.calendarTask){
  const seq=++calendarJump,id=b.dataset.calendarTask;b.disabled=true;
  try{await load();if(seq!==calendarJump||page!=='calendar')return;const t=data.tasks.find(x=>x.id===id);if(!t){toast('原事项当前未找到，请在来源与附件核对。');return}if(!selectChild(data.children.find(c=>c.name===t.child)?.id))return;taskView='全部';page='tasks';render();const target=[...document.querySelectorAll('[data-query-target]')].find(x=>x.dataset.queryTarget==='task:'+id);target?.scrollIntoView({block:'center'});target?.focus({preventScroll:true})}catch{toast('读取原事项失败，请重试。')}finally{if(b.isConnected)b.disabled=false}
 }
});

document.addEventListener('change',e=>{if(e.target.matches('[data-agenda-date]')&&exactTaskDay(e.target.value))calendarNavigate(e.target.value)});


function timetableLock(value){timetableBusy=value;$('#timetableFields').disabled=value||!!timetablePending;$('#timetableForm [type=submit]').disabled=value;$('#timetableForm [data-close]').disabled=value}
let timetableBusy=false,timetableRows=[],timetableID='',timetableVersion=0,timetableUploads=[],timetablePending=null;
function timetableLines(week){return week.flatMap(w=>w.sessions.map(s=>'周'+'一二三四五六日'[w.weekday-1]+'｜'+s.slot+'｜'+s.title)).join('\n')}
function timetableWeek(text){
 const days=new Map();
 for(const line of text.split('\n').filter(v=>v.trim())){const m=line.trim().match(/^(?:周|星期)([一二三四五六日天1-7])(?:｜|\|)([^｜|]+)(?:｜|\|)(.+)$/)||line.trim().match(/^(?:周|星期)([一二三四五六日天1-7])\s+(\S+)\s+(.+)$/);if(!m)throw Error('请每行写一节，例如：周一 第一节 语文');const day='1234567'.includes(m[1])?Number(m[1]):'一二三四五六日'.indexOf(m[1]==='天'?'日':m[1])+1;if(!days.has(day))days.set(day,[]);days.get(day).push({slot:m[2],title:m[3]})}
 return [...days].sort((a,b)=>a[0]-b[0]).map(([weekday,sessions])=>({weekday,sessions}));
}
function timetableOriginals(){ $('#timetableOriginals').innerHTML=timetableUploads.map(id=>{const a=data.uploads.find(a=>a.id===id);return (a?uploadHTML(a):'<p>原件仍保留，可在来源与附件查看。</p>')+`<button type="button" data-timetable-detach="${esc(id)}">移除这张照片</button>`}).join('') }
function timetableFill(row){
 const f=$('#timetableForm');f.reset();timetableID=row?.id||crypto.randomUUID().replaceAll('-','');timetableVersion=row?.version||0;timetableUploads=[...(row?.attachments||[])];timetablePending=null;
 f.elements.child_id.value=row?.child_id||calendarState.childID||data.children.find(c=>c.name===child)?.id||data.children[0]?.id||'';
 for(const k of ['title','effective_from','effective_until','note'])f.elements[k].value=row?.[k]||(k==='title'?'学校课表':'');
 f.elements.child_id.disabled=!!row;f.elements.lessons.value=row?timetableLines(row.week):'';$('#timetableSaved').value=row?.id||'';
 $('#timetableTitle').textContent=row?'更正课表':'导入课表';for(const id of ['timetableError','timetableUploadStatus','timetableDraftStatus'])$('#'+id).textContent='';timetableOriginals();
}
async function timetableOpen(id='',upload=''){
 if(timetableBusy)return;if(timetablePending){$('#timetableDialog').showModal();$('#timetableError').textContent='上次保存结果尚未核对，请保留原内容，再点确认重试。';return}const f=$('#timetableForm');f.elements.child_id.innerHTML=data.children.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('');$('#timetableDialog').showModal();
 if(timetablePending){$('#timetableError').textContent='上次保存结果尚未核对，请保留原内容，再点确认重试。';return}
 timetableLock(true);
 try{const r=await apiFetch('/api/calendar/timetables',{signal:AbortSignal.timeout(15000)}),v=await r.json();if(!r.ok)throw Error(v.error||'课表列表暂时无法读取');timetableRows=v.timetables;$('#timetableSaved').innerHTML='<option value="">新增一份课表</option>'+timetableRows.map(t=>`<option value="${esc(t.id)}">${esc(calendarNames([t.child_id]))} · ${esc(t.title)}</option>`).join('');const row=id?timetableRows.find(t=>t.id===id):null;if(id&&!row)throw Error('这份课表暂时找不到，请重试');timetableFill(row);if(upload){timetableUploads=[upload];timetableOriginals();$('#timetableUploadStatus').textContent='原件已保存，请识别并核对课表。'} }
 catch(err){$('#timetableError').textContent=err.message||'读取课表失败，请关闭后重试'}finally{timetableLock(false)}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-timetable-open],[data-timetable-edit],[data-timetable-upload]');if(b&&['timetableOpen','timetableEdit','timetableUpload'].some(k=>k in b.dataset))timetableOpen(b.dataset.timetableEdit||'',b.dataset.timetableUpload||'')});
$('#timetableSaved').onchange=e=>{if(!timetableBusy&&!timetablePending)timetableFill(timetableRows.find(t=>t.id===e.target.value))};
$('#timetableFile').onchange=async e=>{
 const file=e.target.files[0];e.target.value='';if(!file||timetableBusy)return;timetableLock(true);$('#timetableUploadStatus').textContent='正在保存原件…';
 try{if(timetableUploads.length>=3)throw Error('每份课表最多三张图片');if(!file.size||file.size>20*1024*1024)throw Error('照片为空或超过20MB');if(!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('请使用JPG、PNG或WebP课表照片');const r=await apiFetch('/api/upload',{method:'POST',signal:AbortSignal.timeout(120000),headers:{'X-Family-Token':data.token,'X-File-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'},body:file}),v=await r.json();if(!r.ok)throw Error(v.error||'上传失败');data.uploads.unshift(v.attachment);timetableUploads.push(v.attachment.id);timetableOriginals();$('#timetableUploadStatus').textContent='原件已保存。下一步：识别课表，再核对后加入日历。';$('#timetableForm').elements.confirmed.checked=false}
 catch(err){$('#timetableUploadStatus').textContent=(err.name==='TimeoutError'?'上传超时，请在来源与附件核对是否已保存，再重试':err.message)+'。尚未加入日历。'}finally{timetableLock(false)}
};
$('#timetableRecognize').onclick=async()=>{
 if(timetableBusy)return;const f=$('#timetableForm');timetableLock(true);$('#timetableDraftStatus').textContent='正在识别课表，原件和填写内容保留…';
 try{const r=await apiFetch('/api/calendar/timetable/draft',{method:'POST',signal:AbortSignal.timeout(90000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify({child_id:f.elements.child_id.value,text:$('#timetableText').value,attachments:timetableUploads})}),v=await r.json();if(!r.ok)throw Error(v.error||'识别失败');if(v.child_id!==f.elements.child_id.value)throw Error('孩子归属已变化，请重新核对');if(v.draft.week.some(w=>w.sessions.length))f.elements.lessons.value=timetableLines(v.draft.week);f.elements.confirmed.checked=false;if(v.draft.uncertainties.length){const note=[f.elements.note.value,'识别待核对：'+v.draft.uncertainties.join('；')].filter(Boolean).join('\n');if(note.length<=4000)f.elements.note.value=note;}$('#timetableDraftStatus').textContent=(v.draft.week.length?'识别完成，请核对下方课程并填写适用日期。':'没有识别到明确课程，请补充清晰图片或手动填写。')+(v.draft.uncertainties.length?' 待核对：'+v.draft.uncertainties.join('；'):''); }
 catch(err){$('#timetableDraftStatus').textContent=(err.name==='TimeoutError'?'识别超时，可重试或手动填写':err.message)+'。输入与已上传原件保留，尚未加入日历。'}finally{timetableLock(false)}
};
$('#timetableForm').onsubmit=async e=>{
 e.preventDefault();if(timetableBusy)return;const f=e.target;
 try{const body={id:timetableID,version:timetableVersion,child_id:f.elements.child_id.value,title:f.elements.title.value,effective_from:f.elements.effective_from.value,effective_until:f.elements.effective_until.value,note:f.elements.note.value,week:timetableWeek(f.elements.lessons.value),attachments:timetableUploads};if(timetablePending&&JSON.stringify(body)!==JSON.stringify(timetablePending))throw Error('上次保存结果尚未核对，请保留原内容重试');timetablePending=body;timetableLock(true);$('#timetableError').textContent='正在保存课表…';
 const r=await apiFetch('/api/calendar/timetable/save',{method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify(body)}),v=await r.json();if(!r.ok){if(r.status<500)timetablePending=null;throw Error(v.error||'课表保存失败')}timetablePending=null;$('#timetableDialog').close();page='calendar';calendarState.day=v.timetable.effective_from;calendarState.week=calendarMonday(calendarState.day);calendarState.childID=v.timetable.child_id;calendarInvalidate();try{await load();toast('课表已加入日历，按适用日期每周显示')}catch{render();toast('课表已保存，页面暂未刷新，请点刷新记录')}
 }catch(err){$('#timetableError').textContent=(err.name==='TimeoutError'?'保存结果尚未确认，请用原内容重试':err.message)+'。输入已保留。'}finally{timetableLock(false)}
};
$('#timetableDialog').addEventListener('cancel',e=>{if(timetableBusy)e.preventDefault()});

document.addEventListener('click',e=>{const b=e.target.closest('[data-timetable-detach]');if(b?.dataset.timetableDetach&&!timetableBusy&&!timetablePending){timetableUploads=timetableUploads.filter(id=>id!==b.dataset.timetableDetach);timetableOriginals();$('#timetableForm').elements.confirmed.checked=false;$('#timetableUploadStatus').textContent='已从本课表移除，原件仍保存在资料中。'}});

// One explicit occurrence uses the existing event record, never another repeating series.
function occurrenceEvents(){return [...(calendarState.result?.events||[]),...(data.today_calendar?.events||[]),...(data.today_calendar?.inbox||[]).filter(x=>x.kind==='event').map(x=>x.event)]}
function occurrenceKey(e){const o=e.occurrence;return o.series_id+'/'+o.day+'/'+o.slot_id}
function occurrenceValues(){return Object.fromEntries(new FormData($('#calendarOccurrenceForm')))}
function occurrenceDirty(){return occurrenceContext&&JSON.stringify(occurrenceValues())!==occurrenceContext.initial}
function occurrenceHistory(e){const o=e.occurrence,original=o.original||{};return `<p>原日期：${esc(o.day)} · ${esc(original.start_time||'时间未定')}${original.end_time?'–'+esc(original.end_time):''}</p>${original.note?`<p class="source">原说明：${esc(original.note)}</p>`:''}${(o.history||[]).map(h=>`<p class="source">${esc(new Date(h.at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}))} · ${esc(calendarStatuses[h.status])} · ${esc(h.day)} ${esc(h.start_time)}${h.end_time?'–'+esc(h.end_time):''}${h.note?'\n'+esc(h.note):''}</p>`).join('')}`}
function occurrenceHeader(e){$('#calendarOccurrenceContext').textContent=calendarNames(e.child_ids)+' · '+e.title;$('#calendarOccurrenceHistory').innerHTML=occurrenceHistory(e);$('#calendarOccurrenceSummary').textContent='原安排：'+e.occurrence.day+' '+(e.occurrence.original?.start_time||'时间未定')+' · 更改记录'}
function occurrenceLock(){const locked=occurrenceSaving||!!occurrencePending;$('#calendarOccurrenceFields').disabled=locked;$('#calendarOccurrenceSave').disabled=occurrenceSaving||occurrenceConflict;$('#calendarOccurrenceClose').disabled=occurrenceSaving;$('#calendarOccurrenceRefresh').hidden=!occurrenceConflict;$('#calendarOccurrenceRefresh').disabled=occurrenceSaving;$('#calendarOccurrenceSave').textContent=occurrencePending?'核对并重试这次保存':'保存这一次'}
function occurrenceOpen(e){
 if(occurrenceSaving||calendarSaving)return;
 if(calendarPending){$('#calendarDialog').showModal();return}
 if(occurrencePending){$('#calendarOccurrenceDialog').showModal();return}
 if(!e.occurrence?.series_id)return;
 if(occurrenceContext&&occurrenceKey(e)===occurrenceKey(occurrenceContext.event)&&!occurrenceConflict){$('#calendarOccurrenceDialog').showModal();return}
 if(occurrenceDirty()&&!confirm('切换安排会清除这份尚未保存的输入，继续吗？'))return;
 const f=$('#calendarOccurrenceForm');f.reset();for(const k of ['day','start_time','end_time','status','note'])f.elements[k].value=e[k]||'';
 occurrenceContext={event:e,initial:JSON.stringify(occurrenceValues())};occurrenceConflict=false;occurrenceHeader(e);$('#calendarOccurrenceStatus').textContent='';occurrenceLock();$('#calendarOccurrenceDialog').showModal();
}
$('#calendarOccurrenceForm').onsubmit=async e=>{
 e.preventDefault();if(occurrenceSaving||occurrenceConflict||!occurrenceContext)return;
 if(!occurrencePending){const o=occurrenceContext.event.occurrence;occurrencePending=JSON.stringify({...occurrenceValues(),series_id:o.series_id,series_version:o.series_version,origin_day:o.day,slot_id:o.slot_id,version:o.version})}
 occurrenceSaving=true;$('#calendarOccurrenceStatus').textContent='正在保存这一次…';occurrenceLock();
 try{
  const r=await apiFetch('/api/calendar/occurrence',{method:'POST',signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:occurrencePending}),v=await r.json();
  if(!r.ok){if([400,404,409].includes(r.status))occurrencePending=null;if(r.status===409)occurrenceConflict=true;throw Error(v.error||'保存未完成')}
  if(!v.event?.id||!v.event.occurrence?.series_id)throw Error('保存回执尚未核对，请重试原请求');
  occurrencePending=null;occurrenceContext=null;$('#calendarOccurrenceDialog').close();calendarState.day=v.event.day;calendarState.week=calendarMonday(v.event.day);page='calendar';calendarInvalidate();
  try{await load();toast('这次安排已保存，其余日期保留')}catch{render();toast('已经保存，最新日历暂时无法读取，请重试读取')}
 }catch(err){$('#calendarOccurrenceStatus').textContent=(['AbortError','TimeoutError'].includes(err.name)?'保存回执超时':err.message||'保存暂未完成')+'；输入保留。'+(occurrencePending?'请重试同一次保存。':occurrenceConflict?'请读取最新状态后核对。':'请核对后再保存。')}
 finally{occurrenceSaving=false;occurrenceLock()}
};
$('#calendarOccurrenceRefresh').onclick=async()=>{
 if(occurrenceSaving||!occurrenceContext)return;const old=occurrenceContext.event,o=old.occurrence,typed=occurrenceValues(),initial=JSON.parse(occurrenceContext.initial);occurrenceSaving=true;occurrenceLock();
 try{
  await load();let fresh=(data.today_calendar?.inbox||[]).filter(x=>x.kind==='event').map(x=>x.event).find(e=>e.occurrence?.series_id&&occurrenceKey(e)===occurrenceKey(old)&&e.occurrence.version>0);
  if(!fresh){const r=await apiFetch('/api/calendar?start='+o.day+'&end='+o.day,{signal:AbortSignal.timeout(20000)}),v=await r.json();if(!r.ok)throw Error(v.error||'读取失败');fresh=v.events.find(e=>e.occurrence?.series_id&&occurrenceKey(e)===occurrenceKey(old))}
  if(!fresh)throw Error('原计划已不包含这一次，请返回日历重新选择');
  if([...fresh.child_ids].sort().join()!==[...old.child_ids].sort().join())throw Error('参加孩子已变化，请返回日历重新打开这次安排');
  const baseline=Object.fromEntries(Object.keys(initial).map(k=>[k,fresh[k]||''])),updated=[],labels={day:'日期',start_time:'开始时间',end_time:'结束时间',status:'状态',note:'说明'};
  for(const k of Object.keys(initial))if(typed[k]===initial[k]){if(typed[k]!==baseline[k])updated.push(labels[k]);$('#calendarOccurrenceForm').elements[k].value=baseline[k]}
  occurrenceContext={event:fresh,initial:JSON.stringify(baseline)};occurrenceConflict=false;occurrenceHeader(fresh);$('#calendarOccurrenceStatus').textContent='最新记录：'+calendarStatuses[fresh.status]+' · '+fresh.day+' '+(fresh.start_time||'时间未定')+'。'+(updated.length?'你未修改的'+updated.join('、')+'已更新。':'')+'你的修改已保留，请核对后再次保存。';
 }catch(err){$('#calendarOccurrenceStatus').textContent=err.message||'读取最新状态失败，可以重试'}finally{occurrenceSaving=false;occurrenceLock()}
};
$('#calendarOccurrenceClose').onclick=()=>{if(!occurrenceSaving)$('#calendarOccurrenceDialog').close()};
$('#calendarOccurrenceDialog').addEventListener('cancel',e=>{if(occurrenceSaving)e.preventDefault()});
window.addEventListener('beforeunload',e=>{if(occurrencePending||occurrenceDirty()){e.preventDefault();e.returnValue=''}});

// ———— Build 314 装配：每次 render 之后把左栏数据（桌面宽）合进既有 aside，并清理离开 home 的状态。
// 不改 site nav 的结构与位置：宽屏也留在原 aside 里，窄屏仍是底部固定条。
function groveRailHost(){return document.getElementById('groveRailData')}
let groveSiteNav=null;
function groveNavEl(){if(groveSiteNav&&groveSiteNav.isConnected)return groveSiteNav;groveSiteNav=document.querySelector('nav[aria-label="主导航"]');return groveSiteNav}
function groveNavToAside(){const nav=groveNavEl(),aside=document.querySelector('aside');if(!nav||!aside||nav.parentElement===aside)return;const sf=aside.querySelector('.sidefoot');if(sf&&sf.parentElement===aside)aside.insertBefore(nav,sf);else aside.appendChild(nav)}
function groveAfterRender(){
 if(groveLearningFocus&&groveFocusChild&&groveFocusChild!==child)groveLearningFocus=null;
 groveFocusChild=child||'';
 const home=page==='home',view=home?groveView():null,mode=groveMode(),wide=home&&mode==='desktop'&&!!view;
 document.body.classList.toggle('grove-wide',wide);
 groveDeepTick();
 // 318：整页重渲染后恢复浮层状态（详情保存/刷新后浮层仍在原卡上）。
 if(home){const root=document.querySelector('.grove3');
  if(root){const open=!!(groveDetailOpen&&groveSelected&&groveView());root.classList.toggle('is-detail',open);root.dataset.view=open?'detail':'list';const bd=root.querySelector('.grove-detail-backdrop');if(bd)bd.hidden=!open}}

 // 手机/两列：把「消息读取缺口」条挪到清单末尾，顶部让给今天要做（语义不变，仍可见可点）。
 if(home&&mode!=='desktop'){const gapEl=document.querySelector('.grove-board-scroll > .today-source-gap'),stackEl=document.querySelector('.grove-board-scroll > .grove-stack');if(gapEl&&stackEl)stackEl.after(gapEl)}
 if(home&&grovePendingEntryFocus){
  const kind=grovePendingEntryFocus;grovePendingEntryFocus='';
  requestAnimationFrame(()=>groveLearningGo(true,kind));
 }
 const aside=document.querySelector('aside');if(!aside)return;
 let host=groveRailHost();
 if(!wide){if(host)host.remove();return}
 if(!host){host=document.createElement('div');host.id='groveRailData';host.className='grove-rail-data';aside.insertBefore(host,aside.firstChild)}
 // P1-3：宽屏把主导航移出左栏，放到看板顶部的小导航条里（既有测试要求它在 1440 可见可点，故不隐藏）。
 const topNav=document.getElementById('groveTopNav'),nav=groveNavEl();
 if(topNav&&nav&&!topNav.contains(nav))topNav.appendChild(nav);
 const day=groveDay||data.today;
 host.innerHTML=groveRailHTML(view,day);
}
// 学习进展的原录入表单在列表之后：家长最后一次点按或焦点在表单区、且表单占着屏幕上半部时，整页重绘（保存后列表多一条、
// 用表单里的孩子下拉换孩子）保持表单在屏幕上的原位置，刚点的“保存”和“已保存”不被新卡片推走；在列表、标题或别处操作时照常不动。
let groveAtEntry=false;
for(const type of ['pointerdown','focusin'])document.addEventListener(type,e=>{groveAtEntry=!!e.target.closest?.('#groveLearningEntry,#groveWrongEntry')},true);
function groveEntryEl(){return document.getElementById('groveLearningEntry')||document.getElementById('groveWrongEntry')}
function groveEntryTop(){const el=groveAtEntry&&groveEntryEl(),top=el?el.getBoundingClientRect().top:null;return top!==null&&top<innerHeight/2?top:null}
const groveRenderBase=render;
render=function(){try{groveNavToAside()}catch(err){console.error('grove nav',err)}const entryTop=groveEntryTop(),out=groveRenderBase.apply(this,arguments);try{groveAfterRender()}catch(err){console.error('grove rail',err)}
 const entry=entryTop===null?null:groveEntryEl();if(entry){const moved=entry.getBoundingClientRect().top-entryTop;if(Math.abs(moved)>=1)window.scrollBy(0,moved)}
 return out};
// 集合胶囊/左栏计数：只做定位（滚到对应分组），不隐藏其他内容；滚动后把当前项标记出来。
document.addEventListener('click',e=>{
 // Build 321：核对这份作业浮层
 const cStart=e.target.closest('[data-checkup-start]');if(cStart){e.preventDefault();e.stopPropagation();checkupOpen(cStart.dataset.checkupStart);return}
 if(e.target.closest('[data-checkup-close]')){e.preventDefault();checkupClose();return}
 if(e.target.closest('[data-checkup-run]')){e.preventDefault();checkupRun();return}
 if(e.target.closest('[data-checkup-save-unlinked]')){e.preventDefault();checkupSave(1);return}
 if(e.target.closest('[data-checkup-save]')){e.preventDefault();checkupSave(0);return}
 if(e.target.closest('[data-checkup-again]')){e.preventDefault();checkupReset();return}
 if(e.target.closest('[data-checkup-feedback]')){e.preventDefault();checkupClose();const fb=document.querySelector('#groveDetail [data-feedback-new]');if(fb)fb.click();return}
 if(e.target.closest('[data-checkup-goto-wrong]')){e.preventDefault();checkupGotoWrong();return}
 const cRemove=e.target.closest('[data-checkup-remove]');if(cRemove&&checkup){e.preventDefault();checkup.photos=checkup.photos.filter(p=>p.id!==cRemove.dataset.checkupRemove);checkupPaint();return}
 if(e.target.closest('[data-archived-open]')){e.preventDefault();groveArchivedOpen=true;render();return}
 if(e.target.closest('[data-archived-close]')){e.preventDefault();groveArchivedOpen=false;render();return}
 const aMore=e.target.closest('[data-archived-more]');if(aMore){e.preventDefault();groveArchivedMore(aMore);return}
 const aRestore=e.target.closest('[data-archived-restore]');if(aRestore){e.preventDefault();groveArchivedRestore(aRestore.dataset.archivedRestore,aRestore);return}
 const groveRoot=document.querySelector?.('.grove3');
 if(groveRoot?.classList.contains('is-detail')&&e.target.closest('.grove-board')&&!e.target.closest('#groveDetail')&&!e.target.closest('[data-grove-open]')&&!e.target.closest('[data-grove-detail-close]')){groveCloseDetail();if(history.state?.grove)history.back()}
 const src=e.target.closest('[data-grove-src-ref]');if(src){if(typeof openSchoolOriginal==='function')openSchoolOriginal(src.dataset.groveSrcRef,src.dataset.groveSrcChild||'','');return}
 const set=e.target.closest('[data-grove-set]');if(set){
  const key=set.dataset.groveSet,subject=set.dataset.subject||'',root=document.querySelector('.grove');
  for(const b of document.querySelectorAll('[data-grove-set]'))b.setAttribute('aria-pressed',String(b===set));
  if(key==='later'||key==='cancelled'){
   if(groveScope!=='upcoming'){groveScope='upcoming';render()}
   const sel=key==='cancelled'?'#groveCancelled':'[data-grove-col="later"]';
   const target=document.querySelector('[data-grove-scope-bar]')||document.querySelector(sel);
   if(target){target.scrollIntoView({block:'start',behavior:'smooth'});const back=document.querySelector('[data-grove-scope-bar]');if(back)back.hidden=false}
   return
  }
  if(key==='today'&&groveScope!=='open'){groveScope='open';render();return}
  const target=key==='today'?root?.querySelector('#task-groups')
   :key==='subject'?root?.querySelector('.grove-subject[data-subject="'+CSS.escape(subject)+'"]')
   :null;
  target?.scrollIntoView({block:'start',behavior:'smooth'});return
 }
 // 详情底部“标记完成”走清单行里同一个 data-check（同一保存路径，未读清的作业仍不可勾）。
 const finish=e.target.closest('[data-grove-complete]');if(finish){
  const id=finish.dataset.groveComplete,input=document.querySelector('[data-subject-item="'+CSS.escape(id)+'"] input[data-check]');
  if(input){input.click();finish.disabled=true;setTimeout(()=>{finish.disabled=false},800)}
  return
 }
},true);
let groveResizeTimer=0;
let groveResizeWidth=window.innerWidth;
window.addEventListener('resize',()=>{if(page!=='home')return;const w=window.innerWidth;if(w===groveResizeWidth)return;groveResizeWidth=w;clearTimeout(groveResizeTimer);groveResizeTimer=setTimeout(()=>{render()},160)});


// ===== Build 321：核对这份作业 → 错题本（日清单内浮层；不改事项完成状态，不碰反馈字段） =====
const CHECKUP_KINDS=['practice','dictation','check','craft'];
let checkup=null;
function checkupEligible(r){
 return !!(r&&r.kind==='task'&&r.task_id&&!r.closed&&!groveIsCancelled(r)&&CHECKUP_KINDS.includes(String((groveWork(r)||{}).kind||'')));
}
function checkupItemByID(id){try{return groveRows(groveView()).find(x=>x.id===id)||null}catch(err){return null}}
function checkupHex32(){
 const a=new Uint8Array(16);(window.crypto||window.msCrypto).getRandomValues(a);
 return [...a].map(b=>b.toString(16).padStart(2,'0')).join('');
}
function checkupFlatten(){
 const pages=(checkup&&checkup.draft&&Array.isArray(checkup.draft.pages))?checkup.draft.pages:[];
 const out=[];
 pages.forEach((p,pi)=>{
  const regs=(p&&Array.isArray(p.regions)?p.regions:[]).filter(x=>x&&x.kind==='wrong_item'&&!x.skipped);
  regs.forEach(rg=>out.push({page:pi+1,att:p.attachment||null,rg}));
 });
 return out;
}
function checkupOpen(id){
 const r=checkupItemByID(id);
 if(!r||!checkupEligible(r)){if(typeof toast==='function')toast('这件不适合逐题核对');return}
 checkup={id:r.id,row:r,step:'photos',photos:[],uploading:'',error:'',errorKind:'',draft:null,items:{},saving:false,savedCount:0,notSaved:false,requestKey:''};
 checkupPaint();checkupShow(true);const d=document.getElementById('groveCheckup');if(d)d.focus({preventScroll:true});
}
function checkupShow(on){
 const root=document.querySelector('.grove3'),panel=document.getElementById('groveCheckup'),back=document.querySelector('.grove-checkup-backdrop');
 if(!panel)return;
 if(on){root&&root.classList.add('is-checkup');panel.hidden=false;if(back)back.hidden=false;}
 else{root&&root.classList.remove('is-checkup');panel.hidden=true;if(back)back.hidden=true;}
}
function checkupClose(){checkupShow(false)}
function checkupReset(){
 if(!checkup)return;
 checkup.gen=(checkup.gen||0)+1;checkup.photos=[];checkup.uploading='';checkup.error='';checkup.taskConflict=false;checkup.savedUnlinked=false;checkup.errorKind='';checkup.draft=null;checkup.items={};checkup.saving=false;checkup.savedCount=0;checkup.notSaved=false;checkup.requestKey='';checkup.step='photos';
 checkupPaint();
}
function checkupPhotoThumb(p){return `<li class="grove-checkup-thumb"><img src="${esc(p.url||'')}" alt="${esc(p.name||'作业照片')}"><button type="button" data-checkup-remove="${esc(p.id)}" aria-label="移除这张照片">✕</button></li>`}
function checkupStepPhotos(){
 const c=checkup,full=c.photos.length>=3,busy=!!c.uploading;
 const err=c.error?`<p class="grove-checkup-error" data-checkup-error>${esc(c.error)}</p>${c.errorKind==='llm'?`<div class="grove-checkup-actions"><button type="button" data-checkup-feedback>改成写反馈</button></div>`:''}`:'';
 return `<section class="grove-checkup-step" data-checkup-photos>
  <h3>选作业照片</h3>
  <p class="small muted">最多 3 张，选完自动保存；模型只看照片，不改变这件作业的完成状态。</p>
  <ul class="grove-checkup-thumbs">${c.photos.map(checkupPhotoThumb).join('')}</ul>
  <label class="grove-checkup-pick">${full?'已经 3 张，够了':'选择照片'}<input type="file" data-checkup-photo-input accept="image/jpeg,image/png,image/webp" multiple ${busy||full?'disabled':''}></label>
  ${busy?`<p class="small muted" data-checkup-uploading>正在保存第 ${c.uploading} 张…</p>`:''}
  ${err}
  <div class="grove-checkup-actions"><button type="button" class="primary" data-checkup-run ${(!c.photos.length||busy)?'disabled':''}>开始核对</button><button type="button" data-checkup-close>先不核对</button></div>
 </section>`;
}
function checkupStepBusy(){
 return `<section class="grove-checkup-step" data-checkup-busy aria-live="polite"><h3>模型正在看照片</h3><p>大约 20–40 秒。可以先关掉这个窗口，结果会保留；清单里其它事项不受影响。</p><p class="grove-checkup-spinner" aria-hidden="true"></p><div class="grove-checkup-actions"><button type="button" data-checkup-close>先关掉，等结果</button></div></section>`;
}
function checkupStepReview(){
 const flat=checkupFlatten();
 if(!flat.length){
  return `<section class="grove-checkup-step" data-checkup-review><h3>没找到错题</h3><p>这一页没找到错题。可以先关掉，或者改成写反馈。</p><div class="grove-checkup-actions"><button type="button" data-checkup-feedback>改成写反馈</button><button type="button" data-checkup-close>关闭</button></div></section>`;
 }
 const warn=(checkup.draft&&Array.isArray(checkup.draft.uncertainties)&&checkup.draft.uncertainties.length)?`<p class="grove-checkup-warn" data-checkup-warn>有些页/地方看不清，已经跳过；下面标「不确定」的也可以不保存。</p>`:'';
 let lastPage=0,rows='';
 flat.forEach((x,i)=>{
  if(x.page!==lastPage){
   lastPage=x.page;
   const img=(x.att&&x.att.url)?`<img src="${esc(x.att.url)}" alt="">`:'';
   rows+=`<p class="grove-checkup-page-head">${img}<span>第 ${x.page} 页</span></p>`;
  }
  const rg=x.rg,checked=checkup.items[i]!==false;
  const text=String(rg.text||'').trim(),ans=String(rg.answer||'').trim(),cor=String(rg.correction||'').trim();
  const hints=[rg.topic_hint,rg.error_hint].map(s=>String(s||'').trim()).filter(Boolean);
  rows+=`<li class="grove-checkup-item" data-checkup-row="${i}">
   <label class="grove-checkup-check"><input type="checkbox" data-checkup-item="${i}" ${checked?'checked':''}><span class="grove-checkup-label">${esc(rg.label||('第 '+(i+1)+' 处'))}</span>${rg.uncertain?'<span class="grove-checkup-tag">不确定</span>':''}</label>
   ${text?`<p class="grove-checkup-text">${esc(text)}</p>`:''}
   ${ans?`<p class="grove-checkup-meta">学生原答：${esc(ans)}</p>`:''}
   ${cor?`<p class="grove-checkup-meta">可见订正：${esc(cor)}</p>`:''}
   ${hints.length?`<p class="grove-checkup-hint">模型提示，待家长核对：${esc(hints.join(' · '))}</p>`:''}
  </li>`;
 });
 const sel=flat.filter((x,i)=>checkup.items[i]!==false).length;
 return `<section class="grove-checkup-step" data-checkup-review>
  <h3>逐题核对</h3>${warn}<ul class="grove-checkup-list">${rows}</ul>
  <p class="grove-checkup-count small muted" data-checkup-count>已选 ${sel} 条</p>
  ${checkup.error?`<p class="grove-checkup-error" data-checkup-error>${esc(checkup.error)}</p>`:''}
  <div class="grove-checkup-actions"><button type="button" class="primary" data-checkup-save ${(!sel||checkup.saving)?'disabled':''}>${checkup.saving?'正在保存…':'存入错题本'}</button>${checkup.taskConflict?`<button type="button" data-checkup-save-unlinked ${(!sel||checkup.saving)?'disabled':''}>不关联这件作业，单独存入</button>`:''}<button type="button" data-checkup-close>取消</button></div>
 </section>`;
}
function checkupStepSaved(){
 return `<section class="grove-checkup-step" data-checkup-saved><h3>已存入错题本 ${checkup.savedCount} 条</h3><p>这些会出现在错题本和学习进展里；这件作业的完成状态没有改变。</p>${checkup.savedUnlinked?'<p data-checkup-unlinked>按你的选择单独存入，没有关联这件作业。</p>':''}<div class="grove-checkup-actions"><button type="button" class="primary" data-checkup-goto-wrong>看错题本</button><button type="button" data-checkup-again>继续核对这件</button><button type="button" data-checkup-close>关闭</button></div></section>`;
}
function checkupPaint(){
 const panel=document.getElementById('groveCheckup');
 if(!panel||!checkup)return;
 panel.dataset.step=checkup.step;
 const step=checkup.step==='busy'?checkupStepBusy():checkup.step==='review'?checkupStepReview():checkup.step==='saved'?checkupStepSaved():checkupStepPhotos();
 const sub=[checkup.row&&checkup.row.subject,String(checkup.row&&checkup.row.title||'').trim().slice(0,42)].filter(Boolean).join(' · ');
 panel.innerHTML=`<header class="grove-checkup-head"><div><h2>核对这份作业</h2><p class="small muted">${esc(sub)}</p></div><button type="button" class="grove-checkup-close" data-checkup-close aria-label="关闭核对">✕</button></header><div class="grove-checkup-body">${step}</div>`;
}
async function checkupUploadFiles(files){
 if(!checkup)return;
 const own=checkupOwner(),c=own.c;
 const room=3-c.photos.length;
 const list=[...files].slice(0,room);
 for(const f of list){
  if(!checkupOwns(own)){checkupStale(own);return}
  if(!/^image\/(jpeg|png|webp)$/.test(f.type)){c.error='只支持 JPG/PNG/WebP 照片';checkupPaint();continue}
  if(f.size>20*1024*1024){c.error='单张照片不能超过 20MB';checkupPaint();continue}
  c.uploading=c.photos.length+1;c.error='';c.errorKind='';checkupPaint();
  try{
   const r=await apiFetch('/api/upload',{method:'POST',signal:AbortSignal.timeout(120000),headers:{'X-Family-Token':data.token,'X-File-Name':encodeURIComponent(f.name),'Content-Type':'application/octet-stream'},body:f});
   const j=await r.json().catch(()=>({}));
   if(!checkupOwns(own)){checkupStale(own);return}
   if(!r.ok||!j.attachment)throw Error(j.error||('照片保存失败（'+r.status+'）'));
   if(c.photos.length<3)c.photos.push(j.attachment);
  }catch(err){if(!checkupOwns(own)){checkupStale(own);return}c.error=(err.message||'照片保存失败')+'（已保存的照片还在，可以重试）'}
  c.uploading='';checkupPaint();
 }
 c.uploading='';checkupPaint();
}
async function checkupRun(){
 if(!checkup||checkup.step!=='photos'||!checkup.photos.length)return;
 const own=checkupOwner(),c=own.c;
 c.step='busy';c.error='';c.errorKind='';checkupPaint();
 const req={attachments:c.photos.map(p=>p.id),subject_hint:String(c.row&&c.row.subject||''),child:own.child};
 try{
  const r=await apiFetch('/api/wrong/annotate',{method:'POST',signal:AbortSignal.timeout(180000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify(req)});
  const j=await r.json().catch(()=>({}));
  if(!checkupOwns(own)){checkupStale(own);return}
  if(!r.ok){
   const llm=r.status===503||j.code==='llm_unavailable'||/模型|LLM|连不上|不可用/i.test(String(j.error||''));
   c.step='photos';c.errorKind=llm?'llm':'error';
   c.error=llm?'现在没连上模型，稍后再核对；照片已保存，可先写反馈。':(j.error||j.message||('核对失败（'+r.status+'）'));
   checkupPaint();return;
  }
  c.draft=j;c.items={};checkupFlatten().forEach((x,i)=>{c.items[i]=true});c.step='review';checkupPaint();
 }catch(err){
  if(!checkupOwns(own)){checkupStale(own);return}
  c.step='photos';c.errorKind='error';
  c.error=(err&&err.name==='TimeoutError')?'核对等了太久没有结果，照片还在；可以稍后再试，或先写反馈。':('核对失败：'+((err&&err.message)||'网络错误')+'（照片已保存）');
  checkupPaint();
 }
}
// One checkup context owns its upload, model and save replies. A reply that returns after the parent switched child or
// task, opened another checkup or restarted this one is dropped, error and cleanup paths included, so an older operation
// can never write into the newer context or issue a dependent write for it.
function checkupOwner(){const c=checkup;return c?{c:c,gen:c.gen,child:child,task:String(c.row&&c.row.task_id||'')}:null}
function checkupOwns(o){return !!o&&checkup===o.c&&o.c.gen===o.gen&&child===o.child&&String(o.c.row&&o.c.row.task_id||'')===o.task}
function checkupStale(o){
 // Only the very same context (same object and generation, e.g. the child filter moved under it) clears its own busy marks.
 if(!o||checkup!==o.c||o.c.gen!==o.gen)return;const c=o.c;let changed=false;
 if(c.step==='busy'){c.step='photos';changed=true}
 if(c.uploading){c.uploading='';changed=true}
 if(c.saving){c.saving=false;c.notSaved=true;changed=true}
 if(changed){c.error='孩子或作业已切换，这次结果没有采用；照片和草稿还在，回到原作业可重试（同一份不会重复写）。';checkupPaint()}
}
async function checkupSave(attempt){
 if(!checkup||checkup.step!=='review'||checkup.saving)return;
 const own=checkupOwner(),c=own.c;
 const flat=checkupFlatten();
 const items=flat.map((x,i)=>({x:x,i:i})).filter(o=>c.items[o.i]!==false).map(o=>{
  const rg=o.x.rg||{};
  return {attachment:(o.x.att&&o.x.att.id)||'',label:String(rg.label||''),text:String(rg.text||''),answer:String(rg.answer||''),correction:String(rg.correction||''),topic_hint:String(rg.topic_hint||''),error_hint:String(rg.error_hint||'')};
 });
 if(!items.length)return;
 if(attempt===undefined)attempt=0;
 if(!c.requestKey)c.requestKey=checkupHex32();
 c.saving=true;c.error='';checkupPaint();
 const payload={child:own.child,day:groveDay||data.today,subject:String(c.row&&c.row.subject||''),request_key:c.requestKey,items:items};
 if(attempt===0&&c.row&&c.row.task_id)payload.task_id=c.row.task_id;
 try{
  const r=await apiFetch('/api/wrong/save',{method:'POST',signal:AbortSignal.timeout(60000),headers:{'Content-Type':'application/json','X-Family-Token':data.token},body:JSON.stringify(payload)});
  const j=await r.json().catch(()=>({}));
  if(!checkupOwns(own)){checkupStale(own);return}
  if(r.status===409&&j.code==='wrong_task_changed'){
   // The task this checkup belongs to changed: keep the draft, selection, link and request key, and let the parent decide.
   // Never fall back to an unlinked save on its own.
   c.saving=false;c.notSaved=true;c.taskConflict=true;
   c.error=(j.error||'这件作业刚有变化')+'：错题还没有保存，草稿和勾选都还在。可关闭后重新打开这件作业再存，或明确选择不关联这件作业、单独存入。';
   checkupPaint();return;
  }
  if(!r.ok){
   c.saving=false;c.notSaved=!!j.not_saved;
   c.error=(j.error||('保存失败（'+r.status+'）'))+(j.not_saved?'（未保存）':'');
   checkupPaint();return;
  }
  c.saving=false;c.notSaved=false;c.taskConflict=false;c.savedUnlinked=attempt===1;
  c.savedCount=Number(j.count||items.length);
  c.step='saved';checkupPaint();
  try{await load(false)}catch(err){}
 }catch(err){
  if(!checkupOwns(own)){checkupStale(own);return}
  if(!checkupOwns(own)){checkupStale(own);return}
  c.saving=false;c.notSaved=true;
  c.error=(err&&err.name==='TimeoutError')?'保存等了太久，结果未确认；可以重试（同一份不会重复写）。':('保存失败：'+((err&&err.message)||'网络错误')+'（未保存）');
  checkupPaint();
 }
}
async function checkupGotoWrong(){
 checkupClose();
 groveScope='open';groveTab='wrong';
 try{groveCloseDetail()}catch(err){}
 try{await load(false)}catch(err){}
 render();
 const panel=document.querySelector('.grove-board-scroll');if(panel)panel.scrollTop=0;
}
document.addEventListener('change',e=>{
 const f=e.target.closest('[data-checkup-photo-input]');
 if(f){const files=[...(f.files||[])];f.value='';checkupUploadFiles(files);return}
 const it=e.target.closest('[data-checkup-item]');
 if(it&&checkup){checkup.items[Number(it.dataset.checkupItem)]=!!it.checked;checkupPaint()}
});
window.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&document.querySelector('.grove3.is-checkup')){e.stopPropagation();e.preventDefault();checkupClose();}
},true);
