// Actual calendar.js groveWork/groveBadges in a VM: a teacher's 明早我抽听/明早抽听 (its own check fact) is never the child's
// 明天交 handback, an actual 明早交 still is, and carrying《单词听写本》is not a 课堂听写. Fictional data, no network or model.
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const cal=fs.readFileSync(path.join(__dirname,'calendar.js'),'utf8');
const cut=(src,a,b)=>{const i=src.indexOf(a),j=src.indexOf(b,i+1);assert(i>=0&&j>i,'slice '+a);return src.slice(i,j)};
const ctx={};vm.createContext(ctx);
vm.runInContext(cut(cal,'function groveWork(r){','// Build 320')+cut(cal,'function groveBadges(r){','// 行内日期事实'),ctx);
const badges=r=>JSON.parse(JSON.stringify(vm.runInContext('groveBadges',ctx)(r)));
const labels=r=>badges(r).shown.map(b=>b.kind+':'+b.label);
const checkFact={role:'check',label:'检查',value:'2026-11-05'};
const check={title:'朗读《风经过小巷》第2、3自然段',lines:['各读两遍，读给家长听。','不用录音，也不用上传，明早我抽听。'],facts:[checkFact],work:{kind:'read_aloud',label:'朗读'}};
assert.deepEqual(badges(check),{shown:[{kind:'quiet',label:'不用录音'},{kind:'quiet',label:'不用上传'},{kind:'quiet',label:'读给家长'}],extra:0},
 'the teacher check keeps its negations and method and never reads as the child\'s 明天交');
assert.deepEqual(check.facts,[{role:'check',label:'检查',value:'2026-11-05'}],'its own check fact is left as it is');
for(const line of ['明早抽听第3自然段。','明早我抽听，不用上传。'])
 assert(!labels({lines:[line],facts:[checkFact],work:{kind:'read_aloud',label:'朗读'}}).some(l=>l.includes('交')),'抽听 is not 交回: '+line);
assert(labels({lines:['订正练习册第12页。','明早交给组长，我再检查。'],facts:[checkFact],work:{kind:'practice',label:'做题'}}).includes('due:明天交'),
 'an actual 明早交 still shows the child\'s handback even beside a teacher check');
