"""IAM policy documents, inline policies and group membership (aws-core-tap#358, ``req-aws-core-iam-policy-documents``).

A customer-managed policy's default-version document on the policy node; every user's, role's and group's inline
policies as nodes contained by the principal, with a surface per principal and a falsifier; group membership as
``MEMBER_OF_IAM_GROUP`` from each user to its group, read with ``GetGroup``.

Fake IAM clients, no network. The account is AWS's documentation example and every name below is made up.
"""

from __future__ import annotations

import json
import tomllib
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from urllib.parse import quote

import jsonschema
import pytest
from tap_plugin.aws_core.collectors.boto3_collector import iam_inline_policies as ip
from tap_plugin.aws_core.collectors.boto3_collector import iam_policy
from tap_plugin.aws_core.collectors.boto3_collector.authority import COMPLETE, EDGE_READS, FAILED, PARTIAL
from tap_plugin.aws_core.collectors.boto3_collector.customfns import iam_customer_policies_listed, iam_groups_listed
from tap_plugin.aws_core.collectors.boto3_collector.listing import surface_statement
from tap_plugin.aws_core.collectors.boto3_collector.projection import project_item
from tap_plugin.aws_core.collectors.boto3_collector.source import SourceError
from tap_plugin.aws_core.falsifiers import IamInlinePolicyFalsifier
from tap_plugin.aws_core.tests.grid_dimensions import stamp_dimensions
from tap_plugin.aws_core.tests.test_iam_credentials import (
    _entry,
    _error,
    _Iam,
    _items,
    _judge,
    _model,
    _payload,
    _session,
)
from tap_plugin.aws_core.tests.test_trial_run_live import _create_verb_schema, _prepare_null_payload

from tap_grid.falsifiers import DROPPED_FROM_OBSERVATION, PRESENT_AT_PROBE, UNDETERMINED, Candidate
from tap_grid.services import create_node, get_node

ACCOUNT = "111122223333"
OTHER_ACCOUNT = "444455556666"
ALICE = f"arn:aws:iam::{ACCOUNT}:user/alice"
BOB = f"arn:aws:iam::{ACCOUNT}:user/eng/bob"
DEPLOY = f"arn:aws:iam::{ACCOUNT}:role/deploy"
ADMINS = f"arn:aws:iam::{ACCOUNT}:group/admins"
READERS = f"arn:aws:iam::{ACCOUNT}:group/readers"
POLICY_ARN = f"arn:aws:iam::{ACCOUNT}:policy/team/s3-read"

INLINE = ip.INLINE_POLICY_TYPE
POLICY = "aws_core__aws_iam_policy"
GROUP = "aws_core__aws_iam_group"
USER = "aws_core__aws_iam_user"
ROLE = "aws_core__aws_iam_role"

