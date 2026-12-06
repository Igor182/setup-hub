"""Debouncer coalescente por dispositivo para evitar flooding em Wi-Fi (Tuya) e USB/BT."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable


@dataclass
class _PendingEntry:
    payload: dict[str, Any] = field(default_factory=dict)
    timer: threading.Timer | None = None
    first_queued_at: float = 0.0
    callback: Callable[[dict[str, Any]], None] | None = None


class StateDebouncer:
    """Agrupa atualizações rápidas de sliders mantendo o último valor com latência máxima garantida."""

    def __init__(
        self,
        *,
        default_delay_ms: int = 90,
        max_wait_ms: int = 250,
    ) -> None:
        self._default_delay_s = max(0.01, default_delay_ms / 1000.0)
        self._max_wait_s = max(self._default_delay_s, max_wait_ms / 1000.0)
        self._lock = threading.RLock()
        self._entries: dict[str, _PendingEntry] = {}
        self._closed = False

    def submit(
        self,
        key: str,
        payload: dict[str, Any],
        callback: Callable[[dict[str, Any]], None],
        *,
        delay_ms: int | None = None,
        immediate: bool = False,
    ) -> None:
        """Agenda execução coalescente para `key` ou executa imediatamente quando `immediate=True`."""
        with self._lock:
            if self._closed:
                return

            if immediate:
                entry = self._entries.pop(key, None)
                merged = {**(entry.payload if entry else {}), **payload}
                if entry and entry.timer is not None:
                    entry.timer.cancel()
                # Executa fora do lock para não bloquear outras chaves
                run_cb = callback
            else:
                delay_s = self._default_delay_s if delay_ms is None else max(0.01, delay_ms / 1000.0)
                now = time.monotonic()
                entry = self._entries.get(key)
                if entry is None:
                    entry = _PendingEntry(payload=dict(payload), first_queued_at=now, callback=callback)
                    self._entries[key] = entry
                else:
                    entry.payload.update(payload)
                    entry.callback = callback
                    if entry.timer is not None:
                        entry.timer.cancel()

                elapsed = now - entry.first_queued_at
                if elapsed >= self._max_wait_s:
                    # Garante atualização visual fluida durante arraste contínuo sem inundar o barramento
                    merged = dict(entry.payload)
                    run_cb = entry.callback
                    self._entries.pop(key, None)
                else:
                    remaining = min(delay_s, max(0.01, self._max_wait_s - elapsed))
                    timer = threading.Timer(remaining, self._fire, args=(key,))
                    timer.daemon = True
                    entry.timer = timer
                    timer.start()
                    return

        if run_cb is not None:
            run_cb(merged)

    def _fire(self, key: str) -> None:
        with self._lock:
            entry = self._entries.pop(key, None)
            if entry is None:
                return
            payload = dict(entry.payload)
            callback = entry.callback

        if callback is not None:
            callback(payload)

    def flush_all(self) -> None:
        with self._lock:
            items = list(self._entries.items())
            self._entries.clear()
            for _, entry in items:
                if entry.timer is not None:
                    entry.timer.cancel()

        for _, entry in items:
            if entry.callback is not None:
                entry.callback(dict(entry.payload))

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for entry in self._entries.values():
                if entry.timer is not None:
                    entry.timer.cancel()
            self._entries.clear()
