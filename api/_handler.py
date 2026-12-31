#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rotte /api/* in comune fra le funzioni serverless di Vercel e il server locale."""

import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _core  # noqa: E402

MAX_BODY = 200_000


class BaseHandler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, code, message):
        self._send(code, {"ok": False, "error": message})

    def _guard(self, fn):
        try:
            fn()
        except _core._store.StoreError as e:
            self._error(503, str(e))
        except Exception as e:
            traceback.print_exc()
            self._error(500, f"Errore interno ({type(e).__name__}).")

    def _body(self):
        """Corpo JSON, oppure None se manca o non e' valido."""
        # Obbligare application/json impedisce ad altri siti di inviare richieste dal browser.
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                return None
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            return body if isinstance(body, dict) else None
        except ValueError:
            return None

    def _client(self):
        """(indirizzo, e' lo stesso computer)."""
        peer = self.client_address[0] if self.client_address else ""
        if _core.IS_SERVERLESS:
            return self.headers.get("x-real-ip") or peer, False
        return peer, peer in ("127.0.0.1", "::1")

    def _admin_body(self):
        """Corpo della richiesta se chi chiama e' autorizzato; altrimenti risponde e da' None."""
        body = self._body()
        if body is None:
            self._error(400, "Richiesta non valida.")
            return None
        denied = _core.check_admin(unquote(self.headers.get("X-Admin-Password") or ""), *self._client())
        if denied:
            self._error(*denied)
            return None
        return body

    # ---- rotte ----
    def api_state(self):
        _core.reload_config()
        if _core.IS_SERVERLESS:
            _core.load_state()
        self._send(200, _core.state_snapshot())

    def api_history(self):
        self._send(200, _core.read_history())

    def api_config(self):
        body = self._admin_body()
        if body is not None:
            _core.reload_config()
            self._send(200, {"ok": True, "config": _core.update_config(body)})

    def api_run_now(self):
        body = self._admin_body()
        if body is None:
            return
        _core.reload_config()
        # Senza database le impostazioni vivono solo nel browser, che le manda a ogni analisi.
        if body and not _core.store.persistent:
            _core.update_config(body)
        skipped = _core.do_run()
        if skipped:
            return self._error(409, skipped)
        self._send(200, {"ok": True, "state": _core.state_snapshot()})

    def api_cron(self):
        if not _core.check_cron(self.headers.get("Authorization")):
            return self._error(401, "Non autorizzato: imposta CRON_SECRET.")
        _core.reload_config()
        if not _core.config.get("auto_run", True):
            return self._send(200, {"ok": True, "skipped": "analisi automatica disattivata"})
        skipped = _core.do_run()
        self._send(200, {"ok": not skipped and _core.state["status"] == "ok",
                         "skipped": skipped, "error": _core.state["last_error"]})

    def log_message(self, *args):
        pass
