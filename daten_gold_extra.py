"""Holt Zusatzdaten fuer die Gold-Forschung -> daten/gold_extra/. Handelt nichts, sendet nichts.
- CFTC Commitments of Traders: Legacy (seit 1986) und Disaggregated (seit 2006), nur Gold COMEX (088691)
- SPDR Gold Shares (GLD): Tonnen-Bestand taeglich
- Termine: FOMC-Entscheide (federalreserve.gov), NFP/CPI/PPI-Veroeffentlichungen (bls.gov)
"""
import io, re, zipfile, time, urllib.request
import pandas as pd

OUT = "daten/gold_extra"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}


def hole(url, versuche=3):
    for k in range(versuche):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()
        except Exception as e:
            print("  Fehler", url, e)
            time.sleep(3 + 5 * k)
    return None


def cot():
    for art, dateien in (("legacy", ["deacot1986_2016.zip"] + [f"deacot{j}.zip" for j in range(2017, 2027)]),
                         ("disagg", ["fut_disagg_txt_hist_2006_2016.zip"] + [f"fut_disagg_txt_{j}.zip" for j in range(2017, 2027)])):
        teile = []
        for f in dateien:
            b = hole(f"https://www.cftc.gov/files/dea/history/{f}")
            if not b:
                continue
            z = zipfile.ZipFile(io.BytesIO(b))
            for n in z.namelist():
                d = pd.read_csv(z.open(n), low_memory=False)
                code = [c for c in d.columns if "CFTC_Contract_Market_Code" in c.replace(" ", "_") or c.strip() == "CFTC Contract Market Code"]
                if not code:
                    continue
                d = d[d[code[0]].astype(str).str.strip() == "088691"]
                teile.append(d)
            print(art, f, "ok")
        if teile:
            d = pd.concat(teile, ignore_index=True)
            d.to_csv(f"{OUT}/cot_{art}_gold.csv", index=False)
            print(art, len(d), "Zeilen")


def gld():
    b = hole("https://www.spdrgoldshares.com/assets/dynamic/GLD/GLD_US_archive_EN.csv")
    if b:
        open(f"{OUT}/gld_archiv.csv", "wb").write(b)
        print("GLD", len(b), "Bytes")


def fomc():
    daten = set()
    seiten = ["https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"] + \
             [f"https://www.federalreserve.gov/monetarypolicy/fomchistorical{j}.htm" for j in range(2003, 2021)]
    for u in seiten:
        b = hole(u)
        if b:
            for m in re.findall(r"monetary(\d{8})a\d?\.htm", b.decode("utf-8", "ignore")):
                daten.add(m)
        time.sleep(1)
    pd.DataFrame({"typ": "FOMC", "datum": sorted(daten)}).to_csv(f"{OUT}/termine_fomc.csv", index=False)
    print("FOMC", len(daten))


def bls():
    zeilen = []
    for typ, seite, muster in (("NFP", "empsit", r"empsit_(\d{8})\.htm"), ("CPI", "cpi", r"cpi_(\d{8})\.htm"),
                               ("PPI", "ppi", r"ppi_(\d{8})\.htm")):
        b = hole(f"https://www.bls.gov/bls/news-release/{seite}.htm")
        if b:
            for m in set(re.findall(muster, b.decode("utf-8", "ignore"))):
                zeilen.append((typ, f"{m[4:8]}{m[0:2]}{m[2:4]}"))      # MMDDYYYY -> YYYYMMDD
        print(typ, sum(1 for z in zeilen if z[0] == typ))
        time.sleep(2)
    pd.DataFrame(zeilen, columns=["typ", "datum"]).sort_values(["typ", "datum"]).to_csv(f"{OUT}/termine_bls.csv", index=False)


if __name__ == "__main__":
    import os
    os.makedirs(OUT, exist_ok=True)
    for f in (cot, gld, fomc, bls):
        try:
            f()
        except Exception as e:
            print("FEHLER", f.__name__, e)
