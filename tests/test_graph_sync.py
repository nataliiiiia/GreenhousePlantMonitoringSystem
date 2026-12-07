from concurrent import futures

import grpc

from greenhouse.agent.main import ServerGraphSource
from greenhouse.auth import AuthInterceptor, TokenRegistry
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.dispatcher_client import RobotClient
from greenhouse.domain.graph_ops import add_node, default_graph
from greenhouse.domain.models import GraphNode
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2_grpc


def _start(tmp_path, graph_repo, registry=None):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    servicer = GreenhouseDispatcherServicer(graph_repo=graph_repo, db_repo=db, auth=registry)
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4),
        interceptors=[AuthInterceptor(registry)] if registry else None,
    )
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    return server, f'127.0.0.1:{port}'


def test_robot_follows_server_map_and_keeps_a_copy(tmp_path):
    server_graph = GraphRepository(tmp_path / 'server' / 'graph.json')
    graph = default_graph()
    add_node(graph, GraphNode(node_id='plant_9_0', x=3.0, y=1.0, node_type='plant'))
    server_graph.save(graph)

    server, addr = _start(tmp_path, server_graph)
    cache = GraphRepository(tmp_path / 'robot' / 'R1_graph.json')
    fallback = GraphRepository(tmp_path / 'robot' / 'missing.json')
    source = ServerGraphSource(RobotClient(addr), 'R1', cache=cache, fallback=fallback)
    try:
        assert 'plant_9_0' in source.load().nodes
        assert cache.path.exists()

        graph.nodes['plant_9_0'].x = 4.5
        add_node(graph, GraphNode(node_id='plant_9_1', x=5.0, y=1.0, node_type='plant'))
        server_graph.save(graph)
        fresh = source.load()
        assert fresh.nodes['plant_9_0'].x == 4.5
        assert 'plant_9_1' in fresh.nodes
    finally:
        server.stop(0)

    offline = ServerGraphSource(
        RobotClient('127.0.0.1:1', timeout_sec=0.5), 'R1', cache=cache, fallback=fallback
    )
    assert 'plant_9_1' in offline.load().nodes


def test_without_server_and_copy_robot_uses_local_map(tmp_path):
    local = GraphRepository(tmp_path / 'graph.json')
    graph = default_graph()
    add_node(graph, GraphNode(node_id='plant_local', x=1.0, y=1.0, node_type='plant'))
    local.save(graph)
    source = ServerGraphSource(
        RobotClient('127.0.0.1:1', timeout_sec=0.5),
        'R1',
        cache=GraphRepository(tmp_path / 'none.json'),
        fallback=local,
    )
    assert 'plant_local' in source.load().nodes


def test_only_robots_with_token_get_the_map(tmp_path):
    registry = TokenRegistry()
    token = registry.issue_robot('R1')
    operator = registry.issue_operator()
    server, addr = _start(tmp_path, GraphRepository(tmp_path / 'graph.json'), registry)
    try:
        assert RobotClient(addr, token=token).fetch_graph('R1') is not None
        assert RobotClient(addr, token=token).fetch_graph('R2') is None
        assert RobotClient(addr).fetch_graph('R1') is None
        assert RobotClient(addr, token=operator).fetch_graph('R1') is None
    finally:
        server.stop(0)
