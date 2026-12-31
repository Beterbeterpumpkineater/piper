"""Private launcher test: no audio device, model or dependency import."""
import os,sys,types,pathlib,runpy,select,json
home=pathlib.Path.home()
assert home.parent.parent==pathlib.Path('/dev/shm') and home.parent.name.startswith('voice-qa.')
assert pathlib.Path(os.environ["XDG_RUNTIME_DIR"]).resolve()==home.parent
assert sys.argv[2:]==["--attended-session"] and pathlib.Path(sys.argv[1]).name=="speech.py"
def module(name):
    m=types.ModuleType(name);sys.modules[name]=m
    if '.' in name:setattr(sys.modules[name.rsplit('.',1)[0]],name.rsplit('.',1)[1],m)
    return m
module("moonshine_voice").Transcriber=lambda *a,**kw:object()
module("moonshine_voice.moonshine_api").ModelArch=types.SimpleNamespace(SMALL_STREAMING=1)
module('swoopr');module('swoopr.voice');module('swoopr.voice.stt')
class Device:
    def start(self):self.fd=os.open(home/'fixture.fifo',os.O_NONBLOCK|os.O_RDWR)
    def stop(self):os.close(self.fd)
    def chunks(self):
        while True:
            if select.select([self.fd],[],[],.04)[0]:
                for line in os.read(self.fd,4096).splitlines():
                    yield json.loads(line)
            else:yield None
class Listener:
    def __init__(self,*a,on_final,**kw):self.done=on_final
    def process(self,c):
        if c is not None:self.done(c)
module('swoopr.voice.stt.moonshine').MoonshineEngine=lambda:types.SimpleNamespace(close=lambda:None)
module('swoopr.voice.mic').Microphone=Device
module('swoopr.voice.listener').Listener=Listener
module('sounddevice').query_devices=lambda **kw:None
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name="__main__")
