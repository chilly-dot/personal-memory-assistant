"""Create quiet, deterministic click accents; no model or external sound library."""
import argparse, json, math, random, struct, wave
from pathlib import Path

parser=argparse.ArgumentParser()
parser.add_argument('timeline',type=Path)
parser.add_argument('output',type=Path)
args=parser.parse_args()
timeline=json.loads(args.timeline.read_text(encoding='utf-8'))
scene_for={'chat':'chat','resume':'resume-enter','edit':'resume-edit','figure':'ppt-materials','outline':'ppt-flow','todo':'todos'}
starts={s['key']:s['start'] for s in timeline['scenes']}
rate=48000
pcm=[0.0]*(60*rate)
rng=random.Random(6149)
for key,offset in timeline['cues'].items():
    start=round((starts[scene_for[key]]+offset)*rate)
    for i in range(round(.045*rate)):
        t=i/rate
        attack=min(1,t/.0015)
        v=attack*(.105*math.sin(2*math.pi*1800*t)*math.exp(-t*170)+.06*(rng.random()*2-1)*math.exp(-t*240))
        if start+i<len(pcm):pcm[start+i]+=v
args.output.parent.mkdir(parents=True,exist_ok=True)
with wave.open(str(args.output),'wb') as output:
    output.setnchannels(1);output.setsampwidth(2);output.setframerate(rate)
    output.writeframes(b''.join(struct.pack('<h',round(max(-1,min(1,x))*32767)) for x in pcm))
print(json.dumps({'clicks':len(timeline['cues']),'duration':60,'peak':round(max(abs(x) for x in pcm),4)}))
