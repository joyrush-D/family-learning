// Web 学习进展首屏与“记一笔”（AC06/AC13）。全虚构：test_calendar_learning 的一周数据（服务端时钟固定 2026-10-28），另加一个
// 没有任何记录的虚构孩子示例丙，由真实 app 服务提供；Headless Chromium 360×720、360×800、1440×900，每个尺寸一份新数据。
// 有记录时首屏不滚动就能看到标题旁“记一笔”、科目/记录日筛选和已存列表；原录入表单只有一份，在列表之后。“记一笔”到原表单、光标在观察栏，
// 不改已填内容。选已有虚构 WAV，转写用页面内模拟 503（不调用转写服务），原音照样保存再手填；保存回执丢失时输入和提交标识保留，
// 同一次提交重试只存一条，保存后表单和“已保存”不被新卡片推走。保存失败、取消选文件都不改输入。“回列表”回到列表开头，
// 按科目、记录日找到刚存的同一记录与原音。刷新重开为同一记录、同一记录日，原音逐字节一致，不进错题本。未保存的文字和照片
// 经重绘、换页签、换孩子仍留在原孩子，不带到别的孩子。没有记录的孩子直接看到并使用记一笔；原作业“只看这份作业”照旧。
// 有普通进展时从实际原入口打开，首条普通进展不滚动就在可见范围；同科普通进展、原错题、课程记录三组依次，各组原顺序、状态与筛选照旧；
// 还没有普通进展时原错题仍是第一条。
// 每节独立记录通过与否和首屏几何（RESULT.json），任一节失败退出码为 1。无产品模型调用、家庭数据、登录、可见窗口或弹窗。
// Usage: FAMILY_TEST_PYTHON=python3.11 PLAYWRIGHT_MODULE=/path/to/playwright node test_learning_first_view_ui.cjs [out-dir]
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),zlib=require('node:zlib'),{spawn}=require('node:child_process');
const {setTimeout:delay}=require('node:timers/promises');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const out=process.argv[2]||fs.mkdtempSync(path.join(require('node:os').tmpdir(),'learning-first-view-ui-'));fs.mkdirSync(out,{recursive:true});
const TODAY='2026-10-28',YESTERDAY='2026-10-27',T01='虚构数学作业：有理数加法';
const VIEWS=[[360,720],[360,800],[1440,900]],SECTIONS=11;
// 全虚构的空白 WAV（只有文件头）与纯色 PNG，用来核对原件逐字节保存
const wav=Buffer.concat([Buffer.from('RIFF'),Buffer.from([36,0,0,0]),Buffer.from('WAVEfmt '),Buffer.from([16,0,0,0]),
 Buffer.from('01000100401f0000803e000002001000','hex'),Buffer.from('data'),Buffer.alloc(4)]);
