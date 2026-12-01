import numpy as np, subprocess, re, wave
SR=48000
amb=np.load('amb.npy'); fx=np.load('fx.npy')
def wr(p,x):
    x=np.clip(x,-1,1); d=(x*32767).astype('<i2')
    with wave.open(p,'wb') as w: w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(d.tobytes())
def lufs(x):
    wr('_t.wav',x); o=subprocess.run(['ffmpeg','-hide_banner','-i','_t.wav','-af','ebur128=peak=true','-f','null','-'],capture_output=True,text=True).stderr
    I=float(re.findall(r'I:\s+(-?[\d.]+) LUFS',o)[-1]); P=float(re.findall(r'Peak:\s+(-?[\d.]+) dBFS',o)[-1]); return I,P
mix=amb+fx; I,P=lufs(mix); print('before',I,P)
g=10**((-13.3-I)/20); amb*=g; fx*=g; mix=amb+fx
# мягкий ограничитель пиков на −1 dBFS (общий коэффициент применяется и к дорожкам)
lim=10**(-2.3/20); peak=np.abs(mix).max(axis=1)
gr=np.minimum(1, lim/np.maximum(peak,1e-9))
# сглаживание: мгновенная атака, отпускание 80 мс
k=int(0.08*SR); out=np.empty_like(gr); cur=1.0; a=1/k
for i in range(len(gr)):
    cur = gr[i] if gr[i]<cur else min(gr[i], cur+a)
    out[i]=cur
# предвидение 2 мс
la=int(0.002*SR); out=np.minimum(out, np.concatenate([out[la:], np.ones(la)]))
amb*=out[:,None]; fx*=out[:,None]; mix=amb+fx
print('after',lufs(mix))
import os; os.makedirs('panel',exist_ok=True)
wr('panel/ambience.wav',amb); wr('panel/effects.wav',fx); wr('mix.wav',mix)
