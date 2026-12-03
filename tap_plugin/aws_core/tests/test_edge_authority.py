"""Per-anchor read status for the edge readers, and the authority claims built from it.

Spec: specs/spec-aws-core-collector-v0.md (req-aws-collector-edge-authority), aws-core-tap#77. The consumer
is tap's req-grid-reconcile-edge-authority: only ``read: complete`` lets tap propose removing an edge, so
every reader that feeds an edge rule has to tell four cases apart per anchor: complete with edges,
complete and empty, partial, and failed. Each reader is driven here with canned boto responses (the
house fakes: a client object whose methods return or raise), and the read is judged through the same
``anchor_reads`` the collector calls.
"""

from __future__ import annotations

import ast
import inspect
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.exceptions import ClientError
from tap_plugin.aws_core.collectors.boto3_collector import authority, customfns
from tap_plugin.aws_core.collectors.boto3_collector import collector as collector_mod
from tap_plugin.aws_core.collectors.boto3_collector.authority import (
    COMPLETE,
    EDGE_READS,
    FAILED,
    PARTIAL,
    anchor_reads,
    claims_for,
    merge_claims,
    shared_scopes,
    with_edge_reads,
    worst,
)
from tap_plugin.aws_core.collectors.boto3_collector.batch import assemble_batch, node_anchor, node_envelope, node_key
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector
from tap_plugin.aws_core.collectors.boto3_collector.customfns import (
    apigateway_http_apis_detailed,
    eventbridge_rules_with_targets,
    iam_roles_described,
    iam_users_described,
    read_sub_listing,
    route53_record_sets_described,
    route53_zones_with_alias_targets,
    s3_buckets_hydrated,
)
from tap_plugin.aws_core.collectors.boto3_collector.edges import emit_edges
from tap_plugin.aws_core.collectors.boto3_collector.manifest import manifest_entries
from tap_plugin.aws_core.collectors.boto3_collector.projection import project_item
from tap_plugin.aws_core.collectors.boto3_collector.transforms import build_transform_registry

from tap_plugin.aws_core.tests.runconfig_support import fake_config

from .test_boto3_collector_slice import _CANNED, _LB_ARN, _CannedClient, _stub_aws  # noqa: F401 (fixture)
from tap_plugin.aws_core.tests.run_context_support import run_with_context

_ACCOUNT = "111122223333"
_LAMBDA_ARN = f"arn:aws:lambda:us-east-1:{_ACCOUNT}:function:worker"
_ROLE_ARN = f"arn:aws:iam::{_ACCOUNT}:role/worker"
_POLICY_ARN = f"arn:aws:iam::{_ACCOUNT}:policy/worker-policy"
_KMS_ARN = f"arn:aws:kms:us-east-1:{_ACCOUNT}:key/1234abcd-12ab-34cd-56ef-1234567890ab"
_ENTRIES = manifest_entries()
_MODELED = {e["entity_type"] for e in _ENTRIES}
_TRANSFORMS = build_transform_registry()


def _entry(entity_type: str) -> dict[str, Any]:
    return next(e for e in _ENTRIES if e["entity_type"] == entity_type)


def _reads(entity_type: str, item: dict[str, Any]) -> dict[tuple[str, str], str]:
    """The per-scope reads the collector would compute for one item of ``entity_type``."""
    entry = _entry(entity_type)
    return anchor_reads(project_item(entry, item), entry, modeled_types=_MODELED, transforms=_TRANSFORMS)


def _denied(op: str) -> ClientError:
    return ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, op)


class _Client:
    """A boto3-client stand-in: ``responses`` maps a method to a payload, or to an exception to raise."""

    def __init__(self, responses: dict[str, Any], *, region: str = "us-east-1") -> None:
        self._responses = responses
        self.meta = type("Meta", (), {"region_name": region, "partition": "aws"})()

    def can_paginate(self, _method: str) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name not in self._responses:
            raise AttributeError(name)
        response = self._responses[name]

        def _call(**_kw: Any) -> Any:
            if isinstance(response, Exception):
                raise response
            return response

        return _call


# ---------------------------------------------------------------------------
# The three values
# ---------------------------------------------------------------------------


class TestTheThreeValues:
    def test_worst_is_the_most_severe(self):
        assert worst([COMPLETE, COMPLETE]) == COMPLETE
        assert worst([COMPLETE, PARTIAL]) == PARTIAL
        assert worst([PARTIAL, FAILED, COMPLETE]) == FAILED

    def test_nothing_said_is_never_complete(self):
        assert worst([]) == PARTIAL

    def test_an_unknown_value_counts_as_failed(self):
        assert worst([COMPLETE, "ok"]) == FAILED

    def test_a_declaration_outside_the_closed_set_is_refused(self):
        with pytest.raises(ValueError, match="read status"):
            with_edge_reads({}, {"_x": "empty"})

    def test_sub_listing_complete_empty_partial_failed(self):
        assert read_sub_listing(_Client({"list_x": {"Items": [1]}}), "list_x", "Items").status == COMPLETE
        empty = read_sub_listing(_Client({"list_x": {"Items": []}}), "list_x", "Items")
        assert (empty.status, empty.items) == (COMPLETE, [])
        partial = read_sub_listing(_Client({"list_x": {"Items": [1], "NextToken": "t"}}), "list_x", "Items")
        assert (partial.status, partial.items) == (PARTIAL, [1])
        failed = read_sub_listing(_Client({"list_x": _denied("ListX")}), "list_x", "Items")
        assert (failed.status, failed.items) == (FAILED, [])
        assert "AccessDenied" in failed.reason


# ---------------------------------------------------------------------------
# EventBridge: the defect the plan names (a failed ListTargetsByRule read as [])
# ---------------------------------------------------------------------------

_RULE = {
    "Name": "nightly",
    "Arn": f"arn:aws:events:us-east-1:{_ACCOUNT}:rule/nightly",
    "EventBusName": "default",
    "RoleArn": _ROLE_ARN,
}
_EVENTBRIDGE = "aws_core__aws_eventbridge_rule"
_INVOKES = ("INVOKES_LAMBDA__aws_core", "outbound")
_ASSUMES = ("ASSUMES_ROLE__aws_core", "outbound")


