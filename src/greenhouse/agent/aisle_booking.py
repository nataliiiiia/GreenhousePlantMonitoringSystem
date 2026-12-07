from __future__ import annotations

import logging
import time
from typing import Callable

import networkx as nx

from greenhouse.config import CONFIG
from greenhouse.domain.graph_ops import astar_route

from .ports import AisleBroker, EventReporter

logger = logging.getLogger(__name__)


class AisleBooking:
    def __init__(self, robot_id: str, broker: AisleBroker, reporter: EventReporter) -> None:
        self._robot_id = robot_id
        self._broker = broker
        self._reporter = reporter

    def reserve(self, aisle_ids: list[str]) -> tuple[bool, str, str]:
        granted, aisle, holder = self._broker.reserve_aisles(self._robot_id, aisle_ids)
        if granted is None:
            logger.warning('[%s] Диспетчер недоступний', self._robot_id)
            return True, '', ''
        return granted, aisle, holder

    def release(self) -> None:
        try:
            self.reserve([])
        except Exception:
            logger.exception('[%s] Не вдалося звільнити проходи.', self._robot_id)

    @staticmethod
    def aisles_on(aisles: dict[str, str], path: list[str]) -> list[str]:
        return sorted({aisles[n] for n in path if n in aisles})

    @staticmethod
    def busy_reason(aisles: dict[str, str], aisle_id: str, holder: str) -> str:
        members = [p for p, a in aisles.items() if a == aisle_id]
        where = f'{members[0]} - {members[-1]}' if len(members) > 1 else aisle_id
        return f'прохід ({where}) зайнятий робоплатформою {holder}'

    def plan_leg(
        self,
        graph,
        aisles: dict[str, str],
        current: str,
        target: str,
        blocked: set[str],
    ) -> tuple[list[str] | None, str, bool]:
        avoid = set(blocked)
        busy_reason = ''
        for _ in range(len(set(aisles.values())) + 1):
            try:
                path = astar_route(graph, current, target, avoid=avoid)
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                if busy_reason:
                    return None, busy_reason, True
                reason = f'немає шляху від {current}'
                if blocked:
                    reason += f' в обхід заблокованих точок {sorted(blocked)}'
                return None, reason, False
            granted, aisle, holder = self.reserve(self.aisles_on(aisles, path))
            if granted:
                return path, '', False
            busy_reason = self.busy_reason(aisles, aisle, holder)
            if aisle in (aisles.get(target), aisles.get(current)):
                return None, busy_reason, True
            avoid |= {n for n, a in aisles.items() if a == aisle}
        return None, busy_reason, True

    def reserve_with_wait(
        self, aisles: dict[str, str], path: list[str], stopped: Callable[[], bool]
    ) -> str | None:
        needed = self.aisles_on(aisles, path)
        started = time.monotonic()
        announced = False
        while True:
            granted, aisle, holder = self.reserve(needed)
            if granted:
                return None
            reason = self.busy_reason(aisles, aisle, holder)
            if not announced:
                self._reporter.report_event(self._robot_id, f'Чекаю: {reason}.', 'INFO')
                announced = True
            waited = time.monotonic() - started
            if waited >= CONFIG.navigation.aisle_wait_timeout_sec:
                return f'{reason}, чекав {waited:.0f} с'
            time.sleep(CONFIG.navigation.aisle_poll_sec)
            if stopped():
                return 'зупинено'
