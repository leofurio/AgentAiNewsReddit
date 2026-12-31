#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GET /api/state - stato corrente e impostazioni pubbliche."""

import os
import sys

# Queste funzioni girano solo su Vercel: forza i tempi serverless prima di importare _core.
os.environ.setdefault("AGENT_SERVERLESS", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _handler import BaseHandler  # noqa: E402


class handler(BaseHandler):
    def do_GET(self):
        self._guard(self.api_state)
