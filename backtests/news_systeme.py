"""News-Systeme jenseits der ersten Minuten (EURUSD M1, alle Termine aus news_kalender_alle.csv).
A Vorlauf: Bewegung T-60..T-1 vs. Reaktion; Trade nach der News, wenn Reaktion GEGEN den Vorlauf laeuft (Ueberraschung gegen Positionierung).
B Rest des Tages: Richtung T..T+60, Einstieg T+60, Ausstieg 22:55 Serverzeit (mit/gegen).
C Grosse Ueberraschung (|Score|>=2): Richtung laut Score, Einstieg T+60, halten 1/3/5 Tage (Schluss 22:55).
D Spannen-Ausbruch: Hoch/Tief T..T+30, Ausbruch bis T+240, Stop Gegenseite, Ziel 1R, sonst Ausstieg T+240.
Kosten 1,5 Pips je Trade. tr = 2020-07..2023-12, bl = 2024..2026."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/papier-bot/backtests")
from news_alle_m1 import termine
P = 1e-4; K = 1.5
df = pd.read_pickle("/home/claude/m1.pkl").set_index("t")
c, o, h, l = df.close, df.open, df.high, df.low
te = termine(pd.read_csv("/home/claude/papier-bot/backtests/news_kalender_alle.csv", parse_dates=["server"]))
te = te[(te.server >= "2020-07-01") & (te.server < "2026-11-15")]
idx = df.index
def at(t):  # letzter Kurs <= t
    i = idx.searchsorted(t, side="right") - 1
    return idx[i] if i >= 0 else None
R = {k: [] for k in ["A_mit_vorlauf", "A_gegen_vorlauf", "B_mit", "B_gegen", "C1", "C3", "C5", "D"]}
for _, r in te.iterrows():
    T = r.server; bl = T >= pd.Timestamp("2024-01-01")
    pts = [T - pd.Timedelta(minutes=60), T - pd.Timedelta(minutes=1), T + pd.Timedelta(minutes=5), T + pd.Timedelta(minutes=60)]
    if not all(p in idx for p in pts): continue
    pre = c[pts[1]] - c[pts[0]]; re5 = c[pts[2]] - c[pts[1]]; re60 = c[pts[3]] - c[pts[1]]
    e = o[pts[2] + pd.Timedelta(minutes=1)] if pts[2] + pd.Timedelta(minutes=1) in idx else None
    # A: Einstieg T+6, Ausstieg T+120, Richtung der Reaktion; getrennt nach Vorlauf gleich/entgegen
    x = at(T + pd.Timedelta(minutes=120))
    if e is not None and x is not None and abs(pre) > 3 * P and abs(re5) > 3 * P:
        d = np.sign(re5); pnl = (c[x] - e) * d / P - K
        R["A_mit_vorlauf" if np.sign(pre) == d else "A_gegen_vorlauf"].append((r.typ, bl, pnl))
    # B: Rest des Tages
    ende = T.normalize() + pd.Timedelta(hours=22, minutes=55)
    xe = at(ende)
    if xe is not None and xe > pts[3]:
        d = np.sign(re60) or 1; pnl = (c[xe] - o[pts[3]]) * d / P
        R["B_mit"].append((r.typ, bl, pnl - K)); R["B_gegen"].append((r.typ, bl, -pnl - K))
    # C: grosse Ueberraschung, Tage
    if abs(r.score) >= 2:
        d = -1 if r.score > 0 else 1
        for n in (1, 3, 5):
            xd = at(T.normalize() + pd.Timedelta(days=n, hours=22, minutes=55))
            if xd is not None and xd > pts[3]:
                R[f"C{n}"].append((r.typ, bl, (c[xd] - o[pts[3]]) * d / P - K))
    # D: Ausbruch aus 30-Min-Spanne
    w = df.loc[T:T + pd.Timedelta(minutes=29)]
    if len(w) > 20:
        hi, lo = w.high.max(), w.low.min(); rng = hi - lo
        if rng > 5 * P:
            nach = df.loc[T + pd.Timedelta(minutes=30):T + pd.Timedelta(minutes=240)]
            pnl = None
            for t2, b in nach.iterrows():
                if pnl is None and b.high > hi: d, ein, sl, tp, st = 1, hi, lo, hi + rng, t2; pnl = "offen"
                elif pnl is None and b.low < lo: d, ein, sl, tp, st = -1, lo, hi, lo - rng, t2; pnl = "offen"
                if pnl == "offen" and t2 > st:
                    if (d > 0 and b.low <= sl) or (d < 0 and b.high >= sl): pnl = (sl - ein) * d / P; break
                    if (d > 0 and b.high >= tp) or (d < 0 and b.low <= tp): pnl = (tp - ein) * d / P; break
            if pnl == "offen": pnl = (nach.close.iloc[-1] - ein) * d / P
            if pnl is not None: R["D"].append((r.typ, bl, pnl - K - 0.5))
def s(v):
    v = np.array(v); 
    return f"n={len(v):4d} Ø={v.mean():6.1f} t={v.mean()/(v.std(ddof=1)/np.sqrt(len(v))):5.2f} Tr={(v>0).mean()*100:3.0f}%" if len(v) > 2 else f"n={len(v)}"
rows = []
for k, v in R.items():
    d = pd.DataFrame(v, columns=["typ", "blind", "pips"])
    print(f"{k:16s} Training {s(d[~d.blind].pips)} | blind {s(d[d.blind].pips)}")
    rows.append(d.assign(system=k))
alle = pd.concat(rows); alle.to_csv("news_systeme.csv", index=False)
print("\nBeste Termin/System-Kombis im Training (n>=15), wie liefen sie blind?")
g = alle.groupby(["system", "typ", "blind"]).pips.agg(["mean", "count"]).unstack("blind")
g.columns = ["tr_mean", "bl_mean", "tr_n", "bl_n"]
g = g[(g.tr_n >= 15)].sort_values("tr_mean", ascending=False).head(10).round(1)
print(g.to_string())
