"""Validate supplied music against the existing beat grid; no audio copied to source."""
import json, subprocess
from pathlib import Path
import numpy as np
from scipy.signal import stft, find_peaks
import imageio_ffmpeg

root=Path(__file__).resolve().parent
audio=root.parent/'3-strikes.mp3'
reference=json.loads((root.parent/'beats-60.json').read_text(encoding='utf-8'))
ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
pcm=subprocess.run([ffmpeg,'-v','error','-i',str(audio),'-ac','1','-ar','22050','-f','f32le','pipe:1'],capture_output=True,check=True).stdout
samples=np.frombuffer(pcm,dtype='<f4')
fs=22050;hop=256
f,t,z=stft(samples,fs=fs,nperseg=1024,noverlap=1024-hop)
power=np.abs(z)
flux=np.maximum(np.diff(power,axis=1,prepend=power[:,:1]),0)
onset=flux[(f>=40)&(f<=5000)].sum(axis=0)
bass=flux[(f>=40)&(f<=240)].sum(axis=0)
start=reference['window_start'];duration=60
assert len(samples)/fs>=start+duration
mask=(t>=start)&(t<start+duration)
score=bass[mask]+.15*onset[mask]
score/=max(float(np.max(score)),1e-9)
times=t[mask]-start
peaks,_=find_peaks(score,distance=int(.18*fs/hop),prominence=.09)
onsets=times[peaks]
beat=np.array(reference['beats']);nearest=[float(np.min(np.abs(onsets-b))) for b in beat if len(onsets)]
report={'audio':audio.name,'music_start':start,'duration':duration,'sample_rate':fs,'bpm':reference['bpm'],'beat_period':reference['beat_period'],'beats':reference['beats'],'bass_onsets':np.round(onsets,3).tolist(),'median_nearest_onset_seconds':round(float(np.median(nearest)),4),'fraction_beats_with_transient_within_90ms':round(float(np.mean(np.array(nearest)<.09)),3),'source_duration':round(len(samples)/fs,3)}
(root/'music.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k not in ('beats','bass_onsets')},ensure_ascii=False))
