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
popen=subprocess.Popen
modes=['commands','burst','manual','idle']
children=[]
def private_spawn(argv,*a,**kw):
    if argv==["/usr/bin/unshare","-cn",str(Path.home()/'.local/share/swoopr/.venv/bin/python'),'-IB',str(C/'speech.py'),'--attended-session']:
        assert kw.get('start_new_session') and not a and all(c.poll() is not None for c in children) and len(children)<2
        p=popen(["/usr/bin/unshare","-cn",str(Q.parent/'piper-unified-acceptance-01/qa'),'idle'],**kw)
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
    if argv[0]=='/usr/bin/pidof':return popen(['/usr/bin/false'],*a,**kw)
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
    yield 850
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
            return (json.dumps(['utterance',time.monotonic(),row])+'\n').encode()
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
    submit("Switch to Volume Control");yield 400
    home,=[w for w in read("workspaces") if w["is_focused"]]
    verify("volume");assert not sessions and len(dispatches)==1
    button("Skydive").clicked();yield 250
    assert button("Local").get_active() and not sessions and stream.returncode==-9
    assert panel.adapter.STATUS==info.get_text()
    panel.adapter.AVAILABLE=True
    button("Skydive").clicked();yield 200
    report();assert button("Skydive").get_active() and not sessions and button("Send to Skydive").get_visible()
    assert not any(w["app_id"]=="freefall-bar" for w in read("windows"))
    submit("show system preferences");yield 950
    report();assert "Verified focus" in info.get_text()
    verify("settings")
    assert len(dispatches)==2 and dispatches[0][0]==dispatches[1][0] and dispatches[1][2]
    print("PASS same Piper Dispatch instance for Local and synthetic Skydive semantic reply",flush=True)
    button("Voice to Skydive").clicked();yield 750
    assert len(children)==2 and "MIC ON" in indicator.get_text()
    stream=children[-1];stream.stdout=frames=Frames(stream.stdout)
    frames.next="we could focus the audio mixer";yield 350
    assert len(sessions)==1
    frames.next="Piper, focus the audio mixer.";yield 1050
    report();verify("volume")
    assert len(sessions)==2 and "Verified focus" in info.get_text()
    frames.next="Piper stop";yield 350
    assert stream.returncode==-9 and "MIC OFF" in indicator.get_text()
    print("PASS no ambient request, synthetic STT to peer to real Niri, voice Stop",flush=True)
    before=snap()
    for mode in ("wrong","stale","wrongdisplay","wrongws","duplicate"):
        submit("focus the audio mixer");yield 700
        report();assert "did not match" in info.get_text() and not moves and len(dispatches)==3
    mode="ok";submit("What do you see on my other display?");yield 650
    report();assert "no action" in info.get_text() and len(dispatches)==3
    mode="slow";submit("show system preferences");yield 260
    button("Stop").clicked();yield 320
    assert sessions[-1].closed and len(dispatches)==3
    submit("show system preferences");yield 280
    button("Local").clicked();yield 320
    assert sessions[-1].closed and button("Local").get_active() and "MIC OFF" in indicator.get_text()
    button("Skydive").clicked();yield 180
    submit("show system preferences");yield 330
    targets[1].set_title("Changed — System Settings");yield 1660
    report();assert "changed" in info.get_text() and len(dispatches)==3 and before==snap()
    targets[1].set_title("Appearance — System Settings");yield 300
    print("PASS mismatches, stale token, wrong display/workspace, duplicate response, free-form no action, pending Stop, Local, changed identity",flush=True)
    mode="ok";submit("send system preferences down one desktop");yield 1100
    report();assert len(moves)==1 and "Settings moved" in info.get_text()
    away=snap()[ids["settings"]][0];assert home["id"]!=away
    assert moves==[(ids["settings"],away)] and read("focused-window")["id"]==ids["volume"]
    check_output()
    submit("restore system preferences");yield 1050
    report();assert len(moves)==2 and "Settings returned" in info.get_text() and snap()==before
    check_output()
    print("PASS verified round trip, exactly two moves, same observer and same bystander",flush=True)
    submit("send system preferences down one desktop");yield 980
    away=snap()[ids["settings"]][0]
    submit("show system preferences");yield 930
    report();verify("settings")
    assert sessions[-1].workspace==away and "Verified focus" in info.get_text()
    submit("focus the audio mixer");yield 930
    report();verify("volume")
    assert sessions[-1].workspace==home["id"] and "Verified focus" in info.get_text()
    submit("restore system preferences");yield 980
    report();assert len(moves)==4 and snap()==before
    print("PASS focus inactive workspace by ID in both directions, then exact return",flush=True)
    # Winit exposes one real output. Exercise two real identical PID/app/title
    # windows using a projection of the *read-only* topology, never fake focus.
    GLib.set_prgname("org.pulseaudio.pavucontrol")
    other=Gtk.Window(title="Volume Control");other.set_default_size(200,170);other.show_all()
    GLib.set_prgname("Piper");yield 300
    ids["left"],=[w["id"] for w in read("windows") if w["id"] not in ids.values()]
    assert read("focused-window")["id"]==ids["left"]
    beforedual=snap()
    pair=[w for w in read("windows") if w["id"] in (ids["volume"],ids["left"])]
    assert len({(w["pid"],w["app_id"],w["title"]) for w in pair})==1
    prior=len(dispatches)
    submit("focus the audio mixer");yield 730
    report();assert len(dispatches)==prior and read("focused-window")["id"]==ids["left"]
    get=panel.Niri.get
    def project(self,verb):
        data=get(self,verb)
        if verb=="outputs":
            data["sim-left"]={"logical":{"x":-1250,"y":50,"width":1250,"height":800},"name":"sim-left"}
        elif verb=="focused-output" and (read("focused-window") or {}).get("id")==ids["left"]:
            data["name"]="sim-left"
        elif verb=="windows":
            for a in data:
                if a["id"]==ids["left"]:a["workspace_id"]=199
        elif verb=="workspaces":
            left=(read("focused-window") or {}).get("id")==ids["left"]
            if left:
                for a in data:a["is_focused"]=False
            data.append({"id":199,"idx":1,"output":"sim-left","is_active":True,"is_focused":left})
        return data
    panel.Niri.get=project
    mode="wrongside";submit("Focus the mixer on the right");yield 730
    report();assert "did not match" in info.get_text() and len(dispatches)==prior
    assert read("focused-window")["id"]==ids["left"]
    mode="ok";submit("Focus the mixer on the right");yield 1150
    report();verify("volume")
    selected=sessions[-1];meta=json.loads(selected.payload)
    print("sanitized projection",meta["layout"],meta["choices"],"real window IDs",ids,flush=True)
    assert selected.output=="winit" and selected.workspace==home["id"]
    assert meta["layout"]==["sim-left:199:volume","winit:"+str(home["id"])+":settings,volume"]
    assert all("open volume control" in v for v in meta["choices"].values())
    assert b"Appearance" not in selected.payload and b"org.kde" not in selected.payload
    assert len(dispatches)==prior+1 and "Verified focus" in info.get_text() and beforedual==snap()
    assert all(s.closed and s.proc.poll() is not None for s in sessions)
    print("PASS projected two outputs; rejected wrong side; actual Niri duplicate titles; real focus by ID, all peers closed",flush=True)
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
