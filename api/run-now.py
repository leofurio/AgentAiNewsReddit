#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""POST /api/run-now - esegue un'analisi e restituisce il risultato (richiede la password)."""

import os
import sys

# Queste funzioni girano solo su Vercel: forza i tempi serverless prima di importare _core.
os.environ.setdefault("AGENT_SERVERLESS", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _handler import BaseHandler  # noqa: E402


class handler(BaseHandler):
    def do_POST(self):
        self._guard(self.api_run_now)
