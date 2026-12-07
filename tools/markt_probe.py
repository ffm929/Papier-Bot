#!/usr/bin/env python3
"""Einmal-Test: welche Datenquellen erreicht GitHub Actions, und wie sehen die Antworten aus."""
import json, urllib.request
U = {
 "okx_taker_spot": "https://www.okx.com/api/v5/rubik/stat/taker-volume?ccy=BTC&instType=SPOT&period=5m",
 "okx_taker_perp": "https://www.okx.com/api/v5/rubik/stat/taker-volume?ccy=BTC&instType=CONTRACTS&period=5m",
 "okx_oi_hist": "https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume?ccy=BTC&period=1H",
 "okx_lsr": "https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio?ccy=BTC&period=1H",
 "okx_books_full": "https://www.okx.com/api/v5/market/books-full?instId=BTC-USDT-SWAP&sz=5000",
 "okx_candles": "https://www.okx.com/api/v5/market/history-candles?instId=BTC-USDT-SWAP&bar=1H&limit=100",
 "deribit_opts": "https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=BTC&kind=option",
 "farside": "https://farside.co.uk/btc/",
 "binance_fapi": "https://fapi.binance.com/fapi/v1/depth?symbol=BTCUSDT&limit=5",
 "bybit": "https://api.bybit.com/v5/market/orderbook?category=linear&symbol=BTCUSDT&limit=5",
 "coinbase_book": "https://api.exchange.coinbase.com/products/BTC-USD/book?level=2",
}
for k, u in U.items():
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 markt-bot"}), timeout=20)
        b = r.read()
        print("==", k, r.status, len(b))
        if k == "okx_books_full":
            d = json.loads(b)["data"][0]; print(" bids", len(d["bids"]), d["bids"][0], d["bids"][-1], " asks", len(d["asks"]), d["asks"][-1])
        elif k == "deribit_opts":
            j = json.loads(b)["result"]; print(" n", len(j), j[0])
        elif k == "farside":
            t = b.decode("utf-8", "replace"); i = t.find("Total"); print(t[i-200:i+1500].replace("\n", " ")[:1700])
        elif k == "coinbase_book":
            d = json.loads(b); print(" bids", len(d["bids"]), d["bids"][0], d["bids"][-1])
        else:
            print(b[:600].decode("utf-8", "replace"))
    except Exception as e:
        print("==", k, "FEHLER", repr(e)[:200])
