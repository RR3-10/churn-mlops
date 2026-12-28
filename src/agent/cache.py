"""Response cache: the same question within CACHE_TTL_S seconds gets the stored answer, with no LLM
call (0 tokens, milliseconds instead of seconds). Off when CACHE_TTL_S=0 (the default).

Only successful, unblocked answers are stored, and the key is the question AFTER the guardrails, so
no personal data is kept. Each pod has its own cache (simple, nothing extra to run); a shared Redis
would raise the hit rate with 2 replicas, at the cost of one more service. See COST.md."""

import re
import time
from collections import OrderedDict


class ResponseCache:
    def __init__(self, ttl_s: float, max_items: int = 500):
        self.ttl_s = ttl_s
        self.max_items = max_items
        self._items: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    @property
    def enabled(self) -> bool:
        return self.ttl_s > 0

    @staticmethod
    def key(question: str) -> str:
        return re.sub(r"\s+", " ", question.strip().lower())

    def get(self, question: str) -> dict | None:
        if not self.enabled:
            return None
        k = self.key(question)
        item = self._items.get(k)
        if item is None:
            return None
        stored_at, value = item
        if time.monotonic() - stored_at > self.ttl_s:
            del self._items[k]
            return None
        self._items.move_to_end(k)
        return value

    def put(self, question: str, value: dict) -> None:
        if not self.enabled:
            return
        self._items[self.key(question)] = (time.monotonic(), value)
        self._items.move_to_end(self.key(question))
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)  # drop the least recently used
