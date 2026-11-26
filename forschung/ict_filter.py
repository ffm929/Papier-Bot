# ICT-Logik als Filter für den Gold-Bot v1.06 (26.11.2026)
import pandas as pd, numpy as np, importlib.util, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)

def merkmale(d,T):
    o,h,l,c=(d[k].values for k in ('open','high','low','close')); n=len(c)
    i=T.i.values; s=T.dir.values
    pc=np.r_[np.nan,c[:-1]]; tr=np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc))); atr=pd.Series(tr).rolling(14).mean().values
    # Fair Value Gaps: bull bei Kerze k, wenn low[k] > high[k-2]; bear wenn high[k] < low[k-2]; Mindestgröße 0,1 ATR
    fb=np.zeros(n,bool); fs=np.zeros(n,bool)
    fb[2:]=(l[2:]-h[:-2])>0.1*atr[2:]; fs[2:]=(l[:-2]-h[2:])>0.1*atr[2:]
    def irgendwo(x,a,b):  # x in Kerzen i-b..i-a
        return np.array([x[max(0,k-b):k-a+1].any() for k in i])
    F={}
    F['FVG durch Signalkerze in Richtung (Displacement)']=np.where(s==1,fb[i],fs[i])
    F['FVG in Richtung in den 5 Kerzen davor']=np.where(s==1,irgendwo(fb,1,5),irgendwo(fs,1,5))
    F['FVG gegen Richtung in den 5 Kerzen davor']=np.where(s==1,irgendwo(fs,1,5),irgendwo(fb,1,5))
    # offenes (unberührtes) FVG gegen Richtung in den letzten 20 Kerzen = Ziel liegt hinter uns
    # Liquidity Sweep: Docht über/unter 20-Kerzen-Extrem, Schluss wieder innerhalb
    hh=pd.Series(h).rolling(20).max().shift(1).values; ll=pd.Series(l).rolling(20).min().shift(1).values
    sweep_lo=(l<ll)&(c>ll); sweep_hi=(h>hh)&(c<hh)
    F['Sweep der GEGENSEITE in den 10 Kerzen davor (Liquidität geholt, dann Ausbruch)']=np.where(s==1,irgendwo(sweep_lo,1,10),irgendwo(sweep_hi,1,10))
    F['Fehlausbruch GLEICHE Seite in den 10 Kerzen davor (Docht drüber, Schluss drin)']=np.where(s==1,irgendwo(sweep_hi,1,10),irgendwo(sweep_lo,1,10))
    # Asien-Spanne (00-07 UTC) heute, Judas Swing: vor dem Signal wurde die Gegenseite der Asien-Spanne genommen
    t=d.t; hr=t.dt.hour.values; tag=t.dt.floor('1D')
    asia=pd.DataFrame({'tag':tag,'h':h,'l':l})[hr<7].groupby('tag').agg(ah=('h','max'),al=('l','min'))
    A=asia.reindex(pd.DatetimeIndex(tag)).reset_index(drop=True)
    ah,al=A.ah.values,A.al.values
    # tiefstes Tief / höchstes Hoch seit 07 UTC bis vor Signalkerze
    df=pd.DataFrame({'tag':tag,'h':np.where(hr>=7,h,np.nan),'l':np.where(hr>=7,l,np.nan)})
    cummin=df.groupby('tag').l.transform(lambda x:x.shift(1).cummin()).values
    cummax=df.groupby('tag').h.transform(lambda x:x.shift(1).cummax()).values
    nachasien=hr[i]>=8
    F['Judas Swing: Asien-Gegenseite vor Signal genommen (ab 08 UTC)']=nachasien&np.where(s==1,cummin[i]<al[i],cummax[i]>ah[i])
    F['Ausbruch auch über Asien-Hoch/-Tief (ab 08 UTC)']=nachasien&np.where(s==1,c[i]>ah[i],c[i]<al[i])
    # Premium/Discount: Lage des Signalschlusses in der Vortagesspanne
    D=d.set_index('t').resample('1D').agg({'high':'max','low':'min'}).dropna().shift(1)
    P=D.reindex(pd.DatetimeIndex(tag)).reset_index(drop=True)
    lage=(c-P.low.values)/(P.high.values-P.low.values)
    F['Long im Discount / Short im Premium (Vortagesspanne)']=np.where(s==1,lage[i]<0.5,lage[i]>0.5)
    # Market Structure Shift: auf H1 vorher höheres Tief (long) bzw. tieferes Hoch (short) – Swing 3/3
    sw_lo=np.zeros(n,bool); sw_hi=np.zeros(n,bool)
    for k in range(3,n-3):
        sw_lo[k]=l[k]==l[k-3:k+4].min(); sw_hi[k]=h[k]==h[k-3:k+4].max()
    # bestätigt erst 3 Kerzen später
    def letzte_zwei(sw,arr,k):
        idx=np.flatnonzero(sw[:k-2]); return arr[idx[-2:]] if len(idx)>=2 else None
    hl=[];lh=[]
    for k in i:
        a=letzte_zwei(sw_lo,l,k); b=letzte_zwei(sw_hi,h,k)
        hl.append(a is not None and a[1]>a[0]); lh.append(b is not None and b[1]<b[0])
    F['Struktur: höheres Tief (long) / tieferes Hoch (short) vorher']=np.where(s==1,hl,lh)
    return F

def tt(R,m,sel):
    x,y=R[sel&m],R[sel&~m]
    if len(x)<15 or len(y)<15: return (sel&m).sum(),np.nan,np.nan
    return len(x),x.mean(),(x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y))

rows={}
for name,d,split in (('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022)):
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
    F=merkmale(d,T); R=T.R.values; A=(T.jahr<=split).values
    for k,m in F.items():
        m=np.asarray(m,bool)
        rows.setdefault(k,{})[name+'A']=tt(R,m,A); rows[k][name+'B']=tt(R,m,~A)
    print(name,len(T),'Trades, Ø',round(R[A].mean(),3),round(R[~A].mean(),3))
out=[]
for k,v in rows.items():
    r=[k]
    for p in ('DukaA','DukaB','BBA','BBB'):
        n,x,t=v[p]; r+=[f'{n} | {x:+.2f}' if not np.isnan(x) else f'{n} | -',t]
    out.append(r)
df=pd.DataFrame(out,columns=['Merkmal','Duka03-19 n|ØR','t','Duka20-26','t ','BB20-22','t  ','BB23-26','t   '])
pd.set_option('display.width',260); pd.set_option('display.max_colwidth',80); print(df.round(1).to_string(index=False))
