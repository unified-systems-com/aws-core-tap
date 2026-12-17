"""Security findings and Config rule compliance, collect-only (aws-core-tap#76, spec-aws-core-landing-zone.md).

The same three layers as ``test_landing_zone.py``, over the same canned GovCloud management account
(``govcloud()``), extended with findings: the reader against a PAGINATING fake (no grid); one run of
the real ``Boto3Collector`` whose batch the grid must accept; and the six new falsifiers against real
grid rows and a fake client. No AWS call is made.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from tap_plugin.aws_core.collectors.boto3_collector.findings import (
    ACCESS_ANALYZER_FINDING,
    CONCERNS_RESOURCE,
    CONFIG_RULE,
    CONFORMANCE_PACK,
    EVALUATED_UNDER_STANDARD,
    GUARDDUTY_FINDING,
    HOLDS_ACCESS_ANALYZER_FINDING,
    HOLDS_GUARDDUTY_FINDING,
    HOLDS_SECURITYHUB_FINDING,
    HOLDS_STANDARDS_SUBSCRIPTION,
    HOSTS_CONFIG_RULE,
    HOSTS_CONFORMANCE_PACK,
    SECURITYHUB_FINDING,
    SECURITYHUB_SEVERITY_LABELS,
    STANDARDS_SUBSCRIPTION,
    FindingsLimits,
    analyzer_finding_key,
    guardduty_severity_label,
    securityhub_finding_key,
)
from tap_plugin.aws_core.collectors.boto3_collector.identity import composite_natural_key
from tap_plugin.aws_core.collectors.boto3_collector.landing_zone import (
    ACCESS_ANALYZER,
    CONTAINMENT_SURFACES,
    GUARDDUTY_DETECTOR,
    READER,
    SECURITYHUB_HUB,
    regional_key,
)
from tap_plugin.aws_core.falsifiers import (
    AccessAnalyzerFindingFalsifier,
    ConfigRuleFalsifier,
    ConformancePackFalsifier,
    GuardDutyFindingFalsifier,
    SecurityHubFindingFalsifier,
    StandardsSubscriptionFalsifier,
)

from tap_grid.falsifier_testing import CASE_DROPPED, CASE_FORBIDDEN, CASE_PRESENT, CASE_REIDENTIFIED, run_four_cases
from tap_grid.falsifiers import DROPPED_FROM_OBSERVATION, PRESENT_AT_PROBE, UNDETERMINED, unsupported
from tap_grid.services import get_node

from .test_landing_zone import (
    ANALYZER_ARN,
    DETECTOR_ID,
    EAST,
    HUB_ARN,
    MGMT,
    PARTITION,
    REGIONS,
    UNUSED_ANALYZER_ARN,
    WEST,
    FakeAws,
    ProbeSession,
    _cand,
    _codes,
    _ctx,
    _edges,
    _err,
    _id,
    _nodes,
    _one,
    _parent,
    _regional,
    _row,
    _Session,
    _supported,
    by,
    collect,
    govcloud,
    paged,
)
from tap_plugin.aws_core.tests.run_context_support import run_with_context
from tap_plugin.aws_core.tests.runconfig_support import install

DETECTOR_KEY = regional_key(MGMT, WEST, DETECTOR_ID)
INSTANCE_ID = "i-0abc1234def567890"
BUCKET_NAME = "gov-data-bucket"
BUCKET_ARN = f"arn:{PARTITION}:s3:::{BUCKET_NAME}"
ROLE_ARN = f"arn:{PARTITION}:iam::{MGMT}:role/CrossAccountAudit"
CANARY_IP = "198.51.100.77"
#: An Access Analyzer condition value: kept (George Q204, 2026-12-17).
CONDITION_VALUE = "203.0.113.0/24"
CANARY_TEXT = "canary-description-must-not-be-stored"

FSBP_ID = "standards/aws-foundational-security-best-practices/v/1.0.0"
NIST_ID = "standards/nist-800-53/v/5.0.0"
FSBP_SUB = f"arn:{PARTITION}:securityhub:{WEST}:{MGMT}:subscription/aws-foundational-security-best-practices/v/1.0.0"
NIST_SUB = f"arn:{PARTITION}:securityhub:{WEST}:{MGMT}:subscription/nist-800-53/v/5.0.0"
SH_PRODUCT = f"arn:{PARTITION}:securityhub:{WEST}::product/aws/securityhub"
RULE_ARN = f"arn:{PARTITION}:config:{WEST}:{MGMT}:config-rule/config-rule-aaaa11"
LINKED_RULE_ARN = (
    f"arn:{PARTITION}:config:{WEST}:{MGMT}:config-rule/aws-service-rule/securityhub.amazonaws.com/config-rule-bbbb22"
)
PACK_ARN = f"arn:{PARTITION}:config:{WEST}:{MGMT}:conformance-pack/gw-baseline/conformance-pack-cccc33"


def _gd_arn(finding_id: str) -> str:
    return f"arn:{PARTITION}:guardduty:{WEST}:{MGMT}:detector/{DETECTOR_ID}/finding/{finding_id}"


def _gd_finding(finding_id: str, severity: float, **extra: Any) -> dict[str, Any]:
    finding: dict[str, Any] = {
        "Id": finding_id,
        "Arn": _gd_arn(finding_id),
        "AccountId": MGMT,
        "Region": WEST,
        "Type": "Recon:EC2/PortProbeUnprotectedPort",
        "Severity": severity,
        "Title": f"Unprotected port on EC2 instance {INSTANCE_ID} is being probed.",
        "Description": CANARY_TEXT,
        "CreatedAt": "2026-10-01T00:00:00.000Z",
        "UpdatedAt": "2026-10-02T00:00:00.000Z",
        "Resource": {"ResourceType": "Instance", "InstanceDetails": {"InstanceId": INSTANCE_ID}},
        "Service": {
            "Archived": False,
            "Count": 7,
            "EventFirstSeen": "2026-10-01T00:00:00.000Z",
            "EventLastSeen": "2026-10-02T00:00:00.000Z",
            "Action": {"NetworkConnectionAction": {"RemoteIpDetails": {"IpAddressV4": CANARY_IP}}},
        },
    }
    finding.update(extra)
    return finding


GD_FINDINGS = {
    "gd-high": _gd_finding("gd-high", 8.0),
    "gd-medium": _gd_finding(
        "gd-medium",
        5.0,
        Type="Policy:S3/BucketBlockPublicAccessDisabled",
        Resource={"ResourceType": "S3Bucket", "S3BucketDetails": [{"Name": BUCKET_NAME, "Arn": BUCKET_ARN}]},
    ),
    "gd-low": _gd_finding(
        "gd-low",
        2.0,
        Type="Recon:IAMUser/UserPermissions",
        Resource={
            "ResourceType": "AccessKey",
            "AccessKeyDetails": {"UserName": "ci-deployer", "UserType": "IAMUser", "AccessKeyId": "AKIAEXAMPLE"},
        },
    ),
}


def _sh_finding(finding_id: str, label: str, **extra: Any) -> dict[str, Any]:
    finding: dict[str, Any] = {
        "SchemaVersion": "2018-10-08",
        "Id": f"arn:{PARTITION}:securityhub:{WEST}:{MGMT}:security-control/{finding_id}/finding/1",
        "ProductArn": SH_PRODUCT,
        "ProductName": "Security Hub",
        "GeneratorId": f"security-control/{finding_id}",
        "AwsAccountId": MGMT,
        "Region": WEST,
        "Title": f"Control {finding_id}",
        "Description": CANARY_TEXT,
        "Severity": {"Label": label},
        "Workflow": {"Status": "NEW"},
        "RecordState": "ACTIVE",
        "FirstObservedAt": "2026-09-30T00:00:00.000Z",
        "LastObservedAt": "2026-10-02T00:00:00.000Z",
        "CreatedAt": "2026-09-30T00:00:00.000Z",
        "UpdatedAt": "2026-10-02T00:00:00.000Z",
        "Resources": [{"Type": "AwsEc2Instance", "Id": f"arn:{PARTITION}:ec2:{WEST}:{MGMT}:instance/{INSTANCE_ID}"}],
        "Network": {"SourceIpV4": CANARY_IP},
    }
    finding.update(extra)
    return finding


SH_CONTROL = _sh_finding(
    "EC2.8",
    "HIGH",
    Compliance={
        "Status": "FAILED",
        "SecurityControlId": "EC2.8",
        "AssociatedStandards": [
            {"StandardsId": FSBP_ID},
            {"StandardsId": NIST_ID},
            {"StandardsId": "standards/not-enabled/v/1"},
        ],
    },
)
SH_PASSED = _sh_finding(
    "S3.1",
    "INFORMATIONAL",
    Compliance={"Status": "PASSED", "SecurityControlId": "S3.1", "AssociatedStandards": [{"StandardsId": FSBP_ID}]},
    Resources=[{"Type": "AwsS3Bucket", "Id": BUCKET_ARN}],
)


def _sh_handler(table: dict[str, list[list[dict[str, Any]]]], closed: list[list[dict[str, Any]]] | None = None) -> Any:
    """Security Hub GetFindings: answers the active reads by their SeverityLabel filter, and the
    archived read (RecordState ARCHIVED, no label) with ``closed``, paginated."""

    def handler(region: str, kwargs: dict[str, Any]) -> Any:
        if kwargs["Filters"]["RecordState"][0]["Value"] == "ARCHIVED":
            return paged("Findings", *(closed or [[]]))(region, kwargs)
        label = kwargs["Filters"]["SeverityLabel"][0]["Value"]
        pages = table.get(label) or [[]]
        return paged("Findings", *pages)(region, kwargs)

    return handler


def _gd_list(active: list[list[str]], closed: list[list[str]] | None = None) -> Any:
    """GuardDuty ListFindings: the unarchived read gets ``active``, the archived read ``closed``."""

    def handler(region: str, kwargs: dict[str, Any]) -> Any:
        archived = kwargs["FindingCriteria"]["Criterion"]["service.archived"]["Equals"] == ["true"]
        return paged("FindingIds", *((closed or [[]]) if archived else active))(region, kwargs)

    return handler


def _aa_list(active: list[list[dict[str, Any]]], closed: list[list[dict[str, Any]]] | None = None) -> Any:
    """Access Analyzer ListFindings(V2): the ACTIVE read gets ``active``, the ARCHIVED/RESOLVED read ``closed``."""

    def handler(region: str, kwargs: dict[str, Any]) -> Any:
        pages = active if kwargs["filter"]["status"]["eq"] == ["ACTIVE"] else (closed or [[]])
        return paged("findings", *pages, token="nextToken")(region, kwargs)

    return handler


def _inspector_list() -> Any:
    def handler(_region: str, kwargs: dict[str, Any]) -> Any:
        criteria = kwargs["filterCriteria"]
        kind, status = criteria["findingType"][0]["value"], criteria["findingStatus"][0]["value"]
        if status != "ACTIVE" or kind == "CODE_VULNERABILITY":
            return {"findings": []}
        if kind == "NETWORK_REACHABILITY":
            return {
                "findings": [
                    {
                        "findingArn": f"arn:{PARTITION}:inspector2:{WEST}:{MGMT}:finding/{2:032x}",
                        "awsAccountId": MGMT,
                        "type": "NETWORK_REACHABILITY",
                        "title": "Port 22 is reachable from an Internet Gateway",
                        "description": "Port 22 is reachable.",
                        "remediation": {},
                        "severity": "MEDIUM",
                        "firstObservedAt": "2026-11-01T00:00:00Z",
                        "lastObservedAt": "2026-11-01T00:00:00Z",
                        "status": "ACTIVE",
                        "resources": [{"type": "AWS_EC2_INSTANCE", "id": INSTANCE_ID, "region": WEST}],
                        "networkReachabilityDetails": {
                            "openPortRange": {"begin": 22, "end": 22},
                            "protocol": "TCP",
                            "networkPath": {"steps": [{"componentId": "igw-0a1b", "componentType": "X"}]},
                        },
                    }
                ]
            }
        return {
            "findings": [
                {
                    "findingArn": f"arn:{PARTITION}:inspector2:{WEST}:{MGMT}:finding/{1:032x}",
                    "awsAccountId": MGMT,
                    "type": "PACKAGE_VULNERABILITY",
                    "title": "CVE-2026-0001 - openssl",
                    "description": "A flaw in openssl.",
                    "remediation": {},
                    "severity": "HIGH",
                    "firstObservedAt": "2026-11-01T00:00:00Z",
                    "lastObservedAt": "2026-11-01T00:00:00Z",
                    "status": "ACTIVE",
                    "resources": [{"type": "AWS_EC2_INSTANCE", "id": INSTANCE_ID, "region": WEST}],
                    "packageVulnerabilityDetails": {"vulnerabilityId": "CVE-2026-0001", "source": "NVD"},
                }
            ]
        }

    return handler


def with_findings(aws: FakeAws | None = None) -> FakeAws:
    """``govcloud()`` with findings in us-gov-west-1, Config rules and a conformance pack."""
    aws = aws or govcloud()
    aws.on("guardduty", "list_findings", _gd_list([["gd-high", "gd-medium"], ["gd-low"]]), region=WEST)
    # One active Inspector package finding in west (aws-core-tap#261; the reads themselves are tested against
    # botocore's model in test_inspector_findings.py).
    aws.on("inspector2", "list_findings", _inspector_list(), region=WEST)
    aws.on(
        "guardduty",
        "get_findings",
        lambda _r, kw: {"Findings": [GD_FINDINGS[i] for i in kw["FindingIds"] if i in GD_FINDINGS]},
    )
    aws.on(
        "guardduty",
        "get_findings_statistics",
        {
            "FindingStatistics": {
                "GroupedBySeverity": [
                    {"Severity": 8.0, "TotalFindings": 4},
                    {"Severity": 7.5, "TotalFindings": 1},
                    {"Severity": 5.0, "TotalFindings": 2},
                    {"Severity": 2.0, "TotalFindings": 9},
                ]
            }
        },
    )
    aws.on(
        "securityhub",
        "get_enabled_standards",
        paged(
            "StandardsSubscriptions",
            [
                {
                    "StandardsSubscriptionArn": FSBP_SUB,
                    "StandardsArn": f"arn:{PARTITION}:securityhub:{WEST}::{FSBP_ID}",
                    "StandardsStatus": "READY",
                    "StandardsInput": {"secret-ish": "not stored"},
                }
            ],
            [
                {
                    "StandardsSubscriptionArn": NIST_SUB,
                    "StandardsArn": f"arn:{PARTITION}:securityhub:{WEST}::{NIST_ID}",
                    "StandardsStatus": "READY",
                    "StandardsControlsUpdatable": "READY_FOR_UPDATES",
                }
            ],
        ),
    )
    aws.on(
        "securityhub",
        "get_findings",
        _sh_handler({"HIGH": [[SH_CONTROL]], "INFORMATIONAL": [[], [SH_PASSED]]}),
        region=WEST,
    )
    aws.on(
        "accessanalyzer",
        "list_findings",
        _aa_list(
            [
                [
                {
                    "id": "aa-ext-1",
                    "resource": BUCKET_ARN,
                    "resourceType": "AWS::S3::Bucket",
                    "resourceOwnerAccount": MGMT,
                    "status": "ACTIVE",
                    "isPublic": False,
                    "principal": {"AWS": "999999999999"},
                    "action": ["s3:GetObject", "s3:ListBucket"],
                    "condition": {"aws:SourceIp": CONDITION_VALUE},
                    "createdAt": "2026-10-01T00:00:00Z",
                    "analyzedAt": "2026-10-01T00:00:00Z",
                    "updatedAt": "2026-10-01T00:00:00Z",
                }
                ]
            ],
        ),
    )
    aws.on(
        "accessanalyzer",
        "list_findings_v2",
        _aa_list(
            [
                [
                {
                    "id": "aa-unused-1",
                    "resource": ROLE_ARN,
                    "resourceType": "AWS::IAM::Role",
                    "resourceOwnerAccount": MGMT,
                    "status": "ACTIVE",
                    "findingType": "UnusedIAMRole",
                    "createdAt": "2026-10-01T00:00:00Z",
                    "analyzedAt": "2026-10-01T00:00:00Z",
                    "updatedAt": "2026-10-01T00:00:00Z",
                }
                ]
            ],
        ),
    )
    aws.on(
        "config",
        "describe_config_rules",
        paged(
            "ConfigRules",
            [
                {
                    "ConfigRuleName": "s3-bucket-public-read-prohibited",
                    "ConfigRuleArn": RULE_ARN,
                    "ConfigRuleId": "config-rule-aaaa11",
                    "Description": "Checks public read",
                    "Source": {"Owner": "AWS", "SourceIdentifier": "S3_BUCKET_PUBLIC_READ_PROHIBITED"},
                    "InputParameters": '{"canary": "' + CANARY_TEXT + '"}',
                    "ConfigRuleState": "ACTIVE",
                }
            ],
            [
                {
                    "ConfigRuleName": "securityhub-ec2-imdsv2-check-1a2b3c",
                    "ConfigRuleArn": LINKED_RULE_ARN,
                    "Source": {"Owner": "AWS", "SourceIdentifier": "EC2_IMDSV2_CHECK"},
                    "ConfigRuleState": "ACTIVE",
                    "CreatedBy": "securityhub.amazonaws.com",
                }
            ],
        ),
        region=WEST,
    )
    aws.on(
        "config",
        "describe_compliance_by_config_rule",
        paged(
            "ComplianceByConfigRules",
            [
                {
                    "ConfigRuleName": "s3-bucket-public-read-prohibited",
                    "Compliance": {
                        "ComplianceType": "NON_COMPLIANT",
                        "ComplianceContributorCount": {"CappedCount": 3, "CapExceeded": False},
                    },
                }
            ],
        ),
        region=WEST,
    )
    aws.on(
        "config",
        "describe_conformance_packs",
        paged(
            "ConformancePackDetails",
            [
                {
                    "ConformancePackName": "gw-baseline",
                    "ConformancePackArn": PACK_ARN,
                    "ConformancePackId": "conformance-pack-cccc33",
                    "DeliveryS3Bucket": "gw-conformance",
                    "ConformancePackInputParameters": [{"ParameterName": "p", "ParameterValue": CANARY_TEXT}],
                }
            ],
        ),
        region=WEST,
    )
    aws.on(
        "config",
        "get_conformance_pack_compliance_summary",
        lambda _r, kw: {
            "ConformancePackComplianceSummaryList": [
                {"ConformancePackName": n, "ConformancePackComplianceStatus": "NON_COMPLIANT"}
                for n in kw["ConformancePackNames"]
            ]
        },
    )
    return aws


def _surface_dict(read: Any, edge_type: str, subject: str) -> dict[str, Any]:
    return _parent(read, edge_type, subject).surface([])


# ---------------------------------------------------------------------------
# GuardDuty
# ---------------------------------------------------------------------------


class TestGuardDuty:
    @pytest.mark.spec("req-aws-landing-zone-findings-1", "req-aws-landing-zone-findings-5")
    def test_active_findings_are_contained_by_the_detector(self) -> None:
        aws = with_findings()
        read = collect(aws)
        findings = {n["node"]["finding_id"]: n["node"] for n in _nodes(read, GUARDDUTY_FINDING)}
        assert set(findings) == {"gd-high", "gd-medium", "gd-low"}, "ListFindings is read to its last page"
        high = findings["gd-high"]
        assert (high["severity"], high["severity_label"], high["count"], high["archived"]) == (8.0, "HIGH", 7, False)
        assert (high["resource_type"], high["resource_id"], high["detector_id"]) == (
            "Instance",
            INSTANCE_ID,
            DETECTOR_ID,
        )
        assert high["first_seen"] == "2026-10-01T00:00:00.000Z" and high["tags"] == {}
        detector = _id(GUARDDUTY_DETECTOR, DETECTOR_KEY)
        assert {f for f, _ in _edges(read, HOLDS_GUARDDUTY_FINDING)} == {detector}
        assert len(_edges(read, HOLDS_GUARDDUTY_FINDING)) == 3

    @pytest.mark.spec("req-aws-landing-zone-findings-1")
    def test_the_read_is_unarchived_own_account_most_severe_first(self) -> None:
        aws = with_findings()
        collect(aws)
        [first, *_] = [kw for s, r, op, kw in aws.calls if (s, op) == ("guardduty", "list_findings")]
        assert first["FindingCriteria"] == {
            "Criterion": {"service.archived": {"Equals": ["false"]}, "accountId": {"Equals": [MGMT]}}
        }
        assert first["SortCriteria"] == {"AttributeName": "severity", "OrderBy": "DESC"}
        assert first["MaxResults"] == 50
        gets = [kw for s, r, op, kw in aws.calls if (s, op) == ("guardduty", "get_findings")]
        assert all(len(kw["FindingIds"]) <= 50 for kw in gets)

    @pytest.mark.spec("req-aws-landing-zone-findings-2")
    def test_references_to_the_instance_bucket_and_user_by_natural_key(self) -> None:
        read = collect(with_findings())
        targets = {to for _f, to in _edges(read, CONCERNS_RESOURCE)}
        assert _id("aws_core__aws_ec2_instance", INSTANCE_ID) in targets
        assert _id("aws_core__aws_s3_bucket", BUCKET_ARN) in targets
        assert _id("aws_core__aws_iam_user", f"arn:{PARTITION}:iam::{MGMT}:user/ci-deployer") in targets

    @pytest.mark.spec("req-aws-landing-zone-findings-4")
    def test_detector_carries_exact_severity_totals_from_statistics(self) -> None:
        detector = _one(collect(with_findings()), GUARDDUTY_DETECTOR)
        assert detector["active_finding_counts"] == {"HIGH": 5, "MEDIUM": 2, "LOW": 9}
        assert (detector["active_finding_counts_complete"], detector["active_findings_truncated"]) == (True, False)

    @pytest.mark.spec("req-aws-landing-zone-findings-3", "req-aws-landing-zone-findings-4")
    def test_a_limit_truncates_and_failed_statistics_fall_back_to_a_lower_bound(self) -> None:
        aws = with_findings()
        aws.on("guardduty", "get_findings_statistics", _err("BadRequestException"))
        read = collect(aws, limits=FindingsLimits(max_per_region=2))
        assert {n["node"]["finding_id"] for n in _nodes(read, GUARDDUTY_FINDING)} == {"gd-high", "gd-medium"}
        detector = _one(read, GUARDDUTY_DETECTOR)
        assert detector["active_finding_counts"] == {"HIGH": 1, "MEDIUM": 1}
        assert (detector["active_finding_counts_complete"], detector["active_findings_truncated"]) == (False, True)
        surface = _surface_dict(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface["enumeration_complete"] is False
        assert surface["reasons"]["truncated"].startswith(
            "truncated: the read stopped at the per-region limit of 2 guardduty findings (findings_max_per_region)"
        )

    @pytest.mark.spec("req-aws-landing-zone-findings-3", "req-grid-reconcile-evidence-4")
    def test_surface_is_filtered_uncontrolled_and_never_complete(self) -> None:
        read = collect(with_findings())
        surface = _surface_dict(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface["filter"] == (
            f"guardduty:ListFindings service.archived=false, accountId={MGMT}; "
            f"and service.archived=true, accountId={MGMT}, updatedAt in the last 30 days"
        )
        assert surface["filter_control"] is None
        assert surface["enumeration_complete"] is False and surface["scope_authorized"] is True
        assert surface["reasons"]["enumeration_complete"].startswith("filter_uncontrolled")
        assert "truncated" not in surface["reasons"]
        assert surface["count_observed"] == 3 and surface["admitted"] is True

    def test_a_failed_get_findings_withdraws_admitted(self) -> None:
        aws = with_findings()
        aws.on("guardduty", "get_findings", _err("InternalServerErrorException"))
        read = collect(aws)
        assert _nodes(read, GUARDDUTY_FINDING) == []
        surface = _parent(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface.admitted is False

    def test_a_failed_listing_leaves_truncation_unknown(self) -> None:
        aws = with_findings()
        aws.on(
            "guardduty",
            "list_findings",
            paged("FindingIds", ["gd-high"], _err("InternalServerErrorException")),
            region=WEST,
        )
        read = collect(aws)
        detector = _one(read, GUARDDUTY_DETECTOR)
        assert detector["active_findings_truncated"] is None
        assert detector["active_finding_counts_complete"] is True, "statistics still answered"
        surface = _parent(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface.complete is False and "truncated" not in surface.reasons

    @pytest.mark.parametrize(
        ("score", "label"),
        [
            (9.0, "CRITICAL"),
            (8.9, "HIGH"),
            (7.0, "HIGH"),
            (6.9, "MEDIUM"),
            (4.0, "MEDIUM"),
            (3.9, "LOW"),
            (1.0, "LOW"),
            (None, ""),
            (True, ""),
        ],
    )
    def test_severity_bands(self, score: Any, label: str) -> None:
        assert guardduty_severity_label(score) == label


# ---------------------------------------------------------------------------
# Security Hub
# ---------------------------------------------------------------------------


class TestSecurityHub:
    @pytest.mark.spec("req-aws-landing-zone-findings-1", "req-aws-landing-zone-findings-6")
    def test_control_finding_with_compliance_and_its_standards(self) -> None:
        read = collect(with_findings())
        findings = {n["node"]["security_control_id"]: n["node"] for n in _nodes(read, SECURITYHUB_FINDING)}
        assert set(findings) == {"EC2.8", "S3.1"}, "every label's listing is read to its last page"
        control = findings["EC2.8"]
        assert (control["compliance_status"], control["severity_label"], control["workflow_status"]) == (
            "FAILED",
            "HIGH",
            "NEW",
        )
        assert control["record_state"] == "ACTIVE" and control["product_name"] == "Security Hub"
        assert control["associated_standards"] == sorted([FSBP_ID, NIST_ID, "standards/not-enabled/v/1"])
        assert control["resource_types"] == ["AwsEc2Instance"]
        key = securityhub_finding_key(SH_PRODUCT, SH_CONTROL["Id"])
        evaluated = {to for f, to in _edges(read, EVALUATED_UNDER_STANDARD) if f == _id(SECURITYHUB_FINDING, key)}
        assert evaluated == {_id(STANDARDS_SUBSCRIPTION, FSBP_SUB), _id(STANDARDS_SUBSCRIPTION, NIST_SUB)}
        concerns = {to for f, to in _edges(read, CONCERNS_RESOURCE) if f == _id(SECURITYHUB_FINDING, key)}
        assert concerns == {_id("aws_core__aws_ec2_instance", INSTANCE_ID)}
        hub = _id(SECURITYHUB_HUB, HUB_ARN)
        assert {f for f, _ in _edges(read, HOLDS_SECURITYHUB_FINDING)} == {hub}

    @pytest.mark.spec("req-aws-landing-zone-findings-2")
    def test_a_finding_concerns_whatever_aws_core_node_its_arns_name(self) -> None:
        """aws-core-tap#242: an ARN-keyed resource of any type gets the edge; an id nothing is keyed by stays a string."""
        cluster = f"arn:{PARTITION}:rds:{WEST}:{MGMT}:cluster:orders-aurora"
        key = f"arn:{PARTITION}:kms:{WEST}:{MGMT}:key/1234abcd-12ab-34cd-56ef-1234567890ab"
        user = f"arn:{PARTITION}:iam::{MGMT}:user/ci-deployer"
        unknown = f"arn:{PARTITION}:madeupservice:{WEST}:{MGMT}:widget/w-1"
        resources = [
            {"Type": "AwsRdsDbCluster", "Id": cluster},
            {"Type": "AwsKmsKey", "Id": key},
            {"Type": "AwsEc2Instance", "Id": f"arn:{PARTITION}:ec2:{WEST}:{MGMT}:instance/{INSTANCE_ID}"},
            {"Type": "AwsS3Bucket", "Id": BUCKET_ARN},
            {"Type": "AwsIamUser", "Id": user},
            {"Type": "AwsIamRole", "Id": ROLE_ARN},
            {"Type": "Other", "Id": unknown},
            {"Type": "Other", "Id": "not-an-arn"},
        ]
        finding = _sh_finding("Multi.1", "HIGH", Resources=resources)
        aws = with_findings()
        aws.on("securityhub", "get_findings", _sh_handler({"HIGH": [[finding]]}), region=WEST)
        read = collect(aws)
        node = _one(read, SECURITYHUB_FINDING)
        assert node["resource_ids"] == sorted(r["Id"] for r in resources), "every id is still kept as a string"
        source = _id(SECURITYHUB_FINDING, securityhub_finding_key(SH_PRODUCT, finding["Id"]))
        assert {to for f, to in _edges(read, CONCERNS_RESOURCE) if f == source} == {
            _id("aws_core__aws_rds_db_cluster", cluster),
            _id("aws_core__aws_kms_key", key),
            _id("aws_core__aws_ec2_instance", INSTANCE_ID),
            _id("aws_core__aws_s3_bucket", BUCKET_ARN),
            _id("aws_core__aws_iam_user", user),
            _id("aws_core__aws_iam_role", ROLE_ARN),
        }

    @pytest.mark.spec("req-aws-landing-zone-findings-2", "req-aws-collector-identity-14")
    def test_a_finding_concerns_an_account_and_natively_keyed_resources(self) -> None:
        """aws-core-tap#249: an account-level control (``AWS::::Account:<id>``), an id-keyed EC2 resource and a
        GuardDuty detector, keyed by three fields, each get the edge by the key their declarations read; the
        detector's endpoint names it by every part, so the batch resolves it whether or not it carries it."""
        from tap_plugin.aws_core.collectors.boto3_collector.batch import address_batch

        group = "sg-0abc1234def567890"
        resources = [
            {"Type": "AwsAccount", "Id": f"AWS::::Account:{MGMT}"},
            {"Type": "AwsEc2SecurityGroup", "Id": f"arn:{PARTITION}:ec2:{WEST}:{MGMT}:security-group/{group}"},
            {"Type": "AwsGuardDutyDetector", "Id": f"arn:{PARTITION}:guardduty:{WEST}:{MGMT}:detector/{DETECTOR_ID}"},
        ]
        finding = _sh_finding("Account.1", "HIGH", Resources=resources)
        aws = with_findings()
        aws.on("securityhub", "get_findings", _sh_handler({"HIGH": [[finding]]}), region=WEST)
        read = collect(aws)
        source = _id(SECURITYHUB_FINDING, securityhub_finding_key(SH_PRODUCT, finding["Id"]))
        detector = composite_natural_key({"account_id": MGMT, "region": WEST, "detector_id": DETECTOR_ID})
        assert {to for f, to in _edges(read, CONCERNS_RESOURCE) if f == source} == {
            _id("aws_core__aws_account", MGMT),
            _id("aws_core__aws_security_group", group),
            _id(GUARDDUTY_DETECTOR, detector),
        }
        concerns = [e for e in read.edges if e["edge"]["edge_type"] == CONCERNS_RESOURCE and e["edge"]["from_ref"] == source]
        addressed = address_batch(read.nodes, concerns)
        [edge] = [e["edge"] for e in addressed.edges if e["edge"].get("to_key", {}).get("entity_type") == GUARDDUTY_DETECTOR]
        assert edge["to_key"]["key"] == {"account_id": MGMT, "region": WEST, "detector_id": DETECTOR_ID}

    @pytest.mark.spec("req-aws-landing-zone-findings-6")
    def test_enabled_standards_are_nodes_contained_by_the_hub(self) -> None:
        read = collect(with_findings())
        subs = {n["node"]["subscription_arn"]: n["node"] for n in _nodes(read, STANDARDS_SUBSCRIPTION)}
        assert set(subs) == {FSBP_SUB, NIST_SUB}
        assert subs[FSBP_SUB]["standards_id"] == FSBP_ID and subs[FSBP_SUB]["status"] == "READY"
        assert "StandardsInput" not in json.dumps(subs)
        surface = _parent(read, HOLDS_STANDARDS_SUBSCRIPTION, _id(SECURITYHUB_HUB, HUB_ARN))
        assert (surface.complete, surface.admitted, surface.count, surface.filter) == (True, True, 2, None)

    @pytest.mark.spec("req-aws-landing-zone-findings-1", "req-aws-landing-zone-findings-4")
    def test_one_read_per_label_most_severe_first_with_exact_counts(self) -> None:
        aws = with_findings()
        read = collect(aws)
        labels = [
            kw["Filters"]["SeverityLabel"][0]["Value"]
            for s, r, op, kw in aws.calls
            if (s, op, r) == ("securityhub", "get_findings", WEST) and "NextToken" not in kw and "SeverityLabel" in kw["Filters"]
        ]
        assert labels == list(SECURITYHUB_SEVERITY_LABELS)
        [first, *_] = [kw for s, r, op, kw in aws.calls if (s, op) == ("securityhub", "get_findings")]
        assert first["Filters"]["AwsAccountId"] == [{"Value": MGMT, "Comparison": "EQUALS"}]
        assert first["Filters"]["Region"] == [{"Value": WEST, "Comparison": "EQUALS"}]
        assert first["Filters"]["RecordState"] == [{"Value": "ACTIVE", "Comparison": "EQUALS"}]
        hub = _one(read, SECURITYHUB_HUB)
        assert hub["active_finding_counts"] == {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 0, "LOW": 0, "INFORMATIONAL": 1}
        assert (hub["active_finding_counts_complete"], hub["active_findings_truncated"]) == (True, False)

    @pytest.mark.spec("req-aws-landing-zone-findings-3")
    def test_the_limit_is_shared_across_labels_and_drops_the_least_severe(self) -> None:
        aws = with_findings()
        read = collect(aws, limits=FindingsLimits(max_per_region=1))
        assert [n["node"]["security_control_id"] for n in _nodes(read, SECURITYHUB_FINDING)] == ["EC2.8"]
        hub = _one(read, SECURITYHUB_HUB)
        assert (hub["active_finding_counts_complete"], hub["active_findings_truncated"]) == (False, True)
        surface = _surface_dict(read, HOLDS_SECURITYHUB_FINDING, _id(SECURITYHUB_HUB, HUB_ARN))
        assert surface["enumeration_complete"] is False and "truncated" in surface["reasons"]

    def test_a_withheld_hub_writes_no_findings_and_no_surface(self) -> None:
        aws = with_findings()
        aws.on("securityhub", "list_tags_for_resource", _err("AccessDeniedException"))
        read = collect(aws)
        assert _nodes(read, SECURITYHUB_HUB) == []
        assert _nodes(read, SECURITYHUB_FINDING) == [] and _nodes(read, STANDARDS_SUBSCRIPTION) == []
        assert not [
            s for s in read.listings if s.edge_type in (HOLDS_SECURITYHUB_FINDING, HOLDS_STANDARDS_SUBSCRIPTION)
        ]

    def test_not_subscribed_region_reads_no_findings(self) -> None:
        aws = with_findings()
        collect(aws)
        assert not [c for c in aws.calls if c[0] == "securityhub" and c[1] == EAST and c[2] == "get_findings"]


