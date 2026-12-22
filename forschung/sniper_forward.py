# Papier-Vorwärtstest Sniper final (0,5 ATR / 12 h + Ruhe-Check) vs. v1.06 auf NEUEN BlackBull-Kerzen.
# Start: Signale ab 28.11.2026 00:00 UTC (alles davor war Backtest/Auswahl). Aufruf im Repo-Root:
#   python3 forschung/sniper_forward.py   -> schreibt forschung/sniper_forward.md
import pandas as pd, numpy as np, warnings; warnings.filterwarnings('ignore')
exec(open('forschung/gold_ausstieg.py').read().split("if __name__=='__main__':")[0])          # gf, vorbereiten, kz
src=open('forschung/beides_erhoehen.py').read()
exec(src[src.index('SL,TP,ZEIT'):src.index('def lauf(')])                                      # adx, score_teile, trade
src2=open('forschung/sniper_mehr_trades.py').read()
exec(src2[src2.index('def lauf2('):src2.index('def kz2(')])                                    # lauf2
START=pd.Timestamp('2026-11-28',tz='UTC')
import os
QUELLE=os.environ.get('QUELLE','bb')     # bb = BlackBull-Export (Laptop), duka = Dukascopy (seit 22.12.2026 automatisch samstags)
d=gf.lade('xauusd') if QUELLE=='duka' else gf.lade_bb('xauusd'); P=vorbereiten(d); S=score_teile(d,2022)
NAME={'bb':'BlackBull','duka':'Dukascopy'}[QUELLE]
ZIEL='forschung/sniper_forward_duka.md' if QUELLE=='duka' else 'forschung/sniper_forward.md'
def journal(**kw):
    sig=P['sig']; n=len(sig); frei=0; rows=[]
    for i in range(220,n-1):
        s=sig[i]
        if not s or i<frei or d.t.iloc[i]<START: continue
        sw=S['sw_lo'][i] if s==1 else S['sw_hi'][i]
        sc=int(S['ruhig_adx'][i])+int(S['kompr'][i])+int(sw)+int(S['st'][i]!=s)
        if sc<kw.get('minscore',1):
            rows.append((d.t.iloc[i],'LONG' if s==1 else 'SHORT','verworfen (heiß)',np.nan)); continue
        r=trade(P,i,x=kw.get('x',0.5),warte=kw.get('warte',12))
        if r is None:
            rows.append((d.t.iloc[i],'LONG' if s==1 else 'SHORT','Limit nicht gefüllt / offen',np.nan)); continue
        j,R=r; frei=j+1; rows.append((d.t.iloc[i],'LONG' if s==1 else 'SHORT',f'geschlossen {d.t.iloc[j]:%d.%m. %H:%M}',R))
    return pd.DataFrame(rows,columns=['Signal (UTC)','Richtung','Status','R'])
def stat(J):
    R=J.R.dropna().values
    if len(R)==0: return 'noch keine abgeschlossenen Trades'
    return f"{len(R)} Trades, Treffer {100*(R>0).mean():.0f} %, Ø {R.mean():+.3f} R, Summe {R.sum():+.1f} R, PF {R[R>0].sum()/max(1e-9,-R[R<0].sum()):.2f}"
Js=journal(); Jv=journal(minscore=0,x=0.0)
out=[f"# Sniper Papier-Vorwärtstest ({NAME}, Signale ab {START:%d.%m.%Y})",
     f"Datenstand {NAME} bis {d.t.iloc[-1]:%d.%m.%Y %H:%M} UTC. Kosten 0,20 $, Füllung auf H1 angenähert.","",
     "Erwartung laut Backtest: Sniper ~50 Trades/J, 35–40 % Treffer, Ø +0,15…+0,28 R; v1.06 ~64/J, 43 %, Ø +0,13 R.","",
     f"**Sniper:** {stat(Js)}", f"**v1.06 (gleicher Zeitraum):** {stat(Jv)}","",
     "Freigabe-Regel: ≥ 30 abgeschlossene Sniper-Trades, Ø R > 0, nicht deutlich schlechter als v1.06.","",
     "## Sniper-Journal",Js.to_markdown(index=False) if len(Js) else "_noch keine Signale_","",
     "## v1.06-Journal (Vergleich)",Jv.to_markdown(index=False) if len(Jv) else "_noch keine Signale_"]
open(ZIEL,'w').write('\n'.join(out)); print('\n'.join(out[:8]))
