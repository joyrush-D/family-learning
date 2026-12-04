// Web 学习进展主入口的科目、记录日筛选（AC13 找回与连续使用）。全虚构：test_calendar_learning 的一周数据由真实 app 服务提供
// （test_native_calendar_learning.py --fixture，服务端时钟固定 2026-10-28），Headless Chromium 360/1440，每个宽度一份新数据。
// 在主页“学习进展”里直接记三条进展：选虚构 WAV、模拟转写 503（页面内模拟回执，不调用转写服务），原音照样保存，再直接手填
// （数学今天）；另两条直接手填、不经转写（语文今天、数学昨天）。刷新重开后按科目分组、原音逐字节一致、不进错题本。
// 列表顶部与错题本同一行简洁下拉：只有科目、记录日两项（普通进展没有错题状态）；选项只来自当前孩子已存的原错题、进展和课程记录，
// 三类同一 day 规则；两项可同时选、各自清除；筛选下同一记录与原件重开；上方日历换一天（含读取中、读取失败后重试）不改记录日；
// 原作业“看学习进展”的“只看这份作业”只列这份作业的原错题，回原作业、全部照旧；换孩子不带过去筛选、只看或记录。
// 每节独立记录通过与否（RESULT.json），任一节失败退出码为 1。无产品模型调用、家庭数据、登录、可见窗口或弹窗。
// Usage: FAMILY_TEST_PYTHON=python3.11 PLAYWRIGHT_MODULE=/path/to/playwright node test_learning_filter_ui.cjs [out-dir]
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),{spawn}=require('node:child_process');
const {setTimeout:delay}=require('node:timers/promises');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const out=process.argv[2]||fs.mkdtempSync(path.join(require('node:os').tmpdir(),'learning-filter-ui-'));fs.mkdirSync(out,{recursive:true});
const TODAY='2026-10-28',YESTERDAY='2026-10-27',LATER='2026-10-29',T01='虚构数学作业：有理数加法';
// 全虚构的空白 WAV（只有文件头），用来核对原音逐字节保存
const wav=Buffer.concat([Buffer.from('RIFF'),Buffer.from([36,0,0,0]),Buffer.from('WAVEfmt '),Buffer.from([16,0,0,0]),
 Buffer.from('01000100401f0000803e000002001000','hex'),Buffer.from('data'),Buffer.alloc(4)]);
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
async function eventually(check,label,timeout=10000){
 const until=Date.now()+timeout;let last;
 while(Date.now()<until){try{if(await check())return}catch(e){last=e}await delay(50)}
 throw Error('Timed out: '+label+(last?' ('+last.message+')':''));
}
async function fixture(width){
 const env={...Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith('FAMILY_'))),FAMILY_NATIVE_CALENDAR_FIXTURE:'1'};
 const proc=spawn(process.env.FAMILY_TEST_PYTHON||'python3',['-B',path.join(__dirname,'test_native_calendar_learning.py'),'--fixture'],{cwd:__dirname,env,stdio:['ignore','pipe','pipe']});
 proc.stderr.pipe(fs.createWriteStream(path.join(out,`fixture-${width}.log`)));
 const info=await new Promise((ok,bad)=>{let buf='';proc.stdout.on('data',d=>{buf+=d;if(buf.includes('\n'))ok(JSON.parse(buf.split('\n')[0]))});proc.on('exit',c=>bad(Error('fixture exited '+c)))});
 const stop=async()=>{
  if(proc.exitCode!==null||proc.signalCode!==null)return;
  const end=new Promise(r=>proc.once('exit',r));proc.kill('SIGINT');await Promise.race([end,delay(3000)]);
  if(proc.exitCode===null&&proc.signalCode===null){proc.kill('SIGKILL');await end}
 };
 return {info,stop};
}