# ---------------------------------------------------------------------------
# Access Analyzer
# ---------------------------------------------------------------------------


class TestAccessAnalyzer:
    @pytest.mark.spec("req-aws-landing-zone-findings-1", "req-aws-landing-zone-findings-7")
    def test_external_access_findings_carry_the_condition_summary_with_its_values(self) -> None:
        aws = with_findings()
        read = collect(aws)
        finding = next(
            n["node"] for n in _nodes(read, ACCESS_ANALYZER_FINDING) if n["node"]["analyzer_arn"] == ANALYZER_ARN
        )
        assert (finding["finding_type"], finding["resource_type"], finding["resource_arn"]) == (
            "ExternalAccess",
            "AWS::S3::Bucket",
            BUCKET_ARN,
        )
        assert finding["condition_keys"] == ["aws:SourceIp"]
        assert finding["condition"] == {"aws:SourceIp": CONDITION_VALUE}  # George Q204
        assert finding["principal"] == {"AWS": "999999999999"} and finding["is_public"] is False
        assert finding["actions"] == ["s3:GetObject", "s3:ListBucket"]
        calls: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for s, _r, op, kw in aws.calls:
            if s == "accessanalyzer" and op.startswith("list_findings"):
                calls.setdefault((op, kw["analyzerArn"]), []).append(kw["filter"])
        assert set(calls) == {("list_findings", ANALYZER_ARN), ("list_findings_v2", UNUSED_ANALYZER_ARN)}
        assert calls[("list_findings", ANALYZER_ARN)] == [
            {"status": {"eq": ["ACTIVE"]}, "resourceOwnerAccount": {"eq": [MGMT]}},
            {"status": {"eq": ["ARCHIVED", "RESOLVED"]}, "resourceOwnerAccount": {"eq": [MGMT]}},
        ]

    @pytest.mark.spec("req-aws-landing-zone-findings-2", "req-aws-landing-zone-findings-4")
    def test_unused_access_findings_through_v2_with_counts_by_type(self) -> None:
        read = collect(with_findings())
        key = analyzer_finding_key(UNUSED_ANALYZER_ARN, "aa-unused-1")
        finding = next(
            n["node"] for n in _nodes(read, ACCESS_ANALYZER_FINDING) if n["node"]["finding_id"] == "aa-unused-1"
        )
        assert finding["finding_type"] == "UnusedIAMRole"
        assert (finding["condition_keys"], finding["condition"], finding["principal"], finding["is_public"]) == (
            None,
            None,
            None,
            None,
        )
        assert (_id(ACCESS_ANALYZER_FINDING, key), _id("aws_core__aws_iam_role", ROLE_ARN)) in _edges(
            read, CONCERNS_RESOURCE
        )
        analyzers = {n["node"]["analyzer_arn"]: n["node"] for n in _nodes(read, ACCESS_ANALYZER)}
        assert analyzers[UNUSED_ANALYZER_ARN]["active_finding_counts"] == {"UnusedIAMRole": 1}
        assert analyzers[ANALYZER_ARN]["active_finding_counts"] == {"ExternalAccess": 1}
        assert analyzers[ANALYZER_ARN]["active_finding_counts_complete"] is True
        surface = _surface_dict(read, HOLDS_ACCESS_ANALYZER_FINDING, _id(ACCESS_ANALYZER, UNUSED_ANALYZER_ARN))
        assert (
            surface["filter"].startswith("accessanalyzer:ListFindingsV2") and surface["enumeration_complete"] is False
        )