def _rule_item(targets: Any) -> dict[str, Any]:
    client = _Client({"list_rules": {"Rules": [_RULE]}, "list_targets_by_rule": targets})
    return next(iter(eventbridge_rules_with_targets(None, client_for=lambda _svc: client)))


class TestEventbridgeRuleReads:
    def test_complete_with_a_target(self):
        item = _rule_item({"Targets": [{"Id": "t", "Arn": _LAMBDA_ARN}]})
        assert item["_lambda_target_arns"] == [_LAMBDA_ARN]
        assert _reads(_EVENTBRIDGE, item)[_INVOKES] == COMPLETE

    def test_complete_and_empty(self):
        item = _rule_item({"Targets": []})
        assert item["_lambda_target_arns"] == []
        assert _reads(_EVENTBRIDGE, item)[_INVOKES] == COMPLETE

    def test_failed_targets_listing_is_failed_not_empty(self):
        item = _rule_item(_denied("ListTargetsByRule"))
        # The rule still collects with no target edges, as before ...
        assert item["Name"] == "nightly"
        assert item["_lambda_target_arns"] == []
        # ... but the read says it could not look.
        assert item[EDGE_READS]["_lambda_target_arns"] == FAILED
        assert _reads(_EVENTBRIDGE, item)[_INVOKES] == FAILED

    def test_a_targets_page_that_says_more_is_partial(self):
        item = _rule_item({"Targets": [{"Id": "t", "Arn": _LAMBDA_ARN}], "NextToken": "more"})
        assert _reads(_EVENTBRIDGE, item)[_INVOKES] == PARTIAL

    def test_the_role_is_the_rule_s_own_field(self):
        # ASSUMES_ROLE reads ListRules' own record, so a failed target listing does not touch it.
        item = _rule_item(_denied("ListTargetsByRule"))
        assert _reads(_EVENTBRIDGE, item)[_ASSUMES] == COMPLETE


# ---------------------------------------------------------------------------
# API Gateway: integrations and authorizers are per-API sub-listings
# ---------------------------------------------------------------------------

_APIGW = "aws_core__aws_apigateway_http_api"
_API_INVOKES = ("INVOKES_LAMBDA__aws_core", "outbound")
_API_AUTH = ("AUTHENTICATES_VIA_USER_POOL__aws_core", "outbound")
_LAMBDA_URI = f"arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/{_LAMBDA_ARN}/invocations"
_POOL_ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Pool0001"


def _api_item(**overrides: Any) -> dict[str, Any]:
    responses: dict[str, Any] = {
        "get_apis": {"Items": [{"ApiId": "api1", "Name": "api"}]},
        "get_stages": {"Items": []},
        "get_routes": {"Items": [{"RouteKey": "GET /", "AuthorizationType": "JWT"}]},
        "get_integrations": {"Items": [{"IntegrationType": "AWS_PROXY", "IntegrationUri": _LAMBDA_URI}]},
        "get_authorizers": {"Items": [{"JwtConfiguration": {"Issuer": _POOL_ISSUER}}]},
    }
    responses.update(overrides)
    client = _Client(responses)
    return next(iter(apigateway_http_apis_detailed(None, client_for=lambda _svc: client)))


class TestApiGatewayReads:
    def test_complete_with_edges(self):
        item = _api_item()
        assert item["_integration_lambda_arns"] == [_LAMBDA_ARN]
        assert _reads(_APIGW, item) == {_API_INVOKES: COMPLETE, _API_AUTH: COMPLETE}

    def test_complete_and_empty(self):
        item = _api_item(get_integrations={"Items": []}, get_authorizers={"Items": []})
        assert _reads(_APIGW, item) == {_API_INVOKES: COMPLETE, _API_AUTH: COMPLETE}

    def test_failed_integrations(self):
        item = _api_item(get_integrations=_denied("GetIntegrations"))
        assert item["_integration_lambda_arns"] == []
        assert _reads(_APIGW, item)[_API_INVOKES] == FAILED
        assert _reads(_APIGW, item)[_API_AUTH] == COMPLETE

    def test_failed_authorizers(self):
        item = _api_item(get_authorizers=_denied("GetAuthorizers"))
        assert _reads(_APIGW, item)[_API_AUTH] == FAILED

    def test_truncated_integrations_are_partial(self):
        item = _api_item(get_integrations={"Items": [], "NextToken": "more"})
        assert _reads(_APIGW, item)[_API_INVOKES] == PARTIAL

    def test_a_lambda_integration_the_parser_cannot_name_is_partial(self):
        # A Lambda-proxy integration whose URI does not parse (here a stage-variable reference): the API
        # invokes a Lambda the edge cannot name, which is not "invokes nothing".
        unparsed = {"Items": [{"IntegrationType": "AWS_PROXY", "IntegrationUri": "${stageVariables.fn}"}]}
        assert _reads(_APIGW, _api_item(get_integrations=unparsed))[_API_INVOKES] == PARTIAL

    def test_non_lambda_integrations_are_out_of_scope_not_partial(self):
        other = {
            "Items": [
                {"IntegrationType": "HTTP_PROXY", "IntegrationUri": "https://backend.example.com"},
                {"IntegrationType": "AWS_PROXY", "IntegrationSubtype": "SQS-SendMessage"},
            ]
        }
        assert _reads(_APIGW, _api_item(get_integrations=other))[_API_INVOKES] == COMPLETE

    def test_a_cognito_issuer_the_pattern_cannot_read_is_partial(self):
        unreadable = {"Items": [{"JwtConfiguration": {"Issuer": f"{_POOL_ISSUER}/"}}]}
        assert _reads(_APIGW, _api_item(get_authorizers=unreadable))[_API_AUTH] == PARTIAL

    def test_a_non_cognito_issuer_is_out_of_scope_not_partial(self):
        other = {"Items": [{"JwtConfiguration": {"Issuer": "https://login.example.com/"}}]}
        assert _reads(_APIGW, _api_item(get_authorizers=other))[_API_AUTH] == COMPLETE

    def test_truncated_routes_leave_the_authorization_map_unknown(self):
        item = _api_item(get_routes={"Items": [{"RouteKey": "GET /"}], "NextToken": "more"})
        assert item["_route_authorization_types"] is None


# ---------------------------------------------------------------------------
# IAM roles and users: hydrate-slot listings and the trust policy
# ---------------------------------------------------------------------------

