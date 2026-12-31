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
        assert kw.get('start_new_session') and not a and len(children)==0
        p=popen(["/usr/bin/unshare","-cn",str(Q.parent/'piper-unified-acceptance-01/qa'),'idle'],**kw)
        children.append(p)
        return p
    if argv[:3]==['/usr/bin/niri','msg','--json'] and argv[3:] in (['focused-output'],['overview-state'],['layers'],['windows'],['focused-window']):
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
def work():
    global widgets,finished
    yield 850
    pane=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Piper')
    widgets=list(walk(pane));entry=next(w for w in widgets if isinstance(w,Gtk.Entry) and w.get_editable())
    info=next(w for w in widgets if isinstance(w,Gtk.Label) and 'Listening' in w.get_text())
    indicator=next(w for w in widgets if isinstance(w,Gtk.Label) and 'MIC ON' in w.get_text())
    wins=read('windows')
    print('private Windows',[(w['app_id'],w['id'],w['is_focused']) for w in wins],read('layers'),flush=True)
    for kind,apps in panel.APPS.items():ids[kind],=[w['id'] for w in wins if w["app_id"] in apps and w['pid']==os.getpid()]
    assert len(wins)==2 and len(set(ids.values()))==2
    for i,kind in enumerate(('volume','settings','volume','settings')):
        # Model a deliberate click: force layer ownership until Piper relinquishes it.
        Layer.set_keyboard_mode(pane,Layer.KeyboardMode.EXCLUSIVE)
        entry.grab_focus();yield 120
        assert read('focused-window') is None
        yield 100
        print("before submit: focused-window",read("focused-window"),"active-workspace window",[w["active_window_id"] for w in read("workspaces") if w["is_focused"]],flush=True)
        entry.set_text('Switch to '+('Volume Control' if kind=='volume' else 'Settings'))
        then=time.monotonic()
        if i%2:button('Run').clicked()
        else:entry.emit('activate')
        yield 260
        f=read('focused-window')
        active=[w['id'] for w in read('windows') if w['is_focused']]
        print('after',kind,info.get_text(),indicator.get_text(),'focus=',f and f['id'],'active=',active,'mode=',Layer.get_keyboard_mode(pane),'elapsed_with_settle=',time.monotonic()-then,flush=True)
        assert f and f['id']==ids[kind] and f['is_focused'] and active==[ids[kind]]
        assert info.get_text().startswith("Verified focus:") and 'MIC ON' in indicator.get_text()
        assert Layer.get_keyboard_mode(pane)==Layer.KeyboardMode.ON_DEMAND
    assert len(calls)<=4
    button('Stop').clicked();yield 200
    assert 'MIC OFF' in indicator.get_text() and children[0].returncode==-9
    print('PASS two private Niri windows, focus IDs, repeated GTK entry/Run, synthetic microphone reaped, calls=',calls,flush=True)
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
