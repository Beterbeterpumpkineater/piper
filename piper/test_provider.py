"""Offline through the exported request() entry point, in an empty netns only."""
import asyncio as aio
import base64, contextlib, importlib.util, io, json, os, secrets
import socket, ssl, subprocess, sys, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import unix_serve
from websockets.exceptions import ConnectionClosed

assert not os.environ.get('WAYLAND_DISPLAY') and not os.environ.get('NIRI_SOCKET')
assert socket.if_nameindex() == [(1, 'lo')] and os.environ['HOME'] == '/nonexistent'
root = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('provider', root/'provider.py')
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)
assert client.pinned()

async def exercise(directory, host, cert, case, intent, expect):
    secret = secrets.token_urlsafe(32)
    path = str(directory/'peer')
    ident = 'tc_999988'
    cancel = threading.Event()
    connections, attempts, faults, results, received = [], [], [], [], []
    target = 'volume' if intent == 'verify' else intent
    begun = time.monotonic()
    if case == 'cancel-before':
        cancel.set()
    if case == 'invalid':
        secret += '\n'

    def local(url, **kw):
        attempts.append(1)
        assert url == 'wss://api.modelbest.ai/v1/realtime?model=MiniCPM-o-5.5&mode=audio'
        assert kw['proxy'] is None and kw['logger'].disabled
        ctx = kw['ssl']
        assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname and ctx.keylog_filename is None
        if case != 'untrusted':
            ctx.load_verify_locations(cafile=cert)
        return direct(url, unix=True, path=path, **kw)

    def handshake(conn, req):
        connections.append(1)
        if req.headers.get_all('Authorization') != ['Bearer '+secret] or req.path != '/v1/realtime?model=MiniCPM-o-5.5&mode=audio':
            faults.append('handshake')
        if case == 'redirect':
            reply = conn.respond(302, 'Redirect')
            reply.headers['Location'] = 'wss://api.modelbest.ai/retry'
            return reply
        if case == 'unauthorized':
            return conn.respond(401, 'Diagnostic: '+secret)

    async def serve(peer):
        async def emit(kind, **fields):
            await peer.send(json.dumps(dict(type=kind, **fields)))
        async def read():
            raw = await peer.recv()
            assert secret not in raw
            return json.loads(raw)
        try:
            init = await read()
            assert init['type'] == 'session.init' and init['payload']['generate_audio'] is False
            assert init['payload']['fc_duplex'] is True
            fn, = init['payload']['system']['tools']
            assert fn['function']['name'] == 'piper_focus'
            if intent == 'verify':
                assert init == json.loads((client.ASSETS/'init.json').read_bytes())
            if case == 'cancel-queued':
                cancel.set()
                assert await read() == {'type':'session.close'}
                return
            await emit('session.queue_done')
            await emit('session.created', session_config={'fc_duplex':True,'generate_audio':case=='audio-on'})
            if case == 'audio-on':
                assert await read() == {'type':'session.close'}
                return
            command = await read()
            assert command['type'] == 'input.standalone_event'
            assert command['content'] == {
                'verify': 'User request for the synthetic test: switch to Volume Control on the selected display. Call piper_focus once now.',
                'settings': 'Switch to Settings on the selected display.',
                'volume': 'Switch to Volume Control on the selected display.'}[intent]
            while True:
                msg = await read()
                if msg['type'] == 'session.close':
                    return
                if msg['type'] == 'input.tool_result':
                    assert msg['tool_call_id'] == ident
                    if intent == 'verify':
                        assert msg['content'] == 'Verified focus: synthetic volume window.'
                    else:
                        assert msg['content'] == 'Request selected for local review. No focus change confirmed.'
                    results.append(1)
                    if case == 'abort-after':
                        await emit('response.tool_call.abort',tool_call_id=ident)
                    if case == 'cancel-after':
                        cancel.set()
                    continue
                assert msg['type'] == 'input.append'
                unit = msg['input']
                assert unit['input_id'] == f'unit_{len(received):06d}'
                assert base64.b64decode(unit['audio_base64'],validate=True) == bytes(64000)
                received.append(time.monotonic())
                event_id = 'not-this-request' if case == 'wrong-id' else command['event_id']
                ack = 'tc_123456' if case == 'unacked' else ident
                await emit('response.unit.started',input_id=unit['input_id'],
                    standalone_events=[{'event_id':event_id}] if len(received)==1 else [],
                    tool_events=[{'type':'tool_result','tool_call_id':ack}] if results else [])
                if len(received) != 1:
                    continue
                args = {'app':target,'display':'selected'}
                if case == 'wrong-target':
                    args['app'] = 'settings' if target=='volume' else 'volume'
                if case == 'extra':
                    args['text'] = secret
                if case == 'dup-arg':
                    args = '{"app":"volume","display":"selected","app":"settings"}'
                if case == 'encoded':
                    args = json.dumps(args)
                call = dict(name='shell' if case=='wrong-tool' else 'piper_focus', arguments=args)
                await emit('response.tool_call.begin', tool_call_id=ident)
                if case == 'abort-before':
                    await emit('response.tool_call.abort', tool_call_id=ident)
                if case == 'error':
                    await emit('response.tool_call.done', tool_call_id=ident, call=call, error={'message':secret})
                await emit('response.tool_call.done', tool_call_id=ident, call=call, error='')
                if case == 'second':
                    await emit('response.tool_call.done', tool_call_id='tc_444444',call=call)
                else:
                    await emit('response.tool_call.done', tool_call_id=ident,call=call)
        except ConnectionClosed:
            if expect not in ('REJECTED','CANCELLED'):
                faults.append('early close')
        except BaseException as exc:
            faults.append(type(exc).__name__)

    direct = client.Direct
    captured = io.StringIO()
    async with unix_serve(serve,path,ssl=host,process_request=handshake,close_timeout=1):
        with patch.object(client,'Direct',local), patch.object(client,'LIMIT',2 if case=='unacked' else 12):
            with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                result = await aio.to_thread(client.request,secret,intent,cancel)
    assert not captured.getvalue() and not faults, (case,faults)
    assert result == expect, (case,result)
    assert len(attempts) == int(case not in ('cancel-before','invalid','bad-intent'))
    assert len(connections) == len(attempts) - int(case=='untrusted')
    assert len(results) == int(case in ('normal','encoded','abort-after','cancel-after','second','unacked'))
    print(f'PASS {case} {intent} {result} opens={len(attempts)} results={len(results)} units={len(received)} ms={(time.monotonic()-begun)*1000:.1f}',flush=True)

