"""GTK3 and Secret Service binding for Piper. No key files, startup requests or saved-key display."""
import importlib.util
import pathlib
import re
import threading
import time
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, Gdk, Gio, GLib

VALID = re.compile(r"[!-~]{8,512}")
PROVIDER = pathlib.Path(__file__).resolve().with_name("provider.py")
FIELDS = {"application":"piper","provider":"modelbest"}
MESSAGES = {
    "STOPPED":"Stopped. Mic off.",
    "CANCELLED":"Stopped. Nothing will be retried.",
    "INVALID":"Check the API key and try again.",
    "REJECTED":"ModelBest did not confirm the request. Try Connect again.",
    "TIMEOUT":"ModelBest timed out. No retry.",
    "UNAVAILABLE":"ModelBest connection unavailable. No retry.",
    "MISMATCH":"ModelBest did not confirm that command. Nothing changed.",
    "LOCKED":"Unlock the desktop keyring, then click Check again.",
    "KEYRING":"Desktop keyring unavailable. Check that Secret Service is running.",
    "MISSING":"Key not found. Paste a key to connect.",
    "CHANGED":"The keyring changed. Click Check again before continuing.",
    "UNSAVED":"Saving is unconfirmed. Check the keyring again.",
    "NOT_REMOVED":"Removal unconfirmed. Check the keyring again.",
    "OFF":"Check the active screen. No request sent.",
    "SAVED":"Connected · API key saved in your desktop keyring.",
    "VERIFIED":"Connected · MiniCPM-o 5.5 verified.",
    "FORGOTTEN":"Key removed from your desktop keyring.",
}

def provider():
    spec=importlib.util.spec_from_file_location("piper_provider",PROVIDER)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def request(key, intent, cancelled):
    try:
        return provider().request(key,intent,cancelled)
    except Exception:
        return "UNAVAILABLE"

class StorageError(Exception):pass

def storage(op, cancelled, value=None):
    """Match only our one schema in the default collection. No secret loaded on search."""
    gi.require_version("Secret","1")
    from gi.repository import Secret
    schema=Secret.Schema.new("org.ironlane.Piper.ModelBest",Secret.SchemaFlags.NONE,
        {k:Secret.SchemaAttributeType.STRING for k in FIELDS})
    stop=Gio.Cancellable()
    end=time.monotonic()+8
    done=threading.Event()
    def watch():
        while not done.wait(.1):
            if cancelled.is_set() or time.monotonic()>=end:
                stop.cancel()
                return
    if cancelled.is_set():raise StorageError("CANCELLED")
    threading.Thread(target=watch,daemon=True).start()
    try:
        service=Secret.Service.get_sync(Secret.ServiceFlags.OPEN_SESSION,stop)
        collection=Secret.Collection.for_alias_sync(service,Secret.COLLECTION_DEFAULT,Secret.CollectionFlags.NONE,stop)
        if not collection:raise StorageError("KEYRING")
        if collection.get_locked():raise StorageError("LOCKED")
        def find():
            matches=collection.search_sync(schema,FIELDS,Secret.SearchFlags.ALL,stop)
            if len(matches)>1:raise StorageError("CHANGED")
            if not matches:return None
            if matches[0].get_locked():raise StorageError("LOCKED")
            return matches[0]
        item=find()
        if cancelled.is_set():raise StorageError("CANCELLED")
        if op=="check":return item is not None
        if op=="load":
            if not item:raise StorageError("MISSING")
            if not item.load_secret_sync(stop):raise StorageError("KEYRING")
            return item.get_secret().get_text()
        if op=="forget":
            if item and not item.delete_sync(stop):raise StorageError("NOT_REMOVED")
            if find() is not None:raise StorageError("NOT_REMOVED")
            return
        if op not in ("create","replace") or (item is not None)!=(op=="replace"):
            raise StorageError("CHANGED")
        payload=Secret.Value.new(value,-1,"text/plain")
        if item:
            if not item.set_secret_sync(payload,stop):raise StorageError("UNSAVED")
        elif not Secret.Item.create_sync(collection,schema,FIELDS,"Piper · ModelBest API key",
                                         payload,Secret.ItemCreateFlags.NONE,stop):
            raise StorageError("UNSAVED")
        if find() is None:raise StorageError("UNSAVED")
    finally:
        done.set()

