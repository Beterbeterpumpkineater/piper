"""Isolated PyGObject bridge only. No real audio or host desktop allowed."""
import os, pathlib, sys, time, subprocess, traceback, importlib.util
from pathlib import Path
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk, GLib
C,Q,R=map(lambda k:Path(os.environ[k]),('C','Q','R'))
assert R.parent==Path('/dev/shm') and R.name.startswith('voice-qa.')
assert Path.home()==R/'home' and Path(os.environ['NIRI_SOCKET']).resolve().parent==R
assert sys.argv[1:]==[str(C/'panel.py'),'--voice-session']
spec=importlib.util.spec_from_file_location('panel',C/'panel.py')
panel=importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)
class Clock:
    offset=0
    def monotonic(self):return time.monotonic()+self.offset
    sleep=staticmethod(time.sleep)
clock=Clock();panel.time=clock
popen=subprocess.Popen
modes=['commands','burst','manual','idle']
children=[]
os.mkfifo(Path.home()/"fixture.fifo",0o600)
def private_spawn(argv,*a,**kw):
    if argv==["/usr/bin/unshare","-cn",str(Path.home()/'.local/share/swoopr/.venv/bin/python'),'-IB',str(C/'speech.py'),'--attended-session']:
        assert kw.get('start_new_session') and not a and all(c.poll() is not None for c in children) and len(children)<2
        kw["stderr"]=None
        kw["env"]["XDG_RUNTIME_DIR"]=str(R) # nested unshare cannot follow ancestor /proc/fd alias
        p=popen(["/usr/bin/unshare","-cn","/usr/bin/python3","-IB",str(C/'fake_speech_fixture.py'),*argv[-2:]],**kw)
        children.append(p)
        return p
    if argv[:3]==['/usr/bin/niri','msg','--json'] and argv[3:] in (['focused-output'],['overview-state'],['layers'],['windows'],['focused-window'],['workspaces'],['outputs']):
        return popen(argv,*a,**kw)
    if argv[0]==C/"skydive-intent" and len(argv)==3:return popen(argv,*a,**kw)
    if argv[:3]==['/usr/bin/python3','-IB',str(C/'skydive_peer_fixture.py')]:
        assert kw['env']=={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
        return popen(argv,*a,**kw)
    if argv[0]==str(C/'permit') and len(argv)==6:return popen(argv,*a,**kw)
    if argv[0]=='/usr/bin/loginctl':return popen(['/usr/bin/printf','Active=yes\nType=wayland\nRemote=no\nLockedHint=no\n'],*a,**kw)
    if argv[0]=='/usr/bin/pidof':
        own="freefall" in argv and any(a.proc and a.proc.poll() is None for a in sessions)
        return popen(['/usr/bin/true' if own else '/usr/bin/false'],*a,**kw)
    if argv[:5]==["/usr/bin/niri","msg","action","focus-window","--id"] and int(argv[5]) in ids.values():
        calls.append(int(argv[5]));return popen(argv,*a,**kw)
    raise AssertionError('Non-fixture subprocess denied')
subprocess.Popen=private_spawn

def walk(w):
    yield w
    if isinstance(w,Gtk.Container):
        for child in w.get_children():yield from walk(child)
import json
gi.require_version('GtkLayerShell','0.1')
from gi.repository import GtkLayerShell as Layer
calls=[];ids={};targets=[]
def read(verb):
    with popen(['/usr/bin/niri','msg','--json',verb],stdout=subprocess.PIPE) as p:
        v=p.communicate(timeout=1)[0];assert p.returncode==0;return json.loads(v)
def button(prefix):
    return next(w for w in widgets if isinstance(w,Gtk.Button) and (w.get_label() or '').startswith(prefix))
for app,title in [('org.pulseaudio.pavucontrol','Volume Control'),('org.kde.systemsettings','Appearance — System Settings')]:
    GLib.set_prgname(app)
    w=Gtk.Window(title=title);w.set_default_size(230,180);w.show_all();targets.append(w)
GLib.set_prgname("Piper")
finished=False
assert panel.adapter and not panel.adapter.AVAILABLE
sessions=[];mode="ok";dispatches=[];moves=[]
def make_session():
    session=panel.adapter.start_fixture(["/usr/bin/python3","-IB",str(C/"skydive_peer_fixture.py"),mode])
    sessions.append(session);return session
panel.adapter.start=make_session
original=panel.Dispatch.do
def observe_dispatch(self,c,*args):
    dispatches.append((id(self),c,self.n.bound is not None))
    return original(self,c,*args)
panel.Dispatch.do=observe_dispatch
move=panel.Niri.move_exact
def observe_move(self,wid,dest):
    assert wid==ids["settings"] and Path(os.environ["NIRI_SOCKET"]).resolve().parent==R
    moves.append((wid,dest))
    return move(self,wid,dest)
panel.Niri.move_exact=observe_move
def work():
    global widgets,finished,mode
    yield 1250
    pane=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Piper')
    widgets=list(walk(pane));entry=next(w for w in widgets if isinstance(w,Gtk.Entry) and w.get_editable())
    info=next(w for w in widgets if isinstance(w,Gtk.Label) and 'Listening' in w.get_text())
    indicator=next(w for w in widgets if isinstance(w,Gtk.Label) and 'MIC ON' in w.get_text())
    wins=read('windows')
    print('private Windows',[(w['app_id'],w['id'],w['is_focused']) for w in wins],read('layers'),flush=True)
    for kind,apps in panel.APPS.items():ids[kind],=[w['id'] for w in wins if w["app_id"] in apps and w['pid']==os.getpid()]
    assert len(wins)==2 and len(set(ids.values()))==2
    # Feed synthetic frames through the actual panel tick, never a live child.
    class Frames:
        def __init__(self,pipe):self.pipe=pipe;self.next=None
        def read(self,n):
            if self.next is None:return self.pipe.read(n)
            row=self.next;self.next=None
            return b''.join((json.dumps(['utterance',clock.monotonic(),phrase])+'\n').encode() for phrase in row)
        def close(self):self.pipe.close()
    stream=children[0];stream.stdout=frames=Frames(stream.stdout)
    def snap():
        return {w["id"]:(w["workspace_id"],w["layout"].get("pos_in_scrolling_layout")) for w in read("windows")}
    def check_output():
        with popen(['/usr/local/bin/blood-evidence-gate','niri-report',str(ids["settings"]),'org.kde.systemsettings','output',home['output']],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as instance:
            body,err=instance.communicate(timeout=3)
            print('independent identity/output',body.decode().strip(),err.decode().strip(),flush=True)
            assert instance.returncode==0
    def submit(text):
        entry.set_text(text);entry.emit('activate')
    def report():
        print("panel:",info.get_text(),"dispatches",dispatches[-1:],"focus IDs",calls,"moves",moves,flush=True)
    def verify(kind):
        assert read("focused-window")["id"]==ids[kind]
        app=next(w["app_id"] for w in read("windows") if w["id"]==ids[kind])
        with popen(["/usr/local/bin/blood-evidence-gate","niri-report",str(ids[kind]),app,"focused"],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as checker:
            data,err=checker.communicate(timeout=3)
            print("independent",data.decode().strip(),err.decode().strip(),flush=True)
            assert checker.returncode==0

    lived=time.monotonic()
    def feed(*lines):
        if clock.offset:frames.next=lines
        else:
            with (Path.home()/"fixture.fifo").open("wb") as f:
                f.write(b''.join((json.dumps(line)+"\n").encode() for line in lines))
    def active():
        assert "MIC ON" in indicator.get_text() and stream.poll() is None and children[-1] is stream
    def until(predicate):
        started=time.monotonic()
        while not predicate():
            assert time.monotonic()-started<7,(info.get_text(),calls,dispatches,len(sessions))
            yield 25
    def reaped():
        rc=stream.poll()
        print("Actual speech child return",rc,"closed",stream.stdin.closed,stream.stdout.pipe.closed,flush=True)
        # SIGKILL or normal exit via speech.py watch() on pipe EOF.
        return rc in (-9,0) and stream.stdin.closed and stream.stdout.pipe.closed
    def completed(count,kind):
        want="Settings" if kind=="settings" else "Volume Control"
        yield from until(lambda:len(dispatches)==count and "Verified focus:" in info.get_text() and want in info.get_text() and (read("focused-window") or {}).get("id")==ids[kind])
        print("Completion",count,kind,round(time.monotonic()-lived,3),flush=True)
    def sent(count):
        yield from until(lambda:len(sessions)==count and sessions[-1].sent)
    scratch=next(w for w in widgets if isinstance(w,Gtk.Entry) and not w.get_editable())
    feed("dictate First","Piper, dictate Second","switch to volume control","switch to settings")
    yield from completed(4,"settings")
    report()
    assert scratch.get_text()=="First Second" and len(dispatches)==4
    verify("settings");active()
    feed("we might switch to volume control", "switch to settings and open fonts")
    yield 400
    assert len(dispatches)==4 and not sessions
    last=time.monotonic()
    if os.environ.get("SOAK")=="yes":
        yield 77000
    else:
        clock.offset+=3600
        yield 300
    active()
    elapsed=clock.monotonic()-lived;silence=clock.monotonic()-last
    print("elapsed",elapsed,"quiet",silence,"real elapsed",time.monotonic()-lived,flush=True)
    assert elapsed>75 and silence>20
    feed("Switch to volume control.","Piper, switch to settings.")
    yield from completed(6,"settings")
    report();verify("settings");active()
    assert len(dispatches)==6 and len(children)==1
    print("PASS Local continuous burst, repeated commands after silence and old deadline, one start",flush=True)
    panel.adapter.AVAILABLE=True
    button("Skydive").clicked();yield 200
    assert reaped() and button("Skydive").get_active() and "MIC OFF" in indicator.get_text()
    button("Voice to Skydive").clicked();yield 650
    assert len(children)==2
    stream=children[-1];stream.stdout=frames=Frames(stream.stdout);active()
    feed("focus the audio mixer")
    yield from completed(7,"volume")
    verify("volume");active();assert len(dispatches)==7
    clock.offset+=3600
    feed("can we focus the audio mixer","Piper, type hello","Piper, switch to local","focus the audio mixer and open settings")
    yield 650
    assert len(sessions)==1;active()
    feed("show system preferences","Piper, focus the audio mixer")
    yield from completed(9,"volume")
    report();verify("volume");active()
    assert len(dispatches)==9 and [v.prompt for v in sessions]==[b"focus the audio mixer",b"show system preferences",b"focus the audio mixer"]
    print("PASS Skydive simulated hour, only exact supported voice requests, optional name, serialized burst",flush=True)
    mode="delay";feed("show system preferences");yield from sent(4)
    delayed_start=time.monotonic();mode="ok";feed("focus the audio mixer")
    yield from completed(11,"volume")
    report();active();verify("volume")
    assert len(dispatches)==11 and len(sessions)==5
    delta=time.monotonic()-delayed_start;assert delta>2
    print("Pending second command through verified readback",round(delta,3),"s",flush=True)
    print("PASS speech retained through 2.7s pending request and one fresh layout per follow-up",flush=True)
    mode="slow";feed("show system preferences");yield from sent(6)
    assert not sessions[-1].closed
    clock.offset+=31
    yield from until(lambda: "expired" in info.get_text() and sessions[-1].closed)
    report();active();assert len(dispatches)==11 and sessions[-1].closed
    mode="ok";feed("show system preferences");yield from completed(12,"settings")
    verify("settings");active();assert len(dispatches)==12
    print("PASS one expired Skydive request; same mic subsequent request succeeded",flush=True)
    mode="slow";feed("focus the audio mixer");yield from sent(8)
    assert not sessions[-1].closed
    feed("show system preferences","stop listening","focus the audio mixer")
    yield from until(lambda: "MIC OFF" in indicator.get_text() and sessions[-1].closed and sessions[-1].proc.poll() is not None)
    yield 350
    assert "MIC OFF" in indicator.get_text() and reaped() and sessions[-1].closed
    assert len(dispatches)==12 and len(sessions)==8
    assert all(s.closed and s.proc.poll() is not None for s in sessions)
    print("PASS priority stop in pending burst, all children reaped, no replay",flush=True)
    finished=True;button('Close').clicked()
g=work()
def step():
    try:GLib.timeout_add(next(g),step)
    except StopIteration:pass
    except BaseException:
        traceback.print_exc()
        for child in children:
            if child.poll() is None:child.kill();child.wait(timeout=1)
        os._exit(3)
    return False
GLib.idle_add(step)
sys.argv=sys.argv[1:]
panel.main()
assert finished
