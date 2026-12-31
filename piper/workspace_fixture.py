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
    if argv[:3]==['/usr/bin/niri','msg','--json'] and argv[3:] in (['focused-output'],['overview-state'],['layers'],['windows'],['focused-window'],['workspaces']):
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
    submit("Switch to Volume Control");yield 360
    assert read("focused-window")['id']==ids['volume'] and calls==[ids['volume']]
    before=snap()
    home,=[w for w in read("workspaces") if w["is_focused"]]
    away,=[w for w in read("workspaces") if w['output']==home['output'] and w['idx']==home['idx']+1]
    print('home',home,'next',away,'original positions',before,flush=True)
    moves=[]
    original=panel.Niri.move_exact
    def observe(self,wid,destination):
        assert Path(os.environ['NIRI_SOCKET']).resolve().parent==R
        assert wid==ids['settings'] and destination in (home['id'],away['id'])
        moves.append((wid,destination))
        try:return original(self,wid,destination)
        except Exception:
            traceback.print_exc();raise
    panel.Niri.move_exact=observe
    frames.next='I might move Settings to the next workspace.';yield 360
    assert frames.next is None and not moves and snap()==before
    frames.next='Piper, move Volume Control to the next workspace.';yield 360
    assert info.get_text().startswith('Command not recognized') and not moves and snap()==before
    submit("Move Settings back");yield 360
    assert 'No Settings move' in info.get_text() and not moves and snap()==before
    submit("Move Settings to the next workspace");button('Stop').clicked();yield 360
    assert 'MIC OFF' in indicator.get_text() and not moves and snap()==before and stream.returncode==-9
    print('PASS conversation, wrong target, unowned return, pending command cancelled on Stop',flush=True)
    for channel in ("typed","voice"):
        if channel=="voice":
            button("Start voice").clicked();yield 680
            assert len(children)==2 and 'MIC ON' in indicator.get_text()
            stream=children[1];stream.stdout=frames=Frames(stream.stdout)
        def say(text):
            if channel=="voice":frames.next=text+'.'
            else:submit(text)
        away,=[w for w in read("workspaces") if w["output"]==home["output"] and w["idx"]==home["idx"]+1]
        print(channel,"fresh next workspace",away,flush=True)
        nc=len(moves)
        say("Move Settings to the next workspace");yield 530
        print(channel,'out',info.get_text(),snap(),moves,flush=True)
        assert info.get_text().startswith("Settings moved") and moves[nc:]==[(ids["settings"],away["id"])]
        assert snap()[ids["settings"]][0]==away["id"] and snap()[ids['volume']]==before[ids['volume']]
        assert read("focused-window")['id']==ids['volume']
        check_output()
        say("Move Settings to the next workspace");yield 370
        assert len(moves)==nc+1 and info.get_text().startswith("Move Settings back first")
        say("Move Settings back");yield 530
        print(channel,'back',info.get_text(),snap(),moves,flush=True)
        assert info.get_text().startswith("Settings returned") and moves[nc+1:]==[(ids["settings"],home["id"])]
        assert snap()==before
        check_output()
        assert calls==[ids['volume']]
        say("Move Settings back");yield 390
        assert 'No Settings move' in info.get_text() and len(moves)==nc+2 and snap()==before
        assert 'MIC ON' in indicator.get_text() if channel=='voice' else 'MIC OFF' in indicator.get_text()
        print('PASS',channel,'exact original tile/workspace, one action per command, no repeat, no bystander move',flush=True)
    frames.next="Piper stop";yield 370
    assert 'MIC OFF' in indicator.get_text() and stream.returncode==-9
    GLib.set_prgname('org.kde.systemsettings')
    duplicate=Gtk.Window(title='System Settings');duplicate.show_all()
    GLib.set_prgname('Piper');yield 250
    trio=snap();assert len(trio)==3
    submit('Move Settings to the next workspace');yield 380
    assert 'exactly one' in info.get_text() and snap()==trio and len(moves)==4
    duplicate.destroy();yield 250
    targets[1].set_title('Save As');yield 250
    submit('Move Settings to the next workspace');yield 380
    assert 'identify' in info.get_text() and len(moves)==4
    targets[1].destroy();yield 250
    submit('Move Settings to the next workspace');yield 380
    assert 'exactly one' in info.get_text() and len(moves)==4 and list(snap())==[ids['volume']]
    print('PASS voice Stop, duplicate/mistitled/missing Settings refused',flush=True)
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
