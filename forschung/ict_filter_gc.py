import pandas as pd, numpy as np, sys
sys.argv=['x']
exec(open('forschung/ict_filter.py').read().split('rows={}')[0])
g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
d=g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True)
T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
F=merkmale(d,T); R=T.R.values; A=(T.jahr<=2019).values
print('GC-Future 2010-26 (Kurse+Volumen GC):',len(T),'Trades, Ø',round(R[A].mean(),3),round(R[~A].mean(),3))
for k,m in F.items():
    m=np.asarray(m,bool); a=tt(R,m,A); b=tt(R,m,~A)
    print(f'{k[:70]:70s} A {a[0]:4d} {a[1]:+.2f} t {a[2]:+.1f} | B {b[0]:4d} {b[1]:+.2f} t {b[2]:+.1f}')
