#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AgentAiNewsReddit - server locale standalone
=============================================
Legge le news da piu' fonti ogni N minuti e le passa a un panel di agenti
OpenRouter che esprimono un giudizio (rialzo/ribasso) su indici e asset di borsa.

La logica vive in api/_core.py (condivisa con la funzione serverless di Vercel).
Questo file aggiunge solo il server HTTP + lo scheduler per l'uso in locale.

Solo libreria standard di Python: nessun pip install necessario.
Avvio:  python server.py    ->  http://localhost:8765

ATTENZIONE: strumento a scopo di studio/ricerca. NON e' consulenza finanziaria.
"""

import os
import sys
import threading
from http.server import ThreadingHTTPServer

# Importa la logica condivisa (api/).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "api"))
import _core  # noqa: E402
from _handler import BaseHandler  # noqa: E402

PORT = _core.PORT
PUBLIC_DIR = _core.PUBLIC_DIR
# Solo questo computer. Con HOST=0.0.0.0 la dashboard si vede dalla rete di casa; le
# analisi e le impostazioni da altri dispositivi richiedono comunque ADMIN_PASSWORD.
HOST = os.environ.get("HOST", "127.0.0.1")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}


class Handler(BaseHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            return self._guard(self.api_state)
        if path == "/api/history":
            return self._guard(self.api_history)
        return self.serve_static(path)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/config":
            return self._guard(self.api_config)
        if path == "/api/run-now":
            return self._guard(self.api_run_now)
        return self._error(404, "Pagina non trovata.")

    def serve_static(self, path):
        full = os.path.realpath(os.path.join(PUBLIC_DIR, path.lstrip("/") or "index.html"))
        root = os.path.realpath(PUBLIC_DIR) + os.sep
        if not full.startswith(root) or not os.path.isfile(full):
            return self._error(404, "Pagina non trovata.")
        with open(full, "rb") as f:
            self._send(200, f.read(), CONTENT_TYPES.get(os.path.splitext(full)[1].lower(),
                                                        "application/octet-stream"))


def main():
    threading.Thread(target=_core.scheduler_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("=" * 60)
    print(f"  AgentAiNewsReddit attivo su:  http://localhost:{PORT}")
    print(f"  Cartella dati: {_core.DATA_DIR}")
    if not _core.config.get("openrouter_api_key"):
        print("  ⚠  Imposta la variabile d'ambiente OPENROUTER_API_KEY e riavvia.")
    print("  Strumento di studio - NON e' consulenza finanziaria.")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArresto...")
        server.shutdown()


if __name__ == "__main__":
    main()
