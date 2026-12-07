from __future__ import annotations

from greenhouse.auth import create_channel
from greenhouse.config import CONFIG
from proto import greenhouse_pb2_grpc


class DispatcherConnection:

    def __init__(
        self,
        server_addr: str = CONFIG.grpc.client_target,
        timeout_sec: float = CONFIG.grpc.rpc_timeout_sec,
        token: str = '',
        tls_ca: str = CONFIG.grpc.tls_ca,
        tls_server_name: str = CONFIG.grpc.tls_server_name,
    ) -> None:
        self._timeout = timeout_sec
        self._channel = create_channel(server_addr, token, tls_ca, tls_server_name)
        self._stub = greenhouse_pb2_grpc.GreenhouseDispatcherStub(self._channel)

    def close(self) -> None:
        self._channel.close()
