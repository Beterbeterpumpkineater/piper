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
# No external target commands. Suppress only host loginctl/pidof checks;
# real layer name/visibility, compositor, Blood permit and GTK dispatch remain.
def private_spawn(argv,*a,**kw):
    if argv==["/usr/bin/unshare","-cn",str(Path.home()/'.local/share/swoopr/.venv/bin/python'),'-IB',str(C/'speech.py'),'--attended-session']:
        assert kw.get('start_new_session') and not a and len(children)==stage
        p=popen(["/usr/bin/unshare","-cn",str(Q.parent/'piper-unified-acceptance-01/qa'),modes[stage]],**kw)
        children.append(p)
        return p
    if argv[:3]==['/usr/bin/niri','msg','--json'] and argv[3:] in (['focused-output'],['overview-state'],['layers']):
        return popen(argv,*a,**kw)
    if argv[0]==str(C/'permit') and len(argv)==6:return popen(argv,*a,**kw)
    if argv[0]=='/usr/bin/loginctl':return popen(['/usr/bin/printf','Active=yes\nType=wayland\nRemote=no\nLockedHint=no\n'],*a,**kw)
    if argv[0]=='/usr/bin/pidof':return popen(['/usr/bin/false'],*a,**kw)
    raise AssertionError('Non-fixture subprocess denied')
subprocess.Popen=private_spawn

def walk(w):
    yield w
    if isinstance(w,Gtk.Container):
        for child in w.get_children():yield from walk(child)
def button(prefix):
    return next(w for w in widgets if isinstance(w,Gtk.Button) and (w.get_label() or '').startswith(prefix))
events=[]
stage=0
start=time.monotonic()
on=None
ended=None
finished=False
win=None

def observe():
    global win,widgets,entry,check,indicator,start,on,ended,stage,finished
    try:
        now=time.monotonic()
        if win is None:
            win=next(w for w in Gtk.Window.list_toplevels() if w.get_title()=='Piper' and w.get_mapped())
            widgets=list(walk(win))
            entry=next(w for w in widgets if isinstance(w,Gtk.Entry) and not w.get_editable())
            check=next(w for w in widgets if isinstance(w,Gtk.CheckButton) and w.get_label()=="Practice checkbox")
            indicator=next(w for w in widgets if isinstance(w,Gtk.Label) and 'MIC OFF' in w.get_text())
            assert not check.get_active() and not entry.get_text() and not children
            entry.connect('changed',lambda w:events.append('text:'+w.get_text()))
            check.connect('toggled',lambda w:events.append('checked' if w.get_active() else 'unchecked'))
            print('Initial state: mapped, off, empty; testing exact launch flag in private shell.',flush=True)
        mode=modes[stage]
        assert win.get_mapped() and now-start<dict(commands=8,burst=4,manual=4,idle=24)[mode],(mode,events,indicator.get_text())
        if on is None:
            if 'MIC ON' in indicator.get_text():
                assert len(children)==stage+1 and children[stage].poll() is None
                on=now
                print('Mock stream on:',mode,flush=True)
            return True
        p=children[stage]
        if 'MIC OFF' not in indicator.get_text():
            assert p.poll() is None and not button('Start voice').get_sensitive()
            if mode=='manual' and now-on>.45:button('Stop').clicked()
            if mode=='burst' and now-on>.95:button('Stop').clicked()
            if mode=='idle' and now-on>20.5:button('Stop').clicked()
            return True
        assert p.returncode==-9 and button('Start voice').get_sensitive() and len(children)==stage+1
        if ended is None:ended=now
        if now-ended<.7:return True
        duration=ended-on
        print('Independent observation:',mode,events,'on_seconds=%.3f'%duration,'child_reaped=',p.returncode,flush=True)
        assert p.stdin.closed and p.stdout.closed
        if mode=='commands':
            assert 3.65<=duration<6 and entry.get_text()=='Alpha.' and not check.get_active()
            assert events==['checked','text:Alpha.','text:Alpha. beta.','text:Alpha.','unchecked']
        else:
            assert entry.get_text()=='Alpha. leak' and check.get_active()
            if mode=='burst':assert events==['text:Alpha. leak','checked']
            else:assert events==[]
        if mode=='idle':assert 20.5<=duration<=22
        if mode in ('manual','burst'):assert .35<=duration<1.5
        stage+=1
        if stage==len(modes):
            finished=True
            button('Close').clicked()
            return False
        events.clear()
        start=now
        on=ended=None
        button('Start voice').clicked()
        return True
    except BaseException:
        traceback.print_exc()
        for child in children:
            if child.poll() is None:child.kill();child.wait(timeout=1)
        os._exit(3)
GLib.timeout_add(60,observe)
sys.argv=sys.argv[1:]
panel.main()
assert finished and len(children)==len(modes) and all(p.returncode==-9 for p in children)
print('PASS one app, four mock sessions, ordered widget changes, burst serialization, Stop, prolonged idle, no silent restart.',flush=True)
