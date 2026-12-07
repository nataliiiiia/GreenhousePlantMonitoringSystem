from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

import grpc

from greenhouse.config import CONFIG

logger = logging.getLogger(__name__)

OPERATOR = 'operator'
METADATA_KEY = 'authorization'
_SERVICE = '/greenhouse.GreenhouseDispatcher/'

OPERATOR_METHODS = frozenset({'AssignRoute', 'StopRobot', 'ReturnToBase'})
ROBOT_METHODS = frozenset(
    {
        'StreamTelemetry',
        'SyncDiagnoses',
        'ReportMissionResult',
        'ReportEvent',
        'ReserveAisles',
        'GetFleetPoses',
        'GetGraph',
    }
)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Principal:
    name: str

    @property
    def is_operator(self) -> bool:
        return self.name == OPERATOR


class TokenRegistry:
    def __init__(self, operator_hash: str = '', robot_hashes: dict[str, str] | None = None) -> None:
        self._operator_hash = operator_hash
        self._robot_hashes = dict(robot_hashes or {})

    @classmethod
    def load(cls, path: str | Path) -> TokenRegistry:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return cls(data.get('operator', ''), data.get('robots', {}))

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(
            json.dumps({'operator': self._operator_hash, 'robots': self._robot_hashes}, indent=2),
            encoding='utf-8',
        )
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def issue_robot(self, robot_id: str) -> str:
        from greenhouse.security import require_valid_id

        require_valid_id(robot_id, 'ID робоплатформи')
        if robot_id == OPERATOR:
            raise ValueError(f'ID {OPERATOR!r} зарезервовано для оператора.')
        token = secrets.token_urlsafe(32)
        self._robot_hashes[robot_id] = hash_token(token)
        return token

    def issue_operator(self) -> str:
        token = secrets.token_urlsafe(32)
        self._operator_hash = hash_token(token)
        return token

    def revoke_robot(self, robot_id: str) -> bool:
        return self._robot_hashes.pop(robot_id, None) is not None

    def identify(self, token: str) -> Principal | None:
        if not token:
            return None
        digest = hash_token(token)
        if self._operator_hash and hmac.compare_digest(digest, self._operator_hash):
            return Principal(OPERATOR)
        for robot_id, expected in self._robot_hashes.items():
            if hmac.compare_digest(digest, expected):
                return Principal(robot_id)
        return None


def token_from_metadata(metadata) -> str:
    for key, value in metadata or ():
        if key == METADATA_KEY and value.startswith('Bearer '):
            return value[len('Bearer '):]
    return ''


def principal_from_context(registry: TokenRegistry, context: grpc.ServicerContext) -> Principal | None:
    return registry.identify(token_from_metadata(context.invocation_metadata()))


def _abort_handler(code: grpc.StatusCode, message: str, handler: grpc.RpcMethodHandler):
    def _abort(_request, context):
        context.abort(code, message)

    if handler.request_streaming and handler.response_streaming:
        return grpc.stream_stream_rpc_method_handler(_abort)
    if handler.request_streaming:
        return grpc.stream_unary_rpc_method_handler(_abort)
    if handler.response_streaming:
        return grpc.unary_stream_rpc_method_handler(_abort)
    return grpc.unary_unary_rpc_method_handler(_abort)


class AuthInterceptor(grpc.ServerInterceptor):
    def __init__(self, registry: TokenRegistry) -> None:
        self._registry = registry

    def intercept_service(self, continuation, handler_call_details):
        handler = continuation(handler_call_details)
        if handler is None:
            return None
        method = handler_call_details.method
        name = method[len(_SERVICE):] if method.startswith(_SERVICE) else ''
        principal = self._registry.identify(token_from_metadata(handler_call_details.invocation_metadata))
        if principal is None:
            return _abort_handler(grpc.StatusCode.UNAUTHENTICATED, 'Потрібен дійсний токен', handler)
        allowed = OPERATOR_METHODS if principal.is_operator else ROBOT_METHODS
        if name not in allowed:
            return _abort_handler(
                grpc.StatusCode.PERMISSION_DENIED,
                f'{'Оператор' if principal.is_operator else 'Робоплатформа'} не може викликати {name or method}',
                handler,
            )
        return handler

def server_credentials(cert_path: str, key_path: str) -> grpc.ServerCredentials:
    return grpc.ssl_server_credentials(
        [(Path(key_path).read_bytes(), Path(cert_path).read_bytes())]
    )


class _TokenClientInterceptor(
    grpc.UnaryUnaryClientInterceptor,
    grpc.StreamStreamClientInterceptor,
):
    def __init__(self, token: str) -> None:
        self._metadata = ((METADATA_KEY, f'Bearer {token}'),)

    def _details(self, details):
        metadata = tuple(details.metadata or ()) + self._metadata
        return details._replace(metadata=metadata)

    def intercept_unary_unary(self, continuation, client_call_details, request):
        return continuation(self._details(client_call_details), request)

    def intercept_stream_stream(self, continuation, client_call_details, request_iterator):
        return continuation(self._details(client_call_details), request_iterator)


def create_channel(
    target: str,
    token: str = '',
    tls_ca: str = '',
    tls_server_name: str = '',
    options: list[tuple[str, object]] | None = None,
) -> grpc.Channel:
    options = list(options or [])
    if tls_ca:
        if tls_server_name:
            options.append(('grpc.ssl_target_name_override', tls_server_name))
        creds = grpc.ssl_channel_credentials(root_certificates=Path(tls_ca).read_bytes())
        channel = grpc.secure_channel(target, creds, options=options)
    else:
        channel = grpc.insecure_channel(target, options=options)
    if token:
        channel = grpc.intercept_channel(channel, _TokenClientInterceptor(token))
    return channel


def _main() -> None:
    parser = argparse.ArgumentParser(description='Токени робоплатформ і оператора для диспетчера.')
    parser.add_argument('--file', default=CONFIG.grpc.tokens_file or 'data/secrets/tokens.json')
    sub = parser.add_subparsers(dest='cmd', required=True)
    add_robot = sub.add_parser('add-robot', help='Новий токен робоплатформи')
    add_robot.add_argument('robot_id')
    sub.add_parser('add-operator', help='Новий токен оператора')
    revoke = sub.add_parser('revoke-robot', help='Відкликати токен робоплатформи')
    revoke.add_argument('robot_id')
    args = parser.parse_args()

    path = Path(args.file)
    registry = TokenRegistry.load(path) if path.exists() else TokenRegistry()
    if args.cmd == 'add-robot':
        token = registry.issue_robot(args.robot_id)
        registry.save(path)
        print(f'Токен робоплатформи {args.robot_id} (на робоплатформі: GREENHOUSE_ROBOT_TOKEN):\n{token}')
    elif args.cmd == 'add-operator':
        token = registry.issue_operator()
        registry.save(path)
        print(f'Токен оператора:\n{token}')
    else:
        if not registry.revoke_robot(args.robot_id):
            raise SystemExit(f'робоплатформи {args.robot_id} у файлі немає.')
        registry.save(path)
        print(f'Токен робоплатформи {args.robot_id} відкликано.')


if __name__ == '__main__':
    _main()
