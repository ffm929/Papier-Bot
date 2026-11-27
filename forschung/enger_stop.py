# Engerer Stop / besseres CRV: Stop an der Volumen-Signalkerze ("wo die Großen eingestiegen sind") – 27.11.2026
import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('/home/claude/scripts/gold_ausstieg.py').read().split('D=vorbereiten(')[0])
g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
GC=g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True)
DS=[('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022),('GC',GC,2019)]
ZEIT,COST=24,0.20

def trade(P,i,einstieg,stopart,ziel,warte=6):
    s=P['sig'][i]; a=P['atr'][i]; o,h,l,t=P['o'],P['h'],P['l'],P['t']; n=len(o)
    sh,sl_=h[i],l[i]   # Signalkerze (Volumenkerze)
    # Stop
    if stopart[0]=='atr': stop_rel=stopart[1]*a; stop_px=None
    else: stop_px=(sl_-0.1*a) if s==1 else (sh+0.1*a)        # hinter die Signalkerze
    # Einstieg
    if einstieg=='markt': e=o[i+1]; j0=i+1
    else:
        lim=(sh+sl_)/2 if einstieg=='mitte' else e  # 50 % der Signalkerze
        e=None
        for j in range(i+1,min(n,i+1+warte)):
            if (s==1 and l[j]<lim) or (s==-1 and h[j]>lim): e=lim; j0=j; break
        if e is None: return None
    stop=stop_px if stop_px is not None else e-s*stop_rel
    r1=(e-stop)*s
    if r1<=0.05*a: return None
    tp=e+s*(ziel[1]*a if ziel[0]=='atr' else ziel[1]*r1)
    part=False; pt=e+s*2.5*a; t0=t[j0]; teil=(ziel[0]=='atr')   # Teilverkauf nur bei ATR-Ziel wie v1.06
    for j in range(j0,n):
        if j>j0 and (t[j]-t0)/np.timedelta64(1,'h')>=ZEIT:
            rest=(o[j]-e)*s/r1; res=(2.5*a/r1/3+2/3*rest) if part else rest; return j,res-COST/r1,r1/a
        if (s==1 and l[j]<=stop) or (s==-1 and h[j]>=stop):
            rest=(stop-e)*s/r1; res=(2.5*a/r1/3+2/3*rest) if part else rest; return j,res-COST/r1,r1/a
        if j==j0 and einstieg!='markt': continue
        if teil and not part and ((s==1 and h[j]>=pt) or (s==-1 and l[j]<=pt)): part=True; stop=e
        if (s==1 and h[j]>=tp) or (s==-1 and l[j]<=tp):
            res=(2.5*a/r1/3+2/3*(tp-e)*s/r1) if part else (tp-e)*s/r1; return j,res-COST/r1,r1/a
    return None

def lauf(P,*args):
    sig=P['sig']; n=len(sig); frei=0; out=[]
    for i in range(220,n-1):
        if not sig[i] or i<frei: continue
        r=trade(P,i,*args)
        if r is None: continue
        j,R,risk=r; frei=j+1; out.append((P['jahr'][i],R,risk))
    return pd.DataFrame(out,columns=['jahr','R','risk'])

def kenn(T,split):
    res=[]
    for sel in (T.jahr<=split,T.jahr>split):
        R=T[sel].R.values; cum=np.cumsum(R); dd=(cum-np.maximum.accumulate(cum)).min()
        ser=max(len(x) for x in ''.join('L' if r<0 else 'W' for r in R).split('W'))
        res.append(f"{len(R):4d} Tr {100*(R>0).mean():3.0f}% Σ {R.sum():+5.0f} t {R.mean()/R.std()*np.sqrt(len(R)):+.2f} DD {dd:5.0f} Serie {ser:2d}")
    return f"Stop Ø {T.risk.mean():.2f} ATR | "+' | '.join(res)

V=[('v1.06: Markt, Stop 1,5 ATR, Ziel 4 ATR + Teil','markt',('atr',1.5),('atr',4)),
   ('Markt, Stop 1,0 ATR, Ziel 4 ATR + Teil','markt',('atr',1.0),('atr',4)),
   ('Markt, Stop 0,75 ATR, Ziel 4 ATR + Teil','markt',('atr',0.75),('atr',4)),
   ('Markt, Stop 0,5 ATR, Ziel 4 ATR + Teil','markt',('atr',0.5),('atr',4)),
   ('Markt, Stop hinter Signalkerze, Ziel 4 ATR + Teil','markt',('kerze',),('atr',4)),
   ('Markt, Stop hinter Signalkerze, Ziel 3R','markt',('kerze',),('rr',3)),
   ('Limit 50% Signalkerze, Stop hinter Kerze, Ziel 4 ATR + Teil','mitte',('kerze',),('atr',4)),
   ('Limit 50% Signalkerze, Stop hinter Kerze, Ziel 3R','mitte',('kerze',),('rr',3)),
   ('Limit 50% Signalkerze, Stop hinter Kerze, Ziel 5R','mitte',('kerze',),('rr',5)),
   ('Limit 50% Signalkerze, Stop 1,0 ATR, Ziel 4 ATR + Teil','mitte',('atr',1.0),('atr',4))]
for name,d,split in DS:
    P=vorbereiten(d); print(f'\n===== {name} (A bis {split} | B danach) =====')
    for lab,*args in V: print(f' {lab:58s}',kenn(lauf(P,*args),split))