# ---------------------------------------------------------------------------
# Config rules and conformance packs
# ---------------------------------------------------------------------------


class TestConfigRules:
    @pytest.mark.spec("req-aws-landing-zone-findings-8")
    def test_rules_with_compliance_contained_by_the_footprint(self) -> None:
        read = collect(with_findings())
        rules = {n["node"]["rule_arn"]: n["node"] for n in _nodes(read, CONFIG_RULE)}
        assert set(rules) == {RULE_ARN, LINKED_RULE_ARN}, "the service-linked rule on page two is listed"
        rule = rules[RULE_ARN]
        assert (rule["source_owner"], rule["source_identifier"], rule["compliance_type"]) == (
            "AWS",
            "S3_BUCKET_PUBLIC_READ_PROHIBITED",
            "NON_COMPLIANT",
        )
        assert (rule["non_compliant_resource_count"], rule["non_compliant_count_capped"]) == (3, False)
        assert rules[LINKED_RULE_ARN]["created_by"] == "securityhub.amazonaws.com"
        assert rules[LINKED_RULE_ARN]["compliance_type"] == "", "read to its end and not named: not evaluated"
        assert rule["tags"] == {"aws-control-tower": "managed-by-control-tower"}
        surface = _regional(read, HOSTS_CONFIG_RULE, WEST)
        assert (surface["enumeration_complete"], surface["count_observed"]) == (True, 2)
        assert (
            _regional(read, HOSTS_CONFIG_RULE, EAST)["enumeration_complete"],
            _regional(read, HOSTS_CONFIG_RULE, EAST)["count_observed"],
        ) == (True, 0)
        assert len(_edges(read, "HOSTS_CONFIG_RULE__aws_core")) == 2

    def test_failed_compliance_read_is_null_never_compliant(self) -> None:
        aws = with_findings()
        aws.on("config", "describe_compliance_by_config_rule", _err("AccessDeniedException"), region=WEST)
        read = collect(aws)
        assert {n["node"]["compliance_type"] for n in _nodes(read, CONFIG_RULE)} == {None}
        assert "CONFIG_RULE_COMPLIANCE_INCOMPLETE" in _codes(read)

    @pytest.mark.spec("req-aws-landing-zone-findings-8")
    def test_conformance_pack_with_its_compliance_summary(self) -> None:
        read = collect(with_findings())
        pack = _one(read, CONFORMANCE_PACK)
        assert (pack["pack_name"], pack["compliance_status"], pack["delivery_s3_bucket"]) == (
            "gw-baseline",
            "NON_COMPLIANT",
            "gw-conformance",
        )
        assert _regional(read, HOSTS_CONFORMANCE_PACK, WEST)["enumeration_complete"] is True

    def test_failed_summary_is_null(self) -> None:
        aws = with_findings()
        aws.on("config", "get_conformance_pack_compliance_summary", _err("ThrottlingException"))
        assert _one(collect(aws), CONFORMANCE_PACK)["compliance_status"] is None


