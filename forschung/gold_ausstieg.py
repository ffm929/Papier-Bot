import pandas as pd, numpy as np, importlib.util, itertools, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
def vorbereiten(d):
    h,l,c,o,v=(d[k].values for k in ('high','low','close','open','volume')); pc=np.r_[c[0],c[:-1]]
    atr=pd.Series(np.maximum(h-l,np.maximum(abs(h-pc),abs(l-pc)))).rolling(14).mean().values
    sma=pd.Series(c).rolling(200).mean().values
    hh=pd.Series(h).rolling(20).max().shift(1).values; ll=pd.Series(l).rolling(20).min().shift(1).values
    med=d.groupby(d.t.dt.hour).volume.transform(lambda s:s.rolling(20).median().shift(1)).values
    bh=d.t.dt.tz_convert('Europe/Berlin').dt.hour.values; wd=d.t.dt.dayofweek.values
    ok=(v>1.5*med)&(atr>0)&(wd!=6)&~np.isin(bh,(23,0))
    sig=np.where(ok&(c>hh)&(c>sma),1,np.where(ok&(c<ll)&(c<sma),-1,0))
    return dict(sig=sig,atr=atr,h=h,l=l,o=o,t=d.t.values,jahr=d.t.dt.year.values)
def sim(P,SL=1.5,TP=4.0,ZEIT=24,TRAIL=0.0,f=1/3,k=2.5,cost=0.20):
    sig,atr,h,l,o,t,jahr=P['sig'],P['atr'],P['h'],P['l'],P['o'],P['t'],P['jahr']; n=len(sig); out=[]; i=220
    while i<n-1:
        s=sig[i]
        if not s: i+=1; continue
        e=o[i+1]; a=atr[i]; r1=SL*a; stop=e-s*r1; tp=e+s*TP*a; pt=e+s*k*a; t0=t[i+1]; part=False; best=e; res=None
        for j in range(i+1,n):
            if (t[j]-t0)/np.timedelta64(1,'h')>=ZEIT:
                rest=(o[j]-e)*s/r1; res=(f*k*a/r1+(1-f)*rest) if part else rest; break
            if (s==1 and l[j]<=stop) or (s==-1 and h[j]>=stop):
                rest=(stop-e)*s/r1; res=(f*k*a/r1+(1-f)*rest) if part else rest; break
            if not part and ((s==1 and h[j]>=pt) or (s==-1 and l[j]<=pt)):
                part=True; stop=e if s==1 and e>stop or s==-1 and e<stop else stop
            if (s==1 and h[j]>=tp) or (s==-1 and l[j]<=tp):
                res=(f*k*a/r1+(1-f)*TP*a/r1) if part else TP*a/r1; break
            if part and TRAIL>0:   # nach Teilverkauf Stop nachziehen (Abstand TRAIL*ATR vom besten Kurs der Kerze)
                best=max(best,h[j]) if s==1 else min(best,l[j])
                ns=best-s*TRAIL*a
                if (s==1 and ns>stop) or (s==-1 and ns<stop): stop=ns
        if res is None: break
        out.append((jahr[i],res-cost/r1)); i=j+1
    return pd.DataFrame(out,columns=['jahr','R'])
def kz(T):
    R=T.R.values; ls=max(len(x) for x in ''.join('L' if r<0 else 'W' for r in R).split('W'))
    cum=np.cumsum(R); dd=(cum-np.maximum.accumulate(cum)).min()
    return dict(n=len(R),treff=(R>0).mean()*100,oR=R.mean(),summe=R.sum(),t=R.mean()/R.std()*np.sqrt(len(R)),serie=ls,dd=dd)
if __name__=='__main__':
    D=vorbereiten(gf.lade('xauusd')); B=vorbereiten(gf.lade_bb('xauusd'))
    rows=[]
    for SL,TP,Z,TR in itertools.product((1.0,1.5,2.0),(3.0,4.0,6.0),(12,24,48),(0.0,2.0)):
        T=sim(D,SL,TP,Z,TR); a=kz(T[T.jahr<=2019]); b=kz(T[T.jahr>=2020]); c=kz(sim(B,SL,TP,Z,TR))
        rows.append(dict(SL=SL,TP=TP,Zeit=Z,Trail=TR,A_t=a['t'],A_oR=a['oR'],A_sum=a['summe'],A_treff=a['treff'],
                         B_t=b['t'],B_oR=b['oR'],BB_t=c['t'],BB_oR=c['oR'],BB_sum=c['summe'],BB_treff=c['treff'],BB_serie=c['serie'],BB_dd=c['dd']))
    R=pd.DataFrame(rows).sort_values('A_t',ascending=False)
    R.to_csv('/home/claude/scripts/gold_ausstieg.csv',index=False)
    pd.set_option('display.width',250)
    print('Top 12 nach t in 2003-19 (Auswahl):'); print(R.head(12).round(3).to_string(index=False))
    cur=R[(R.SL==1.5)&(R.TP==4)&(R.Zeit==24)&(R.Trail==0)]; print('\nAKTUELL v1.06:'); print(cur.round(3).to_string(index=False))
    print('\nEinfluss je Stellschraube (Mittel über alle anderen): A_t | B_t | BB_t')
    for col in ('SL','TP','Zeit','Trail'): print(R.groupby(col)[['A_t','B_t','BB_t']].mean().round(2).to_string(),'\n')
