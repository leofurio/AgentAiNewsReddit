"""Test dell'app senza rete. Avvio: python -m unittest discover tests"""
import http.client
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "api"), os.path.join(ROOT, "tests")]
from fakes import DAY, FakeNet  # noqa: E402

MODULES = ("_core", "_store", "_prices", "_handler", "state", "run-now", "config", "cron", "server")
REDIS = {"KV_REST_API_URL": "https://redis.test", "KV_REST_API_TOKEN": "t"}


class Base(unittest.TestCase):
    env = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.net = FakeNet()
        clean = {"PATH": os.environ.get("PATH", ""), "DATA_DIR": self.tmp.name, "OPENROUTER_API_KEY": "k",
                 "FALLBACK_MODELS": "a:free,b:free,c:free", "OPENROUTER_MODEL": "main:free"}
        for p in (mock.patch.dict(os.environ, {**clean, **self.env}, clear=True),
                  mock.patch("urllib.request.urlopen", self.net.urlopen), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        self.fresh()

    def fresh(self):
        """Processo nuovo: reimporta i moduli (come un'istanza fredda di Vercel)."""
        for m in MODULES:
            sys.modules.pop(m, None)
        self.core = importlib.import_module("_core")
        self.core.RETRY_PAUSE = 0

    def tomorrow(self, days=1):
        self.net.now += days * DAY


class Pipeline(Base):
    def test_run_completa(self):
        self.assertIsNone(self.core.do_run())
        s = self.core.state
        self.assertEqual((s["status"], s["last_error"]), ("ok", None))
        self.assertEqual(len(s["agent_reports"]), 3)
        self.assertEqual(s["consensus"][0]["confidence"], 60)
        self.assertEqual(s["market_bias"]["direction"], "up")
        titles = [n["title"] for n in s["news"]]
        self.assertFalse([t for t in titles if "vecchia" in t])
        self.assertTrue([t for t in titles if "don't" in t])
        self.assertFalse([n for n in s["news"] if n["url"].startswith("java")])
        self.assertIn("Powell speaks", self.net.prompts[0])
        self.assertRegex(self.net.prompts[-1], r"S&P 500: ultimo .*5 sedute [+-]")
        self.assertRegex(self.net.prompts[-1], r"Oggi e' \d{4}-")

    def test_agenti_usano_modelli_diversi(self):
        self.core.do_run()
        self.assertEqual({r["model"] for r in self.core.state["agent_reports"]}, {"main:free", "a:free", "b:free"})

    def test_modello_ritirato_passa_alla_riserva(self):
        self.net.dead = {"main:free"}
        self.core.do_run()
        self.assertEqual(self.core.state["status"], "ok")
        self.assertEqual(self.net.models.count("main:free"), 1)
        self.assertEqual({r["model"] for r in self.core.state["agent_reports"]}, {"a:free", "b:free", "c:free"})

    def test_modelli_sovraccarichi_vengono_riprovati(self):
        self.net.busy = {m: 4 for m in ("main:free", "a:free", "b:free", "c:free")}
        self.core.do_run()
        self.assertEqual((self.core.state["status"], len(self.core.state["agent_reports"])), ("ok", 3))

    def test_limite_giornaliero_di_openrouter_ferma_subito(self):
        with mock.patch.object(self.core, "_post_llm", side_effect=self.core.DailyLimit("finite")) as post:
            self.core.do_run()
        self.assertEqual(post.call_count, 4)
        self.assertEqual(self.core.state["status"], "error")

    def test_risposta_parziale_scartata(self):
        self.net.partial = {"main:free", "b:free"}
        self.core.do_run()
        self.assertEqual({len(r["votes"]) for r in self.core.state["agent_reports"]}, {15})

    def test_analisi_completa_sostituisce_quella_parziale(self):
        real = self.core.run_analyst
        def broken(agent, i, *a):
            if i:
                raise RuntimeError("giu'")
            return real(agent, i, *a)
        votes = lambda: {len(it["agents"]) for r in self.core.store.hash_all("predictions").values() for it in r["items"]}
        with mock.patch.object(self.core, "run_analyst", broken):
            self.core.do_run()
        self.assertEqual(votes(), {1})
        self.assertEqual(self.core.state["consensus"][0]["confidence"], 20)
        self.core.do_run()
        self.assertEqual(votes(), {3})

    def test_modello_senza_response_format(self):
        self.net.no_json = {"main:free", "a:free", "b:free"}
        self.core.do_run()
        self.assertEqual(len(self.core.state["agent_reports"]), 3)

    def test_tutti_i_modelli_falliti_e_un_errore_e_tiene_i_risultati(self):
        self.core.do_run()
        self.net.dead = {"main:free", "a:free", "b:free", "c:free"}
        self.core.do_run()
        s = self.core.state
        self.assertEqual(s["status"], "error")
        self.assertTrue(s["consensus"])
        self.fresh()
        self.core.load_state()
        self.assertEqual(self.core.state["status"], "error")

    def test_risposte_strane_non_bloccano(self):
        for text in ('{"relevant":null,"assets":null}', "[]", "ciao", '{"assets":[1,null,{"id":"x"}],"relevant":[1,null]}'):
            self.net.answer = lambda p, t=text: t
            self.core.do_run()
            self.assertEqual(self.core.state["status"], "error", text)

    def test_tetto_giornaliero(self):
        self.core.MAX_LLM_CALLS_PER_DAY = 5
        self.assertIsNone(self.core.do_run())
        self.assertIn("tetto", self.core.do_run())
        self.assertEqual(len(self.net.models), 4)

    def test_risposta_bloccata_rispetta_il_tempo_totale(self):
        class Stalled:
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: None
            read = lambda s: time.sleep(20)
        self.core._deadline[0] = time.monotonic() + 5.2
        start = time.monotonic()
        with mock.patch("urllib.request.urlopen", lambda *a, **k: Stalled()), self.assertRaises(TimeoutError):
            self.core._post_llm({})
        self.assertLess(time.monotonic() - start, 7)

    def test_avviso_quando_cambia(self):
        self.core.do_run()
        self.assertEqual(self.core.store.last("alerts", 9), [])
        self.net.direction = "down"
        self.core.do_run()
        alerts = self.core.store.last("alerts", 99)
        self.assertEqual(len(alerts), 15)
        self.assertEqual((alerts[0]["from"], alerts[0]["to"]), ("up", "down"))


class Logic(Base):
    def rep(self, name, d, c):
        return {"name": name, "votes": {"X": {"direction": d, "confidence": c, "rationale": ""}}}

    def test_consenso_riflette_la_confidenza(self):
        agg = lambda *r: self.core.aggregate(list(r), ["X"])[0]
        weak = agg(self.rep("a", "up", 20), self.rep("b", "neutral", 90), self.rep("c", "neutral", 90))
        self.assertEqual((weak["direction"], weak["confidence"]), ("neutral", 7))
        self.assertEqual(agg(*[self.rep(n, "up", 10) for n in "abc"])["direction"], "neutral")
        self.assertEqual(agg(*[self.rep(n, "down", 80) for n in "abc"])["confidence"], 80)

    def test_bias_ignora_oro_e_petrolio(self):
        c = [{"asset": a, "score": s, "breakdown": [1]} for a, s in (("Oro", .8), ("Petrolio", .8), ("S&P", -.8))]
        bias = self.core.market_bias(c, [("Oro", "GC=F"), ("Petrolio", "BZ=F"), ("S&P", "^GSPC")])
        self.assertEqual((bias["direction"], bias["based_on"]), ("down", 1))

    def test_voti_abbinati_solo_per_numero_o_nome_esatto(self):
        v = self.core.parse_votes({"assets": [{"asset": "", "direction": "up"},
                                              {"asset": "Nasdaq Composite", "direction": "up"},
                                              {"asset": "dax", "direction": "down"}, {"id": 0, "direction": "up"}]},
                                  ["Nasdaq 100", "DAX"])
        self.assertEqual(list(v), ["DAX"])

    def test_config_pulita(self):
        c = self.core.clean_config({"sources": [
            {"name": "r", "url": "https://www.reddit.com/r/x.json"}, {"name": "f", "url": "file:///etc/passwd"},
            {"name": "w", "url": "https://feeds.a.dj.com/rss/RSSWorldNews.xml"}], "interval_minutes": "x", "altro": 1})
        self.assertEqual([s["url"] for s in c["sources"]], ["https://feeds.content.dowjones.io/public/rss/RSSWorldNews"])
        self.assertEqual(c["interval_minutes"], 180)
        self.assertNotIn("altro", c)

    def test_chiave_mai_esposta_ne_modificabile(self):
        self.core.update_config({"openrouter_api_key": "ladro"})
        self.assertEqual(self.core.config["openrouter_api_key"], "k")
        self.assertNotIn("openrouter_api_key", self.core.public_config())


class Scorecard(Base):
    def test_seduta_aperta_non_e_una_chiusura(self):
        p = self.core._prices
        chart = self.net.chart("X")
        end = chart["chart"]["result"][0]["meta"]["currentTradingPeriod"]["regular"]["end"]
        self.assertEqual(len(p.parse_chart(chart, end - 60)["bars"]), 62)
        self.assertEqual(len(p.parse_chart(chart, end)["bars"]), 63)

    def test_conti(self):
        p = self.core._prices
        def rec(d, entry):
            return {"items": [{"asset": "X", "symbol": "X", "direction": d, "entry": entry, "base_date": "2026-01-01",
                               "agents": {"a": "up", "b": "neutral"}, "results": {}}]}
        recs = [rec("up", 100), rec("down", 100), rec("neutral", 100)]
        bars = {"X": [["2026-01-01", 90], ["2026-01-02", 110], ["2026-01-05", 120]]}
        self.assertTrue(all(p.evaluate(r, bars) for r in recs))
        self.assertFalse(p.evaluate(recs[0], bars))
        t = p.scorecard(recs)["horizons"]["1"]
        self.assertEqual(t["total"], {"n": 2, "neutral": 1, "hit": 50.0, "always_up": 100.0, "avg_ret": 0.0, "avg_up": 10.0})
        self.assertEqual(t["agents"]["b"], {"n": 0, "neutral": 3})
        self.assertEqual(p.scorecard(recs)["horizons"]["5"]["total"]["n"], 0)

    def test_prezzi_che_non_coprono_la_partenza(self):
        rec = {"items": [{"asset": "X", "symbol": "X", "direction": "up", "entry": 100,
                          "base_date": "2026-01-01", "agents": {}, "results": {}}]}
        self.assertFalse(self.core._prices.evaluate(rec, {"X": [["2026-10-01", 200], ["2026-10-02", 210]]}))
        self.assertEqual(rec["items"][0]["results"], {})

    def test_verifica_nei_giorni_dopo(self):
        clock = lambda: self.net.now
        with mock.patch("_prices.time.time", clock), mock.patch("_core.today", lambda: str(int(clock() // DAY))):
            self.core.do_run()
            self.core.do_run()   # la seconda analisi del giorno non conta
            self.assertEqual(len(self.core.store.hash_all("predictions")), 1)
            self.tomorrow()
            self.core.update_config({"assets": ["DAX"]})   # anche gli asset tolti vengono verificati
            self.core.do_run()
        t = self.core.state["scorecard"]["horizons"]["1"]["total"]
        self.assertEqual(t["n"], 15)


class Redis(Base):
    env = {**REDIS, "AGENT_SERVERLESS": "1", "ADMIN_PASSWORD": "pàss", "CRON_SECRET": "segreto"}

    def test_tutto_resta_fra_istanze(self):
        self.core.update_config({"assets": ["DAX"]})
        self.assertIsNone(self.core.do_run())
        self.fresh()
        self.assertEqual(self.core.config["assets"], ["DAX"])
        self.core.load_state()
        self.assertEqual(self.core.state["consensus"][0]["asset"], "DAX")
        self.assertEqual(len(self.core.read_history()), 1)
        self.assertTrue(self.core.state_snapshot()["persistent"])
        self.assertNotIn('"k"', json.dumps(self.net.redis))
        self.assertNotIn("agentnews:production:runlock", self.net.redis)

    def test_blocco_fra_istanze(self):
        self.net.redis["agentnews:production:runlock"] = "altra"
        self.assertIn("in corso", self.core.do_run())
        self.assertEqual(self.net.redis["agentnews:production:runlock"], "altra")


class Http(Base):
    env = {**REDIS, "AGENT_SERVERLESS": "1", "ADMIN_PASSWORD": "pàss", "CRON_SECRET": "segreto"}

    def call(self, module, method="POST", body="{}", **headers):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), importlib.import_module(module).handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20)
            h = {"Content-Type": "application/json"} if method == "POST" else {}
            c.request(method, "/", body if method == "POST" else None, {**h, **{k.replace("_", "-"): v for k, v in headers.items()}})
            r = c.getresponse()
            data = r.read()
            return r.status, json.loads(data) if r.status != 501 else None
        finally:
            srv.shutdown()
            srv.server_close()

    def test_run_now_richiede_password(self):
        self.assertEqual(self.call("run-now")[0], 401)
        self.assertEqual(self.call("run-now", X_Admin_Password="no")[0], 401)
        self.assertEqual(self.call("run-now", method="GET")[0], 501)
        self.assertEqual(self.net.models, [])
        code, data = self.call("run-now", X_Admin_Password="p%C3%A0ss")
        self.assertEqual((code, data["state"]["status"]), (200, "ok"))

    def test_troppi_tentativi(self):
        for _ in range(10):
            self.call("config", X_Admin_Password="no")
        self.assertEqual(self.call("config", X_Admin_Password="p%C3%A0ss")[0], 429)

    def test_senza_password_configurata_resta_chiuso(self):
        del os.environ["ADMIN_PASSWORD"]
        self.assertEqual(self.call("run-now")[0], 503)

    def test_richiesta_da_altro_sito(self):
        self.assertEqual(self.call("run-now", X_Admin_Password="p%C3%A0ss", Content_Type="text/plain")[0], 400)

    def test_cron(self):
        self.assertEqual(self.call("cron", "GET")[0], 401)
        code, data = self.call("cron", "GET", Authorization="Bearer segreto")
        self.assertEqual((code, data["ok"]), (200, True))
        del os.environ["CRON_SECRET"]
        self.assertEqual(self.call("cron", "GET", Authorization="Bearer ")[0], 401)

    def test_state_pubblico_senza_chiave(self):
        code, data = self.call("state", "GET")
        self.assertEqual(code, 200)
        self.assertNotIn("openrouter_api_key", data["config"])


if __name__ == "__main__":
    unittest.main()
