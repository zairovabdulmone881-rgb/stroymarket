import numpy as np, wave, sys
def load(p):
    import subprocess
    raw = subprocess.run(['ffmpeg','-loglevel','error','-i',p,'-f','f32le','-ac','1','-ar','48000','-'],capture_output=True).stdout
    return np.frombuffer(raw, np.float32)
for p in sys.argv[1:]:
    x = load(p); sr=48000; hop=2400  # 50ms
    n=len(x)//hop; e=np.array([np.sqrt(np.mean(x[i*hop:(i+1)*hop]**2)+1e-12) for i in range(n)]); db=20*np.log10(e)
    med=np.median(db)
    # onsets: jumps > 8 dB over previous 0.3 s min
    ons=[]
    for i in range(6,n):
        if db[i]-db[i-6:i].min()>9 and db[i]>med+6 and (not ons or i-ons[-1][0]>10): ons.append((i,db[i]))
    print(p, 'dur %.1f'%(len(x)/sr), 'median %.1f peak %.1f'%(med, db.max()))
    top=sorted(ons,key=lambda o:-o[1])[:8]
    print('  onsets:', ', '.join('%.2fs(%.0f)'%(i*hop/sr,d) for i,d in sorted(top)))
