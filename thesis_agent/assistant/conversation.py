from __future__ import annotations

import secrets
import threading
import time
from typing import Callable, Generic, TypeVar

T = TypeVar("T")


class ConversationRegistry(Generic[T]):
    """In-memory conversations with an idle timeout; safe to call from many threads.

    An expired conversation is dropped together with its pending action, so a
    stray "yes" can never execute an old action. The session is supplied by the
    caller's factory (this layer does not import the voice layer).
    """

    def __init__(self, ttl_s: float = 1800, clock=time.monotonic):
        self._ttl = ttl_s
        self._clock = clock
        self._lock = threading.Lock()
        self._items: dict[str, tuple[T, float]] = {}
        self._locks: dict[str, threading.Lock] = {}

    def get_or_create(self, conversation_id: str | None,
                      factory: Callable[[], T]) -> tuple[str, T]:
        with self._lock:
            self._sweep_locked()
            entry = self._items.get(conversation_id) if conversation_id else None
            if entry is not None:
                session, cid = entry[0], conversation_id
            else:
                cid = secrets.token_hex(8)
                session = factory()
            self._items[cid] = (session, self._clock())
            return cid, session

    def lock_for(self, conversation_id: str) -> threading.Lock:
        """Per-conversation lock so two requests on one conversation can be serialised.

        Discarded with the conversation; an unknown id gets a throwaway lock.
        """
        with self._lock:
            if conversation_id not in self._items:
                return threading.Lock()
            return self._locks.setdefault(conversation_id, threading.Lock())

    def drop(self, conversation_id: str) -> None:
        with self._lock:
            self._items.pop(conversation_id, None)
            self._locks.pop(conversation_id, None)

    def sweep(self) -> None:
        with self._lock:
            self._sweep_locked()

    def _sweep_locked(self) -> None:
        now = self._clock()
        for cid, (_, seen) in list(self._items.items()):
            if now - seen > self._ttl:
                self._items.pop(cid, None)
                self._locks.pop(cid, None)