class TestConfigRuleDetail:
    """aws-core-tap#264 (Q114c): a rule's scope, input parameters and Guard policy body are kept."""

    POLICY_RULE_ARN = f"arn:{PARTITION}:config:{WEST}:{MGMT}:config-rule/config-rule-dddd44"
    GUARD = "rule tagged when resourceType == 'AWS::S3::Bucket' { configuration.tags !empty }"

    def _rules(self, aws: FakeAws, *rules: dict[str, Any]) -> None:
        aws.on("config", "describe_config_rules", paged("ConfigRules", list(rules)), region=WEST)

    @pytest.mark.spec("req-aws-landing-zone-findings-7")
    def test_scope_and_parameters_of_a_managed_rule(self) -> None:
        aws = with_findings()
        self._rules(
            aws,
            {
                "ConfigRuleName": "access-keys-rotated",
                "ConfigRuleArn": RULE_ARN,
                "Source": {"Owner": "AWS", "SourceIdentifier": "ACCESS_KEYS_ROTATED"},
                "Scope": {"ComplianceResourceTypes": ["AWS::IAM::User"]},
                "InputParameters": '{"maxAccessKeyAge": "90"}',
            },
            {
                "ConfigRuleName": "bare",
                "ConfigRuleArn": LINKED_RULE_ARN,
                "Source": {"Owner": "AWS", "SourceIdentifier": "EC2_IMDSV2_CHECK"},
                "InputParameters": "not json",
            },
        )
        rules = {n["node"]["rule_arn"]: n["node"] for n in _nodes(collect(aws), CONFIG_RULE)}
        managed = rules[RULE_ARN]
        assert managed["scope"] == {"ComplianceResourceTypes": ["AWS::IAM::User"]}
        assert managed["input_parameters"] == {"maxAccessKeyAge": "90"}
        assert (managed["policy_runtime"], managed["policy_text"]) == ("", ""), "a managed rule has no policy"
        assert (rules[LINKED_RULE_ARN]["scope"], rules[LINKED_RULE_ARN]["input_parameters"]) == ({}, "not json")

    @pytest.mark.spec("req-aws-landing-zone-findings-7")
    def test_a_custom_policy_rule_carries_its_guard_body(self) -> None:
        aws = with_findings()
        self._rules(
            aws,
            {
                "ConfigRuleName": "tagged-buckets",
                "ConfigRuleArn": self.POLICY_RULE_ARN,
                "Source": {"Owner": "CUSTOM_POLICY", "CustomPolicyDetails": {"PolicyRuntime": "guard-2.x.x"}},
            },
        )
        aws.on("config", "get_custom_rule_policy", {"PolicyText": self.GUARD})
        rule = _one(collect(aws), CONFIG_RULE)
        assert (rule["policy_runtime"], rule["policy_text"]) == ("guard-2.x.x", self.GUARD)
        assert [kw for s, _r, op, kw in aws.calls if (s, op) == ("config", "get_custom_rule_policy")] == [
            {"ConfigRuleName": "tagged-buckets"}
        ]

    def test_a_failed_policy_read_is_null(self) -> None:
        aws = with_findings()
        self._rules(
            aws,
            {
                "ConfigRuleName": "tagged-buckets",
                "ConfigRuleArn": self.POLICY_RULE_ARN,
                "Source": {"Owner": "CUSTOM_POLICY", "CustomPolicyDetails": {"PolicyRuntime": "guard-2.x.x"}},
            },
        )
        aws.on("config", "get_custom_rule_policy", _err("AccessDeniedException"))
        assert _one(collect(aws), CONFIG_RULE)["policy_text"] is None


