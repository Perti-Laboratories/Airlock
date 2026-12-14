const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function ui(status){
 const nodes=new Map(),calls=[];
 const $=id=>{if(!nodes.has(id))nodes.set(id,{});return nodes.get(id);};
 const context=vm.createContext({$,api:async path=>{calls.push(path);return status;},removeCalendarConnection:(...args)=>calls.push(args)});
 vm.runInContext(fs.readFileSync('src/airlock/static/microsoft.js','utf8'),context);
 return {$,calls,context};
}
test('new installation has no direct Microsoft setup',async()=>{
 const w=ui({});await w.context.refreshMicrosoft();assert.equal(w.$('#microsoft-existing').hidden,true);
 const html=fs.readFileSync('src/airlock/static/index.html','utf8');
 assert.doesNotMatch(html,/id="(?:connect-microsoft|microsoft-config-form|microsoft-tenant)"/);
});
test('existing Microsoft connection can be removed',async()=>{
 const w=ui({configured:true,connected:true,account_label:'synthetic@example.test'});await w.context.refreshMicrosoft();
 assert.equal(w.$('#microsoft-existing').hidden,false);w.$('#remove-microsoft').onclick();
 assert.equal(w.calls.at(-1)[0],'/api/calendar-connections/microsoft');
});
