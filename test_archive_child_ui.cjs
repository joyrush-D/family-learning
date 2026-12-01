// Actual calendar.js/app.js functions in a VM: archive and material gaps follow the current child's stable id while
// `child` holds the display name; a page that returns after a child switch is dropped. Fictional data, no network.
const assert=require('node:assert');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const cal=fs.readFileSync(path.join(__dirname,'calendar.js'),'utf8'),app=fs.readFileSync(path.join(__dirname,'app.js'),'utf8');
const cut=(src,a,b)=>{const i=src.indexOf(a),j=src.indexOf(b,i+1);assert(i>=0&&j>i,'slice '+a);return src.slice(i,j)};
const code=cut(app,'function currentChild(){','function rememberChild(){')+cut(cal,'function groveArchivedChildID(){','function groveArchivedItemHTML(')
 +cut(cal,'async function groveArchivedMore(btn){','async function groveArchivedRestore(')+cut(cal,'async function groveArchivedRestore(','\n// 家庭安排小标签');
const button=()=>({dataset:{},disabled:false,textContent:'更多',insertAdjacentElement(){}});
(async()=>{
 const calls=[];let release;
 const ctx={data:{token:'fixture',children:[{id:'child-1',name:'示例甲'},{id:'child-2',name:'示例乙'}],agent:{
   expired_by_child:{'child-1':{count:3,items:[{id:'a1',child_id:'child-1'}]},'child-2':{count:1,items:[{id:'b1',child_id:'child-2'}]}},
   material_gaps_by_child:{'child-1':[{id:'g1',title:'待整理：学校资料',refs:['message:src-1:g1'],source_ids:['src-1']}]},sources:[{id:'src-1',name:'虚构班级群'}]}},
  child:'示例甲',groveArchivedOpen:true,renders:0,esc:s=>String(s),render(){ctx.renders++},load:async()=>{ctx.loads=(ctx.loads||0)+1},
  schoolMessageIdentity:()=>true,document:{createElement:()=>({setAttribute(){}})},console,
  fetch:(url,opts)=>{calls.push({url,body:opts&&opts.body});return new Promise(r=>{release=r})}};
 vm.createContext(ctx);vm.runInContext(code,ctx);
 let st=vm.runInContext('groveArchivedState()',ctx);
 assert.deepEqual([st.cid,st.n,st.items.map(x=>x.id),st.gaps.map(g=>g.id)],['child-1',3,['a1'],['g1']],'named child reads its own id bucket');
 assert(vm.runInContext('groveArchivedLineHTML()',ctx).includes('1 份学校资料还没读全'),'the unread material is reachable');
 assert(vm.runInContext('groveMaterialGapsHTML(groveArchivedState())',ctx).includes('data-school-original-ref="message:src-1:g1"'),'its original opens');
 const more=vm.runInContext('groveArchivedMore',ctx),btn=button(),late=more(btn);
 assert.match(calls[0].url,/child_id=child-1&offset=1$/,'the page asks by stable id');
 ctx.child='示例乙';
 release({ok:true,json:async()=>({child_id:'child-1',expired:[{id:'a2',child_id:'child-1'},{id:'a3',child_id:'child-1'}],expired_count:3})});await late;
 const box=ctx.data.agent.expired_by_child;
 assert.deepEqual([box['child-1'].items.map(x=>x.id),box['child-2'].items.map(x=>x.id)],[['a1'],['b1']],'a late page after the switch is dropped');
 st=vm.runInContext('groveArchivedState()',ctx);assert.deepEqual([st.cid,st.n,st.items.map(x=>x.id),st.gaps.length],['child-2',1,['b1'],0],'the other child sees only its own');
 ctx.child='示例甲';const now=more(button());release({ok:true,json:async()=>({child_id:'child-1',expired:[{id:'a2',child_id:'child-1'},{id:'b9',child_id:'child-2'}],expired_count:3})});await now;
 assert.deepEqual(box['child-1'].items.map(x=>x.id),['a1','a2'],'a current page appends only this child\'s cards');
 const restore=vm.runInContext('groveArchivedRestore',ctx),done=restore('a1',button());ctx.child='示例乙';
 release({ok:true,json:async()=>({ok:true,state:'pending'})});await done;
 assert.deepEqual(JSON.parse(calls[2].body),{action:'restore',id:'a1'});
 assert.deepEqual([box['child-1'].count,box['child-1'].items.map(x=>x.id),box['child-2'].count],[2,['a2'],1],'restore updates the owner child even after a switch');
 ctx.child='不存在的名字';st=vm.runInContext('groveArchivedState()',ctx);
 assert.deepEqual([st.cid,st.n,st.items.length,st.gaps.length],['',0,0,0],'an unknown child never falls back to everyone');
 console.log(JSON.stringify({passed:true,requests:calls.length,model_calls:0}));
})().catch(e=>{console.error(e);process.exitCode=1});
