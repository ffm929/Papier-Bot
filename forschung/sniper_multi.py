# Sniper-Einstieg (Limit nach dem Signal) und mehrere Positionen – Gold-Bot v1.06, 27.11.2026
import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('/home/claude/scripts/gold_ausstieg.py').read().split('D=vorbereiten(')[0])   # gf, vorbereiten, kz
g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
GC=g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True)
DS=[('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022),('GC',GC,2019)]
SL,TP,ZEIT,F,K,COST=1.5,4.0,24,1/3,2.5,0.20

def trade(P,i,x=0.0,warte=1,modus='fest'):
    """Signal bei Kerze i. x=0: Markt zur Eröffnung i+1. x>0: Limit x*ATR besser als Eröffnung i+1, gültig 'warte' Kerzen.
    modus 'fest': Stop/Ziel bleiben an den Preisen des Sofort-Einstiegs (kleineres Risiko je Trade -> R größer).
    modus 'mit': Stop/Ziel wandern mit dem Einstieg (gleicher Abstand)."""
    s=P['sig'][i]; a=P['atr'][i]; o,h,l,t=P['o'],P['h'],P['l'],P['t']; n=len(o)
    e0=o[i+1]; stop0=e0-s*SL*a; tp0=e0+s*TP*a
    if x==0: e=e0; j0=i+1
    else:
        lim=e0-s*x*a; e=None
        for j in range(i+1,min(n,i+1+warte)):
            if (s==1 and l[j]<lim) or (s==-1 and h[j]>lim): e=lim; j0=j; break
            if (s==1 and h[j]>=tp0) or (s==-1 and l[j]<=tp0): break   # Ziel vor Füllung erreicht -> verpasst
        if e is None: return None
    if modus=='fest': stop,tp=stop0,tp0
    else: stop,tp=e-s*SL*a,e+s*TP*a
    r1=abs(e-stop); pt=e+s*K*a; part=False; t0=t[j0]
    for j in range(j0,n):
        if j>j0 and (t[j]-t0)/np.timedelta64(1,'h')>=ZEIT:
            rest=(o[j]-e)*s/r1; res=(F*K*a/r1+(1-F)*rest) if part else rest; return j,res-COST/r1
        if (s==1 and l[j]<=stop) or (s==-1 and h[j]>=stop):          # konservativ: Stop vor Ziel in derselben Kerze
            rest=(stop-e)*s/r1; res=(F*K*a/r1+(1-F)*rest) if part else rest; return j,res-COST/r1
        if j==j0: continue    # Füllkerze: Ziele erst ab nächster Kerze werten (unbekannte Reihenfolge)
        if not part and ((s==1 and h[j]>=pt) or (s==-1 and l[j]<=pt)): part=True; stop=e
        if (s==1 and h[j]>=tp) or (s==-1 and l[j]<=tp):
            res=(F*K*a/r1+(1-F)*(tp-e)*s/r1) if part else (tp-e)*s/r1; return j,res-COST/r1
    return None

def lauf(P,x=0,warte=1,modus='fest',maxpos=1):
    sig=P['sig']; n=len(sig); offen=[]; out=[]
    for i in range(220,n-1):
        if not sig[i]: continue
        offen=[j for j in offen if j>i]
        if len(offen)>=maxpos: continue
        r=trade(P,i,x,warte,modus)
        if r is None: continue
        j,R=r; offen.append(j); out.append((P['jahr'][i],i,j,R))
    T=pd.DataFrame(out,columns=['jahr','i','j','R'])
    return T

def kenn(T,split):
    res=[]
    for sel in (T.jahr<=split,T.jahr>split):
        X=T[sel].sort_values('j'); R=X.R.values
        cum=np.cumsum(R); dd=(cum-np.maximum.accumulate(cum)).min() if len(R) else np.nan
        res.append(f"{len(R):4d} Tr {100*(R>0).mean():3.0f}% Ø {R.mean():+.3f} Σ {R.sum():+5.0f} t {R.mean()/R.std()*np.sqrt(len(R)):+.2f} DD {dd:5.1f}")
    return ' | '.join(res)

for name,d,split in DS:
    P=vorbereiten(d)
    print(f'\n===== {name} (A bis {split} | B danach) =====')
    print(' Basis sofort, 1 Position            ',kenn(lauf(P),split))
    print(' -- Sniper-Limit nach dem Signal --')
    for x in (0.25,0.5,0.75):
        for w in (1,3,6):
            for m in ('fest','mit'):
                print(f'  Limit {x:.2f} ATR besser, {w} Std, Stop {m:4s}',kenn(lauf(P,x,w,m),split))
    print(' -- Mehrere Positionen (jedes Signal, auch wenn schon eine offen ist) --')
    for mp in (2,3,99):
        T=lauf(P,maxpos=mp)
        # gleichzeitig offene Positionen
        ev=sorted([(i,1) for i in T.i]+[(j,-1) for j in T.j]); c=0; mx=0
        for _,e in ev: c+=e; mx=max(mx,c)
        print(f'  max {mp:2d} Positionen (erreicht {mx})        ',kenn(T,split))
