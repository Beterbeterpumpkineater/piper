"""Niri/GTK/AT-SPI adapter; native Blood controls command vocabulary and authorization."""
import json, os, pathlib, secrets, signal, subprocess, sys, time, fcntl, re, importlib.util
import socket, threading, collections
DIR=pathlib.Path(__file__).resolve().parent
NS="piper-unified-"+secrets.token_hex(5)
APPS={"settings":{"kdesystemsettings","org.kde.systemsettings"},"volume":{"org.pulseaudio.pavucontrol"}}
class Refused(Exception):pass
def load_adapter():
    spec=importlib.util.spec_from_file_location("skydive",DIR/"skydive.py")
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
try:adapter=load_adapter()
except Exception:adapter=None
def load_modelbest():
    spec=importlib.util.spec_from_file_location("piper_modelbest",DIR/"modelbest.py")
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
def run(args,**kw):
    return subprocess.run(args,timeout=.7,check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,**kw).stdout
def identity(w):
    if not isinstance(w,dict) or any(type(w.get(k)) is not int or w[k]<=0 for k in ("id","pid","workspace_id")) or not all(isinstance(w.get(k),str) for k in ("app_id","title")):
        raise Refused("Window identity unavailable.")
    return tuple(w[k] for k in ("id","pid","app_id","workspace_id","title"))
def core(p):return p[:4]
def observed_page(p,op):
    if p is None:return None
    name,sep,app=p[4].partition("—")
    names=("Fonts","Text & Fonts") if op=="fonts" else ("Accessibility",)
    if sep and app.strip()=="System Settings" and name.strip() in names:return name.strip()
# Transcript formatting only. A wake word needs a real boundary, not a
# substring; only Blood decides which actions/targets are valid.
_SEP=r"(?:[ \t]*[,.!?:]+[ \t]*|[ \t]+)"
_WAKE=re.compile(r"(?:(?:hey|okay)"+_SEP+r")?piper(?:"+_SEP+r"|$)",re.I|re.ASCII)
_SKY_WAKE=re.compile(r"(?:(?:hey|okay|ok)"+_SEP+r")?sky[ -]?dive(?:"+_SEP+r"|$)",re.I|re.ASCII)
_LITERAL=re.compile(r"(?:(please)"+_SEP+r")?(search[ \t]+for|type|dictate)[ \t]+(.+)$",re.I|re.ASCII)
# Presentation only. Do not echo literal input, credential cues or opaque values.
_PRIVATE=re.compile(r"\b(?:api|(?:api[ -]?)?keys?|tokens?|bearer|pass[ -]?(?:words?|code|phrase)|pin|otp|secrets?|"
                    r"credentials?|verification code|type|dictate|search for)\b|(?:sk|pk|ghp|github|xox[baprs])[-_]|"
                    r"[@=/\\_+%$#]|\d{4}|[a-z0-9]{17,}",re.I)
def heard(phrase):
    text=" ".join(phrase.split())
    if _PRIVATE.search(text) or not re.fullmatch(r"[a-zA-Z .,!?':’\-]+",text):
        return "Voice input hidden"
    return "Heard  ·  "+text
def normalize(raw,mode="text"):
    raw=raw.strip()
    m=_WAKE.match(raw)
    wake="piper " if m else ""
    body=raw[m.end():] if m else raw
    # Literal content retains case and punctuation. Normalize control words only.
    literal=_LITERAL.fullmatch(body)
    if literal:
        prefix="please " if literal.group(1) else ""
        verb=" ".join(literal.group(2).lower().split());q=literal.group(3)
        if mode=="voice" and verb=="search for":q=q.rstrip(".,!?").strip()
        return wake+prefix+verb+" "+q
    control=re.sub(r"[ \t]+"," ",body.lower().rstrip(".,!?").strip())
    return wake+re.sub(r"^please, ","please ",re.sub(r" *, *",", ",control))
def authorize(raw,mode,start,live,visible,fresh):
    age=int((time.monotonic()-start)*1000)
    if age<0:raise Refused("Invalid command time.")
    def yn(v):return "yes" if v else "no"
    try:
        return run([str(DIR/"permit"),mode,yn(live),yn(visible),str(age),yn(fresh)],input=(raw.strip() if mode=="ask-text" else normalize(raw,mode)),env={})
    except subprocess.CalledProcessError as e:
        if e.returncode==3:
            if mode=="ask-text":raise Refused("Use one line of plain English, up to 120 characters.")
            example="Switch to Settings"
            raise Refused("Command not recognized. Try “"+example+"”.") from None
        if e.returncode==4:
            raise Refused("Command expired. Run it again.") from None
        if e.returncode==5:raise Refused("Session unavailable. Check the active screen and Piper panel.") from None
        raise Refused("Command check failed. Nothing dispatched.") from None
    except (subprocess.SubprocessError,OSError):raise Refused("Command checker unavailable. Nothing dispatched.") from None