class TestSecurityHubDetail:
    @pytest.mark.spec("req-aws-landing-zone-findings-7")
    def test_asff_detail_groups_are_kept_verbatim(self) -> None:
        vulnerabilities = [
            {
                "Id": "CVE-2026-0001",
                "VulnerablePackages": [{"Name": "openssl", "Version": "3.0.1", "FixedInVersion": "3.0.9"}],
                "Cvss": [{"Version": "3.1", "BaseScore": 9.8}],
                "FixAvailable": "YES",
            }
        ]
        finding = _sh_finding(
            "Inspector.1",
            "CRITICAL",
            Types=["Software and Configuration Checks/Vulnerabilities/CVE"],
            Severity={"Label": "CRITICAL", "Normalized": 90, "Original": "9.8"},
            Remediation={"Recommendation": {"Text": "Upgrade openssl", "Url": "https://example.com/fix"}},
            Malware=[{"Name": "EICAR", "Path": "/tmp/eicar"}],
            Vulnerabilities=vulnerabilities,
            ProductFields={"aws/inspector/ProductVersion": "2"},
            Compliance={"Status": "FAILED", "StatusReasons": [{"ReasonCode": "CONFIG_EVALUATIONS_EMPTY", "Description": "d"}]},
            FindingProviderFields={"Severity": {"Label": "CRITICAL"}, "Types": ["t"]},
        )
        aws = with_findings()
        aws.on("securityhub", "get_findings", _sh_handler({"CRITICAL": [[finding]]}), region=WEST)
        node = _one(collect(aws), SECURITYHUB_FINDING)
        assert node["types"] == ["Software and Configuration Checks/Vulnerabilities/CVE"]
        assert node["severity_normalized"] == 90
        assert node["remediation"] == {"Recommendation": {"Text": "Upgrade openssl", "Url": "https://example.com/fix"}}
        assert node["malware"] == [{"Name": "EICAR", "Path": "/tmp/eicar"}]
        assert node["vulnerabilities"] == vulnerabilities
        assert node["product_fields"] == {"aws/inspector/ProductVersion": "2"}
        assert node["compliance_status_reasons"] == [{"ReasonCode": "CONFIG_EVALUATIONS_EMPTY", "Description": "d"}]
        assert node["finding_provider_fields"] == {"Severity": {"Label": "CRITICAL"}, "Types": ["t"]}

    def test_absent_groups_are_null(self) -> None:
        node = next(
            n["node"] for n in _nodes(collect(with_findings()), SECURITYHUB_FINDING) if n["node"]["security_control_id"] == "S3.1"
        )
        assert node["types"] == [] and node["severity_normalized"] is None
        for group in ("remediation", "malware", "vulnerabilities", "product_fields", "compliance_status_reasons"):
            assert node[group] is None, group


