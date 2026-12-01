import numpy as np, subprocess, json
SR=48000; DUR=10.0; N=int(SR*DUR)
def load(name, a, b, af=None):
    flt = f'atrim={a}:{b},asetpts=PTS-STARTPTS' + (','+af if af else '')
    raw = subprocess.run(['ffmpeg','-loglevel','error','-i',f'wav/{name}.wav','-af',flt,'-f','f32le','-ac','2','-ar',str(SR),'-'],capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1,2).copy()
def fade(x, fi=0.01, fo=0.15):
    n=len(x); a=min(int(fi*SR),n//2); b=min(int(fo*SR),n//2)
    if a>0: x[:a]*=np.linspace(0,1,a)[:,None]
    if b>0: x[-b:]*=np.linspace(1,0,b)[:,None]
    return x
def db(v): return 10**(v/20)
def pan(x, p):  # p -1..1
    l=np.cos((p+1)*np.pi/4); r=np.sin((p+1)*np.pi/4); return x*np.array([l,r])*1.414
def place(track, x, t, g=1.0):
    i=int(round(t*SR)); 
    if i<0: x=x[-i:]; i=0
    j=min(N,i+len(x)); track[i:j]+=x[:j-i]*g
def autom(points, n=N):  # [(t, dB)] -> gain curve
    ts=np.arange(n)/SR; T=[p[0] for p in points]; V=[p[1] for p in points]
    return db(np.interp(ts,T,V))[:,None]
amb=np.zeros((N,2),np.float32); fx=np.zeros((N,2),np.float32)
log=[]
# --- АТМОСФЕРА ---
# шелест ветра в колосьях, весь ролик
w1=fade(load('wind_trees',3.0,13.2,'highpass=f=120'),1.0,0.8)
place(amb, w1[:N]*autom(n=len(w1[:N]),points=[(0,-6),(2,-5),(5,-3),(5.9,-4),(6.05,-16),(6.3,-18),(6.4,-14),(7.0,-6),(7.6,-1),(10,-2)]), 0)
# порывы ветра: источник 1.35 (порыв) -> 2.5 с
w2=fade(load('wind_gusts',0.25,11.25,'highpass=f=90'),0.6,0.8)
place(amb, w2[:N]*autom(n=len(w2[:N]),points=[(0,-12),(2,-8),(4,-7),(5.9,-8),(6.05,-22),(6.4,-22),(7.0,-10),(7.5,-5),(10,-6)]), 0.0, 1.0)
log.append(('gust',2.5))
# дождь: с 3,3 с, сильнее после удара
r1=fade(load('rain_raining',10.0,17.0,'highpass=f=150'),1.6,0.8)
place(amb, r1*autom(n=len(r1),points=[(0,-30),(1.5,-14),(2.7,-8),(2.75,-20),(3.05,-26),(3.7,-12),(6.7,-10)]), 3.3)
r2=fade(load('rain_heavy',20.0,24.0,'highpass=f=150'),1.2,0.6)
place(amb, r2*db(-2), 6.95)
# --- ЭФФЕКТЫ ---
# шаги в пшенице: зёрна из записи шагов по траве
step_src=[2.18,2.78,3.33,3.93,4.48,5.58,6.13,6.68,7.2]
d=[0.225+0.45*k for k in range(14)]
def tof(dd):
    if dd<=5.75: return dd/1.15
    # торможение
    for i in range(2000):
        dt=i*0.0005
        if 5.75+1.15*(dt-dt*dt/1.2)>=dd: return 5.0+dt
    return None
times=[tof(x) for x in d if x<6.05]
times.append(5.58)  # последний приставной шаг
rng=np.random.default_rng(3)
for i,t in enumerate(times):
    s=step_src[i%len(step_src)]; rate=1+rng.uniform(-0.05,0.05)
    g=load('steps_grass',s-0.02,s+0.34,f'asetrate={int(SR*rate)},aresample={SR}')
    g=fade(g,0.004,0.12)
    gain=db(21+rng.uniform(-1.5,1.5)) * (0.75 if t>4.6 else 1.0)   # запись тихая
    p=(-0.25 if i%2 else 0.25)*0.5
    place(fx, pan(g,p), t-0.02, gain)
    # шорох колосьев о сапоги/плащ
    rs=11.6+((i*1.37)%10)
    rr=fade(load('rustle_bush',rs,rs+0.45,'highpass=f=300'),0.02,0.2)
    place(fx, pan(rr,p*0.6), t-0.06, db(-9+rng.uniform(-2,1)))
    log.append(('step',round(t,3)))
# камера проходит сквозь колосья (0,2–1,0 с)
c1=fade(load('rustle_bush',12.7,13.8,'highpass=f=250'),0.05,0.4); place(fx, pan(c1,0.4), 0.15, db(-4)); log.append(('camera_rustle',0.25))
# остановка: плащ шуршит
c2=fade(load('rustle_bush',23.8,24.5,'highpass=f=300'),0.03,0.3); place(fx, c2, 5.45, db(-8)); log.append(('stop_rustle',5.5))
# далёкий гром 4,2 (источник 54,85 пик)
t1=fade(load('thunder_distant',54.55,58.5,'lowpass=f=1800'),0.15,1.2); place(fx, pan(t1,-0.3), 4.2-0.3, db(-3)); log.append(('thunder_far',4.2))
# средний гром 5,4 (источник 28,2)
t2=fade(load('thunder_distant',28.05,28.9,'lowpass=f=3500'),0.05,0.3); place(fx, pan(t2,0.15), 5.4-0.15, db(-1)); log.append(('thunder_mid',5.4))
# УДАР МОЛНИИ 6,30: атака (треск дерева + искра) + тело (раскат) 
STR=6.30
crk=fade(load('wood_snap',1.08,1.5),0.002,0.2); place(fx, pan(crk,0.1), STR, db(6))
zap=fade(load('elec_arcs',32.55,33.0),0.003,0.15); place(fx, zap, STR, db(8))
th=fade(load('thunder_crackle',0.05,0.42),0.003,0.05); place(fx, th, STR, db(6))
# замедление 6,40–7,00: звук ниже и растянут (скорость 0,5)
sl=fade(load('thunder_crackle',0.42,0.72,f'asetrate={SR//2},aresample={SR},lowpass=f=900'),0.02,0.15); place(fx, sl, 6.40, db(9))
# выход из замедления: тело грома и хвост
body=fade(load('thunder_crackle',2.25,6.0),0.01,1.0); place(fx, body, 7.0-0.1, db(5))
log.append(('strike',STR)); log.append(('slowmo_drone',6.40)); log.append(('thunder_boom',7.0))
# раскат 8,3–10
roll=fade(load('thunder_crackle',16.0,17.9,'lowpass=f=5000'),0.2,0.6); place(fx, pan(roll,-0.2), 8.1, db(1)); log.append(('thunder_roll',8.6))
np.save('amb.npy',amb); np.save('fx.npy',fx)
json.dump(log, open('events.json','w'), indent=0)
print(len(log),'events', [l for l in log if l[0]!='step'], 'steps', len([l for l in log if l[0]=='step']))
