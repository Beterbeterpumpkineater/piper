"""Piper/GTK protocol adapter. One explicit prompt per native sandbox session."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import subprocess
import time

HERE = Path(__file__).resolve().parent
BIN = Path.home()/'.local/opt/freefall/0.14.0'
CLI, RTC = BIN/'freefall', BIN/'freefall-rtc'
INTENT, CONFIG = HERE/'skydive-intent', HERE/'transport.toml'
PINS = {
    CLI:'6a70c2fc253a422a4207f4573c780187467d4b64b6a7d4b558ba979b95ca772c',
    RTC:'83a201e1cd45eb9c8e53bc859f0ac87ced7cafd4660e43fed1faff4950feeae5',
    CONFIG:'2b5a4592bf56a463f64bee78372aa1ee0c297fd70ee220acb7dc3117172c157a',
    INTENT:'8728a572cd91416a1cedba28103b6bfce2aeb1644a8622ca2ce8e1be6ba376c9',
}
STATUS = 'Piper needs its verified Skydive transport on this computer.'
AVAILABLE = all(p.is_file() and not p.is_symlink() for p in PINS)
ACTIONS = {'open settings','open volume control','move settings to the next workspace','move settings back','stop'}
MISMATCH = 'Skydive reply did not match this request.'
INVALID = 'Piper could not verify this request or display.'
ENDED = 'Skydive did not return a usable reply. Nothing was changed.'
READY = b'[READY] Enter an instruction, /allow or /deny for confirmations, /overlay off or /overlay on to hide or show overlay ink, /clear to erase drawings, or /quit to disconnect.'
CONTEXT = ('Piper is a semantic Niri window controller. The pixels are a dummy sandbox. '
           'Never interact with it. Interpret only the typed JSON request. layout is left-to-right '
           'output:workspace:apps. Select exactly one offered action for one offered output. '
           'For a focus action in inactive, use that target workspace ID on the selected output. '
           'Otherwise use its active workspace ID, including for move and stop. '
           'Use stop for ambiguity, a question, unsupported requests or multiple actions. '
           'Return one computer.ink text1 at 40,80. Its exact text must be PIPER TOKEN OUTPUT WORKSPACE ACTION '
           'using the given token, selected connector, its numeric workspace ID and a literal choice. '
           'No punctuation, explanation, extra commands, or other tools.')
FLAGS = ['--mode','sandbox','--transport','rust','--interactive','--timeout','30','--fps','1',
         '--no-mic','--no-wake-word','--no-planner','--no-auto-update','--no-hyprland-bindings',
         '--session-config',str(CONFIG),'--context',CONTEXT]
BASE_ENV = {'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}

def _verify(files):
    for p in files:
        try:
            with p.open('rb') as f:
                if p.is_symlink() or hashlib.file_digest(f,'sha256').hexdigest()!=PINS[p]:
                    raise RuntimeError(STATUS)
        except OSError:
            raise RuntimeError(STATUS) from None

def _intent(mode, tag, data):
    try:
        r = subprocess.run([INTENT,mode,tag], input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL,timeout=0.5,env=BASE_ENV)
        if r.returncode==0:
            return r.stdout.decode('ascii')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    raise RuntimeError(MISMATCH if mode=='reply' else INVALID)

def _scope(output, workspace, choices, layout):
    if not isinstance(layout,(list,tuple)) or not 1<=len(layout)<=2:
        raise RuntimeError(INVALID)
    ids = {}
    for entry in layout:
        m = isinstance(entry,str) and re.fullmatch(r'([A-Za-z0-9_-]{1,40}):([1-9][0-9]{0,19}):(settings,volume|settings|volume|none)',entry)
        if not m or m[1] in ids or int(m[2]) in ids.values() or int(m[2])>=2**64:
            raise RuntimeError(INVALID)
        ids[m[1]]=int(m[2])
    if output is None and workspace is None:
        if not isinstance(choices,dict) or not choices or not set(choices)<=set(ids):
            raise RuntimeError(INVALID)
        candidates=choices
    else:
        if not isinstance(output,str) or type(workspace)!=int or ids.get(output)!=workspace:
            raise RuntimeError(INVALID)
        candidates={output:choices}
    result={}
    for out, options in candidates.items():
        if not isinstance(options,(tuple,list)) or len(options)>5 or any(type(x)!=str or x not in ACTIONS for x in options):
            raise RuntimeError(INVALID)
        result[out]=(ids[out], sorted(set(options)|{'stop'}))
    return result

class _Session:
    def __init__(self,fixture=None):
        self.fixture=fixture
        self.proc=None
        self.worker_fd=None
        self.closed=self.sent=False
        self.buffer=b''
        self.output=self.workspace=None

    def request(self,prompt,output,workspace,choices,layout,inactive=None):
        if self.closed or self.proc is not None:
            self.close()
            raise RuntimeError('This Skydive request is no longer active.')
        self.targets=_scope(output,workspace,choices,layout)
        if not isinstance(prompt,str) or not prompt.isascii() or len(prompt)>120:
            raise RuntimeError(INVALID)
        self.prompt=prompt.encode()
        _intent('eligible','-',self.prompt)
        self.token=secrets.token_hex(8)
        inactive={} if inactive is None else inactive
        if not isinstance(inactive,dict) or not set(inactive)<=set(self.targets):
            raise RuntimeError(INVALID)
        owners={int(e.split(':')[1]):e.split(':')[0] for e in layout}
        self.tags={}
        self.sides=[e.split(':')[0] for e in layout]
        for out,(ws,opts) in self.targets.items():
            extra=inactive.get(out,{})
            if not isinstance(extra,dict) or not set(extra)<=set(opts)&{'open settings','open volume control'}:
                raise RuntimeError(INVALID)
            for action in opts:
                target=extra.get(action,ws)
                if type(target)!=int or not 0<target<2**64 or owners.setdefault(target,out)!=out:
                    raise RuntimeError(INVALID)
                if action in extra and target==ws:
                    raise RuntimeError(INVALID)
                key=f'{self.token} {out} {target}'
                self.tags.setdefault(key,(out,target,[]))[2].append(action)
        data=dict(token=self.token,layout=layout,inactive=inactive,
                  choices={o:v[1] for o,v in self.targets.items()},request=prompt)
        self.payload=(json.dumps(data,separators=(',',':'))+'\n').encode('ascii')
        self.deadline=time.monotonic()+30
        argv=[CLI,*FLAGS] if self.fixture is None else self.fixture
        env=BASE_ENV.copy()
        if self.fixture is None:
            env['HOME']=str(Path.home())
        try:
            self.proc=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,
                stderr=subprocess.DEVNULL,env=env,cwd='/',start_new_session=True)
            os.set_blocking(self.proc.stdout.fileno(),False)
        except OSError:
            self.close()
            raise RuntimeError(STATUS) from None

    def _bind_worker(self):
        # The Rust RTC worker uses a new process group, but belongs to the CLI's
        # session. Bind only our direct child-of-child by pidfd, never by name.
        if self.worker_fd is not None or self.proc.poll() is not None:
            return
        if self.fixture is not None and self.fixture[-1]!='child':
            return
        leader=self.proc.pid
        exe=RTC if self.fixture is None else Path('/usr/bin/python3')
        for children in Path(f'/proc/{leader}/task').glob('*/children'):
            try:
                pids=children.read_text().split()
            except OSError:
                continue
            for pid in map(int,pids):
                fd=None
                try:
                    fd=os.pidfd_open(pid)
                    root=Path(f'/proc/{pid}')
                    if (os.getsid(pid)==leader and (root/'exe').samefile(exe)
                            and f'PPid:\t{leader}' in (root/'status').read_text().splitlines()):
                        self.worker_fd,fd=fd,None
                        return
                except OSError:
                    pass
                finally:
                    if fd is not None:
                        os.close(fd)

    def poll(self):
        if self.closed or not self.proc or time.monotonic()>=self.deadline:
            self.close()
            raise RuntimeError(ENDED)
        try:
            self._bind_worker()
            chunk=self.proc.stdout.read(16384)
            if chunk is None:
                return None
            if not chunk:
                raise RuntimeError(ENDED)
            self.buffer+=chunk
            lines=self.buffer.split(b'\n')
            self.buffer=lines.pop()
            if len(self.buffer)>16384:
                raise RuntimeError(ENDED)
            answer=None
            for line in lines:
                if line.startswith((b'[DISCONNECTED]', b'[CONFIRM]', b'[TIMEOUT]', b'[DONE]')):
                    raise RuntimeError(ENDED)
                if line==READY:
                    if self.sent:
                        raise RuntimeError(MISMATCH)
                    self._bind_worker()
                    if self.fixture is None and self.worker_fd is None:
                        raise RuntimeError('Skydive media session could not be verified.')
                    if self.proc.stdin.write(self.payload)!=len(self.payload):
                        raise RuntimeError(ENDED)
                    self.sent=True
                if not line.startswith(b'[SKYDIVE TEXT]'):
                    continue
                if not self.sent or answer or len(line)>180:
                    raise RuntimeError(MISMATCH)
                for tag,(out,ws,opts) in self.tags.items():
                    if line.startswith(b'[SKYDIVE TEXT] PIPER '+tag.encode('ascii')+b' '):
                        answer=_intent('reply',tag,self.prompt.lower()+b'\n'+line)
                        if answer not in opts:
                            raise RuntimeError(MISMATCH)
                        sides=set(re.findall(rb'\b(left|right)(?:most)?\b',self.prompt.lower()))
                        if answer!='stop' and sides:
                            if len(self.sides)!=2 or len(sides)!=1 or out!=self.sides[int(b'right' in sides)]:
                                raise RuntimeError(MISMATCH)
                        self.output,self.workspace=out,ws
                        break
                if not answer:
                    raise RuntimeError(MISMATCH)
            if answer:
                self.close()
            return answer
        except RuntimeError:
            self.close()
            raise
        except (OSError,ValueError):
            self.close()
            raise RuntimeError(ENDED) from None

    def close(self):
        if self.closed:
            return
        self.closed=True
        p=self.proc
        if p:
            self._bind_worker()
            p.stdin.close()
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                self._bind_worker()
                p.kill()
                p.wait()
            p.stdout.close()
            fd,self.worker_fd=self.worker_fd,None
            if fd is not None:
                try:
                    if not select.select([fd],[],[],0)[0]:
                        signal.pidfd_send_signal(fd,signal.SIGKILL)
                        if not select.select([fd],[],[],0.15)[0]:
                            raise RuntimeError('Skydive worker shutdown not verified.')
                except ProcessLookupError:
                    pass
                finally:
                    os.close(fd)

def start():
    if not AVAILABLE:
        raise RuntimeError(STATUS)
    _verify(PINS)
    return _Session()

def start_fixture(argv):
    # Tests only: no switch in the panel or environment can select this route.
    if len(argv)!=4 or list(map(str,argv[:3]))!=['/usr/bin/python3','-IB',str(HERE/'skydive_peer_fixture.py')]:
        raise RuntimeError(STATUS)
    _verify([INTENT,CONFIG])
    return _Session(list(argv))