class TestGuardDutyResourceCoverage:
    """aws-core-tap#264 (Q115b): CONCERNS_RESOURCE reaches Lambda, RDS, ECS, EKS and malware-scan targets."""

    def _read(self, resource: dict[str, Any]) -> tuple[Any, str]:
        finding = _gd_finding("gd-x", 8.0, Resource=resource)
        aws = with_findings()
        aws.on("guardduty", "list_findings", _gd_list([["gd-x"]]), region=WEST)
        aws.on("guardduty", "get_findings", {"Findings": [finding]})
        return collect(aws), _id(GUARDDUTY_FINDING, _gd_arn("gd-x"))

    @pytest.mark.spec("req-aws-landing-zone-findings-2")
    def test_lambda_rds_ecs_eks_and_scanned_volumes(self) -> None:
        function = f"arn:{PARTITION}:lambda:{WEST}:{MGMT}:function:orders-handler"
        db = f"arn:{PARTITION}:rds:{WEST}:{MGMT}:db:orders-db"
        cluster = f"arn:{PARTITION}:ecs:{WEST}:{MGMT}:cluster/orders"
        eks = f"arn:{PARTITION}:eks:{WEST}:{MGMT}:cluster/platform"
        volume = f"arn:{PARTITION}:ec2:{WEST}:{MGMT}:volume/vol-0abc1234def567890"
        cases = [
            ({"ResourceType": "Lambda", "LambdaDetails": {"FunctionArn": function, "FunctionName": "orders-handler"}}, "orders-handler"),
            ({"ResourceType": "RDSDBInstance", "RdsDbInstanceDetails": {"DbInstanceArn": db, "DbInstanceIdentifier": "orders-db"}}, "orders-db"),
            ({"ResourceType": "ECSCluster", "EcsClusterDetails": {"Arn": cluster, "Name": "orders"}}, "orders"),
            ({"ResourceType": "EKSCluster", "EksClusterDetails": {"Arn": eks, "Name": "platform"}}, "platform"),
            (
                {
                    "ResourceType": "Instance",
                    "InstanceDetails": {"InstanceId": INSTANCE_ID},
                    "EbsVolumeDetails": {"ScannedVolumeDetails": [{"VolumeArn": volume}]},
                },
                INSTANCE_ID,
            ),
        ]
        from tap_plugin.aws_core.collectors.boto3_collector.arn_resolver import resolve_arn

        for resource, resource_id in cases:
            read, source = self._read(resource)
            node = next(n["node"] for n in _nodes(read, GUARDDUTY_FINDING) if n["node"]["finding_id"] == "gd-x")
            assert node["resource_id"] == resource_id
            targets = {to for f, to in _edges(read, CONCERNS_RESOURCE) if f == source}
            for arn in (function, db, cluster, eks, volume):
                if arn in json.dumps(resource):
                    resolved = resolve_arn(arn)
                    assert resolved is not None, arn
                    assert _id(*resolved) in targets, arn

    def test_an_arn_no_type_is_keyed_by_sends_no_edge(self) -> None:
        point = f"arn:{PARTITION}:backup:{WEST}:{MGMT}:recovery-point:not-a-modelled-thing"
        read, source = self._read({"ResourceType": "RecoveryPoint", "RecoveryPointDetails": {"RecoveryPointArn": point}})
        assert {to for f, to in _edges(read, CONCERNS_RESOURCE) if f == source} == set()
        assert _one(read, GUARDDUTY_FINDING)["resource_id"] == point


