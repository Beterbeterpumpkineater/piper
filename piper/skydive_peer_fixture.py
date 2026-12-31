"""Offline CLI transcript fixture. Never imports or invokes an actual model."""
import json,sys,time
mode=sys.argv[1]
if mode=='child':
    import subprocess
    # Like the actual RTC worker: separate process group, same session.
    child=subprocess.Popen(['/usr/bin/python3','-IB','-c','import time;time.sleep(8)'],
                           stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,process_group=0)
print('[READY] Enter an instruction, /allow or /deny for confirmations, /overlay off or /overlay on to hide or show overlay ink, /clear to erase drawings, or /quit to disconnect.',flush=True)
data=json.loads(sys.stdin.readline())
p=data['request'].lower()
action={'switch to settings':'open settings','show system preferences':'open settings',
        'focus the audio mixer':'open volume control','switch to volume control':'open volume control',
        'bring the audio mixer on the right into focus':'open volume control',
        'focus the mixer on the right':'open volume control',
        'send system preferences down one desktop':'move settings to the next workspace',
        'move settings to the next workspace':'move settings to the next workspace',
        'move settings back':'move settings back','restore system preferences':'move settings back'}.get(p,'stop')
out=next(iter(data['choices']))
if 'right' in p: out=data['layout'][-1].split(':')[0]
elif 'left' in p: out=data['layout'][0].split(':')[0]
else: out=next((o for o,actions in data['choices'].items() if action in actions),out)
if mode=='wrongside':out=data['layout'][0].split(':')[0]
ws=next(e.split(':')[1] for e in data['layout'] if e.split(':')[0]==out)
ws=data.get('inactive',{}).get(out,{}).get(action,ws)
token=data['token']
if mode in ('slow','child'): time.sleep(1.2)
if mode=='delay': time.sleep(2.7)
if mode=='wrong': action='move settings to the next workspace'
if mode=='stale': token='old'
if mode=='wrongws': ws='000'
if mode=='wrongdisplay': out='wrong'
line=f'[SKYDIVE TEXT] PIPER {token} {out} {ws} {action}'
if mode=='spoof': line='[OTHER] '+line
if mode=='duplicate': line=line+'\n'+line
if mode=='natural': line='[SKYDIVE TEXT] Sure!'
if mode=='disconnect': line='[DISCONNECTED] session ended'
print(line,flush=True)
sys.stdin.readline()
