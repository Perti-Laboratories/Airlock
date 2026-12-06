const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
function ui(){
 const nodes=new Map(),requests=[];let status={configured:false,connected:false,redirect_uri:'http://127.0.0.1:8741/oauth/microsoft/callback'};
 const $=id=>{if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',hidden:false,disabled:false,children:[],replaceChildren(...n){this.children=n;}});return nodes.get(id);};
 const context=vm.createContext({$,Date,setInterval:()=>1,clearInterval(){},refreshCalendar:async()=>{},button:(title,action)=>({title,action}),
 api:async(path,method,body)=>{requests.push({path,method,body});if(path==='/api/microsoft/calendars')return [{id:'opaque',name:'Work'}];return status;}});
 vm.runInContext(fs.readFileSync('src/airlock/static/microsoft.js','utf8'),context);
 return {$,requests,context,status:value=>{status=value;}};
}
test('unknown tenant stays unselected and cannot connect before configuration',async()=>{
 const w=ui();await w.context.refreshMicrosoft();assert.equal(w.$('#microsoft-cloud').value,'');assert.equal(w.$('#connect-microsoft').disabled,true);
 assert.match(w.$('#microsoft-redirect').textContent,/127.0.0.1/);
});
test('configuration posts explicit cloud and IDs without release-policy writes',async()=>{
 const w=ui();w.$('#microsoft-cloud').value='gcc_high';w.$('#microsoft-tenant').value='tenant';w.$('#microsoft-client').value='client';
 await w.$('#microsoft-config-form').onsubmit({preventDefault(){}});
 assert.equal(w.requests[0].body.cloud,'gcc_high');assert.equal(w.requests[0].path,'/api/microsoft/configure');
 assert.ok(w.requests.every(r=>r.path.startsWith('/api/microsoft/')));
});
test('connected account locks configuration and selecting a calendar never resumes sharing',async()=>{
 const w=ui();w.status({configured:true,connected:true,cloud:'gcc_high',tenant_id:'t',client_id:'c',account_label:'example@invalid.test'});
 await w.context.refreshMicrosoft();assert.equal(w.$('#microsoft-cloud').disabled,true);assert.equal(w.$('#list-microsoft').disabled,false);
 await w.$('#list-microsoft').onclick();await w.$('#microsoft-choices').children[0].action();
 assert.equal(w.requests.at(-1).path,'/api/microsoft/calendar-sources');assert.equal(w.requests.at(-1).body.calendar_id,'opaque');
 assert.ok(w.requests.every(r=>!r.path.includes('release-policy')));
});
