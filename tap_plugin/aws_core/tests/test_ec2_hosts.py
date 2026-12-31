"""The computing_core host each EC2 instance is, and REPRESENTS_HOST to it (req-aws-collector-ec2-host, SAV-3).

SAV-3's validation examples are tests here: V1 (one edge, kept at one by a second collection), V2 (the walk host ->
instance -> Auto Scaling group with no scanner-owned node) and V3 (a replaced instance: the new pair joined, the old
edge ended). V4 (a host scanned only by tenable) is tenable's side: its host is the same ``(aws-ec2, i-...)`` node.
George chose option b of atc2 Q9 on 2026-12-10 (stackarmor_vdr critical path, RULING.md); withdrawal by scope, not by
writer, is atc2's ruling on the same day.

The rules are pure functions over plain data and are tested first without a grid. The rest runs the whole collector over
the vertical slice's canned AWS and imports through core, under a run stamped the way a collection run's lifecycle
batch is, so the edge-authority claims are judged (and, where a test applies them, removed) exactly as in production.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import jsonschema
import pytest
from tap_plugin.aws_core.collectors.boto3_collector import ec2_hosts
from tap_plugin.aws_core.collectors.boto3_collector.authority import COMPLETE, PARTIAL, claims_for, merge_claims
from tap_plugin.aws_core.collectors.boto3_collector.batch import address_batch, node_anchor
from tap_plugin.aws_core.collectors.boto3_collector.ec2_hosts import (
    HOST_TYPE,
    INSTANCE_TYPE,
    REPRESENTS_HOST,
    SCOPE,
    host_key,
    host_ref,
    host_writes,
)
from tap_plugin.aws_core.collectors.boto3_collector.identity import node_ref
from tap_plugin.aws_core.tests.grid_keys import find_node_id, live_edges, node_id
from tap_plugin.aws_core.tests.run_context_support import run_with_context
from tap_plugin.aws_core.tests.runconfig_support import fake_config
from tap_plugin.computing_core.key_dimensions import HOST_TYPE as HOST_TYPE_DIMENSION

from . import test_boto3_collector_slice as slice_tests

#: Invented, in AWS's shape (SAV-3's own examples are i-0000000000000example and i-0000000000000exampl2, which are
#: not hex; these are their well-formed stand-ins).
OLD = "i-00000000000000e01"
NEW = "i-00000000000000e02"
OTHER_SCOPE = "i-00000000000000e03"
ACCOUNT = slice_tests._ACCOUNT
REGION = "us-east-1"
OTHER_ACCOUNT = "999988887777"
ASG_ARN = (
    f"arn:aws:autoscaling:{REGION}:{ACCOUNT}:autoScalingGroup:00000000-0000-0000-0000-000000000001"
    ":autoScalingGroupName/web"
)
ASG_TYPE = "aws_core__aws_autoscaling_auto_scaling_group"
MANAGES = "MANAGES_EC2_INSTANCE__aws_core"
DIMENSIONS = {"aws.account": ACCOUNT, "aws.region": REGION, "tap.computing.cloud": "aws"}

SPEC = {n: pytest.mark.spec(f"req-aws-collector-ec2-host-{n}") for n in range(1, 8)}


def _instance(instance_id: Any, state: str | None = "running") -> dict[str, Any]:
    """An EC2 instance envelope as the manifest pass sends it (the fields host_writes reads)."""
    return {
        "entity": {
            "ref": node_ref(INSTANCE_TYPE, str(instance_id)),
            "entity_type": INSTANCE_TYPE,
            "name": str(instance_id),
            "dimensions": dict(DIMENSIONS),
        },
        "node": {"instance_id": instance_id, "state": state, "tags": {}, "configuration": {}},
    }


def _holding(*held: str):
    return lambda ids: set(held) & set(ids)


def _edges(writes: Any) -> list[dict[str, Any]]:
    return [e for e in writes.edges if e["edge"]["edge_type"] == REPRESENTS_HOST]


# --- the rules -------------------------------------------------------------------------------------------------------


class TestRules:
    @SPEC[1]
    @SPEC[2]
    def test_an_instance_gets_its_host_by_key_alone_and_one_edge(self) -> None:
        writes = host_writes([_instance(NEW)], hosts_held=_holding())
        (host,) = writes.nodes
        assert host["entity"]["entity_type"] == HOST_TYPE
        assert host["entity"]["dimensions"] == {HOST_TYPE_DIMENSION: "aws-ec2", "tap.computing.cloud": "aws"}
        assert host["node"] == {"stable_id": NEW}, "the shared-fact rule: the key and nothing another writer owns"
        (edge,) = _edges(writes)
        assert (edge["edge"]["from_ref"], edge["edge"]["to_ref"]) == (node_ref(INSTANCE_TYPE, NEW), host_ref(NEW))
        assert edge["edge"]["properties"] == {}
        assert edge["entity"]["dimensions"] == DIMENSIONS, "the edge takes the instance's dimensions"
        assert [reads for _, reads in writes.judged] == [{SCOPE: COMPLETE}]

    @SPEC[2]
    def test_the_host_passes_computing_core_on_write(self) -> None:
        from tap_grid.registry import get_model_class

        (host,) = host_writes([_instance(NEW)], hosts_held=_holding()).nodes
        schema = {"type": "object", "properties": get_model_class(HOST_TYPE).FIELD_CRUD_SCHEMA}
        jsonschema.validate(host["node"], schema)

    @SPEC[2]
    def test_a_held_host_is_not_sent_and_the_edge_names_it_by_key(self) -> None:
        writes = host_writes([_instance(NEW)], hosts_held=_holding(NEW))
        assert writes.nodes == []
        addressed = address_batch([_instance(NEW)], writes.edges)
        (edge,) = addressed.edges
        assert edge["edge"]["from_ref"] == node_ref(INSTANCE_TYPE, NEW)
        assert edge["edge"]["to_key"] == {"entity_type": HOST_TYPE, "key": host_key(NEW)}

    @SPEC[3]
    def test_a_terminated_instance_asserts_no_host_and_claims_its_scope_complete(self) -> None:
        writes = host_writes([_instance(OLD, "terminated")], hosts_held=_holding())
        assert writes.nodes == [] and writes.edges == []
        assert [reads for _, reads in writes.judged] == [{SCOPE: COMPLETE}]

    @SPEC[3]
    def test_shutting_down_still_has_its_host(self) -> None:
        writes = host_writes([_instance(OLD, "shutting-down")], hosts_held=_holding())
        assert len(_edges(writes)) == 1

    @SPEC[4]
    def test_an_id_aws_does_not_issue_makes_nothing_and_claims_nothing_absent(self) -> None:
        writes = host_writes([_instance("not-an-instance")], hosts_held=_holding())
        assert writes.nodes == [] and writes.edges == []
        assert [reads for _, reads in writes.judged] == [{SCOPE: PARTIAL}]
        assert [code for code, _ in writes.notices] == ["EC2_HOST_ID_UNRECOGNISED"]

    @SPEC[2]
    def test_a_failed_lookup_creates_nothing_and_says_so(self) -> None:
        def broken(_ids):
            raise RuntimeError("down")

        writes = host_writes([_instance(NEW)], hosts_held=broken)
        assert writes.nodes == [] and len(_edges(writes)) == 1
        assert [code for code, _ in writes.notices] == ["EC2_HOST_LOOKUP_FAILED"]

    @SPEC[2]
    def test_a_refused_host_type_writes_and_claims_nothing(self) -> None:
        writes = host_writes([_instance(NEW)], hosts_held=_holding(), sensitivity={})
        assert writes.nodes == [] and writes.edges == [] and writes.judged == []
        assert [code for code, _ in writes.notices] == ["EC2_HOST_TYPE_REFUSED"]

    @SPEC[3]
    def test_one_claim_per_instance_in_the_shape_core_accepts(self) -> None:
        writes = host_writes([_instance(NEW), _instance(OLD, "terminated")], hosts_held=_holding())
        claims = merge_claims(
            c
            for envelope, reads in writes.judged
            for c in claims_for(node_anchor(envelope), reads, unclaimable=frozenset())
        )
        assert sorted(
            (c["anchor"]["key"]["instance_id"], c["edge_type"], c["direction"], c["read"]) for c in claims
        ) == [
            (OLD, REPRESENTS_HOST, "outbound", COMPLETE),
            (NEW, REPRESENTS_HOST, "outbound", COMPLETE),
        ]

    def test_other_types_are_left_alone(self) -> None:
        other = {**_instance(NEW), "entity": {**_instance(NEW)["entity"], "entity_type": "aws_core__aws_vpc"}}
        assert host_writes([other], hosts_held=_holding()).judged == []

    def test_the_edge_is_declared_as_designed(self) -> None:
        import json
        from pathlib import Path

        definition = json.loads(
            (Path(ec2_hosts.__file__).parents[2] / "edges" / "REPRESENTS_HOST.edge.json").read_text()
        )
        assert definition["slug"] == REPRESENTS_HOST
        assert (definition["sources"], definition["targets"]) == ([INSTANCE_TYPE], [HOST_TYPE])
        assert definition["identity"] == {"discriminators": []} and "property_schema" not in definition

    @SPEC[6]
    def test_only_the_describe_instances_read_writes_an_instance(self) -> None:
        """Every instance the claims are made at was read by DescribeInstances in the run's own account and region:
        no other manifest entry yields the type, and no custom reader may write it (a reader writes only the types its
        ``reader_sensitivity.json`` rows name). PR 341 review, round 1."""
        import json
        from pathlib import Path

        here = Path(ec2_hosts.__file__).parent
        entries = json.loads((here / "aws_resource_manifest.json").read_text())["entries"]
        assert [e["source"] for e in entries if e["entity_type"] == INSTANCE_TYPE] == [{"aws_op": "DescribeInstances"}]
        rows = json.loads((here / "reader_sensitivity.json").read_text())["rows"]
        assert [r["reader"] for r in rows if r["entity_type"] == INSTANCE_TYPE] == []


# --- the whole run, imported through core ----------------------------------------------------------------------------

_stub_aws = slice_tests._stub_aws
_CANNED = slice_tests._CANNED


def _described(instance_id: str, state: str = "running") -> dict[str, Any]:
    return {
        "InstanceId": instance_id,
        "InstanceType": "t3.micro",
        "State": {"Name": state},
        "ImageId": "ami-00000001",
        "Tags": [],
    }


def _aws(monkeypatch: pytest.MonkeyPatch, *instances: dict[str, Any], group: tuple[str, ...] = ()) -> None:
    """The canned DescribeInstances and, when ``group`` names instances, one Auto Scaling group holding them."""
    monkeypatch.setitem(
        _CANNED, "describe_instances", {"Reservations": [{"OwnerId": ACCOUNT, "Instances": list(instances)}]}
    )
    groups = []
    if group:
        groups = [
            {
                "AutoScalingGroupName": "web",
                "AutoScalingGroupARN": ASG_ARN,
                "MinSize": 1,
                "MaxSize": 2,
                "DesiredCapacity": 1,
                "Instances": [{"InstanceId": i, "LifecycleState": "InService"} for i in group],
                "Tags": [],
            }
        ]
    monkeypatch.setitem(_CANNED, "describe_auto_scaling_groups", {"AutoScalingGroups": groups})


@contextmanager
def _stamped_run() -> Iterator[Any]:
    """Bind a batch stamped as a collection run's lifecycle batch is, so a claim has its read boundary
    (``req-grid-reconcile-edge-authority``: a claim with no producing run proposes nothing)."""
    from tap_grid.batch import create_batch
    from tap_grid.caller_context import CallerContext, get_caller_context, set_caller_context
    from tap_grid.reconcile import RUN_CONFIG_KEY, run_config

    run = create_batch(
        source="t:run",
        name="run",
        description="a test run",
        metadata={RUN_CONFIG_KEY: run_config(authority_off="both", budget=0, collector="test")},
    )
    prior = get_caller_context()
    set_caller_context(CallerContext(user=prior.user if prior else None, batch_id=str(run.entity_id)))
    try:
        yield run
    finally:
        set_caller_context(prior)


def _collect() -> Any:
    from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector

    collector = Boto3Collector(fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7()))
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []
    return collector


def _run_and_apply() -> tuple[Any, dict[str, Any]]:
    """One collection under a stamped run, then the run's edge-authority stage applied, as reconcile applies it with
    the run's authority armed."""
    from tap_grid.reconcile import _apply_edge_authority

    with _stamped_run() as run:
        collector = _collect()
    produced = {str(batch_id) for batch_id, disposition in collector._ctx.produced_batches if disposition == "imported"}
    return collector, _apply_edge_authority(run, produced_batches=produced | {str(run.entity_id)})


