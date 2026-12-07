"""Run contexts for tests that drive the boto3 collector directly (req-tap-cares-run-report).

The collector reports only through the run context core hands `run(self, ctx)`, and binds it to
`self._ctx` for the run. A test builds the context core would build, runs the collector with it (or
binds it before calling a helper), and reads the report back from `collector._ctx`.
"""

from __future__ import annotations

from typing import Any

from tap_cares.run_context import CollectionContext


def with_context(collector: Any) -> Any:
    """Bind a fresh run context to `collector._ctx`, as `run` does, and return the collector."""
    # A bare test context: no CollectionJob behind it, so run=None (tap PR 1737, aws-core-tap#336).
    collector._ctx = CollectionContext(
        collector.config, collector_class=type(collector), registry_key="aws_core:boto3", run=None
    )
    return collector


def run_with_context(collector: Any) -> CollectionContext:
    """Run the collector with a fresh run context; the context stays on `collector._ctx` even if the run raises."""
    with_context(collector)
    collector.run(collector._ctx)
    return collector._ctx
