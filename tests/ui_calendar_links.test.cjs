const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const {Node}=require('./ui_dom_helper.cjs');
function setup(fail=false){
 const elements=new Map(),calls=[];
 const $=id=>{if(!elements.has(id))elements.set(id,new Node('div'));return elements.get(id);};
 const context=vm.createContext({$,refreshCalendar:async()=>{},api:async(path,method,body)=>{
  calls.push({path,method,body});assert.equal($('#calendar-link-url').value,'');
  if(fail)throw Error('Calendar could not be connected.');
  return path==='/api/calendar-links'?{id:'opaque'}:{status:'completed'};
 }});
 const source=fs.readFileSync('src/airlock/static/workspace.js','utf8');
 vm.runInContext(source.slice(source.indexOf("$('#calendar-link-form').addEventListener")),context);
 $('#calendar-link-name').value='Work';$('#calendar-link-url').value='https://example.invalid/secret.ics';
 return {$,calls,submit:()=>$('#calendar-link-form').listeners.submit({preventDefault(){}})};
}
test('subscription clears secret input and only adds/syncs the calendar, without approving releases',async()=>{
 const w=setup();await w.submit();assert.equal(w.calls[0].body.url,'https://example.invalid/secret.ics');
 assert.deepEqual(w.calls.map(x=>x.path),['/api/calendar-links','/api/calendar-sources/opaque/sync']);
 assert.equal(w.$('#calendar-link-url').value,'');assert.match(w.$('#calendar-link-status').textContent,/sharing rules are unchanged/);
});
test('subscription failure does not echo or restore the secret link',async()=>{
 const w=setup(true);await w.submit();assert.equal(w.$('#calendar-link-url').value,'');
 assert.doesNotMatch(w.$('#calendar-link-status').textContent,/secret|example.invalid/);
 assert.equal(w.$('#save-calendar-link').disabled,false);
});

function removal(fail=false){
 const elements=new Map(),calls=[];
 const $=id=>{if(!elements.has(id)){const n=new Node('div');n.showModal=()=>{n.open=true;};n.close=()=>{n.open=false;};elements.set(id,n);}return elements.get(id);};
 const context=vm.createContext({$,refreshConnections:async()=>calls.push('refresh'),api:async(path,method,body)=>{calls.push({path,method,body});if(fail)throw Error('Removal failed.');}});
 const source=fs.readFileSync('src/airlock/static/workspace.js','utf8');
 vm.runInContext(source.slice(source.indexOf('function removeCalendarConnection('),source.indexOf("$('#calendar-link-form').addEventListener")),context);
 return {$,calls,open:()=>context.removeCalendarConnection('/api/calendar-sources/synthetic','Work calendar')};
}
test('removal requires a concrete confirmation and refreshes only after delete',async()=>{
 const w=removal();w.open();assert.equal(w.calls.length,0);assert.equal(w.$('#calendar-remove-dialog').open,true);
 await w.$('#calendar-remove-confirm').onclick();assert.equal(w.calls[0].method,'DELETE');assert.equal(w.calls[0].path,'/api/calendar-sources/synthetic');
 assert.equal(w.calls[1],'refresh');assert.equal(w.$('#calendar-remove-dialog').open,false);
});
test('failed removal keeps dialog and retry control available',async()=>{
 const w=removal(true);w.open();await w.$('#calendar-remove-confirm').onclick();
 assert.equal(w.$('#calendar-remove-dialog').open,true);assert.equal(w.$('#calendar-remove-error').textContent,'Removal failed.');
 assert.equal(w.$('#calendar-remove-confirm').disabled,false);assert.equal(w.calls.length,1);
});