def _host_id(instance_id: str) -> uuid.UUID:
    return node_id(HOST_TYPE, host_key(instance_id))


def _represents(instance_id: str, host_of: str | None = None) -> list[Any]:
    instance = find_node_id(INSTANCE_TYPE, instance_id)
    host = find_node_id(HOST_TYPE, host_key(host_of or instance_id))
    if instance is None or host is None:
        return []
    return live_edges(REPRESENTS_HOST, instance, host)


def _all_represents() -> int:
    from tap_grid.models import Edge

    return Edge.objects.filter(edge_type=REPRESENTS_HOST, entity__deleted_at__isnull=True).count()


def _import(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], source: str = "test.scanner") -> None:
    """A batch another writer sends (a scanner such as qualys), outside any collection run."""
    from tap_grid.grift import grift_import
    from tap_grid.grift.upgrade import build_header

    document = {
        "_reserved": {},
        "batches": [
            {
                "batch_entity": {
                    "entity_id": str(uuid.uuid7()),
                    "entity_type": "batch",
                    "name": source,
                    "dimensions": {},
                },
                "batch_node": {"source": source, "name": source, "description": "another writer"},
                "nodes": nodes,
                "edges": edges,
            }
        ],
    }
    document["metadata"] = build_header(document)
    result = grift_import(document)
    assert result.success, [(i.code, i.message) for i in result.errors]


