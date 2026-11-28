# MR + Zinsfilter (Regeln wie schatten_fundamental.py) – Test "max. Positionen je Währung", 28.11.2026
import pandas as pd, numpy as np
D='/mnt/user-data/uploads/Documents/forex-backtest/daten'
def m15(s):
    d=pd.read_csv(f'{D}/{s}_M15.csv'); d['t']=pd.to_datetime(d.time); return d.set_index('t').close
C={s:m15(s) for s in ['EURUSD','GBPUSD','USDJPY','AUDUSD','USDCAD','USDCHF','NZDUSD','EURGBP']}
X=pd.DataFrame(C).dropna(); X=X[X.index>='2020-06-01']
P=pd.DataFrame({'EURGBP':X.EURGBP,'EURCHF':X.EURUSD*X.USDCHF,'EURUSD':X.EURUSD,'EURAUD':X.EURUSD/X.AUDUSD,
                'GBPUSD':X.GBPUSD,'AUDNZD':X.AUDUSD/X.NZDUSD,'AUDCAD':X.AUDUSD*X.USDCAD,'USDJPY':X.USDJPY,
                'AUDJPY':X.AUDUSD*X.USDJPY})
SPREAD={'EURGBP':1.5,'EURCHF':2.0,'EURUSD':1.0,'EURAUD':2.0,'GBPUSD':1.5,'AUDNZD':3.0,'AUDCAD':2.5,'USDJPY':1.5,'AUDJPY':1.5}
# Leitzinsen 2020–2023 (Änderungstermine), ab 2024 aus leitzinsen_cache.csv (BIS)
H=[('XM','2019-01-01',0.0),('XM','2022-07-27',0.5),('XM','2022-09-14',1.25),('XM','2022-11-02',2.0),('XM','2022-12-21',2.5),
   ('XM','2023-02-08',3.0),('XM','2023-03-22',3.5),('XM','2023-05-10',3.75),('XM','2023-06-21',4.0),('XM','2023-08-02',4.25),('XM','2023-09-20',4.5),
   ('US','2019-01-01',1.625),('US','2020-03-16',0.125),('US','2022-03-17',0.375),('US','2022-05-05',0.875),('US','2022-06-16',1.625),('US','2022-07-28',2.375),
   ('US','2022-09-22',3.125),('US','2022-11-03',3.875),('US','2022-12-15',4.375),('US','2023-02-02',4.625),('US','2023-03-23',4.875),('US','2023-05-04',5.125),('US','2023-07-27',5.375),
   ('GB','2019-01-01',0.75),('GB','2020-03-19',0.1),('GB','2021-12-16',0.25),('GB','2022-02-03',0.5),('GB','2022-03-17',0.75),('GB','2022-05-05',1.0),('GB','2022-06-16',1.25),
   ('GB','2022-08-04',1.75),('GB','2022-09-22',2.25),('GB','2022-11-03',3.0),('GB','2022-12-15',3.5),('GB','2023-02-02',4.0),('GB','2023-03-23',4.25),('GB','2023-05-11',4.5),('GB','2023-06-22',5.0),('GB','2023-08-03',5.25),
   ('CH','2019-01-01',-0.75),('CH','2022-06-16',-0.25),('CH','2022-09-22',0.5),('CH','2022-12-15',1.0),('CH','2023-03-23',1.5),('CH','2023-06-22',1.75),
   ('AU','2019-01-01',0.75),('AU','2020-03-19',0.25),('AU','2020-11-03',0.1),('AU','2022-05-03',0.35),('AU','2022-06-07',0.85),('AU','2022-07-05',1.35),('AU','2022-08-02',1.85),
   ('AU','2022-09-06',2.35),('AU','2022-10-04',2.6),('AU','2022-11-01',2.85),('AU','2022-12-06',3.1),('AU','2023-02-07',3.35),('AU','2023-03-07',3.6),('AU','2023-05-02',3.85),('AU','2023-06-06',4.1),('AU','2023-11-07',4.35),
   ('NZ','2019-01-01',1.0),('NZ','2020-03-16',0.25),('NZ','2021-10-06',0.5),('NZ','2021-11-24',0.75),('NZ','2022-02-23',1.0),('NZ','2022-04-13',1.5),('NZ','2022-05-25',2.0),
   ('NZ','2022-07-13',2.5),('NZ','2022-08-17',3.0),('NZ','2022-10-05',3.5),('NZ','2022-11-23',4.25),('NZ','2023-02-22',4.75),('NZ','2023-04-05',5.25),('NZ','2023-05-24',5.5),
   ('CA','2019-01-01',1.75),('CA','2020-03-27',0.25),('CA','2022-03-02',0.5),('CA','2022-04-13',1.0),('CA','2022-06-01',1.5),('CA','2022-07-13',2.5),('CA','2022-09-07',3.25),
   ('CA','2022-10-26',3.75),('CA','2022-12-07',4.25),('CA','2023-01-25',4.5),('CA','2023-06-07',4.75),('CA','2023-07-12',5.0),
   ('JP','2019-01-01',-0.1)]