_IAM_ROLE = "aws_core__aws_iam_role"
_IAM_USER = "aws_core__aws_iam_user"
_ATTACHES = ("ATTACHES_POLICY__aws_core", "outbound")
_FEDERATES = ("FEDERATES_INTO_ROLE__aws_core", "inbound")
_TRUSTS = ("TRUSTS_ACCOUNT__aws_core", "outbound")
_TRUST_DOC = {
    "Statement": [
        {"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::444455556666:root"}, "Action": "sts:AssumeRole"}
    ]
}


def _lambda_item(function: dict[str, Any]) -> dict[str, Any]:
    """One function as the Lambda reader yields it, its policy answered "no policy" (ResourceNotFoundException)."""
    client = _Client(
        {
            "list_functions": {"Functions": [function]},
            "get_policy": ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "none"}}, "GetPolicy"),
        }
    )
    return next(iter(customfns.lambda_functions_described(None, client_for=lambda _svc: client)))


def _role_item(attached: Any, *, trust: Any = None) -> dict[str, Any]:
    trust = _TRUST_DOC if trust is None else trust
    role = {"RoleName": "worker", "Arn": _ROLE_ARN, "AssumeRolePolicyDocument": trust}
    client = _Client(
        {
            "list_roles": {"Roles": [role]},
            "get_account_summary": {"SummaryMap": {"Roles": 1}},
            "get_role": {"Role": role},
            "list_attached_role_policies": attached,
        }
    )
    return next(iter(iam_roles_described(None, client_for=lambda _svc: client)))


def _user_item(attached: Any) -> dict[str, Any]:
    user = {"UserName": "dev", "Arn": f"arn:aws:iam::{_ACCOUNT}:user/dev"}
    client = _Client(
        {
            "list_users": {"Users": [user]},
            "get_account_summary": {"SummaryMap": {"Users": 1}},
            "get_user": {"User": user},
            "list_attached_user_policies": attached,
            "list_mfa_devices": {"MFADevices": []},
            "get_login_profile": ClientError({"Error": {"Code": "NoSuchEntity", "Message": "no"}}, "GetLoginProfile"),
        }
    )
    return next(iter(iam_users_described(None, client_for=lambda _svc: client)))


_ONE_POLICY = {"AttachedPolicies": [{"PolicyName": "p", "PolicyArn": _POLICY_ARN}], "IsTruncated": False}


class TestIamReads:
    @pytest.mark.parametrize(("make", "entity_type"), [(_role_item, _IAM_ROLE), (_user_item, _IAM_USER)])
    def test_attached_policies_four_ways(self, make, entity_type):
        assert _reads(entity_type, make(_ONE_POLICY))[_ATTACHES] == COMPLETE
        empty = make({"AttachedPolicies": [], "IsTruncated": False})
        assert empty["_attached_policy_arns"] == []
        assert _reads(entity_type, empty)[_ATTACHES] == COMPLETE
        truncated = make({**_ONE_POLICY, "IsTruncated": True, "Marker": "m"})
        assert _reads(entity_type, truncated)[_ATTACHES] == PARTIAL
        denied = make(_denied("ListAttachedPolicies"))
        assert denied["_attached_policy_arns"] is None
        assert _reads(entity_type, denied)[_ATTACHES] == FAILED

    def test_aws_managed_policies_are_out_of_scope_not_partial(self):
        managed = {"AttachedPolicies": [{"PolicyArn": "arn:aws:iam::aws:policy/ReadOnlyAccess"}], "IsTruncated": False}
        assert _reads(_IAM_ROLE, _role_item(managed))[_ATTACHES] == COMPLETE

    def test_a_decoded_trust_policy_is_complete(self):
        reads = _reads(_IAM_ROLE, _role_item(_ONE_POLICY))
        assert reads[_FEDERATES] == COMPLETE
        assert reads[_TRUSTS] == COMPLETE

    def test_an_encoded_trust_policy_is_partial_for_the_path_rule(self):
        # The FEDERATES_INTO_ROLE path walks a decoded document; a URL-encoded string yields no edge,
        # and that is not "trusts no identity provider". The trust summary decodes it, so TRUSTS_ACCOUNT
        # stays complete.
        encoded = "%7B%22Statement%22%3A%5B%5D%7D"
        reads = _reads(_IAM_ROLE, _role_item(_ONE_POLICY, trust=encoded))
        assert reads[_FEDERATES] == PARTIAL
        assert reads[_TRUSTS] == COMPLETE

    def test_an_unreadable_trust_policy_is_partial(self):
        reads = _reads(_IAM_ROLE, _role_item(_ONE_POLICY, trust="not json"))
        assert reads[_TRUSTS] == PARTIAL
        assert reads[_FEDERATES] == PARTIAL


# ---------------------------------------------------------------------------
# Route 53: an alias the collector cannot wire
# ---------------------------------------------------------------------------

_ZONE = "aws_core__aws_route53_zone"
_ROUTES = ("ROUTES_TRAFFIC__aws_core", "outbound")
_CF_ARN = f"arn:aws:cloudfront::{_ACCOUNT}:distribution/E1"


_RESOLVES = ("RESOLVES_TO_TARGET__aws_core", "outbound")
_RECORD = "aws_core__aws_route53_record_set"


def _route53_client(records: Any) -> _Client:
    return _Client(
        {
            "list_distributions": {
                "DistributionList": {"Items": [{"DomainName": "d1.cloudfront.net", "ARN": _CF_ARN}]}
            },
            "list_hosted_zones": {"HostedZones": [{"Id": "/hostedzone/Z1", "Name": "example.com."}]},
            "list_resource_record_sets": records,
            "describe_load_balancers": {"LoadBalancers": []},
        }
    )


def _zone_item(records: Any) -> dict[str, Any]:
    client = _route53_client(records)
    return next(iter(route53_zones_with_alias_targets(None, client_for=lambda _svc: client)))


def _record_items(records: Any) -> list[dict[str, Any]]:
    client = _route53_client(records)
    return list(route53_record_sets_described(None, client_for=lambda _svc: client))


def _alias(domain: str, name: str = "example.com.") -> dict[str, Any]:
    return {"Name": name, "Type": "A", "AliasTarget": {"DNSName": f"{domain}."}}


