// Synthetic original-message time checks. All data fictional; no family API, server, network, collection or model.
// app.js agentTime is the shared formatter for saved original/source times: an unavailable clock is never invented,
// a date-only value keeps its own calendar day, and a full timestamp keeps its actual local time in the old style.
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm');
const {readFileSync}=require('node:fs');
const core=readFileSync(__dirname+'/app.js','utf8');
const escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const UNKNOWN='尚未记录或时间待核对',CLOCK=/\d{1,2}:\d{2}/;
const OLD={month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false};
const ZONES=[['Asia/Shanghai',8],['America/Los_Angeles',-8]];
function inZone(tz,fn){const old=process.env.TZ;process.env.TZ=tz;try{return fn()}finally{if(old===undefined)delete process.env.TZ;else process.env.TZ=old}}
function context(){
 const dialog={innerHTML:'',open:true,close(){this.open=false},querySelector(){return null},querySelectorAll(){return[]}};
 const c=vm.createContext({esc:escape,data:{children:[{id:'child-a',name:'虚构孩子'}],tasks:[],uploads:[],agent:{items:[]}},schoolOriginal:null,syntheticSchoolDialog:()=>dialog,
  schoolOriginalPending:()=>false,currentSources:()=>[],schoolDraftOriginalsHTML:()=>'',schoolPagesHTML:()=>'',schoolPdfHTML:()=>'',schoolTeacherHTML:()=>'',uploadHTML:a=>a.id,
  schoolPdfDocuments:()=>[],schoolPageLinks:()=>[]});
 vm.runInContext(core.slice(core.indexOf('function agentTime('),core.indexOf('function agentPending(')),c);
 vm.runInContext(core.slice(core.indexOf('function taskSchoolMaterialHTML('),core.indexOf('function drawTaskSchoolResources(')),c);
 const start=core.indexOf('function paintSchoolOriginal('),paint=core.slice(start,core.indexOf('\n}\n',start)+3);
 assert.equal(paint.split("$('#schoolOriginalDialog')").length,2,'the real painter; only its dialog lookup is synthetic');
 vm.runInContext(paint.replace("$('#schoolOriginalDialog')",'syntheticSchoolDialog()'),c);
 return {c,dialog};
}
const message=(id,time,extra={})=>({id,kind:'text',sender:id==='202'?'虚构英语老师':'虚构班主任',sender_id:'fiction-'+id,text:'虚构通知'+id+'：请带回执。',time,unread:false,...extra});
const view=m=>({child_id:'child-a',source_id:'fiction-class',message_id:m.id,source_name:'虚构班级群',message:m,attachments:[],unavailable_attachment_ids:[],nearby_materials:[],media:null,material_draft:null,pdf_material:null,pages:[],action_material:{scoped:false,source_message_only:true,quotes:[]}});
function openOriginal(h,m){
 h.c.schoolOriginal={identity:{child_id:'child-a',source_id:'fiction-class',message_id:m.id},view:view(m),busy:false,error:''};h.c.paintSchoolOriginal();
 const html=h.dialog.innerHTML,line=new RegExp('<p class="small muted">'+m.sender+' · ([^<]*)</p>').exec(html);
 assert.ok(html.includes('通知原件')&&html.includes(m.text),'the original message modal shows its own saved words');assert.ok(line,'the modal shows the message sender and time');return line[1];
}

for(const [tz,hours] of ZONES)test(`agentTime shows only the clock a saved value records (${tz})`,()=>inZone(tz,()=>{
 const {c}=context();
 assert.equal(vm.runInContext("-new Date('2026-11-10T12:00:00Z').getTimezoneOffset()/60",c),hours,'the synthetic zone is in effect');
 assert.match(new Date('2026-11-10').toLocaleString('zh-CN',OLD),CLOCK,'the former Date-parse path invents a clock for a date-only value');
 for(const [raw,shown] of [['2026-11-10','11/10'],['2026-01-01','1/1'],['2026-12-31','12/31']])assert.equal(c.agentTime(raw),shown,'date-only keeps its own day, no clock: '+raw);
 for(const raw of ['',null,undefined,'不是时间','2026-02-30','2026-13-01','2026-11','2026','2026-11-10T'])assert.equal(c.agentTime(raw),UNKNOWN,'unknown stays unknown: '+raw);
 for(const raw of ['11/10','Nov 10 2026',' 2026-11-10'])assert.doesNotMatch(c.agentTime(raw),CLOCK,'no clock is invented: '+raw);
 for(const raw of ['2026-11-10T17:00:00+08:00','2026-11-10T20:30:00+08:00','2026-11-10T12:30:00Z','2026-11-10 20:30'])assert.equal(c.agentTime(raw),new Date(raw).toLocaleString('zh-CN',OLD),'a real clock keeps the old local style: '+raw);
 if(tz==='Asia/Shanghai'){assert.equal(c.agentTime('2026-11-10T17:00:00+08:00'),'11/10 17:00');assert.equal(c.agentTime('2026-11-10T20:30:00+08:00'),'11/10 20:30')}
}));

for(const [tz] of ZONES)test(`original message modal and task source keep a date-only time without a clock, first open and reopen (${tz})`,()=>inZone(tz,()=>{
 const h=context(),later=message('202','2026-11-10');
 for(const open of ['first','reopen']){assert.equal(openOriginal(h,later),'11/10',open+': date only, never 08:00/00:00/16:00');assert.equal(later.time,'2026-11-10','the saved original time is not rewritten')}
 const known=[message('201','2026-11-10T17:00:00+08:00'),message('202','2026-11-10T20:30:00+08:00')];
 for(const m of known){const shown=openOriginal(h,m);assert.equal(shown,new Date(m.time).toLocaleString('zh-CN',OLD),'a known send time keeps its own local time');if(tz==='Asia/Shanghai')assert.equal(shown,m.id==='201'?'11/10 17:00':'11/10 20:30')}
 const source=h.c.taskSchoolMaterialHTML(view(later));
 assert.match(source,/class="task-record-heading"/);assert.ok(source.includes('虚构班级群 · 11/10</span>'),'the task source header shows the date only');assert.doesNotMatch(source,CLOCK);
}));
