"""Bounded TTL + LRU cache for read-only results shared by Flask workers."""
import sqlite3
import threading
import time
from collections import OrderedDict


class QueryCache:
    def __init__(self, capacity=128, clock=time.monotonic):
        self._capacity = capacity
        self._clock = clock
        self._entries = OrderedDict()
        self._lock = threading.Lock()
        self._generation = 0
        self._watcher = None
        self._database = None
        self._version = None

    def _invalidate(self):
        self._generation += 1
        self._entries.clear()

    def clear(self):
        with self._lock:
            self._invalidate()

    def close(self):
        with self._lock:
            if self._watcher is not None:
                self._watcher.close()
                self._watcher = None
            self._invalidate()

    def _check_database(self, path):
        # data_version is comparable only on the same long-lived connection.
        # Never leave a read transaction open (it would block WAL checkpoints).
        if self._watcher is None or path != self._database:
            if self._watcher is not None:
                self._watcher.close()
            self._watcher = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
            self._database = path
            self._version = None
        version = self._watcher.execute("PRAGMA data_version").fetchone()[0]
        if version != self._version:
            self._invalidate()
            self._version = version

    def get(self, key, ttl, producer, database=None):
        with self._lock:
            if database is not None:
                self._check_database(database)
            generation = self._generation
            hit = self._entries.pop(key, None)
            if hit and self._clock() < hit[0]:
                self._entries[key] = hit
                return hit[1]

        value = producer()
        with self._lock:
            if generation == self._generation and ttl > 0:
                self._entries[key] = (self._clock() + ttl, value)
                if len(self._entries) > self._capacity:
                    self._entries.popitem(last=False)
        return value
