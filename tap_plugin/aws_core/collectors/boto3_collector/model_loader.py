"""One botocore model loader for every session a run makes (req-aws-collector-phased-batches-6).

A botocore session owns a ``data_loader`` component that parses and caches each service's ``service-2`` model and
``endpoint-rule-set-1`` rule set. Each session builds its own loader, so every session a run makes paid for every model
again. Measured on the GovCloud sandbox (aws-parallel, 2026-12-05, ``tracemalloc``): 436 MiB of the 544 MiB a run held
when its reads ended was these parsed documents, loaded twice: once by the run's session and once by the endpoint
probe's own session (``endpoint_probe``). A fan-out run would pay it again for every member account.

:func:`run_models` opens a scope holding one loader, and the endpoint probe's session and clients built on it. Every
session built through :func:`attach` inside the scope shares the loader, so each model is parsed once per run. The
scope is the run's own: it lives in a :class:`contextvars.ContextVar`, so two runs in one process, on two threads,
each have their own and neither releases the other's. When the scope closes, nothing refers to its loader or its probe
clients any more, so nothing parsed for a run outlives it. A session built outside any scope keeps botocore's own
per-session loader, as before.

A thread started inside a run does not inherit the scope by itself: a worker that builds sessions for the run must be
started in a copy of the run's context (``contextvars.copy_context().run``).
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import botocore.session
from botocore.loaders import Loader


class _UniquePaths(list[str]):
    """A search-path list that ignores a path it already holds.

    ``boto3.session.Session`` appends its own data directory to its botocore session's loader every time one is built.
    With one loader shared by many sessions that would grow the list by one duplicate per session.
    """

    def append(self, path: str) -> None:
        if path not in self:
            super().append(path)

    def extend(self, paths: Any) -> None:
        for path in paths:
            self.append(path)


class _SharedLoader(Loader):
    """A loader that parses each document once even when two threads ask for it first at the same time.

    botocore's ``instance_cache`` checks, loads and stores without a lock, so two concurrent first requests for one
    service would each parse it. A cache hit takes the lock only briefly; the run's fetch threads
    (aws-core-tap#332) are what makes this matter. Re-entrant, because ``load_service_model`` loads through
    ``load_data_with_path``.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._load_lock = threading.RLock()

    def load_service_model(self, *args: Any, **kwargs: Any) -> Any:
        with self._load_lock:
            return super().load_service_model(*args, **kwargs)

    def load_data_with_path(self, *args: Any, **kwargs: Any) -> Any:
        with self._load_lock:
            return super().load_data_with_path(*args, **kwargs)

    def load_data(self, *args: Any, **kwargs: Any) -> Any:
        with self._load_lock:
            return super().load_data(*args, **kwargs)


@dataclass
class RunModels:
    """One run's model scope: the shared loader, and the endpoint probe's session and clients built on it."""

    loader: Loader
    probe_session: Any = None
    #: ``(service, region, FIPS) -> (client, hosts seen)``, as ``endpoint_probe`` keeps outside a run.
    probe_clients: dict[tuple[str, str, bool | None], tuple[Any, list[str]]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


_CURRENT: ContextVar[RunModels | None] = ContextVar("aws_core_run_models", default=None)


def _new_loader() -> Loader:
    """A loader searching what botocore's own would (``AWS_DATA_PATH`` / ``data_path``), then its defaults."""
    data_path = botocore.session.Session().get_config_variable("data_path")
    extra = [os.path.expanduser(os.path.expandvars(p)) for p in data_path.split(os.pathsep)] if data_path else []
    return _SharedLoader(extra_search_paths=_UniquePaths(extra))


def current() -> RunModels | None:
    """The run's open scope in this context, or ``None`` outside one."""
    return _CURRENT.get()


def attach(session: botocore.session.Session) -> botocore.session.Session:
    """Give ``session`` the open scope's loader; outside a scope it keeps its own. Returns ``session``."""
    scope = current()
    if scope is not None:
        session.register_component("data_loader", scope.loader)
    return session


@contextmanager
def run_models() -> Iterator[RunModels]:
    """Open the run's model scope, or join the one already open in this context; close it on the way out.

    Only the scope that opened it closes it: a nested call yields the open scope and leaves it open.
    """
    scope = _CURRENT.get()
    if scope is not None:
        yield scope
        return
    scope = RunModels(loader=_new_loader())
    token = _CURRENT.set(scope)
    try:
        yield scope
    finally:
        _CURRENT.reset(token)
