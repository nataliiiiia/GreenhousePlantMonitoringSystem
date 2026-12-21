from __future__ import annotations

import argparse
import logging
import os
import threading

from greenhouse.config import CONFIG
from greenhouse.dispatcher_client import RobotClient
from greenhouse.storage import GraphRepository, RobotBufferRepository

from .daemon import AgentDaemon
from .driver import DRIVERS, create_driver
from .navigator import RobotNavigator
from .runner import MissionRunner
from .vision import PlantVisionAnalyzer

logger = logging.getLogger(__name__)


class ServerGraphSource:

    def __init__(
        self,
        client: RobotClient,
        robot_id: str,
        cache: GraphRepository,
        fallback: GraphRepository,
    ) -> None:
        self._client = client
        self._robot_id = robot_id
        self._cache = cache
        self._fallback = fallback

    def load(self):
        graph = self._client.fetch_graph(self._robot_id)
        if graph is not None:
            try:
                self._cache.save(graph)
            except OSError:
                logger.exception('[%s] Не вдалося зберегти копію карти', self._robot_id)
            return graph
        if self._cache.path.exists():
            return self._cache.load()
        return self._fallback.load()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--robot',
        default=CONFIG.fleet.default_robots[0],
        help='Roboplatform name in simulation',
    )
    parser.add_argument(
        '--driver',
        choices=DRIVERS,
        default=os.getenv('GREENHOUSE_DRIVER', 'sim'),
        help='Platform: sim or kinematic',
    )
    parser.add_argument(
        '--start-node',
        default=None,
        help='Only for kinematic: base node',
    )
    parser.add_argument('--daemon', action='store_true', help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    )
    args = parse_args()
    from greenhouse.security import ID_RULE, is_valid_id

    if not is_valid_id(args.robot):
        raise SystemExit(f'Invalid roboplatform ID {args.robot!r}: {ID_RULE}.')

    CONFIG.paths.ensure_directories()
    buffer_repo = RobotBufferRepository(robot_id=args.robot)
    buffer_repo.init_schema()

    stop_event = threading.Event()
    grpc_client = RobotClient(token=CONFIG.grpc.robot_token)
    graph_repo = ServerGraphSource(
        grpc_client,
        args.robot,
        cache=GraphRepository(CONFIG.paths.buffers_dir / f'{args.robot}_graph.json'),
        fallback=GraphRepository(CONFIG.paths.graph_path),
    )
    driver_kwargs = {}
    if args.driver == 'kinematic':
        node = graph_repo.load().nodes.get(args.start_node or 'Base')
        if node is None:
            raise SystemExit(f'Node {args.start_node!r} is not on the map.')
        driver_kwargs['start'] = (node.x, node.y, 0.0)
    driver = create_driver(args.driver, args.robot, **driver_kwargs)
    runner = MissionRunner.create(
        robot_id=args.robot,
        driver=driver,
        navigator=RobotNavigator(
            robot_id=args.robot,
            driver=driver,
            stop_event=stop_event,
            fleet_poses=lambda: grpc_client.get_fleet_poses(args.robot),
        ),
        classifier=PlantVisionAnalyzer(),
        graph_repo=graph_repo,
        buffer_repo=buffer_repo,
        link=grpc_client,
    )
    daemon = AgentDaemon(args.robot, runner, driver, grpc_client, buffer=buffer_repo)
    try:
        daemon.run(stop_event=stop_event)
    finally:
        driver.stop_wheels()
        grpc_client.close()


if __name__ == '__main__':
    main()
    