class TestClosedFindings:
    """aws-core-tap#264 (Q115a): findings closed in the last 30 days are read and written closed."""

    @pytest.mark.spec("req-aws-landing-zone-findings-9")
    def test_guardduty_archived_findings_are_written_archived_and_not_counted(self) -> None:
        closed = _gd_finding("gd-closed", 8.0, UpdatedAt="2026-11-15T00:00:00.000Z")
        closed["Service"] = {**closed["Service"], "Archived": True}
        aws = with_findings()
        aws.on("guardduty", "list_findings", _gd_list([["gd-high", "gd-medium"], ["gd-low"]], [["gd-closed"]]), region=WEST)
        everything = {**GD_FINDINGS, "gd-closed": closed}
        aws.on("guardduty", "get_findings", lambda _r, kw: {"Findings": [everything[i] for i in kw["FindingIds"]]})
        read = collect(aws)
        nodes = {n["node"]["finding_id"]: n["node"] for n in _nodes(read, GUARDDUTY_FINDING)}
        assert nodes["gd-closed"]["archived"] is True and nodes["gd-high"]["archived"] is False
        assert (_id(GUARDDUTY_DETECTOR, DETECTOR_KEY), _id(GUARDDUTY_FINDING, _gd_arn("gd-closed"))) in _edges(
            read, HOLDS_GUARDDUTY_FINDING
        )
        [archived] = [
            kw
            for s, _r, op, kw in aws.calls
            if (s, op) == ("guardduty", "list_findings")
            and kw["FindingCriteria"]["Criterion"]["service.archived"] == {"Equals": ["true"]}
        ]
        criterion = archived["FindingCriteria"]["Criterion"]
        assert criterion["service.archived"] == {"Equals": ["true"]} and criterion["accountId"] == {"Equals": [MGMT]}
        since = criterion["updatedAt"]["GreaterThanOrEqual"]
        now_ms = datetime.now(UTC).timestamp() * 1000
        assert now_ms - 30 * 86_400_000 - 60_000 < since <= now_ms - 30 * 86_400_000 + 60_000
        assert archived["SortCriteria"] == {"AttributeName": "updatedAt", "OrderBy": "DESC"}
        surface = _surface_dict(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface["count_observed"] == 4 and surface["enumeration_complete"] is False

    @pytest.mark.spec("req-aws-landing-zone-findings-9")
    def test_securityhub_archived_findings_are_written_archived_and_not_counted(self) -> None:
        closed = _sh_finding("EC2.9", "HIGH", RecordState="ARCHIVED", Workflow={"Status": "RESOLVED"})
        aws = with_findings()
        aws.on(
            "securityhub",
            "get_findings",
            _sh_handler({"HIGH": [[SH_CONTROL]], "INFORMATIONAL": [[SH_PASSED]]}, closed=[[closed]]),
            region=WEST,
        )
        read = collect(aws)
        node = next(n["node"] for n in _nodes(read, SECURITYHUB_FINDING) if n["node"]["finding_id"] == closed["Id"])
        assert (node["record_state"], node["workflow_status"]) == ("ARCHIVED", "RESOLVED")
        hub = _one(read, SECURITYHUB_HUB)
        assert hub["active_finding_counts"]["HIGH"] == 1, "counts are of active findings only"
        [archived] = [
            kw
            for s, r, op, kw in aws.calls
            if (s, op, r) == ("securityhub", "get_findings", WEST) and kw["Filters"]["RecordState"][0]["Value"] == "ARCHIVED"
        ]
        assert archived["Filters"]["UpdatedAt"] == [{"DateRange": {"Value": 30, "Unit": "DAYS"}}]
        assert archived["SortCriteria"] == [{"Field": "UpdatedAt", "SortOrder": "desc"}]
        assert "SeverityLabel" not in archived["Filters"]

    @pytest.mark.spec("req-aws-landing-zone-findings-9")
    def test_access_analyzer_keeps_closed_findings_updated_in_the_window(self) -> None:
        recent = (datetime.now(UTC) - timedelta(days=3)).isoformat()
        stale = (datetime.now(UTC) - timedelta(days=45)).isoformat()
        base = {"resource": BUCKET_ARN, "resourceType": "AWS::S3::Bucket", "resourceOwnerAccount": MGMT, "createdAt": stale}
        active = {**base, "id": "aa-ext-1", "status": "ACTIVE", "updatedAt": recent}
        aws = with_findings()
        aws.on(
            "accessanalyzer",
            "list_findings",
            _aa_list(
                [[active]],
                [[{**base, "id": "aa-resolved", "status": "RESOLVED", "updatedAt": recent}],
                 [{**base, "id": "aa-old", "status": "ARCHIVED", "updatedAt": stale}]],
            ),
        )
        read = collect(aws)
        found = {
            n["node"]["finding_id"]: n["node"]["status"]
            for n in _nodes(read, ACCESS_ANALYZER_FINDING)
            if n["node"]["analyzer_arn"] == ANALYZER_ARN
        }
        assert found == {"aa-ext-1": "ACTIVE", "aa-resolved": "RESOLVED"}, "the closed one outside 30 days is not kept"
        analyzer = next(n["node"] for n in _nodes(read, ACCESS_ANALYZER) if n["node"]["analyzer_arn"] == ANALYZER_ARN)
        assert analyzer["active_finding_counts"] == {"ExternalAccess": 1}
        surface = _surface_dict(read, HOLDS_ACCESS_ANALYZER_FINDING, _id(ACCESS_ANALYZER, ANALYZER_ARN))
        assert "kept when updatedAt is in the last 30 days" in surface["filter"]
        assert surface["enumeration_complete"] is False

    @pytest.mark.spec("req-aws-landing-zone-findings-3", "req-aws-landing-zone-findings-9")
    def test_a_limited_closed_read_is_truncated_and_never_complete(self) -> None:
        aws = with_findings()
        aws.on("guardduty", "list_findings", _gd_list([["gd-high"]], [["gd-a", "gd-b"]]), region=WEST)
        read = collect(aws, limits=FindingsLimits(max_per_region=1))
        detector = _one(read, GUARDDUTY_DETECTOR)
        assert detector["active_findings_truncated"] is False, "the active read was not cut"
        surface = _surface_dict(read, HOLDS_GUARDDUTY_FINDING, _id(GUARDDUTY_DETECTOR, DETECTOR_KEY))
        assert surface["enumeration_complete"] is False and "truncated" in surface["reasons"]


# ---------------------------------------------------------------------------
# Declarations, sensitivity, triple
# ---------------------------------------------------------------------------


_NEW_TYPES = (
    "aws_core__aws_inspector2_finding",
    "aws_core__aws_inspector2_reachability_finding",
    GUARDDUTY_FINDING,
    SECURITYHUB_FINDING,
    STANDARDS_SUBSCRIPTION,
    ACCESS_ANALYZER_FINDING,
    CONFIG_RULE,
    CONFORMANCE_PACK,
)


class TestDeclarations:
    @pytest.mark.spec("req-aws-landing-zone-findings-7", "req-aws-collector-manifest-6")
    def test_what_a_finding_says_is_kept_and_titles_are_verbatim(self) -> None:
        """aws-core-tap#264 (Q114b, Q114c): descriptions, actions, network detail, rule parameters and
        addresses in titles and resource ids are stored as AWS wrote them."""
        aws = with_findings()
        title = f"Instance is communicating with {CANARY_IP} (ip-10-0-1-5)."
        titled = {**GD_FINDINGS, "gd-high": _gd_finding("gd-high", 8.0, Title=title)}
        aws.on(
            "guardduty",
            "get_findings",
            lambda _r, kw: {"Findings": [titled[i] for i in kw["FindingIds"] if i in titled]},
        )
        noisy = {
            **SH_CONTROL,
            "Title": f"Traffic from {CANARY_IP} and 2001:db8::7 to the instance",
            "Resources": [*SH_CONTROL["Resources"], {"Type": "Other", "Id": "2001:db8::7"}],
        }
        aws.on(
            "securityhub", "get_findings", _sh_handler({"HIGH": [[noisy]], "INFORMATIONAL": [[SH_PASSED]]}), region=WEST
        )
        read = collect(aws)
        gd = next(n["node"] for n in _nodes(read, GUARDDUTY_FINDING) if n["node"]["finding_id"] == "gd-high")
        assert gd["title"] == title and gd["description"] == CANARY_TEXT
        assert gd["action"] == {"NetworkConnectionAction": {"RemoteIpDetails": {"IpAddressV4": CANARY_IP}}}
        assert (gd["network_interfaces"], gd["evidence"]) == (None, None), "null when the finding carries none"
        sh = next(n["node"] for n in _nodes(read, SECURITYHUB_FINDING) if n["node"]["security_control_id"] == "EC2.8")
        assert sh["title"] == noisy["Title"] and "2001:db8::7" in sh["resource_ids"]
        assert sh["description"] == CANARY_TEXT and sh["network"] == {"SourceIpV4": CANARY_IP}
        rule = next(n["node"] for n in _nodes(read, CONFIG_RULE) if n["node"]["rule_arn"] == RULE_ARN)
        assert rule["input_parameters"] == {"canary": CANARY_TEXT}

    @pytest.mark.spec("req-aws-landing-zone-findings-7", "req-aws-collector-manifest-6")
    def test_standards_input_and_pack_parameters_are_still_not_stored(self) -> None:
        read = collect(with_findings())
        dumped = json.dumps(
            [
                n["node"]
                for n in read.nodes
                if n["entity"]["entity_type"] in (ACCESS_ANALYZER_FINDING, STANDARDS_SUBSCRIPTION, CONFORMANCE_PACK)
            ]
        )
        for planted in (CANARY_IP, CANARY_TEXT, "not stored"):
            assert planted not in dumped, planted

    @pytest.mark.spec("req-aws-collector-tags-14")
    def test_every_new_type_is_emitted_with_one_lane_and_a_sensitivity_row(self) -> None:
        from tap_plugin.aws_core.collectors.boto3_collector.organizations import reader_sensitivity

        here = Path(__file__).resolve().parents[1] / "collectors" / "boto3_collector"
        lanes = [r for r in json.loads((here / "tag_lanes.json").read_text())["lanes"] if r["reader"] == READER]
        read = collect(with_findings())
        emitted = {n["entity"]["entity_type"] for n in read.nodes}
        assert set(_NEW_TYPES) <= emitted
        # A lane row is evidence that the reader collects the type (the coverage ledger counts it so), so a
        # row for a type this reader never emits is a defect.
        assert {r["entity_type"] for r in lanes} <= emitted
        declared = reader_sensitivity(READER)
        for entity_type in _NEW_TYPES:
            assert [r["entity_type"] for r in lanes].count(entity_type) == 1, entity_type
            assert declared[entity_type]["status"] in ("reviewed_may_contain", "reviewed_none_known"), entity_type

    @pytest.mark.spec("req-aws-core-contained-type-triple-1", "req-aws-landing-zone-findings-5")
    def test_every_observed_parent_records_every_containment_surface(self) -> None:
        read = collect(with_findings())
        recorded = {(s.subject, s.edge_type) for s in read.listings} | {
            (s["subject"], s["edge_type"]) for s in read.regional_surfaces
        }
        for node in read.nodes:
            for edge in CONTAINMENT_SURFACES.get(node["entity"]["entity_type"], ()):
                assert (node["entity"]["ref"], edge) in recorded, (node["entity"]["entity_type"], edge)
        for region in REGIONS:
            for edge in (HOSTS_CONFIG_RULE, HOSTS_CONFORMANCE_PACK):
                assert _regional(read, edge, region)
        # No findings surface is ever complete.
        for listing in read.listings:
            if listing.edge_type in (HOLDS_GUARDDUTY_FINDING, HOLDS_SECURITYHUB_FINDING, HOLDS_ACCESS_ANALYZER_FINDING):
                assert listing.complete is False and listing.filter

    def test_every_new_call_is_in_the_walked_tables(self) -> None:
        from tap_plugin.aws_core.collectors.boto3_collector.landing_zone import PAGINATED_OPERATIONS, SINGLE_OPERATIONS

        aws = with_findings()
        collect(aws)
        used = {(svc, op) for svc, _r, op, _kw in aws.calls}
        assert used <= set(PAGINATED_OPERATIONS) | set(SINGLE_OPERATIONS)
        assert {
            ("guardduty", "get_findings_statistics"),
            ("accessanalyzer", "list_findings_v2"),
            ("config", "get_conformance_pack_compliance_summary"),
        } <= used

    def test_recorded_surfaces_validate_against_the_completeness_schema(self) -> None:
        import jsonschema

        from tap_grid import completeness

        schema_path = Path(completeness.__file__).resolve().parent / "schemas" / "completeness.schema.json"
        schema = json.loads(schema_path.read_text())
        surface_schema = {**schema["$defs"]["surface"], "$defs": schema["$defs"]}
        authored = dict(surface_schema)
        authored["required"] = [r for r in surface_schema["required"] if r not in ("applied", "reconcilable")]
        read = collect(with_findings())
        for listing in read.listings:
            jsonschema.validate(listing.surface([]), authored)


# ---------------------------------------------------------------------------
# One real collector run: the grid accepts the batch
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_collector_run_lands_every_new_type(monkeypatch: pytest.MonkeyPatch) -> None:
    from tap_plugin.aws_core.collectors.boto3_collector import collector as collector_mod
    from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector
    from tap_plugin.aws_core.tests.grid_keys import node_id

    from tap_cares.secrets.models import Secret, SecretRef
    from tap_plugin.aws_core.tests.runconfig_support import fake_config

    aws = with_findings()
    aws.on(
        "ec2",
        "describe_regions",
        {"Regions": [{"RegionName": r, "OptInStatus": "opt-in-not-required"} for r in REGIONS]},
    )
    aws.on("organizations", "describe_organization", _err("AWSOrganizationsNotInUseException"))
    secret = Secret(
        ref=SecretRef(scope="aws_core", key="boto_collector"),
        kind="aws_static_access_key",
        description="test",
        data={"access_key_id": "AKIA", "secret_access_key": "shh", "regions_allowed": REGIONS},
        metadata={},
        source_path=Path("/dev/null"),
    )
    install(monkeypatch, secret)
    monkeypatch.setattr(collector_mod, "build_session", lambda _data: _Session(aws))
    monkeypatch.setattr(
        collector_mod, "client_factory", lambda _s, region: lambda service: aws.client_for(service, region)
    )
    monkeypatch.setattr(collector_mod, "caller_account_id", lambda *a, **k: MGMT)
    collector = Boto3Collector(fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7()))
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []
    assert not [w for w in collector._ctx.report.entries("warn") if w["message_code"] == "LANDING_ZONE_READ_FAILED"]
    for entity_type, key in (
        (GUARDDUTY_FINDING, _gd_arn("gd-high")),
        (SECURITYHUB_FINDING, {"product_arn": SH_PRODUCT, "finding_id": SH_CONTROL["Id"]}),
        (STANDARDS_SUBSCRIPTION, FSBP_SUB),
        (ACCESS_ANALYZER_FINDING, {"analyzer_arn": ANALYZER_ARN, "finding_id": "aa-ext-1"}),
        (CONFIG_RULE, RULE_ARN),
        (CONFORMANCE_PACK, PACK_ARN),
    ):
        assert get_node(node_id(entity_type, key)) is not None, entity_type
    detector = get_node(
        node_id(GUARDDUTY_DETECTOR, {"account_id": MGMT, "region": WEST, "detector_id": DETECTOR_ID})
    )
    assert detector.active_finding_counts == {"HIGH": 5, "MEDIUM": 2, "LOW": 9}
    filtered = [s for s in collector._ctx.surfaces if s.get("filter")]
    assert filtered and all(s["enumeration_complete"] is False and s["filter_control"] is None for s in filtered)


