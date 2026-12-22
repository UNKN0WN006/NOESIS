"""HTTP transport boundary. The GitHub client depends on this protocol only,
so tests and demo mode substitute a fixture without patching modules."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Mapping, Protocol


class TransportError(Exception):
    """The request did not produce an HTTP response (DNS, TLS, reset, timeout)."""


class ResponseTooLarge(TransportError):
    pass


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes = b''
    headers: Mapping[str, str] = field(default_factory=dict)  # lower-case keys


class Transport(Protocol):
    def get(self, url: str, headers: Mapping[str, str], timeout: float, max_bytes: int) -> HttpResponse: ...


class RequestsTransport:
    """`requests` with one Session per thread; Session is not documented as thread-safe."""

    def __init__(self) -> None:
        self._local = threading.local()

    def _session(self):
        session = getattr(self._local, 'session', None)
        if session is None:
            import requests

            session = requests.Session()
            session.headers['User-Agent'] = 'noesis-workbench'
            self._local.session = session
        return session

    def get(self, url: str, headers: Mapping[str, str], timeout: float, max_bytes: int) -> HttpResponse:
        import requests

        try:
            with self._session().get(url, headers=dict(headers), timeout=timeout, stream=True) as response:
                declared = response.headers.get('Content-Length')
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise ResponseTooLarge(f'response of {declared} bytes exceeds limit of {max_bytes}')
                chunks: list[bytes] = []
                received = 0
                for chunk in response.iter_content(chunk_size=65_536):
                    received += len(chunk)
                    if received > max_bytes:
                        raise ResponseTooLarge(f'response exceeds limit of {max_bytes} bytes')
                    chunks.append(chunk)
                return HttpResponse(
                    status=response.status_code,
                    body=b''.join(chunks),
                    headers={key.lower(): value for key, value in response.headers.items()},
                )
        except requests.RequestException as exc:
            raise TransportError(type(exc).__name__) from exc
