# Treffer UND CRV erhöhen: (A) Frühausstieg für Trades ohne Fortschritt, (B) vorab definierter "Ruhe-vor-dem-Ausbruch"-Score,
# (C) Kombination mit Sniper-Limit. Gold-Bot v1.06, 28.11.2026
import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('/home/claude/scripts/gold_ausstieg.py').read().split('D=vorbereiten(')[0])
g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
GC=g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True)
DS=[('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022),('GC',GC,2019)]
SL,TP,ZEIT,F,K,COST=1.5,4.0,24,1/3,2.5,0.20

def adx(h,l,c,n=14):
    pc=np.r_[np.nan,c[:-1]]; ph=np.r_[np.nan,h[:-1]]; pl=np.r_[np.nan,l[:-1]]
    tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))
    pdm=np.where((h-ph)>(pl-l),np.maximum(h-ph,0),0); ndm=np.where((pl-l)>(h-ph),np.maximum(pl-l,0),0)
    a=lambda x:pd.Series(x).ewm(alpha=1/n).mean(); atr=a(tr)
    pdi=100*a(pdm)/atr; ndi=100*a(ndm)/atr; return a(100*abs(pdi-ndi)/(pdi+ndi)).values

def score_teile(d,split):
    o,h,l,c=(d[k].values for k in ('open','high','low','close')); n=len(c)
    pc=np.r_[np.nan,c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))
    kompr=pd.Series(tr).rolling(14).mean().values/pd.Series(tr).rolling(100).mean().values
    ad=adx(h,l,c); jahr=d.t.dt.year.values; A=jahr<=split
    ad_g=np.nanquantile(ad[A],1/3); ko_g=np.nanquantile(kompr[A],1/3)   # Grenzen nur aus Auswahlzeit
    hh=pd.Series(h).rolling(20).max().shift(1).values; ll=pd.Series(l).rolling(20).min().shift(1).values
    sw_lo=pd.Series(((l<ll)&(c>ll)).astype(float)).shift(1).rolling(10).max().values>0
    sw_hi=pd.Series(((h>hh)&(c<hh)).astype(float)).shift(1).rolling(10).max().values>0
    tag=d.t.dt.floor('1D')
    D=d.set_index('t').resample('1D').agg({'high':'max','low':'min','close':'last'}).dropna()
    up=(D.high>D.high.shift(1))&(D.low>D.low.shift(1))&(D.close>D.close.shift(1))
    dn=(D.high<D.high.shift(1))&(D.low<D.low.shift(1))&(D.close<D.close.shift(1))
    st=pd.Series(np.where(up&up.shift(1,fill_value=False),1,np.where(dn&dn.shift(1,fill_value=False),-1,0)),index=D.index).shift(1)
    st=st.reindex(pd.DatetimeIndex(tag)).values
    return dict(ruhig_adx=ad<ad_g,kompr=kompr<ko_g,sw_lo=sw_lo,sw_hi=sw_hi,st=st)

def trade(P,i,x=0.0,warte=6,frueh=None):
    """frueh=(k,m): nach k Stunden raus zur Eröffnung, wenn bis dahin nie +m ATR erreicht."""
    s=P['sig'][i]; a=P['atr'][i]; o,h,l,t=P['o'],P['h'],P['l'],P['t']; n=len(o)
    e0=o[i+1]; stop=e0-s*SL*a; tp=e0+s*TP*a
    if x==0: e=e0; j0=i+1
    else:
        lim=e0-s*x*a; e=None
        for j in range(i+1,min(n,i+1+warte)):
            if (s==1 and l[j]<lim) or (s==-1 and h[j]>lim): e=lim; j0=j; break
            if (s==1 and h[j]>=tp) or (s==-1 and l[j]<=tp): break
        if e is None: return None
    r1=abs(e-stop); pt=e+s*K*a; part=False; t0=t[j0]; best=0.0
    for j in range(j0,n):
        std=(t[j]-t0)/np.timedelta64(1,'h')
        if j>j0 and std>=ZEIT:
            rest=(o[j]-e)*s/r1; return j,((F*K*a/r1+(1-F)*rest) if part else rest)-COST/r1
        if frueh and j>j0 and std>=frueh[0] and best<frueh[1]*a and not part:
            return j,(o[j]-e)*s/r1-COST/r1
        if (s==1 and l[j]<=stop) or (s==-1 and h[j]>=stop):
            rest=(stop-e)*s/r1; return j,((F*K*a/r1+(1-F)*rest) if part else rest)-COST/r1
        best=max(best,(h[j]-e) if s==1 else (e-l[j]))
        if j==j0 and x>0: continue
        if not part and ((s==1 and h[j]>=pt) or (s==-1 and l[j]<=pt)): part=True; stop=e
        if (s==1 and h[j]>=tp) or (s==-1 and l[j]<=tp):
            return j,((F*K*a/r1+(1-F)*(tp-e)*s/r1) if part else (tp-e)*s/r1)-COST/r1
    return None

def lauf(P,S=None,minscore=0,**kw):
    sig=P['sig']; n=len(sig); frei=0; out=[]
    for i in range(220,n-1):
        s=sig[i]
        if not s or i<frei: continue
        if S is not None:
            sc=int(S['ruhig_adx'][i])+int(S['kompr'][i])+int(S['sw_lo'][i] if s==1 else S['sw_hi'][i])+int(S['st'][i]!=s)
            if sc<minscore: continue
        r=trade(P,i,**kw)
        if r is None: continue
        j,R=r; frei=j+1; out.append((P['jahr'][i],R))
    return pd.DataFrame(out,columns=['jahr','R'])

def kenn(T,split):
    res=[]
    for sel in (T.jahr<=split,T.jahr>split):
        R=T[sel].R.values; cum=np.cumsum(R); dd=(cum-np.maximum.accumulate(cum)).min()
        gw=R[R>0].mean(); vl=-R[R<0].mean()
        res.append(f"{len(R):4d} Tr {100*(R>0).mean():3.0f}% CRV {gw/vl:.2f} Σ {R.sum():+5.0f} t {R.mean()/R.std()*np.sqrt(len(R)):+.2f} DD {dd:4.0f}")
    return ' | '.join(res)

for name,d,split in DS:
    P=vorbereiten(d); S=score_teile(d,split)
    print(f'\n===== {name} (A bis {split} | B danach) – Treffer, CRV = Ø Gewinn/Ø Verlust =====')
    print(f" {'v1.06':44s}",kenn(lauf(P),split))
    print(' (A) Frühausstieg, wenn nach k Std. nie +m ATR:')
    for k in (2,3,4,6):
        for m in (0.5,1.0):
            print(f"   k={k} m={m:<4}{'':32s}",kenn(lauf(P,frueh=(k,m)),split))
    print(' (B) Ruhe-Score (niedriger ADX, Kompression, Sweep Gegenseite, kein Trendtag in Richtung) mindestens:')
    for ms in (1,2,3):
        print(f"   Score >= {ms}{'':33s}",kenn(lauf(P,S,ms),split))
    print(' (C) Sniper 0,5 ATR/6 h kombiniert:')
    print(f"   Sniper allein{'':31s}",kenn(lauf(P,x=0.5),split))
    print(f"   Sniper + Score>=1{'':27s}",kenn(lauf(P,S,1,x=0.5),split))
    print(f"   Sniper + Score>=2{'':27s}",kenn(lauf(P,S,2,x=0.5),split))
