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