class TestRoute53Reads:
    """The zone's former direct routes read complete and empty; each record set reads what it resolves to
    (aws-core-tap#220)."""

    def test_the_zone_s_replaced_routes_read_complete(self):
        assert _reads(_ZONE, _zone_item({"ResourceRecordSets": [_alias("d1.cloudfront.net")]}))[_ROUTES] == COMPLETE

    def test_complete_with_a_resolved_alias(self):
        (item,) = _record_items({"ResourceRecordSets": [_alias("d1.cloudfront.net")]})
        assert [t["key"] for t in item["_resolves_cloudfront"]] == [_CF_ARN]
        assert _reads(_RECORD, item)[_RESOLVES] == COMPLETE

    def test_records_that_are_not_routed_aliases_read_complete_and_empty(self):
        # Only load balancer, CloudFront and in-zone aliases are in RESOLVES_TO_TARGET's scope: a TXT record, or an alias
        # to another service, resolves to nothing this edge names, and says so completely.
        txt = {"Name": "t.example.com.", "Type": "TXT", "ResourceRecords": [{"Value": "x"}]}
        website = _alias("s3-website-us-east-1.amazonaws.com", "w.example.com.")
        for item in _record_items({"ResourceRecordSets": [txt, website]}):
            assert _reads(_RECORD, item)[_RESOLVES] == COMPLETE

    def test_an_alias_to_a_load_balancer_not_in_the_listing_is_partial(self):
        # One the listing does not hold (another account's) is a resolution seen and not wired: not an absence.
        (item,) = _record_items({"ResourceRecordSets": [_alias("lb-1.us-east-1.elb.amazonaws.com")]})
        assert _reads(_RECORD, item)[_RESOLVES] == PARTIAL

    def test_an_alias_to_a_distribution_not_listed_is_partial(self):
        (item,) = _record_items({"ResourceRecordSets": [_alias("elsewhere.cloudfront.net")]})
        assert _reads(_RECORD, item)[_RESOLVES] == PARTIAL

    def test_a_record_page_that_says_more_yields_no_record_sets(self):
        # The zone's listing stopped short: none of it is processed, and the zone's surface says why.
        assert _record_items({"ResourceRecordSets": [_alias("d1.cloudfront.net")], "IsTruncated": True, "NextRecordName": "x"}) == []
        assert _zone_item({"ResourceRecordSets": [], "IsTruncated": True, "NextRecordName": "x"})["Id"] == "/hostedzone/Z1"

    def test_a_failed_record_listing_yields_the_zone_and_no_record_sets(self):
        # The zone is still observed; its record sets are not, and its surface is incomplete.
        assert _record_items(_denied("ListResourceRecordSets")) == []
        assert _zone_item(_denied("ListResourceRecordSets"))["Id"] == "/hostedzone/Z1"

    def test_a_failed_record_listing_never_claims_the_zone_s_replaced_routes(self):
        # Its old direct edges are kept: the record sets that replace them were not read (PR 221 review).
        assert _reads(_ZONE, _zone_item(_denied("ListResourceRecordSets")))[_ROUTES] == FAILED


# ---------------------------------------------------------------------------
# S3: the edge reads a hydrate slot
# ---------------------------------------------------------------------------

_BUCKET = "aws_core__aws_s3_bucket"
_ENCRYPTED = ("ENCRYPTED_WITH_KEY__aws_core", "outbound")


class _S3Session:
    def __init__(self, client: _Client) -> None:
        self._client = client

    def client(self, service: str, **_kw: Any) -> _Client:
        return self._client if service == "s3" else _Client({"get_metric_data": {"MetricDataResults": []}})


def _bucket_item(encryption: Any) -> dict[str, Any]:
    client = _Client(
        {
            "list_buckets": {"Buckets": [{"Name": "b1", "BucketArn": "arn:aws:s3:::b1"}]},
            "get_bucket_location": {"LocationConstraint": "us-east-1"},
            "get_bucket_encryption": encryption,
            "get_public_access_block": {},
            "get_bucket_versioning": {},
            "get_bucket_policy_status": {},
            "get_bucket_policy": {},
        }
    )
    session = _S3Session(client)
    return next(iter(s3_buckets_hydrated(session, client_for=lambda _svc: client)))


def _sse(key_id: str) -> dict[str, Any]:
    return {
        "ServerSideEncryptionConfiguration": {
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": key_id}}]
        }
    }


class TestS3Reads:
    def test_complete_with_a_key(self):
        assert _reads(_BUCKET, _bucket_item(_sse(_KMS_ARN)))[_ENCRYPTED] == COMPLETE

    def test_no_encryption_configuration_is_complete_and_empty(self):
        absent = ClientError(
            {"Error": {"Code": "ServerSideEncryptionConfigurationNotFoundError", "Message": "none"}},
            "GetBucketEncryption",
        )
        assert _reads(_BUCKET, _bucket_item(absent))[_ENCRYPTED] == COMPLETE

    def test_denied_encryption_read_is_failed(self):
        assert _reads(_BUCKET, _bucket_item(_denied("GetBucketEncryption")))[_ENCRYPTED] == FAILED

    def test_a_key_reference_that_is_not_an_arn_is_partial(self):
        # A bare key id names a real key the edge cannot be keyed to without a join: not "no key".
        assert _reads(_BUCKET, _bucket_item(_sse("1234abcd-12ab-34cd-56ef-1234567890ab")))[_ENCRYPTED] == PARTIAL


# ---------------------------------------------------------------------------
# aws_op items, fail-closed custom_fn keys, unmodeled targets, folding
# ---------------------------------------------------------------------------


class TestLaunchedFromLaunchTemplate:
    _LT = ("LAUNCHED_FROM_LAUNCH_TEMPLATE__aws_core", "outbound")

    def _instance(self, *tags: dict[str, Any]) -> dict[str, Any]:
        return {"InstanceId": "i-0123456789abcdef0", "VpcId": "vpc-1", "SubnetId": "subnet-1", "Tags": list(tags)}

    def test_other_tags_are_out_of_scope_so_the_read_is_complete(self):
        reads = _reads("aws_core__aws_ec2_instance", self._instance({"Key": "Name", "Value": "web-1"}, {"Key": "aws:ec2launchtemplate:id", "Value": "lt-0123456789abcdef0"}))
        assert reads[self._LT] == COMPLETE

    def test_an_instance_with_no_template_tag_is_complete(self):
        assert _reads("aws_core__aws_ec2_instance", self._instance({"Key": "Name", "Value": "web-1"}))[self._LT] == COMPLETE

    def test_a_template_tag_that_is_not_an_id_is_partial(self):
        assert _reads("aws_core__aws_ec2_instance", self._instance({"Key": "aws:ec2launchtemplate:id", "Value": "not-an-id"}))[self._LT] == PARTIAL


