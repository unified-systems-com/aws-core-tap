"""Run-configuration test seam: one envelope plus one configuration's settings (req-aws-collector-run-configuration).

Most collector tests describe an account the way an envelope used to, one ``Secret`` whose ``data`` held the credential
and the run settings together. ``install`` splits it: the credential, its partition and the FIPS choice go behind a fake
``credentials.resolve_secret`` at ``aws_core:boto_collector``, and the settings into the configuration ``fake_config``
builds. A setting the old data leaves out is written explicitly with the value the test means by leaving it out (no
assertion, no narrowing, no limit, projections and generation off), because the settings schema requires each one; an
envelope without a ``partition`` gets the one its regions are in, because the envelope schema requires it.

A test that needs the new shapes directly uses ``settings`` and ``envelope_secret``.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred
from tap_plugin.aws_core.collectors.boto3_collector.partition import partition_of_region
from tap_plugin.aws_core.collectors.boto3_collector.run_settings import ACCESS_ASSUME_ROLE, ACCESS_DIRECT

from tap_cares.collectors.config import CollectorConfig
from tap_cares.secrets.models import Secret, SecretRef

ENVELOPE_REF = "aws_core:boto_collector"
REF = SecretRef(scope="aws_core", key="boto_collector")

#: The keys an envelope keeps (credentials.KIND_SCHEMAS).
ENVELOPE_KEYS = ("access_key_id", "secret_access_key", "session_token", "external_id", "base", "partition", "use_fips_endpoint")

#: What each setting is when a test leaves it out: no assertion, no narrowing, no limit, off.
_UNSET: dict[str, Any] = {
    "expected_account_id": None,
    "include_types": None,
    "exclude_types": None,
    "accounts_allowed": None,
    "findings_max_per_region": None,
    "findings_read_budget_seconds": None,
    "inspector_finding_types": None,
    "inspector_compliance_findings": False,
    "ssm_compliance_findings": False,
    "generate_credential_report": False,
}

_current: dict[str, Any] = {"settings": {}, "secret_ref": ENVELOPE_REF, "legacy": None}


def settings(regions: list[str] | None = None, **overrides: Any) -> dict[str, Any]:
    """A whole settings document: ``regions`` (default ``["us-east-1"]``), direct access, everything else unset."""
    return {"regions": list(regions or ["us-east-1"]), "access": {"mode": ACCESS_DIRECT}, **_UNSET, **overrides}


def split(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(envelope data, settings) from one dict in the old envelope shape."""
    regions = list(data.get("regions_allowed") or ([data["region"]] if data.get("region") else []))
    envelope = {key: data[key] for key in ENVELOPE_KEYS if key in data}
    if "partition" not in envelope and regions:
        envelope["partition"] = partition_of_region(regions[0])
    access: dict[str, Any] = {"mode": ACCESS_DIRECT}
    if "role_arn" in data:
        access = {"mode": ACCESS_ASSUME_ROLE, "role_arn": data["role_arn"], "duration_seconds": data.get("duration_seconds")}
    out = {"regions": regions, "access": access}
    out.update({key: data.get(key, unset) for key, unset in _UNSET.items()})
    return envelope, out


def envelope_secret(kind: str, data: dict[str, Any], ref: SecretRef = REF) -> Secret:
    """A resolved envelope of ``kind`` holding ``data`` as given."""
    return Secret(ref=ref, kind=kind, description="test", data=data, metadata={}, source_path=Path("/dev/null"))


def install(monkeypatch: pytest.MonkeyPatch, secret: Secret, **setting_overrides: Any) -> CollectorConfig:
    """Serve ``secret``'s credential at ``aws_core:boto_collector`` and make the next ``fake_config`` carry its settings.

    ``secret`` is in the old shape (credential and settings together in ``data``); ``setting_overrides`` replace
    settings after the split. Returns the configuration a run of it receives."""
    envelope, split_settings = split(dict(secret.data))
    split_settings.update(setting_overrides)
    served = replace(secret, data=envelope)

    def resolve(ref: Any) -> Secret:
        if f"{ref.scope}:{ref.key}" != ENVELOPE_REF:
            raise LookupError("not loaded")
        return served

    monkeypatch.setattr(cred, "resolve_secret", resolve)
    monkeypatch.setitem(_current, "settings", split_settings)
    monkeypatch.setitem(_current, "secret_ref", ENVELOPE_REF)
    monkeypatch.setitem(_current, "legacy", secret)
    return fake_config()


def installed() -> Secret:
    """The old-shape secret the last ``install`` was given, to derive a variant from."""
    legacy = _current["legacy"]
    assert legacy is not None, "install() a secret first"
    return legacy


def fake_config(
    *,
    collector_entity_id: uuid.UUID | None = None,
    collection_job_entity_id: uuid.UUID | None = None,
    settings: dict[str, Any] | None = None,
    secret_ref: str | None = None,
) -> CollectorConfig:
    """The CollectorConfig a run of the installed configuration receives (core's ``fake_config`` shape)."""
    return CollectorConfig(
        collector_entity_id=collector_entity_id or uuid.uuid7(),
        collection_job_entity_id=collection_job_entity_id or uuid.uuid7(),
        run_configuration_entity_id=uuid.uuid7(),
        run_configuration_history_id=1,
        run_configuration_version=1,
        settings=dict(_current["settings"]) if settings is None else settings,
        secret_ref=_current["secret_ref"] if secret_ref is None else secret_ref,
    )
