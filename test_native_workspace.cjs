// Real native acceptance of the Mac SwiftUI workbench: builds the app from the committed sources into a fresh directory, serves
// Root's frozen fictional whole day through the real app server (test_daily_list_whole_day.py --serve-actual) behind a test-only
// parent login (the loopback fixture alone admits every local request): the real login page and login.js, an HttpOnly host-only
// session cookie and server-side expiry on demand. The app runs in --smoke-test with its own support directory and a
// non-persistent web data store (the user's default cookies are never read). Every step finds a control through the app's
// accessibility tree or its probe anchor, scrolls its real scroll view to it when needed and posts a real mouse or key event
// there (no DOM for the workbench, no store action called directly); text checks accept only text shown in the window.
// Then the server's own saved rows are read back: one feedback per request despite a lost reply, a failed send and an expired
// session (login from the open sheet, the same draft and request retried by hand), the wrong note and its correction on the
// same task, the oral addition source-signed with its subject and words each in its own field and its teacher date unknown,
// and nothing on the other child.
// The fixture is imported rather than run as a script: a system Python 3.9 misreads that file's long UTF-8 lines as a script.
// Usage: node test_native_workspace.cjs --allow-visible-test-window   Optional: FAMILY_TEST_PYTHON, NATIVE_WORKSPACE_OUT (keeps build, logs, screenshots).
// A visible native test is opt-in. Ordinary test discovery or a local invocation must never open a window.
if (process.argv.includes('--help')) {
 console.log('Use on a separate test Mac: node test_native_workspace.cjs --allow-visible-test-window');process.exit(0);
}
if (!process.argv.includes('--allow-visible-test-window')) {
 console.error('This opens a test window. Use a separate test Mac and pass --allow-visible-test-window explicitly.');process.exit(2);
}
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),net=require('node:net'),http=require('node:http'),crypto=require('node:crypto');
const {spawn,execFileSync}=require('node:child_process'),{once}=require('node:events'),{setTimeout:delay}=require('node:timers/promises');
const out=process.env.NATIVE_WORKSPACE_OUT||fs.mkdtempSync(path.join(os.tmpdir(),'grove-native-'));fs.mkdirSync(out,{recursive:true});
async function freePort(){const s=net.createServer();s.listen(0,'127.0.0.1');await once(s,'listening');const p=s.address().port;await new Promise(r=>s.close(r));return p}
// Test-only parent login in front of the fixture; every other request passes through unchanged (the app's own CSRF and guards).
function loginProxy(appPort,user,password){
 const sessions=new Set(),seen=[];
 const server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://127.0.0.1'),chunks=[];req.on('data',d=>chunks.push(d));
  req.on('end',()=>{
   const body=Buffer.concat(chunks),sid=(req.headers.cookie||'').split(';').map(s=>s.trim()).filter(s=>s.startsWith('family_parent_session=')).map(s=>s.slice(22))[0]||'';
   let key='';if(req.method==='POST'){try{key=JSON.parse(body.toString()).request_key||''}catch{}}
   const note=status=>seen.push({method:req.method,path:url.pathname,status,key});
   const json=(code,obj,headers={})=>{note(code);res.writeHead(code,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store',...headers});res.end(JSON.stringify(obj))};
   if(url.pathname==='/__fixture/expire'){sessions.clear();return json(200,{ok:true})}
   if(url.pathname==='/api/parent/login'&&req.method==='POST'){let o={};try{o=JSON.parse(body.toString())}catch{}
    if(req.headers['x-family-login']!=='1'||o.username!==user||o.password!==password)return json(401,{error:'用户名或密码不正确'});
    const id=crypto.randomBytes(32).toString('base64url');sessions.add(id);
    return json(200,{ok:true},{'Set-Cookie':`family_parent_session=${id}; HttpOnly; SameSite=Lax; Path=/; Max-Age=3600`})}
   if(url.pathname==='/api/parent/logout'&&req.method==='POST'){sessions.delete(sid);return json(200,{ok:true},{'Set-Cookie':'family_parent_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0'})}
   // The app serves its login page only for configured hosts, never for this loopback fixture: serve the repository's own
   // login.html and login.js here under the app's CSP, so the real form and script do the login.
   if(req.method==='GET'&&(url.pathname==='/login'||url.pathname==='/login.js')){const js=url.pathname==='/login.js';note(200);
    res.writeHead(200,{'Content-Type':js?'text/javascript; charset=utf-8':'text/html; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
     'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"});
    return res.end(fs.readFileSync(path.join(__dirname,js?'login.js':'login.html')))}
   // Pages and scripts load for anyone (the page asks for login itself); data and uploads need the session.
   if((url.pathname.startsWith('/api/')||url.pathname.startsWith('/upload'))&&!sessions.has(sid))return json(401,{error:'需要登录'});
   const up=http.request({host:'127.0.0.1',port:appPort,method:req.method,path:req.url,headers:req.headers},r=>{note(r.statusCode);res.writeHead(r.statusCode,r.headers);r.pipe(res)});
   up.on('error',()=>{note(502);if(!res.headersSent)res.writeHead(502);res.end()});up.end(body)})});
 return {server,seen};
}
(async()=>{
 const app=execFileSync('sh',[path.join(__dirname,'packaging/macos/build.sh'),path.join(out,'build')],{encoding:'utf8'}).trim().split('\n').pop();
 const port=await freePort(),fixtureOrigin=`http://127.0.0.1:${port}`,USER='fictional-parent',PASS='fictional-'+crypto.randomUUID(),auth=loginProxy(port,USER,PASS);
 const env0={...process.env};for(const k of Object.keys(env0))if(k.startsWith('FAMILY_'))delete env0[k];
 const fixture=spawn(process.env.FAMILY_TEST_PYTHON||'python3',['-B','-c','import sys,test_daily_list_whole_day as w;w.serve_actual(int(sys.argv[1]))',String(port)],{cwd:__dirname,env:env0,stdio:['ignore','ignore','inherit']});
 const stopFixture=async()=>{auth.server.close();if(fixture.exitCode!==null)return;const d=once(fixture,'exit');fixture.kill('SIGINT');await Promise.race([d,delay(3000)]);if(fixture.exitCode===null)fixture.kill('SIGKILL')};
 try{
  auth.server.listen(0,'127.0.0.1');await once(auth.server,'listening');const origin=`http://127.0.0.1:${auth.server.address().port}`;
  for(let n=0;;n++){try{if((await fetch(fixtureOrigin+'/',{signal:AbortSignal.timeout(500)})).ok)break}catch{}if(n>400)throw Error('fixture not up');await delay(50)}
  const day=async(child)=>(await (await fetch(fixtureOrigin+'/api/day'+(child?'?child_id='+encodeURIComponent(child):''))).json());
  const first=await day(''),children=first.children;assert.ok(children.length>=2,'two fictional children');
  const views=await Promise.all(children.map(c=>day(c.id))),count=v=>v.groups.flatMap(g=>g.items).length;
  const mine=views.reduce((a,b)=>count(b)>count(a)?b:a),other=views.find(v=>v.child_id!==mine.child_id);
  const childIndex=children.findIndex(c=>c.id===mine.child_id),otherIndex=children.findIndex(c=>c.id===other.child_id);
  const item=mine.groups.flatMap(g=>g.items).find(i=>i.kind==='task'&&/跟读/.test(i.title))||mine.groups.flatMap(g=>g.items).find(i=>i.kind==='task');
  const math=mine.groups.flatMap(g=>g.items).find(i=>(i.facts||[]).some(f=>f.state==='next_morning')),tomorrow=math&&math.facts.find(f=>f.state==='next_morning');
  assert.ok(math,'the fixture has an item due tomorrow');
  const NOTE1='虚构反馈一：跟读已完成，家长听过。',NOTE2='虚构反馈二：照片没加，只写文字。',ORAL='虚构口头：背诵Unit 7课文',WRONG='虚构第3题',NOTE3='虚构反馈三：登录过期后重新登录，同一份草稿再保存。';
  const longest=mine.groups.flatMap(g=>g.items).filter(i=>(i.lines||[]).length).sort((a,b)=>b.lines.join('').length-a.lines.join('').length)[0]||item;
  // 清单卡片现在只显示 1–2 条要点、完整要求放进详情（改版的设计），旧「整条标准在行内放得下」的 row-fit/inrow fits
  // 探针随旧 NSTableView 一起消失。替代断言更强：详情里每一条要求都原样排开、高度足够不被裁切
  // （detail-fit-<id>-<原始下标> 报 fits/cut），逐条校验，而不是只看清单里最长那一条。
  const fits=row=>row.lines.map((l,i)=>[l,i]).filter(([l])=>String(l||'').trim()).map(([l,i])=>({name:'standard fits #'+(i+1),until:'detail-fit-'+row.id+'-'+i,contains:'fits',timeout:8}));
  const steps=[
   // Initial login from the workbench: the service's own login page in a login window; the window closes and the list reloads.
   {name:'login needed',until:'login-needed',timeout:20},{name:'login open',click:'login-open',click_count:2},{name:'login one window',native:'wait_state',windows:2,login_window:true,timeout:10},{name:'web login',native:'web_login'},{name:'login closed',native:'wait_state',windows:1,login_window:false,timeout:20},
   {name:'list',until:'list-summary',contains:'共',timeout:20},{name:'upcoming',until:'upcoming',contains:'即将/待补：'},{name:'login state',native:'state'},
   {name:'pick child',key:String(childIndex+1),modifiers:['command']},
   // Full width, nothing chosen: the list is one-glance cards; the chosen item's whole standard is laid out in the detail.
   {name:'row',click:'row-'+item.id},{name:'detail',until:'detail-title',contains:item.title.slice(0,4)},...fits(item),
   // Each unique source message opens in place from the item (the server's own message and its attachments) and returns to the same item.
   ...((item.publications||[]).length?[{name:'source open',click:'source-open-'+item.publications[0].ref},{name:'source text',until:'source-text',timeout:15},{name:'source item',until:'source-item',contains:item.id},{name:'source attachments read',until:'source-attachments',contains:'raw=ok',timeout:15},{name:'source back',click:'source-back'},{name:'same detail',until:'detail-title',contains:item.title.slice(0,4)}]:[]),
   // Every listed ordinary source row reads its own message's time from the server's own Publication.time (unknown: 发送时间待核对);
   // one whose own time differs never shows the item's first published clock in its place.
   ...(item.publications||[]).filter(p=>p&&p.ref&&p.pending!==true).flatMap((p,i)=>{
     const clock=t=>String(t||'').trim()?String(t).trim().slice(0,16).replace('T',' '):'发送时间待核对',own=clock(p.time),first=clock(item.published_at);
     return [{name:'source own time #'+(i+1),until:'detail-source-'+p.ref,contains:own,timeout:8},
             ...(String(item.published_at||'').trim()&&own!==first?[{name:'source not item time #'+(i+1),until:'detail-source-'+p.ref,contains:first,absent:true,timeout:2}]:[])]}),
   {name:'wide',width:1440,native:'snapshot'},
   // Geometry, not text: at 1440 every requirement line of the open item, of the other tomorrow item and of the longest item is laid out whole in the detail.
   ...fits(item),...(math&&math.id!==item.id?[{name:'1440 math',click:'row-'+math.id},...fits(math)]:[]),
   {name:'1440 close detail',click:'detail-back'},{name:'1440 longest',click:'row-'+longest.id},...fits(longest),
   {name:'1440 reopen',click:'row-'+item.id},{name:'1440 detail again',until:'detail-title',contains:item.title.slice(0,4)},...fits(item),
   {name:'before feedback state',native:'state'},{name:'feedback open',click:'feedback-new'},{name:'feedback window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'feedback sheet',until:'feedback-note'},
   {name:'focus note',click:'feedback-note'},{name:'type note',type:NOTE1},
   {name:'esc stays',key:'\u001b',code:53},{name:'still dirty',native:'dirty'},
   {name:'lose reply',faults:['drop_reply']},{name:'save 1',click:'sheet-save'},
   {name:'unknown receipt',until:'sheet-status',contains:'不确定是否已保存'},
   {name:'draft-safe close/quit',native:'close_attempts'},
   {name:'retry same request',click:'sheet-save'},{name:'saved 1 closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'saved 1',find_text:NOTE1,timeout:15},{name:'saved 1 state',native:'state'},
   {name:'feedback again',click:'feedback-new'},{name:'feedback 2 window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'feedback 2 sheet',until:'feedback-note'},{name:'focus 2',click:'feedback-note'},{name:'type 2',type:NOTE2,into:'feedback-note'},{name:'draft 2 ready',native:'dirty'},
   {name:'fail send',faults:['fail_before_send']},{name:'save 2',click:'sheet-save'},
   {name:'not sent',until:'sheet-status',contains:'没有保存'},{name:'retry 2',click:'sheet-save'},{name:'saved 2 closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'saved 2',find_text:NOTE2,timeout:15},{name:'saved 2 state',native:'state'},
   // The session expires on the server while a draft is open: the open sheet offers the login itself; the same draft and request are retried by hand.
   {name:'feedback 3',click:'feedback-new'},{name:'feedback 3 window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'feedback 3 sheet',until:'feedback-note'},{name:'focus 3',click:'feedback-note'},{name:'type 3',type:NOTE3,into:'feedback-note'},
   {name:'expire',native:'fixture_get',path:'/__fixture/expire'},{name:'save 3',click:'sheet-save'},
   {name:'relogin asked',until:'sheet-login'},{name:'expired state',native:'state'},{name:'slow cookie read once',native:'login_cookie_delay',seconds:4},{name:'relogin',click:'sheet-login'},{name:'preparing window',native:'wait_state',windows:3,login_window:true,timeout:5},{name:'close preparing login',native:'close_login'},{name:'reopen while old read pending',click:'sheet-login'},{name:'old read ignored',native:'wait_state',windows:3,login_window:true,late_ignored:1,timeout:20},{name:'reopened state',native:'state'},{name:'web relogin',native:'web_login'},
   {name:'relogged',until:'sheet-status',contains:'已重新登录',timeout:15},{name:'relogged state',native:'state'},{name:'relogin closed',native:'wait_state',windows:2,login_window:false,timeout:20},
   {name:'retry 3',click:'sheet-save'},{name:'saved 3 closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'saved 3',find_text:NOTE3,timeout:15},{name:'saved 3 state',native:'state'},
   {name:'wrong open',click_prefix:'wrong-new-'},{name:'wrong window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'wrong sheet',until:'wrong-label'},{name:'wrong label',click:'wrong-label'},{name:'type wrong',type:WRONG},
   {name:'save wrong',click:'sheet-save'},{name:'wrong saved closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'wrong saved',find_text:WRONG,timeout:15},{name:'wrong saved state',native:'state'},
   {name:'correct open',click_prefix:'wrong-correct-'},{name:'correct window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'correct sheet',until:'correction-note'},{name:'correct note',click:'correction-note'},{name:'type correction',type:'虚构：已订正。'},
   {name:'save correction',click:'sheet-save'},{name:'corrected closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'corrected',find_text:'已订正',timeout:15},{name:'corrected state',native:'state'},
   {name:'detail snapshot',native:'snapshot'},
   {name:'reopen',native:'reopen'},{name:'reopened feedback',find_text:NOTE1,timeout:15},{name:'reopened correction',find_text:'已订正',timeout:15},
   {name:'oral open',key:'n',modifiers:['command']},{name:'oral window',native:'wait_state',windows:2,login_window:false,timeout:10},{name:'oral sheet',until:'oral-subject'},
   // In the order a parent fills it: each string must land in its own field, exactly (the old focus binding pulled both into the subject).
   {name:'oral subject',click:'oral-subject'},{name:'type subject',type:'英语',into:'oral-subject'},
   {name:'oral what',click:'oral-what'},{name:'type what',type:ORAL,into:'oral-what'},{name:'oral snapshot',native:'snapshot'},
   {name:'save oral',click:'sheet-save'},{name:'oral listed closed',native:'wait_state',windows:1,login_window:false,timeout:15},{name:'oral listed',find_text:ORAL,timeout:15},{name:'oral listed state',native:'state'},
   {name:'other child',key:String(otherIndex+1),modifiers:['command']},{name:'other state',native:'state'},
   {name:'isolation',find_text:NOTE1,absent:true,timeout:8},
   {name:'back',key:String(childIndex+1),modifiers:['command']},
   {name:'next day',key:']',modifiers:['command']},{name:'next state',native:'state'},
   {name:'today',key:'t',modifiers:['command']},{name:'today state',native:'state'},
   // A tomorrow date is shown as 明天+its own role word, never an invented 明早.
   {name:'tomorrow row',click:'row-'+math.id},{name:'tomorrow words',until:'fact-'+tomorrow.role,contains:tomorrow.label+' 明天'},{name:'no invented morning',find_text:'明早',absent:true,timeout:3},
   {name:'narrow',width:900,native:'snapshot'},
   // At 900 the chosen item is a detail page over the kept list: 返回清单 brings back the same list before choosing again.
   {name:'back to list',click:'detail-back'},{name:'list kept',until:'row-'+item.id},{name:'900 pick',click:'row-'+item.id},...fits(item),{name:'back state',native:'state'},
   {name:'web tools for the same task',click:'row-'+item.id},{name:'check entry',click:'check-web'},{name:'web surface ready',native:'wait_surface',surface:'web',task:item.id,timeout:15},{name:'web state',native:'state'},
   {name:'web back',click:'web-back'},{name:'native back',native:'wait_surface',surface:'native',timeout:10},{name:'web back state',native:'state'}];
  const stepsFile=path.join(out,'native-steps.json');fs.writeFileSync(stepsFile,JSON.stringify(steps));
  const shots=path.join(out,'shots');fs.mkdirSync(shots,{recursive:true});
  const support=fs.mkdtempSync(path.join(os.tmpdir(),'grove-native-support-'));
  const env={...env0,FAMILY_DESKTOP_SUPPORT_DIR:support,FAMILY_DESKTOP_TEST_ORIGIN:origin,FAMILY_DESKTOP_TEST_SETUP_INPUTS:JSON.stringify([origin]),
   FAMILY_DESKTOP_TEST_SURFACE:'native',FAMILY_DESKTOP_TEST_LOGIN:JSON.stringify([USER,PASS]),FAMILY_DESKTOP_TEST_NATIVE_STEPS:stepsFile,FAMILY_DESKTOP_TEST_SNAPSHOT_DIR:shots,FAMILY_DESKTOP_SMOKE_HOLD:'1'};
  const proc=spawn(path.join(app,'Contents/MacOS/YiqiChengzhang'),['--smoke-test'],{env,stdio:['ignore','pipe','pipe']});
  let text='',stoppedForFailure=false;
  // The driver has already stopped and recorded a failed step. Reap only this runner's fictional App,
  // including a still-open draft sheet, instead of waiting five/seven minutes for the watchdog.
  function stopFinishedFailedRun(){
   if(stoppedForFailure)return;
   for(const line of text.split('\n')){
    let state;try{state=JSON.parse(line)}catch{continue}
    if(state.state==='native_loaded'&&state.steps.some(s=>s.result?.ok===false)){
     stoppedForFailure=true;if(proc.exitCode===null)proc.kill('SIGTERM');return;
    }
   }
  }
  proc.stdout.on('data',d=>{text+=d;fs.appendFileSync(path.join(out,'native.jsonl'),d);stopFinishedFailedRun()});proc.stderr.on('data',d=>fs.appendFileSync(path.join(out,'native.stderr.log'),d));
  const done=once(proc,'exit');const killer=setTimeout(()=>proc.kill('SIGKILL'),420000);const [code]=await done;clearTimeout(killer);
  const lines=text.split('\n').filter(Boolean).map(l=>{try{return JSON.parse(l)}catch{return {raw:l}}});
  const final=lines.find(l=>l.state==='native_loaded');
  assert.ok(final,'native run finished: '+lines.slice(-3).map(l=>JSON.stringify(l).slice(0,400)).join('\n'));
  const failed=final.steps.filter(s=>s.result.ok===false);assert.deepEqual(failed,[],'native steps');
  assert.equal(code,0,'the successful native test App must exit normally');
  const r=Object.fromEntries(final.steps.map(s=>[s.name,s.result]));
  assert.equal(r['still dirty'].dirty,true,'Esc on a dirty sheet keeps editing');
  // The two later items (lesson-day dictation, a scope still pending) are named with their own day on one line, never today's work.
  assert.match(r['list'].text,/即将\/待补 2/);assert.equal(mine.upcoming.length,2,'the frozen day names two later items');
  for(const u of mine.upcoming){assert.ok(r['upcoming'].text.includes(u.day.slice(5)+' '+u.title),'upcoming line lists '+u.title+': '+r['upcoming'].text);
   assert.ok(!mine.groups.flatMap(g=>g.items).some(i=>i.id===u.id),'a later item is not listed as this day\'s work');}
assert.ok(!/以后交|明早/.test(r['list'].text),'no invented handback or morning in the summary: '+r['list'].text);
  assert.equal(r['login state'].login_required,false);assert.equal(r['login state'].login_window,false,'the login window closed itself after login');
  assert.equal(r['expired state'].login_required,true);assert.ok(r['expired state'].sheet.startsWith('feedback-'));assert.equal(r['expired state'].dirty,true);
  assert.equal(r['relogged state'].sheet,r['expired state'].sheet,'the same sheet stayed open through the login');assert.equal(r['relogged state'].dirty,true,'its draft stayed');
  assert.equal(r['relogged state'].login_window,false);assert.equal(r['relogged state'].login_required,false);
  // Save completion gates (all six write paths): the store closes a sheet only on .saved, so each gate first waits for the sheet
  // window to actually close (main only), then finds the saved text, which can no longer be any input, then reads the context
  // before the next real click or fault. find_text alone also matched the still-open input (c916 saved 1: ['feedback-note']).
  const INPUTS=['feedback-note','wrong-label','correction-note','oral-subject','oral-what'],base=r['before feedback state'];
  const matched=g=>[...(r[g].shown_ids||[]),...(r[g].ax_ids||[])];
  assert.equal(base.windows,1,'main window only before the first feedback sheet');assert.equal(base.sheet,'');
  for(const [gate,record] of [['saved 1',true],['saved 2',true],['saved 3',true],['wrong saved',false],['corrected',false],['oral listed',false]]){
   assert.equal(r[gate+' closed'].ok,true,gate+' sheet closed: '+JSON.stringify(r[gate+' closed']));assert.equal(r[gate+' closed'].windows,1);
   assert.equal(r[gate].ok,true,gate+': '+JSON.stringify(r[gate]));assert.ok(!matched(gate).some(id=>INPUTS.includes(id)),gate+' matched an input: '+matched(gate));
   if(record)assert.ok(matched(gate).some(id=>/^record-/.test(id)),gate+' is a saved record card: '+matched(gate));
   assert.equal(r[gate+' state'].sheet,'',gate+': no sheet left open');assert.equal(r[gate+' state'].child,base.child);assert.equal(r[gate+' state'].day,base.day);
   if(gate!=='oral listed')assert.equal(r[gate+' state'].selection,base.selection,gate+': same task');
  }
  // Each new sheet is its own fresh window (old one gone) before focus and typing; each note lands exactly, never appended.
  for(const w of ['feedback window','feedback 2 window','feedback 3 window','wrong window','correct window','oral window'])assert.equal(r[w].ok,true,w+': '+JSON.stringify(r[w]));
  assert.equal(r['type note'].field,NOTE1);assert.equal(r['type 2'].field,NOTE2,'NOTE2 in a fresh empty note, not appended to NOTE1');assert.equal(r['type 3'].field,NOTE3);
  assert.equal(r['draft 2 ready'].dirty,true,'the failed-send fault comes only after the new NOTE2 draft is ready');
  for(const g of ['reopened feedback','reopened correction'])assert.ok(!matched(g).some(id=>INPUTS.includes(id)),g+' matched an input: '+matched(g));
  assert.ok(matched('reopened feedback').some(id=>/^record-/.test(id)),'reopened NOTE1 is a stored record: '+matched('reopened feedback'));
  assert.equal(r['type subject'].field,'英语');assert.equal(r['type what'].field,ORAL,'each oral string only in its own field');
  assert.ok(lines.filter(l=>l.state==='login_opened').length>=2&&lines.filter(l=>l.state==='login_returned').length>=2,'two logins, each back on the same workbench');
  const posts=auth.seen.filter(s=>s.method==='POST'&&s.path==='/api/task/feedback'),refused=posts.filter(s=>s.status===401);
  assert.equal(refused.length,1,'the expired session refused one feedback post before any write');
  const later=posts.slice(posts.indexOf(refused[0])+1);assert.ok(later.length===1&&later[0].key===refused[0].key&&later[0].status<300,'one manual retry, same request key: '+JSON.stringify(later));
  const leave=r['draft-safe close/quit'];
  assert.equal(leave.dirty,true);assert.equal(leave.window_open_after_close,true);
  assert.equal(leave.quit_key_posted,true,'a real Command-Q was posted to the active sheet');
  // An inactive independent test Mac need not designate a key window. Observe the actual targeted key dispatch,
  // then require a separate real Quit request to reach and be cancelled by the application's own draft guard.
  // Global hardware-keyboard focus is not claimed by this event-driver acceptance.
  assert.equal(leave.quit_key_delivered_to_target,true,'Command-Q reached the declared own test window');
  if(leave.guarded_quit_delegate_calls>0){
   assert.equal(leave.guarded_quit_reply,'cancelled','the App draft guard cancelled the actual Quit request');
  }else{
   // Cocoa may stop Quit while its own sheet is open, before asking the delegate. Verify that exact
   // visible own-sheet context still exists; never manufacture a delegate reply or call that branch exercised.
   assert.equal(leave.quit_own_modal_preserved,true,'the actual Quit request left the same visible own sheet open');
   assert.equal(leave.guarded_quit_reply,'none','no cancellation callback is invented');
  }
  assert.equal(leave.window_open_after_quit,true);assert.equal(leave.still_dirty,true,'Command-Q did not discard the draft');
  // A native modal may stop Command-Q before applicationShouldTerminate. Never invent its callback;
  // the subsequent real retry and exact saved-note/key readback below still have to pass.
  assert.ok(['cancelled','none'].includes(leave.quit_reply),'the app did not approve termination: '+leave.quit_reply);
  assert.ok(final.events.some(e=>e.discard_prompt),'the discard prompt defaulted to keep editing');
  assert.equal(r['other state'].child,other.child_id);assert.notEqual(r['next state'].day,r['today state'].day);assert.equal(r['today state'].day,first.today);
  assert.equal(r['web surface ready'].ok,true,"the same task's web page actually shows within the bound: "+JSON.stringify(r['web surface ready']));
  assert.equal(r['web state'].web_visible,true,'the existing check entry opens the same task in the web tools');
  // [1] one real double click on the login button: one login window while it is open (main + login), main only after the one real submit.
  assert.equal(r['login open'].click_count,2);assert.equal(r['login one window'].ok,true,JSON.stringify(r['login one window']));assert.equal(r['login one window'].windows,2);
  assert.equal(r['login closed'].ok,true,JSON.stringify(r['login closed']));assert.equal(r['login closed'].windows,1);
  // The expired login runs with the feedback sheet open (expired state: sheet feedback-…, dirty): that SwiftUI sheet is its own
  // visible window, so the expired state already counts main + sheet (2 in the batch constants above). Every count below is that
  // value, +1 only while a login window is open; the initial login (no sheet) keeps its own 2 while open / 1 after.
  const expiredWindows=r['expired state'].windows;assert.ok(expiredWindows>=2,'main window plus the open feedback sheet: '+expiredWindows);
  // [2] the preparing login window closed by its own close path, reopened by the real button while its slow read is pending:
  // the old read really arrives and is ignored, the closed window never comes back, one new window; then one real submit.
  assert.equal(r['slow cookie read once'].ok,true);assert.equal(r['preparing window'].ok,true,JSON.stringify(r['preparing window']));
  assert.equal(r['close preparing login'].ok,true,JSON.stringify(r['close preparing login']));
  assert.equal(r['preparing window'].windows,expiredWindows+1);assert.equal(r['close preparing login'].windows,expiredWindows);
  assert.equal(r['old read ignored'].ok,true,JSON.stringify(r['old read ignored']));assert.equal(r['old read ignored'].windows,expiredWindows+1);
  assert.ok(r['old read ignored'].late_ignored>=1);assert.ok(r['old read ignored'].login_generation>r['close preparing login'].closed_generation);
  assert.equal(r['reopened state'].sheet,r['expired state'].sheet,'the same feedback sheet stays open through close and reopen');assert.equal(r['reopened state'].dirty,true,'its draft stays');
  assert.equal(r['reopened state'].login_window,true);assert.equal(r['reopened state'].windows,expiredWindows+1);
  assert.equal(r['relogin closed'].ok,true,JSON.stringify(r['relogin closed']));assert.equal(r['relogin closed'].windows,expiredWindows,'the login closes; the same feedback sheet continues');
  // [4] after the web state above was captured, the real web-back button returns to the same child, day and task, frame unchanged.
  assert.equal(r['native back'].ok,true,JSON.stringify(r['native back']));assert.equal(r['web back state'].surface,'native');
  assert.equal(r['web back state'].child,r['web state'].child);assert.equal(r['web back state'].day,r['web state'].day);
  assert.equal(r['web back state'].selection,r['web state'].selection);assert.equal(r['web back state'].selection,item.id);
  assert.deepEqual(r['web back state'].window_frame,r['web state'].window_frame);
  assert.equal(final.isolation.support_is_default,false);
  // The server's own rows: one record per request, wrong note and correction on the same task, oral addition signed, other child untouched.
  const after=await day(mine.child_id),row=after.groups.flatMap(g=>g.items).concat(after.closed.flatMap(g=>g.items)).find(i=>i.id===item.id);
  assert.deepEqual(row.records.map(x=>x.note).filter(n=>n.startsWith('虚构反馈')),[NOTE1,NOTE2,NOTE3]);
  assert.equal(row.wrong.length,1);assert.ok(row.wrong[0].title.includes(WRONG));assert.equal(row.wrong[0].state,'已订正');
  assert.equal(row.closed,false,'words and wrong notes never mark the task done');
  const oral=after.groups.flatMap(g=>g.items).find(i=>i.title.includes(ORAL));assert.ok(oral,'oral addition listed');
  assert.equal(oral.origin,'oral');assert.equal(oral.subject,'英语');assert.equal(oral.facts.find(f=>f.role==='due').known,false,'teacher date stays unknown');
  const theirs=await day(other.child_id);assert.ok(!JSON.stringify(theirs).includes('虚构'),'nothing reached the other child');
  console.log(JSON.stringify({ok:true,app_exit:code,steps:final.steps.length,out,shots:fs.readdirSync(shots)}));
 }finally{await stopFixture()}
})().catch(e=>{console.error(e);process.exit(1)});
