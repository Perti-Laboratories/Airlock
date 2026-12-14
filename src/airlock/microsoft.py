"""Tenant-bound read-only Graph access. No commercial fallback, proxies or redirects."""
import base64
import hashlib
import http.client
import json
import secrets
import threading
import time
import uuid
from urllib.parse import urlencode, urlsplit, unquote, quote
from .google import Keychain
from .memory import ActionError

CLOUDS = {
    'gcc': ('login.microsoftonline.com', 'graph.microsoft.com'),
    'gcc_high': ('login.microsoftonline.us', 'graph.microsoft.us'),
}
CALENDAR_SCOPE = 'Calendars.ReadBasic'


class MicrosoftError(ActionError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class MicrosoftKeychain(Keychain):
    service = 'Airlock.MicrosoftCalendar.v1'

    def set(self, key, value):
        try:
            self._backend().set_password(self.service, key, json.dumps(value))
        except Exception as exc:
            raise MicrosoftError('Could not store Microsoft configuration in macOS Keychain.') from exc

    def delete(self, key):
        if self.get(key) is not None:
            try:
                self._backend().delete_password(self.service, key)
            except Exception as exc:
                raise MicrosoftError('Could not remove Microsoft credentials from macOS Keychain.') from exc


def request_microsoft(host, path, *, form=None, token=None):
    auth = {v[0] for v in CLOUDS.values()}
    graph = {v[1] for v in CLOUDS.values()}
    if (host not in auth | graph or not path.startswith('/') or path.startswith('//')
            or (form is not None and (host not in auth or token))
            or (token is not None and host not in graph)):
        raise MicrosoftError('Unexpected Microsoft endpoint.')
    connection = http.client.HTTPSConnection(host, timeout=25)
    try:
        headers = {'Accept':'application/json'}
        if token:
            headers.update(Authorization='Bearer '+token,
                           Prefer='outlook.timezone="UTC", IdType="ImmutableId"')
        body = None
        if form is not None:
            body = urlencode(form).encode()
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        connection.request('POST' if form is not None else 'GET', path, body, headers)
        response = connection.getresponse()
        raw = response.read(10_000_001)
        if response.status != 200:
            message = {
                400:'Microsoft rejected the request. Check app configuration or reconnect.',
                401:'Microsoft authorization expired. Reconnect the same account.',
                403:'Microsoft denied calendar access. Ask IT to check consent and access policies.',
                404:'Microsoft calendar is unavailable. Choose a readable calendar.',
                429:'Microsoft rate limit reached. Automatic sync will retry with backoff.',
            }.get(response.status, 'Microsoft request failed. Previous calendar data is retained.')
            raise MicrosoftError(message, response.status)
        if len(raw) > 10_000_000:
            raise MicrosoftError('Microsoft response exceeded the local size limit.')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except MicrosoftError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise MicrosoftError('Microsoft is unavailable or returned invalid data. Previous data is retained.') from exc
    finally:
        connection.close()


class MicrosoftCalendar:
    def __init__(self, settings, *, vault=None, transport=None, browser_opener=None):
        self.settings = settings
        self.vault = vault or MicrosoftKeychain()
        self.transport = transport or request_microsoft
        self.browser_opener = browser_opener
        self.lock = threading.RLock()
        self.pending = {}

    def configure(self, cloud, tenant_id, client_id):
        try:
            config = {'cloud':cloud, 'tenant_id':str(uuid.UUID(tenant_id)), 'client_id':str(uuid.UUID(client_id))}
            if cloud not in CLOUDS:raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise MicrosoftError('Choose GCC or GCC High and supply valid tenant and application UUIDs.') from None
        with self.lock:
            if self.vault.get('tokens') or self.vault.get('account'):
                raise MicrosoftError('Disconnect Microsoft before changing cloud, tenant or app.')
            self.pending.clear()
            self.vault.set('client', config)

    def client(self):
        config = self.vault.get('client')
        if not config or config.get('cloud') not in CLOUDS:
            raise MicrosoftError('Save your IT-provided Microsoft app configuration first.')
        # Revalidate local configuration before constructing any endpoint.
        try:
            if any(str(uuid.UUID(config[k])) != config[k] for k in ('tenant_id','client_id')):raise ValueError()
        except (KeyError, TypeError, ValueError, AttributeError):
            raise MicrosoftError('Invalid Microsoft app configuration.') from None
        return config

    def scope(self, config):
        return 'https://'+CLOUDS[config['cloud']][1]+'/'+CALENDAR_SCOPE+' offline_access'

    def status(self):
        with self.lock:
            config = self.vault.get('client') or {}
            account = self.vault.get('account') or {}
            tokens = self.vault.get('tokens') or {}
            return {'configured':bool(config), 'connected':bool(tokens),
                    **{k:config.get(k) for k in ('cloud','tenant_id','client_id')},
                    'account_label':account.get('label'), 'connected_at':tokens.get('connected_at'),
                    'redirect_uri':self.settings.origin+'/oauth/microsoft/callback',
                    'scopes':[CALENDAR_SCOPE,'offline_access'], 'sharing_enabled':False}

    def begin(self):
        with self.lock:
            config = self.client()
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            self.pending = {state:(time.time()+600, verifier, config)}
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            return 'https://'+CLOUDS[config['cloud']][0]+'/'+config['tenant_id']+'/oauth2/v2.0/authorize?'+urlencode({
                'client_id':config['client_id'], 'response_type':'code', 'response_mode':'query',
                'redirect_uri':self.settings.origin+'/oauth/microsoft/callback', 'scope':self.scope(config),
                'state':state, 'code_challenge':challenge, 'code_challenge_method':'S256', 'prompt':'select_account'})

    def open_sign_in(self):
        import webbrowser
        url = self.begin()
        try:opened = bool((self.browser_opener or webbrowser.open)(url))
        except Exception:opened = False
        return {'authorization_url':url, 'browser_opened':opened}

    def validate_token(self, value, config, *, refresh=False):
        allowed = {CALENDAR_SCOPE, 'offline_access'}
        prefix = 'https://'+CLOUDS[config['cloud']][1]+'/'
        scopes = {s.removeprefix(prefix) for s in value.get('scope','').split()}
        if CALENDAR_SCOPE not in scopes or not scopes <= allowed:
            raise MicrosoftError('Microsoft did not grant only the requested read-only access. No new credentials saved.')
        if (not isinstance(value.get('access_token'),str) or not value['access_token']
                or value.get('token_type','').lower() != 'bearer'
                or (not refresh and not value.get('refresh_token'))):
            raise MicrosoftError('Microsoft did not return usable read-only credentials.')
        try:expires = int(value['expires_in'])
        except (ValueError, KeyError, TypeError):raise MicrosoftError('Invalid Microsoft token lifetime.') from None
        if not 0 < expires <= 86400:raise MicrosoftError('Invalid Microsoft token lifetime.')
        return {**value, 'expires_at':time.time()+expires}

    def complete(self, state, code):
        with self.lock:
            pending = self.pending.pop(state, None)
            if not pending or pending[0] < time.time():
                raise MicrosoftError('Microsoft sign-in expired. Start again from Airlock.')
            config = self.client()
            if config != pending[2]:raise MicrosoftError('Microsoft app configuration changed. Start sign-in again.')
            result = self.transport(CLOUDS[config['cloud']][0], '/'+config['tenant_id']+'/oauth2/v2.0/token', form={
                'client_id':config['client_id'], 'grant_type':'authorization_code', 'code':code,
                'redirect_uri':self.settings.origin+'/oauth/microsoft/callback', 'code_verifier':pending[1],
                'scope':self.scope(config)})
            result = self.validate_token(result, config)
            identity = self.transport(CLOUDS[config['cloud']][1], '/v1.0/me/calendar?$select=id,owner', token=result['access_token'])
            label = (identity.get('owner') or {}).get('address')
            mailbox_calendar = identity.get('id')
            if (not isinstance(label,str) or not label.strip() or len(label)>320
                    or not isinstance(mailbox_calendar,str) or not 0<len(mailbox_calendar)<=2048):
                raise MicrosoftError('Could not identify the Microsoft calendar owner. No connection saved.')
            label = label.strip().casefold()
            key = hashlib.sha256((config['cloud']+'|'+config['tenant_id']+'|'+label+'|'+mailbox_calendar).encode()).hexdigest()
            previous = self.vault.get('account')
            if previous and previous.get('key') != key:
                raise MicrosoftError('Reconnect the same Microsoft account. Disconnect first to change accounts.')
            self.vault.set('account', {'label':label, 'key':key})
            self.vault.set('tokens', {**result, 'client':config, 'connected_at':time.time()})

    def reject_callback(self, state):
        with self.lock:self.pending.pop(state,None)

    def disconnect(self):
        with self.lock:
            self.vault.delete('tokens')
            self.vault.delete('account')
            self.pending.clear()

    def remove(self):
        self.disconnect()
        with self.lock:
            self.vault.delete('client')

    def _token(self, config):
        value = self.vault.get('tokens')
        if not value or value.get('client') != config:
            raise MicrosoftError('Connect the configured Microsoft account first.', 401)
        self.validate_token(value,config,refresh=True)
        if value.get('expires_at',0) < time.time()+60:
            try:
                result = self.transport(CLOUDS[config['cloud']][0], '/'+config['tenant_id']+'/oauth2/v2.0/token', form={
                    'client_id':config['client_id'], 'grant_type':'refresh_token',
                    'refresh_token':value['refresh_token'], 'scope':self.scope(config)})
                result = self.validate_token(result,config,refresh=True)
            except MicrosoftError as exc:
                if exc.status in (400,401):self.vault.delete('tokens')
                raise
            value = {**value, **result}
            self.vault.set('tokens',value)
        return value['access_token']

    def _pages(self, config, path, params, limit):
        host = CLOUDS[config['cloud']][1]
        route = '/v1.0/'+path
        next_path = route+'?'+urlencode(params)
        seen, items = set(), []
        for _ in range(200):
            if next_path in seen:raise MicrosoftError('Repeated Microsoft page. Previous data is retained.')
            seen.add(next_path)
            data = self.transport(host,next_path,token=self._token(config))
            page = data.get('value')
            if not isinstance(page,list):raise MicrosoftError('Incomplete Microsoft response. Previous data is retained.')
            items.extend(page)
            if len(items)>limit:raise MicrosoftError('Microsoft calendar exceeds the local sync limit.')
            link = data.get('@odata.nextLink')
            if not link:return items
            if not isinstance(link,str) or len(link)>16000:raise MicrosoftError('Invalid Microsoft pagination link.')
            url = urlsplit(link)
            if (url.scheme!='https' or url.netloc!=host or url.fragment
                    or unquote(url.path)!=unquote(route)):
                raise MicrosoftError('Microsoft pagination left the selected calendar/cloud. Previous data is retained.')
            next_path = url.path+('?' + url.query if url.query else '')
        raise MicrosoftError('Microsoft pagination limit exceeded. Previous data is retained.')

    def calendars(self):
        with self.lock:
            config = self.client()
            rows = self._pages(config,'me/calendars',{'$select':'id,name,owner', '$top':100},1000)
            account = self.vault.get('account')
            if not account:raise MicrosoftError('Reconnect Microsoft to identify this account.')
            result=[]
            for row in rows:
                ident=row.get('id') if isinstance(row,dict) else None
                if not isinstance(ident,str) or not 0<len(ident)<=2048:raise MicrosoftError('Invalid Microsoft calendar ID.')
                # Separate provider/account namespace; cannot collide with Google or another tenant.
                key='microsoft:'+hashlib.sha256((account['key']+'|'+ident).encode()).hexdigest()
                result.append({'id':key,'provider_id':ident,'account_key':account['key'],
                               'name':str(row.get('name') or 'Calendar')[:240], 'timezone':self.settings.workspace_timezone})
            return result

    def events(self, source, start, end):
        with self.lock:
            config = self.client()
            account = self.vault.get('account') or {}
            if source.account_key != account.get('key'):
                raise MicrosoftError('This calendar belongs to a different Microsoft account. Reconnect its owner.')
            return self._pages(config,'me/calendars/'+quote(source.provider_calendar_id,safe='')+'/calendarView',{
                'startDateTime':start.isoformat(), 'endDateTime':end.isoformat(), '$top':250,
                '$select':'id,subject,start,end,isAllDay,isCancelled,showAs,responseStatus,attendees,location,changeKey,seriesMasterId,originalStartTimeZone,originalEndTimeZone'},50000)
