"""The computing_core host each EC2 instance is, and the edge that says so (aws-core-tap#340, SAV-3).

Spec: specs/spec-aws-core-collector-v0.md (req-aws-collector-ec2-host). George chose option b of atc2 Q9 on 2026-12-10
(stackarmor_vdr critical path, RULING.md): "aws_core writes the host<->EC2 edge from its EC2 collection; qualys also
writes it, behind its optional aws_core setting". Withdrawal by scope, not by writer, is atc2's ruling the same day.

computing_core names an EC2-backed host ``(aws-ec2, <instance id>)`` and says joining two nodes that share an id is a
separate assertion, never an inference (``computing_core.models.host``). This module makes that assertion for every
instance the run's EC2 collection wrote:

    aws_ec2_instance -REPRESENTS_HOST-> computing_core__host (tap.computing.host_type aws-ec2, stable_id = InstanceId)

- **The host, under the shared-fact rule.** A host the grid does not hold is created with its key alone (the host type
  on the envelope's dimensions, ``stable_id`` in the payload) and ``tap.computing.cloud`` ``aws``. A host the grid
  already holds is not sent at all: the edge names it by key, so nothing another writer stated about it (its name, OS,
  kind) is touched. A lookup that fails creates nothing and names every host by key, the write that is safe either way;
  the permissive import skips an edge to a host nothing live answers to.
- **Withdrawn by scope, never by writer.** The edge is one relationship whoever writes it (qualys writes the same slug,
  with no discriminators, so the same pairing is the same edge). Every instance the run wrote carries one
  ``REPRESENTS_HOST`` outbound authority claim, ``complete``: its one edge is the whole set. A ``terminated`` instance
  (still listed by ``DescribeInstances`` for a while after it ends) asserts none, so its edge is proposed for removal.
  An instance no longer listed in an account and region the run read is retired by that listing's completeness surface,
  and its edges end with it. An instance in an account or region the run did not read has no anchor, no claim and no
  surface here, so its edge is left as it is.
- **Not a manifest edge rule.** The target is another plugin's type, which the rule fence drops, and core never mints an
  edge's missing endpoint, so the host has to be staged in the same batch (the ECS image host's reason, ecs.py).

Every decision is a pure function of plain data (:func:`host_writes`), with the grid read injected.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from tap_plugin.aws_core.host_keys import AWS_EC2
from tap_plugin.computing_core.key_dimensions import HOST_TYPE_ENTRY
from tap_plugin.computing_core.key_dimensions import HOST_TYPE as HOST_TYPE_DIMENSION

from .authority import COMPLETE, PARTIAL
from .edges import edge_envelope
from .identity import composite_natural_key, node_ref

INSTANCE_TYPE = "aws_core__aws_ec2_instance"
HOST_TYPE = "computing_core__host"
REPRESENTS_HOST = "REPRESENTS_HOST__aws_core"
#: The one authority scope this module claims, at each instance.
SCOPE = (REPRESENTS_HOST, "outbound")
#: computing_core's classification dimension (its spec: "every AWS host" is ``tap.computing.cloud``'s job).
CLOUD_DIMENSION = "tap.computing.cloud"
CLOUD = "aws"
#: The custom-reader name the host's row carries in ``reader_sensitivity.json``.
READER = "ec2_hosts"
#: ``State.Name`` values for an instance that no longer exists as a host. ``terminated`` is the end state AWS keeps
#: listing for a while; ``shutting-down`` is not here, since the host still runs until it is terminated.
GONE_STATES: frozenset[str] = frozenset({"terminated"})
#: An instance id as AWS issues it (8 or 17 hex digits), the shape computing_core's aws-ec2 convention names.
_INSTANCE_ID_RE = re.compile(r"i-[0-9a-f]{8}(?:[0-9a-f]{9})?")

#: ``hosts_held(instance_ids)``: of these instance ids, those whose aws-ec2 host the grid holds live.
HostsHeld = Callable[[Iterable[str]], set[str]]


def host_key(instance_id: str) -> dict[str, str]:
    """An EC2 host's natural key in its declared spelling: ``{"dimension:tap.computing.host_type": "aws-ec2",
    "stable_id": instance_id}``."""
    return {HOST_TYPE_ENTRY: AWS_EC2, "stable_id": instance_id}


def host_ref(instance_id: str) -> str:
    """The batch ref of an EC2 host (its composite key, so an endpoint naming it splits back to the key)."""
    return node_ref(HOST_TYPE, composite_natural_key(host_key(instance_id)))


def well_formed_instance_id(value: Any) -> str | None:
    """``value`` when it is an instance id AWS issues, else None."""
    return value if isinstance(value, str) and _INSTANCE_ID_RE.fullmatch(value) else None


def hosts_held_on_grid(instance_ids: Iterable[str]) -> set[str]:
    """The production :data:`HostsHeld`: the ids whose ``(aws-ec2, id)`` host is live on the grid, in one query.

    The host type is a key dimension, read from the spine as core reads it (``constituting_properties``), so a host of
    another type that happens to share a ``stable_id`` is not counted.
    """
    from tap_grid.natural_key import constituting_properties
    from tap_grid.registry import get_model_class

    wanted = set(instance_ids)
    if not wanted:
        return set()
    model = get_model_class(HOST_TYPE)
    names = model.NATURAL_KEY
    held: set[str] = set()
    for row in model.objects.filter(stable_id__in=wanted).select_related("entity"):
        values = constituting_properties(names, {"stable_id": row.stable_id}, row.entity.dimensions)
        if values.get(HOST_TYPE_ENTRY) == AWS_EC2:
            held.add(str(row.stable_id))
    return held


@dataclass
class HostWrites:
    """The hosts, edges and authority reads one run stages for its EC2 instances, and what it could not decide."""

    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    #: ``(instance envelope, {scope: read})``, in the shape the collector's ``judged`` list takes.
    judged: list[tuple[dict[str, Any], dict[tuple[str, str], str]]] = field(default_factory=list)
    #: ``(code, message)`` for the run log.
    notices: list[tuple[str, str]] = field(default_factory=list)


def _host_envelope(instance_id: str) -> dict[str, Any]:
    """A host the grid does not hold: its key and the cloud classification, nothing else (the shared-fact rule)."""
    return {
        "entity": {
            "ref": host_ref(instance_id),
            "entity_type": HOST_TYPE,
            "name": instance_id,
            "dimensions": {HOST_TYPE_DIMENSION: AWS_EC2, CLOUD_DIMENSION: CLOUD},
        },
        "node": {"stable_id": instance_id},
    }


def host_writes(
    instance_envelopes: Iterable[Mapping[str, Any]],
    *,
    hosts_held: HostsHeld = hosts_held_on_grid,
    sensitivity: Mapping[str, Mapping[str, Any]] | None = None,
) -> HostWrites:
    """The hosts, ``REPRESENTS_HOST`` edges and authority reads for the EC2 instance envelopes this batch carries.

    - An instance in a :data:`GONE_STATES` state gets no host and no edge, and its read is ``complete``: it asserts no
      host, so the edge it had is proposed for removal.
    - An instance whose id is not one AWS issues gets nothing, and its read is ``partial`` (nothing is claimed absent).
    - Every other instance gets its host, created where absent (:func:`_host_envelope`), the edge, and a ``complete``
      read. The edge takes the instance's dimensions, as its manifest edges do.
    - A type whose ``reader_sensitivity.json`` row is missing, unreviewed or names a credential is not written, and
      then no edge or claim is made either (the custom-reader rule, :func:`.organizations.sensitivity_refusal`).
    """
    from .organizations import reader_sensitivity, sensitivity_refusal

    out = HostWrites()
    declared = dict(reader_sensitivity(READER) if sensitivity is None else sensitivity)
    refused = sensitivity_refusal(HOST_TYPE, declared)
    if refused is not None:
        out.notices.append(("EC2_HOST_TYPE_REFUSED", f"{HOST_TYPE}: not written, {refused}"))
        return out

    wanted: dict[str, Mapping[str, Any]] = {}
    for envelope in instance_envelopes:
        if envelope["entity"]["entity_type"] != INSTANCE_TYPE:
            continue
        fields = envelope.get("node") or {}
        if fields.get("state") in GONE_STATES:
            out.judged.append((dict(envelope), {SCOPE: COMPLETE}))
            continue
        instance_id = well_formed_instance_id(fields.get("instance_id"))
        if instance_id is None:
            out.judged.append((dict(envelope), {SCOPE: PARTIAL}))
            out.notices.append(
                (
                    "EC2_HOST_ID_UNRECOGNISED",
                    (
                        f"{envelope['entity']['ref']}: instance id {fields.get('instance_id')!r} is not an EC2 "
                        "instance id; no host and no REPRESENTS_HOST edge, and none is claimed absent"
                    ),
                )
            )
            continue
        wanted.setdefault(instance_id, envelope)
    if not wanted:
        return out

    try:
        held = set(hosts_held(sorted(wanted)))
    except Exception as exc:  # noqa: BLE001 — recorded, and the write that is safe either way is sent
        held = set(wanted)
        out.notices.append(
            (
                "EC2_HOST_LOOKUP_FAILED",
                (
                    f"the grid lookup of {len(wanted)} EC2 host(s) failed ({type(exc).__name__}); no host was created "
                    "and each REPRESENTS_HOST edge names its host by key, so one the grid does not hold is skipped"
                ),
            )
        )
    for instance_id, envelope in sorted(wanted.items()):
        if instance_id not in held:
            out.nodes.append(_host_envelope(instance_id))
        out.edges.append(
            edge_envelope(
                REPRESENTS_HOST,
                from_ref=str(envelope["entity"]["ref"]),
                to_ref=host_ref(instance_id),
                dimensions=dict(envelope["entity"].get("dimensions") or {}),
            )
        )
        out.judged.append((dict(envelope), {SCOPE: COMPLETE}))
    return out
