// Actual calendar.js groveRowHTML (plus its real date/badge helpers) in a VM: an open row visibly shows its necessary
// role dates (今天完成 + 明天交回) instead of hiding them in screen-reader-only text, while a parent plan, unknown dates,
// same-day duplicates, an existing 明天带 badge, a drawn multi-day span and closed rows add no extra visible chip.
// Fictional data only; no network, model or storage.
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const cal=fs.readFileSync(path.join(__dirname,'calendar.js'),'utf8');
const cut=(src,a,b)=>{const i=src.indexOf(a),j=src.indexOf(b,i+1);assert(i>=0&&j>i,'slice '+a);return src.slice(i,j)};
const end="+'</button></article>';";
const ctx={esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
 groveSelected:null,groveDay:'2026-11-04',data:{today:'2026-11-04'},grovePlanBadgeHTML:()=>null,groveClock:()=>'',
 groveWorkProgressHTML:()=>'',groveIsCancelled:r=>r.status==='cancelled',groveSpanInfo:r=>r.__span||null,groveSpanHTML:r=>r.__spanHTML||'',
 groveWorkGap:()=>null,groveSubjectClass:()=>'math',groveCheckHTML:()=>'',groveCardHeadHTML:()=>'',groveVersionLine:()=>'',groveFollowUpsHintHTML:()=>''};
vm.createContext(ctx);
vm.runInContext(cut(cal,'function groveTitleText(r){','// 卡片正文第一行常把标题')+cut(cal,'function groveStripTitlePrefix','// 徽章只从原文已有')
 +cut(cal,'function groveMark(i)','// 行内日期事实')+cut(cal,'function groveWork(r){','// Build 320')
 +cut(cal,'function groveRowFactWords(f,today){','function groveStatusHTML(r){')+cut(cal,'function groveRowHTML(r){',end)+end+'\n}',ctx);
