"""Isolated PyGObject bridge only. No real audio or host desktop allowed."""
import os, pathlib, sys, time, subprocess, traceback, importlib.util
from pathlib import Path
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk, GLib
C,Q,R=map(lambda k:Path(os.environ[k]),('C','Q','R'))
assert R.parent==Path('/dev/shm') and R.name.startswith('voice-qa.')
assert Path.home()==R/'home' and Path(os.environ['NIRI_SOCKET']).resolve().parent==R
assert sys.argv[1:]==[str(C/'panel.py'),'--muted']
spec=importlib.util.spec_from_file_location('panel',C/'panel.py')
panel=importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)
popen=subprocess.Popen
def private_spawn(argv,*a,**kw):
    if argv[:3]==['/usr/bin/niri','msg','--json'] and argv[3:] in (['focused-output'],['overview-state'],['layers'],['windows'],['focused-window'],['workspaces'],['outputs']):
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
instances=[]
original=panel.Dispatch.__init__
def record(self,*a):
    original(self,*a)
    instances.append(self)
panel.Dispatch.__init__=record
def verify(kind):
    f=read('focused-window')
    assert f['id']==ids[kind] and f['pid']==os.getpid() and f['app_id'] in panel.APPS[kind]
    with popen(['/usr/local/bin/blood-evidence-gate','niri-report',str(f['id']),f['app_id'],'focused'],stdout=subprocess.PIPE) as check:
        data=check.communicate(timeout=3)[0]
        print("independent",kind,f["id"],data.decode().strip(),flush=True)
        assert check.returncode==0
def work():
    global widgets,finished
    yield 850
    pane=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Piper')
    widgets=list(walk(pane))
    indicator=next(w for w in widgets if isinstance(w,Gtk.Label) and 'MIC OFF' in w.get_text())
    d,=instances
    selected=read("focused-output")["name"]
    wins=read("windows")
    for kind,apps in panel.APPS.items():
        ids[kind],=[w["id"] for w in wins if w['app_id'] in apps and w['pid']==os.getpid()]
    assert len(wins)==2 and len(set(ids.values()))==2
    entry=next(w for w in widgets if isinstance(w,Gtk.Entry) and w.get_editable())
    entry.set_text("Switch to Settings");entry.emit("activate")
    yield 480
    print("07 local text control, setup only:",calls,flush=True)
    assert calls in ([],[ids["settings"]])
    calls.clear()
    verify('settings')
    snapshot=d.n.observe(selected,d.trip)
    print("Piper 07 muted, single selected nested output:",selected,flush=True)
    start=time.monotonic()
    def active():
        return time.monotonic()-start<2.5 and pane.get_mapped() and 'MIC OFF' in indicator.get_text() and d.n.safe(selected)
    phrase="open volume control"
    command=panel.authorize(phrase,'text',start,active(),pane.get_visible(),active())
    assert command=='volume' and snapshot[2][phrase][0][0]==ids[command]
    message=d.selected(command,active,snapshot,phrase)
    yield 120
    verify(command)
    assert active() and "Verified focus:" in message and calls==[ids['volume']]
    print('PASS nested 07 volume once; MIC OFF',flush=True)
    finished=True
    button('Close').clicked()
g=work()
def step():
    try:GLib.timeout_add(next(g),step)
    except StopIteration:pass
    except BaseException:
        traceback.print_exc()
        os._exit(3)
    return False
GLib.idle_add(step)
sys.argv=sys.argv[1:]
panel.main()
assert finished