def perform(op, supplied, cancelled, active, on_state=None, on_action=None):
    failure="KEYRING"
    try:
        if op=="check":return "PRESENT" if storage("check",cancelled) else "EMPTY"
        if op=="forget":
            failure="NOT_REMOVED"
            storage(op,cancelled)
            return "FORGOTTEN"
        storing=op in ("create","replace")
        if storing:
            if storage("check",cancelled)!=(op=="replace"):return "CHANGED"
            key=supplied
        else:key=storage("load",cancelled)
        if not key or not VALID.fullmatch(key):return "INVALID"
        if op=="create":
            failure="UNSAVED"
            storage(op,cancelled,key)
        def outcome(code):
            return ("STORED",code) if op=="create" else code
        if cancelled.is_set() or not active() or cancelled.is_set():return outcome("OFF")
        if op=="voice":
            failure="UNAVAILABLE"
            return provider().voice(key,cancelled,on_state,on_action)
        intent="verify" if storing else op
        try:code=request(key,intent,cancelled)
        except Exception:code="UNAVAILABLE"
        if cancelled.is_set():return "CANCELLED"
        expected={"verify":"VERIFIED","settings":"SETTINGS","volume":"VOLUME"}[intent]
        if code!=expected:
            return outcome(code if code in ("CANCELLED","INVALID","UNAVAILABLE","REJECTED","TIMEOUT") else "MISMATCH")
        if not storing:return code
        if op=="create":return "SAVED"
        failure="UNSAVED"
        storage(op,cancelled,key)
        return "SAVED"
    except StorageError as e:return e.args[0]
    except Exception:return failure

