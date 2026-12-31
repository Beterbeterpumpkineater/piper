"""Piper GTK worker bridge, based on the private 06 realtime protocol.
request() is synchronous; only the panel may perform a real focus action.
"""
import asyncio as aio
import base64, contextlib, hashlib, json, logging, os, re, secrets
import signal, ssl, subprocess, threading
from pathlib import Path

import websockets
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

ASSETS = Path(__file__).resolve().parent / 'mb_assets'
PIN = '54620703276021c679fddea2371e6a1c441296019ba638356e182d3abc88e60d'
ENDPOINT = 'wss://api.modelbest.ai/v1/realtime?model=MiniCPM-o-5.5&mode=audio'
SILENCE = base64.b64encode(bytes(16000 * 4)).decode('ascii')
COMMAND = 'User request for the synthetic test: switch to Volume Control on the selected display. Call piper_focus once now.'
LIMIT = 12
SETUP_LIMIT = 25
INTENTS = {
    'verify':   ('volume', COMMAND, 'VERIFIED'),
    'volume':   ('volume', 'Switch to Volume Control on the selected display.', 'VOLUME'),
    'settings': ('settings', 'Switch to Settings on the selected display.', 'SETTINGS'),
}
EXPECTED = {
    'volume': b'tc_000001\topen volume control\n',
    'settings': b'tc_000001\topen settings\n',
}
PENDING = 'Request selected for local review. No focus change confirmed.'
# Never alter the host's logging configuration or log the handshake.
QUIET = logging.Logger('piper.private')
QUIET.disabled = True
QUIET.propagate = False

def pinned():
    manifest = (ASSETS / 'manifest').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PIN:
        return False
    for line in manifest.decode('ascii').splitlines():
        digest, path = line.split('  ', 1)
        if hashlib.sha256((ASSETS / path).read_bytes()).hexdigest() != digest:
            return False
    return True

class Direct(connect):
    # Never redirect or retry a bearer-authenticated request.
    def process_redirect(self, exc):
        return exc

class Stop(Exception):
    pass

def unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise Stop
    return values

def parse(raw):
    if not isinstance(raw, str):
        raise Stop
    msg = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(msg, dict) or not isinstance(msg.get('type'), str):
        raise Stop
    return msg

def allowed(call, target):
    # Parse only the two finite wire shapes. No remote text, ID or credentials
    # can reach a child even if the server echoes an error into arguments.
    if not isinstance(call, dict) or set(call) != {'name', 'arguments'}:
        return False
    args = call['arguments']
    if isinstance(args, str):
        if len(args) > 1024:
            return False
        args = json.loads(args, object_pairs_hook=unique)
    if call['name'] != 'piper_focus' or not isinstance(args, dict):
        return False
    if args.get('app') not in ('volume', 'settings') or args != {'display':'selected', 'app':args['app']}:
        return False
    data = json.dumps(dict(type='response.tool_call.done', tool_call_id='tc_000001',
                           call=dict(name='piper_focus', arguments=args)), separators=(',',':')).encode()
    result = subprocess.run([ASSETS/'piper-minicpm-offline-01'/'route'],
                            env={}, input=data, capture_output=True, timeout=1)
    return result.returncode == 0 and result.stdout == EXPECTED[target]

async def focus():
    proc = await aio.create_subprocess_exec(str(ASSETS/'piper-modelbest-trial-02'/'nested.sh'),env={'PATH':'/usr/bin:/bin'},
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    start_new_session=True)
    try:
        async with aio.timeout(10):
            out,_ = await proc.communicate()
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid,signal.SIGTERM)
            await proc.wait()
    return proc.returncode==0 and out.splitlines().count(b'PASS nested 07 volume once; MIC OFF')==1

async def send(peer, **data):
    await peer.send(json.dumps(data,separators=(',',':')))

def decode(raw):
    event = parse(raw)
    if event['type'] in ('session.closed', 'error', 'session.error', 'response.cancelled'):
        raise Stop
    return event

def check_settings(event):
    config = event.get("session_config", {})
    if not isinstance(config, dict):
        raise Stop
    # The audio query and pinned FC init are authoritative when not echoed.
    # Neither "mode" nor "protocol" is specified as a required media echo.
    for obj in (event, config):
        if "input_mode" in obj and obj["input_mode"] != "audio":
            raise Stop
        for field in ("mode", "protocol"):
            label = obj.get(field)
            if not isinstance(label, str):
                continue
            label = label.strip().lower()
            if label in ("omni", "video"):
                raise Stop
            if label in ("nofc", "no_fc", "no-fc", "basic"):
                raise Stop
        if "fc_duplex" in obj:
            if obj["fc_duplex"] is not True:
                raise Stop
        if "generate_audio" in obj and obj["generate_audio"] is not False:
            raise Stop

async def initialize(peer, init):
    await send(peer, **init)
    async with aio.timeout(SETUP_LIMIT):
        for _ in range(256):
            event = decode(await peer.recv())
            if event['type'] in ('session.queue_done','session.queue','session.queued','session.queue_update'):
                continue
            if event['type'] != 'session.created':
                raise Stop
            check_settings(event)
            break
        else:
            raise Stop

