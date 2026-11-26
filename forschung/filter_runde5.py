# Runde 5: weitere klassische Filter für den Gold-Bot v1.06 (26.11.2026)
import pandas as pd, numpy as np, importlib.util, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)

def rsi(c,n=14):
    d=np.diff(c,prepend=np.nan); up=pd.Series(np.where(d>0,d,0)).ewm(alpha=1/n).mean(); dn=pd.Series(np.where(d<0,-d,0)).ewm(alpha=1/n).mean()
    return (100-100/(1+up/dn)).values
def adx(h,l,c,n=14):
    pc=np.r_[np.nan,c[:-1]]; ph=np.r_[np.nan,h[:-1]]; pl=np.r_[np.nan,l[:-1]]
    tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))
    pdm=np.where((h-ph)>(pl-l),np.maximum(h-ph,0),0); ndm=np.where((pl-l)>(h-ph),np.maximum(pl-l,0),0)
    a=lambda x:pd.Series(x).ewm(alpha=1/n).mean()
    atr=a(tr); pdi=100*a(pdm)/atr; ndi=100*a(ndm)/atr
    dx=100*abs(pdi-ndi)/(pdi+ndi); return a(dx).values

def merkmale(d,T):
    o,h,l,c,v=(d[k].values.astype(float) for k in ('open','high','low','close','volume')); n=len(c)
    i=T.i.values; s=T.dir.values
    pc=np.r_[np.nan,c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc))); atr=pd.Series(tr).rolling(14).mean().values
    F={};K={}
    r=rsi(c); F['RSI14 in Richtung (hoch = stark überkauft bei Long)']=np.where(s==1,r[i],100-r[i])
    F['ADX14 (Trendstärke)']=adx(h,l,c)[i]
    er=np.abs(c-np.r_[np.full(20,np.nan),c[:-20]])/pd.Series(np.abs(np.diff(c,prepend=np.nan))).rolling(20).sum().values
    F['Effizienz-Ratio 20 (sauberer Trend vs. Zickzack)']=er[i]
    # RVOL der Signalkerze und Volumen-Aufbau davor
    hr=d.t.dt.hour.values; med=pd.Series(v).groupby(hr).transform(lambda x:x.shift(1).rolling(20,min_periods=10).median()).values
    rv=v/med
    F['RVOL der Vorkerze (Volumen schon vorher erhöht)']=rv[i-1]
    F['Volumen-Aufbau: Ø RVOL 3 Kerzen davor']=(rv[i-1]+rv[i-2]+rv[i-3])/3
    # Range-Alter: wie viele Kerzen ist das durchbrochene 20er-Extrem alt
    alter=np.array([19-(np.argmax(h[k-20:k]) if s_==1 else np.argmin(l[k-20:k])) for k,s_ in zip(i,s)])
    F['Alter des durchbrochenen Extrems (Kerzen)']=alter
    # Equal Highs/Lows: Anzahl Kerzen in 20, deren Hoch (Tief) innerhalb 0,2 ATR am Extrem lag
    eq=np.array([((h[k-20:k]>=h[k-20:k].max()-0.2*atr[k]).sum() if s_==1 else (l[k-20:k]<=l[k-20:k].min()+0.2*atr[k]).sum()) for k,s_ in zip(i,s)])
    F['Equal Highs/Lows: Berührungen am Extrem']=eq
    # Höhere Zeitebenen
    tag=d.t.dt.floor('1D')
    D=d.set_index('t').resample('1D').agg({'high':'max','low':'min','close':'last'}).dropna()
    D['sma200']=D.close.rolling(200).mean(); D['sma50']=D.close.rolling(50).mean()
    pcD=D.close.shift(1); trD=np.maximum(D.high-D.low,np.maximum(abs(D.high-pcD),abs(D.low-pcD)))
    D['atrv']=trD.rolling(5).mean()/trD.rolling(60).mean()
    P=D.shift(1).reindex(pd.DatetimeIndex(tag)).reset_index(drop=True)
    K['D1-Trend: Vortagsschluss über/unter SMA200 in Richtung']=s*(P.close.values-P.sma200.values)[i]>0
    K['D1-Trend: Vortagsschluss über/unter SMA50 in Richtung']=s*(P.close.values-P.sma50.values)[i]>0
    W=d.set_index('t').resample('W-FRI').agg({'close':'last'}).dropna(); W['sma10']=W.close.rolling(10).mean()
    Wp=W.shift(1).reindex(pd.DatetimeIndex(tag),method='ffill').reset_index(drop=True)
    K['W1-Trend: Vorwoche über/unter 10-Wochen-SMA in Richtung']=s*(Wp.close.values-Wp.sma10.values)[i]>0
    F['Tagesvolatilität: ATR 5 Tage / ATR 60 Tage']=P.atrv.values[i]
    # Equity-Kurven-Filter: Summe der letzten 10 Bot-Trades (nur abgeschlossene vor diesem Einstieg)
    R=T.R.values; prev=pd.Series(R).shift(1).rolling(10,min_periods=10).sum().values
    K['Equity-Filter: letzte 10 Trades zusammen im Plus']=prev>0
    F['Letzte 10 Trades Summe R']=prev
    return F,K

def tt(R,m,sel):
    x,y=R[sel&m],R[sel&~m]
    if len(x)<15 or len(y)<15: return np.nan,np.nan,np.nan
    return x.mean(),y.mean(),(x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y))

DS=[('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022)]
g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
DS.append(('GC',g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True),2019))
rows={}
for name,d,split in DS:
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
    F,K=merkmale(d,T); R=T.R.values; A=(T.jahr<=split).values
    for k,x in F.items():
        x=np.asarray(x,float); ok=~np.isnan(x); q1,q2=np.nanquantile(x[A&ok],[1/3,2/3])
        for lab,sel in (('A',A),('B',~A)):
            hi=sel&ok&(x>=q2); lo=sel&ok&(x<=q1); m=np.zeros(len(R),bool); m[hi]=True
            rows.setdefault('[Drittel] '+k,{})[name+lab]=tt(R,m,hi|lo)
    for k,m in K.items():
        m=np.asarray(m,bool)
        for lab,sel in (('A',A),('B',~A)):
            rows.setdefault('[ja/nein] '+k,{})[name+lab]=tt(R,m,sel)
out=[]
for k,v in rows.items():
    r=[k]
    for p in ('DukaA','DukaB','BBA','BBB','GCA','GCB'):
        x,y,t=v[p]; r+=[t]
    ts=np.array(r[1:],float); r+=[int((np.sign(ts)==np.sign(np.nansum(ts))).sum())]
    out.append(r)
df=pd.DataFrame(out,columns=['Merkmal (oberes vs unteres Drittel bzw. ja vs nein)','t Duka03-19','t Duka20-26','t BB20-22','t BB23-26','t GC10-19','t GC20-26','gleiche Richtung /6'])
pd.set_option('display.width',260); pd.set_option('display.max_colwidth',70); print(df.round(1).to_string(index=False))
# Detail-Zahlen
print()
for k,v in rows.items():
    print(k[:60].ljust(60),' '.join(f"{p}:{v[p][0]:+.2f}/{v[p][1]:+.2f}" for p in v if not np.isnan(v[p][0])))
