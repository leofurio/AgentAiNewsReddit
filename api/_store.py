#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Archivio dati: Upstash Redis (via REST) se configurato, altrimenti file locali.

Su Vercel il disco e' effimero, quindi senza Redis storico e pagella si perdono.
Le variabili KV_REST_API_URL / KV_REST_API_TOKEN vengono create automaticamente
dall'integrazione Upstash del Marketplace di Vercel.
"""

import json
import os
import threading
import time
import urllib.request
import uuid


class StoreError(RuntimeError):
    pass


class RedisStore:
    persistent = True

    def __init__(self, url, token, prefix):
        self.url, self.token, self.prefix = url.rstrip("/"), token, prefix

    def _cmd(self, *args):
        req = urllib.request.Request(
            self.url, data=json.dumps([str(a) for a in args]).encode("utf-8"), method="POST",
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                out = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            raise StoreError(f"Database non raggiungibile ({type(e).__name__}: {e})")
        if out.get("error"):
            raise StoreError("Errore del database: " + str(out["error"]))
        return out.get("result")

    def get_many(self, *keys):
        raw = self._cmd("MGET", *[self.prefix + k for k in keys])
        return [json.loads(r) if r else None for r in raw]

    def set(self, key, value):
        self._cmd("SET", self.prefix + key, json.dumps(value, ensure_ascii=False))

    def push(self, key, value, keep):
        self._cmd("LPUSH", self.prefix + key, json.dumps(value, ensure_ascii=False))
        self._cmd("LTRIM", self.prefix + key, 0, keep - 1)

    def last(self, key, n):
        """Ultimi n elementi, dal piu' recente."""
        return [json.loads(r) for r in self._cmd("LRANGE", self.prefix + key, 0, n - 1) or []]

    def hash_all(self, key):
        flat = self._cmd("HGETALL", self.prefix + key) or []
        return {flat[i]: json.loads(flat[i + 1]) for i in range(0, len(flat), 2)}

    def hash_set(self, key, field, value, only_new=False):
        self._cmd("HSETNX" if only_new else "HSET", self.prefix + key, field,
                  json.dumps(value, ensure_ascii=False))

    def hash_del(self, key, field):
        self._cmd("HDEL", self.prefix + key, field)

    def incr(self, key, ttl):
        n = int(self._cmd("INCR", self.prefix + key))
        if n == 1:
            self._cmd("EXPIRE", self.prefix + key, ttl)
        return n

    def count(self, key):
        return int(self._cmd("GET", self.prefix + key) or 0)

    def lock(self, key, ttl):
        token = uuid.uuid4().hex
        ok = self._cmd("SET", self.prefix + key, token, "NX", "EX", ttl)
        return token if ok else None

    def unlock(self, key, token):
        if self._cmd("GET", self.prefix + key) == token:
            self._cmd("DEL", self.prefix + key)


class FileStore:
    """Un file JSON per chiave. Un solo processo alla volta (server locale o /tmp)."""

    def __init__(self, folder, persistent):
        self.folder, self.persistent = folder, persistent
        self._mx = threading.RLock()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass

    def _path(self, key):
        return os.path.join(self.folder, key.replace(":", "_") + ".json")

    def _read(self, key, default=None):
        try:
            with open(self._path(key), "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def set(self, key, value):
        with self._mx:
            tmp = self._path(key) + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(value, f, ensure_ascii=False)
                os.replace(tmp, self._path(key))
            except OSError as e:
                raise StoreError(f"Impossibile scrivere i dati ({e})")

    def get_many(self, *keys):
        with self._mx:
            return [self._read(k) for k in keys]

    def push(self, key, value, keep):
        with self._mx:
            self.set(key, ([value] + self._read(key, []))[:keep])

    def last(self, key, n):
        with self._mx:
            return self._read(key, [])[:n]

    def hash_all(self, key):
        with self._mx:
            return self._read(key, {})

    def hash_set(self, key, field, value, only_new=False):
        with self._mx:
            d = self._read(key, {})
            if only_new and field in d:
                return
            d[field] = value
            self.set(key, d)

    def hash_del(self, key, field):
        with self._mx:
            d = self._read(key, {})
            if d.pop(field, None) is not None:
                self.set(key, d)

    def _live(self):
        now = time.time()
        return {k: v for k, v in self._read("counters", {}).items() if v[1] > now}

    def incr(self, key, ttl):
        with self._mx:
            d = self._live()
            n, exp = d.get(key, [0, time.time() + ttl])
            d[key] = [n + 1, exp]
            self.set("counters", d)
            return n + 1

    def count(self, key):
        with self._mx:
            return self._live().get(key, [0])[0]

    # Il lock fra thread dello stesso processo e' gestito da _core: qui non serve altro.
    def lock(self, key, ttl):
        return "local"

    def unlock(self, key, token):
        pass


def open_store(data_dir, serverless):
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    token = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        # le anteprime di Vercel non devono sporcare i dati di produzione
        env = os.environ.get("VERCEL_ENV", "production")
        return RedisStore(url, token, f"agentnews:{env}:")
    return FileStore(data_dir, persistent=not serverless)
