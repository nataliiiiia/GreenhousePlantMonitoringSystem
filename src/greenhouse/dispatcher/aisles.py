from __future__ import annotations

import threading
import time


class AisleRegistry:
    def __init__(self, offline_release_sec: float = 60.0) -> None:
        self._holders: dict[str, str] = {}
        self._last_seen: dict[str, float] = {}
        self._offline_release_sec = offline_release_sec
        self._lock = threading.Lock()

    def touch(self, robot_id: str, now: float | None = None) -> None:
        with self._lock:
            self._last_seen[robot_id] = time.monotonic() if now is None else now

    def _expired(self, robot_id: str, now: float) -> bool:
        seen = self._last_seen.get(robot_id)
        return seen is not None and now - seen > self._offline_release_sec

    def reserve(
        self, robot_id: str, aisle_ids: list[str], now: float | None = None
    ) -> tuple[bool, str, str]:
    
        now = time.monotonic() if now is None else now
        wanted = list(dict.fromkeys(aisle_ids))
        with self._lock:
            self._last_seen[robot_id] = now
            for aisle in wanted:
                holder = self._holders.get(aisle)
                if holder and holder != robot_id and not self._expired(holder, now):
                    return False, aisle, holder
                
            for aisle, holder in list(self._holders.items()):
                if holder == robot_id and aisle not in wanted:
                    del self._holders[aisle]
                    
            for aisle in wanted:
                self._holders[aisle] = robot_id
            return True, '', ''

    def release_all(self, robot_id: str) -> list[str]:
        with self._lock:
            freed = [a for a, h in self._holders.items() if h == robot_id]
            for aisle in freed:
                del self._holders[aisle]
            return freed

    def held_by(self, robot_id: str) -> list[str]:
        with self._lock:
            return sorted(a for a, h in self._holders.items() if h == robot_id)

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            return dict(self._holders)
