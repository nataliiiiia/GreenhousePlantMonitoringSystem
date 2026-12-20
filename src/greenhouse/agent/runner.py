from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque

import networkx as nx

from greenhouse.config import CONFIG
from greenhouse.domain.graph_ops import (
    aisle_of,
    astar_route,
    find_nearest_node,
    order_targets_from,
)
from greenhouse.domain.models import MissionResult

from .aisle_booking import AisleBooking
from .driver import RobotDriver
from .navigator import RobotNavigator
from .plant_scanner import PlantScanner
from .ports import DiagnosisBuffer, EventReporter, GraphSource, MissionLink, PlantClassifier

logger = logging.getLogger(__name__)


class MissionRunner:
    def __init__(
        self,
        robot_id: str,
        driver: RobotDriver,
        navigator: RobotNavigator,
        graph_repo: GraphSource,
        scanner: PlantScanner,
        aisles: AisleBooking,
        reporter: EventReporter,
    ) -> None:
        
        self._robot_id = robot_id
        self._driver = driver
        self._navigator = navigator
        self._graph_repo = graph_repo
        self._scanner = scanner
        self._aisles = aisles
        self._reporter = reporter

    @classmethod
    def create(
        cls,
        robot_id: str,
        driver: RobotDriver,
        navigator: RobotNavigator,
        classifier: PlantClassifier,
        graph_repo: GraphSource,
        buffer_repo: DiagnosisBuffer,
        link: MissionLink,
    ) -> 'MissionRunner':
        
        return cls(
            robot_id=robot_id,
            driver=driver,
            navigator=navigator,
            graph_repo=graph_repo,
            scanner=PlantScanner(robot_id, driver, navigator, classifier, buffer_repo, link),
            aisles=AisleBooking(robot_id, link, link),
            reporter=link,
        )

    def run(
        self,
        targets: list[str],
        stop_event: threading.Event | None = None,
        result: MissionResult | None = None,
    ) -> MissionResult:
        
        try:
            return self._run(targets, stop_event, result)
        
        finally:
            self._aisles.release()

    def _run(
        self,
        targets: list[str],
        stop_event: threading.Event | None,
        result: MissionResult | None,
    ) -> MissionResult:
        
        result = result if result is not None else MissionResult()

        def _stopped() -> bool:
            if stop_event is not None and stop_event.is_set():
                result.stopped = True
                self._driver.stop_wheels()
                return True
            return False

        self._driver.stop_wheels()
        graph = self._graph_repo.load()
        target_plants = list(targets)

        start_x, start_y, _ = self._driver.get_pose()
        start_node = find_nearest_node(graph, start_x, start_y)

        if self._is_at_base(graph, start_node, start_x, start_y):
            self._reset_pose_to(graph, start_node)
            start_x, start_y, _ = self._driver.get_pose()

        _, _, theta = self._driver.get_pose()
        ordered, unreachable = order_targets_from(
            graph,
            start_node,
            target_plants,
            start_heading=theta + CONFIG.navigation.yaw_offset,
            turn_weight=CONFIG.navigation.turn_cost_m_per_rad,
        )
        for node_id in unreachable:
            result.skip(
                node_id,
                'відсутній на карті' if node_id not in graph.nodes else f'відсутній шлях від {start_node}',
            )

        if unreachable:
            logger.warning(
                '[%s] Недосяжні або відсутні цілі пропущено: %s',
                self._robot_id,
                unreachable,
            )

        if ordered != list(target_plants):
            logger.info('[%s] Порядок обходу змінено на %s', self._robot_id, ordered)
        target_plants = ordered

        logger.info(
            '[%s][Старт] Позиція: (%.2f, %.2f), вузол: %s, кущі: %s',
            self._robot_id,
            start_x,
            start_y,
            start_node,
            target_plants,
        )

        current_node = start_node
        blocked: set[str] = set()
        aisles = aisle_of(graph)
        pending = deque(target_plants)
        busy_now: set[str] = set()
        waiting_since: float | None = None
        while pending:
            if _stopped():
                logger.warning('[%s] Місію перервано оператором.', self._robot_id)
                return result

            target = pending[0]
            if target not in graph.nodes:
                pending.popleft()
                logger.warning("[%s] Вузол '%s' відсутній на карті.", self._robot_id, target)
                result.skip(target, 'відсутній на карті')
                continue

            if target in blocked:
                pending.popleft()
                reason = 'точку заблоковано перешкодою раніше в цій місії'
                logger.warning('[%s] %s: %s, пропуск.', self._robot_id, target, reason)
                result.skip(target, reason)
                continue

            path, reason, busy = self._aisles.plan_leg(graph, aisles, current_node, target, blocked)
            if busy:
                busy_now.add(target)
                if any(t not in busy_now for t in pending):
                    pending.rotate(-1)  
                    continue
                
                now = time.monotonic()
                if waiting_since is None:
                    waiting_since = now
                    self._reporter.report_event(
                        self._robot_id, f'Очікування: {reason}.', 'INFO'
                    )

                waited = now - waiting_since
                if waited >= CONFIG.navigation.aisle_wait_timeout_sec:
                    pending.popleft()
                    busy_now.discard(target)
                    waiting_since = None
                    reason = f'{reason}, час очікування {waited:.0f} с'
                    logger.error('[%s] %s: %s, пропуск.', self._robot_id, target, reason)
                    result.skip(target, reason)
                    continue
                
                busy_now.clear()
                self._sleep(CONFIG.navigation.aisle_poll_sec, stop_event)
                continue
            
            pending.popleft()
            busy_now.clear()
            waiting_since = None

            if path is None:
                logger.error('[%s] %s: %s, пропуск.', self._robot_id, target, reason)
                result.skip(target, reason)
                continue
            
            logger.info('[%s][A*] Маршрут %s -> %s: %s', self._robot_id, current_node, target, path)

            failure = self._follow_path(graph, path[1:], _stopped)
            if result.stopped:
                return result

            target_node = graph.nodes[target]
            if failure is None:
                cur_x, cur_y, _ = self._driver.get_pose()
                if math.hypot(target_node.x - cur_x, target_node.y - cur_y) > CONFIG.navigation.stop_dist_m:
                    if not self._navigator.move_to_point(target_node.x, target_node.y):
                        failure = (target, self._failure_reason(target))
                if _stopped():
                    return result

            if failure is not None:
                failed_node, reason = failure
                blocked.add(failed_node)
                cur_x, cur_y, _ = self._driver.get_pose()
                current_node = find_nearest_node(graph, cur_x, cur_y)
                
                logger.error('[%s] %s: %s, пропуск.', self._robot_id, target, reason)
                result.skip(target, reason)
                self._reporter.report_event(
                    self._robot_id,
                    f'Рослину {target} пропущено: {reason}.',
                    'WARN',
                )
                continue

            current_node = target
            if target_node.node_type == 'plant':
                skip_reason = self._scanner.scan(
                    target, target_node.effective_plant_x, target_node.effective_plant_y
                )
                if _stopped():
                    return result
                if skip_reason is None:
                    result.scanned.append(target)
                else:
                    result.skip(target, skip_reason)

        if _stopped():
            return result

        result.returned_to_start = self._return_to_start(
            graph, current_node, start_node, start_x, start_y, _stopped, blocked
        )
        self._driver.stop_wheels()
        if result.stopped:
            return result

        log = logger.info if result.status == 'COMPLETED' else logger.warning
        log(
            '[%s] Місію завершено: %s, проскановано %d, пропущено %d %s',
            self._robot_id,
            result.status,
            len(result.scanned),
            len(result.skipped),
            result.skipped or '',
        )
        return result

    @staticmethod
    def _sleep(seconds: float, stop_event: threading.Event | None) -> None:
        if stop_event is not None:
            stop_event.wait(seconds)
        else:
            time.sleep(seconds)

    def _failure_reason(self, node_id: str) -> str:
        failure = getattr(self._navigator, 'last_failure', None)
        if failure == 'obstacle':
            attempts = getattr(self._navigator, 'last_obstacle_attempts', 0)
            return f"перешкода на шляху до {node_id}, об'їхати не вдалось ({attempts} спроб)"
        if failure == 'timeout':
            return f'не вдалось доїхати до {node_id} (таймаут)'
        if failure == 'spin':
            return f'не вдалось доїхати до {node_id} (робоплатформа крутилась на місці)'
        return f'не вдалось доїхати до {node_id}'

    def _follow_path(self, graph, nodes: list[str], stopped) -> tuple[str, str] | None:
        for step_node in nodes:
            if stopped():
                return None
            
            node = graph.nodes[step_node]

            if not self._navigator.move_to_point(node.x, node.y):
                return None if stopped() else (step_node, self._failure_reason(step_node))
        return None

    def _return_to_start(
        self, graph, current_node, start_node, start_x, start_y, stopped, blocked=frozenset()
    ) -> bool:
        try:
            return_path = astar_route(graph, current_node, start_node, avoid=blocked)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            logger.error('[%s] шлях назад відсутній %s -> %s.', self._robot_id, current_node, start_node)
            return False
        
        busy = self._aisles.reserve_with_wait(aisle_of(graph), return_path, stopped)
        if stopped():
            return False
        
        if busy is not None:
            logger.error('[%s] Не вдалось повернутись: %s.', self._robot_id, busy)
            self._reporter.report_event(
                self._robot_id, f'Не вдалось повернутись на старт: {busy}.', 'ERROR'
            )
            return False
        
        logger.info('[%s][A*] Повернення %s -> %s: %s', self._robot_id, current_node, start_node, return_path)
        failure = self._follow_path(graph, return_path[1:], stopped)

        if stopped():
            return False
        
        if failure is not None:
            logger.error('[%s] Не вдалось повернутись: %s.', self._robot_id, failure[1])
            self._reporter.report_event(
                self._robot_id, f'Не вдалось повернутись на старт: {failure[1]}.', 'ERROR'
            )
            return False
        
        if not self._navigator.move_to_point(start_x, start_y):
            if not stopped():
                logger.error('[%s] Не вдалось дістатись стартової точки.', self._robot_id)
            return False
        return True

    def _reset_pose_to(self, graph, node_id: str) -> None:
        node = graph.nodes[node_id]
        _, _, theta = self._driver.get_pose()
        self._driver.reset_pose(node.x, node.y, theta)

    @staticmethod
    def _is_at_base(graph, start_node: str, x: float, y: float) -> bool:
        node = graph.nodes[start_node]
        return (
            node.node_type == 'base'
            and math.hypot(node.x - x, node.y - y) <= CONFIG.navigation.at_base_tolerance_m
        )

    def return_to_base_reason(
        self,
        base_node_id: str = 'Base',
        stop_event: threading.Event | None = None,
    ) -> str | None:
        try:
            return self._drive_to_base(base_node_id, stop_event)
        finally:
            self._aisles.release()

    def _drive_to_base(self, base_node_id: str, stop_event: threading.Event | None) -> str | None:
        graph = self._graph_repo.load()
        if base_node_id not in graph.nodes:
            logger.error("[%s] Базовий вузол '%s' не знайдено в графі.", self._robot_id, base_node_id)
            return f'стоянка {base_node_id} відсутня на карті'

        cur_x, cur_y, _ = self._driver.get_pose()
        start_node = find_nearest_node(graph, cur_x, cur_y)
        try:
            path = astar_route(graph, start_node, base_node_id)

        except (nx.NetworkXNoPath, nx.NodeNotFound):
            logger.error('[%s][RTB] Шлях %s -> %s відсутній.', self._robot_id, start_node, base_node_id)
            return f'відсутній шлях {start_node} -> {base_node_id}'
        
        busy = self._aisles.reserve_with_wait(
            aisle_of(graph), path, lambda: bool(stop_event and stop_event.is_set())
        )
        if busy is not None:
            logger.error('[%s][RTB] Не вдалось повернутись на %s: %s.', self._robot_id, base_node_id, busy)
            return busy
        logger.info('[%s][RTB] Повернення на %s: %s', self._robot_id, base_node_id, path)

        for step_node in path:
            if stop_event and stop_event.is_set():
                self._driver.stop_wheels()
                return 'зупинено'
            node = graph.nodes[step_node]
            if not self._navigator.move_to_point(node.x, node.y):
                self._driver.stop_wheels()
                if stop_event and stop_event.is_set():
                    return 'зупинено'
                logger.error(
                    '[%s][RTB] Не вдалось повернутись на %s: рух перешкожено на маршруті до %s.',
                    self._robot_id,
                    base_node_id,
                    step_node,
                )
                return self._failure_reason(step_node)

        self._driver.stop_wheels()
        self._reset_pose_to(graph, base_node_id)
        logger.info('[%s][RTB] Робоплатформа знаходиться на %s.', self._robot_id, base_node_id)
        return None
 