class Card:
    def __init__(self,parent,run,status):
        self.run=run
        self.status=status
        self.saved=None
        self.busy=False
        self.edit=False
        self.pasting=None
        self.block_until=0
        self.box=box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
        parent.pack_start(box,False,False,0)
        def label(text):
            w=Gtk.Label(label=text,xalign=0)
            w.set_line_wrap(True)
            w.set_max_width_chars(42)
            box.pack_start(w,False,False,0)
            return w
        def row():
            w=Gtk.Box(spacing=6)
            box.pack_start(w,False,False,0)
            return w
        def button(parent,text,fn,expand=True):
            w=Gtk.Button(label=text)
            parent.pack_start(w,expand,expand,0)
            w.connect("clicked",fn)
            return w
        label("MiniCPM-o 5.5").get_style_context().add_class("title")
        self.key_state=label("API key")
        self.input=row()
        self.key=k=Gtk.Entry()
        k.set_name("ModelBestKey")
        k.get_accessible().set_name("ModelBest API key")
        k.set_visibility(False)
        k.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        k.set_input_hints(Gtk.InputHints.NO_SPELLCHECK|Gtk.InputHints.NO_EMOJI)
        k.set_placeholder_text("Paste API key  ·  Ctrl+V")
        k.set_width_chars(13)
        k.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY,"view-reveal-symbolic")
        k.set_icon_tooltip_text(Gtk.EntryIconPosition.SECONDARY,"Show or hide this new key")
        k.connect("icon-press",self.reveal)
        k.connect("changed",self.changed)
        k.connect("paste-clipboard",self.paste)
        k.connect("activate",self.submit)
        k.drag_dest_unset()
        self.input.pack_start(k,True,True,0)
        self.paste_button=button(self.input,"Paste",self.paste,False)
        self.revealed=Gtk.Label(xalign=0,selectable=False)
        self.preview=Gtk.ScrolledWindow()
        self.preview.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.NEVER)
        self.preview.set_min_content_height(38)
        self.preview.add(self.revealed)
        box.pack_start(self.preview,False,False,0)
        self.notice=label("Your key stays in the desktop keyring. Connect runs one test with ModelBest. Requests may use credits.")
        self.actions=row()
        self.save=button(self.actions,"Save & connect",self.submit)
        self.save.get_style_context().add_class("primary")
        self.replace=button(self.actions,"Replace",self.edit_key)
        self.forget=button(self.actions,"Forget",lambda *_:self.start("forget"))
        self.cancel=button(self.actions,"Cancel",self.discard)
        self.check=button(self.actions,"Check again",lambda *_:self.start("check"))
        self.voice_notice=label("Microphone audio goes to ModelBest while on. Uses credits.")
        self.voice=button(box,"Start voice",lambda *_:self.start("voice"),False)
        self.voice.get_style_context().add_class("primary")
        self.hint=label("Say or type “Switch to Settings” or “Switch to Volume Control”. Say “Stop listening” to finish.")
        self.commands=row()
        self.command=Gtk.Entry()
        self.command.set_name("ModelBestCommand")
        self.command.set_placeholder_text("Switch to Settings")
        self.command.set_max_length(120)
        self.command.connect("activate",self.send)
        self.commands.pack_start(self.command,True,True,0)
        button(self.commands,"Send",self.send,False)
        box.show_all()
        box.hide()
        box.set_no_show_all(True)
        self.refresh()

    def refresh(self):
        typing=self.saved is not None and (not self.saved or self.edit)
        ready=self.saved and not self.edit
        self.key_state.set_text("API key · "+("Checking…" if self.busy else "Keyring unavailable") if self.saved is None
            else "API key · Replace saved key" if self.edit else "API key · Saved" if ready else "API key")
        self.input.set_visible(typing)
        self.save.set_visible(self.saved is not None)
        self.save.set_label("Connect" if ready else "Save & connect")
        self.save.set_sensitive(bool(ready or VALID.fullmatch(self.key.get_text().strip())))
        self.actions.set_sensitive(not self.busy and self.pasting is None)
        self.input.set_sensitive(not self.busy and self.pasting is None)
        self.check.set_visible(self.saved is None)
        self.replace.set_visible(bool(ready))
        self.forget.set_visible(bool(ready))
        self.cancel.set_visible(self.edit)
        self.commands.set_visible(bool(ready))
        self.commands.set_sensitive(not self.busy)
        self.voice_notice.set_visible(bool(ready))
        self.voice.set_visible(bool(ready))
        self.voice.set_sensitive(not self.busy)
        self.hint.set_visible(bool(ready))
        self.notice.set_visible(self.saved is not None)

    def mask(self,*_):
        self.preview.hide()
        self.revealed.set_text("")
        self.key.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY,"view-reveal-symbolic")
        return False

    def reveal(self,*_):
        if self.preview.get_visible() or not self.input.get_visible() or self.busy:
            self.mask()
            return
        text=self.key.get_text().strip()
        if text and len(text)<=512:
            # The password widget is never unmasked, so selection cannot export a visible key.
            self.revealed.set_text(text)
            self.preview.show()
            self.key.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY,"view-conceal-symbolic")

    def clear(self):
        self.pasting=None
        self.mask()
        self.key.set_buffer(Gtk.EntryBuffer.new(None,0))
        self.command.set_text("")

    def changed(self,*_):
        self.mask()
        self.refresh()
        if not self.busy and self.key.get_text():
            self.status("Ready to connect." if self.save.get_sensitive() else "Use 8–512 printable characters without spaces.")

    def paste(self,source):
        if source is self.key:source.stop_emission_by_name("paste-clipboard")
        if self.busy or self.pasting or not self.box.get_visible() or not self.input.get_visible():return
        self.mask()
        self.pasting=token=object()
        self.refresh()
        def pasted(_,text,*args):
            if token is not self.pasting:return
            self.pasting=None
            self.refresh()
            text=(text or "").strip()
            if text and len(text)<=512:
                self.key.set_text(text)
                self.key.set_position(-1)
            else:
                self.clear()
                self.status("No key text to paste." if not text else "Key is too long.")
            self.key.grab_focus()
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).request_text(pasted,None)

    def edit_key(self,*_):
        self.edit=True
        self.clear()
        self.refresh()
        self.status("The current key stays saved until the new one connects.")
        self.key.grab_focus()

    def discard(self,*_):
        self.edit=False
        self.clear()
        self.refresh()
        self.status("Saved key unchanged.")

    def open(self):
        self.saved=None
        self.edit=False
        self.clear()
        self.box.show()
        self.start("check")

    def stop(self):
        self.clear()
        self.edit=False
        if self.busy:self.saved=None
        self.busy=False
        self.refresh()

    def start(self,op,supplied=None):
        if self.busy or self.pasting or not self.box.get_visible():return
        if op=="voice" and (not self.saved or self.edit):return
        if op not in ("check","forget","voice") and time.monotonic()<self.block_until:return
        if op not in ("check","forget"):self.block_until=time.monotonic()+.55
        self.busy=True
        self.mask()
        self.command.set_text("")
        self.refresh()
        if not self.run(op,supplied):
            self.busy=False
            self.refresh()

    def submit(self,*_):
        if self.saved and not self.edit:self.start("verify")
        elif self.saved is not None and self.save.get_sensitive():
            self.start("replace" if self.edit else "create",self.key.get_text().strip())

    def send(self,*_):
        if self.saved and not self.edit and not self.busy:self.run("command",self.command.get_text())

    def finish(self,code):
        self.busy=False
        prefix=""
        if isinstance(code,tuple) and code[0]=="STORED":
            self.saved=True
            code=code[1]
            prefix="Key saved. "
        if self.edit and code!="SAVED":prefix="Previous key kept. "
        if code in ("KEYRING","LOCKED","UNSAVED","CHANGED","NOT_REMOVED"):self.saved=None
        elif code in ("PRESENT","SAVED","VERIFIED"):self.saved=True
        elif code in ("EMPTY","MISSING","FORGOTTEN"):self.saved=False
        if self.saved is not True or code=="SAVED":self.edit=False
        if self.saved is True and not self.edit:self.clear()
        self.refresh()
        if code=="PRESENT":self.status("Saved key ready. No request sent.")
        elif code=="EMPTY":self.status("Paste a ModelBest API key to get started.")
        else:self.status(prefix+MESSAGES.get(code,"Request failed. No retry."))
        if self.input.get_visible():self.key.grab_focus()
        elif self.commands.get_visible():self.command.grab_focus()
