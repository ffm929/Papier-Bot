import pandas as pd, numpy as np, importlib.util, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
def muster(d):
    o,h,l,c=(d[k].values for k in ('open','high','low','close')); n=len(c)
    rng=np.where(h>l,h-l,np.nan); body=np.abs(c-o); up=h-np.maximum(o,c); lo=np.minimum(o,c)-l
    po,pc_,ph,pl=np.r_[np.nan,o[:-1]],np.r_[np.nan,c[:-1]],np.r_[np.nan,h[:-1]],np.r_[np.nan,l[:-1]]
    p2o,p2c=np.r_[np.nan,np.nan,o[:-2]],np.r_[np.nan,np.nan,c[:-2]]
    pbody=np.abs(pc_-po); p2body=np.abs(p2c-p2o); prng=ph-pl
    pcc=np.r_[np.nan,c[:-1]]
    atr=pd.Series(np.maximum(h-l,np.maximum(abs(h-pcc),abs(l-pcc)))).rolling(14).mean().values
    trend_dn=c<pd.Series(c).rolling(10).mean().shift(1).values  # kurzer Abwaertstrend vorher
    M={}
    M['Bull-Engulfing']=(c>o)&(pc_<po)&(c>=po)&(o<=pc_)&(body>pbody)
    M['Bear-Engulfing']=(c<o)&(pc_>po)&(c<=po)&(o>=pc_)&(body>pbody)
    M['Hammer (Pin unten)']=(lo>=2*body)&(up<=0.3*rng)&(rng>0.8*atr)
    M['Shooting Star (Pin oben)']=(up>=2*body)&(lo<=0.3*rng)&(rng>0.8*atr)
    M['Doji']=(body<=0.1*rng)&(rng>0.5*atr)
    M['Inside-Bar']=(h<ph)&(l>pl)
    M['Morning Star']=(p2c<p2o)&(p2body>0.6*atr)&(pbody<0.3*p2body)&(c>o)&(c>(p2o+p2c)/2)
    M['Evening Star']=(p2c>p2o)&(p2body>0.6*atr)&(pbody<0.3*p2body)&(c<o)&(c<(p2o+p2c)/2)
    g3=(c>o)&(pc_>po)&(p2c>p2o); r3=(c<o)&(pc_<po)&(p2c<p2o)
    M['3 Soldaten']=g3&(body>0.5*atr)&(pbody>0.5*atr)&(p2body>0.5*atr)
    M['3 Krähen']=r3&(body>0.5*atr)&(pbody>0.5*atr)&(p2body>0.5*atr)
    richtung={'Bull-Engulfing':1,'Bear-Engulfing':-1,'Hammer (Pin unten)':1,'Shooting Star (Pin oben)':-1,'Doji':0,'Inside-Bar':0,'Morning Star':1,'Evening Star':-1,'3 Soldaten':1,'3 Krähen':-1}
    return M,richtung,atr
def tstat(x): x=x[~np.isnan(x)]; return x.mean()/x.std()*np.sqrt(len(x)) if len(x)>20 else np.nan
print('=== 1) Formationen als eigene Signale (Gold H1, Einstieg Folgekerze, Ergebnis nach N Stunden in ATR, Kosten 0,20 $) ===')
for name,d in (('Dukascopy 2003-26',gf.lade('xauusd')),('BlackBull 2020-26',gf.lade_bb('xauusd'))):
    M,R,atr=muster(d); o=d.open.values; c=d.close.values; jahr=d.t.dt.year.values; n=len(c)
    print(f'\n {name}: Richtung = laut Lehrbuch (Doji/Inside-Bar: Fortsetzung der Vorkerze)')
    for N in (4,24):
        fwd=np.full(n,np.nan); idx=np.arange(n-N-1); fwd[idx]=(c[idx+N]-o[idx+1])/atr[idx]
        vork=np.sign(np.r_[np.nan,(c-o)[:-1]])
        rows=[]
        for k,m in M.items():
            s=R[k] if R[k]!=0 else vork
            r=s*fwd-0.20/atr
            ok=m&~np.isnan(r)
            if 'Duka' in name:
                A=r[ok&(jahr<=2019)]; B=r[ok&(jahr>=2020)]
                rows.append((k,len(A),A.mean(),tstat(A),len(B),B.mean(),tstat(B)))
            else:
                A=r[ok&(jahr<=2022)]; B=r[ok&(jahr>=2023)]
                rows.append((k,len(A),A.mean(),tstat(A),len(B),B.mean(),tstat(B)))
        lab=('03-19','20-26') if 'Duka' in name else ('20-22','23-26')
        print(f'  nach {N} h:'); print(pd.DataFrame(rows,columns=['Formation',f'n {lab[0]}',f'Ø ATR {lab[0]}','t A',f'n {lab[1]}',f'Ø ATR {lab[1]}','t B']).round(3).to_string(index=False))
print('\n=== 2) Formationen als Filter für den Gold-Bot (Signalkerze bzw. Vorkerze) ===')
for name,d,split in (('Dukascopy',gf.lade('xauusd'),2019),('BlackBull',gf.lade_bb('xauusd'),2022)):
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
    M,R,atr=muster(d); i=T.i.values; s=T.dir.values
    F={'Signalkerze = Engulfing in Trade-Richtung':np.where(s==1,M['Bull-Engulfing'][i],M['Bear-Engulfing'][i]),
       'Signalkerze mit Gegen-Docht (Pin gegen Richtung)':np.where(s==1,M['Shooting Star (Pin oben)'][i],M['Hammer (Pin unten)'][i]),
       'Vorkerze = Inside-Bar (Ausbruch aus Enge)':M['Inside-Bar'][i-1],
       'Vorkerze = Doji':M['Doji'][i-1],
       'Signalkerze = 3. Kerze in Folge in Richtung':np.where(s==1,M['3 Soldaten'][i],M['3 Krähen'][i]),
       'Morning/Evening Star in Richtung':np.where(s==1,M['Morning Star'][i],M['Evening Star'][i])}
    A=T.jahr<=split; Rr=T.R.values
    print(f'\n {name} (Auswahl bis {split}, Prüfung danach), {len(T)} Trades:')
    for k,m in F.items():
        m=np.asarray(m,bool)
        def part(sel):
            x,y=Rr[sel&m],Rr[sel&~m]
            t=(x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y)) if len(x)>5 else np.nan
            return f'{(sel&m).sum():3d} Tr Ø {x.mean():+.2f} vs {y.mean():+.2f} (t {t:+.1f})'
        print(f'  {k:46s} | A: {part(A.values)} | B: {part(~A.values)}')