S3_READ = {
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": "arn:aws:s3:::example-bucket/*"}],
}
PASS_ROLE = {
    "Version": "2012-10-17",
    "Statement": {"Effect": "Allow", "Action": "iam:PassRole", "Resource": DEPLOY, "Condition": {"StringEquals": {"iam:PassedToService": "ec2.amazonaws.com"}}},
}


def _named(table: dict[str, Any], parameter: str) -> Any:
    """A per-principal answer: ``table[<name>]`` (an answer or an exception), else an empty policy listing."""

    def answer(**kwargs: Any) -> Any:
        value = table.get(kwargs[parameter], {"PolicyNames": [], "IsTruncated": False})
        if isinstance(value, Exception):
            raise value
        return value(**kwargs) if callable(value) else value

    return answer


def _document(parameter: str, documents: dict[tuple[str, str], Any]) -> Any:
    def answer(**kwargs: Any) -> Any:
        value = documents[(kwargs[parameter], kwargs["PolicyName"])]
        if isinstance(value, Exception):
            raise value
        return {parameter: kwargs[parameter], "PolicyName": kwargs["PolicyName"], "PolicyDocument": value}

    return answer


def _iam(**over: Any) -> _Iam:
    """alice holds one inline policy and bob none; the deploy role holds one, sent URL-encoded as the raw API does; the
    admins group holds one and readers none."""
    canned: dict[str, Any] = {
        "list_users": {"Users": [{"UserName": "alice", "Arn": ALICE}, {"UserName": "bob", "Arn": BOB}], "IsTruncated": False},
        "list_roles": {"Roles": [{"RoleName": "deploy", "Arn": DEPLOY}], "IsTruncated": False},
        "list_groups": {"Groups": [{"GroupName": "admins", "Arn": ADMINS}, {"GroupName": "readers", "Arn": READERS}], "IsTruncated": False},
        "list_user_policies": _named({"alice": {"PolicyNames": ["s3-read"], "IsTruncated": False}}, "UserName"),
        "list_role_policies": _named({"deploy": {"PolicyNames": ["pass-role"], "IsTruncated": False}}, "RoleName"),
        "list_group_policies": _named({"admins": {"PolicyNames": ["s3-read"], "IsTruncated": False}}, "GroupName"),
        "get_user_policy": _document("UserName", {("alice", "s3-read"): S3_READ}),
        "get_role_policy": _document("RoleName", {("deploy", "pass-role"): quote(json.dumps(PASS_ROLE))}),
        "get_group_policy": _document("GroupName", {("admins", "s3-read"): S3_READ}),
    }
    canned.update(over)
    return _Iam(**canned)


def _surfaces(walk: ip.InlinePolicyWalk) -> dict[str, dict[str, Any]]:
    return {
        listing.principal_arn: surface_statement(
            listing.walk, relation=listing.relation, edge_type=listing.edge_type, subject="s", applied_batches=[]
        )
        for listing in walk.listings
    }


def _by_principal(walk: ip.InlinePolicyWalk) -> dict[tuple[str, str], dict[str, Any]]:
    return {(item["_principal_arn"], item["PolicyName"]): item for item in walk.items}


# --- the managed policy's document ---------------------------------------------------------------------------------


def _policy_iam(version: Any) -> _Iam:
    return _Iam(
        list_policies={
            "Policies": [{"PolicyName": "s3-read", "Arn": POLICY_ARN, "PolicyId": "ANPAFAKE0001", "DefaultVersionId": "v3"}],
            "IsTruncated": False,
        },
        get_account_summary={"SummaryMap": {"Policies": 1}},
        get_policy_version=version,
    )


@pytest.mark.spec("req-aws-core-iam-policy-documents-1")
class TestManagedPolicyDocument:
    def test_the_default_versions_document_lands_on_the_policy(self) -> None:
        iam = _policy_iam({"PolicyVersion": {"Document": S3_READ, "VersionId": "v3", "IsDefaultVersion": True}})
        (item,) = list(iam_customer_policies_listed(None, client_for=lambda service: iam))
        assert iam.called("get_policy_version") == [{"PolicyArn": POLICY_ARN, "VersionId": "v3"}]
        node = project_item(_entry(POLICY), item)
        assert node.fields["policy_document"] == S3_READ
        # Moved out of the slot, not kept twice; the slot keeps the version's other members.
        slot = item["_hydrate"]["default_version"]
        assert slot["status"] == "ok" and "Document" not in slot["data"]["PolicyVersion"]
        assert slot["data"]["PolicyVersion"]["VersionId"] == "v3"

    def test_a_url_encoded_document_is_decoded_to_json(self) -> None:
        iam = _policy_iam({"PolicyVersion": {"Document": quote(json.dumps(S3_READ)), "VersionId": "v3"}})
        (item,) = list(iam_customer_policies_listed(None, client_for=lambda service: iam))
        assert item["_policy_document"] == S3_READ

    @pytest.mark.parametrize(("code", "status"), [("AccessDenied", "denied"), ("ServiceFailure", "error")])
    def test_an_unread_document_is_null_and_its_slot_says_why(self, code: str, status: str) -> None:
        iam = _policy_iam(_error(code, "GetPolicyVersion"))
        (item,) = list(iam_customer_policies_listed(None, client_for=lambda service: iam))
        assert item["_policy_document"] is None
        assert item["_hydrate"]["default_version"]["status"] == status
        assert project_item(_entry(POLICY), item).fields["policy_document"] is None

    def test_no_default_version_makes_no_call_and_reads_as_unread(self) -> None:
        iam = _Iam(
            list_policies={"Policies": [{"PolicyName": "p", "Arn": POLICY_ARN}], "IsTruncated": False},
            get_account_summary={"SummaryMap": {"Policies": 1}},
        )
        (item,) = list(iam_customer_policies_listed(None, client_for=lambda service: iam))
        assert item["_policy_document"] is None and iam.called("get_policy_version") == []

    def test_the_payload_imports_under_the_create_schema(self) -> None:
        iam = _policy_iam({"PolicyVersion": {"Document": S3_READ, "VersionId": "v3"}})
        (item,) = list(iam_customer_policies_listed(None, client_for=lambda service: iam))
        schema = _create_verb_schema(_model(POLICY))
        payload = _prepare_null_payload(_payload(POLICY, item), schema)
        jsonschema.validate(payload, schema)
        assert payload["policy_document"] == S3_READ


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (S3_READ, S3_READ),
        (quote(json.dumps(S3_READ)), S3_READ),
        (json.dumps(S3_READ), S3_READ),
        # Already JSON: parsed as it is, never URL-decoded, so a percent sequence inside it survives.
        (json.dumps({"Resource": "arn:aws:s3:::bucket/home/%2F"}), {"Resource": "arn:aws:s3:::bucket/home/%2F"}),
        (quote(json.dumps({"Resource": "arn:aws:s3:::bucket/home/%2F"})), {"Resource": "arn:aws:s3:::bucket/home/%2F"}),
        ("", None),
        ("not json", None),
        (quote(json.dumps(["a list"])), None),
        (None, None),
    ],
)
@pytest.mark.spec("req-aws-core-iam-policy-documents-1")
def test_a_document_is_decoded_never_normalised(raw: Any, expected: Any) -> None:
    assert ip.decoded_document(raw) == expected


# --- the inline policy walk --------------------------------------------------------------------------------------------


@pytest.mark.spec("req-aws-core-iam-policy-documents-2", "req-aws-core-iam-policy-documents-3")
class TestInlineWalk:
    def test_every_principal_has_a_surface_and_an_empty_one_is_complete(self) -> None:
        walk = ip.walk_inline_policies(_iam())
        surfaces = _surfaces(walk)
        assert set(surfaces) == {ALICE, BOB, DEPLOY, ADMINS, READERS}
        for arn in (BOB, READERS):
            assert (surfaces[arn]["enumeration_complete"], surfaces[arn]["admitted"]) == (True, True)
        assert {listing.principal_arn: listing.relation for listing in walk.listings}[DEPLOY] == "iam_role.inline_policies"
        assert {listing.edge_type for listing in walk.listings} == {ip.EDGE_TYPE}

    def test_each_document_is_read_with_its_kinds_get_call(self) -> None:
        iam = _iam()
        items = _by_principal(ip.walk_inline_policies(iam))
        assert items[(ALICE, "s3-read")]["_policy_document"] == S3_READ
        assert items[(DEPLOY, "pass-role")]["_policy_document"] == PASS_ROLE, "a URL-encoded document is decoded"
        assert items[(ADMINS, "s3-read")]["_policy_document"] == S3_READ
        assert iam.called("get_role_policy") == [{"RoleName": "deploy", "PolicyName": "pass-role"}]
        assert iam.called("list_group_policies") == [{"GroupName": "admins"}, {"GroupName": "readers"}]
        for item in items.values():
            (slot,) = item["_hydrate"].values()
            assert ip.DOCUMENT_MEMBER not in slot["data"], "the document is moved out of the slot"

    def test_get_account_authorization_details_is_never_called(self) -> None:
        iam = _iam()
        ip.walk_inline_policies(iam)
        assert "get_account_authorization_details" not in {method for method, _ in iam.calls}

    def test_a_denied_listing_is_incomplete_and_contributes_nothing(self) -> None:
        iam = _iam(list_user_policies=_named({"alice": _error("AccessDenied", "ListUserPolicies")}, "UserName"))
        walk = ip.walk_inline_policies(iam)
        surface = _surfaces(walk)[ALICE]
        assert (surface["enumeration_complete"], surface["scope_authorized"], surface["admitted"]) == (False, False, False)
        assert not [item for item in walk.items if item["_principal_arn"] == ALICE]
        assert iam.called("get_user_policy") == []

    def test_a_short_listing_is_incomplete_and_contributes_nothing(self) -> None:
        short = {"PolicyNames": ["s3-read"], "IsTruncated": True, "Marker": "m"}
        walk = ip.walk_inline_policies(_iam(list_role_policies=_named({"deploy": short}, "RoleName")))
        surface = _surfaces(walk)[DEPLOY]
        assert (surface["enumeration_complete"], surface["admitted"]) == (False, False)
        assert (DEPLOY, "pass-role") not in _by_principal(walk)

    @pytest.mark.parametrize(("code", "status"), [("AccessDenied", "denied"), ("ServiceFailure", "error")])
    def test_an_unread_document_keeps_the_node_and_says_why(self, code: str, status: str) -> None:
        iam = _iam(get_user_policy=_error(code, "GetUserPolicy"))
        walk = ip.walk_inline_policies(iam)
        item = _by_principal(walk)[(ALICE, "s3-read")]
        assert item["_policy_document"] is None and item["_hydrate"]["user_policy"]["status"] == status
        assert _surfaces(walk)[ALICE]["admitted"] is True, "the listing named it, so it is carried"

    def test_a_policy_deleted_between_list_and_get_is_dropped_and_not_admitted(self) -> None:
        iam = _iam(get_user_policy=_error("NoSuchEntity", "GetUserPolicy"))
        walk = ip.walk_inline_policies(iam)
        assert (ALICE, "s3-read") not in _by_principal(walk)
        assert _surfaces(walk)[ALICE]["admitted"] is False

    def test_a_principal_listing_failing_raises_and_is_not_retried(self) -> None:
        iam = _iam(list_roles=_error("AccessDenied", "ListRoles"))
        session = MagicMock()
        with pytest.raises(Exception, match="AccessDenied"):
            ip.shared_walk(session, iam)
        with pytest.raises(Exception, match="AccessDenied"):
            ip.shared_walk(session, iam)
        assert len(iam.called("list_roles")) == 1
        assert ip.walk_of(session) is None

    @pytest.mark.parametrize("method", ["list_users", "list_roles", "list_groups"])
    def test_a_principal_listing_that_stops_short_fails_the_walk(self, method: str) -> None:
        """A principal the listing did not return would get no surface and no items, silently: the walk refuses."""
        short = dict(_iam()._canned[method])
        short["IsTruncated"] = True
        short["Marker"] = "m"
        with pytest.raises(SourceError, match="did not reach the end"):
            ip.walk_inline_policies(_iam(**{method: short}))

    def test_a_reader_that_did_not_finish_licenses_no_retirement(self) -> None:
        walk = ip.walk_inline_policies(_iam())
        assert walk.projected is False
        assert all(listing.walk.admitted is False for listing in walk.surface_listings())
        finished = ip.walk_inline_policies(_iam())
        finished.projected = True
        assert all(listing.walk.admitted is True for listing in finished.surface_listings())


@pytest.mark.spec("req-aws-core-iam-policy-documents-2")
class TestReaders:
    def test_each_item_projects_its_key_principal_and_document(self) -> None:
        session = MagicMock()
        items = _items(INLINE, _iam(), session=session)
        nodes = {project_item(_entry(INLINE), item).natural_key: project_item(_entry(INLINE), item) for item in items}
        node = nodes[f"aws:{ACCOUNT}:global:{DEPLOY}:pass-role"]
        assert {k: node.fields[k] for k in ("principal_arn", "policy_name", "principal_type", "principal_name")} == {
            "principal_arn": DEPLOY,
            "policy_name": "pass-role",
            "principal_type": "role",
            "principal_name": "deploy",
        }
        assert node.fields["policy_document"] == PASS_ROLE
        assert all(item[EDGE_READS] == {"_user_arn": COMPLETE, "_role_arn": COMPLETE, "_group_arn": COMPLETE} for item in items)
        assert ip.walk_of(session).projected is True

    def test_each_item_names_exactly_one_holder(self) -> None:
        for item in _items(INLINE, _iam()):
            holders = {key: item[key] for key in ("_user_arn", "_role_arn", "_group_arn") if item[key]}
            assert holders == {f"_{item['_principal_type']}_arn": item["_principal_arn"]}

    def test_the_payload_imports_under_the_create_schema(self) -> None:
        schema = _create_verb_schema(_model(INLINE))
        for item in _items(INLINE, _iam()):
            payload = _prepare_null_payload(_payload(INLINE, item), schema)
            jsonschema.validate(payload, schema)
            assert payload["tags"] == {}

    def test_the_declarations(self) -> None:
        entry = _entry(INLINE)
        assert (entry["service"], entry["scope"], entry["persist_configuration"]) == ("iam", "global", True)
        assert entry["tags"]["source"] == "none"
        assert _model(INLINE).NATURAL_KEY == ("principal_arn", "policy_name")
        assert entry["identity"]["cfn_type"] == "AWS::IAM::UserPolicy" and entry["identity"]["reason"]
        assert entry["derive"]["_key"] == "{partition}:{account}:global:{_principal_arn}:{PolicyName}"
        locations = {loc["path"]: loc["category"] for loc in entry["sensitivity"]["locations"]}
        assert locations["_policy_document"] == "access_policy"
        assert not {"_principal_name", "_principal_arn"} & set(locations)  # identifiers, not declared (ruling Q192c)
        assert {op["op"] for op in entry["hydrate"]} == {"GetUserPolicy", "GetRolePolicy", "GetGroupPolicy"}


@pytest.mark.spec("req-aws-core-iam-policy-documents-3", "req-aws-core-contained-type-triple-1")
class TestContainment:
    def test_each_principal_declares_the_containment_the_walk_records(self) -> None:
        for entity_type in (USER, ROLE, GROUP):
            assert ip.EDGE_TYPE in _model(entity_type).CONTAINMENT_EDGES
            assert ip.CONTAINMENT_SURFACES[entity_type] == (ip.EDGE_TYPE,)

    def test_the_edge_runs_from_the_three_principals_to_the_inline_policy(self) -> None:
        path = Path(__file__).resolve().parent.parent / "edges" / "HOLDS_INLINE_POLICY.edge.json"
        edge = json.loads(path.read_text())
        assert (sorted(edge["sources"]), edge["targets"]) == (sorted([USER, ROLE, GROUP]), [INLINE])

    def test_the_entry_emits_the_edge_inbound_from_each_kind(self) -> None:
        assert {(rule["value_path"], rule["target_type"], rule["direction"]) for rule in _entry(INLINE)["edges"]} == {
            ("_user_arn", USER, "inbound"),
            ("_role_arn", ROLE, "inbound"),
            ("_group_arn", GROUP, "inbound"),
        }
        assert {rule["edge_type"] for rule in _entry(INLINE)["edges"]} == {ip.EDGE_TYPE}

    def test_the_type_has_a_falsifier_registered(self) -> None:
        manifest = tomllib.loads((Path(__file__).resolve().parent.parent / "tap-plugin.toml").read_text())
        assert manifest["falsifiers"][INLINE].rsplit(".", 1)[-1] == "IamInlinePolicyFalsifier"


# --- group membership -------------------------------------------------------------------------------------------------


def _group_iam(get_group: Any) -> _Iam:
    return _Iam(
        list_groups={"Groups": [{"GroupName": "admins", "Arn": ADMINS}], "IsTruncated": False},
        get_account_summary={"SummaryMap": {"Groups": 1}},
        list_attached_group_policies={"AttachedPolicies": [], "IsTruncated": False},
        get_group=get_group,
    )


@pytest.mark.spec("req-aws-core-iam-policy-documents-4")
class TestGroupMembership:
    def test_members_are_read_with_get_group_and_only_their_arns_kept(self) -> None:
        answer = {
            "Group": {"GroupName": "admins", "Arn": ADMINS},
            "Users": [
                {"UserName": "bob", "Arn": BOB, "Path": "/eng/", "Tags": [{"Key": "email", "Value": "bob@example.com"}]},
                {"UserName": "alice", "Arn": ALICE, "Path": "/"},
            ],
            "IsTruncated": False,
        }
        iam = _group_iam(answer)
        (item,) = list(iam_groups_listed(None, client_for=lambda service: iam))
        assert iam.called("get_group") == [{"GroupName": "admins"}]
        assert item["_member_user_arns"] == sorted([ALICE, BOB])
        assert item["_member_read"]["status"] == COMPLETE
        assert item[EDGE_READS]["_member_user_arns"] == COMPLETE
        assert "bob@example.com" not in json.dumps(item, default=str), "only the members' ARNs are kept"

    def test_the_edge_runs_from_each_user_to_the_group(self) -> None:
        (rule,) = [r for r in _entry(GROUP)["edges"] if r["edge_type"] == "MEMBER_OF_IAM_GROUP__aws_core"]
        assert rule == {
            "value_path": "_member_user_arns",
            "target_type": USER,
            "key_kind": "arn",
            "edge_type": "MEMBER_OF_IAM_GROUP__aws_core",
            "direction": "inbound",
        }
        path = Path(__file__).resolve().parent.parent / "edges" / "MEMBER_OF_IAM_GROUP.edge.json"
        edge = json.loads(path.read_text())
        assert (edge["sources"], edge["targets"]) == ([USER], [GROUP])
        assert "MEMBER_OF_IAM_GROUP__aws_core" not in _model(USER).CONTAINMENT_EDGES, "a reference, not containment"

    def test_a_denied_read_is_failed_never_no_members(self) -> None:
        iam = _group_iam(_error("AccessDenied", "GetGroup"))
        (item,) = list(iam_groups_listed(None, client_for=lambda service: iam))
        assert item["_member_user_arns"] == []
        assert item["_member_read"]["status"] == FAILED and "AccessDenied" in item["_member_read"]["detail"]
        assert item[EDGE_READS]["_member_user_arns"] == FAILED

    def test_a_read_whose_last_page_says_more_is_partial(self) -> None:
        iam = _group_iam({"Group": {"GroupName": "admins"}, "Users": [{"Arn": ALICE}], "IsTruncated": True, "Marker": "m"})
        (item,) = list(iam_groups_listed(None, client_for=lambda service: iam))
        assert item["_member_user_arns"] == [ALICE]
        assert item[EDGE_READS]["_member_user_arns"] == PARTIAL

    def test_group_sensitivity_does_not_declare_the_member_arns(self) -> None:
        """Member ARNs are identifiers, not personal data (ruling Q192c), so the group declares no location."""
        sensitivity = _entry(GROUP)["sensitivity"]
        assert sensitivity["status"] == "reviewed_none_known"
        assert "locations" not in sensitivity


# --- the read policy ---------------------------------------------------------------------------------------------------


NEW_ACTIONS = {
    "iam:GetPolicyVersion",
    "iam:GetGroup",
    "iam:ListUserPolicies",
    "iam:GetUserPolicy",
    "iam:ListRolePolicies",
    "iam:GetRolePolicy",
    "iam:ListGroupPolicies",
    "iam:GetGroupPolicy",
}


@pytest.mark.spec("req-aws-core-iam-policy-documents-6")
class TestPolicy:
    def _allowed(self) -> set[str]:
        return {
            action
            for path in sorted(iam_policy.OUT_DIR.glob("collector-policy-*.json"))
            for statement in json.loads(path.read_text())["Statement"]
            if statement["Effect"] == "Allow"
            for action in statement["Action"]
        }

    def test_the_eight_reads_are_granted(self) -> None:
        assert NEW_ACTIONS <= self._allowed()

    def test_get_account_authorization_details_is_not_granted(self) -> None:
        assert "iam:GetAccountAuthorizationDetails" not in self._allowed()
        assert ("iam", "GetAccountAuthorizationDetails") not in iam_policy.inventory()

    def test_the_catalog_maps_each_new_operation_to_its_one_read_action(self) -> None:
        operations = json.loads(iam_policy.CATALOG.read_text())["operations"]
        mapped = {
            action
            for key in (
                "iam:get_policy_version", "iam:get_group", "iam:list_user_policies", "iam:get_user_policy",
                "iam:list_role_policies", "iam:get_role_policy", "iam:list_group_policies", "iam:get_group_policy",
            )  # fmt: skip
            for action in operations[key]["actions"]
        }
        assert mapped == NEW_ACTIONS


# --- the falsifier ---------------------------------------------------------------------------------------------------------


def _row(
    *,
    policy_name: str = "s3-read",
    principal_type: str = "user",
    principal_name: str = "alice",
    principal_arn: str = ALICE,
    account: str = ACCOUNT,
) -> Candidate:
    result = create_node(
        INLINE,
        {
            "name": policy_name,
            "policy_name": policy_name,
            "principal_arn": principal_arn,
            "principal_type": principal_type,
            "principal_name": principal_name,
        },
    )
    assert result.success, result.errors
    entity_id = uuid.UUID(str(result.entity_id))
    stamp_dimensions(get_node(entity_id), {"aws.account": account, "aws.region": "global"})
    return Candidate(
        entity_id=entity_id, entity_type=INLINE, reason="dropped_from_observation", surface=0, relation="fixture",
        subject=None, edge_type=None, parent=None, interval_first=None,
    )  # fmt: skip


_KINDS = [
    ("user", "alice", ALICE, "list_user_policies", "UserName"),
    ("role", "deploy", DEPLOY, "list_role_policies", "RoleName"),
    ("group", "admins", ADMINS, "list_group_policies", "GroupName"),
]


@pytest.mark.django_db
@pytest.mark.spec("req-aws-core-iam-policy-documents-5")
class TestFalsifier:
    @pytest.mark.parametrize("kind", _KINDS, ids=lambda k: k[0])
    def test_present_dropped_and_forbidden(self, kind: tuple[str, ...]) -> None:
        principal_type, name, arn, method, parameter = kind
        client = MagicMock()
        getattr(client, method).return_value = {"PolicyNames": ["s3-read"], "IsTruncated": False}
        row = _row(principal_type=principal_type, principal_name=name, principal_arn=arn)
        assert _judge(IamInlinePolicyFalsifier, client, row).verdict == PRESENT_AT_PROBE
        getattr(client, method).assert_called_once_with(**{parameter: name})
        getattr(client, method).return_value = {"PolicyNames": ["another"]}
        row = _row(policy_name="gone", principal_type=principal_type, principal_name=name, principal_arn=arn)
        assert _judge(IamInlinePolicyFalsifier, client, row).verdict == DROPPED_FROM_OBSERVATION
        getattr(client, method).side_effect = _error("AccessDenied", method)
        row = _row(policy_name="unknown", principal_type=principal_type, principal_name=name, principal_arn=arn)
        verdict = _judge(IamInlinePolicyFalsifier, client, row)
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "forbidden")

    def test_a_later_page_is_read_before_absence_is_said(self) -> None:
        client = MagicMock()
        client.list_user_policies.side_effect = [
            {"PolicyNames": ["another"], "IsTruncated": True, "Marker": "m1"},
            {"PolicyNames": ["s3-read"], "IsTruncated": False},
        ]
        assert _judge(IamInlinePolicyFalsifier, client, _row()).verdict == PRESENT_AT_PROBE
        assert client.list_user_policies.call_args_list[1].kwargs == {"UserName": "alice", "Marker": "m1"}

    def test_a_gone_principal_is_undetermined_not_absence(self) -> None:
        client = MagicMock()
        client.list_user_policies.side_effect = _error("NoSuchEntity", "ListUserPolicies")
        assert _judge(IamInlinePolicyFalsifier, client, _row()).verdict == UNDETERMINED

    def test_refusals_before_any_call(self) -> None:
        client = MagicMock()
        verdict = _judge(IamInlinePolicyFalsifier, client, _row(), account=OTHER_ACCOUNT)
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "scope_unknown")
        verdict = _judge(IamInlinePolicyFalsifier, client, _row(policy_name="a", principal_name="mallory"))
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "scope_unknown")
        other = f"arn:aws:iam::{OTHER_ACCOUNT}:user/alice"
        verdict = _judge(IamInlinePolicyFalsifier, client, _row(policy_name="b", principal_arn=other))
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "scope_unknown")
        verdict = _judge(IamInlinePolicyFalsifier, client, _row(policy_name="c", principal_type="instance"))
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "scope_unknown")
        # A type that is not the kind its own ARN names: a role named alice is not the user alice.
        verdict = _judge(IamInlinePolicyFalsifier, client, _row(policy_name="d", principal_type="role"))
        assert (verdict.verdict, verdict.reason) == (UNDETERMINED, "scope_unknown")
        client.list_role_policies.assert_not_called()
        client.list_user_policies.assert_not_called()

    def test_a_govcloud_principal_reaches_the_govcloud_endpoint(self) -> None:
        from tap_grid.falsifiers import FalsifyContext

        client = MagicMock()
        client.list_user_policies.return_value = {"PolicyNames": ["s3-read"]}
        session = _session(client)
        candidate = _row(principal_arn=f"arn:aws-us-gov:iam::{ACCOUNT}:user/alice")
        IamInlinePolicyFalsifier(session=session, account_id=ACCOUNT).batch_falsify(
            [candidate], FalsifyContext(batch_id=str(uuid.uuid4()), statement=None)
        )
        assert {call.kwargs.get("region_name") for call in session.client.call_args_list} == {"us-gov-west-1"}