def _host_node(instance_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "entity": {
            "ref": f"h-{instance_id}",
            "entity_type": HOST_TYPE,
            "name": fields.get("name", instance_id),
            "dimensions": {"tap.computing": "host", HOST_TYPE_DIMENSION: "aws-ec2"},
        },
        "node": {"stable_id": instance_id, **fields},
    }


def _instance_node(instance_id: str, account: str, region: str) -> dict[str, Any]:
    return {
        "entity": {
            "ref": f"i-{instance_id}",
            "entity_type": INSTANCE_TYPE,
            "name": instance_id,
            "dimensions": {"aws.account": account, "aws.region": region, "tap.computing.cloud": "aws"},
        },
        "node": {"instance_id": instance_id, "state": "running"},
    }


def _represents_edge(instance_id: str, *, from_ref: str | None = None, to_ref: str | None = None) -> dict[str, Any]:
    ends: dict[str, Any] = {}
    ends.update(
        {"from_ref": from_ref}
        if from_ref
        else {"from_key": {"entity_type": INSTANCE_TYPE, "key": {"instance_id": instance_id}}}
    )
    ends.update({"to_ref": to_ref} if to_ref else {"to_key": {"entity_type": HOST_TYPE, "key": host_key(instance_id)}})
    return {
        "entity": {"ref": f"e-{instance_id}", "entity_type": "edge", "name": REPRESENTS_HOST, "dimensions": {}},
        "edge": {**ends, "edge_type": REPRESENTS_HOST, "properties": {}},
    }


