"""The generated collector policy (``req-aws-collector-iam-policy-1``)."""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import botocore.session

from tap_plugin.aws_core.collectors.boto3_collector import iam_policy as iam
from tap_plugin.aws_core.collectors.boto3_collector.manifest import manifest_entries

LIMIT = 6144


def _handoff_files() -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(iam.OUT_DIR.glob("collector-policy-*.json"))}


def test_the_committed_documents_are_what_the_generator_writes() -> None:
    assert _handoff_files() == iam.render(), "run iam_policy --write and commit the result"


def test_every_document_fits_an_iam_managed_policy() -> None:
    for name, text in _handoff_files().items():
        assert len(re.sub(r"\s", "", text)) <= LIMIT, name


def test_the_documents_are_read_only_and_deny_secrets() -> None:
    first = json.loads(_handoff_files()["collector-policy-01.json"])
    deny = [s for s in first["Statement"] if s["Effect"] == "Deny"]
    assert len(deny) == 1 and "secretsmanager:GetSecretValue" in deny[0]["Action"]
    allowed = {a for t in _handoff_files().values() for s in json.loads(t)["Statement"] if s["Effect"] == "Allow" for a in s["Action"]}
    writes = [a for a in allowed if re.match(r"^[\w-]+:(Create|Delete|Put|Update|Start|Stop|Terminate|Attach|Detach|Modify)", a)]
    assert not writes
    assert not allowed & set(deny[0]["Action"])


def test_every_manifest_operation_is_granted() -> None:
    allowed = {a for t in _handoff_files().values() for s in json.loads(t)["Statement"] if s["Effect"] == "Allow" for a in s["Action"]}
    ov, cat = iam.overrides(), iam.catalog()
    missing = [
        (e["service"], e["enrich"]["op"])
        for e in manifest_entries()
        if e.get("enrich") and not set(iam.iam_actions(e["service"], e["enrich"]["op"], ov, cat)) <= allowed
    ]
    assert not missing
    for service, operation in iam.inventory():
        assert set(iam.iam_actions(service, operation, ov, cat)) <= allowed, (service, operation)


def test_readers_declared_as_data_are_in_the_inventory() -> None:
    """A reader declared as ``_reader(..., service=..., list_method=..., parent=...)`` builds its client from a
    variable, so the per-function scan cannot see it. Its list call, and its parent's, must still be granted
    (aws-core-tap#256: the SES readers lost their grants when the Pinpoint Email entries that shared them went)."""
    inventory = iam.inventory()
    for pair in [
        ("sesv2", "ListConfigurationSets"),
        ("sesv2", "ListEmailIdentities"),
        ("redshift", "DescribeClusterParameterGroups"),
        ("appconfig", "ListDeploymentStrategies"),
        # a child reader asks its parent's list call once per parent
        ("appconfig", "ListEnvironments"),
        ("appconfig", "ListApplications"),
    ]:
        assert pair in inventory, pair


def test_cloudwatch_is_granted_under_its_iam_namespace() -> None:
    """botocore signs CloudWatch as ``monitoring``; IAM knows no such namespace, so an action under it grants nothing."""
    allowed = {a for t in _handoff_files().values() for s in json.loads(t)["Statement"] if s["Effect"] == "Allow" for a in s["Action"]}
    assert not [a for a in allowed if a.startswith("monitoring:")]
    assert "cloudwatch:DescribeInsightRules" in allowed


def test_the_account_public_access_block_read_is_granted_its_account_action() -> None:
    """S3 Control's ``GetPublicAccessBlock`` reads the account-level block and needs ``s3:GetAccountPublicAccessBlock``;
    the bucket-level action S3's same-named operation needs does not authorise it (PR 366 review)."""
    assert ("s3control", "GetPublicAccessBlock") in iam.inventory()
    assert iam.iam_actions("s3control", "GetPublicAccessBlock", iam.overrides(), iam.catalog()) == ["s3:GetAccountPublicAccessBlock"]
    allowed = {a for t in _handoff_files().values() for s in json.loads(t)["Statement"] if s["Effect"] == "Allow" for a in s["Action"]}
    assert "s3:GetAccountPublicAccessBlock" in allowed


# --- the reads the Python makes, as if no managed policy covered them (aws-core-tap#360) ------------------------------

_CONTINUATION = {"Marker", "NextMarker", "NextToken", "nextToken", "ContinuationToken", "NextContinuationToken"}


def _from_shape(shape: Any, name: str = "", depth: int = 0) -> Any:
    """A value of botocore output ``shape`` with one element in every list, so a reader walks into each item and makes
    the per-item calls that follow a listing. No continuation marker and ``IsTruncated`` false: one page, read to its
    end. An ARN-named member gets an IAM user ARN, so readers that parse it can."""
    if depth > 6:
        return None
    if shape.type_name == "structure":
        return {
            member: value
            for member, member_shape in shape.members.items()
            if member not in _CONTINUATION
            for value in [_from_shape(member_shape, member, depth + 1)]
            if value is not None
        }
    if shape.type_name == "list":
        item = _from_shape(shape.member, name, depth + 1)
        return [] if item is None else [item]
    if shape.type_name == "map":
        return {}
    if shape.type_name == "boolean":
        return False
    if shape.type_name in {"integer", "long", "float", "double"}:
        return 1
    if shape.type_name == "timestamp":
        return datetime(2026, 1, 1, tzinfo=UTC)
    if shape.type_name == "blob":
        return b""
    if "arn" in name.lower():
        return "arn:aws:iam::111122223333:user/reader"
    return "reader"


