'use strict';
// Keep cleanup available for existing Graph connections; new setup uses Calendar link.
async function refreshMicrosoft(){
 const s=await api('/api/microsoft/status');
 $('#microsoft-existing').hidden=!s.connected&&!s.account_label&&!s.configured;
 $('#microsoft-existing-status').textContent=s.account_label||'Saved Microsoft configuration';
}
$('#remove-microsoft').onclick=()=>removeCalendarConnection('/api/calendar-connections/microsoft','Microsoft and all its imported calendars');
