"""Internet finto per i test: feed, prezzi, OpenRouter, Redis. Nessuna chiamata reale."""
import io
import json
import math
import re
import time
import urllib.error
import urllib.parse
from email.utils import formatdate

DAY = 86400


class FakeNet:
    def __init__(self):
        self.now = time.time()
        self.dead = set()          # modelli ritirati
        self.busy = {}             # modello -> quanti 429 dare prima di rispondere
        self.partial = set()       # modelli che votano un solo asset
        self.no_json = set()       # modelli che rifiutano response_format
        self.models = []           # modelli chiamati, in ordine
        self.prompts = []
        self.answer = None         # funzione (prompt) -> testo, per risposte strane
        self.direction = "up"
        self.redis = {}
        self.last_change = 0.0

    def urlopen(self, req, timeout=None, context=None):
        url = req if isinstance(req, str) else req.full_url
        if "openrouter.ai" in url:
            return self._llm(req)
        if "finance.yahoo.com" in url:
            return self._reply(self.chart(urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])))
        if "redis.test" in url:
            return self._reply({"result": self._redis(json.loads(req.data))})
        return io.BytesIO(self.feed(url))

    @staticmethod
    def _reply(obj):
        return io.BytesIO(b"   " + json.dumps(obj).encode())

    def feed(self, url):
        fresh, old = formatdate(self.now - 3600), formatdate(self.now - 40 * DAY)
        tag = re.sub(r"\W+", " ", url)[-24:]
        return f"""<rss><channel>
          <item><title>Fed holds rates, markets don&amp;#39;t move {tag}</title><link>https://example.com/a</link>
            <pubDate>{fresh}</pubDate><description>&lt;p&gt;Powell speaks&lt;/p&gt;</description></item>
          <item><title>Link cattivo {tag}</title><link>javascript:alert(1)</link><pubDate>{fresh}</pubDate></item>
          <item><title>Notizia vecchia {tag}</title><link>https://example.com/c</link><pubDate>{old}</pubDate></item>
        </channel></rss>""".encode()

    def chart(self, symbol):
        midnight = self.now - self.now % DAY
        seed = sum(map(ord, symbol))
        stamps = [midnight - DAY * i for i in range(62, -1, -1)]
        closes = [100 + seed % 50 + 8 * math.sin((i + seed) / 7) + i * .1 for i in range(63)]
        closes[-1] *= 1 + self.last_change
        return {"chart": {"result": [{"meta": {
            "currency": "EUR", "gmtoffset": 0, "regularMarketPrice": closes[-1],
            "currentTradingPeriod": {"regular": {"end": midnight + DAY - 1}}},
            "timestamp": stamps, "indicators": {"quote": [{"close": closes}]}}]}}

    def _llm(self, req):
        body = json.loads(req.data)
        model, prompt = body["model"], body["messages"][1]["content"]
        self.models.append(model)
        self.prompts.append(prompt)
        fail = lambda code, msg: urllib.error.HTTPError(req.full_url, code, msg, {}, io.BytesIO(msg.encode()))
        if model in self.dead:
            raise fail(404, "No endpoints found for " + model)
        if self.busy.get(model, 0) > 0:
            self.busy[model] -= 1
            raise fail(429, "Provider returned error")
        if model in self.no_json and "response_format" in body:
            raise fail(400, "response_format not supported")
        if self.answer:
            text = self.answer(prompt)
        elif "Notizie numerate" in prompt:
            text = json.dumps({"macro_summary": "Mercati in attesa della Fed.",
                               "relevant": [{"id": 1, "why": "tassi", "impact": "high"}, {"id": 999}]})
        else:
            ids = re.findall(r"^(\d+)\. ", prompt, re.M)
            if model in self.partial:
                ids = ids[:1]
            text = json.dumps({"overall_sentiment": "risk-on", "comment": "Sintesi", "assets": [
                {"id": int(i), "direction": self.direction, "confidence": 60, "rationale": "motivo"} for i in ids]})
        return self._reply({"choices": [{"message": {"content": text}}]})

    def _redis(self, cmd):
        op, d = cmd[0], self.redis
        key = cmd[1]
        if op == "MGET":
            return [d.get(k) for k in cmd[1:]]
        if op == "GET":
            return d.get(key)
        if op == "SET":
            if "NX" in cmd and key in d:
                return None
            d[key] = cmd[2]
            return "OK"
        if op == "DEL":
            return int(d.pop(key, None) is not None)
        if op == "INCR":
            d[key] = str(int(d.get(key, 0)) + 1)
            return int(d[key])
        if op == "EXPIRE":
            return 1
        if op == "LPUSH":
            d.setdefault(key, []).insert(0, cmd[2])
            return len(d[key])
        if op == "LTRIM":
            d[key] = d[key][int(cmd[2]):int(cmd[3]) + 1]
            return "OK"
        if op == "LRANGE":
            return d.get(key, [])[int(cmd[2]):int(cmd[3]) + 1]
        if op == "HGETALL":
            return [x for kv in d.get(key, {}).items() for x in kv]
        if op in ("HSET", "HSETNX"):
            h = d.setdefault(key, {})
            if op == "HSETNX" and cmd[2] in h:
                return 0
            h[cmd[2]] = cmd[3]
            return 1
        if op == "HDEL":
            return int(d.get(key, {}).pop(cmd[2], None) is not None)
        raise AssertionError(op)
