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
console.log(JSON.stringify({passed:true,model_calls:0}));
