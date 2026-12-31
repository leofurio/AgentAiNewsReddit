#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prezzi reali e pagella delle previsioni.

I prezzi arrivano dal grafico pubblico di Yahoo Finance: e' un'interfaccia non
ufficiale, adatta a uso personale e di studio, e puo' cambiare o limitare le richieste.
"""

import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HORIZONS = (1, 5)          # sedute dopo cui si verifica la previsione
MIN_SAMPLE = 30            # sotto questa soglia la percentuale dice poco
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

SYMBOLS = {
    "s&p 500": "^GSPC", "nasdaq 100": "^NDX", "dow jones": "^DJI", "ftse mib": "FTSEMIB.MI",
    "euro stoxx 50": "^STOXX50E", "dax": "^GDAXI", "ftse 100": "^FTSE", "cac 40": "^FCHI",
    "nikkei 225": "^N225", "brent crude oil": "BZ=F", "brent": "BZ=F", "wti": "CL=F",
    "gold (xau/usd)": "GC=F", "gold": "GC=F", "oro": "GC=F", "silver": "SI=F",
    "bitcoin": "BTC-USD", "ethereum": "ETH-USD", "eur/usd": "EURUSD=X",
    "intesa sanpaolo": "ISP.MI", "unicredit": "UCG.MI", "enel": "ENEL.MI", "eni": "ENI.MI",
    "ferrari": "RACE.MI", "generali": "G.MI", "stellantis": "STLAM.MI", "leonardo": "LDO.MI",
    "stmicroelectronics": "STMMI.MI", "poste italiane": "PST.MI", "prysmian": "PRY.MI",
    "terna": "TRN.MI", "snam": "SRG.MI", "moncler": "MONC.MI",
}


def parse_asset(text):
    """'Nome | SIMBOLO' oppure solo 'Nome' se e' fra quelli noti."""
    name, _, symbol = str(text).partition("|")
    name, symbol = name.strip(), symbol.strip().upper()
    return name, symbol or SYMBOLS.get(name.lower(), "")


def is_equity(symbol):
    """Indici e azioni (non valute, materie prime o cripto): contano per il bias di mercato."""
    return bool(symbol) and not re.search(r"(=F|=X|-USD|-EUR)$", symbol)


def fetch_price(symbol):
    """{'price', 'bars': [[data, chiusura], ...]} con sole sedute concluse."""
    last = None
    for host in ("query1", "query2"):
        url = (f"https://{host}.finance.yahoo.com/v8/finance/chart/"
               f"{urllib.parse.quote(symbol, safe='')}?range=1y&interval=1d")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                return parse_chart(json.loads(resp.read().decode("utf-8")), time.time())
        except Exception as e:
            last = e
    raise RuntimeError(f"prezzo di {symbol} non disponibile ({last})")


