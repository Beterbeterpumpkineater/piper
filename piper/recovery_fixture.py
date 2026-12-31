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
    # Inject only backend failures. Real entry callbacks, status, timers,
    # native permit and compositor still run; all observations bypass app.
    original=panel.Niri.focus
    def fail(n,p):
        original(n,p)
        raise RuntimeError('synthetic missing focus readback')
    panel.Niri.focus=fail
    def send(cmd):entry.set_text(cmd);entry.emit('activate')
    send('switch to volume control');yield 400
    print('failure',info.get_text(),indicator.get_text(),calls,flush=True)
    assert 'Focus unverified' in info.get_text() and 'MIC ON' in indicator.get_text() and calls==[ids['volume']]
    panel.Niri.focus=original
    send('switch to settings');yield 320
    assert 'Verified focus' in info.get_text() and read('focused-window')['id']==ids['settings']
    class Sidebar:
        def do_action(self,idx):
            events.append('sidebar');return False
    events=[]
    panel.Niri.page_node=lambda *args:('abc',Sidebar())
    send("open fonts");yield 320
    print('failure',info.get_text(),indicator.get_text(),events,flush=True)
    assert 'press unverified' in info.get_text() and 'MIC ON' in indicator.get_text() and events==['sidebar']
    class Field:
        def get_character_count(self):return 0
        def get_text(self,a,b):return ""
        def set_text_contents(self,wanted):events.append('write');raise RuntimeError('synthetic write failure')
    field=Field()
    panel.Niri.search_entry=lambda *args:("search",(Field,field),field)
    send("search for display");yield 320
    print('failure',info.get_text(),indicator.get_text(),events,flush=True)
    assert 'Search write unverified' in info.get_text() and 'MIC ON' in indicator.get_text()
    send("search for display");yield 320
    assert 'Earlier write unverified' in info.get_text() and events==['sidebar','write']
    send('switch to volume control');yield 320
    assert 'Verified focus' in info.get_text() and read('focused-window')['id']==ids['volume'] and 'MIC ON' in indicator.get_text()
    assert calls==[ids['volume'],ids['settings'],ids['volume']]
    send('switch to settings');button('Stop').clicked();yield 300
    assert read('focused-window')['id']==ids['volume'] and len(calls)==3
    assert 'MIC OFF' in indicator.get_text() and children[0].returncode==-9
    send('switch to settings');yield 320
    assert 'Verified focus' in info.get_text() and read('focused-window')['id']==ids['settings'] and 'MIC OFF' in indicator.get_text()
    print('PASS injected focus, sidebar, search failures and repeat-denial, no automatic retry, Stop cancels pending, later typed switch, calls=',calls,flush=True)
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
