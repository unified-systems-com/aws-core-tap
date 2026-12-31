"""Inspector and SSM findings FOUND_ON the host of the EC2 instance they concern (aws-core-tap#340, SAV-3).

``req-aws-landing-zone-inspector-compliance-8`` and ``req-aws-core-ssm-compliance-8``. George chose option a of atc2 Q7
on 2026-12-10 (stackarmor_vdr critical path, RULING.md): "compliance_core declares a found-on edge from finding to where
it was found, open on the target side; each scanner writes it". aws_core writes it by slug, never importing
compliance_core, and only while a compliance option is on and the installed compliance_core declares the edge.
"""

from __future__ import annotations

import pytest
from tap_plugin.aws_core.collectors.boto3_collector import compliance, ssm_compliance
from tap_plugin.aws_core.collectors.boto3_collector.compliance import CARRIES, FOUND_ON, NEEDED_EDGES, finding_ref
from tap_plugin.aws_core.collectors.boto3_collector.ec2_hosts import HOST_TYPE, host_key, host_ref
from tap_plugin.aws_core.collectors.boto3_collector.ssm_compliance import source_key
from tap_plugin.aws_core.tests.grid_keys import live_edges, node_id
from tap_plugin.aws_core.tests.test_inspector_compliance import (
    ACCOUNT,
    INSTANCE_ID,
    PARTITION,
    REGION,
    REPO_ARN,
    _collector,
    _inspector_row,
    requires_compliance_core,
    row,
)
from tap_plugin.aws_core.tests.test_ssm_compliance import HYBRID_ID, SCOPE, report

INSPECTOR = pytest.mark.spec("req-aws-landing-zone-inspector-compliance-8")
SSM = pytest.mark.spec("req-aws-core-ssm-compliance-8")


def _found_on(out) -> set[tuple[str, str]]:
    return {(e["edge"]["from_ref"], e["edge"]["to_ref"]) for e in out.edges if e["edge"]["edge_type"] == FOUND_ON}


@INSPECTOR
def test_an_ec2_inspector_finding_is_found_on_its_instances_host() -> None:
    lam = row(
        3, resource_type="AWS_LAMBDA_FUNCTION", resource_id=f"arn:{PARTITION}:lambda:{REGION}:{ACCOUNT}:function:f"
    )
    ecr = row(2, resource_type="AWS_ECR_REPOSITORY", resource_id=REPO_ARN)
    by_arn = row(4, resource_id=f"arn:{PARTITION}:ec2:{REGION}:{ACCOUNT}:instance/{INSTANCE_ID}")
    out = compliance.project([row(1), ecr, lam, by_arn], [])
    assert _found_on(out) == {
        (finding_ref(row(1)["finding_arn"]), host_ref(INSTANCE_ID)),
        (finding_ref(by_arn["finding_arn"]), host_ref(INSTANCE_ID)),
    }, "an EC2 row is found on its host, named by id or ARN; a Lambda or ECR row on none here"
    assert all(e["edge"]["properties"] == {} for e in out.edges if e["edge"]["edge_type"] == FOUND_ON)


@INSPECTOR
def test_no_edge_is_sent_with_a_name() -> None:
    """A name made of an edge's two keys and its type runs past what core's name column takes (this one is 261
    characters), and tap 0.10 writes the name of an edge it already holds, so the second run's batch was refused
    whole (the stored-row test below is that run). The envelope carries none, and nothing is cut short."""
    out = compliance.project([row(1)], [])
    from_key = finding_ref(row(1)["finding_arn"]).partition(":")[2]
    assert len(f"{from_key} {FOUND_ON} {host_ref(INSTANCE_ID).partition(':')[2]}") > 255
    assert out.edges and all("name" not in e["entity"] for e in out.edges)


@INSPECTOR
def test_a_resolved_finding_still_says_where_it_was_found() -> None:
    closed = row(1, status="CLOSED")
    assert _found_on(compliance.project([closed], [])) == {(finding_ref(closed["finding_arn"]), host_ref(INSTANCE_ID))}


@SSM
def test_an_ec2_backed_ssm_finding_is_found_on_its_host_and_a_hybrid_one_on_none() -> None:
    reports = [
        report(INSTANCE_ID, "MISSING"),
        report(HYBRID_ID, "FAILED", kb_id="KB5034441", cves=("CVE-2026-0003",), resource_type="ManagedInstance"),
    ]
    out = ssm_compliance.project(reports, [], account_id=SCOPE)
    ec2 = ssm_compliance.finding_ref(source_key(SCOPE, INSTANCE_ID, "CVE-2026-0001"))
    assert _found_on(out) == {(ec2, host_ref(INSTANCE_ID))}


@INSPECTOR
@SSM
def test_found_on_is_in_the_contract_readiness_checks() -> None:
    assert FOUND_ON in NEEDED_EDGES and FOUND_ON == "FOUND_ON_COMPLIANCE_TARGET__compliance_core"


@requires_compliance_core
@INSPECTOR
@SSM
def test_readiness_refuses_a_compliance_core_without_the_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """A compliance_core that predates the edge is refused while either option is on (the self-test's check)."""
    from tap_grid import constraints

    real = constraints.get_edge_type_constraints
    monkeypatch.setattr(constraints, "get_edge_type_constraints", lambda e: None if e == FOUND_ON else real(e))
    assert (
        compliance.readiness()
        == f"compliance_core {compliance._plugin_version()} does not register the edge {FOUND_ON}"
    )


@pytest.mark.django_db
@requires_compliance_core
@INSPECTOR
def test_the_stored_row_is_projected_found_on_the_live_host() -> None:
    from tap_grid.registry import get_model_class
    from tap_grid.services import create_node

    from tap_plugin.aws_core.tests.test_ec2_hosts import _host_node, _import

    create_node("aws_core__aws_ec2_instance", {"name": "i", "instance_id": INSTANCE_ID})
    _import([_host_node(INSTANCE_ID)], [])
    _inspector_row(1)
    collector = _collector()
    assert collector._project_inspector_findings({"inspector_compliance_findings": True}, ACCOUNT) is None
    (finding,) = get_model_class(compliance.FINDING).objects.filter(source="aws_inspector")
    host = node_id(HOST_TYPE, host_key(INSTANCE_ID))
    assert len(live_edges(FOUND_ON, finding.entity_id, host)) == 1
    assert len(live_edges(CARRIES, node_id("aws_core__aws_ec2_instance", INSTANCE_ID), finding.entity_id)) == 1
    # Written again by the next run, still one edge.
    assert collector._project_inspector_findings({"inspector_compliance_findings": True}, ACCOUNT) is None
    assert len(live_edges(FOUND_ON, finding.entity_id, host)) == 1