class TestJudgingRules:
    def test_an_aws_op_item_is_its_own_record(self):
        proxy = {
            "DBProxyName": "p",
            "DBProxyArn": f"arn:aws:rds:us-east-1:{_ACCOUNT}:db-proxy:prx-1",
            "RoleArn": _ROLE_ARN,
            "VpcSubnetIds": ["subnet-1"],
        }
        reads = _reads("aws_core__aws_rds_db_proxy", proxy)
        assert reads == {
            ("ASSUMES_ROLE__aws_core", "outbound"): COMPLETE,
            ("RESIDES_IN_SUBNET__aws_core", "outbound"): COMPLETE,
        }

    def test_the_lambda_reader_declares_its_listed_fields_as_an_aws_op_item_would_be(self):
        # The Lambda entry is a custom_fn since it reads each function's policy (aws-core-tap#290); the listed item
        # is still ListFunctions' own record, so the reader declares the keys its rules read complete.
        fn = {**TestFieldPresence._FN, "LoggingConfig": {"LogGroup": "/aws/lambda/worker"}}
        reads = _reads("aws_core__aws_lambda", _lambda_item(fn))
        assert reads == {
            ("ASSUMES_ROLE__aws_core", "outbound"): COMPLETE,
            ("WRITES_LOGS__aws_core", "outbound"): COMPLETE,
            ("PERMITS_ACCOUNT__aws_core", "outbound"): COMPLETE,
        }

    def test_a_transform_that_cannot_map_a_reference_makes_it_partial(self):
        # A queue encrypted under an alias: the key exists, the edge cannot name it.
        queue = {
            "QueueArn": f"arn:aws:sqs:us-east-1:{_ACCOUNT}:q",
            "KmsMasterKeyId": "alias/aws/sqs",
            EDGE_READS: {"KmsMasterKeyId": COMPLETE},
        }
        assert _reads("aws_core__aws_sqs_queue", queue)[_ENCRYPTED] == PARTIAL

    def test_an_undeclared_custom_fn_key_fails_closed(self):
        # A custom_fn item that does not say how it read the key a rule reads is never complete.
        queue = {"QueueArn": f"arn:aws:sqs:us-east-1:{_ACCOUNT}:q", "KmsMasterKeyId": _KMS_ARN}
        assert _reads("aws_core__aws_sqs_queue", queue)[_ENCRYPTED] == PARTIAL

    def test_an_unmodeled_target_is_partial(self):
        entry = _entry(_EVENTBRIDGE)
        node = project_item(entry, _rule_item({"Targets": []}))
        reads = anchor_reads(node, entry, modeled_types=_MODELED - {"aws_core__aws_lambda"}, transforms=_TRANSFORMS)
        assert reads[_INVOKES] == PARTIAL

    def test_every_edge_the_emitter_drops_with_a_warning_reads_partial(self):
        # emit_edges warns (EDGE_DROPPED) on exactly one path: a target type the collector does not
        # model. The same rule must never read complete, or a claim would cover an edge never sent.
        entry = _entry(_EVENTBRIDGE)
        node = project_item(entry, _rule_item({"Targets": [{"Id": "t", "Arn": _LAMBDA_ARN}]}))
        modeled = _MODELED - {"aws_core__aws_lambda"}
        emission = emit_edges(node, entry, modeled_types=modeled, transforms=_TRANSFORMS, dimensions={})
        assert emission.warnings
        assert not any(e["edge"]["edge_type"] == "INVOKES_LAMBDA__aws_core" for e in emission.envelopes)
        assert anchor_reads(node, entry, modeled_types=modeled, transforms=_TRANSFORMS)[_INVOKES] == PARTIAL

    def test_rules_of_one_type_and_direction_fold_to_the_worst(self):
        # CloudTrail has two WRITES_LOGS rules (bucket, log group); a log-group reference the transform
        # cannot map makes the ONE claim partial even though the bucket rule read complete.
        trail = {
            "TrailARN": f"arn:aws:cloudtrail:us-east-1:{_ACCOUNT}:trail/t",
            "S3BucketName": "logs",
            "CloudWatchLogsLogGroupArn": "arn:aws:s3:::not-a-log-group",
            "KmsKeyId": _KMS_ARN,
            EDGE_READS: {"S3BucketName": COMPLETE, "CloudWatchLogsLogGroupArn": COMPLETE, "KmsKeyId": COMPLETE},
        }
        reads = _reads("aws_core__aws_cloudtrail_trail", trail)
        assert reads[("WRITES_LOGS__aws_core", "outbound")] == PARTIAL
        assert reads[_ENCRYPTED] == COMPLETE


