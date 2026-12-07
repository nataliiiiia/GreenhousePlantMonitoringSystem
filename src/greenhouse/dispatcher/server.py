from __future__ import annotations

import logging
import time
from concurrent import futures

import grpc

from greenhouse.auth import AuthInterceptor, TokenRegistry, server_credentials
from greenhouse.config import CONFIG
from greenhouse.storage import DataCleaner, GraphRepository, ServerDatabase, start_retention_worker
from proto import greenhouse_pb2_grpc

from .servicer import GreenhouseDispatcherServicer


def serve(
    host: str = CONFIG.grpc.host,
    port: int = CONFIG.grpc.port,
    max_workers: int = CONFIG.grpc.max_workers,
) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    )
    logger = logging.getLogger(__name__)

    CONFIG.paths.ensure_directories()
    db_repo = ServerDatabase()
    db_repo.init_schema()

    graph_repo = GraphRepository()
    graph_repo.load()

    now_ms = int(time.time() * 1000)
    for robot_id, count in db_repo.missions.reset_missions_on_startup().items():
        db_repo.logs.add_log(
            robot_id,
            f'Диспетчер перезапущено: незавершені завдання ({count}) скасовано',
            now_ms,
            'WARN',
        )
        logger.info('[%s] Незавершені завдання з минулого сеансу скасовано: %d', robot_id, count)

    tokens_file = CONFIG.grpc.tokens_file
    registry = TokenRegistry.load(tokens_file) if tokens_file else None
    tls = bool(CONFIG.grpc.tls_cert and CONFIG.grpc.tls_key)

    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=max_workers),
        options=[('grpc.max_receive_message_length', CONFIG.grpc.max_message_bytes)],
        interceptors=[AuthInterceptor(registry)] if registry else None,
    )
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(
        GreenhouseDispatcherServicer(graph_repo=graph_repo, db_repo=db_repo, auth=registry),
        server,
    )
    if host not in ('127.0.0.1', 'localhost', '::1') and not (tls and registry):
        logger.warning(
            'Диспетчер слухає %s %s: у цій мережі можна %s. Задайте GREENHOUSE_TLS_CERT, '
            'GREENHOUSE_TLS_KEY і GREENHOUSE_TOKENS_FILE або тримайте його в закритій мережі.',
            host,
            'без TLS' if not tls else 'без токенів',
            'перехопити трафік' if not tls else 'керувати робоплатформами без токена',
        )
    address = f'{host}:{port}'
    if tls:
        server.add_secure_port(address, server_credentials(CONFIG.grpc.tls_cert, CONFIG.grpc.tls_key))
    else:
        server.add_insecure_port(address)
    server.start()
    start_retention_worker(DataCleaner(), db_repo.logs)

    logger.info(
        'Greenhouse Dispatcher gRPC server запущено на %s:%d (TLS: %s, токени: %s)',
        host,
        port,
        'так' if tls else 'ні',
        'так' if registry else 'ні',
    )
    logger.info('База даних: %s', db_repo.db_path.resolve())
    logger.info('Топологія: %s', graph_repo.path.resolve())

    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        logger.info('Зупинка gRPC сервера...')
        server.stop(grace=5)


if __name__ == '__main__':
    serve()
    