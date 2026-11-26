import pandas as pd, numpy as np, importlib.util, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)

def features(d,T):
    o,h,l,c=(d[k].values for k in ('open','high','low','close'))
    pc=np.r_[np.nan,c[:-1]]
    tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))
    atr14=pd.Series(tr).rolling(14).mean().values; atr100=pd.Series(tr).rolling(100).mean().values
    hh=pd.Series(h).rolling(20).max().shift(1).values; ll=pd.Series(l).rolling(20).min().shift(1).values
    sma200=pd.Series(c).rolling(200).mean().values
    atr_pct=pd.Series(atr14).rolling(500).rank(pct=True).values
    # Tageskerzen
    D=d.set_index('t').resample('1D').agg({'open':'first','close':'last'}).dropna()
    D['sma20']=D.close.rolling(20).mean(); D['ret']=D.close-D.open
    day=d.t.dt.floor('1D')
    Dprev=D.shift(1).reindex(pd.DatetimeIndex(day)).reset_index(drop=True)   # Vortag
    i=T.i.values; s=T.dir.values; a=atr14[i]
    F={}
    F['Kompression ATR14/ATR100 (niedrig=enger Markt)']=atr14[i]/atr100[i]
    F['Ausbruchsstärke: Schluss jenseits Spanne (ATR)']=np.where(s==1,c[i]-hh[i],ll[i]-c[i])/a
    F['Spannenbreite 20 Kerzen (ATR)']=(hh[i]-ll[i])/a
    F['Überdehnung: Abstand SMA200 (ATR)']=np.abs(c[i]-sma200[i])/a
    F['ATR-Regime (Perzentil 500 h)']=atr_pct[i]
    F['Signalkerze Größe (ATR)']=(h[i]-l[i])/a
    F['Vortag-Bewegung in Richtung (ATR)']=s*Dprev.ret.values[i]/a
    F['D1-Trend: Vortagsschluss vs SMA20 in Richtung']=s*(Dprev.close.values[i]-Dprev.sma20.values[i])/a
    if 'spread' in d: F['Spread Signalkerze']=d.spread.values[i].astype(float)
    wd=d.t.dt.dayofweek.values[i]
    B={'Montag':wd==0,'Freitag':wd==4}
    return F,B

def tt(x,y):
    if len(x)<15 or len(y)<15: return np.nan
    return (x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y))

rows={}
for name,d,split in (('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022)):
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
    F,B=features(d,T); R=T.R.values; A=(T.jahr<=split).values
    for k,v in F.items():
        ok=~np.isnan(v)
        v=np.asarray(v,float).ravel(); ok=~np.isnan(v); q1,q2=np.nanquantile(v[A&ok],[1/3,2/3]) if (A&ok).sum()>30 else (np.nan,np.nan)   # Grenzen nur aus Auswahlzeit
        for lab,sel in (('A',A),('B',~A)):
            hi=sel&ok&(v>=q2); lo=sel&ok&(v<=q1)
            rows.setdefault(k,{})[name+lab]=(tt(R[hi],R[lo]),R[hi].mean(),R[lo].mean())
    for k,m in B.items():
        for lab,sel in (('A',A),('B',~A)):
            rows.setdefault(k+' (vs. Rest)',{})[name+lab]=(tt(R[sel&m],R[sel&~m]),R[sel&m].mean(),R[sel&~m].mean())
out=[]
for k,v in rows.items():
    r=[k]
    for p in ('DukaA','DukaB','BBA','BBB'):
        t,x,y=v.get(p,(np.nan,np.nan,np.nan)); r+=[f'{x:+.2f}/{y:+.2f}' if not np.isnan(x) else '-',t]
    out.append(r)
df=pd.DataFrame(out,columns=['Merkmal (oberes vs unteres Drittel)','Duka03-19 Ø R','t','Duka20-26 Ø R','t ','BB20-22 Ø R','t  ','BB23-26 Ø R','t   '])
pd.set_option('display.width',250); print(df.round(1).to_string(index=False))