class TestFieldPresence:
    """Q34 (2026-10-05): a field AWS omits when unset looks the same as a field an older API version
    never returns. A read over an absent field is ``partial`` unless the same response establishes the
    absence as an answer; the claim is still made, so the gap is on the batch record."""

    _FN = {"FunctionName": "worker", "FunctionArn": _LAMBDA_ARN, "Role": _ROLE_ARN}
    _WRITES_LOGS = ("WRITES_LOGS__aws_core", "outbound")
    _CERT = ("RETRIEVES_CERT_FROM__aws_core", "outbound")
    _DIST = "aws_core__aws_cloudfront_distribution"

    def test_lambda_without_logging_config_drops_to_partial(self):
        reads = _reads("aws_core__aws_lambda", _lambda_item(dict(self._FN)))
        assert reads[self._WRITES_LOGS] == PARTIAL
        assert reads[_ASSUMES] == COMPLETE

    def test_lambda_with_logging_config_stays_complete(self):
        fn = {**self._FN, "LoggingConfig": {"LogFormat": "Text", "LogGroup": "/aws/lambda/worker"}}
        assert _reads("aws_core__aws_lambda", _lambda_item(fn))[self._WRITES_LOGS] == COMPLETE

    def test_an_unencrypted_log_group_is_partial(self):
        group = {"logGroupName": "g", "logGroupArn": f"arn:aws:logs:us-east-1:{_ACCOUNT}:log-group:g"}
        assert _reads("aws_core__aws_cloudwatch_log_group", group)[_ENCRYPTED] == PARTIAL
        assert _reads("aws_core__aws_cloudwatch_log_group", {**group, "kmsKeyId": _KMS_ARN})[_ENCRYPTED] == COMPLETE

    def test_an_eventbridge_rule_without_a_role_is_partial(self):
        rule = {k: v for k, v in _RULE.items() if k != "RoleArn"}
        client = _Client({"list_rules": {"Rules": [rule]}, "list_targets_by_rule": {"Targets": []}})
        item = next(iter(eventbridge_rules_with_targets(None, client_for=lambda _svc: client)))
        reads = _reads(_EVENTBRIDGE, item)
        assert reads[_ASSUMES] == PARTIAL
        assert reads[_INVOKES] == COMPLETE

    def _dist(self, viewer_certificate: dict[str, Any]) -> dict[str, Any]:
        return with_edge_reads(
            {
                "ARN": f"arn:aws:cloudfront::{_ACCOUNT}:distribution/E1",
                "Origins": {"Quantity": 0, "Items": []},
                "ViewerCertificate": viewer_certificate,
            },
            {"Origins": COMPLETE, "ViewerCertificate": COMPLETE},
        )

    def test_the_default_certificate_establishes_no_acm_certificate(self):
        dist = self._dist({"CloudFrontDefaultCertificate": True, "CertificateSource": "cloudfront"})
        assert _reads(self._DIST, dist)[self._CERT] == COMPLETE

    def test_an_acm_source_without_its_arn_is_partial(self):
        assert _reads(self._DIST, self._dist({"CertificateSource": "acm"}))[self._CERT] == PARTIAL

    def test_an_iam_certificate_establishes_no_acm_certificate(self):
        dist = self._dist({"IAMCertificateId": "ASCA1", "CertificateSource": "iam"})
        assert _reads(self._DIST, dist)[self._CERT] == COMPLETE

    def test_a_viewer_certificate_that_names_no_source_is_partial(self):
        assert _reads(self._DIST, self._dist({}))[self._CERT] == PARTIAL

    def test_sqs_without_a_key_is_complete_only_when_the_sse_attributes_were_returned(self):
        queue = {"QueueArn": f"arn:aws:sqs:us-east-1:{_ACCOUNT}:q", EDGE_READS: {"KmsMasterKeyId": COMPLETE}}
        assert _reads("aws_core__aws_sqs_queue", queue)[_ENCRYPTED] == PARTIAL
        answered = {**queue, "SqsManagedSseEnabled": "true"}
        assert _reads("aws_core__aws_sqs_queue", answered)[_ENCRYPTED] == COMPLETE

    def test_a_field_absent_inside_a_list_element_is_that_element_s_answer(self):
        # A trust statement with no Federated principal is read whole: FEDERATES_INTO_ROLE stays complete.
        assert _reads(_IAM_ROLE, _role_item(_ONE_POLICY))[_FEDERATES] == COMPLETE

    def test_a_trail_without_cloudwatch_logs_or_kms_is_partial(self):
        trail = {
            "TrailARN": f"arn:aws:cloudtrail:us-east-1:{_ACCOUNT}:trail/t",
            "S3BucketName": "logs",
            EDGE_READS: {"S3BucketName": COMPLETE, "CloudWatchLogsLogGroupArn": COMPLETE, "KmsKeyId": COMPLETE},
        }
        reads = _reads("aws_core__aws_cloudtrail_trail", trail)
        assert reads[("WRITES_LOGS__aws_core", "outbound")] == PARTIAL
        assert reads[_ENCRYPTED] == PARTIAL

    def test_subnet_vpc_is_present_and_complete(self):
        subnet = {
            "SubnetId": "subnet-1",
            "SubnetArn": f"arn:aws:ec2:us-east-1:{_ACCOUNT}:subnet/subnet-1",
            "VpcId": "vpc-1",
        }
        assert _reads("aws_core__aws_subnet", subnet)[("PARTITIONED_INTO_SUBNET__aws_core", "inbound")] == COMPLETE


class TestFilteringTransforms:
    """A filtering transform's ``None`` leaves the read complete only for a value its own test
    recognises as out of scope; any other value it cannot map is partial."""

    _CONTENT = ("RETRIEVES_CONTENT_FROM__aws_core", "outbound")
    _DIST = "aws_core__aws_cloudfront_distribution"

    def _dist(self, *domains: str) -> dict[str, Any]:
        return with_edge_reads(
            {
                "ARN": f"arn:aws:cloudfront::{_ACCOUNT}:distribution/E1",
                "Origins": {"Items": [{"Id": d, "DomainName": d} for d in domains]},
                "ViewerCertificate": {"CloudFrontDefaultCertificate": True},
            },
            {"Origins": COMPLETE, "ViewerCertificate": COMPLETE},
        )

    def test_a_non_s3_origin_is_out_of_scope(self):
        assert (
            _reads(self._DIST, self._dist("api.example.com", "lb-1.us-east-1.elb.amazonaws.com"))[self._CONTENT]
            == COMPLETE
        )

    def test_an_s3_origin_the_transform_cannot_read_is_partial(self):
        # An S3 host the origin pattern does not cover: a bucket the edge cannot name.
        assert _reads(self._DIST, self._dist("bucket.s3.amazonaws.com.evil"))[self._CONTENT] == PARTIAL

    def test_an_aws_managed_policy_is_out_of_scope(self):
        managed = {
            "AttachedPolicies": [{"PolicyArn": "arn:aws-us-gov:iam::aws:policy/ReadOnlyAccess"}],
            "IsTruncated": False,
        }
        assert _reads(_IAM_ROLE, _role_item(managed))[_ATTACHES] == COMPLETE

    def test_a_policy_reference_that_is_not_an_iam_arn_is_partial(self):
        odd = {"AttachedPolicies": [{"PolicyArn": "ReadOnlyAccess"}], "IsTruncated": False}
        assert _reads(_IAM_ROLE, _role_item(odd))[_ATTACHES] == PARTIAL


def _anchor(node: Any) -> dict[str, Any]:
    """The anchor the collector names ``node`` by: its sent envelope's type and full natural key."""
    return node_anchor(node_envelope(node, {}, persist_configuration=False))