const row=r=>vm.runInContext('groveRowHTML',ctx)(Object.assign({id:'AGENT-x',title:'数学：完成《计算小卡》第4页1—6题',subject:'数学',category:'school',kind:'task'},r));
const chips=html=>{
 const grab=re=>{const m=html.match(re);return m?[...m[1].matchAll(/data-fact="([^"]*)">([^<]*)/g)].map(x=>x[1]+':'+x[2]):[]};
 return {visible:grab(/<span class="grove-chips is-facts" data-row-dates>(.*?)<\/span><\/span>/),sr:grab(/<span class="grove-chips is-facts grove-sr">(.*?)<\/span><\/span>/)};
};
const complete={role:'complete',label:'完成',value:'2026-11-04',known:true};
const handback={role:'due',label:'交回',value:'2026-11-05',known:true};
const lines=['完成数学《计算小卡》第4页第1—6题。','不用抄题，直接写得数。','今晚做完，已做过的不用再做一遍。'];
// The fictional BM case: completion tonight and handback tomorrow stay two separate visible role chips.
assert.deepEqual(chips(row({lines,facts:[complete,handback]})),{visible:['complete:今天完成','due:明天交回'],sr:[]},'BM row shows 今天完成 and 明天交回 visibly');
// A parent's own planned day is never a handback chip.
assert.deepEqual(chips(row({lines,facts:[{role:'scheduled',label:'计划',value:'2026-11-04',known:true},handback]})),{visible:['due:明天交回'],sr:[]},'parent plan is not a handback');
// An unknown date is not guessed or shown as a new visible reminder; it stays for screen readers only.
assert.deepEqual(chips(row({lines,facts:[{role:'submit',label:'交回',value:'',known:false}]})),{visible:[],sr:['submit:交回 日期未写明']},'unknown date stays unguessed');
// Same role, same day: one chip.
assert.deepEqual(chips(row({lines,facts:[complete,{...complete},handback]})).visible,['complete:今天完成','due:明天交回'],'same role/day once');
// True equivalence only: a visible 明天带 badge and a typed bring fact for the same day are one bring, so the bring fact adds
// no second visible chip — but the same day word never covers another role: the teacher's inspection, the handback, a teacher
// check, an event, the completion and a submit on that day all stay visible, each in its own role words.
const bringFact={role:'due',label:'带来',kind:'bring',state:'next_morning',value:'2026-11-05',known:true};
const bring=row({lines:['明天带《单词听写本》。'],facts:[bringFact]});
assert.match(bring,/grove-badge is-bring">明天带</);assert.deepEqual(chips(bring),{visible:[],sr:['due:明天带来']},'bring badge and bring fact are one bring');
const inspect={role:'due',kind:'inspection',label:'检查',value:'2026-11-05',known:true};
assert.deepEqual(chips(row({lines:['明天带《订正本》。'],facts:[inspect]})),{visible:['due:明天检查'],sr:[]},'bringing tomorrow is not the teacher inspecting tomorrow');
const others=[inspect,handback,{role:'check',label:'核对',value:'2026-11-05',known:true},{role:'due',label:'活动',value:'2026-11-05',known:true},
 {...complete,value:'2026-11-05'},{role:'submit',label:'交',value:'2026-11-05',known:true}];
assert.deepEqual(chips(row({lines:['明天带《订正本》。'],facts:[bringFact,...others]})),
 {visible:['due:明天检查','due:明天交回','check:明天核对','due:明天活动','complete:明天完成','submit:明天交'],sr:['due:明天带来']},'one same-day bring badge hides only the bring');
// A 明早交 badge (untyped 交) proves only its own literal words: handback, inspection, teacher check stay visible.
const jiao=row({lines:['明早交。'],facts:[{...handback,state:'next_morning'},{...inspect,state:'next_morning'},{role:'check',label:'核对',state:'next_morning',value:'2026-11-05',known:true}]});
assert.match(jiao,/grove-badge is-bring">明天交</);
assert.deepEqual(chips(jiao),{visible:['due:明天交回','due:明天检查','check:明天核对'],sr:[]},'明天交 does not equal 交回/检查/核对; next_morning keeps each role word');
assert.deepEqual(chips(row({lines:['明早交。'],facts:[{role:'submit',label:'交',value:'2026-11-05',known:true}]})).visible,[],'identical visible 明天交 wording once');
assert.deepEqual(chips(row({lines,facts:[{role:'submit',label:'交',value:'2026-11-05',known:true}]})).visible,['submit:明天交'],'without that badge the submit is visible');
// next_morning is only the time 明天; the action comes from the fact's own saved role/kind/label. A plain work deadline (typed
// deadline or untyped 截止) reads 明天截止 and never gains an invented 交, so a literal 明天交 badge does not swallow it either.
for(const f of [{role:'due',label:'截止',state:'next_morning',value:'2026-11-05',known:true},{role:'due',kind:'deadline',label:'截止',state:'next_morning',value:'2026-11-05',known:true}]){
 const v=chips(row({lines,facts:[f]})).visible;
 assert.deepEqual(v,['due:明天截止'],'plain next-morning deadline reads 明天截止');assert(!v.some(x=>/交/.test(x)),'a plain deadline is never a handback');
 assert.deepEqual(chips(row({lines:['明早交。'],facts:[f]})).visible,['due:明天截止'],'a literal 明天交 badge is not the same action as a plain deadline');
}
// Each next_morning role word, read from the shared helper: its own saved meaning; an unknown action stays the bare time.
const word=(f,extra={})=>vm.runInContext('groveRowFactWords',ctx)({value:'2026-11-05',known:true,state:'next_morning',...f,...extra},'2026-11-04');
for(const [f,w] of [[{role:'due',kind:'deadline',label:'截止'},'明天截止'],[{role:'due',label:'截止'},'明天截止'],[{role:'due',label:'完成'},'明天截止'],
 [{role:'due',kind:'handback',label:'交回'},'明天交回'],[{role:'due',kind:'handback'},'明天交回'],[{role:'due',kind:'bring',label:'带来'},'明天带来'],
 [{role:'due',kind:'inspection',label:'检查'},'明天检查'],[{role:'check',label:'核对'},'明天核对'],[{role:'complete',label:'完成'},'明天完成'],
 [{role:'submit',label:'先提交'},'明天交'],[{role:'other'},'明天']])assert.equal(word(f),w,'next_morning word '+JSON.stringify(f));
assert.equal(word({role:'due',kind:'deadline',label:'截止'},{state:''}),'明天截止','a plain deadline reads the same with or without next_morning');
// The status pill helper shares the same words (plain deadline 明天截止; bring/handback keep theirs).
vm.runInContext(cut(cal,'function groveStatusHTML(r){','// 家庭安排是家长自己的计划'),ctx);
const pill=f=>vm.runInContext('groveStatusHTML',ctx)({when:'later',facts:[{value:'2026-11-05',known:true,state:'next_morning',...f}]}).replace(/<[^>]*>/g,'');
assert.equal(pill({role:'due',kind:'deadline',label:'截止'}),'明天截止','status: plain deadline is not 明天交');
assert.equal(pill({role:'due',kind:'bring',label:'带来'}),'明天带来','status: bring keeps 带来');
assert.equal(pill({role:'due',kind:'handback',label:'交回'}),'明天交回','status: handback keeps 交回');
// Overdue role dates keep their role word; two different roles overdue by the same days are not one chip.
const late={value:'2026-11-03',state:'overdue',known:true};
assert.deepEqual(chips(row({lines,facts:[{...handback,...late},{role:'check',label:'核对',...late},{role:'due',label:'截止',...late}]})).visible,
 ['due:交回 已过期 1 天','check:核对 已过期 1 天','due:已过期 1 天'],'overdue keeps role words');
// Proven same role/action/day/wording: one chip. Same day, different roles or the same role on different days: both stay.
assert.deepEqual(chips(row({lines,facts:[inspect,{...inspect}]})).visible,['due:明天检查'],'identical inspection once');
assert.deepEqual(chips(row({lines,facts:[{...handback,value:'2026-11-06'},handback]})).visible,['due:后天交回','due:明天交回'],'two handback days stay');
// Unknown stays unknown even beside a same-day badge; cancelled/closed rows add no visible reminder for the counterexample.
assert.deepEqual(chips(row({lines:['明天带《订正本》。'],facts:[{...inspect,value:'',known:false}]})),{visible:[],sr:['due:检查 日期未写明']},'unknown inspection unguessed');
for(const extra of [{closed:true},{status:'cancelled'}])assert.deepEqual(chips(row({lines:['明天带《订正本》。'],...extra,facts:[inspect]})),{visible:[],sr:['due:明天检查']},'closed/cancelled inspection quiet');
// A parent plan badge and the 4-badge cap never hide a necessary role date; the chips sit outside the badge cap and +N.
ctx.grovePlanBadgeHTML=x=>x.__plan?{label:x.__plan,html:`<span class="grove-badge is-plan">${x.__plan}</span>`}:null;
const busy=row({__plan:'家里安排',lines:['明天带《订正本》，家长签字。','明早交，不用录音，不用抄写，不用上传。'],facts:[bringFact,...others]});
assert.equal((busy.match(/<span class="grove-badges">(.*?)<\/span><\/span>/)[1].match(/class="grove-badge is-(?!more)/g)||[]).length,4,'four badges');
assert.match(busy,/grove-badge is-more">\+3</);assert.doesNotMatch(busy.match(/<span class="grove-badges">(.*?)<\/span><\/span>/)[1],/data-fact/);
assert.deepEqual(chips(busy),{visible:['due:明天检查','due:明天交回','check:明天核对','due:明天活动','complete:明天完成'],sr:['due:明天带来']},'plan + cap keep role dates');
ctx.grovePlanBadgeHTML=()=>null;
// A drawn multi-day span already shows the work end; only the separate handback is added.
assert.deepEqual(chips(row({lines,__spanHTML:'<div class="grove-span"></div>',facts:[{...complete,value:'2026-11-06'},{...handback,value:'2026-11-07'}]})).visible,['due:周六交回'],'span keeps handback only');
// Closed and cancelled rows add no new visible date reminder.
for(const extra of [{closed:true},{status:'cancelled'}])assert.deepEqual(chips(row({lines,...extra,facts:[complete,handback]})),{visible:[],sr:['complete:今天完成','due:明天交回']},'closed/cancelled stay quiet');
// Root's trigger with the REAL span helpers in place of the stubs above: published 11/4, a plain typed deadline next_morning
// and a 明天带 line. The bring badge keeps the actual span empty, so the deadline stays a visible 明天截止, never 明天交.
const stubSpan=ctx.groveSpanHTML,stubInfo=ctx.groveSpanInfo;
vm.runInContext(cut(cal,'function groveDatePart(v){','function groveSpanSummary(r){'),ctx);
assert(vm.runInContext('groveSpanHTML',ctx)!==stubSpan&&vm.runInContext('groveSpanInfo',ctx)!==stubInfo,'actual span helpers replace the stubs');
const trigger={lines:['完成数学《计算小卡》第4页第1—6题。','明天带《订正本》。'],facts:[{role:'published',label:'发布',value:'2026-11-04 15:50',known:true},
 {role:'due',kind:'deadline',label:'截止',value:'2026-11-05',known:true,state:'next_morning'}]};
const triggerRow=row(trigger);
assert.equal(vm.runInContext('groveSpanHTML',ctx)(Object.assign({id:'AGENT-x',title:'数学：完成《计算小卡》第4页1—6题',subject:'数学',category:'school',kind:'task'},trigger)),'','actual span is empty here');
assert.match(triggerRow,/grove-badge is-bring">明天带</);
assert.deepEqual(chips(triggerRow),{visible:['due:明天截止'],sr:[]},'the plain deadline stays visible as 明天截止');
assert.doesNotMatch(triggerRow,/明天交/,'no invented handback on the row');
console.log('grove row role dates ok');