def _proposed_for(edge_ids: set[str]) -> list[dict[str, Any]]:
    from tap_grid.models import BatchEvent, BatchEventType

    return [
        e.metadata
        for e in BatchEvent.objects.filter(event_type=BatchEventType.AUTHORITY_PROPOSED, entity_type="edge")
        if str(e.entity_id) in edge_ids and e.metadata.get("outcome") == "proposed"
    ]


@pytest.mark.django_db
@pytest.mark.usefixtures("_stub_aws")
class TestImportedThroughCore:
    @SPEC[1]
    @SPEC[2]
    def test_v1_exactly_one_edge_and_a_second_collection_leaves_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from tap_grid.services import get_node

        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        host = get_node(_host_id(NEW))
        assert (host.host_type(), host.stable_id) == ("aws-ec2", NEW)
        # The spine keys dimensions by their declaration's id: the classification is there, stated by this writer.
        assert {"v": "aws", "src": "declared"} in host.entity.dimensions.values()
        assert len(_represents(NEW)) == 1
        _run_and_apply()
        assert len(_represents(NEW)) == 1 and _all_represents() == 1
        assert _host_id(NEW) == host.entity_id, "the second collection found the host, it did not make another"

    @SPEC[1]
    @SPEC[2]
    def test_a_retired_host_is_not_held_and_the_next_run_makes_it_again(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A tombstoned host is not live, so the lookup does not count it and the run stages a new one rather than an
        edge to a dead endpoint (PR 341 review, round 1)."""
        from tap_grid.services import delete_node

        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        retired = _host_id(NEW)
        assert delete_node(retired, reason="operator").success
        assert ec2_hosts.hosts_held_on_grid([NEW]) == set()
        _run_and_apply()
        assert _host_id(NEW) != retired and len(_represents(NEW)) == 1

    @SPEC[2]
    def test_a_host_another_writer_made_keeps_what_it_wrote(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from tap_grid.services import get_node

        _import([_host_node(NEW, name="host-1.example", os="Amazon Linux 2023", kind="virtual_machine")], [])
        before = _host_id(NEW)
        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        host = get_node(_host_id(NEW))
        assert host.entity_id == before
        assert (host.name, host.os, host.kind) == ("host-1.example", "Amazon Linux 2023", "virtual_machine")
        assert len(_represents(NEW)) == 1

    @SPEC[5]
    def test_v2_host_to_instance_to_group_with_no_scanner_node(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The walk is made of aws_core and computing_core rows only; this stack installs no scanner plugin."""
        from tap_grid.models import Edge, Entity

        _aws(monkeypatch, _described(NEW), group=(NEW,))
        _run_and_apply()
        host = _host_id(NEW)
        (represents,) = Edge.objects.filter(
            edge_type=REPRESENTS_HOST, to_entity_id=host, entity__deleted_at__isnull=True
        )
        instance = represents.from_entity_id
        (manages,) = Edge.objects.filter(edge_type=MANAGES, to_entity_id=instance, entity__deleted_at__isnull=True)
        group = Entity.objects.get(pk=manages.from_entity_id)
        assert group.entity_type == ASG_TYPE and group.pk == node_id(ASG_TYPE, ASG_ARN)
        walked = {Entity.objects.get(pk=pk).entity_type.split("__")[0] for pk in (host, instance, group.pk)}
        assert walked == {"computing_core", "aws_core"}

    @SPEC[3]
    def test_v3_a_replaced_instance_joins_the_new_pair_and_ends_the_old_edge(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _aws(monkeypatch, _described(OLD), group=(OLD,))
        _run_and_apply()
        (old_edge,) = _represents(OLD)
        # The group replaced the instance: AWS still lists the old one, terminated, beside the new one.
        _aws(monkeypatch, _described(OLD, "terminated"), _described(NEW), group=(NEW,))
        _, record = _run_and_apply()
        assert len(_represents(NEW)) == 1, "the new host and the new instance are joined"
        assert _represents(OLD) == [], "the old edge ended"
        assert str(old_edge.entity_id) in {e["edge_id"] for e in record["entries"] if e["outcome"] == "applied"}
        assert find_node_id(HOST_TYPE, host_key(OLD)) is not None, (
            "the host is a shared fact: aws_core retires the edge only"
        )

    @SPEC[3]
    def test_v3_an_instance_gone_from_the_read_scope_ends_its_edge_with_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No longer listed: reconcile retires the instance from its region's surface, and its edges end with it
        (core's tombstone cascade). The next run, which no longer sees it, writes no edge to it."""
        from tap_grid.services import delete_node

        _aws(monkeypatch, _described(OLD))
        _run_and_apply()
        assert len(_represents(OLD)) == 1
        result = delete_node(node_id(INSTANCE_TYPE, OLD), reason="scope_withdrawn")
        assert result.success, result.errors
        assert _all_represents() == 0
        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        assert _represents(OLD) == [] and len(_represents(NEW)) == 1

    @SPEC[6]
    def test_an_edge_for_an_instance_outside_the_read_scope_survives_a_run(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """atc2, 2026-12-10: an edge whose instance lies in an account or region this run did not read stays, even
        when another writer wrote it."""
        _import(
            [_instance_node(OTHER_SCOPE, OTHER_ACCOUNT, "eu-west-1"), _host_node(OTHER_SCOPE)],
            [_represents_edge(OTHER_SCOPE, from_ref=f"i-{OTHER_SCOPE}", to_ref=f"h-{OTHER_SCOPE}")],
            source="test.qualys",
        )
        (outside,) = _represents(OTHER_SCOPE)
        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        assert _represents(OTHER_SCOPE) == [outside]
        assert _proposed_for({str(outside.entity_id)}) == []

    @SPEC[7]
    def test_a_second_writers_edge_for_the_same_pair_is_the_same_edge_and_kept(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _aws(monkeypatch, _described(NEW))
        _run_and_apply()
        (edge,) = _represents(NEW)
        _import([], [_represents_edge(NEW)], source="test.qualys")
        assert _represents(NEW) == [edge], "one relationship whoever writes it"
        _run_and_apply()
        assert _represents(NEW) == [edge] and _proposed_for({str(edge.entity_id)}) == []

    @SPEC[7]
    def test_aws_ends_the_edge_of_a_terminated_instance_another_writer_still_asserts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """AWS is the authority on whether the instance exists: the scanner's write before the run does not keep it."""
        _aws(monkeypatch, _described(OLD))
        _run_and_apply()
        _import([], [_represents_edge(OLD)], source="test.qualys")
        _aws(monkeypatch, _described(OLD, "terminated"))
        _run_and_apply()
        assert _represents(OLD) == []
