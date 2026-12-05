"""One botocore model loader for every session a run makes (req-aws-collector-phased-batches-6).

A botocore session owns a ``data_loader`` component that parses and caches each service's ``service-2`` model and
``endpoint-rule-set-1`` rule set. Each session builds its own loader, so every session a run makes paid for every model
again. Measured on the GovCloud sandbox (aws-parallel, 2026-12-05, ``tracemalloc``): 436 MiB of the 544 MiB a run held
when its reads ended was these parsed documents, loaded twice: once by the run's session and once by the endpoint
probe's own session (``endpoint_probe``). A fan-out run would pay it again for every member account.

:func:`run_models` opens a scope in which every session built through :func:`attach` shares one loader, the probe's
included, so each model is parsed once per run. When the scope closes, the loader and the probe's clients are
released, so nothing parsed for a run outlives it in a long-lived worker. A session built outside any scope keeps
botocore's own per-session loader, as before.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import botocore.session
from botocore.loaders import Loader

_LOCK = threading.Lock()
_LOADER: Loader | None = None
_DEPTH = 0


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


def _new_loader() -> Loader:
    """A loader searching what botocore's own would (``AWS_DATA_PATH`` / ``data_path``), then its defaults."""
    data_path = botocore.session.Session().get_config_variable("data_path")
    extra = [os.path.expanduser(os.path.expandvars(p)) for p in data_path.split(os.pathsep)] if data_path else []
    return Loader(extra_search_paths=_UniquePaths(extra))


def current() -> Loader | None:
    """The loader shared by the open scope, or ``None`` outside one."""
    with _LOCK:
        return _LOADER


def attach(session: botocore.session.Session) -> botocore.session.Session:
    """Give ``session`` the open scope's loader; outside a scope it keeps its own. Returns ``session``."""
    loader = current()
    if loader is not None:
        session.register_component("data_loader", loader)
    return session


def _release_probe() -> None:
    from . import endpoint_probe

    endpoint_probe.clear_cache()


@contextmanager
def run_models() -> Iterator[Loader]:
    """Share one model loader across every session built inside this scope; release it when the scope closes.

    Scopes nest: an inner scope shares the outer one's loader, and only the outermost close releases it. The probe's
    cached clients are dropped on the outermost open (so a client built before the run, on a loader of its own, is not
    reused) and on the outermost close (so the run's models leave with the run).
    """
    global _LOADER, _DEPTH
    with _LOCK:
        opened = _DEPTH == 0
        if opened:
            _LOADER = _new_loader()
        _DEPTH += 1
        loader = _LOADER or _new_loader()
    if opened:
        _release_probe()
    try:
        yield loader
    finally:
        with _LOCK:
            _DEPTH -= 1
            closed = _DEPTH == 0
            if closed:
                _LOADER = None
        if closed:
            _release_probe()
