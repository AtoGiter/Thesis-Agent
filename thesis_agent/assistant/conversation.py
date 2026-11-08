from __future__ import annotations

import secrets
import time


class ConversationRegistry:
    """In-memory conversations with an idle timeout.

    An expired conversation is dropped together with its pending action, so a
    stray "yes" can never execute an old action. The session is supplied by the
    caller's factory (this layer does not import the voice layer).
    """

    def __init__(self, ttl_s: float = 1800, clock=time.monotonic):
        self._ttl = ttl_s
        self._clock = clock
        self._items: dict[str, tuple[object, float]] = {}

    def get_or_create(self, conversation_id: str | None, factory):
        self.sweep()
        entry = self._items.get(conversation_id) if conversation_id else None
        if entry is not None:
            session = entry[0]
            cid = conversation_id
        else:
            cid = secrets.token_hex(8)
            session = factory()
        self._items[cid] = (session, self._clock())
        return cid, session

    def drop(self, conversation_id: str) -> None:
        self._items.pop(conversation_id, None)

    def sweep(self) -> None:
        now = self._clock()
        for cid in [c for c, (_, seen) in self._items.items() if now - seen > self._ttl]:
            del self._items[cid]