assert(labels({lines:['抄写第5课生字一遍。','明早交。'],work:{kind:'practice',label:'做题'}}).includes('due:明天交'),'a plain 明早交 is a handback');
for(const line of ['明天英语课带《单词听写本》，不用在家练习。','明天带《单词听写本》到英语课。']){
 const got=labels({lines:[line],work:{kind:'errand',label:'带物品'}});
 assert(!got.some(l=>l.includes('听写')||l.startsWith('due:')),'carrying《单词听写本》is not a 课堂听写: '+got);
}
assert(labels({lines:['明天带《单词听写本》到英语课。'],work:{kind:'errand',label:'带物品'}}).includes('bring:明天带'),'the carry keeps its 明天带');
assert(labels({lines:['明天课堂听写Unit 5第1至8个单词。'],work:{kind:'dictation',label:'听写'}}).includes('due:课堂听写'),'a real dictation still reads 课堂听写');
// Full requirements: every line keeps its own number past ②; the row never falls back to a fixed two-mark list.
const marks=JSON.parse(JSON.stringify(vm.runInContext(cut(cal,'function groveMark(i){','function groveBadges(r){')+';[0,1,2,3,19,20].map(groveMark)',vm.createContext({}))));
assert.deepEqual(marks,['①','②','③','④','⑳','(21)'],'the third and fourth requirement are numbered, never undefined');
assert(!marks.some(m=>/undefined|NaN/.test(m)),'no literal undefined or NaN');
const rowAt=cal.indexOf('const on=r.id===groveSelected');assert(rowAt>0,'row renderer');
assert(!cal.includes("['①','②'][")&&cal.slice(rowAt,rowAt+9000).includes('groveMark(i)'),'the row numbers each point with groveMark');
// Title dedup on the actual card and detail own-line projections (calendar.js grovePoints and the detail's own statements, run as
// they are; only esc is a collaborator). A line loses the title only where it begins with the whole title. Any wording before the
// title (今晚/明早/上午/周末, a condition, unknown ones too, and date-only 今天/明天) keeps the complete original line, so the
// completion-night math row never shrinks to its tail or to the stored ISO date. Methods, negations, numbers and the ordinary
// title-at-start cleanup read as before.
const own=vm.createContext({esc:s=>String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')});
vm.runInContext(cut(cal,'function groveTitleText(r){','function groveMark(i){'),own);
vm.runInContext('function groveDetailOwn(r){'+cut(cal,' const titleText=groveTitleText(r);',' const plan=grovePlanLines(r);')+'return {lines:detailLines,neg:negLines,standards,negHTML}}',own);
const plain=x=>JSON.parse(JSON.stringify(x));
const card=r=>plain(vm.runInContext('grovePoints',own)(r).points),detail=r=>plain(vm.runInContext('groveDetailOwn',own)(r));
const mathTitle='数学：完成练习册第12页第2至4题',tonight='今晚完成练习册第12页第2至4题，写出计算过程，明天交回';
const math={id:'AGENT-M',subject:'数学',title:mathTitle,lines:[tonight],facts:[{role:'complete',label:'完成',value:'2026-11-04',known:true}]};
assert.deepEqual(card(math),[tonight],'the card keeps 今晚 in the whole original line, never only 写出计算过程，明天交回');
assert.deepEqual(detail(math),{lines:[tonight],neg:[],standards:'<ul class="grove-standards"><li data-detail-line="0">'+tonight+'</li></ul>',negHTML:''},
 'the detail keeps the same whole line');
assert(!card(math).some(p=>p==='写出计算过程，明天交回'||/\d{4}-\d{2}-\d{2}/.test(p)),'neither the bare tail nor the stored ISO date stands in for tonight');
assert.deepEqual(math.lines,[tonight],'the own line is left as it is');
const mathRow=lines=>({subject:'数学',title:mathTitle,lines});
for(const lead of ['明早','今早','早上','上午','中午','下午','晚上','明晚','夜里','睡前','周末','本周末','周六上午','放学后','今晚 ',
 '如果下雨，','下雨的话','做完语文后','有家长陪同时','今天','明天','今天晚上']){
 const line=lead+'完成练习册第12页第2至4题，写出计算过程';
 assert.deepEqual(card(mathRow([line])),[line],'the card keeps the lead '+lead);
 assert.deepEqual(detail(mathRow([line])).lines,[line],'the detail keeps the lead '+lead);
}
assert.deepEqual(card({subject:'语文',title:'语文：朗读第5课两遍',lines:['明早朗读第5课两遍，读给同桌听。']}),['明早朗读第5课两遍，读给同桌听。'],'a morning lead stays');
const weekend={subject:'英语',title:'英语：跟读Unit 4两遍',lines:['周末跟读Unit 4两遍，读完请家长签字。','不用录音。']};
assert.deepEqual(card(weekend),['周末跟读Unit 4两遍，读完请家长签字。','不用录音。'],'a weekend lead stays on the card with its negation');
assert.deepEqual(detail(weekend),{lines:['周末跟读Unit 4两遍，读完请家长签字。'],neg:['不用录音。'],
 standards:'<ul class="grove-standards"><li data-detail-line="0">周末跟读Unit 4两遍，读完请家长签字。</li></ul>',
 negHTML:'<section class="grove-card grove-detail-neg"><h3>不做什么</h3><ul class="grove-neg-list"><li>不用录音。</li></ul></section>'},'and in the detail');
assert.deepEqual(card({subject:'科学',title:'科学：观察豆芽并记录',lines:['如果豆芽已经发芽，观察豆芽并记录，画出第一片叶子。']}),
 ['如果豆芽已经发芽，观察豆芽并记录，画出第一片叶子。'],'a leading condition stays');
// Ordinary cleanup is unchanged: a line that begins with the whole title drops only that title; a title-only line stays whole;
// an exact repeat shows once; numbering, methods, negations and numbers read as they were.
assert.deepEqual(card(mathRow(['完成练习册第12页第2至4题，写出计算过程，明天交回'])),['写出计算过程，明天交回'],'title-at-start cleanup on the card');
assert.deepEqual(detail(mathRow(['完成练习册第12页第2至4题。写出计算过程。'])).lines,['写出计算过程。'],'title-at-start cleanup in the detail');
assert.deepEqual(card(mathRow(['完成练习册第12页第2至4题。'])),['完成练习册第12页第2至4题。'],'a title-only line is never emptied');
assert.deepEqual(card(mathRow(['完成练习册第12页第2至4题，写出计算过程','写出计算过程。'])),['写出计算过程'],'an exact repeat still shows once');
const mixed=mathRow([tonight,'不用抄题，第4题只写算式','一、用竖式计算，每题检查2遍，错题订正3遍']);
assert.deepEqual(card(mixed),[tonight,'不用抄题，第4题只写算式','用竖式计算，每题检查2遍，错题订正3遍'],'method, negation and numbers stay whole on the card');
assert.deepEqual(detail(mixed).lines,[tonight,'用竖式计算，每题检查2遍，错题订正3遍'],'the detail requirements');
assert.deepEqual(detail(mixed).neg,['不用抄题，第4题只写算式'],'the detail 不做什么');
// Root's frozen seven cases (title 完成练习册第12页第2至4题): four keep their period and every suffix; plain title-at-start may
// still simplify; a different page/range and a negation are never deleted. Each alone and all in one row, card and detail.
const T='完成练习册第12页第2至4题';
const keep=['今晚'+T+'，写出计算过程，明天交回','明早'+T+'，不用抄题','今早'+T+'，家长签字后交回','本周末'+T+'，只做圈出的两题'];
const plainLine=T+'，写出计算过程',other='完成练习册第13页第2至5题',neg='不用原题';
for(const line of keep){
 assert.deepEqual(card(mathRow([line])),[line],'frozen: the card keeps '+line);
 assert.deepEqual(detail(mathRow([line])).lines,[line],'frozen: the detail keeps '+line);
}
assert.deepEqual(card(mathRow([plainLine])),['写出计算过程'],'frozen control: plain title-at-start still simplifies');
assert.deepEqual(card(mathRow([other])),[other],'frozen control: a different page and range stays');
assert.deepEqual(detail(mathRow([other])).lines,[other],'frozen control: a different page and range stays in the detail');
assert.deepEqual(card(mathRow([plainLine,neg])),['写出计算过程',neg],'frozen control: the negation stays on the card');
assert.deepEqual(detail(mathRow([plainLine,neg])).neg,[neg],'frozen control: the negation stays in 不做什么');
const seven=mathRow([...keep,plainLine,other,neg]);
assert.deepEqual(card(seven),[...keep,'写出计算过程',other,neg],'frozen: all seven in one card');
assert.deepEqual(detail(seven),{lines:[...keep,'写出计算过程',other],neg:[neg],
 standards:'<ul class="grove-standards">'+[...keep,'写出计算过程',other].map((l,i)=>'<li data-detail-line="'+i+'">'+l+'</li>').join('')+'</ul>',
 negHTML:'<section class="grove-card grove-detail-neg"><h3>不做什么</h3><ul class="grove-neg-list"><li>'+neg+'</li></ul></section>'},'frozen: all seven in one detail');
const rowSrc=cal.slice(rowAt,rowAt+9000);
assert(cal.slice(rowAt-200,rowAt).includes('function groveRowHTML(r){')&&rowSrc.startsWith('const on=r.id===groveSelected,planBadge=grovePlanBadgeHTML(r),pts=grovePoints(r)')&&rowSrc.includes('${esc(p)}</span>'),
 'the row shows exactly these grovePoints');
console.log(JSON.stringify({passed:true,model_calls:0}));