function pngOf(w,h){
 const crc=b=>zlib.crc32(b)>>>0,chunk=(type,data)=>{const len=Buffer.alloc(4);len.writeUInt32BE(data.length);const body=Buffer.concat([Buffer.from(type),data]);const c=Buffer.alloc(4);c.writeUInt32BE(crc(body));return Buffer.concat([len,body,c])};
 const ihdr=Buffer.alloc(13);ihdr.writeUInt32BE(w,0);ihdr.writeUInt32BE(h,4);ihdr[8]=8;ihdr[9]=2;
 const raw=Buffer.concat(Array.from({length:h},()=>Buffer.concat([Buffer.from([0]),Buffer.alloc(w*3,0xdd)])));
 return Buffer.concat([Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]),chunk('IHDR',ihdr),chunk('IDAT',zlib.deflateSync(raw)),chunk('IEND',Buffer.alloc(0))]);
}
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
async function eventually(check,label,timeout=10000){
 const until=Date.now()+timeout;let last;
 while(Date.now()<until){try{if(await check())return}catch(e){last=e}await delay(50)}
 throw Error('Timed out: '+label+(last?' ('+last.message+')':''));
}
// 原夹具的同一份虚构一周数据，只多一个没有任何记录的孩子；不改原夹具文件、不写家庭目录
const LAUNCH=`import json,sys
sys.path.insert(0,'.')
import test_calendar_learning as week
week.DOCS['家庭运行规则.md']+='| child-3 | 示例丙 | — | 8岁 | 三年级 |\\n'
week.setUpModule()
app=week.app
app.prepare_assets();server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
print(json.dumps(dict(url='http://127.0.0.1:'+str(server.server_address[1]),ids=week.IDS)),flush=True)
try:server.serve_forever()
finally:server.server_close()`;
async function fixture(tag){
 const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith('FAMILY_')));
 const proc=spawn(process.env.FAMILY_TEST_PYTHON||'python3',['-B','-c',LAUNCH],{cwd:__dirname,env,stdio:['ignore','pipe','pipe']});
 proc.stderr.pipe(fs.createWriteStream(path.join(out,`fixture-${tag}.log`)));
 const info=await new Promise((ok,bad)=>{let buf='';proc.stdout.on('data',d=>{buf+=d;if(buf.includes('\n'))ok(JSON.parse(buf.split('\n')[0]))});proc.on('exit',c=>bad(Error('fixture exited '+c)))});
 const stop=async()=>{
  if(proc.exitCode!==null||proc.signalCode!==null)return;
  const end=new Promise(r=>proc.once('exit',r));proc.kill('SIGINT');await Promise.race([end,delay(3000)]);
  if(proc.exitCode===null&&proc.signalCode===null){proc.kill('SIGKILL');await end}
 };
 return {info,stop};
}
// 页面实际几何（CSS px，相对视口）：手机底部固定导航盖住的部分不算可见；hit 为该元素左上区域确实能被点到（没有被别的层盖住）
const geo=p=>p.evaluate(()=>{
 const covers=[...document.querySelectorAll('body *')].filter(e=>{const s=getComputedStyle(e),b=e.getBoundingClientRect();
  return s.position==='fixed'&&s.visibility!=='hidden'&&b.height>0&&b.width>=innerWidth*0.9&&b.bottom>=innerHeight-1&&b.top>innerHeight/2});
 const usable=Math.min(innerHeight,...covers.map(e=>e.getBoundingClientRect().top));
 const box=el=>{if(!el)return null;const b=el.getBoundingClientRect(),x=Math.min(innerWidth-1,Math.max(0,b.left+Math.min(b.width/2,40))),y=b.top+Math.min(b.height/2,16);
  const h=y>=0&&y<usable?document.elementFromPoint(x,y):null;
  return {top:Math.round(b.top),bottom:Math.round(b.bottom),left:Math.round(b.left),right:Math.round(b.right),height:Math.round(b.height),hit:!!h&&(h===el||el.contains(h))}};
 const q=s=>document.querySelector(s),a=document.activeElement,first=q('.grove-learning-list [data-learning-record],.grove-learning-list [data-progress-record],.grove-learning-list [data-course-record]');
 return {viewport:[innerWidth,innerHeight],usable:Math.round(usable),scrollY:Math.round(scrollY),sideways:document.documentElement.scrollWidth>innerWidth+2,
  title:box(q('#groveListTitle')),add:box(q('[data-learning-add]')),filters:[...document.querySelectorAll('.grove-learning-list [data-grove-learning-filter]')].map(box),
  firstRecord:box(first),firstKind:!first?'':first.dataset.progressRecord?'progress':first.dataset.learningRecord?'wrong':'course',
  firstProgress:box(q('.grove-learning-list [data-progress-record]')),
  form:box(q('[data-grove-manual-root] [data-manual]')),observation:box(q('[data-grove-manual-root] [data-manual-field="observation"]')),
  save:box(q('[data-grove-manual-root] [data-manual-save]')),msg:box(q('[data-grove-manual-root] [data-manual-msg]')),back:box(q('[data-learning-back]')),
  forms:document.querySelectorAll('[data-manual]').length,
  sameHead:!!q('[data-learning-add]')&&q('[data-learning-add]').closest('.grove-list-head')===q('#groveListTitle')?.closest('.grove-list-head'),
  listBeforeEntry:!!q('#groveLearningList')&&!!q('#groveLearningEntry')&&!!(q('#groveLearningList').compareDocumentPosition(q('#groveLearningEntry'))&Node.DOCUMENT_POSITION_FOLLOWING),
  active:a?.dataset?.manualField||a?.id||a?.tagName||''};
});
const onScreen=(b,g)=>!!b&&b.top>=0&&b.bottom<=g.usable&&b.hit;

