#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GET /api/cron - analisi giornaliera lanciata da Vercel Cron (richiede CRON_SECRET)."""

import os
import sys

# Queste funzioni girano solo su Vercel: forza i tempi serverless prima di importare _core.
os.environ.setdefault("AGENT_SERVERLESS", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _handler import BaseHandler  # noqa: E402


class handler(BaseHandler):
    def do_GET(self):
        self._guard(self.api_cron)
