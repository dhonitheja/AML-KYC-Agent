"""Rolling, process-local review signals. No identifiers or request bodies retained."""
from collections import deque
from threading import Lock
from time import monotonic

THRESHOLDS = {"authentication": 5, "permission": 3, "conflict": 10, "service": 2}
WINDOW = 300


class Monitor:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.events = {kind: deque(maxlen=1000) for kind in THRESHOLDS}
        self.lock = Lock()

    def _expire(self, queue, now):
        while queue and queue[0] <= now - WINDOW:
            queue.popleft()

    def record(self, status):
        kind = "service" if status >= 500 else {401: "authentication", 403: "permission", 409: "conflict"}.get(status)
        if not kind:
            return None
        with self.lock:
            now = self.clock()
            queue = self.events[kind]
            self._expire(queue, now)
            queue.append(now)
            return kind if len(queue) == THRESHOLDS[kind] else None

    def active(self):
        with self.lock:
            now = self.clock()
            for queue in self.events.values():
                self._expire(queue, now)
            return [{"kind": kind, "count": len(queue)} for kind, queue in self.events.items()
                    if len(queue) >= THRESHOLDS[kind]]