(async()=>{
 const report={commit:process.env.CANDIDATE||'',started:new Date().toISOString(),sections:[],geometry:[]};
 let browser;
 try{
  browser=await chromium.launch({headless:true});
  for(const [width,height] of VIEWS){
   const tag=`${width}x${height}`,phone=width<900;
   const srv=await fixture(tag),url=srv.info.url+'/',ids=Object.fromEntries(Object.entries(srv.info.ids).map(([k,v])=>[k,String(v)]));
   const p=await browser.newPage({viewport:{width,height}});p.setDefaultTimeout(10000);
   const errors=[],asr={calls:0},dialogs=[],unloads=[];
   let running='';p.on('pageerror',e=>errors.push(running+': '+(e.message||String(e))+' '+String(e.stack||'').slice(0,300)));
   p.on('dialog',d=>{if(d.type()==='beforeunload'){unloads.push(d.message());d.accept().catch(()=>{})}else{dialogs.push(d.message());d.dismiss().catch(()=>{})}});
   // 转写只用页面内模拟回执：503，不重试；请求不到达服务端
   await p.route('**/api/transcribe',route=>{asr.calls++;return route.fulfill({status:503,json:{error:'虚构：转写服务暂不可用'}})});
   const list='.grove-learning-list',panel=p.locator('[data-grove-manual-root] [data-manual]'),field=k=>panel.locator(`[data-manual-field="${k}"]`);
   const section=async(name,fn)=>{running=name;
    try{await fn();report.sections.push({view:tag,name,ok:true})}
    catch(e){report.sections.push({view:tag,name,ok:false,error:String(e.stack||e).slice(0,1800)});
     await p.screenshot({path:path.join(out,`FAIL-${tag}-${report.sections.length}.png`),fullPage:true}).catch(()=>{})}
   };
   const shot=name=>p.screenshot({path:path.join(out,`${name}-${tag}.png`)});  // 视口截图：家长此刻实际看到的
   const learningTab=async()=>{await p.locator('[data-grove-tab="learning"]').first().click();await p.locator(list).waitFor();await panel.locator('[data-manual-save]').waitFor()};
   const toChild=async id=>{await p.locator(`[data-child-filter="${id}"]`).first().click();await p.locator(`[data-child-filter="${id}"][aria-pressed="true"]`).first().waitFor()};
   const settle=async()=>{await p.waitForLoadState('networkidle');await delay(150)};  // 读回与重绘结束后再操作，免得填写中整块重绘
   // 每节从示例甲的学习进展开始；上一节换过孩子也不影响下一节
   const open=async()=>{await p.goto(url);await p.waitForSelector('.grove-tabs');
    if(!await p.locator('[data-child-filter="child-1"][aria-pressed="true"]').count())await toChild('child-1');
    await learningTab();await settle();await p.evaluate(()=>scrollTo(0,0))};
   const filter=k=>p.locator(`${list} [data-grove-learning-filter="${k}"]`);
   const pick=async(k,v)=>{await filter(k).selectOption(v);await eventually(async()=>await filter(k).inputValue()===v,'filter '+k+'='+v,5000)};
   // 每科实际卡片顺序，对照页面读到的同一份服务端数据按当前科目、记录日筛选应有的顺序：普通进展、原错题、课程记录三组依次，组内保持服务端原顺序
   const order=()=>p.evaluate(()=>{
    const value=k=>document.querySelector(`.grove-learning-list [data-grove-learning-filter="${k}"]`)?.value||'',subject=value('subject'),day=value('day'),keep=e=>!day||e.day===day;
    const served=data.today_view[currentChild().id].learning.subjects.filter(s=>!subject||s.subject===subject)
     .map(s=>[s.subject,[...(s.progress||[]).filter(keep).map(e=>'p'+e.record_id),...(s.evidence||[]).filter(keep).map(e=>'w'+e.record_id),...(s.course||[]).filter(keep).map(e=>'c'+e.record_id)]]).filter(([,l])=>l.length);
    const shown=[...document.querySelectorAll('.grove-learning-list [data-learning-subject]')].map(s=>[s.dataset.learningSubject,
     [...s.querySelectorAll('[data-progress-record],[data-learning-record],[data-course-record]')].map(x=>x.dataset.progressRecord?'p'+x.dataset.progressRecord:x.dataset.learningRecord?'w'+x.dataset.learningRecord:'c'+x.dataset.courseRecord)]);
    return {served,shown};
   });
   const reached=async label=>eventually(async()=>{const g=await geo(p);return g.active==='observation'&&onScreen(g.observation,g)},label);
   const values=async()=>({subject:await field('subject').inputValue(),day:await field('day').inputValue(),observation:await field('observation').inputValue(),
    audio:await panel.locator('[data-manual-audio-name]').count()?await panel.locator('[data-manual-audio-name]').innerText():'',
    photo:await panel.locator('[data-manual-photo-name]').count()?await panel.locator('[data-manual-photo-name]').innerText():''});
   const focusOnT01=async()=>{
    await p.locator('[data-grove-tab="calendar"]').first().click();
    await p.locator('[data-grove-open="T01"]').first().click();
    const go=p.locator('#groveDetail [data-detail-progress] .grove-progress-actions [data-progress-goto="learning"]');await go.waitFor();await go.click();
    await p.locator(`${list} [data-learning-focus-bar]`,{hasText:'只看：'+T01}).waitFor();
   };
   const A='虚构甲：口述后手填，提示后能说出单位1',B='虚构甲：语文昨天，朗读停顿更自然',C='虚构丙：第一次记下，观察叶片纹路',D='虚构甲：还没保存的一句';
   try{
    await section('首屏：有记录时不滚动即见标题旁“记一笔”、两项筛选与已存列表；原录入表单只有一份、在列表之后；选数学仍在首屏',async()=>{
     await open();
     const g=await geo(p);report.geometry.push({view:tag,phase:'first',...g});
     assert.equal(g.scrollY,0);assert.equal(g.sideways,false,'no sideways scroll');
     assert.ok(onScreen(g.add,g),'记一笔 on the first screen '+JSON.stringify(g.add));
     assert.ok(g.sameHead,'记一笔 sits in the 学习进展 title header');
     assert.ok(Math.abs((g.add.top+g.add.bottom)/2-(g.title.top+g.title.bottom)/2)<=30,'记一笔 beside the title '+JSON.stringify([g.title,g.add]));
     assert.ok(g.add.height>=(phone?44:32),'记一笔 target height '+g.add.height);
     assert.equal(g.filters.length,2,'subject and record-day filters');
     for(const f of g.filters)assert.ok(onScreen(f,g)&&f.height>=44,'filter fully on the first screen '+JSON.stringify(f)+' usable '+g.usable);
     assert.ok(g.firstRecord&&g.firstRecord.top>=0&&g.firstRecord.top+40<=g.usable&&g.firstRecord.hit,'first saved record on the first screen '+JSON.stringify(g.firstRecord));
     assert.equal(g.firstProgress,null,'this fresh week has no ordinary progress yet');
     assert.equal(g.firstKind,'wrong','without ordinary progress the wrong record is still first');
     assert.equal(g.forms,1,'exactly one entry form: the original, no copy');
     assert.ok(g.listBeforeEntry&&g.form.top>g.firstRecord.top,'the list comes before the entry form');
     assert.equal(await panel.locator('[data-manual-kind="progress"][aria-pressed="true"]').count(),1,'the entry still defaults to 学习进展 here');
     await shot('first');
     await pick('subject','数学');
     const m=await geo(p);report.geometry.push({view:tag,phase:'math',...m});
     for(const f of m.filters)assert.ok(onScreen(f,m),'filters stay on the first screen after 数学');
     assert.ok(m.firstRecord&&m.firstRecord.top+40<=m.usable&&m.firstRecord.hit,'first 数学 record on the first screen '+JSON.stringify(m.firstRecord));
     assert.equal(await p.locator(`${list} [data-learning-subject]`).evaluateAll(a=>a.map(x=>x.dataset.learningSubject).join()),'数学');
     await shot('math');
     await pick('subject','');
    });
    await section('“记一笔”到原表单、光标在观察栏；再点不改已填内容、类型与孩子',async()=>{
     await open();
     await p.locator('[data-learning-add]').click();await reached('记一笔 reaches the original form');
     await p.keyboard.type('虚构：先写半句');
     await field('subject').fill('数学');
     const before=await values();assert.equal(before.observation,'虚构：先写半句','typing lands in 看到的进展或观察');
     await p.evaluate(()=>scrollTo(0,0));
     await p.locator('[data-learning-add]').click();await reached('记一笔 again');
     assert.deepEqual(await values(),before,'记一笔 changes nothing that was filled');
     assert.equal(await panel.locator('[data-manual-kind="progress"][aria-pressed="true"]').count(),1);
     assert.equal(await panel.locator('[data-wrong-child]').inputValue(),'示例甲');
     await field('observation').fill('');await field('subject').fill('');
    });
    await section('选已有音频、丢回执重试：原音保留，同一次提交只存一条；保存后表单与“已保存”留在屏幕上',async()=>{
     await open();
     await p.locator('[data-learning-add]').click();await reached('记一笔');
     const calls=asr.calls;
     await panel.locator('[data-manual-audio]').setInputFiles({name:'虚构口述.wav',mimeType:'audio/wav',buffer:wav});
     await panel.locator('[data-manual-transcribe]').click();
     await panel.locator('[data-manual-voice]',{hasText:'不会自动重试'}).waitFor();
     assert.match(await panel.locator('[data-manual-voice]').innerText(),/原音已保存[\s\S]*直接手填/);
     await delay(300);assert.equal(asr.calls,calls+1,'one transcription attempt, not retried by itself');
     await field('subject').fill('数学');await field('observation').fill(A);
     let saved=null;
     await p.route('**/api/record',async route=>{if(route.request().method()!=='POST'||saved!==null)return route.continue();
      const resp=await route.fetch(),body=await resp.json();assert.equal(resp.status(),200,JSON.stringify(body));saved=String(body.record_id);return route.abort()});
     await panel.locator('[data-manual-save]').click();
     await panel.locator('[data-manual-msg]',{hasText:'没有收到保存结果'}).waitFor();
     assert.ok(saved,'the server saved before the receipt was dropped');
     const kept=await values();assert.equal(kept.observation,A);assert.equal(kept.subject,'数学');assert.match(kept.audio,/虚构口述\.wav/);
     await p.unroute('**/api/record');
     // 记下点“重试”那一刻表单在屏幕上的位置；保存成功、列表多出这一条并整页重绘后，表单应仍在原处
     await p.evaluate(()=>document.addEventListener('pointerdown',()=>{window.__formTop=document.querySelector('[data-grove-manual-root] [data-manual]').getBoundingClientRect().top},{capture:true,once:true}));
     await panel.locator('[data-manual-save]',{hasText:'用同一次提交重试'}).click();
     await panel.locator('[data-manual-msg]',{hasText:'已保存'}).waitFor();
     await p.locator(`${list} [data-progress-record="${saved}"]`).waitFor();
     await settle();
     const g=await geo(p),clickedAt=await p.evaluate(()=>window.__formTop),atBottom=await p.evaluate(()=>Math.abs(scrollY-(document.documentElement.scrollHeight-innerHeight))<=1);
     report.geometry.push({view:tag,phase:'saved',clickedAt,atBottom,...g});
     // 列表多出的这一条不把表单推走：表单留在原处；只有页面已滚到底、表单保存后变短时，浏览器把页面底部对齐，表单才随之下移
     assert.ok(Math.abs(g.form.top-clickedAt)<=2||atBottom&&g.form.top>=clickedAt,'the new card does not push the form: '+clickedAt+' → '+g.form.top+(atBottom?' (page bottom)':''));
     assert.ok(onScreen(g.save,g)&&onScreen(g.msg,g),'保存 and 已保存 stay on screen right after saving '+JSON.stringify([g.save,g.msg])+' usable '+g.usable);
     assert.equal(await p.locator(`${list} [data-progress-record]`,{hasText:A}).count(),1,'one record for one submission after the retry');
     assert.equal(await field('observation').inputValue(),'','the saved note is cleared from the form');
     assert.equal(await panel.locator('[data-manual-audio-name]').count(),0,'the saved audio is no longer pending');
     ids.a=saved;
     await shot('saved');
    });
    await section('回列表：回到列表开头，按科目与记录日找到刚存的同一记录和原音',async()=>{
     assert.ok(ids.a,'needs the record saved above');
     await p.locator('[data-learning-back]').click();
     await eventually(async()=>{const g=await geo(p);return g.active==='groveLearningList'&&g.filters.length===2&&g.filters.every(f=>onScreen(f,g))},'回列表 brings the filters back on screen');
     const g=await geo(p);report.geometry.push({view:tag,phase:'back',...g});
     await shot('back-to-list');
     await pick('subject','数学');await pick('day',TODAY);
     const card=p.locator(`${list} [data-learning-subject="数学"] [data-progress-record="${ids.a}"]`);await card.waitFor();
     assert.match(await card.innerText(),new RegExp(A));
     assert.equal(await card.locator('.grove-chip').innerText(),'进展 · '+TODAY,'saved on the family service day');
     assert.equal(await card.locator('[data-progress-originals] audio').count(),1,'the original audio plays in place');
     ids.audio=await card.locator('[data-progress-originals] .upload-name a').evaluate(a=>a.href);
     assert.equal(sha(await (await p.request.get(ids.audio)).body()),sha(wav),'original audio byte for byte');
     await card.scrollIntoViewIfNeeded();await shot('found-in-list');
     await pick('subject','');await pick('day','');
    });
    await section('保存失败、取消选文件、再点“记一笔”都不改已填内容；之后同一次提交保存（只写文字、不经转写）',async()=>{
     await open();
     await p.locator('[data-learning-add]').click();await reached('记一笔');
     await field('subject').fill('语文');await field('day').fill(YESTERDAY);await field('observation').fill(B);
     const before=await values();
     await p.route('**/api/record',route=>route.request().method()==='POST'?route.fulfill({status:500,json:{error:'虚构：保存暂不可用'}}):route.continue());
     await panel.locator('[data-manual-save]').click();
     await panel.locator('[data-manual-msg]',{hasText:'虚构：保存暂不可用'}).waitFor();
     assert.deepEqual(await values(),before,'a failed save keeps everything filled');
     await p.unroute('**/api/record');
     const [chooser]=await Promise.all([p.waitForEvent('filechooser'),panel.locator('label.button',{hasText:'选音频'}).click()]);
     await chooser.setFiles([]);await delay(300);
     assert.deepEqual(await values(),before,'picking no file changes nothing');
     await p.evaluate(()=>scrollTo(0,0));
     await p.locator('[data-learning-add]').click();await reached('记一笔 after a failure');
     assert.deepEqual(await values(),before,'记一笔 after a failure changes nothing');
     const calls=asr.calls;
     await panel.locator('[data-manual-save]').click();
     await panel.locator('[data-manual-msg]',{hasText:'已保存'}).waitFor();
     const card=p.locator(`${list} [data-progress-record]`,{hasText:B});await card.waitFor();
     assert.equal(await card.count(),1,'one record');ids.b=await card.getAttribute('data-progress-record');
     assert.equal(asr.calls,calls,'typed note needs no transcription');
    });
    await section('保存重开：刷新后同一记录、同一记录日，原音逐字节；进展不进错题本',async()=>{
     assert.ok(ids.a&&ids.b,'needs both saved records');
     await p.reload();await p.waitForSelector('.grove-tabs');await learningTab();await settle();await p.evaluate(()=>scrollTo(0,0));
     const a=p.locator(`${list} [data-learning-subject="数学"] [data-progress-record="${ids.a}"]`),b=p.locator(`${list} [data-learning-subject="语文"] [data-progress-record="${ids.b}"]`);
     await a.waitFor();await b.waitFor();
     assert.equal(await a.locator('.grove-chip').innerText(),'进展 · '+TODAY);assert.equal(await b.locator('.grove-chip').innerText(),'进展 · '+YESTERDAY);
     assert.equal(await a.locator('[data-progress-originals] .upload-name a').evaluate(x=>x.href),ids.audio,'same original after reopening');
     assert.equal(sha(await (await p.request.get(ids.audio)).body()),sha(wav));
     assert.equal(await b.locator('[data-progress-originals]').count(),0,'the typed note has no original');
     await pick('day',YESTERDAY);await p.locator(`${list} [data-progress-record="${ids.b}"]`).waitFor();
     assert.equal(await p.locator(`${list} [data-progress-record="${ids.a}"]`).count(),0,'record day filter still applies');
     await pick('day','');
     await shot('reopened');
     await p.locator('[data-grove-tab="wrong"]').first().click();await p.locator('[data-grove-wrong-filters]').waitFor();
     const book=await p.locator('.grove-wrongbook').innerText();assert.ok(!book.includes(A)&&!book.includes(B),'progress stays out of the wrong book');
    });
    await section('普通进展在先：实际原入口不滚动即见首条普通进展；同科原错题与知识点线索随后、课程记录最后，各组原顺序、状态与筛选照旧',async()=>{
     assert.ok(ids.a&&ids.b,'needs both saved progress records');
     await open();
     const g=await geo(p),o=await order();report.geometry.push({view:tag,phase:'progress-first',order:o.shown,...g});
     assert.equal(g.scrollY,0);assert.equal(g.sideways,false,'no sideways scroll');
     assert.equal(g.firstKind,'progress','an ordinary progress card is the first saved record');
     assert.ok(onScreen(g.firstProgress,g),'the whole first ordinary progress card on the first screen '+JSON.stringify(g.firstProgress)+' usable '+g.usable);
     assert.deepEqual(o.shown,o.served,'each subject: ordinary progress, then wrong records, then course records, each group in the served order');
     assert.deepEqual(o.shown.map(([s,l])=>[s,l[0]]),[['数学','p'+ids.a],['语文','p'+ids.b]],'each subject opens with its own ordinary progress');
     assert.deepEqual(o.shown[0][1].filter(x=>x[0]==='w'),['w'+ids.w3,'w'+ids.w1],'数学 wrong records follow in their own order');
     assert.equal(o.shown[0][1].at(-1)[0],'c','数学 course record stays last');
     const chips=await p.evaluate(()=>{const want=new Map();
      for(const s of data.today_view[currentChild().id].learning.subjects){for(const e of s.evidence||[])want.set('w'+e.record_id,e.state||'');for(const e of s.progress||[])want.set('p'+e.record_id,'进展 · '+e.day)}
      return [...document.querySelectorAll('.grove-learning-list [data-learning-record],.grove-learning-list [data-progress-record]')]
       .map(x=>{const k=x.dataset.progressRecord?'p'+x.dataset.progressRecord:'w'+x.dataset.learningRecord;return [k,x.querySelector('.grove-learning-head .grove-chip')?.textContent,want.get(k)]})});
     assert.equal(chips.length,5);for(const [k,shown,served] of chips)assert.equal(shown,served,'state chip of '+k+' as served');
     await shot('progress-first');
     await pick('subject','语文');
     const y=await geo(p);report.geometry.push({view:tag,phase:'progress-first-subject',...y});
     assert.equal(y.firstKind,'progress');assert.ok(onScreen(y.firstProgress,y),'语文 ordinary progress first and on screen '+JSON.stringify(y.firstProgress)+' usable '+y.usable);
     assert.deepEqual((await order()).shown,[['语文',['p'+ids.b,'w'+ids.w2]]],'the subject filter keeps the same grouping');
     await pick('subject','');await pick('day',YESTERDAY);
     const d=await order();assert.deepEqual(d.shown,d.served,'the record-day filter keeps the same grouping');
     assert.deepEqual(d.shown.map(([s,l])=>[s,l.map(x=>x[0]).join('')]),[['数学','c'],['语文','pw']],'that record day only: 数学 course alone, 语文 progress before its wrong record');
     await pick('day','');
    });
    await section('未保存的文字与照片：重绘、换页签、换孩子后仍在原孩子，不带到另一个孩子',async()=>{
     await open();
     await p.locator('[data-learning-add]').click();await reached('记一笔');
     await field('observation').fill(D);await settle();
     await panel.locator('[data-manual-photo]').setInputFiles({name:'虚构截图.png',mimeType:'image/png',buffer:pngOf(160,100)});
     await panel.locator('[data-manual-photo-name]',{hasText:'虚构截图.png'}).waitFor();
     await panel.locator('[data-manual-photo-preview] img').waitFor();
     const draft=await values();
     await pick('subject','语文');assert.deepEqual(await values(),draft,'a filter re-render keeps the draft');await pick('subject','');
     await p.locator('[data-grove-tab="wrong"]').first().click();await p.locator('.grove-wrongbook').waitFor();
     await p.locator('[data-grove-tab="learning"]').first().click();await p.locator(list).waitFor();
     assert.deepEqual(await values(),draft,'a tab round trip keeps the draft');
     await toChild('child-2');await eventually(async()=>await panel.locator('[data-wrong-child]').inputValue()==='示例乙','entry follows the child');
     const other=await values();assert.equal(other.observation,'','no text carried to the other child');assert.equal(other.photo,'','no photo carried to the other child');
     await toChild('child-1');await eventually(async()=>await panel.locator('[data-wrong-child]').inputValue()==='示例甲','back to the first child');
     assert.deepEqual(await values(),draft,'the first child still has the unsaved text and photo');
     await panel.locator('[data-manual-photo-clear]').click();await field('observation').fill('');
    });
    await section('没有记录的孩子（示例丙）：首屏直接看到并可用记一笔；保存第一条后出现在列表，回列表可用',async()=>{
     await open();await toChild('child-3');await p.locator(`${list} [data-learning-empty]`).waitFor();await settle();await p.evaluate(()=>scrollTo(0,0));
     const g=await geo(p);report.geometry.push({view:tag,phase:'empty',...g});
     assert.ok(onScreen(g.observation,g),'the entry is usable on the first screen of an empty list '+JSON.stringify(g.observation)+' usable '+g.usable);
     assert.equal(await p.locator('[data-learning-back]').count(),0,'no 回列表 without records');
     assert.ok(onScreen(g.add,g));
     await shot('empty');
     await p.locator('[data-learning-add]').click();await reached('记一笔 on an empty list');
     assert.equal(await panel.locator('[data-wrong-child]').inputValue(),'示例丙');
     await field('subject').fill('科学');await field('observation').fill(C);
     await panel.locator('[data-manual-save]').click();await panel.locator('[data-manual-msg]',{hasText:'已保存'}).waitFor();
     const card=p.locator(`${list} [data-learning-subject="科学"] [data-progress-record]`,{hasText:C});await card.waitFor();
     await p.locator('[data-learning-back]').click();
     await eventually(async()=>(await geo(p)).active==='groveLearningList','回列表 after the first record');
     assert.equal(await p.locator(`${list} [data-progress-record]`).count(),1,'only this child\'s own record');
     await shot('empty-first-saved');
     await toChild('child-1');
    });
    await section('原作业“只看这份作业”照旧：只列这份作业的原错题；记一笔、回列表可用且不清除只看',async()=>{
     await open();await focusOnT01();await settle();
     const shown=()=>p.locator(`${list} [data-learning-record],${list} [data-progress-record],${list} [data-course-record]`).evaluateAll(a=>a.map(x=>x.dataset.learningRecord?'w'+x.dataset.learningRecord:x.dataset.progressRecord?'p'+x.dataset.progressRecord:'c'+x.dataset.courseRecord));
     assert.deepEqual(await shown(),['w'+ids.w1],'only this homework\'s own wrong record');
     assert.equal(await p.locator(`${list} [data-grove-learning-filters]`).count(),0,'no subject/day row while one homework is shown');
     await p.locator('[data-learning-add]').click();await reached('记一笔 while only this homework is shown');
     assert.equal(await p.locator(`${list} [data-learning-focus-bar]`).count(),1,'记一笔 keeps 只看');
     await p.locator('[data-learning-back]').click();await eventually(async()=>(await geo(p)).active==='groveLearningList','回列表');
     assert.deepEqual(await shown(),['w'+ids.w1]);
     await p.locator(`${list} [data-learning-focus-clear]`).click();await p.locator(`${list} [data-grove-learning-filters]`).waitFor();
     assert.equal(await p.locator(`${list} [data-learning-focus-bar]`).count(),0);
    });
    await section('整轮：无页面错误、无弹窗或离开提示；转写只在页面模拟回执里出现一次',async()=>{
     assert.deepEqual(errors,[]);assert.deepEqual(dialogs,[]);assert.deepEqual(unloads,[]);assert.equal(asr.calls,1);
    });
   }finally{await p.close();await srv.stop()}
  }
 }catch(e){report.error=String(e.stack||e).slice(0,3000)}
 finally{
  await browser?.close();
  report.passed=!report.error&&report.sections.length===SECTIONS*VIEWS.length&&report.sections.every(s=>s.ok);
  fs.writeFileSync(path.join(out,'RESULT.json'),JSON.stringify(report,null,1));
  for(const s of report.sections)console.log((s.ok?'PASS':'FAIL')+' '+s.view+' '+s.name+(s.ok?'':'\n  '+s.error.split('\n').slice(0,3).join('\n  ')));
  if(report.error)console.log('ERROR '+report.error);
  console.log(report.passed?'PASS learning first view':'FAIL learning first view');
  process.exitCode=report.passed?0:1;
 }
})();