class TestClaims:
    def test_claim_shape(self):
        entry = _entry(_EVENTBRIDGE)
        node = project_item(entry, _rule_item(_denied("ListTargetsByRule")))
        reads = anchor_reads(node, entry, modeled_types=_MODELED, transforms=_TRANSFORMS)
        claims = claims_for(_anchor(node), reads, unclaimable=frozenset())
        assert {
            "edge_type": "INVOKES_LAMBDA__aws_core",
            "anchor": {"entity_type": _EVENTBRIDGE, "key": _anchor(node)["key"]},
            "direction": "outbound",
            "read": FAILED,
        } in claims
        assert all(set(c) == {"edge_type", "anchor", "direction", "read"} for c in claims)

    def test_the_anchor_is_the_full_natural_key_the_node_is_sent_with(self):
        # The anchor is read by the same function address_batch dedupes nodes on, from the payload the
        # batch sends: every declared key property, each with the value core will search for.
        from tap_grid.registry import get_model_class

        entry = _entry(_EVENTBRIDGE)
        node = project_item(entry, _rule_item({"Targets": []}))
        envelope = node_envelope(node, {}, persist_configuration=False)
        anchor = node_anchor(envelope)
        assert anchor == {"entity_type": _EVENTBRIDGE, "key": node_key(envelope)}
        assert tuple(anchor["key"]) == tuple(get_model_class(_EVENTBRIDGE).NATURAL_KEY)
        assert all(value not in (None, "") for value in anchor["key"].values())
        assert "entity_id" not in anchor

    def test_a_scope_another_entry_writes_into_is_not_claimed(self):
        entries = [
            {"entity_type": "a", "edges": [{"edge_type": "T", "direction": "outbound", "target_type": "b"}]},
            {"entity_type": "b", "edges": [{"edge_type": "T", "direction": "inbound", "target_type": "a"}]},
        ]
        assert shared_scopes(entries) == {("b", "T", "inbound"), ("a", "T", "outbound")}
        node = project_item(_entry(_EVENTBRIDGE), _rule_item({"Targets": []}))
        unclaimable = frozenset({(_EVENTBRIDGE, "INVOKES_LAMBDA__aws_core", "outbound")})
        claims = claims_for(_anchor(node), {_INVOKES: COMPLETE, _ASSUMES: COMPLETE}, unclaimable=unclaimable)
        assert [c["edge_type"] for c in claims] == ["ASSUMES_ROLE__aws_core"]

    def test_the_manifest_has_no_shared_scope(self):
        # Every claim the collector makes today is over a scope only its anchor's own rules write.
        scopes = {(e["entity_type"], r["edge_type"], r["direction"]) for e in _ENTRIES for r in e.get("edges", [])}
        assert scopes.isdisjoint(shared_scopes(_ENTRIES))

    def test_one_claim_per_scope_with_the_worst_read(self):
        anchor = {"entity_type": _EVENTBRIDGE, "key": {"arn": f"arn:aws:events:us-east-1:{_ACCOUNT}:rule/r"}}
        merged = merge_claims(
            [
                {"edge_type": "T", "anchor": anchor, "direction": "outbound", "read": COMPLETE},
                {"edge_type": "T", "anchor": dict(anchor), "direction": "outbound", "read": FAILED},
                {"edge_type": "T", "anchor": anchor, "direction": "inbound", "read": COMPLETE},
            ]
        )
        assert sorted((c["direction"], c["read"]) for c in merged) == [("inbound", COMPLETE), ("outbound", FAILED)]

    @pytest.mark.django_db
    def test_batch_carries_the_section_only_when_there_are_claims(self):
        claim = {
            "edge_type": "T",
            "anchor": {"entity_type": _EVENTBRIDGE, "key": {"arn": f"arn:aws:events:us-east-1:{_ACCOUNT}:rule/r"}},
            "direction": "outbound",
            "read": COMPLETE,
        }
        kwargs = {
            "source": "s",
            "manifest_version": "1",
            "account_id": "1",
            "regions": [],
            "node_envelopes": [],
            "edge_envelopes": [],
        }
        assert "edge_cases" not in assemble_batch(**kwargs)["batches"][0]
        assert "edge_cases" not in assemble_batch(**kwargs, authority=[])["batches"][0]
        assert assemble_batch(**kwargs, authority=[claim])["batches"][0]["edge_cases"] == {"authority": [claim]}


class TestOtherEdgeProducers:
    """Claims are made only from manifest edge rules. An edge type another producer in this collector
    also writes could put edges into a claimed scope that the claim's read knows nothing about."""

    _MODULES = ("organizations", "landing_zone", "findings", "containment")

    def _constants(self, module: str) -> set[str]:
        path = Path(inspect.getfile(customfns)).with_name(f"{module}.py")
        tree = ast.parse(path.read_text())
        return {
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            and node.value.value.endswith("__aws_core")
        }

    def test_only_writes_logs_is_shared_and_never_at_a_claimed_anchor_type(self):
        rule_types = {r["edge_type"] for e in _ENTRIES for r in e.get("edges", [])}
        containment_types = {e["containment"]["edge_type"] for e in _ENTRIES if e.get("containment")}
        shared = set().union(*(self._constants(m) for m in self._MODULES)) & rule_types
        assert shared == {"WRITES_LOGS__aws_core"}
        assert not (containment_types & rule_types)
        # The landing zone writes WRITES_LOGS from a Config delivery channel, which no manifest entry is,
        # so it can never fall inside a claim made at a Lambda or a trail.
        source = Path(inspect.getfile(customfns)).with_name("landing_zone.py").read_text()
        assert source.count("WRITES_LOGS,") == 1
        assert "WRITES_LOGS, CONFIG_DELIVERY_CHANNEL," in source
        claimed_anchor_types = {
            e["entity_type"]
            for e in _ENTRIES
            if any(r["edge_type"] == "WRITES_LOGS__aws_core" for r in e.get("edges", []))
        }
        assert "aws_core__aws_config_delivery_channel" not in claimed_anchor_types


# ---------------------------------------------------------------------------
# Through the collector
# ---------------------------------------------------------------------------


