"""Unit tests for the boto3 collector credential resolution.

Covers the two credential kinds and the cross-account assume-role path:
kind dispatch + consumer-side schema validation
(req-aws-core-secret-aws-static / req-aws-core-secret-aws-assumed-role) and the
session/assert helpers. Pure unit tests — no DB, no live AWS; STS is faked at
the boto3-session boundary.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred

from tap_cares.exceptions import SecretValidationError
from tap_cares.secrets import SecretRef
from tap_cares.secrets.models import Secret

from .runconfig_support import REF, ENVELOPE_REF, settings


def _secret(kind: str, data: dict[str, Any]) -> Secret:
    return Secret(
        ref=SecretRef(scope="aws_core", key="boto_collector"),
        kind=kind,
        description="test",
        data=data,
        metadata={},
        source_path=Path("/dev/null"),
    )


_BASE = {"access_key_id": "AKIA", "secret_access_key": "shh"}
_ROLE = "arn:aws:iam::123456789012:role/TapAwsCoreCollectorReadOnly"
_VALID_ASSUMED = {"external_id": "shared-external-id", "base": _BASE, "partition": "aws"}
_VALID_STATIC = {**_BASE, "partition": "aws"}
_ASSUME = {"mode": "assume_role", "role_arn": _ROLE, "duration_seconds": None}


def _serve(monkeypatch, kind: str, data: dict[str, Any]) -> None:
    monkeypatch.setattr(cred, "resolve_secret", lambda _ref: _secret(kind, data))


# --- kind dispatch + schema validation ------------------------------------


def test_resolve_accepts_assumed_role_kind(monkeypatch):
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, dict(_VALID_ASSUMED))
    secret, data = cred.resolve_run(settings(access=_ASSUME), ENVELOPE_REF)
    assert secret.kind == cred.AWS_ASSUMED_ROLE_KIND
    assert cred.is_assumed_role(data)


def test_resolve_still_accepts_static_kind(monkeypatch):
    _serve(monkeypatch, cred.AWS_SECRET_KIND, dict(_VALID_STATIC))
    secret, data = cred.resolve_run(settings(), ENVELOPE_REF)
    assert secret.kind == cred.AWS_SECRET_KIND
    assert not cred.is_assumed_role(data)


def test_resolve_rejects_assumed_role_missing_external_id(monkeypatch):
    # req-aws-core-secret-aws-assumed-role-2: external_id is mandatory.
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, {"base": _BASE, "partition": "aws"})
    with pytest.raises(SecretValidationError):
        cred.resolve_aws_secret(REF)


def test_resolve_rejects_assumed_role_missing_base(monkeypatch):
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, {"external_id": "x" * 8, "partition": "aws"})
    with pytest.raises(SecretValidationError):
        cred.resolve_aws_secret(REF)


def test_resolve_rejects_unsupported_kind(monkeypatch):
    _serve(monkeypatch, "aws_wat", dict(_VALID_STATIC))
    with pytest.raises(SecretValidationError):
        cred.resolve_aws_secret(REF)


def test_static_kind_rejects_role_arn(monkeypatch):
    # The role is the configuration's (access.role_arn): an envelope carrying role_arn is refused, by name.
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_VALID_STATIC, "role_arn": "arn:aws:iam::123456789012:role/R"})
    with pytest.raises(SecretValidationError, match="role_arn"):
        cred.resolve_aws_secret(REF)


def test_static_kind_rejects_an_unknown_key(monkeypatch):
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_VALID_STATIC, "colour": "blue"})
    with pytest.raises(SecretValidationError):
        cred.resolve_aws_secret(REF)


def test_expected_account_id_is_a_setting_on_both_kinds(monkeypatch):
    # req-aws-core-secret-aws-static-5 / req-aws-core-secret-aws-assumed-role-4: assert-on-land is available to both
    # kinds, as the configuration's expected_account_id.
    for kind, envelope, access in (
        (cred.AWS_SECRET_KIND, _VALID_STATIC, {"mode": "direct"}),
        (cred.AWS_ASSUMED_ROLE_KIND, _VALID_ASSUMED, _ASSUME),
    ):
        _serve(monkeypatch, kind, dict(envelope))
        _secret_, data = cred.resolve_run(settings(access=access, expected_account_id="123456789012"), ENVELOPE_REF)
        assert data["expected_account_id"] == "123456789012"


def test_a_malformed_expected_account_id_is_refused(monkeypatch):
    # The 12-digit pattern: a typo'd or truncated account id must fail at resolution, not silently never match.
    _serve(monkeypatch, cred.AWS_SECRET_KIND, dict(_VALID_STATIC))
    with pytest.raises(cred.CredentialError, match="expected_account_id"):
        cred.resolve_run(settings(expected_account_id="12345"), ENVELOPE_REF)


def test_the_endpoint_shape_is_shared_by_both_kinds():
    # One fragment feeds both schemas; this fails if they are ever hand-edited apart.
    for key in ("partition", "use_fips_endpoint"):
        assert cred.AWS_STATIC_SCHEMA["properties"][key] == cred.AWS_ASSUMED_ROLE_SCHEMA["properties"][key]
    assert "partition" in cred.AWS_STATIC_SCHEMA["required"] and "partition" in cred.AWS_ASSUMED_ROLE_SCHEMA["required"]


def test_is_assumed_role_discriminates():
    assert cred.is_assumed_role({"role_arn": "arn"})
    assert not cred.is_assumed_role({"access_key_id": "a"})


# --- assume_role_session ---------------------------------------------------


class _FakeSTS:
    def __init__(self) -> None:
        self.captured: dict[str, Any] | None = None

    def assume_role(self, **kwargs: Any) -> dict[str, Any]:
        self.captured = kwargs
        return {
            "Credentials": {
                "AccessKeyId": "ASIATMP",
                "SecretAccessKey": "tmp-secret",
                "SessionToken": "tmp-token",
            }
        }


class _FakeBase:
    """Stands in for the base boto3 Session; records how the STS client is built."""

    def __init__(self, sts: _FakeSTS) -> None:
        self._sts = sts
        self.client_calls: list[tuple[str, dict[str, Any]]] = []

    def client(self, service: str, **kwargs: Any) -> _FakeSTS:
        self.client_calls.append((service, kwargs))
        return self._sts


def test_assume_role_session_sends_external_id_and_binds_temp_creds():
    sts = _FakeSTS()
    base = _FakeBase(sts)
    data = {**_VALID_ASSUMED, "role_arn": _ROLE, "duration_seconds": 1800}

    session = cred.assume_role_session(base, data, "us-east-1", role_session_name="run-xyz", timeout_seconds=5)

    assert sts.captured is not None
    assert sts.captured["RoleArn"] == data["role_arn"]
    assert sts.captured["ExternalId"] == "shared-external-id"  # always sent
    assert sts.captured["RoleSessionName"] == "run-xyz"  # the caller's, naming its run
    assert sts.captured["DurationSeconds"] == 1800
    # STS client built in the requested region.
    assert base.client_calls[0][0] == "sts"
    assert base.client_calls[0][1]["region_name"] == "us-east-1"
    # Returned session carries only the short-lived credentials.
    creds = session.get_credentials()
    assert creds.access_key == "ASIATMP"
    assert creds.token == "tmp-token"


def test_assume_role_session_omits_a_null_duration():
    sts = _FakeSTS()
    base = _FakeBase(sts)

    cred.assume_role_session(base, {**_VALID_ASSUMED, "role_arn": _ROLE, "duration_seconds": None}, "us-west-2", role_session_name="run-1")

    assert sts.captured is not None
    assert sts.captured["RoleSessionName"] == "run-1"
    assert "DurationSeconds" not in sts.captured  # null sends none: AWS applies its default


def test_assume_role_session_has_no_default_session_name():
    with pytest.raises(TypeError):
        cred.assume_role_session(_FakeBase(_FakeSTS()), {**_VALID_ASSUMED, "role_arn": _ROLE}, "us-east-1")  # type: ignore[call-arg]


# --- assert-on-land --------------------------------------------------------


def test_account_mismatch_error():
    # req-aws-core-secret-aws-assumed-role-4
    assert cred.account_mismatch_error({"expected_account_id": "123456789012"}, "123456789012") is None
    assert cred.account_mismatch_error({}, "123456789012") is None  # no expectation → no error
    msg = cred.account_mismatch_error({"expected_account_id": "123456789012"}, "999999999999")
    assert msg is not None
    assert "999999999999" in msg and "123456789012" in msg


# --- collection selection settings (req-aws-core-secret-selection) ---------------------------------------


@pytest.mark.spec("req-aws-core-secret-selection-1")
def test_settings_without_narrowing_validate(monkeypatch):
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, dict(_VALID_ASSUMED))
    _secret_, data = cred.resolve_run(settings(access=_ASSUME), ENVELOPE_REF)
    assert data["include_types"] is None and data["accounts_allowed"] is None


@pytest.mark.spec("req-aws-core-secret-selection-3")
@pytest.mark.parametrize("kind", [cred.AWS_SECRET_KIND, cred.AWS_ASSUMED_ROLE_KIND])
def test_both_kinds_run_with_valid_selection_settings(monkeypatch, kind):
    assumed = kind == cred.AWS_ASSUMED_ROLE_KIND
    _serve(monkeypatch, kind, dict(_VALID_ASSUMED if assumed else _VALID_STATIC))
    narrowed = settings(
        access=_ASSUME if assumed else {"mode": "direct"},
        include_types=["ec2:*", "*:*_policy"],
        exclude_types=["ec2:vpc"],
        accounts_allowed=["123456789012"],
    )
    assert cred.resolve_run(narrowed, ENVELOPE_REF)[1]["include_types"] == ["ec2:*", "*:*_policy"]


@pytest.mark.spec("req-aws-core-secret-selection-3")
@pytest.mark.parametrize(
    "bad",
    [
        {"include_types": []},
        {"exclude_types": ["ec2"]},
        {"include_types": ["EC2:vpc"]},
        {"include_types": ["ec2:v[a-z]c"]},
        {"accounts_allowed": []},
        {"accounts_allowed": ["12345"]},
    ],
)
def test_a_selection_outside_the_grammar_is_refused(monkeypatch, bad):
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, dict(_VALID_ASSUMED))
    with pytest.raises(cred.CredentialError):
        cred.resolve_run(settings(access=_ASSUME, **bad), ENVELOPE_REF)


@pytest.mark.spec("req-aws-core-secret-selection-5")
def test_expected_account_id_outside_accounts_allowed_is_refused():
    from tap_plugin.aws_core.collectors.boto3_collector.selection import SelectionError, parse_selection

    with pytest.raises(SelectionError, match="expected_account_id"):
        parse_selection(settings(expected_account_id="210987654321", accounts_allowed=["123456789012"]))


@pytest.mark.spec("req-aws-core-secret-selection-7")
@pytest.mark.spec("req-aws-collector-selection-13")
def test_retire_within_selection_is_not_a_setting(monkeypatch):
    # Refused until core honours it (tap#1156): the settings schema has no such key, and an envelope carrying it is
    # refused by name.
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, dict(_VALID_ASSUMED))
    with pytest.raises(cred.CredentialError):
        cred.resolve_run({**settings(access=_ASSUME), "retire_within_selection": False}, ENVELOPE_REF)
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, {**_VALID_ASSUMED, "retire_within_selection": True})
    with pytest.raises(SecretValidationError, match="retire_within_selection"):
        cred.resolve_aws_secret(REF)