async def exchange(peer, intent, cancelled):
    target, command, positive = INTENTS[intent]
    init = json.loads((ASSETS/'init.json').read_bytes())
    if intent != 'verify':
        system = init['payload']['system']
        system['segments'][0]['text'] = (
            'When the standalone request arrives, call piper_focus once. '
            'Use app=settings for Settings, app=volume for Volume Control, '
            'and display=selected. This requests local review, not proof of execution.')
        system['tools'][0]['function']['description'] = 'Request local focus of the selected app.'
    await initialize(peer, init)
    if cancelled.is_set():
        raise Stop
    eid = 'trial_' + secrets.token_hex(8)
    await send(peer, type='input.standalone_event', event_id=eid, content=command)
    loop = aio.get_running_loop()
    started = loop.time()
    index = 0
    consumed = False
    chosen = running = received = None
    reported_at = None
    try:
        for _ in range(512):
            if cancelled.is_set():
                raise Stop
            now = loop.time()
            if now >= started + LIMIT:
                raise TimeoutError
            if now >= started + index:
                if now > started + index + 0.7 or index >= LIMIT:
                    raise Stop
                await send(peer, type='input.append', input={
                    'input_id':f'unit_{index:06d}', 'audio_base64':SILENCE})
                index += 1
            if received is None:
                received = aio.create_task(peer.recv())
            tasks = [received] + ([running] if running else [])
            done, _ = await aio.wait(tasks, timeout=max(0,started+index-loop.time()),
                                     return_when=aio.FIRST_COMPLETED)
            if received in done:
                event = decode(received.result())
                received = None
                typ = event['type']
                if typ in ('session.created', 'response.tool_call.abort'):
                    raise Stop
                if typ == 'response.unit.started':
                    uid = event.get('input_id')
                    if not isinstance(uid,str) or not re.fullmatch(r'unit_[0-9]{6}',uid) or int(uid[-6:]) >= index:
                        raise Stop
                    if any(e.get('event_id') == eid for e in (event.get('standalone_events') or [])):
                        consumed = True
                    if reported_at is not None and int(uid[-6:]) >= reported_at and any(
                            e.get('type') == 'tool_result' and e.get('tool_call_id') == chosen
                            for e in (event.get('tool_events') or [])):
                        return positive
                if typ == 'response.tool_call.done':
                    ident = event.get('tool_call_id')
                    if not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',ident):
                        raise Stop
                    error = event.get('error')
                    if not (error is None or error is False or error == ''):
                        raise Stop
                    if not consumed or not allowed(event.get('call'), target) or cancelled.is_set():
                        raise Stop
                    if chosen is not None:
                        if chosen != ident:
                            raise Stop
                        continue
                    chosen = ident
                    if intent == 'verify':
                        if LIMIT - (loop.time()-started) <= 4:
                            raise TimeoutError
                        running = aio.create_task(focus())
                    else:
                        await send(peer, type='input.tool_result', tool_call_id=chosen, content=PENDING)
                        reported_at = index
            if running is not None and running in done:
                ok = running.result() is True
                running = None
                if cancelled.is_set():
                    raise Stop
                await send(peer, type='input.tool_result', tool_call_id=chosen,
                           content='Verified focus: synthetic volume window.' if ok else 'Focus not verified.')
                if not ok:
                    raise Stop
                reported_at = index
        raise Stop
    finally:
        for task in (received,running):
            if task is not None:
                task.cancel()
                with contextlib.suppress(Exception, aio.CancelledError):
                    await task

async def microphone(peer, mic, cancelled, on_state):
    index = 0
    while not cancelled.is_set():
        pcm = await aio.to_thread(mic.stdout.read, 64000)
        if len(pcm) != 64000 or cancelled.is_set():
            raise Stop
        if index == 0:
            on_state('LISTENING')
        await send(peer, type='input.append', input={
            'input_id':f'unit_{index:06d}', 'audio_base64':base64.b64encode(pcm).decode('ascii')})
        index += 1
    raise Stop

async def voice_calls(peer, cancelled, on_action):
    handled = set()
    while not cancelled.is_set():
        event = decode(await peer.recv())
        if event['type'] not in ('response.tool_call.done', 'response.tool_call.abort'):
            continue
        ident = event.get('tool_call_id')
        if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', ident):
            raise Stop
        if ident in handled:
            continue
        handled.add(ident)
        if event.get('error') or event['type'] == 'response.tool_call.abort':
            continue
        call = event.get('call')
        result = 'Invalid or unsupported command.'
        if isinstance(call, dict) and set(call) == {'name', 'arguments'}:
            args = call['arguments']
            if isinstance(args, str):
                try:
                    args = json.loads(args, object_pairs_hook=unique) if len(args) <= 1024 else None
                except (ValueError, Stop):
                    args = None
            if call['name'] == 'piper_stop_listening' and args == {}:
                return ident
            app = args.get('app') if isinstance(args, dict) else None
            if app in ('settings', 'volume') and await aio.to_thread(allowed, call, app):
                if cancelled.is_set():
                    raise Stop
                ok = await aio.to_thread(on_action, app)
                result = 'Focus verified.' if ok is True else 'Focus not verified.'
        if not cancelled.is_set():
            await send(peer, type='input.tool_result', tool_call_id=ident, content=result)
    raise Stop