def _capture(monkeypatch) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    real_submit = Boto3Collector._submit

    def _submit(self, document, **kwargs):
        documents.append(document)
        return real_submit(self, document, **kwargs)

    monkeypatch.setattr(Boto3Collector, "_submit", _submit)
    return documents


def _run() -> Boto3Collector:
    collector = Boto3Collector(fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7()))
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []
    return collector


_SLICE_RULE = {
    "Name": "slice-rule",
    "Arn": f"arn:aws:events:us-east-1:{_ACCOUNT}:rule/slice-rule",
    "EventBusName": "default",
}


@pytest.mark.django_db
@pytest.mark.usefixtures("_stub_aws")
class TestThroughTheCollector:
    def test_claims_are_judged_and_logged_but_not_sent_to_an_importer_without_the_section(self, monkeypatch):
        monkeypatch.setattr(collector_mod, "importer_accepts_edge_cases", lambda: False)
        documents = _capture(monkeypatch)
        collector = _run()
        assert "edge_cases" not in documents[0]["batches"][0]
        record = next(e for e in collector._ctx.report.entries("info") if e["message_code"] == "EDGE_AUTHORITY_CLAIMS")
        assert record["message_data"]["emitted"] is False
        assert sum(record["message_data"]["counts"].values()) > 0

    def test_a_failed_target_listing_is_sent_as_failed(self, monkeypatch):
        monkeypatch.setattr(collector_mod, "importer_accepts_edge_cases", lambda: True)
        monkeypatch.setitem(_CANNED, "list_rules", {"Rules": [_SLICE_RULE]})

        def _denied_targets(self, **_kw):
            raise _denied("ListTargetsByRule")

        monkeypatch.setattr(_CannedClient, "list_targets_by_rule", _denied_targets, raising=False)
        # Judge only: the document is captured and not imported (the next test imports one).
        documents: list[dict[str, Any]] = []

        def _judge_only(self, document, **_kw):
            documents.append(document)
            return SimpleNamespace(imported_batches=[], counts=SimpleNamespace(batches_imported=0))

        monkeypatch.setattr(Boto3Collector, "_submit", _judge_only)
        _run()
        claims = documents[0]["batches"][0]["edge_cases"]["authority"]
        rule = next(n for n in documents[0]["batches"][0]["nodes"] if n["entity"]["entity_type"] == _EVENTBRIDGE)
        rule_claims = {(c["edge_type"], c["direction"]): c["read"] for c in claims if c["anchor"] == node_anchor(rule)}
        assert rule_claims[_INVOKES] == FAILED
        # Every anchor names a node by type and key, never by an id the collector minted.
        assert all(set(c["anchor"]) == {"entity_type", "key"} for c in claims)
        # One claim per scope across the whole batch.
        scopes = [(c["edge_type"], repr(sorted(c["anchor"].items())), c["direction"]) for c in claims]
        assert len(scopes) == len(set(scopes))
        # Every claim carries a read from the closed set; none is defaulted.
        assert {c["read"] for c in claims} <= {COMPLETE, PARTIAL, FAILED}

    def _lb_claims(self, monkeypatch) -> dict[tuple[str, str], str]:
        """The claims a judge-only run sends for the slice's Application Load Balancer's replaced route scopes."""
        monkeypatch.setattr(collector_mod, "importer_accepts_edge_cases", lambda: True)
        documents: list[dict[str, Any]] = []

        def _judge_only(self, document, **_kw):
            documents.append(document)
            return SimpleNamespace(imported_batches=[], counts=SimpleNamespace(batches_imported=0))

        monkeypatch.setattr(Boto3Collector, "_submit", _judge_only)
        _run()
        batch = documents[0]["batches"][0]
        alb = next(n for n in batch["nodes"] if n["entity"]["entity_type"] == "aws_core__aws_alb" and node_key(n) == {"lb_arn": _LB_ARN})
        return {
            (c["edge_type"], c["direction"]): c["read"]
            for c in batch["edge_cases"]["authority"]
            if c["anchor"] == node_anchor(alb) and c["edge_type"] in ("FORWARDS_TO_TARGET_GROUP__aws_core", "ROUTES_TRAFFIC__aws_core")
        }

    @pytest.mark.spec("req-aws-collector-lb-topology-3")
    def test_a_load_balancer_whose_listeners_and_rules_were_read_claims_its_replaced_routes(self, monkeypatch):
        # The slice's ALB has one listener, whose DescribeRules answers empty: its replacement is all on the batch.
        assert self._lb_claims(monkeypatch) == {
            ("FORWARDS_TO_TARGET_GROUP__aws_core", "outbound"): COMPLETE,
            ("ROUTES_TRAFFIC__aws_core", "outbound"): COMPLETE,
        }

    @pytest.mark.spec("req-aws-collector-lb-topology-3")
    def test_a_denied_listener_read_sends_the_replaced_routes_failed_through_the_collector(self, monkeypatch):
        """The load balancer's own item reads its emptied slots complete; only the collector's post-pass
        (``withhold_unreplaced_lb_routes``) knows its listeners were not read, so this pins that pass in the run
        (PR 226 review)."""

        def _denied_listeners(self, **_kw):
            raise _denied("DescribeListeners")

        monkeypatch.setattr(_CannedClient, "describe_listeners", _denied_listeners, raising=False)
        assert self._lb_claims(monkeypatch) == {
            ("FORWARDS_TO_TARGET_GROUP__aws_core", "outbound"): FAILED,
            ("ROUTES_TRAFFIC__aws_core", "outbound"): FAILED,
        }

    @pytest.mark.spec("req-aws-collector-lb-topology-3")
    def test_a_denied_rule_read_sends_the_replaced_routes_failed_through_the_collector(self, monkeypatch):
        def _denied_rules(self, **_kw):
            raise _denied("DescribeRules")

        monkeypatch.setattr(_CannedClient, "describe_rules", _denied_rules, raising=False)
        assert set(self._lb_claims(monkeypatch).values()) == {FAILED}

    @pytest.mark.skipif(not authority.importer_accepts_edge_cases(), reason="this tap's importer predates edge_cases")
    def test_the_importer_accepts_the_claims(self, monkeypatch):
        documents = _capture(monkeypatch)
        collector = _run()
        assert documents[0]["batches"][0]["edge_cases"]["authority"]
        assert any(disposition == "imported" for _, disposition in collector._ctx.produced_batches)