(async()=>{
 const report={commit:process.env.CANDIDATE||'',started:new Date().toISOString(),sections:[]};
 let browser;
 try{
  browser=await chromium.launch({headless:true});
  for(const width of [360,1440]){
   const srv=await fixture(width),url=srv.info.url+'/',ids=Object.fromEntries(Object.entries(srv.info.ids).map(([k,v])=>[k,String(v)]));
   const p=await browser.newPage({viewport:{width,height:900}});p.setDefaultTimeout(10000);
   const errors=[],asr={calls:0},dialogs=[];
   p.on('pageerror',e=>errors.push(e.message));p.on('dialog',d=>{dialogs.push(d.message());d.dismiss().catch(()=>{})});
   // 转写只用页面内模拟回执：503，不重试；请求不到达服务端
   await p.route('**/api/transcribe',route=>{asr.calls++;return route.fulfill({status:503,json:{error:'虚构：转写服务暂不可用'}})});
   const list='.grove-learning-list',panel=p.locator('[data-grove-manual-root] [data-manual]');
   const section=async(name,fn)=>{
    try{await fn();report.sections.push({width,name,ok:true})}
    catch(e){report.sections.push({width,name,ok:false,error:String(e.stack||e).slice(0,1800)});
     await p.screenshot({path:path.join(out,`FAIL-${width}-${report.sections.length}.png`),fullPage:true}).catch(()=>{})}
   };
   const learningTab=async()=>{await p.locator('[data-grove-tab="learning"]').first().click();await p.locator(list).waitFor();
    await panel.locator('[data-manual-kind="progress"][aria-pressed="true"]').waitFor()};
   // 每节从示例甲开始：所选孩子在本机保留，上一节换过孩子也不影响下一节
   const open=async()=>{await p.goto(url);await p.waitForSelector('.grove-tabs');
    if(!await p.locator('[data-child-filter="child-1"][aria-pressed="true"]').count())await toChild('child-1');
    await learningTab()};
   // 列表里实际显示的记录：w 原错题证据、p 普通进展、c 课程记录，均为原记录编号
   const shown=async()=>(await p.locator(`${list} [data-learning-record],${list} [data-progress-record],${list} [data-course-record]`)
    .evaluateAll(a=>a.map(x=>x.dataset.learningRecord?'w'+x.dataset.learningRecord:x.dataset.progressRecord?'p'+x.dataset.progressRecord:'c'+x.dataset.courseRecord))).sort();
   const expectShown=async(want,label)=>{const w=[...want].sort();
    try{await eventually(async()=>JSON.stringify(await shown())===JSON.stringify(w),label,8000)}
    catch(e){throw Error(e.message+' — want '+w.join(',')+' got '+(await shown()).join(','))}};
   const filter=k=>p.locator(`${list} [data-grove-learning-filter="${k}"]`);
   const pick=async(k,v)=>{await filter(k).selectOption(v);await eventually(async()=>await filter(k).inputValue()===v,'filter '+k+'='+v,5000)};
   const values=async()=>({subject:await filter('subject').inputValue(),day:await filter('day').inputValue()});
   const options=k=>p.locator(`${list} [data-grove-learning-filter="${k}"] option`).evaluateAll(o=>o.map(x=>[x.value,x.textContent]));
   const noSideways=async label=>assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),true,'no sideways scroll: '+label);
   const saveProgress=async(subject,day,text)=>{
    await p.waitForLoadState('networkidle');  // 读回与重绘结束后再填，免得填写中整块重绘
    await panel.locator('[data-manual-field="subject"]').fill(subject);
    if(day)await panel.locator('[data-manual-field="day"]').fill(day);
    else await eventually(async()=>await panel.locator('[data-manual-field="day"]').inputValue()===TODAY,'记录日默认是家庭服务的今天');
    await panel.locator('[data-manual-field="observation"]').fill(text);
    await panel.locator('[data-manual-save]').click();
    const card=p.locator(`${list} [data-progress-record]`,{hasText:text});await card.waitFor();
    await panel.locator('[data-manual-msg]',{hasText:'已保存'}).waitFor();
    assert.equal(await p.locator(`${list} [data-progress-record]`,{hasText:text}).count(),1,'one card per saved record');
    return card.getAttribute('data-progress-record');
   };
   const toChild=async id=>{await p.locator(`[data-child-filter="${id}"]`).first().click();await p.locator(`[data-child-filter="${id}"][aria-pressed="true"]`).first().waitFor()};
   const focusOnT01=async()=>{
    await p.locator('[data-grove-tab="calendar"]').first().click();
    await p.locator('[data-grove-open="T01"]').first().click();
    const go=p.locator('#groveDetail [data-detail-progress] .grove-progress-actions [data-progress-goto="learning"]');await go.waitFor();await go.click();
    await p.locator(`${list} [data-learning-focus-bar]`,{hasText:'只看：'+T01}).waitFor();
   };
   let all=[];
   try{
    await section('三条进展：转写503后原音仍保存、直接手填；另两条手填不经转写；刷新重开按科目分组、原音逐字节、不进错题本',async()=>{
     await open();
     await p.waitForLoadState('networkidle');
     await panel.locator('[data-manual-audio]').setInputFiles({name:'虚构口述.wav',mimeType:'audio/wav',buffer:wav});
     await panel.locator('[data-manual-transcribe]').click();
     await panel.locator('[data-manual-voice]',{hasText:'不会自动重试'}).waitFor();
     assert.match(await panel.locator('[data-manual-voice]').innerText(),/原音已保存[\s\S]*直接手填/);
     await delay(300);assert.equal(asr.calls,1,'one transcription attempt, not retried by itself');
     ids.p1=await saveProgress('数学','','虚构P1：数学今天，提示后能说出单位1');
     ids.p2=await saveProgress('语文','','虚构P2：语文今天，朗读停顿更自然');
     ids.p3=await saveProgress('数学',YESTERDAY,'虚构P3：数学昨天，两位数口算还需提示');
     assert.equal(asr.calls,1,'the two typed records needed no transcription');
     await p.reload();await p.waitForSelector('.grove-tabs');await learningTab();
     for(const [subject,id] of [['数学',ids.p1],['数学',ids.p3],['语文',ids.p2]])
      assert.equal(await p.locator(`${list} [data-learning-subject="${subject}"] [data-progress-record="${id}"]`).count(),1,subject+' groups '+id);
     for(const [id,day] of [[ids.p1,TODAY],[ids.p2,TODAY],[ids.p3,YESTERDAY]])
      assert.equal(await p.locator(`${list} [data-progress-record="${id}"] .grove-chip`).innerText(),'进展 · '+day,'saved business day '+id);
     const originals=p.locator(`${list} [data-progress-record="${ids.p1}"] [data-progress-originals]`);
     assert.equal(await originals.locator('audio').count(),1,'the original audio plays in place');
     const hrefs=await originals.locator('.upload-name a').evaluateAll(a=>a.map(x=>x.href));
     assert.equal(hrefs.length,1);ids.audio=hrefs[0];
     assert.equal(sha(await (await p.request.get(ids.audio)).body()),sha(wav),'original audio byte for byte');
     for(const id of [ids.p2,ids.p3])assert.equal(await p.locator(`${list} [data-progress-record="${id}"] [data-progress-originals]`).count(),0,'typed record has no original');
     ids.c=await p.locator(`${list} [data-learning-subject="数学"] [data-course-record]`).getAttribute('data-course-record');
     all=['w'+ids.w1,'w'+ids.w2,'w'+ids.w3,'p'+ids.p1,'p'+ids.p2,'p'+ids.p3,'c'+ids.c];
     await expectShown(all,'reopened: every saved record of this child, grouped');
     await p.locator('[data-grove-tab="wrong"]').first().click();await p.locator('[data-grove-wrong-filters]').waitFor();
     assert.deepEqual((await p.locator('[data-wrong-record]').evaluateAll(a=>a.map(x=>x.dataset.wrongRecord))).sort(),[ids.w1,ids.w2,ids.w3].sort(),'progress stays out of the wrong book');
     assert.doesNotMatch(await p.locator('.grove-wrongbook').innerText(),/虚构P\d/);
     await p.screenshot({path:path.join(out,`saved-reopened-${width}.png`),fullPage:true});
    });
    await section('列表顶部一行两项（科目、记录日），与错题本同一简洁下拉；选项只来自当前孩子已存记录；普通进展没有错题状态',async()=>{
     await open();
     const row=p.locator(`${list} [data-grove-learning-filters]`);await row.waitFor();
     assert.equal(await row.evaluate(r=>r.classList.contains('grove-filter-row')),true,'the wrong book\'s own filter row style');
     assert.equal(await p.evaluate(()=>{const l=document.querySelector('.grove-learning-list'),r=l.querySelector('[data-grove-learning-filters]'),s=l.querySelector('[data-learning-subject]');
      return !!s&&!!(r.compareDocumentPosition(s)&Node.DOCUMENT_POSITION_FOLLOWING)&&l.firstElementChild===r}),true,'the row is the top of the list, above the subjects');
     assert.deepEqual(await row.locator('select').evaluateAll(s=>s.map(x=>[x.dataset.groveLearningFilter,x.getAttribute('aria-label')])),[['subject','科目'],['day','记录日']],'two controls, no state');
     const sections=await p.locator(`${list} [data-learning-subject]`).evaluateAll(a=>a.map(x=>x.dataset.learningSubject));
     assert.deepEqual([...sections].sort(),['数学','语文'].sort());
     assert.deepEqual(await options('subject'),[['','全部科目'],...sections.map(s=>[s,s])],'subjects of this child\'s records, in list order');
     assert.deepEqual(await options('day'),[['','全部日期'],[LATER,LATER],[TODAY,TODAY],[YESTERDAY,YESTERDAY]],'only days written on saved records, newest first');
     assert.deepEqual(await values(),{subject:'',day:''});
     await expectShown(all,'everything unfiltered');
     for(const id of [ids.p1,ids.p2,ids.p3]){const chips=await p.locator(`${list} [data-progress-record="${id}"] .grove-chip`).allInnerTexts();
      assert.equal(chips.length,1);assert.match(chips[0],/^进展 · \d{4}-\d{2}-\d{2}$/,'progress has no wrong-question state')}
     for(const s of await row.locator('select').all()){const b=await s.boundingBox();assert.ok(b&&b.height>=44&&b.x>=0&&b.x+b.width<=width,'filter target '+JSON.stringify(b))}
     await noSideways('filter row');
     await p.screenshot({path:path.join(out,`filters-${width}.png`),fullPage:true});
    });
    await section('科目与记录日同时选、各自清除；原错题、进展、课程记录同一记录日规则；无结果仍保留两项选择',async()=>{
     await open();await expectShown(all,'all');
     await p.locator('[data-grove-tab="wrong"]').first().click();await p.locator('[data-grove-wrong-filter="subject"]').selectOption('语文');
     await eventually(async()=>await p.locator('[data-wrong-record]').count()===1,'wrong book 语文');
     await learningTab();assert.deepEqual(await values(),{subject:'',day:''},'the wrong book filter is its own');await expectShown(all,'learning unaffected');
     await pick('subject','数学');await expectShown(['w'+ids.w1,'w'+ids.w3,'p'+ids.p1,'p'+ids.p3,'c'+ids.c],'数学');
     await pick('day',TODAY);await expectShown(['w'+ids.w1,'p'+ids.p1],'数学 + today');
     assert.deepEqual(await values(),{subject:'数学',day:TODAY});
     assert.match(await p.locator(`${list} [data-learning-subject="数学"] .grove-tag`).innerText(),/1 道原错题/,'count of what is shown');
     await p.screenshot({path:path.join(out,`subject-and-day-${width}.png`),fullPage:true});
     await pick('subject','');await expectShown(['w'+ids.w1,'p'+ids.p1,'p'+ids.p2],'subject cleared, day kept');
     assert.deepEqual(await values(),{subject:'',day:TODAY});
     await pick('subject','语文');await pick('day',YESTERDAY);await expectShown(['w'+ids.w2],'语文 + yesterday');
     await pick('subject','数学');await expectShown(['p'+ids.p3,'c'+ids.c],'数学 + yesterday: progress and course by their own day');
     await pick('subject','语文');await pick('day',LATER);await expectShown([],'语文 + 10-29');
     await p.locator(`${list} [data-learning-filter-empty]`).waitFor();
     assert.deepEqual(await values(),{subject:'语文',day:LATER},'an empty result keeps both choices visible');
     await p.screenshot({path:path.join(out,`no-match-${width}.png`),fullPage:true});
     await pick('day','');await expectShown(['w'+ids.w2,'p'+ids.p2],'day cleared, subject kept');
     assert.deepEqual(await values(),{subject:'语文',day:''});
     await pick('subject','');await expectShown(all,'both cleared');
     assert.equal(await p.locator(`${list} [data-learning-filter-empty]`).count(),0);
     await noSideways('after filtering');
    });
    await section('筛选下重开同一记录与原音；刷新后从全部开始，再筛仍是同一记录同一原件',async()=>{
     await open();
     await pick('subject','数学');await pick('day',TODAY);await expectShown(['w'+ids.w1,'p'+ids.p1],'数学 + today');
     const card=p.locator(`${list} [data-progress-record="${ids.p1}"]`);
     assert.match(await card.innerText(),/虚构P1/);
     assert.equal(await card.locator('[data-progress-originals] audio').count(),1);
     const href=await card.locator('[data-progress-originals] .upload-name a').evaluate(a=>a.href);
     assert.equal(href,ids.audio,'same original');
     assert.equal(sha(await (await p.request.get(href)).body()),sha(wav));
     await p.reload();await p.waitForSelector('.grove-tabs');await learningTab();
     assert.deepEqual(await values(),{subject:'',day:''},'a reload starts unfiltered');await expectShown(all,'reload');
     await pick('day',TODAY);await pick('subject','数学');await expectShown(['w'+ids.w1,'p'+ids.p1],'again');
     assert.equal(await p.locator(`${list} [data-progress-record="${ids.p1}"] [data-progress-originals] .upload-name a`).evaluate(a=>a.href),ids.audio);
    });
    await section('上方日历换一天（读取中、读取失败后重试）不改记录日筛选，列表仍是该孩子全部记录按记录日筛',async()=>{
     await open();
     await pick('day',YESTERDAY);await expectShown(['w'+ids.w2,'p'+ids.p3,'c'+ids.c],'yesterday');
     let release,hits=0;const gate=new Promise(r=>release=r);
     const other=u=>u.pathname==='/api/day'&&u.searchParams.get('day')===LATER;
     await p.route(other,async route=>{hits++;if(hits===1){await gate;return route.fulfill({status:500,json:{error:'虚构：这一天暂时读不到'}})}return route.continue()});
     if(width<1200)await p.locator('[data-grove-tab="calendar"]').first().click();  // 窄屏学习进展里没有周条：在日历里换天
     await p.locator(`.grove-week [data-grove-day="${LATER}"]`).first().click();
     await p.locator('[data-grove-day-loading]').waitFor();
     release();
     await p.locator('[data-grove-day-error]',{hasText:'虚构：这一天暂时读不到'}).waitFor();
     await p.locator('[data-grove-day-retry]').click();
     await p.locator(`.grove-week [data-grove-day="${LATER}"][aria-pressed="true"]`).first().waitFor();
     if(width<1200)await learningTab();
     await p.locator(`${list} [data-grove-learning-filters]`).waitFor();
     assert.equal(hits,2,'one failed read, one retry');
     assert.deepEqual(await values(),{subject:'',day:YESTERDAY},'the page calendar day is not the record day');
     await expectShown(['w'+ids.w2,'p'+ids.p3,'c'+ids.c],'still yesterday');
     await pick('day','');await expectShown(all,'the whole history from another calendar day');
     await p.unroute(other);
    });
    await section('原作业“看学习进展”只看这份作业：只列这份作业的原错题，不被之前的筛选挡住；回原作业、全部照旧',async()=>{
     await open();
     await focusOnT01();
     await expectShown(['w'+ids.w1],'only this homework\'s own wrong record, no unlinked progress or course');
     assert.equal(await p.locator(`${list} [data-grove-learning-filters]`).count(),0,'no subject/day row while one homework is shown');
     await p.screenshot({path:path.join(out,`only-this-homework-${width}.png`),fullPage:true});
     await p.locator(`${list} [data-learning-task="${ids.w1}"]`).click();await p.waitForSelector('dialog[open]');
     assert.match(await p.locator('dialog[open]').innerText(),new RegExp(T01),'back to the original homework');
     await p.keyboard.press('Escape');await p.locator('dialog[open]').waitFor({state:'hidden'});
     await p.locator(`${list} [data-learning-focus-clear]`).click();
     await p.locator(`${list} [data-grove-learning-filters]`).waitFor();
     assert.equal(await p.locator(`${list} [data-learning-focus-bar]`).count(),0);
     assert.deepEqual(await values(),{subject:'',day:''},'全部 is the whole list');
     await expectShown(all,'全部');
     await pick('subject','语文');await pick('day',YESTERDAY);await expectShown(['w'+ids.w2],'an earlier filter');
     await focusOnT01();await expectShown(['w'+ids.w1],'not hidden by the earlier filter');
     await p.locator(`${list} [data-learning-focus-clear]`).click();await p.locator(`${list} [data-grove-learning-filters]`).waitFor();
     assert.deepEqual(await values(),{subject:'',day:''});await expectShown(all,'全部 again');
    });
    await section('换孩子：不带过去筛选或记录；选项随当前孩子；换回来从全部开始',async()=>{
     await open();
     await pick('subject','数学');await pick('day',TODAY);await expectShown(['w'+ids.w1,'p'+ids.p1],'child 1 filtered');
     await toChild('child-2');
     await expectShown(['w'+ids.other],'child 2, unfiltered');
     assert.deepEqual(await values(),{subject:'',day:''});
     assert.deepEqual(await options('subject'),[['','全部科目'],['数学','数学']]);
     assert.deepEqual(await options('day'),[['','全部日期'],[TODAY,TODAY]]);
     assert.equal(await panel.locator('[data-wrong-child]').inputValue(),'示例乙');
     ids.q1=await saveProgress('英语','2026-10-26','虚构乙：英语前天，跟读第三课');
     assert.deepEqual((await options('subject')).map(x=>x[0]).sort(),['','数学','英语'].sort());
     assert.deepEqual((await options('day')).map(x=>x[0]),['',TODAY,'2026-10-26']);
     await pick('subject','英语');await expectShown(['p'+ids.q1],'child 2 英语');
     await p.screenshot({path:path.join(out,`other-child-${width}.png`),fullPage:true});
     await toChild('child-1');
     await expectShown(all,'child 1 again, unfiltered');
     assert.deepEqual(await values(),{subject:'',day:''});
     assert.deepEqual(await options('day'),[['','全部日期'],[LATER,LATER],[TODAY,TODAY],[YESTERDAY,YESTERDAY]]);
     assert.equal((await options('subject')).some(x=>x[0]==='英语'),false,'no subject of the other child');
     await noSideways('child switch');
    });
    await section('换孩子不带过去“只看这份作业”：另一个孩子看到自己的完整列表，换回来也是完整列表',async()=>{
     await open();
     await focusOnT01();
     await toChild('child-2');
     assert.equal(await p.locator(`${list} [data-learning-focus-bar]`).count(),0,'the other child sees no 只看 of this homework');
     await expectShown(['w'+ids.other,...(ids.q1?['p'+ids.q1]:[])],'child 2 whole list');
     await toChild('child-1');
     assert.equal(await p.locator(`${list} [data-learning-focus-bar]`).count(),0);
     await expectShown(all,'child 1 whole list');
    });
    await section('原有：学习进展卡“看原错题”到错题本，错题本自己的筛选照旧',async()=>{
     await open();
     await p.locator(`${list} [data-learning-record="${ids.w2}"] [data-grove-tab="wrong"]`).click();
     await p.locator('[data-grove-wrong-filters]').waitFor();
     await p.locator('[data-grove-wrong-filter="state"]').selectOption('已订正');
     await eventually(async()=>JSON.stringify(await p.locator('[data-wrong-record]').evaluateAll(a=>a.map(x=>x.dataset.wrongRecord)))===JSON.stringify([ids.w2]),'wrong-book state filter');
     await p.locator('[data-grove-wrong-filter="state"]').selectOption('');
     await eventually(async()=>await p.locator('[data-wrong-record]').count()===3,'wrong-book cleared');
    });
    await section('整轮：无页面错误、无弹窗；转写只在模拟回执里出现一次',async()=>{
     assert.deepEqual(errors,[]);assert.deepEqual(dialogs,[]);assert.equal(asr.calls,1);
    });
   }finally{await p.close();await srv.stop()}
  }
 }catch(e){report.error=String(e.stack||e).slice(0,3000)}
 finally{
  await browser?.close();
  report.passed=!report.error&&report.sections.length===20&&report.sections.every(s=>s.ok);
  fs.writeFileSync(path.join(out,'RESULT.json'),JSON.stringify(report,null,1));
  for(const s of report.sections)console.log((s.ok?'PASS':'FAIL')+' '+s.width+' '+s.name+(s.ok?'':'\n  '+s.error.split('\n').slice(0,3).join('\n  ')));
  if(report.error)console.log('ERROR '+report.error);
  console.log(report.passed?'PASS learning filter':'FAIL learning filter');
  process.exitCode=report.passed?0:1;
 }
})();