class Niri:
    # The selection binds one observed output's currently active workspace.
    # Exact IDs are private: the model sees only the small public layout.
    bound=None
    def topology(self):
        outputs=self.get("outputs")
        rows=[]
        for out,metadata in outputs.items():
            pos=metadata.get("logical")
            if not pos:continue
            if not re.fullmatch("[A-Za-z0-9_-]{1,40}",out) or metadata.get("name")!=out:
                raise Refused("Unknown monitor identity.")
            rows.append((pos["x"],pos["y"],out,pos["width"],pos["height"]))
        if not 1<=len(rows)<=2:raise Refused("Select a one- or two-monitor layout.")
        return tuple(sorted(rows))
    def observe(self,selected,trip):
        sock=os.stat(os.environ["NIRI_SOCKET"])
        topology=self.topology()
        desks=self.get("workspaces");wins=self.windows()
        layout=[];options={};private=[];workspace=None
        for x,y,out,w,h in topology:
            active=[d for d in desks if d["output"]==out and d["is_active"]]
            if len(active)!=1:raise Refused("Active workspace unavailable.")
            home=active[0];wid=home["id"]
            if type(wid) is not int or wid<=0:raise Refused("Workspace identity unavailable.")
            aliases=[]
            if out==selected:workspace=wid
            for kind in ("settings","volume"):
                on_output={d["id"] for d in desks if d["output"]==out}
                candidates=[identity(a) for a in wins if a["workspace_id"] in on_output and a.get("app_id") in APPS[kind]]
                private.append((out,wid,kind,tuple(sorted(candidates))))
                if len(candidates)!=1:continue
                p=candidates[0]
                if p[3]==wid:aliases.append(kind)
                if out!=selected:continue
                options["open "+("settings" if kind=="settings" else "volume control")]=(p,None)
                if p[3]!=wid or kind!="settings" or trip or not (p[4]=="System Settings" or p[4].endswith("— System Settings")):continue
                try:pair=self.workspace_pair(p,False,out)
                except Refused:continue
                options["move settings to the next workspace"]=(p,pair)
            layout.append(f"{out}:{wid}:"+(",".join(aliases) or "none"))
        if workspace is None:raise Refused("Monitor changed. Select Local, then Skydive again.")
        if trip and trip[1][2:4]==(selected,workspace):
            away=trip[1][4]
            there=[identity(w) for w in wins if w["workspace_id"]==away and w.get("app_id") in APPS["settings"]]
            if len(there)==1 and there[0][:3]==trip[0] and self.workspace_pair(there[0],True,selected)==trip[1]:
                options["move settings back"]=(there[0],trip[1])
        return (selected,workspace,options,layout,(sock.st_dev,sock.st_ino,topology,tuple(private)))
    def bound_valid(self):
        if not self.bound:return True
        (selected,workspace,_,_,key),p,pair=self.bound
        sock=os.stat(os.environ["NIRI_SOCKET"])
        if (sock.st_dev,sock.st_ino,self.topology())!=key[:3]:return False
        desks=[d for d in self.get("workspaces") if d["output"]==selected]
        if not pair and p[3] not in {d["id"] for d in desks}:return False
        return [d["id"] for d in desks if d["is_active"]] in ([workspace],[p[3] if not pair else workspace])
    def get(self,name):return json.loads(run(["/usr/bin/niri","msg","--json",name]))
    def windows(self):return self.get("windows")
    def focused(self):return self.get("focused-window")
    def target(self,kind):
        matches=[w for w in self.windows() if isinstance(w,dict) and w.get("app_id") in APPS[kind]]
        if self.bound:
            snapshot,p,pair=self.bound
            # Keep both the source and destination workspace in scope for
            # exact post-move readback, never search another output.
            workspaces={p[3]} if not pair else set(pair[3:])
            matches=[w for w in matches if w["workspace_id"] in workspaces]
            if len(matches)!=1 or identity(matches[0])[:3]!=p[:3]:
                raise Refused("Window identity changed or ambiguous.")
        if len(matches)!=1:raise Refused("Open exactly one "+("System Settings" if kind=="settings" else "Volume Control")+" window.")
        return identity(matches[0])
    def focused_id(self):
        w=self.focused()
        return identity(w) if isinstance(w,dict) and w.get("is_focused") is True else None
    def workspace_pair(self,p,back,selected=None):
        # Resolve the neighbor by local index; address it by stable ID only.
        # Keep the original workspace alive even on dynamically pruned layouts.
        selected=selected or (self.bound[0][0] if self.bound else None)
        out=selected or self.get("focused-output").get("name")
        desks=[w for w in self.get("workspaces") if w.get("output")==out]
        active=[w for w in desks if (selected or w.get("is_focused") is True) and w.get("is_active") is True]
        if not out or len(active)!=1:raise Refused("Active workspace unavailable.")
        home=active[0]
        neighbors=[w for w in desks if w["idx"]==home["idx"]+1]
        if len(neighbors)!=1:raise Refused("Next workspace unavailable.")
        origin=home["id"];away=neighbors[0]["id"]
        if any(type(i) is not int or i<=0 for i in (origin,away)) or origin==away:
            raise Refused("Workspace identity unavailable.")
        if p[3]!=(away if back else origin):raise Refused("Settings is not on the expected workspace.")
        if not back and not home.get("name") and not any(
                w.get("workspace_id")==origin and w.get("id")!=p[0] for w in self.windows()):
            raise Refused("Keep another window on this workspace for the return.")
        sock=os.stat(os.environ["NIRI_SOCKET"])
        pair=(sock.st_dev,sock.st_ino,out,origin,away)
        if self.bound and pair!=self.bound[2]:raise Refused("Neighbor changed. Check Settings.")
        return pair
    def move_exact(self,wid,destination):
        # The Niri CLI accepts mutable indices/names, not workspace IDs.
        request={"Action":{"MoveWindowToWorkspace":{"window_id":wid,"focus":False,
                                                   "reference":{"Id":destination}}}}
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(.7);conn.connect(os.environ["NIRI_SOCKET"])
            conn.sendall(json.dumps(request).encode()+b"\n")
            with conn.makefile("rb") as f:
                if json.loads(f.readline(1024))!={"Ok":"Handled"}:
                    raise Refused("Workspace move unverified. Check Settings manually.")
    def focus(self,p):
        try:
            run(["/usr/bin/niri","msg","action","focus-window","--id",str(p[0])])
            # Poll observations only. Never repeat the focus action.
            for _ in range(10):
                if self.focused_id()==p:return
                time.sleep(.04)
        except Exception as e:raise Refused("Could not confirm keyboard focus.") from e
        raise Refused("Could not confirm keyboard focus.")
    def safe(self,output=None,require_focus=True):
        try:
            states=dict(line.split("=",1) for line in run(["/usr/bin/loginctl","show-session","auto","-p","Active","-p","Type","-p","Remote","-p","LockedHint"]).splitlines())
            if any(states.get(k)!=v for k,v in dict(Active="yes",Type="wayland",Remote="no",LockedHint="no").items()):return False
            # Common local session-lock tools may not update logind. Refuse if present.
            lock=subprocess.run(["/usr/bin/pidof","swaylock","swaylock-effects","gtklock","hyprlock","waylock","swaylock-plugin","kscreenlocker_greet","niri-lock"],timeout=.3,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if lock.returncode!=1:return False
            if self.get("overview-state").get("is_open")!=False:return False
            out=self.get("focused-output")
            if not isinstance(out,dict) or not out.get("name"):return False
            layers=self.get("layers")
            own=[l for l in layers if l.get("namespace")==NS and l.get("layer")=="Overlay"]
            return len(own)==1 and (not require_focus or own[0].get("output")==out["name"]) and (output is None or output==own[0].get("output"))
        except Exception:return False
    def atspi_tree(self,p):
        from swoopr.desktop import atspi
        windows=[w for w in atspi.list_toplevels() if w["title"]==p[4] and w["pid"]==p[1]]
        if len(windows)!=1:raise Refused("Accessible window not unique.")
        app,win=atspi.find_window(p[4])
        if app is None or win is None or app.get_process_id()!=p[1] or win.get_name()!=p[4]:raise Refused("Accessible window mismatched.")
        elements,refs,truncated=atspi.walk_window(win,max_nodes=480)
        if truncated:raise Refused("Accessible tree incomplete.")
        return atspi,elements,refs
    def page_node(self,p,page):
        atspi,elements,refs=self.atspi_tree(p)
        matches=[e for e in elements if e.role=="list-item" and e.name==page and "disabled" not in e.states and {"showing","visible","enabled"}<=atspi._states(refs[e.id]) and e.actions==("Press",)]
        if len(matches)!=1:raise Refused(page+" sidebar item not unique or visible. Clear search first.")
        e=matches[0];node=refs[e.id];iface=node.get_action_iface()
        if node.get_name()!=page or node.get_role_name().lower()!="list item" or iface is None or iface.get_n_actions()!=1 or iface.get_action_name(0)!="Press":raise Refused("Sidebar item changed.")
        return e.id,iface
    def search_entry(self,p):
        atspi,elements,refs=self.atspi_tree(p)
        matches=[e for e in elements if e.role=="entry" and e.name=="Search"]
        if len(matches)!=1:raise Refused("Search entry not unique.")
        e=matches[0];node=refs[e.id]
        if not {"showing","visible","enabled","editable"}<=atspi._states(node) or node.get_name()!="Search" or node.get_role_name().lower()!="text" or "disabled" in e.states:raise Refused("Search entry unavailable.")
        ti=node.get_text_iface();ei=node.get_editable_text_iface()
        if ti is None or ei is None:raise Refused("Search entry not editable.")
        # PyGObject's Accessible.get_text() is a no-argument interface getter,
        # shadowing the text-range method. Bind the real Text API explicitly.
        return e.id,(atspi._atspi().Text,node),ei
def value(t):
    api,node=t
    try:
        count=api.get_character_count(node)
        if not 0<=count<=64:raise Refused("Search field occupied or unavailable.")
        observed=api.get_text(node,0,-1)
        if not isinstance(observed,str) or len(observed)!=count:raise Refused("Search field changed.")
        return observed
    except Refused:raise
    except Exception as e:raise Refused("Could not read Settings search.") from e
class Dispatch:
    def __init__(self,n,scratch):
        self.n=n;self.scratch=scratch;self.owned=None;self.search_blocked=False
        self.trip=None
    def selected(self,c,guard,snapshot,reply):
        # Single serialized handoff; the exact pre-request identities
        # must still match. Never retarget a new window with the same title.
        n=self.n
        if reply not in snapshot[2] or n.observe(snapshot[0],self.trip)!=snapshot:
            raise Refused("Layout or available action changed. Nothing sent to Niri.")
        p,pair=snapshot[2][reply]
        n.bound=(snapshot,p,pair)
        try:
            result=self.do(c,lambda:guard() and n.bound_valid())
            if not n.bound_valid():raise Refused("Monitor changed. Result unverified.")
            if not pair and (n.get("focused-output")["name"]!=snapshot[0] or
                    [d["id"] for d in n.get("workspaces") if d["is_focused"] and d["output"]==snapshot[0]]!=[p[3]]):
                raise Refused("Monitor focus unverified.")
            destination=p[3] if not pair else pair[4 if c=="settings-next" else 3]
            return f"{snapshot[0]} · workspace {destination}: "+result
        finally:n.bound=None
    def move_settings(self,p,back,guard):
        n=self.n
        if not (p[4]=="System Settings" or p[4].endswith("— System Settings")):
            raise Refused("Could not identify the main Settings window.")
        if back and not self.trip:raise Refused("No Settings move to reverse.")
        if not back and self.trip:raise Refused("Move Settings back first.")
        pair=n.workspace_pair(p,back)
        trip=(p[:3],pair)
        if back and self.trip!=trip:raise Refused("Settings or workspace changed. Return skipped.")
        dest=pair[3 if back else 4]
        if not guard() or n.workspace_pair(p,back)!=pair or n.target("settings")!=p or not guard():
            raise Refused("Target or workspace changed. Move skipped.")
        self.trip=None
        try:
            n.move_exact(p[0],dest)
            expected=(*p[:3],dest,p[4])
            # Niri may prune the now-empty next workspace on return.
            if n.target("settings")!=expected or not guard():raise ValueError()
            active=[d for d in n.get("workspaces") if (d.get("is_active") and d.get("output")==pair[2] if n.bound else d.get("is_focused"))]
            if len(active)!=1 or (active[0]["output"],active[0]["id"])!=pair[2:4]:raise ValueError()
            if not back and n.workspace_pair(expected,True)!=pair:raise ValueError()
            if n.target("settings")!=expected:raise ValueError()
        except Exception as e:
            raise Refused("Workspace move unverified. Check Settings manually.") from e
        if not back:self.trip=trip
        return "Settings returned to this workspace." if back else "Settings moved. To undo: “Move Settings back”."
    def do(self,c,guard):
        if not guard():raise Refused("Panel, permission or session changed.")
        op,_,payload=c.partition(" ")
        if op in ("top","bottom","type","undo","check","uncheck"):
            return self.scratch(op,payload)
        if op in ("search","clear") and self.search_blocked:
            raise Refused("Earlier write unverified. Search disabled until relaunch.")
        kind="volume" if op=="volume" else "settings"
        n=self.n;p=n.target(kind)
        if getattr(n,"bound",None) and p!=n.bound[1]:raise Refused("Bound window changed.")
        if c in ("settings-next","settings-back"):
            return self.move_settings(p,c=="settings-back",guard)
        src=n.focused_id()
        # Focus may be the layer itself; no Niri window ID exists for it. Layer visibility is checked separately.
        if op in ("accessibility","fonts"):
            page=observed_page(p,op)
            if page:
                if not guard() or n.target(kind)!=p or n.focused_id()!=src:raise Refused("Target or focus changed.")
                if src!=p:
                    if not guard():raise Refused("Command cancelled.")
                    n.focus(p)
                if not guard() or n.target(kind)!=p or n.focused_id()!=p:raise Refused("Target focus changed.")
                return "Verified "+page+" page."
            page=op.capitalize()
            try:node_id,_=n.page_node(p,page)
            except Refused:
                if op!="fonts":raise
                page="Text & Fonts";node_id,_=n.page_node(p,page)
        elif op in ("search","clear"):
            node_id,ti,_=n.search_entry(p);old=value(ti)
            if op=="search" and old:raise Refused("Search field is occupied. Piper will not overwrite it.")
            if op=="clear" and (self.owned!=(core(p),node_id,old) or not old):raise Refused("Piper only clears its own unchanged search.")
        elif op not in ("settings","volume"):
            raise Refused("Unsupported command.")
        if not guard() or n.target(kind)!=p or n.focused_id()!=src:raise Refused("Target or focus changed.")
        if src!=p:
            if not guard():raise Refused("Command cancelled.")
            n.focus(p)
        if not guard() or n.target(kind)!=p or n.focused_id()!=p:raise Refused("Target focus changed.")
        if op in ("settings","volume"):return "Verified focus: "+("System Settings" if kind=="settings" else "Volume Control")+"."
        if op in ("accessibility","fonts"):
            if not guard() or n.target(kind)!=p or n.focused_id()!=p:raise Refused("Sidebar target changed.")
            observed_id,iface=n.page_node(p,page)
            if n.focused_id()!=p or n.target(kind)!=p or observed_id!=node_id:raise Refused("Sidebar item or focus changed.")
            if not guard():raise Refused("Command cancelled.")
            if not iface.do_action(0):raise Refused("Sidebar press unverified.")
            for _ in range(15):
                try:v=n.focused_id()
                except Refused:raise Refused("Page readback unavailable.")
                actual=observed_page(v,op)
                if actual and core(v)==core(p) and n.target(kind)==v and n.focused_id()==v:
                    return "Verified "+actual+" page."
                time.sleep(.1)
            raise Refused("Could not confirm "+page+" page.")
        if not guard() or n.target(kind)!=p or n.focused_id()!=p:raise Refused("Search target changed.")
        eid,ti,ei=n.search_entry(p)
        if n.target(kind)!=p or n.focused_id()!=p or eid!=node_id or value(ti)!=old:raise Refused("Search field or focus changed.")
        wanted=payload if op=="search" else ""
        if not guard():raise Refused("Command cancelled.")
        self.owned=None
        # Fail closed from the first possible write through exact independent readback.
        self.search_blocked=True
        try:return self.write_search(ei,wanted,p,node_id,kind)
        except Exception as e:raise Refused("Search write unverified. Search disabled until relaunch.") from e
    def write_search(self,ei,wanted,p,node_id,kind):
        n=self.n
        if not ei.set_text_contents(wanted):raise RuntimeError("Search write not acknowledged.")
        for _ in range(10):
            try:v=n.focused_id()
            except Refused:raise RuntimeError("Search focus lost after write.")
            if not v or core(v)!=core(p):raise RuntimeError("Focus changed after search write.")
            try:ob,ot,_=n.search_entry(v)
            except Refused:raise RuntimeError("Search readback unavailable.")
            try:still_target=core(n.target(kind))==core(p)
            except Refused:raise RuntimeError("Search target lost after write.")
            if still_target and ob==node_id and value(ot)==wanted and n.focused_id()==v:
                if wanted:self.owned=(core(p),ob,wanted)
                self.search_blocked=False
                return "Verified search field." if wanted else "Verified Piper search cleared."
            time.sleep(.05)
        raise RuntimeError("Search readback unavailable.")
def instance_lock(path):
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BaseException:os.close(fd);raise
    return fd
def freefall_clear():
    # Check process names only. No session, account, environment or argv inspection.
    try:
        return subprocess.run(["/usr/bin/pidof","freefall","freefall-rtc"],timeout=.4,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==1
    except Exception:return False
def launch(isolated=False,auto_voice=False,open_modelbest=False):
    import gi
    gi.require_version("Gtk","3.0");gi.require_version("GtkLayerShell","0.1")
    from gi.repository import Gtk,Gdk,GLib,Pango,GtkLayerShell as Layer
    n=Niri()
    if not Layer.is_supported():raise SystemExit("Niri layer shell required; microphone not started.")
    display=Gdk.Display.get_default()
    # Pin the compact panel to the currently focused connector when GDK exposes its model.
    output=n.get("focused-output")["name"]
    monitors=[display.get_monitor(i) for i in range(display.get_n_monitors())]
    matches=[m for m in monitors if m.get_model()==output]
    # GDK may expose EDID model instead of connector. Use compositor geometry to resolve uniquely.
    if len(matches)!=1:
        data=n.get("focused-output").get("logical")
        if data:
            matches=[m for m in monitors if (m.get_geometry().x,m.get_geometry().y,m.get_geometry().width,m.get_geometry().height)==(data.get("x"),data.get("y"),data.get("width"),data.get("height"))]
    if len(matches)!=1:
        if len(monitors)==1:matches=monitors
        else:raise SystemExit("Cannot prove panel monitor identity. Mic off.")
    window=Gtk.Window(title="Piper")
    window.set_default_size(400,380)
    Layer.init_for_window(window);Layer.set_namespace(window,NS)
    Layer.set_layer(window,Layer.Layer.OVERLAY);Layer.set_monitor(window,matches[0])
    Layer.set_anchor(window,Layer.Edge.TOP,True);Layer.set_anchor(window,Layer.Edge.RIGHT,True)
    Layer.set_margin(window,Layer.Edge.TOP,16);Layer.set_margin(window,Layer.Edge.RIGHT,16)
    Layer.set_keyboard_mode(window,Layer.KeyboardMode.ON_DEMAND);Layer.set_exclusive_zone(window,-1)
    window.set_name("Piper")
    css=Gtk.CssProvider()
    css.load_from_data(b"""
    #Piper {background:#242321;color:#eee9e2;border:1px solid #5d5650;border-radius:12px;}
    #Piper label {color:#eee9e2;}
    #Piper entry {background:#33312e;color:#f8f3ec;border-radius:7px;padding:8px;}
    #Piper button {background:#383534;color:#eee9e2;border:1px solid #6a5d52;border-radius:7px;padding:6px;}
    #Piper button:hover {background:#534941;}
    #Piper .mode:checked {background:#624525;border-color:#e2a35e;color:#fff3df;}
    #Piper .primary {background:#624525;border-color:#e2a35e;}
    #Piper button:disabled {opacity:0.58;}
    #Piper .voice-on {color:#f5b466;font-weight:bold;}
    #Piper .voice-off {color:#bcb5ad;}
    #Piper .title {font-size:18px;font-weight:bold;}
    #Piper .subtle {color:#c1b7ac;font-size:11px;}
    #PiperCaption {background:#25221f;border:1px solid #96653a;border-radius:14px;}
    #PiperCaption label {color:#fff4e5;font-size:16px;font-weight:bold;}
    #PiperCaption .result {color:#ffc47e;font-size:14px;font-weight:normal;}
    """)
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    # A separate passive layer: the panel remains the only interactive NS.
    caption=Gtk.Window(title="Piper voice")
    caption.set_name("PiperCaption");caption.set_resizable(False)
    caption.set_accept_focus(False);caption.set_focus_on_map(False)
    visual=caption.get_screen().get_rgba_visual()
    if visual:caption.set_visual(visual)
    Layer.init_for_window(caption);Layer.set_namespace(caption,NS+"-caption")
    Layer.set_layer(caption,Layer.Layer.OVERLAY);Layer.set_monitor(caption,matches[0])
    Layer.set_anchor(caption,Layer.Edge.BOTTOM,True);Layer.set_margin(caption,Layer.Edge.BOTTOM,44)
    Layer.set_keyboard_mode(caption,Layer.KeyboardMode.NONE);Layer.set_exclusive_zone(caption,0)
    def pass_through(widget):
        surface=widget.get_window()
        surface.set_pass_through(True)
        try:
            import cairo
            surface.input_shape_combine_region(cairo.Region(),0,0)
        except (ImportError,TypeError,KeyError):pass  # GDK pass-through without the optional cairo bridge
    caption.connect("realize",pass_through)
    lines_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
    lines_box.set_border_width(14);caption.add(lines_box)
    headline=Gtk.Label();result_line=Gtk.Label()
    result_line.get_style_context().add_class("result")
    for line in (headline,result_line):
        line.set_max_width_chars(52);line.set_ellipsize(Pango.EllipsizeMode.END)
        lines_box.pack_start(line,False,False,0)
    result_line.set_line_wrap(True);result_line.set_lines(2);result_line.set_justify(Gtk.Justification.CENTER)
    caption_timer=None;command_heading=None
    def clear_caption():
        nonlocal caption_timer,command_heading
        command_heading=None
        if caption_timer is not None:
            GLib.source_remove(caption_timer);caption_timer=None
        caption.hide();headline.set_text("");result_line.set_text("")
    def show_caption(message,heading=None):
        nonlocal caption_timer
        # Do not let a repeated listening notification erase a fast result.
        if not heading and message.startswith("Listening ·") and caption_timer is not None and modelbest and headline.get_text().startswith("Recognized action"):
            return
        if caption_timer is not None:GLib.source_remove(caption_timer)
        provider="ModelBest" if modelbest else "Skydive" if remote else "Local"
        headline.set_text(heading or command_heading or "Piper  ·  "+provider)
        result_line.set_text("See Piper for details." if _PRIVATE.search(message) else message)
        caption.show_all()
        def expire():
            nonlocal caption_timer
            caption_timer=None;clear_caption()
            return False
        caption_timer=GLib.timeout_add(5000,expire)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.set_border_width(14);window.add(box)
    header=Gtk.Box(spacing=8);box.pack_start(header,False,False,0)
    title=Gtk.Label(label="Piper");title.get_style_context().add_class("title");header.pack_start(title,False,False,0)
    indicator=Gtk.Label(label="● MIC OFF");indicator.get_style_context().add_class("voice-off");header.pack_start(indicator,True,True,0)
    close=Gtk.Button(label="Close");header.pack_end(close,False,False,0)
    selector=Gtk.Box(spacing=5,homogeneous=True);box.pack_start(selector,False,False,0)
    local=Gtk.RadioButton.new_with_label_from_widget(None,"Local")
    sky=Gtk.RadioButton.new_with_label_from_widget(local,"Skydive")
    best=Gtk.RadioButton.new_with_label_from_widget(local,"ModelBest")
    for button in (local,sky,best):
        button.set_mode(False);button.get_style_context().add_class("mode")
        selector.pack_start(button,True,True,0)
    sky.set_tooltip_text("Use the Skydive model through this Piper panel.")
    local.set_tooltip_text("Cancel the pending model request and return to Local muted.")
    sky.set_sensitive(not isolated);local.set_active(True)
    best.set_sensitive(not isolated)
    best.set_tooltip_text("MiniCPM-o 5.5 · Voice and text commands")
    info=Gtk.Label(label="Ready · Voice stays on until you stop it.");info.set_xalign(0);info.set_line_wrap(True);info.set_max_width_chars(44);box.pack_start(info,False,False,0)
    note=Gtk.Label(label="Experimental · Send or Enter shares your typed request, display and workspace IDs and supported app names with Skydive. Uses quota. No screenshots. Piper can focus Settings or Volume Control and move Settings one workspace or back.\nVoice sends only supported commands. Try “Focus the audio mixer”. Say “Stop listening” to end voice.")
    note.set_line_wrap(True);note.set_max_width_chars(43);note.set_xalign(0);note.set_no_show_all(True)
    box.pack_start(note,False,False,0)
    body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8);box.pack_start(body,True,True,0);box=body
    controls=Gtk.Box(spacing=6);box.pack_start(controls,False,False,0)
    start=Gtk.Button(label="Start voice");stop=Gtk.Button(label="Stop · Esc in panel");controls.pack_start(start,True,True,0);controls.pack_start(stop,True,True,0)
    entry=Gtk.Entry();entry.set_placeholder_text("Type a command…");entry.set_max_length(180);entry.set_activates_default(False)
    row=Gtk.Box(spacing=6);box.pack_start(row,False,False,0);row.pack_start(entry,True,True,0)
    send=Gtk.Button(label="Run");row.pack_start(send,False,False,0)
    examples=Gtk.Label(label="Switch to Settings · Open Fonts · Search for display\nMove Settings to the next workspace · Move Settings back\nScroll to bottom · Dictate hello · Undo");examples.set_xalign(0);examples.get_style_context().add_class("subtle");box.pack_start(examples,False,False,0)
    scratchtitle=Gtk.Label(label="Practice document · private, not saved");scratchtitle.set_xalign(0);box.pack_start(scratchtitle,False,False,0)
    scroll=Gtk.ScrolledWindow();scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC);scroll.set_min_content_height(105);box.pack_start(scroll,True,True,0)
    doc=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=7);doc.set_border_width(6);scroll.add(doc)
    for i in range(1,31):
        label=Gtk.Label(label=("TOP · First section" if i==1 else "BOTTOM · Last section" if i==30 else "Section %02d · practice reading"%i));label.set_xalign(0);doc.pack_start(label,False,False,0)
    scratch=Gtk.Entry();scratch.set_placeholder_text("Scratch text (only Piper's own buffer)");scratch.set_editable(False);box.pack_start(scratch,False,False,0)
    check=Gtk.CheckButton(label="Practice checkbox");check.set_sensitive(False);box.pack_start(check,False,False,0)
    state=None;locked=False;history=[];autostart_id=None;pending=None
    remote=False;modelbest=False;selecting=False;job=None;shutdown_failed=False
    # Only the GTK thread reads or changes widgets. One owner at a time
    # resolves the current layout, talks to the peer or touches Niri/AT-SPI.
    # A cancelled owner may finish cleanup only; it cannot release new work.
    def run_job(work,done,model=False,audio=False):
        nonlocal job
        assert job is None
        token=threading.Event()
        job=(token,model,audio)
        origin=(remote,modelbest)
        def finish(result,error):
            nonlocal job,shutdown_failed
            job=None
            if audio:
                clear_caption()
                restore_input()
                indicator.set_text("● MIC OFF")
                ctx=indicator.get_style_context();ctx.remove_class("voice-on");ctx.add_class("voice-off")
                if modelbest:
                    if card.saved is None:card.open()
                    else:done("STOPPED" if token.is_set() else "UNAVAILABLE" if error else result)
                else:status("Stopped. Mic off.")
                return False
            if error and "shutdown not verified" in str(error):
                shutdown_failed=True
                off("Skydive shutdown unverified.")
            elif token.is_set():
                dispatch.owned=None
                if (remote,modelbest)!=origin:dispatch.trip=None
                if modelbest and card.saved is None and not card.busy:card.open()
            elif error:
                status(str(error) if isinstance(error,(Refused,RuntimeError)) else "Request failed. No automatic retry.")
            else:done(result)
            return False
        def worker():
            try:result=work(token)
            except Exception as e:GLib.idle_add(finish,None,e)
            else:GLib.idle_add(finish,result,None)
        # Model cleanup must run on app exit; desktop jobs never own a peer.
        threading.Thread(target=worker,daemon=not (model or audio)).start()
    def scratch_do(op,payload):
        if op in ("top","bottom"):
            adj=scroll.get_vadjustment();want=adj.get_lower() if op=="top" else max(adj.get_lower(),adj.get_upper()-adj.get_page_size())
            adj.set_value(want)
            if abs(adj.get_value()-want)>1:raise RuntimeError("Scroll readback unavailable.")
            return "Verified document "+op+"."
        if op=="type":
            old=scratch.get_text();wanted=(old+" "+payload).strip()
            if len(wanted)>500:raise Refused("Scratch buffer limit. Undo first.")
            history.append(old);scratch.set_text(wanted)
            if scratch.get_text()!=wanted:raise RuntimeError("Scratch readback unavailable.")
            return "Verified scratch dictation."
        if op=="undo":
            if not history:raise Refused("Nothing to undo.")
            wanted=history.pop();scratch.set_text(wanted)
            if scratch.get_text()!=wanted:raise RuntimeError("Undo readback unavailable.")
            return "Verified undo."
        wanted=op=="check";check.set_active(wanted)
        if check.get_active()!=wanted:raise RuntimeError("Checkbox readback unavailable.")
        return "Verified checkbox "+("checked." if wanted else "unchecked.")
    dispatch=Dispatch(n,scratch_do)
    def safe():
        if shutdown_failed or selecting:return False
        # A probe begun just before model startup can see our own process.
        # Its owner also rechecks for a separate controller before spawning.
        owner=job
        if not isolated and not (owner and owner[1]) and not freefall_clear():
            current=job
            if not current or not current[1]:return False
        if threading.current_thread() is threading.main_thread() and not (window.get_mapped() and window.get_visible()):return False
        if isolated:
            # Isolated smoke proves real GTK/Niri layer topology but never permits mic or external target operation.
            layers=n.get("layers")
            return any(l.get("namespace")==NS and l.get("output")==output and l.get("layer")=="Overlay" for l in layers)
        return n.safe(output,False) if remote or modelbest else n.safe(output)
    def status(msg,heading=None):
        if job and job[2] and job[0].is_set():msg="Stopping voice…"
        info.set_text("Mic stop unverified. Close Piper." if locked else "Skydive shutdown unverified. Check Freefall and restart Piper." if shutdown_failed else msg)
        if state or (job and job[2] and not job[0].is_set()):
            show_caption(info.get_text(),heading)
    def restore_input():
        # ON_DEMAND allows a deliberate next click; it never grabs keyboard focus.
        Layer.set_keyboard_mode(window,Layer.KeyboardMode.ON_DEMAND)
        window.queue_draw()
    def handoff(action):
        nonlocal pending
        if pending is not None:
            status("Another command is running. New command skipped.");return
        # gtk-layer-shell applies keyboard mode on the NEXT Wayland frame. A
        # display sync alone does not commit it. Yield to GTK before dispatch.
        deadline=time.monotonic()+.40
        Layer.set_keyboard_mode(window,Layer.KeyboardMode.NONE);window.queue_draw()
        def ready():
            nonlocal pending
            released=False
            try:
                layers=[l for l in n.get("layers") if l.get("namespace")==NS]
                released=len(layers)==1 and layers[0].get("keyboard_interactivity")=="None"
            except Exception:pass
            if not released and time.monotonic()<deadline:return True
            pending=None
            try:
                if released and time.monotonic()<=deadline:action()
                else:status("Piper could not release keyboard focus. Command skipped.")
            finally:restore_input()
            return False
        pending=GLib.timeout_add(25,ready)
    def off(msg):
        nonlocal state,locked,autostart_id,pending
        clear_caption()
        if job:
            job[0].set()
        if modelbest and not (job and job[2]):card.stop()
        if pending is not None:
            GLib.source_remove(pending);pending=None;restore_input()
        if autostart_id is not None:
            GLib.source_remove(autostart_id);autostart_id=None
        r=state;state=None
        if r:
            r["queue"].clear()
            dispatch.owned=None
        ctx=indicator.get_style_context()
        if r:
            p=r["proc"]
            try:p.stdin.close()
            except Exception:pass
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:p.wait(timeout=.7)
            except subprocess.TimeoutExpired:
                locked=True;indicator.set_text("MIC STOP UNVERIFIED");ctx.remove_class("voice-off");ctx.add_class("voice-on")
            p.stdout.close()
        if job and job[2]:
            indicator.set_text("● STOPPING")
        elif not locked:
            indicator.set_text("● MIC OFF");ctx.remove_class("voice-on");ctx.add_class("voice-off")
        start.set_sensitive(not locked and not isolated and not modelbest)
        status(msg)
    def begin(*_):
        if not (state or locked or isolated or job or selecting or modelbest):handoff(start_voice)
    def start_voice():
        nonlocal state
        if state or locked or isolated or modelbest:return
        if not freefall_clear():status("Quit Freefall before starting local voice.");return
        if not safe():status("Voice refused: panel not on active, unlocked output.");return
        env={k:v for k,v in os.environ.items() if k in ("HOME","XDG_RUNTIME_DIR","LANG","PIPEWIRE_REMOTE","PULSE_SERVER")}
        # Retain only local session path variables; no provider credentials.
        env.update(PATH="/usr/bin",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        try:
            p=subprocess.Popen(["/usr/bin/unshare","-cn",str(pathlib.Path.home()/".local/share/swoopr/.venv/bin/python"),"-IB",str(DIR/"speech.py"),"--attended-session"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,env=env,bufsize=0)
            os.set_blocking(p.stdout.fileno(),False);os.set_blocking(p.stdin.fileno(),False)
            now=time.monotonic();state={"proc":p,"start":now,"queue":collections.deque(),"checking":False,"probe_at":now,"out":b"","ready":False,"last_frame":now}
            indicator.set_text("● MIC STARTING");ctx=indicator.get_style_context();ctx.remove_class("voice-off");ctx.add_class("voice-on");start.set_sensitive(False)
            status("Starting continuous voice…");p.stdin.write(b".")
        except Exception:off("Voice unavailable. Mic off.")
    def execute(raw,mode,snapshot=None,voice_owner=None):
        if selecting:return
        if remote and snapshot is None:return
        started=time.monotonic()
        def guard():
            if locked or remote!=(snapshot is not None) or not safe():return False
            if voice_owner is not None and (state is not voice_owner or voice_owner["proc"].poll() is not None):return False
            return mode=="voice" and voice_owner is not None or mode=="text" and time.monotonic()-started<=2.5
        try:
            visible=window.get_mapped() and window.get_visible() and not locked
            c=raw if mode=="voice" else authorize(raw,mode,started,True,visible,visible)
            if c=="stop":off("Stopped. Mic off.");return
            if isolated and c.partition(" ")[0] not in ("top","bottom","type","undo","check","uncheck"):raise Refused("Isolated scratch-only smoke.")
            op=c.partition(" ")[0]
            def perform(token):
                def active():
                    return not token.is_set() and guard() and not token.is_set()
                try:
                    return dispatch.selected(c,active,snapshot,raw) if snapshot else dispatch.do(c,active)
                except Refused:raise
                except Exception:
                    area=("Focus" if op in ("settings","volume") else
                          "Workspace move" if op in ("settings-next","settings-back") else
                          "Settings navigation" if op in ("accessibility","fonts") else "Search")
                    raise Refused(area+" unverified. No automatic retry.") from None
            if op in ("settings","volume","settings-next","settings-back","accessibility","fonts","search","clear"):
                handoff(lambda:run_job(perform,status))
            else:status(dispatch.do(c,guard))
        except Refused as e:
            status(str(e))
        except Exception:
            status("Command check failed. Nothing dispatched.")
    def submit(*_):
        if modelbest:return
        raw=entry.get_text();entry.set_text("")
        if raw and not selecting:
            if stop_phrase(raw):off("Stopped. Mic off.");return
            if job or pending:status("Command running. Try again when it finishes.");return
            clear_caption()
            if remote:ask(raw,"text")
            elif not isolated and not freefall_clear():off("Quit Freefall before running a local command.")
            else:execute(raw,"text")
    def switch(button):
        nonlocal selecting,remote,modelbest
        if selecting or not button.get_active() or isolated:return
        to_sky=button is sky
        to_best=button is best
        if (to_sky,to_best)==(remote,modelbest):return
        selecting=True
        try:
            off("Switching…")
            entry.set_text("");dispatch.owned=None;dispatch.trip=None
            if locked or state or pending is not None or autostart_id is not None:
                raise Refused("Local voice stop unconfirmed. No switch.")
            if to_sky:
                if not window.get_mapped() or not window.get_visible() or not n.safe(output,False):
                    raise Refused("Switch on the active unlocked screen.")
                if not freefall_clear():raise Refused("Quit the separate Freefall controller first.")
                if run([str(DIR/"permit"),"selector","skydive","off","clear","visible"],env={},input="")!="in-panel":
                    raise Refused("Switch unavailable.")
                if not adapter or not adapter.AVAILABLE:
                    raise Refused(adapter.STATUS if adapter else "Skydive adapter unavailable. Local is muted.")
                n.topology()
            remote=to_sky;modelbest=to_best
            msg="Skydive · Not connected. Mic off." if remote else "Local ready · mic off."
        except Refused as e:msg=str(e)
        except Exception:msg="Switch unavailable. Mic off."
        finally:
            (best if modelbest else sky if remote else local).set_active(True)
            note.set_visible(remote)
            body.set_visible(not modelbest)
            start.set_sensitive(not locked and not isolated and not modelbest)
            card.box.hide()
            for widget in (examples,scratchtitle,scroll,scratch,check):widget.set_visible(not remote)
            send.set_label("Send to Skydive" if remote else "Run")
            entry.set_max_length(120 if remote else 180)
            entry.set_placeholder_text("Ask Skydive…" if remote else "Type a command…")
            start.set_label("Voice to Skydive" if remote else "Start voice")
            status(msg);selecting=False
            if modelbest:card.open()
    def model_focus(op,target,token):
        def guard():
            return modelbest and not token.is_set() and safe() and n.target(op)==target and not token.is_set()
        try:
            result=dispatch.do(op,guard)
            # The panel stays pinned to its own display. Verify the target on
            # the actual focused output, including cross-display switches.
            out=n.get("focused-output")["name"]
            if ([d["id"] for d in n.get("workspaces") if d["is_focused"] and d["output"]==out]!=[target[3]]
                    or not guard() or n.focused_id()!=target):
                raise Refused("Focus unverified.")
            return result
        except Refused:raise
        except Exception:raise Refused("Focus unverified. No automatic retry.") from None
    def model_voice(token):
        serial=threading.Lock()
        def current():
            return modelbest and job and job[0] is token and not token.is_set()
        def update(msg,listening=False,heading=None):
            if current():
                if listening:
                    Layer.set_keyboard_mode(window,Layer.KeyboardMode.NONE);window.queue_draw()
                    indicator.set_text("● MIC ON")
                status(msg,heading)
            return False
        def on_state(value):
            if value=="LISTENING":
                GLib.idle_add(update,"Listening · Say “Stop listening” to finish.",True)
        def on_action(op):
            if op not in ("settings","volume"):return False
            with serial:
                if not current():return False
                phrase="Switch to "+("Settings" if op=="settings" else "Volume Control")
                def feedback(message):
                    GLib.idle_add(update,message,False,"Recognized action  ·  "+phrase)
                feedback("Checking focus…")
                try:
                    if authorize(phrase,"text",time.monotonic(),True,True,True)!=op:
                        feedback("Command not verified. Nothing sent.");return False
                    result=model_focus(op,n.target(op),token)
                except Refused as e:
                    feedback(str(e));return False
                except Exception:
                    feedback("Focus unverified. Listening.");return False
                feedback(result+" Listening.")
                return bool(current())
        return mb.perform("voice",None,token,lambda:current() and safe(),on_state,on_action)
    def model_request(op,supplied):
        if not modelbest or isolated or locked or state or selecting or shutdown_failed:return False
        if op=="command":
            if stop_phrase(supplied):off("Stopped. Mic off.");return False
            try:intent=authorize(supplied,"text",time.monotonic(),True,True,True)
            except Refused:intent=None
            if intent not in ("settings","volume"):
                status("Try “Switch to Settings” or “Switch to Volume Control”. Nothing sent.")
                return False
            card.start(intent)
            return True
        if pending or job:
            status("Finishing the previous operation…")
            return False
        if op=="voice":
            indicator.set_text("● CONNECTING")
            ctx=indicator.get_style_context();ctx.remove_class("voice-off");ctx.add_class("voice-on")
            status("Connecting to MiniCPM-o 5.5…")
            run_job(model_voice,card.finish,audio=True)
            return True
        def work(token):
            def active():
                return modelbest and not token.is_set() and safe() and not token.is_set()
            target=None
            if op in ("settings","volume"):
                try:target=n.target(op)
                except Refused:return ("TARGET",op)
                except Exception:return ("TARGET",op)
            return mb.perform(op,supplied,token,active),target
        def done(result):
            code,target=result
            if code=="TARGET":
                card.finish("MISMATCH")
                status("Open exactly one "+("System Settings" if op=="settings" else "Volume Control")+" window. Nothing sent.")
                return
            card.finish(code)
            if op not in ("settings","volume") or code!=op.upper():return
            status("ModelBest selected the command. Checking focus…")
            handoff(lambda:run_job(lambda token:model_focus(op,target,token),status))
        status({"check":"Checking desktop keyring…","forget":"Removing key…",
                "create":"Saving and connecting…","replace":"Testing new key…"}.get(op,"Waiting for ModelBest…"))
        run_job(work,done)
        return True
    mb=load_modelbest()
    card=mb.Card(body.get_parent(),model_request,status)
    button_cancel=Gtk.Button(label="Stop")
    card.box.pack_end(button_cancel,False,False,0);button_cancel.show()
    button_cancel.connect("clicked",lambda *_:off("Stopped. Mic off."))
    window.connect("focus-out-event",card.mask)
    def stop_phrase(raw):
        # Recognize cancellation before any queue, poll, layout or model work.
        body=normalize(raw).removeprefix("piper ")
        return body in ("stop","mute","stop listening","please stop","please stop listening",
                        "stop please","stop, please","stop listening please","stop listening, please")
    def ask(raw,mode):
        r=state
        if not remote or locked or isolated:return
        if mode=="voice" and (not r or not r["ready"]):return
        try:query=raw if mode=="voice" else authorize(raw,"ask-text",time.monotonic(),True,True,True)
        except Refused as e:status(str(e));return
        if query=="stop":off("Stopped. Mic off.");return
        def consult(token):
            def active():
                return not token.is_set() and remote and (mode=="text" or
                        state is r and r["proc"].poll() is None) and not token.is_set()
            if not active() or not freefall_clear() or not safe():
                raise Refused("Skydive unavailable. Nothing sent.")
            topo=n.topology()
            if re.search(r"\b(left|right)(?:most)?\b",query,re.I) and (len(topo)!=2 or topo[0][0]+topo[0][3]>topo[1][0]):
                raise Refused("Left and right displays are not uniquely identifiable.")
            table={out:n.observe(out,dispatch.trip) for x,y,out,w,h in topo}
            first=next(iter(table.values()))
            if first[4][2]!=topo or any(s[3:]!=first[3:] for s in table.values()):raise Refused("Layout changed. Nothing sent.")
            if not any(s[2] for s in table.values()):raise Refused("No unique Settings or Volume Control target.")
            if not safe() or not active():raise Refused("Request no longer current. Nothing sent.")
            session=adapter.start()
            try:
                inactive={key:{op:p[3] for op,(p,pair) in s[2].items() if not pair and p[3]!=s[1]} for key,s in table.items()}
                if not active():raise Refused("Request no longer current. Nothing sent.")
                started=time.monotonic()
                session.request(query,None,None,{key:list(s[2]) for key,s in table.items()},first[3],inactive)
                while not token.wait(.05):
                    if not active() or not safe() or not active() or time.monotonic()-started>30:
                        raise Refused("Skydive request expired or panel changed. No desktop action.")
                    reply=session.poll()
                    if reply is not None:break
                else:return
                if reply=="stop":raise Refused("Skydive chose no action.")
                snapshot=table.get(session.output)
                if not snapshot or reply not in snapshot[2]:
                    raise Refused("Skydive returned an unavailable action or monitor. Nothing changed.")
                p,pair=snapshot[2][reply]
                if session.workspace!=(snapshot[1] if pair else p[3]):
                    raise Refused("Skydive chose a different workspace. Nothing changed.")
                return reply,snapshot
            finally:session.close()
        def done(result):
            if mode=="voice" and (state is not r or r["proc"].poll() is not None):
                off("Voice process ended. Mic off.");return
            reply,snapshot=result
            execute(reply,"text",snapshot=snapshot,voice_owner=r if mode=="voice" else None)
        status("Waiting for Skydive… Stop cancels.")
        run_job(consult,done,True)
    def health(r):
        # A slow local compositor probe must not block Stop or a voice frame.
        # Deliver the existing heartbeat only after an attended-screen check.
        if r["checking"] or time.monotonic()<r["probe_at"]:return
        r["checking"]=True;r["probe_at"]=time.monotonic()+.35
        def checked(live):
            if state is r:
                r["checking"]=False
                if not live:off("Screen or panel unavailable. Mic off.")
                else:
                    try:r["proc"].stdin.write(b".")
                    except Exception:off("Voice process ended. Mic off.")
            return False
        def probe():
            try:live=safe()
            except Exception:live=False
            GLib.idle_add(checked,live)
        threading.Thread(target=probe,daemon=True).start()
    def tick():
        nonlocal command_heading
        r=state
        if not r:return True
        try:
            p=r["proc"]
            if p.poll() is not None:off("Voice process ended. Mic off.");return True
            if not window.get_mapped() or not window.get_visible():
                off("Panel hidden. Mic off.");return True
            health(r)
            block=p.stdout.read(16384)
            if block==b"":off("Voice stream ended. Mic off.");return True
            r["out"]+=block or b""
            lines=r["out"].split(b"\n");r["out"]=lines.pop()
            if len(r["out"])>4096:raise RuntimeError("Invalid frame.")
            queue=r["queue"];arrived=[]
            for line in lines:
                data=json.loads(line)
                if data==["ready"] and not r["ready"]:
                    r["ready"]=True;indicator.set_text("● MIC ON")
                    status("Listening · “Piper” optional. Say “Stop listening” to finish.");continue
                if not r["ready"] or len(data)!=3 or data[0]!="utterance" or type(data[1]) not in (float,int) or not isinstance(data[2],str) or len(data[2])>180:
                    raise RuntimeError("Invalid voice frame.")
                _,stamp,phrase=data
                if not 0<=time.monotonic()-stamp<=2 or stamp<=r["last_frame"]:
                    status("Old or repeated command skipped. Listening.");continue
                r["last_frame"]=stamp
                heading=heard(phrase)
                if remote:
                    phrase=_SKY_WAKE.sub("",phrase.strip(),count=1)
                    if not phrase:
                        status("Listening · Say “Switch to Settings” or “Switch to Volume Control”.",heading)
                        continue
                    phrase=normalize(phrase,"ask-voice")
                    phrase={"open settings":"switch to settings","open system settings":"switch to settings",
                            "open volume control":"switch to volume control","show settings":"switch to settings",
                            "switch to system settings":"switch to settings"}.get(phrase,phrase)
                if stop_phrase(phrase):off("Stopped. Mic off.");return True
                arrived.append((phrase,heading))
            # Pair each accepted intent with its filtered caption until dispatch.
            # Never queue unrecognized speech or stale desktop/window targets.
            # Stop above takes priority even when in the same read as a command.
            for phrase,heading in arrived:
                try:intent=authorize(phrase,"ask-voice" if remote else "voice",r["start"],r["ready"],True,True)
                except Refused as e:
                    if remote:
                        status("Browser commands aren’t supported in Piper yet. Nothing sent." if
                               re.search(r"\b(?:chrome|chromium|tab|twitter|browser|scroll)\b",phrase,re.I)
                               else "No request sent. Try “Skydive, switch to Settings”." if str(e).startswith("Command not recognized") else str(e),heading)
                    elif _WAKE.match(phrase.strip()):status(str(e),heading)
                    else:show_caption("No command recognized.",heading)
                    continue
                if intent=="stop":off("Stopped. Mic off.");return True
                if len(queue)<16:queue.append((intent,heading))
                else:status("Too many commands at once. New command skipped.",heading)
            if queue and not job and pending is None:
                intent,command_heading=queue.popleft()
                show_caption("Checking command…")
                if remote:ask(intent,"voice")
                else:execute(intent,"voice",voice_owner=r)
        except Exception:off("Voice stopped. Mic off.")
        return True
    def quit_ui(*_):
        off("Closed. Mic off.");Gtk.main_quit()
    def key(_,e):
        if e.keyval==Gdk.KEY_Escape:off("Stopped. Mic off.");return True
        return False
    window.connect("destroy",quit_ui);window.connect("key-press-event",key)
    close.connect("clicked",lambda *_:window.destroy())
    for button in (local,sky,best):button.connect("toggled",switch)
    start.connect("clicked",begin);stop.connect("clicked",lambda *_:off("Stopped. Mic off."))
    entry.connect("activate",submit);send.connect("clicked",submit)
    window.connect("unmap",lambda *_:off("Panel hidden. Mic off."))
    for sig in (signal.SIGINT,signal.SIGTERM):GLib.unix_signal_add(GLib.PRIORITY_HIGH,sig,lambda:quit_ui())
    GLib.timeout_add(75,tick)
    window.show_all();start.set_sensitive(not isolated)
    if open_modelbest:best.set_active(True)
    if auto_voice and not isolated:
        def autostart():
            nonlocal autostart_id
            autostart_id=None;begin();return False
        autostart_id=GLib.timeout_add(500,autostart)
    if isolated:
        def smoke():
            try:
                assert safe()
                for cmd,expected in (("scroll to bottom","Verified document bottom."),("scroll to top","Verified document top."),("dictate hello","Verified scratch dictation."),("undo","Verified undo."),("check the box","Verified checkbox checked."),("uncheck the box","Verified checkbox unchecked.")):
                    entry.set_text(cmd);entry.emit("activate");assert info.get_text()==expected,(cmd,info.get_text())
                assert state is None and not scratch.get_text() and not check.get_active()
                print("PASS isolated real layer and actual entry activation: six scratch actions, mic never started",flush=True)
                window.destroy();return False
            except BaseException:
                import traceback;traceback.print_exc();os._exit(3)
        GLib.timeout_add(1200,smoke)
    Gtk.main()
def main():
    args=sys.argv[1:]
    if args not in (["--run"],["--muted"],["--voice-session"],["--modelbest"],["--isolated-smoke"]) or not os.environ.get("NIRI_SOCKET") or not os.environ.get("WAYLAND_DISPLAY"):raise SystemExit("Explicit Piper launch on Niri required.")
    isolated=args==["--isolated-smoke"]
    if isolated and not os.environ.get("PIPER_ISOLATED_TEST")=="1":raise SystemExit("Isolated test only.")
    try:fd=instance_lock(pathlib.Path(os.environ["XDG_RUNTIME_DIR"])/"piper-unified-01.lock")
    except BlockingIOError:raise SystemExit("Piper is already running.")
    try:launch(isolated,args==["--voice-session"],args==["--modelbest"])
    finally:os.close(fd)
if __name__=="__main__":main()
