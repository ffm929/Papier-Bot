import pandas as pd, numpy as np, importlib.util, warnings; warnings.filterwarnings('ignore')
spec=importlib.util.spec_from_file_location('gf','gold_forschung.py'); gf=importlib.util.module_from_spec(spec); spec.loader.exec_module(gf)
spec2=importlib.util.spec_from_file_location('kz0','kerzen.py')
src=open('forschung/kerzen.py').read().split("print('=== 1)")[0]
ns={}; exec(src,ns); muster=ns['muster']

BULL=['Bull-Engulfing','Hammer (Pin unten)','Morning Star','3 Soldaten']
BEAR=['Bear-Engulfing','Shooting Star (Pin oben)','Evening Star','3 Krähen']
PAARE=[('Engulfing','Bull-Engulfing','Bear-Engulfing'),('Pin-Bar (Hammer/Star)','Hammer (Pin unten)','Shooting Star (Pin oben)'),
       ('Morning/Evening Star','Morning Star','Evening Star'),('3 Soldaten/Krähen','3 Soldaten','3 Krähen')]

def resample(d,regel):
    g=d.set_index('t').resample(regel,label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last'}).dropna().reset_index()
    return g

def merkmale(d,T):
    i=T.i.values; s=T.dir.values; t=d.t.values[i]
    out={}
    # H1: Signalkerze (i), Vorkerze (i-1), irgendeine der 3 Kerzen davor (i-3..i-1)
    M,_,_=muster(d)
    def ein(Mx,idx): return Mx[idx]
    for tf,(Mx,idxf) in {'H1 Signalkerze':(M,lambda: i),'H1 Vorkerze':(M,lambda: i-1)}.items():
        idx=idxf()
        for nm,b,r in PAARE:
            out[f'{tf}: {nm} MIT Richtung']=np.where(s==1,Mx[b][idx],Mx[r][idx])
            out[f'{tf}: {nm} GEGEN Richtung']=np.where(s==1,Mx[r][idx],Mx[b][idx])
        out[f'{tf}: Doji']=Mx['Doji'][idx]; out[f'{tf}: Inside-Bar']=Mx['Inside-Bar'][idx]
    # H4 / D1: letzte abgeschlossene Kerze vor der Signalkerze
    for tf,regel in (('H4','4h'),('D1','1D')):
        g=resample(d,regel); Mg,_,_=muster(g)
        ende=g.t.values+np.timedelta64(4 if tf=='H4' else 24,'h')
        sig_ende=t+np.timedelta64(1,'h')
        j=np.searchsorted(ende,sig_ende,side='right')-1   # letzte Kerze mit Ende <= Signal-Schluss
        ok=j>=0; j=np.clip(j,0,len(g)-1)
        for nm,b,r in PAARE:
            out[f'{tf} letzte Kerze: {nm} MIT Richtung']=ok&np.where(s==1,Mg[b][j],Mg[r][j])
            out[f'{tf} letzte Kerze: {nm} GEGEN Richtung']=ok&np.where(s==1,Mg[r][j],Mg[b][j])
        out[f'{tf} letzte Kerze: Doji']=ok&Mg['Doji'][j]; out[f'{tf} letzte Kerze: Inside-Bar']=ok&Mg['Inside-Bar'][j]
        # Farbe der letzten Kerze mit/gegen Richtung
        farbe=np.sign(g.close.values-g.open.values)[j]
        out[f'{tf} letzte Kerze: Farbe MIT Richtung']=ok&(farbe==s)
    return out

def diff(Rr,m,sel):
    x,y=Rr[sel&m],Rr[sel&~m]
    if len(x)<15: return len(x),np.nan,np.nan,np.nan
    t=(x.mean()-y.mean())/np.sqrt(x.var()/len(x)+y.var()/len(y))
    return len(x),x.mean(),y.mean(),t

res={}
for name,d,split in (('Duka',gf.lade('xauusd'),2019),('BB',gf.lade_bb('xauusd'),2022)):
    T=gf.bot_trades(d); T=T[~T.offen].reset_index(drop=True)
    F=merkmale(d,T); Rr=T.R.values; A=(T.jahr<=split).values
    for k,m in F.items():
        m=np.asarray(m,bool)
        res.setdefault(k,{})[name+'A']=diff(Rr,m,A); res[k][name+'B']=diff(Rr,m,~A)
    print(name,len(T),'Trades')

rows=[]
for k,v in res.items():
    r=[k]
    for p in ('DukaA','DukaB','BBA','BBB'):
        n,xm,ym,t=v[p]; r+= [n,t]
    rows.append(r)
df=pd.DataFrame(rows,columns=['Merkmal','n DukaA','t DukaA','n DukaB','t DukaB','n BB20-22','t BB20-22','n BB23-26','t BB23-26'])
pd.set_option('display.width',250)
print(df.round(1).to_string(index=False))
ts=df[['t DukaA','t DukaB','t BB20-22','t BB23-26']]
gleich=(np.sign(ts).nunique(axis=1)==1)&ts.notna().all(axis=1)
print('\nGleiche Richtung in allen 4 Abschnitten:'); print(df[gleich].round(1).to_string(index=False))
print('\nKandidaten (alle 4 gleich, |t|>2 in Duka A und B):'); print(df[gleich&(ts['t DukaA'].abs()>2)&(ts['t DukaB'].abs()>2)].round(1).to_string(index=False))
print('\nAnzahl Tests:',len(df),'| erwartete Zufallstreffer |t|>2 je Abschnitt ~',round(len(df)*0.046,1))
