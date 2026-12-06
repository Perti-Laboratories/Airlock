const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
function ui(){
 const nodes=new Map(),calls=[],timers=[];let response={supported:true,state:'current',version:'0.14.0',message:'Up to date.'},fail=false;
 const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',hidden:false,disabled:false});return nodes.get(id);};
 const context=vm.createContext({$,Set,Date,location:{reload(){}},setTimeout:fn=>{timers.push(fn);return timers.length;},clearTimeout(){},
 api:async(...args)=>{calls.push(args);if(fail)throw Error('Disconnected');return response;}});
 vm.runInContext(fs.readFileSync('src/airlock/static/updates.js','utf8'),context);
 return {$,calls,timers,context,render:d=>context.renderSoftwareUpdate(d),response:d=>{response=d;},fail:()=>{fail=true;}};
}
test('updates are checked only on a click and install uses the checked revision',async()=>{
 const w=ui();assert.equal(w.calls.length,0);
 w.response({supported:true,state:'available',target:'a'.repeat(40),version:'0.14.0'});
 await w.$('#check-software-update').onclick();assert.equal(w.calls[0][0],'/api/software-updates/check');
 assert.equal(w.$('#install-software-update').hidden,false);
 await w.$('#install-software-update').onclick();assert.equal(w.calls[1][2].expected_commit,'a'.repeat(40));
});
test('in-progress update disables controls and recovers from restart disconnect',async()=>{
 const w=ui();w.render({supported:true,state:'installing',version:'0.14.0',message:'Installing'});
 assert.equal(w.$('#check-software-update').disabled,true);assert.equal(w.$('#install-software-update').hidden,true);
 w.fail();await w.context.refreshSoftwareUpdates();assert.match(w.$('#software-update-status').textContent,/restart/);assert.ok(w.timers.length>1);
});
test('complete asks for reload; failed never exposes install; unsupported disables maintenance',()=>{
 const w=ui();w.render({supported:true,state:'complete',version:'0.14.0'});assert.equal(w.$('#reload-software-update').hidden,false);
 w.render({supported:true,state:'failed',message:'Backup failed'});assert.equal(w.$('#reload-software-update').hidden,true);assert.equal(w.$('#install-software-update').hidden,true);
 w.render({supported:false,state:'unavailable'});assert.equal(w.$('#check-software-update').disabled,true);
});