# ---------------------------------------------------------------------------
# The falsifiers — real grid rows, fake client
# ---------------------------------------------------------------------------


def _verdict(falsifier: Any, entity_type: str, payload: dict[str, Any], aws: FakeAws) -> Any:
    [verdict] = falsifier(session=ProbeSession(aws), allowed_regions=REGIONS, account_id=MGMT).batch_falsify(
        [_cand(_row(entity_type, payload), entity_type)], _ctx()
    )
    return verdict


@pytest.mark.django_db
class TestFindingFalsifiers:
    @pytest.mark.spec("req-aws-landing-zone-findings-5", "req-grid-reconcile-falsifier-6")
    def test_guardduty_finding(self) -> None:
        payload = {
            "name": "f",
            "finding_arn": _gd_arn("gd-high"),
            "finding_id": "gd-high",
            "detector_id": DETECTOR_ID,
            "region": WEST,
        }
        archived = _gd_finding("gd-high", 8.0)
        archived["Service"] = {"Archived": True}
        for answer, expected in (
            ({"Findings": [_gd_finding("gd-high", 8.0)]}, PRESENT_AT_PROBE),
            ({"Findings": []}, DROPPED_FROM_OBSERVATION),
            ({"Findings": [archived]}, PRESENT_AT_PROBE),
            (_err("AccessDeniedException"), UNDETERMINED),
            (_err("BadRequestException"), UNDETERMINED),
        ):
            aws = FakeAws()
            aws.on("guardduty", "get_findings", answer)
            verdict = _verdict(GuardDutyFindingFalsifier, GUARDDUTY_FINDING, payload, aws)
            assert verdict.verdict == expected, (answer, verdict.note)
            assert unsupported(verdict) is None

    @pytest.mark.spec("req-aws-landing-zone-findings-5")
    def test_securityhub_finding(self) -> None:
        payload = {"name": "f", "finding_id": SH_CONTROL["Id"], "product_arn": SH_PRODUCT, "region": WEST}
        for answer, expected in (
            ({"Findings": [SH_CONTROL]}, PRESENT_AT_PROBE),
            ({"Findings": []}, DROPPED_FROM_OBSERVATION),
            ({"Findings": [{**SH_CONTROL, "RecordState": "ARCHIVED"}]}, PRESENT_AT_PROBE),
            (_err("InvalidAccessException"), UNDETERMINED),
        ):
            aws = FakeAws()
            aws.on("securityhub", "get_findings", answer)
            verdict = _verdict(SecurityHubFindingFalsifier, SECURITYHUB_FINDING, payload, aws)
            assert verdict.verdict == expected, (answer, verdict.note)
            assert unsupported(verdict) is None

    @pytest.mark.spec("req-aws-landing-zone-findings-5")
    def test_access_analyzer_finding(self) -> None:
        payload = {"name": "f", "finding_id": "aa-ext-1", "analyzer_arn": ANALYZER_ARN}
        for answer, expected in (
            ({"id": "aa-ext-1", "status": "ACTIVE"}, PRESENT_AT_PROBE),
            ({"id": "aa-ext-1", "status": "ARCHIVED"}, PRESENT_AT_PROBE),
            ({"id": "aa-ext-1", "status": "RESOLVED"}, PRESENT_AT_PROBE),
            (_err("ResourceNotFoundException"), DROPPED_FROM_OBSERVATION),
            (_err("AccessDeniedException"), UNDETERMINED),
        ):
            aws = FakeAws()
            aws.on("accessanalyzer", "get_finding_v2", answer)
            verdict = _verdict(AccessAnalyzerFindingFalsifier, ACCESS_ANALYZER_FINDING, payload, aws)
            assert verdict.verdict == expected, (answer, verdict.note)
            assert unsupported(verdict) is None
            assert {r for _s, r, _o, _k in aws.calls} == {WEST}

    @pytest.mark.spec("req-aws-landing-zone-findings-5", "req-aws-collector-pagination-1")
    @pytest.mark.parametrize(
        ("falsifier", "entity_type", "payload", "op", "key", "item"),
        [
            (
                StandardsSubscriptionFalsifier,
                STANDARDS_SUBSCRIPTION,
                {"name": "s", "subscription_arn": FSBP_SUB},
                ("securityhub", "get_enabled_standards"),
                "StandardsSubscriptions",
                lambda a: {"StandardsSubscriptionArn": a},
            ),
            (
                ConfigRuleFalsifier,
                CONFIG_RULE,
                {"name": "r", "rule_arn": RULE_ARN},
                ("config", "describe_config_rules"),
                "ConfigRules",
                lambda a: {"ConfigRuleArn": a},
            ),
        ],
        ids=["standards_subscription", "config_rule"],
    )
    def test_listing_falsifiers(
        self, falsifier: Any, entity_type: str, payload: dict[str, Any], op: tuple[str, str], key: str, item: Any
    ) -> None:
        arn = next(v for k, v in payload.items() if k.endswith("_arn"))
        for handler, expected in (
            (paged(key, [item("arn:other")], [item(arn)]), PRESENT_AT_PROBE),
            (paged(key, [item("arn:other")]), DROPPED_FROM_OBSERVATION),
            (paged(key, [], _err("ThrottlingException")), UNDETERMINED),
            (_err("AccessDeniedException"), UNDETERMINED),
        ):
            aws = FakeAws()
            aws.on(*op, handler)
            verdict = _verdict(falsifier, entity_type, payload, aws)
            assert verdict.verdict == expected, (expected, verdict.note)
            assert unsupported(verdict) is None

    @pytest.mark.spec("req-aws-landing-zone-findings-5", "req-grid-reconcile-falsifier-6")
    def test_conformance_pack_four_cases(self) -> None:
        def pack_arn(i: int) -> str:
            return f"arn:{PARTITION}:config:{WEST}:{MGMT}:conformance-pack/pack{i}/conformance-pack-{i:06d}"

        arns = {
            case: pack_arn(i) for i, case in enumerate((CASE_PRESENT, CASE_DROPPED, CASE_FORBIDDEN, CASE_REIDENTIFIED))
        }
        cases = {
            case: _cand(
                _row(CONFORMANCE_PACK, {"name": "p", "pack_arn": arn, "pack_name": arn.rsplit("/", 2)[-2]}),
                CONFORMANCE_PACK,
            )
            for case, arn in arns.items()
        }
        table = {
            "pack0": {"ConformancePackDetails": [{"ConformancePackArn": arns[CASE_PRESENT]}]},
            "pack1": _err("NoSuchConformancePackException"),
            "pack2": _err("AccessDeniedException"),
            "pack3": {"ConformancePackDetails": [{"ConformancePackArn": pack_arn(99)}]},
        }
        aws = FakeAws()
        aws.on("config", "describe_conformance_packs", by(lambda kw: kw["ConformancePackNames"][0], table))
        falsifier = ConformancePackFalsifier(session=ProbeSession(aws), allowed_regions=REGIONS, account_id=MGMT)
        _supported(run_four_cases(falsifier, cases, _ctx()))


def test_new_falsifiers_are_wired_and_construct_with_no_arguments() -> None:
    import tomllib

    toml = tomllib.loads((Path(__file__).resolve().parents[1] / "tap-plugin.toml").read_text())
    expected = {
        GUARDDUTY_FINDING: GuardDutyFindingFalsifier,
        SECURITYHUB_FINDING: SecurityHubFindingFalsifier,
        STANDARDS_SUBSCRIPTION: StandardsSubscriptionFalsifier,
        ACCESS_ANALYZER_FINDING: AccessAnalyzerFindingFalsifier,
        CONFIG_RULE: ConfigRuleFalsifier,
        CONFORMANCE_PACK: ConformancePackFalsifier,
    }
    for entity_type, cls in expected.items():
        assert toml["falsifiers"][entity_type] == f"{cls.__module__}.{cls.__qualname__}", entity_type
        assert cls() is not None, entity_type
