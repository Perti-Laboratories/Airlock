'use strict';
let microsoftWatch=null,microsoftBaseline=null,microsoftConfigLoaded=false;
async function refreshMicrosoft(){
 const s=await api('/api/microsoft/status');
 $('#microsoft-status').textContent=s.error||(s.connected?'Connected · '+(s.cloud==='gcc_high'?'GCC High':'GCC'):s.account_label?'Reconnect to restore calendar access.':s.configured?'Ready to connect.':'Enter the app registration provided by IT.');
 $('#microsoft-account').textContent=s.account_label?'Account: '+s.account_label:'';
 $('#microsoft-redirect').textContent=s.redirect_uri||'';
 if(!microsoftConfigLoaded){for(const [id,key] of [['cloud','cloud'],['tenant','tenant_id'],['client','client_id']])$('#microsoft-'+id).value=s[key]||'';microsoftConfigLoaded=!!s.configured;}
 for(const id of ['microsoft-cloud','microsoft-tenant','microsoft-client','save-microsoft-config'])$('#'+id).disabled=!!s.account_label||s.connected;
 $('#connect-microsoft').disabled=!s.configured;
 $('#connect-microsoft').textContent=s.account_label?'Reconnect Microsoft':'Connect Microsoft';
 $('#list-microsoft').disabled=!s.connected;
 $('#disconnect-microsoft').disabled=!s.connected&&!s.account_label;
 if(s.connected&&microsoftWatch&&s.connected_at!==microsoftBaseline){
  clearInterval(microsoftWatch);microsoftWatch=null;
  $('#microsoft-signin-status').textContent='Microsoft connected. Choose calendars to import.';
  $('#microsoft-auth-link').hidden=true;
 }
}
$('#microsoft-config-form').onsubmit=async e=>{
 e.preventDefault();
 try{await api('/api/microsoft/configure','POST',{cloud:$('#microsoft-cloud').value,tenant_id:$('#microsoft-tenant').value.trim(),client_id:$('#microsoft-client').value.trim()});microsoftConfigLoaded=false;await refreshMicrosoft();$('#microsoft-signin-status').textContent='Configuration saved in Keychain. Connect Microsoft to sign in.';}
 catch(e){$('#microsoft-signin-status').textContent=e.message;}
};
$('#connect-microsoft').onclick=async()=>{
 try{
  microsoftBaseline=(await api('/api/microsoft/status')).connected_at;
  const result=await api('/api/microsoft/connect','POST');
  $('#microsoft-signin-status').textContent=result.browser_opened?'Continue in your default browser. Your organization handles sign-in and consent.':'Open the sign-in link to continue.';
  $('#microsoft-auth-link').href=result.authorization_url;$('#microsoft-auth-link').hidden=result.browser_opened;
  if(microsoftWatch)clearInterval(microsoftWatch);
  const deadline=Date.now()+10*60*1000;
  microsoftWatch=setInterval(async()=>{if(Date.now()>deadline){clearInterval(microsoftWatch);microsoftWatch=null;return;}try{await refreshMicrosoft();}catch{}},3000);
 }catch(e){$('#microsoft-signin-status').textContent=e.message;}
};
$('#list-microsoft').onclick=async()=>{
 try{
  const choices=await api('/api/microsoft/calendars');
  $('#microsoft-choices').replaceChildren(...choices.map(c=>button('Add '+c.name,async()=>{
   await api('/api/microsoft/calendar-sources','POST',{calendar_id:c.id});await refreshCalendar();
   $('#microsoft-signin-status').textContent='Calendar selected. Sync now below or wait for automatic sync. Sharing rules are unchanged.';
  },'secondary')));
 }catch(e){$('#microsoft-signin-status').textContent=e.message;}
};
$('#disconnect-microsoft').onclick=async()=>{
 try{
  await api('/api/microsoft/disconnect','POST');
  if(microsoftWatch)clearInterval(microsoftWatch);microsoftWatch=null;
  $('#microsoft-choices').replaceChildren();$('#microsoft-auth-link').hidden=true;
  $('#microsoft-signin-status').textContent='Disconnected locally. Imported events remain paused. Ask IT to revoke the app grant if needed.';
  await refreshMicrosoft();await refreshCalendar();
 }catch(e){$('#microsoft-signin-status').textContent=e.message;}
};
