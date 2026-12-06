'use strict';
let softwareUpdateState=null,softwareUpdateTimer=null,softwareUpdateStarted=0;
const updateBusy=new Set(['queued','checking','installing']);
function renderSoftwareUpdate(d){
 softwareUpdateState=d;
 $('#installed-version').textContent=d.version?'Version '+d.version:'';
 $('#software-update-status').textContent=d.message||'Check for a new release.';
 const busy=updateBusy.has(d.state);
 $('#check-software-update').disabled=!d.supported||busy;
 $('#install-software-update').hidden=d.state!=='available';
 $('#install-software-update').disabled=busy;
 $('#reload-software-update').hidden=d.state!=='complete';
 if(busy){if(!softwareUpdateStarted)softwareUpdateStarted=Date.now();scheduleSoftwareUpdate();}
 else{softwareUpdateStarted=0;clearTimeout(softwareUpdateTimer);}
}
function scheduleSoftwareUpdate(){
 clearTimeout(softwareUpdateTimer);
 if(Date.now()-softwareUpdateStarted>30*60*1000){
  $('#software-update-status').textContent='Update is taking longer than expected. Keep your data and backup; check data/update.log.';
  return;
 }
 softwareUpdateTimer=setTimeout(()=>refreshSoftwareUpdates(),3000);
}
async function refreshSoftwareUpdates(){
 try{renderSoftwareUpdate(await api('/api/software-updates'));}
 catch(e){
  if(softwareUpdateStarted){$('#software-update-status').textContent='Waiting for Airlock to restart…';scheduleSoftwareUpdate();}
  else{$('#software-update-status').textContent=e.message;$('#check-software-update').disabled=false;}
 }
}
async function startSoftwareUpdate(action){
 const expected=softwareUpdateState?.target;
 $('#check-software-update').disabled=true;$('#install-software-update').disabled=true;
 softwareUpdateStarted=Date.now();
 try{renderSoftwareUpdate(await api('/api/software-updates/'+action,'POST',action==='install'?{expected_commit:expected}:{}));}
 catch(e){
  // A restart can close the request before its response; status is authoritative.
  $('#software-update-status').textContent=e.message+' Checking update status…';scheduleSoftwareUpdate();
 }
}
$('#check-software-update').onclick=()=>startSoftwareUpdate('check');
$('#install-software-update').onclick=()=>startSoftwareUpdate('install');
$('#reload-software-update').onclick=()=>location.reload();
