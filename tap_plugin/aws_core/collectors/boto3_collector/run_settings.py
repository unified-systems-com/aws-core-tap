"""The boto3 collector's run configuration: what a run reads, from where, and how (req-aws-collector-run-configuration).

Spec: specs/spec-aws-core-collector-v0.md (req-aws-collector-run-configuration) and core's
tap_cares/specs/spec-tap-cares-run-configuration.md (req-tap-cares-runconfig-schema, -credential).

The credential envelope the configuration's ``secret_ref`` names holds the credential and what a liveness check needs to
reach AWS without the grid: the partition (which STS answers for the credential) and the FIPS endpoint choice
(credentials.py). Everything else that tells a run what to do once it is authenticated is a setting here: the regions,
the role to assume and for how long, the account the operator expects, the selection, the findings trims and the two
compliance projections, and whether the run may generate a credential report.

Every setting is required, so no choice is inferred from absence (explicit over silent defaults). A setting that can be
switched off or left open says so with an explicit value: ``null`` for "no assertion", "no narrowing" or "no limit",
``false`` for a projection or a generation that is off. The bounds below are AWS's own (a role session's duration, a
region name's shape) or the ones the envelope keys carried before they moved (a list is never empty, a limit is at
least 1); none is a cap of this plugin's choosing.

The keys keep the names they had in the envelope, so an operator moving an envelope to a configuration renames
nothing but ``region`` / ``regions_allowed`` (now the one list ``regions``) and the three role keys (now under
``access``). ``retire_within_selection`` has no setting until core honours it (unified-systems-com/tap#1156), and a
role's session name is not a setting: every AssumeRole names the run that made it (req-aws-core-secret-aws-assumed-role-5).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import jsonschema

from .partition import PARTITION_RE, REGION_NAME_PATTERN
from .selection import ACCOUNT_REFERENCE_PATTERN, TYPE_PATTERN

#: The schema's ``$id``: core stamps it on every configuration validated against it (req-tap-cares-runconfig-validation-2).
SCHEMA_ID = "https://unified-systems-com.github.io/aws-core-tap/schemas/boto3_run_configuration.schema.json"
#: Raised whenever the shape changes, with a migration step for each raise (req-tap-cares-runconfig-schema-migration).
SCHEMA_VERSION = 1

#: ``access.mode`` for a run on the envelope's own credential (the ``aws_static_access_key`` kind).
ACCESS_DIRECT = "direct"
#: ``access.mode`` for a run that assumes a role from the envelope's base credential (the ``aws_assumed_role`` kind).
ACCESS_ASSUME_ROLE = "assume_role"

#: The kind of envelope each access mode runs on: a mode and a kind that disagree refuse the run.
KIND_OF_ACCESS = {ACCESS_DIRECT: "aws_static_access_key", ACCESS_ASSUME_ROLE: "aws_assumed_role"}


def _nullable_patterns(description: str, pattern: str) -> dict[str, Any]:
    return {
        "description": description,
        "type": ["array", "null"],
        "minItems": 1,
        "uniqueItems": True,
        "items": {"type": "string", "pattern": pattern},
    }


def _nullable_positive(description: str) -> dict[str, Any]:
    return {"description": description, "type": ["integer", "null"], "minimum": 1}


CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": SCHEMA_ID,
    "title": "AWS Core boto3 collector run configuration (settings)",
    "description": (
        "What one run of aws_core:boto3 reads (req-aws-collector-run-configuration). The configuration's secret_ref "
        "names an aws_core envelope of kind aws_static_access_key or aws_assumed_role, which holds the credential, its "
        "partition and the FIPS endpoint choice. Every setting is required: null means no assertion, no narrowing or "
        "no limit, and false means off."
    ),
    "type": "object",
    "additionalProperties": False,
    "required": [
        "regions",
        "access",
        "expected_account_id",
        "include_types",
        "exclude_types",
        "accounts_allowed",
        "findings_max_per_region",
        "findings_read_budget_seconds",
        "inspector_finding_types",
        "inspector_compliance_findings",
        "ssm_compliance_findings",
        "generate_credential_report",
    ],
    "properties": {
        "regions": {
            "description": (
                "The regions a run reads, every one in the envelope's partition (req-aws-collector-regions). Include "
                "the partition's global-service home region (us-east-1, us-gov-west-1) or global-resource tags are "
                "missed, which the run warns about."
            ),
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {"type": "string", "pattern": REGION_NAME_PATTERN},
        },
        "access": {
            "description": (
                "How the run reaches the account: on the envelope's own credential (direct, an aws_static_access_key "
                "envelope), or by assuming a role from the envelope's base credential (assume_role, an "
                "aws_assumed_role envelope, which also holds the External ID). A mode and an envelope kind that "
                "disagree refuse the run."
            ),
            "type": "object",
            "oneOf": [
                {
                    "title": "The envelope's own credential",
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["mode"],
                    "properties": {"mode": {"description": "Read with the envelope's credential.", "const": ACCESS_DIRECT}},
                },
                {
                    "title": "Assume a role",
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["mode", "role_arn", "duration_seconds"],
                    "properties": {
                        "mode": {"description": "Assume role_arn from the envelope's base credential.", "const": ACCESS_ASSUME_ROLE},
                        "role_arn": {
                            "description": (
                                "The IAM role to assume, in the envelope's partition. Its account is the account the run "
                                "reads, and must agree with expected_account_id when that is set."
                            ),
                            "type": "string",
                            "pattern": rf"^arn:{PARTITION_RE}:iam::[0-9]{{12}}:role/.+$",
                        },
                        "duration_seconds": {
                            "description": (
                                "STS AssumeRole DurationSeconds, within AWS's own bounds (900 to 43200 seconds, and no "
                                "longer than the role's maximum session duration). null sends none, and AWS applies its "
                                "default of one hour."
                            ),
                            "type": ["integer", "null"],
                            "minimum": 900,
                            "maximum": 43200,
                        },
                    },
                },
            ],
        },
        "expected_account_id": {
            "description": (
                "The 12-digit account the operator expects the credential to reach. When set, a run whose credential "
                "resolves to another account fails before reading anything (assert-on-land). null makes no assertion."
            ),
            "type": ["string", "null"],
            "pattern": "^[0-9]{12}$",
        },
        "include_types": _nullable_patterns(
            "Read only the manifest entries matching one of these <service>:<entity> patterns (req-aws-collector-selection). "
            "null reads every entry. A narrowed run states no completeness and retires nothing.",
            TYPE_PATTERN,
        ),
        "exclude_types": _nullable_patterns(
            "Leave out the manifest entries matching one of these patterns; exclusion wins over inclusion. null excludes "
            "nothing.",
            TYPE_PATTERN,
        ),
        "accounts_allowed": _nullable_patterns(
            "The accounts (12-digit ids or ARNs naming one) the run may read; a credential that reaches another account "
            "stops the run. null allows the account the credential reaches.",
            ACCOUNT_REFERENCE_PATTERN,
        ),
        "findings_max_per_region": _nullable_positive(
            "The most findings one service writes per region per run (req-aws-core-secret-findings-settings). null is no "
            "limit."
        ),
        "findings_read_budget_seconds": _nullable_positive(
            "Each findings read stops at its next page once it has run this long, in seconds. null is no budget."
        ),
        "inspector_finding_types": {
            "description": "The Inspector finding types a run reads. null reads every type.",
            "type": ["array", "null"],
            "minItems": 1,
            "uniqueItems": True,
            "items": {"type": "string", "enum": ["PACKAGE_VULNERABILITY", "CODE_VULNERABILITY", "NETWORK_REACHABILITY"]},
        },
        "inspector_compliance_findings": {
            "description": (
                "Write compliance_core findings from the stored Inspector rows (req-aws-landing-zone-inspector-compliance). "
                "Needs compliance_core installed."
            ),
            "type": "boolean",
        },
        "ssm_compliance_findings": {
            "description": (
                "Write compliance_core findings and vulnerability links from the stored SSM patch state "
                "(req-aws-core-ssm-compliance). Needs compliance_core installed."
            ),
            "type": "boolean",
        },
        "generate_credential_report": {
            "description": (
                "Call iam:GenerateCredentialReport before reading the report (req-aws-core-secret-credential-report): the "
                "one call aws_core makes that changes state in the account. false reads an existing report only."
            ),
            "type": "boolean",
        },
    },
}


class SettingsError(ValueError):
    """Settings that fail the schema, or that disagree with the envelope they run on. The message names fields, never
    a credential value."""


def validate_settings(settings: Mapping[str, Any]) -> None:
    """Raise :class:`SettingsError` naming each failing field when ``settings`` fail :data:`CONFIG_SCHEMA`.

    Core validates a configuration at every save and at run start; the collector checks again where it reads one
    outside a run (the self-test, a falsifier) and so that a test driving ``run`` directly meets the same rule."""
    validator = jsonschema.Draft202012Validator(CONFIG_SCHEMA)
    errors = sorted(validator.iter_errors(dict(settings)), key=lambda e: list(e.absolute_path))
    if errors:
        fields = [".".join(str(p) for p in e.absolute_path) or "(settings)" for e in errors]
        raise SettingsError(f"the run configuration's settings fail the schema at {', '.join(dict.fromkeys(fields))}")


def run_data(kind: str, envelope: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
    """The envelope's data and the configuration's settings side by side, as the run's helpers read them.

    The access mode must name the envelope's kind (``direct`` on ``aws_static_access_key``, ``assume_role`` on
    ``aws_assumed_role``): anything else is refused, never resolved by precedence. ``access`` is flattened so the role
    keys sit where the helpers read them (``role_arn``, ``duration_seconds``). The two schemas share no key, which is
    checked here too, so one source never shadows the other.
    """
    validate_settings(settings)
    access = dict(settings["access"])
    mode = access.pop("mode")
    wanted = KIND_OF_ACCESS[mode]
    if kind != wanted:
        raise SettingsError(
            f"access.mode is {mode!r}, which runs on an envelope of kind {wanted!r}, but the configuration's secret_ref "
            f"names one of kind {kind!r}"
        )
    flat = {key: value for key, value in settings.items() if key != "access"}
    flat.update(access)
    shared = sorted(set(flat) & set(envelope))
    if shared:  # unreachable while the schemas hold; a guard against one drifting into the other
        raise SettingsError(f"the envelope and the settings both carry {shared}")
    return {**dict(envelope), **flat}