def parse_chart(payload, now):
    res = payload["chart"]["result"][0]
    meta = res["meta"]
    offset = meta.get("gmtoffset") or 0
    closes = res["indicators"]["quote"][0]["close"]
    day = lambda ts: datetime.fromtimestamp(ts + offset, timezone.utc).strftime("%Y-%m-%d")
    bars = {}
    for ts, close in zip(res.get("timestamp") or [], closes):
        if close is not None:
            bars[day(ts)] = round(float(close), 6)
    # la barra della seduta ancora aperta non e' una chiusura
    end = ((meta.get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
    today = day(now)
    if not end or day(end) != today or now < end:
        bars.pop(today, None)
    bars = sorted(bars.items())
    if not bars:
        raise ValueError("nessuna chiusura")
    price = meta.get("regularMarketPrice") or bars[-1][1]
    return {"price": round(float(price), 6), "currency": meta.get("currency", ""),
            "bars": [list(b) for b in bars]}


def fetch_all(assets, log):
    """assets: lista di (nome, simbolo). Restituisce {nome: dati}; chi fallisce manca."""
    todo = [(n, s) for n, s in assets if s]
    for n, s in assets:
        if not s:
            log(f"  {n}: simbolo sconosciuto, scrivilo come 'Nome | SIMBOLO' per avere i prezzi")
    out = {}
    if not todo:
        return out

    def one(item):
        try:
            return item[0], dict(fetch_price(item[1]), symbol=item[1])
        except Exception as e:
            log(f"  {item[0]}: {e}")
            return item[0], None

    with ThreadPoolExecutor(max_workers=4) as ex:
        for name, data in ex.map(one, todo):
            if data:
                out[name] = data
    return out


def change(data, sessions):
    """Variazione % fra l'ultimo prezzo e la chiusura di `sessions` sedute prima."""
    bars = data["bars"]
    # se il prezzo e' proprio l'ultima chiusura, il confronto parte da quella precedente
    back = sessions + (1 if bars[-1][1] == data["price"] else 0)
    if len(bars) < back:
        return None
    return round((data["price"] / bars[-back][1] - 1) * 100, 2)


def make_predictions(consensus, prices, ts):
    items = []
    for c in consensus:
        p = prices.get(c["asset"])
        if not p or not c["breakdown"]:
            continue
        items.append({
            "asset": c["asset"], "symbol": p["symbol"], "direction": c["direction"],
            "confidence": c["confidence"], "entry": p["price"], "base_date": p["bars"][-1][0],
            "agents": {b["agent"]: b["direction"] for b in c["breakdown"]}, "results": {},
        })
    return {"ts": ts, "items": items}


def evaluate(record, bars_by_symbol):
    """Aggiunge i risultati ormai noti. True se il record e' cambiato."""
    changed = False
    for it in record["items"]:
        bars = bars_by_symbol.get(it["symbol"], [])
        if not bars or bars[0][0] > it["base_date"]:
            continue   # i prezzi non coprono la partenza: la "prima" chiusura sarebbe sbagliata
        later = [b for b in bars if b[0] > it["base_date"]]
        for h in HORIZONS:
            if str(h) not in it["results"] and len(later) >= h:
                date, close = later[h - 1]
                it["results"][str(h)] = {"date": date, "price": close,
                                         "ret": round((close / it["entry"] - 1) * 100, 3)}
                changed = True
    return changed


def pending_symbols(records):
    return {it["symbol"] for r in records for it in r["items"]
            if any(str(h) not in it["results"] for h in HORIZONS)}


def _tally(pairs):
    """pairs: (direzione, rendimento %). I 'neutral' non sono scommesse: solo contati."""
    bets = [(d, r) for d, r in pairs if d in ("up", "down")]
    n = len(bets)
    out = {"n": n, "neutral": len(pairs) - n}
    if n:
        out["hit"] = round(100 * sum((r > 0) if d == "up" else (r < 0) for d, r in bets) / n, 1)
        out["always_up"] = round(100 * sum(r > 0 for _, r in bets) / n, 1)
        out["avg_ret"] = round(sum(r if d == "up" else -r for d, r in bets) / n, 3)
        out["avg_up"] = round(sum(r for _, r in bets) / n, 3)
    return out


def scorecard(records):
    out = {"days": len(records), "min_sample": MIN_SAMPLE, "horizons": {}}
    for h in HORIZONS:
        total, agents, assets = [], {}, {}
        for rec in records:
            for it in rec["items"]:
                res = it["results"].get(str(h))
                if not res:
                    continue
                total.append((it["direction"], res["ret"]))
                assets.setdefault(it["asset"], []).append((it["direction"], res["ret"]))
                for name, d in it["agents"].items():
                    agents.setdefault(name, []).append((d, res["ret"]))
        out["horizons"][str(h)] = {
            "total": _tally(total),
            "agents": {k: _tally(v) for k, v in agents.items()},
            "assets": {k: _tally(v) for k, v in assets.items()},
        }
    return out