Z=pd.DataFrame(H,columns=['land','datum','zins']); Z['datum']=pd.to_datetime(Z.datum)
cache=pd.read_csv('/home/claude/papier-bot/leitzinsen_cache.csv',parse_dates=['datum'])
Z=pd.concat([Z,cache]).sort_values(['land','datum'])
tage=pd.date_range('2019-01-01','2026-12-31')
R={l:g.set_index('datum').zins.groupby(level=0).last().reindex(tage).ffill() for l,g in Z.groupby('land')}
LAND={'EUR':'XM','GBP':'GB','CHF':'CH','AUD':'AU','NZD':'NZ','CAD':'CA','USD':'US','JPY':'JP'}
def zinsricht(paar,tag):
    a,b=R[LAND[paar[:3]]],R[LAND[paar[3:]]]; ra,rb=a[tag],b[tag]
    if abs(ra-rb)<1.0: return 0
    hoch=a if ra>rb else b; s=1 if ra>rb else -1
    fenster=hoch[tag-pd.Timedelta(days=91):tag]
    return 0 if (fenster.diff()<0).any() else s

# Tageskerzen = Server-Tag (NY+7); Ausführung am Folgetag ~07:00 UTC ≈ Server 09:00
trades=[]
for paar in P:
    s=P[paar].dropna(); d=s.groupby(s.index.floor('D')).last(); d=d[d.index.dayofweek<5]
    ex=s[s.index.hour==9]; ex=ex.groupby(ex.index.floor('D')).first()
    c=d.values; m=pd.Series(c).rolling(50).mean().values; sd=pd.Series(c).rolling(50).std(ddof=0).values
    z=np.where(sd>0,(c-m)/np.where(sd>0,sd,1),0); T=d.index; pos=0
    pip=0.01 if paar.endswith('JPY') else 0.0001
    for k in range(51,len(d)-1):
        if pos==0:
            sig=1 if (z[k]<-1.5 and z[k-1]>=-1.5) else (-1 if (z[k]>1.5 and z[k-1]<=1.5) else 0)
            if sig==0 or zinsricht(paar,T[k])!=sig or T[k+1] not in ex.index: continue
            pos,ei,te,pe=sig,k+1,T[k+1],ex[T[k+1]]
        else:
            if k<ei: continue
            zz=z[k]*pos
            if zz>=0 or zz<=-3.5 or k-ei>=20:
                if T[k+1] not in ex.index: continue
                px=ex[T[k+1]]; n=(T[k+1]-te).days
                ra,rb=R[LAND[paar[:3]]][te],R[LAND[paar[3:]]][te]
                swap=((ra-rb) if pos>0 else (rb-ra))-1.0
                ret=pos*(px/pe-1)-SPREAD[paar]*pip/pe+swap/100*n/365
                trades.append(dict(paar=paar,s=pos,te=te,tx=T[k+1],eur=ret*10000))   # 0,1 Lot ≈ 10.000 Basiswährung
                pos=0
T=pd.DataFrame(trades).sort_values('te').reset_index(drop=True)

def expo(paar,s): return {paar[:3]:s,paar[3:]:-s}
def filtern(T,maxje):
    if maxje is None: return T
    keep=[]; offen=[]
    for r in T.itertuples():
        offen=[o for o in offen if o.tx>r.te]
        e=expo(r.paar,r.s); ok=True
        for cur,sg in e.items():
            n=sum(1 for o in offen if expo(o.paar,o.s).get(cur)==sg)
            if n>=maxje: ok=False
        if ok: keep.append(r); offen.append(r)
    return pd.DataFrame(keep)

def taeglich(T):
    # Ergebnis am Ausstiegstag verbucht -> Kurve, max. Rückgang
    cum=T.sort_values('tx').eur.cumsum().values
    return (cum-np.maximum.accumulate(cum)).min() if len(cum) else 0
def kenn(T):
    g=T.eur[T.eur>0].sum(); v=-T.eur[T.eur<0].sum()
    return f"{len(T):3d} Tr  Σ {T.eur.sum():+7.0f} €  PF {g/v if v else 0:4.2f}  Treffer {100*(T.eur>0).mean():3.0f}%  maxDD {taeglich(T):6.0f} €"
for name,mx in [('Basis (alle Signale)',None),('max. 2 je Währung/Richtung',2),('max. 1 je Währung/Richtung',1)]:
    F=filtern(T,mx); a=F[F.te<'2024-01-01']; b=F[F.te>='2024-01-01']
    print(f"{name:28s} gesamt {kenn(F)}\n{'':28s} 2020–23 {kenn(a)}\n{'':28s} 2024–26 {kenn(b)}")
    print('   je Paar:',F.groupby('paar').eur.sum().round(0).astype(int).to_dict())
    print('   je Jahr:',F.groupby(F.te.dt.year).eur.sum().round(0).astype(int).to_dict(),'\n')
T.to_csv('/home/claude/mtf/mr_zins_trades.csv',index=False)