async def main():
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        d=Path(tmp)
        key=str(d/'tls.key')
        cert=str(d/'tls.pem')
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1',
            '-nodes','-days','1','-subj','/CN=api.modelbest.ai','-addext','subjectAltName=DNS:api.modelbest.ai',
            '-keyout',key,'-out',cert],check=True,capture_output=True)
        host=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        host.load_cert_chain(cert,key)
        if sys.argv[1:] == ['nested']:
            await exercise(d,host,cert,'normal','verify','VERIFIED')
            return
        assert not sys.argv[1:]
        for case,intent,expect in [
            ('bad-intent','other','INVALID'), ('invalid','settings','INVALID'),
            ('cancel-before','volume','CANCELLED'), ('cancel-queued','settings','CANCELLED'),
            ('normal','settings','SETTINGS'), ('encoded','volume','VOLUME'),
            ('wrong-target','volume','REJECTED'), ('wrong-target','settings','REJECTED'),
            ('wrong-target','verify','REJECTED'), ('abort-before','settings','REJECTED'),
            ('abort-after','volume','REJECTED'), ('cancel-after','volume','CANCELLED'),
            ('wrong-id','settings','REJECTED'), ('wrong-tool','volume','REJECTED'),
            ('dup-arg','settings','REJECTED'), ('extra','volume','REJECTED'),
            ('error','volume','REJECTED'), ('second','settings','REJECTED'),
            ('audio-on','settings','REJECTED'), ('unauthorized','volume','REJECTED'),
            ('redirect','settings','REJECTED'), ('untrusted','settings','UNAVAILABLE'),
            ('unacked','settings','TIMEOUT')]:
            await exercise(d,host,cert,case,intent,expect)

aio.run(main())