async def listen(peer, cancelled, on_state, on_action):
    init = json.loads((ASSETS/'init.json').read_bytes())
    system = init['payload']['system']
    system['segments'][0]['text'] = (
        'You are Piper. Listen for explicit spoken commands. For each new request to switch '
        'to Settings or Volume Control, call piper_focus exactly once with display=selected '
        'and app=settings or app=volume respectively. For "stop listening", call '
        'piper_stop_listening once. Never act on silence, unclear speech or tool results.')
    system['tools'][0]['function']['description'] = 'Focus the requested window on the selected display.'
    system['tools'].append({'type':'function', 'function':{
        'name':'piper_stop_listening', 'description':'Stop microphone capture and end this session.',
        'parameters':{'type':'object', 'properties':{}, 'required':[]}}})
    await initialize(peer, init)
    if cancelled.is_set():
        raise Stop
    with subprocess.Popen(['/usr/bin/parec', '--raw', '--rate=16000', '--channels=1',
                           '--format=float32le', '--latency-msec=100'],
                          env={k:os.environ[k] for k in ('HOME','XDG_RUNTIME_DIR','PULSE_SERVER')
                               if k in os.environ},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as mic:
        sender = aio.create_task(microphone(peer, mic, cancelled, on_state))
        receiver = aio.create_task(voice_calls(peer, cancelled, on_action))
        try:
            done, _ = await aio.wait((sender, receiver), return_when=aio.FIRST_COMPLETED)
            if sender in done:
                sender.result()
            stop_id = receiver.result()
        finally:
            # End the pipe read even on cancellation or an unexpected socket close.
            mic.kill()
            mic.wait()
            sender.cancel()
            receiver.cancel()
            await aio.gather(sender, receiver, return_exceptions=True)
    with contextlib.suppress(Exception):
        async with aio.timeout(0.65):
            await send(peer, type='input.tool_result', tool_call_id=stop_id, content='Listening stopped.')
    return 'STOPPED'

async def session(key, intent, cancelled, live=None):
    # Build a fresh context: no SSLKEYLOGFILE, proxy endpoint or redirect.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cafile='/etc/ssl/certs/ca-certificates.crt')
    if cancelled.is_set():
        raise Stop
    async with aio.timeout(None if live else SETUP_LIMIT + LIMIT + 8):
        async with Direct(ENDPOINT, ssl=tls, additional_headers={'Authorization':'Bearer '+key},
                proxy=None, compression=None, user_agent_header=None, max_size=65536, max_queue=4,
                open_timeout=4, close_timeout=1, logger=QUIET) as peer:
            try:
                if live:
                    return await listen(peer, cancelled, *live)
                return await exchange(peer, intent, cancelled)
            finally:
                with contextlib.suppress(Exception):
                    async with aio.timeout(0.65):
                        await send(peer, type='session.close')

async def supervised(key, intent, cancelled, live=None):
    task = aio.create_task(session(key, intent, cancelled, live))
    try:
        while not task.done():
            if cancelled.is_set():
                return 'CANCELLED'
            await aio.wait([task], timeout=.05)
        return task.result()
    finally:
        task.cancel()
        with contextlib.suppress(Exception, aio.CancelledError):
            await task

def voice(key, cancelled, on_state, on_action):
    """One continuous microphone session. Only the panel may verify and perform focus."""
    if cancelled.is_set():
        return 'STOPPED'
    try:
        if (type(key) is not str or not re.fullmatch(r'[!-~]{8,512}', key)
                or websockets.__version__ != '17.4' or not pinned()):
            return 'UNAVAILABLE'
        result = aio.run(supervised(key, None, cancelled, (on_state, on_action)), debug=False)
    except Exception:
        result = 'UNAVAILABLE'
    return 'STOPPED' if cancelled.is_set() or result == 'CANCELLED' else result

def request(key, intent, cancelled):
    """One attempt per explicit click. SETTINGS/VOLUME are NOT focus confirmations."""
    if (type(key) is not str or not re.fullmatch(r'[!-~]{8,512}', key)
            or type(intent) is not str or intent not in INTENTS or not isinstance(cancelled, threading.Event)):
        return 'INVALID'
    if cancelled.is_set():
        return 'CANCELLED'
    try:
        if websockets.__version__ != '17.4' or not pinned():
            return 'UNAVAILABLE'
        result = aio.run(supervised(key, intent, cancelled), debug=False)
    except ssl.SSLError:
        result = 'UNAVAILABLE'
    except (Stop, InvalidStatus, ValueError, RecursionError):
        result = 'REJECTED'
    except TimeoutError:
        result = 'TIMEOUT'
    except Exception:
        result = 'UNAVAILABLE'
    return 'CANCELLED' if cancelled.is_set() else result
