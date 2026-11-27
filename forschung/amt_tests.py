# Ideen aus Imre Gams (Chart Fanatics, Auction Market Theory) für den Gold-Bot v1.06 – 27.11.2026
import pandas as pd, numpy as np, sys, warnings; warnings.filterwarnings('ignore')
exec(open('/home/claude/scripts/gold_ausstieg.py').read().split('D=vorbereiten(')[0])   # gf, vorbereiten, sim, kz

g=pd.read_csv('daten/databento/gc_h1.csv'); g['t']=pd.to_datetime(g.ts_event,utc=True)
GC=g[['t','open','high','low','close','volume']].sort_values('t').reset_index(drop=True)
DS=[('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022),('GC',GC,2019)]

def zeile(name,T,split):
    a=kz(T[T.jahr<=split]); b=kz(T[T.jahr>split])
    return f"{a['n']:4d} Tr Ø {a['oR']:+.3f} Σ {a['summe']:+5.0f} t {a['t']:+.2f} | {b['n']:4d} Tr Ø {b['oR']:+.3f} Σ {b['summe']:+5.0f} t {b['t']:+.2f}"

print('=== 1) Einstieg: sofort (Bot) vs. erst nach Akzeptanz vs. Rücksetzer ===')
for name,d,split in DS:
    P=vorbereiten(d); sig=P['sig']; c=d.close.values; l=d.low.values; h=d.high.values; n=len(sig)
    hh=pd.Series(h).rolling(20).max().shift(1).values; ll=pd.Series(l).rolling(20).min().shift(1).values
    print(f'\n {name} (A bis {split} | B danach)')
    print('  sofort (v1.06)              ',zeile(name,sim(P),split))
    for k in (1,2,3):
        s2=np.zeros(n,int)
        for i in np.flatnonzero(sig):
            if i+k>=n: continue
            lev=hh[i] if sig[i]==1 else ll[i]
            seg=c[i+1:i+k+1]
            if (sig[i]==1 and (seg>lev).all()) or (sig[i]==-1 and (seg<lev).all()): s2[i+k]=sig[i]
        Q=dict(P); Q['sig']=s2
        print(f'  Akzeptanz {k} Std. drüber     ',zeile(name,sim(Q),split))
    for W in (6,12):
        s3=np.zeros(n,int)
        for i in np.flatnonzero(sig):
            lev=hh[i] if sig[i]==1 else ll[i]
            for j in range(i+1,min(n,i+1+W)):
                if sig[i]==1 and l[j]<=lev:
                    if c[j]>lev: s3[j]=1
                    break
                if sig[i]==-1 and h[j]>=lev:
                    if c[j]<lev: s3[j]=-1
                    break
        Q=dict(P); Q['sig']=s3
        print(f'  Rücksetzer auf Linie hält ({W}h)',zeile(name,sim(Q),split))

print('\n=== 2) Filter: Tages-Struktur (Imre) und Vortages-Value-Area ===')
def value_area(day_df,bins=60):
    lo,hi=day_df.low.min(),day_df.high.max()
    if hi<=lo: return np.nan,np.nan,np.nan
    edges=np.linspace(lo,hi,bins+1); vol=np.zeros(bins)
    for _,r in day_df.iterrows():   # Volumen der Stunde gleichmäßig über ihre Spanne verteilen
        a=np.searchsorted(edges,r.low,'right')-1; b=np.searchsorted(edges,r.high,'left')
        a=max(a,0); b=min(max(b,a+1),bins); vol[a:b]+=r.volume/(b-a)
    poc=vol.argmax(); sel={poc}; tot=vol[poc]; L,R=poc,poc
    while tot<0.7*vol.sum():
        nl=vol[L-1] if L>0 else -1; nr=vol[R+1] if R<bins-1 else -1
        if nr>=nl: R+=1; tot+=vol[R]
        else: L-=1; tot+=vol[L]
    mid=(edges[:-1]+edges[1:])/2
    return edges[R+1],edges[L],mid[poc]
for name,d,split in DS:
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True); i=T.i.values; s=T.dir.values; R=T.R.values; A=(T.jahr<=split).values
    tag=d.t.dt.floor('1D')
    D=d.set_index('t').resample('1D').agg({'high':'max','low':'min','close':'last'}).dropna()
    up=(D.high>D.high.shift(1))&(D.low>D.low.shift(1))&(D.close>D.close.shift(1))
    dn=(D.high<D.high.shift(1))&(D.low<D.low.shift(1))&(D.close<D.close.shift(1))
    struct=pd.Series(np.where(up&up.shift(1,fill_value=False),1,np.where(dn&dn.shift(1,fill_value=False),-1,0)),index=D.index)
    st=struct.shift(1).reindex(pd.DatetimeIndex(tag)).values[i]   # Struktur bis Vortag (2 Tage in Folge)
    # Vortages-Value-Area
    va={}
    for dday,grp in d.groupby(tag): va[dday]=value_area(grp)
    days=sorted(va); prev={days[k]:va[days[k-1]] for k in range(1,len(days))}
    vah=np.array([prev.get(x,(np.nan,)*3)[0] for x in tag.values[i]]); val=np.array([prev.get(x,(np.nan,)*3)[1] for x in tag.values[i]])
    c=d.close.values[i]
    K={'Tages-Struktur 2 Tage in Trade-Richtung':st==s,'Tages-Struktur gegen Richtung':st==-s,'Tages-Struktur Balance (keine)':st==0,
       'Schluss außerhalb Vortages-Value-Area in Richtung':np.where(s==1,c>vah,c<val),
       'Schluss noch innerhalb Vortages-Value-Area':(c<=vah)&(c>=val)}
    print(f'\n {name}: Ø R alle A {R[A].mean():+.3f} | B {R[~A].mean():+.3f}')
    for k,m in K.items():
        m=np.asarray(m,bool); out=[]
        for sel in (A,~A):
            x,y=R[sel&m],R[sel&~m]
            t=(x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y)) if len(x)>=15 and len(y)>=15 else np.nan
            out.append(f'{len(x):4d} Tr Ø {x.mean():+.2f} vs {y.mean():+.2f} t {t:+.1f}')
        print(f'  {k:52s} A: {out[0]} | B: {out[1]}')
