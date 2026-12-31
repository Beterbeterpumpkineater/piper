"""Attended microphone only; private bounded transcript pipe, fixed installed model."""
import ctypes, fcntl, json, os, pathlib, signal, sys, time, threading, select
DIR=pathlib.Path(__file__).resolve().parent
def lock(path):
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BaseException:os.close(fd);raise
    return fd
def main():
    if sys.argv[1:]!=["--attended-session"] or not os.environ.get("XDG_RUNTIME_DIR"):return 2
    # Parent death and no heartbeat kill capture even if the panel stalls. No fallback backend.
    parent=os.getppid()
    if parent<=1 or ctypes.CDLL(None).prctl(1,signal.SIGKILL,0,0,0)!=0 or os.getppid()!=parent:return 2
    def watch():
        while True:
            ready,_,_=select.select([sys.stdin.fileno()],[],[],2.5)
            if not ready or not os.read(sys.stdin.fileno(),256):os._exit(0)
    threading.Thread(target=watch,daemon=True).start()
    fd=lock(pathlib.Path(os.environ["XDG_RUNTIME_DIR"])/"piper-attended-native-02.mic.lock")
    from moonshine_voice import Transcriber
    from moonshine_voice.moonshine_api import ModelArch
    from swoopr.voice.stt.moonshine import MoonshineEngine
    from swoopr.voice.listener import Listener
    from swoopr.voice import mic as mic_module
    from swoopr.voice.mic import Microphone
    mic_module.pipewire_command=lambda:None # No subprocess fallback can survive parent death.
    import sounddevice as sd
    model=pathlib.Path.home()/".local/share/swoopr/models/moonshine/download.moonshine.ai/model/small-streaming-en/quantized_26_11_02"
    engine=MoonshineEngine()
    engine._tr=Transcriber(str(model),ModelArch.SMALL_STREAMING,update_interval=.3,options={"vad_threshold":"0.5"})
    def final(phrase):
        if isinstance(phrase,str) and len(phrase)<=180:
            print(json.dumps(["utterance",time.monotonic(),phrase],ensure_ascii=True),flush=True)
    listener=Listener(engine,on_final=final,min_speech_ms=400,min_silence_ms=400)
    mic=Microphone()
    try:
        sd.query_devices(kind="input")
        mic.start()
        print('["ready"]',flush=True)
        for chunk in mic.chunks():listener.process(chunk)
    finally:
        mic.stop();engine.close();os.close(fd)
    return 0
if __name__=="__main__":sys.exit(main())
