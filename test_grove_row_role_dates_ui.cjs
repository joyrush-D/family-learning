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
 const grab=re=>{const m=html.match(re);return m?[...m[1].matchAll(/data-fact="([^"]*)">([^<]*)</g)].map(x=>x[1]+':'+x[2]):[]};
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
// An existing 明天带 badge already says the day; the bring fact does not add a second visible chip.
const bring=row({lines:['明天带《单词听写本》。'],facts:[{role:'due',label:'带来',kind:'bring',state:'next_morning',value:'2026-11-05',known:true}]});
assert.match(bring,/grove-badge is-bring">明天带</);assert.deepEqual(chips(bring),{visible:[],sr:['due:明天带来']},'bring badge not duplicated');
// A drawn multi-day span already shows the work end; only the separate handback is added.
assert.deepEqual(chips(row({lines,__spanHTML:'<div class="grove-span"></div>',facts:[{...complete,value:'2026-11-06'},{...handback,value:'2026-11-07'}]})).visible,['due:周六交回'],'span keeps handback only');
// Closed and cancelled rows add no new visible date reminder.
for(const extra of [{closed:true},{status:'cancelled'}])assert.deepEqual(chips(row({lines,...extra,facts:[complete,handback]})),{visible:[],sr:['complete:今天完成','due:明天交回']},'closed/cancelled stay quiet');
console.log('grove row role dates ok');