class _RecordingClient:
    """A client for one service that records every operation a reader calls and answers it from botocore's output
    shape. It never paginates, so each call is one recorded operation."""

    def __init__(self, service: str, calls: set[tuple[str, str]]) -> None:
        self._service, self._calls = service, calls
        self._model = botocore.session.get_session().get_service_model(service)
        self.meta = SimpleNamespace(region_name="us-east-1", partition="aws", service_model=self._model)

    def can_paginate(self, method: str) -> bool:
        return False

    def __getattr__(self, method: str) -> Any:
        operations = iam.operations_of(self._service)
        if method not in operations:
            raise AttributeError(method)
        operation = operations[method]

        def call(**_: Any) -> Any:
            self._calls.add((self._service, operation))
            output = self._model.operation_model(operation).output_shape
            return {} if output is None else _from_shape(output)

        return call


def _iam_reader_functions() -> list[str]:
    """Every function in ``customfns.py`` that builds the IAM client through ``_iam_client`` (read from the source, so
    a new IAM reader is covered without editing this test)."""
    tree = ast.parse((iam.HERE / "customfns.py").read_text())
    return sorted(
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and not node.name.startswith("_")
        and any(isinstance(n, ast.Call) and iam._call_name(n) == "_iam_client" for n in ast.walk(node))
    )


def test_every_iam_read_the_customfns_readers_make_is_granted() -> None:
    """Run each IAM reader in ``customfns.py`` against recording clients and require every operation it calls to be in
    the generated policy's inventory. The handoff templates attach ``SecurityAudit``, which would hide a gap here; the
    generated documents must stand on their own (aws-core-tap#360)."""
    from tap_plugin.aws_core.collectors.boto3_collector import customfns

    calls: set[tuple[str, str]] = set()
    clients: dict[str, _RecordingClient] = {}

    def client_for(service: str) -> _RecordingClient:
        return clients.setdefault(service, _RecordingClient(service, calls))

    readers = _iam_reader_functions()
    assert len(readers) >= 10, readers
    for name in readers:
        # No exception is caught: every reader completes against the synthetic answers, so a reader that starts
        # raising fails here rather than hiding the calls it no longer makes.
        for _ in getattr(customfns, name)(None, client_for=client_for):
            pass
    iam_calls = {op for service, op in calls if service == "iam"}
    # Not vacuous: the listings #360 named are among the calls made.
    assert {"ListRoles", "ListPolicies", "ListOpenIDConnectProviders", "GetSAMLProvider", "ListVirtualMFADevices"} <= iam_calls
    skip = set(iam.overrides()["no_permission_needed"]) | set(iam.overrides().get("gated", {}))
    granted = iam.inventory()
    missing = sorted(p for p in calls if p not in granted and f"{p[0]}:{p[1]}" not in skip)
    assert not missing, missing


def test_the_iam_client_helpers_name_their_service() -> None:
    """``_run_client(session, client_for, "iam")`` and ``_iam_client(session, client_for)`` are client-building calls
    the per-function scan reads; neither attributes a bare ``list_users`` to another service (aws-core-tap#360)."""
    inventory = iam.inventory()
    assert ("iam", "ListOpenIDConnectProviders") in inventory
    assert ("organizations", "DescribeAccount") in inventory
    assert ("cognito-idp", "ListUsers") not in inventory  # the user pool's users are not collected


def _declaring_modules() -> set[str]:
    """The reader modules whose source assigns ``PAGINATED_OPERATIONS`` or ``SINGLE_OPERATIONS`` at top level, read
    from the files so no module is imported by a computed name."""
    from pathlib import Path

    from tap_plugin.aws_core.collectors import boto3_collector

    names = {"PAGINATED_OPERATIONS", "SINGLE_OPERATIONS"}
    found = set()
    for path in Path(boto3_collector.__file__).parent.glob("*.py"):
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            if any(isinstance(t, ast.Name) and t.id in names for t in targets):
                found.add(path.stem)
    return found


def test_every_declared_operation_is_granted() -> None:
    """Every ``(service, operation)`` a reader module declares in ``PAGINATED_OPERATIONS`` / ``SINGLE_OPERATIONS`` is
    in the inventory: the landing-zone and findings readers go through a shared page loop the per-function scan
    cannot see (aws-core-tap#360). The modules are imported statically; a new declaring module fails the first
    assertion until it is added here."""
    from tap_plugin.aws_core.collectors.boto3_collector import (
        findings,
        iam_credentials,
        iam_inline_policies,
        inspector,
        landing_zone,
        organizations,
    )

    modules = (findings, iam_credentials, iam_inline_policies, inspector, landing_zone, organizations)
    assert {m.__name__.rsplit(".", 1)[1] for m in modules} == _declaring_modules()
    granted = iam.inventory() | iam.gated_inventory()
    skip = set(iam.overrides()["no_permission_needed"])
    missing = []
    for module in modules:
        for attr in ("PAGINATED_OPERATIONS", "SINGLE_OPERATIONS"):
            for element in getattr(module, attr, ()) or ():
                service, method = ("organizations", element) if isinstance(element, str) else element
                operation = iam.operations_of(service)[method]
                if (service, operation) not in granted and f"{service}:{operation}" not in skip:
                    missing.append((module.__name__, service, operation))
    assert not missing, missing
