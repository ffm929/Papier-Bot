# Sniper-Variante: mehr Trades bei Ø R >= +0,15? – 28.11.2026
exec(open('forschung/beides_erhoehen.py').read().split("for name,d,split in DS:\n    P=vorbereiten(d); S=score_teile")[0])
def lauf2(P,S,minscore=1,x=0.5,warte=6,hybrid=False):
    sig=P['sig']; n=len(sig); frei=0; out=[]
    for i in range(220,n-1):
        s=sig[i]
        if not s or i<frei: continue
        sw=S['sw_lo'][i] if s==1 else S['sw_hi'][i]
        sc=int(S['ruhig_adx'][i])+int(S['kompr'][i])+int(sw)+int(S['st'][i]!=s)
        if sc<minscore: continue
        xx=0.0 if (hybrid and sw) else x
        r=trade(P,i,x=xx,warte=warte)
        if r is None: continue
        j,R=r; frei=j+1; out.append((P['jahr'][i],R))
    return pd.DataFrame(out,columns=['jahr','R'])
def kz2(T,split,jahre):
    R=T.R.values; ser=max(len(x) for x in ''.join('L' if r<0 else 'W' for r in R).split('W'))
    cum=np.cumsum(R); dd=(cum-np.maximum.accumulate(cum)).min()
    tA=T[T.jahr<=split].R; tB=T[T.jahr>split].R
    t=lambda x:x.mean()/x.std()*np.sqrt(len(x))
    return f"{len(R)/jahre:5.0f}/J {100*(R>0).mean():3.0f}% ØR {R.mean():+.3f} PF {R[R>0].sum()/-R[R<0].sum():.2f} Serie {ser:2d} DD {dd:5.1f} | ØR A {tA.mean():+.3f} t {t(tA):+.2f} | B {tB.mean():+.3f} t {t(tB):+.2f}"
V=[('v1.06 (Markt, kein Check)',dict(minscore=0,x=0.0)),
   ('Sniper 0,5/6h + Ruhe-Check (Basis)',dict()),
   ('Sniper 0,5/6h OHNE Ruhe-Check',dict(minscore=0)),
   ('Sniper 0,25/6h + Ruhe-Check',dict(x=0.25)),
   ('Sniper 0,5/12h + Ruhe-Check',dict(warte=12)),
   ('Sniper 0,4/8h + Ruhe-Check',dict(x=0.4,warte=8)),
   ('Hybrid: Markt bei Sweep, sonst 0,5/6h',dict(hybrid=True)),
   ('Hybrid: Markt bei Sweep, sonst 0,25/6h',dict(hybrid=True,x=0.25))]
for name,d,split in DS:
    P=vorbereiten(d); S=score_teile(d,split)
    jahre=(d.t.iloc[-1]-d.t.iloc[220]).days/365.25
    print(f'\n===== {name} ({jahre:.1f} J, A bis {split}) =====')
    for lab,kw in V: print(f' {lab:40s}',kz2(lauf2(P,S,**kw),split,jahre))
