"""AWS credential / session / region resolution for the boto3 collector.

Spec: plugins/aws_core/specs/spec-aws-core-secrets.md
(req-aws-core-secret-aws-static / req-aws-core-secret-aws-assumed-role) and
plugins/aws_core/specs/spec-aws-core-collector-v0.md
(req-aws-collector-credentials / req-aws-collector-regions / req-aws-collector-run-configuration).

``aws_core`` owns the ``data`` shape of both AWS credential kinds and validates
them consumer-side; ``tap_cares`` owns only the secrets *mechanics*
(``req-tap-cares-secrets-consumer-kinds``). Two kinds are supported:

- ``aws_static_access_key`` — a session bound directly to static credentials
  (our own account).
- ``aws_assumed_role`` — cross-account: a *base* session (static credentials)
  calls STS ``AssumeRole`` with a **mandatory** External ID, and the returned
  short-lived credentials back the working session. This is how the collector
  reaches a running service in an AWS account we do not own.

**The envelope holds the credential and what a liveness check needs, nothing else**
(``req-tap-cares-runconfig-credential``, the destination rule). For AWS that is the
credential itself, its ``partition`` (required: the STS that can authenticate it, since a
GovCloud key is unknown to commercial STS and the reverse) and ``use_fips_endpoint`` (which
host the call goes to); for the assumed-role kind also the External ID, which is the
credential half of the confused-deputy guard and is never logged. Everything a run does
once authenticated is in the boto3 collector's run configuration (``run_settings``): the
regions, the role to assume, the expected account, the selection, the findings trims, the
compliance projections and credential-report generation. An envelope that still carries
one of those keys is refused by name (:data:`MOVED_TO_CONFIGURATION`), never read and never
ignored.

The collector never reads credential files directly — credentials resolve
through the ``tap_cares`` secrets subsystem, at the ``secret_ref`` the run's
configuration names.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import boto3
import botocore.session
from botocore.config import Config

from tap_cares.exceptions import SecretValidationError
from tap_cares.secrets import SecretRef, require_secret_kind, resolve_secret
from tap_cares.secrets.models import Secret

from . import model_loader
from .partition import (
    SUPPORTED_PARTITIONS,
    home_region,
    known_region,
    parse_arn,
    partition_of_region,
)
from .run_settings import SettingsError, run_data

AWS_SECRET_KIND = "aws_static_access_key"
AWS_ASSUMED_ROLE_KIND = "aws_assumed_role"

# What a liveness check needs to reach the right STS, shared by both kinds so the two schemas cannot drift.
#
# GovCloud (req-aws-collector-partition): ``partition`` is REQUIRED — a credential lives in exactly one partition, and
# only that partition's STS can say whether it authenticates; the run's regions must all be in it. ``use_fips_endpoint``
# is a tri-state (true / false / absent = defer to ``AWS_USE_FIPS_ENDPOINT`` and the shared AWS config, botocore's own
# resolution).
_ENDPOINT_PROPS: dict[str, Any] = {
    "partition": {"type": "string", "enum": list(SUPPORTED_PARTITIONS)},
    "use_fips_endpoint": {"type": "boolean"},
}

#: Keys the envelope carried before the run configuration existed. Each is a run setting now (``run_settings``), or is
#: gone (``role_session_name``: every AssumeRole names its run; ``retire_within_selection``: no setting until core
#: honours it). An envelope carrying one is refused, naming it: reading it would be a silent second source, and
#: ignoring it would run with a setting the operator believes is in force.
MOVED_TO_CONFIGURATION: tuple[str, ...] = (
    "region",
    "regions_allowed",
    "expected_account_id",
    "role_arn",
    "role_session_name",
    "duration_seconds",
    "include_types",
    "exclude_types",
    "accounts_allowed",
    "retire_within_selection",
    "findings_max_per_region",
    "findings_read_budget_seconds",
    "inspector_compliance_findings",
    "ssm_compliance_findings",
    "inspector_finding_types",
    "generate_credential_report",
)

# Each moved key is named in the schema as one no value satisfies, so the kind's own validation (``require_secret_kind``,
# core's at run start included) refuses it at that key's path rather than as an anonymous extra property.
_MOVED_PROPS: dict[str, Any] = {
    key: {"description": "A run setting: set it in the boto3 collector's run configuration, not the envelope.", "not": {}}
    for key in MOVED_TO_CONFIGURATION
}

# The static-credential fragment: reused verbatim as the `aws_assumed_role`
# kind's `data.base` (the identity that CALLS AssumeRole).
_STATIC_CREDS_PROPS: dict[str, Any] = {
    "access_key_id": {"type": "string", "minLength": 1},
    "secret_access_key": {"type": "string", "minLength": 1},
    "session_token": {"type": "string", "minLength": 1},
}

# aws_core owns this schema for the kind's `data` (req-aws-core-secret-aws-static-2).
# Strict: `data` is exactly the credential and its endpoint; operator metadata belongs in
# the secret's separate `metadata`, and run settings in the run configuration.
AWS_STATIC_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["access_key_id", "secret_access_key", "partition"],
    "properties": {
        **_STATIC_CREDS_PROPS,
        **_ENDPOINT_PROPS,
        **_MOVED_PROPS,
    },
}

# aws_core owns this schema for the cross-account kind's `data`
# (req-aws-core-secret-aws-assumed-role). `external_id` is REQUIRED — the target
# role's trust policy demands it, and we never call AssumeRole without the
# confused-deputy guard (req-aws-core-secret-aws-assumed-role-2). The role itself
# is the run configuration's `access.role_arn`.
AWS_ASSUMED_ROLE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["external_id", "base", "partition"],
    "properties": {
        "external_id": {"type": "string", "minLength": 1},
        "base": {
            "type": "object",
            "additionalProperties": False,
            "required": ["access_key_id", "secret_access_key"],
            "properties": dict(_STATIC_CREDS_PROPS),
        },
        **_ENDPOINT_PROPS,
        **_MOVED_PROPS,
    },
}

# Kind → consumer-owned `data` schema. The one place the collector enumerates
# which AWS credential kinds it accepts; the collector declares it to core as its
# SECRET_KINDS (req-tap-cares-runconfig-credential).
KIND_SCHEMAS: dict[str, dict[str, Any]] = {
    AWS_SECRET_KIND: AWS_STATIC_SCHEMA,
    AWS_ASSUMED_ROLE_KIND: AWS_ASSUMED_ROLE_SCHEMA,
}


class CredentialError(Exception):
    """The AWS secret, or the run configuration that names it, is unusable. The message names keys, never values."""


def resolve_aws_secret(ref: SecretRef) -> Secret:
    """Resolve and validate an AWS collector envelope (either supported kind).

    Dispatches on ``secret.kind``: ``aws_static_access_key`` or
    ``aws_assumed_role``. Each is validated against its ``aws_core``-owned
    schema. Raises ``SecretNotFoundError`` (missing) or ``SecretValidationError``
    (unsupported/wrong kind / bad ``data`` shape / a run setting still in the
    envelope) from the secrets subsystem.
    """
    secret = resolve_secret(ref)
    if secret.kind not in KIND_SCHEMAS:
        # Unsupported kind: let the harness raise the canonical redacted error.
        # (Only reachable when kind is neither of ours; this call always raises.)
        require_secret_kind(secret, AWS_SECRET_KIND, data_schema=AWS_STATIC_SCHEMA)
    moved = [key for key in MOVED_TO_CONFIGURATION if key in secret.data]
    if moved:
        # Said by name before the schema check, which would refuse the first of them only (keys, never values).
        raise SecretValidationError(
            f"Secret {secret.ref.qualified!r} (kind {secret.kind!r}) carries {', '.join(moved)}: "
            "run settings are no longer read from the envelope. Move them to the boto3 collector's run "
            "configuration and remove them from the envelope (req-aws-collector-run-configuration)."
        )
    require_secret_kind(secret, secret.kind, data_schema=KIND_SCHEMAS[secret.kind])
    return secret


#: The one envelope scope a configuration of this collector may name: its own plugin's. The collector declares no
#: SECRET_SCOPES, so core refuses any other at save and at run start (req-tap-cares-runconfig-credential-7); the
#: collector refuses it too, before anything is resolved, where it reads a configuration itself (self-test, falsifier).
ENVELOPE_SCOPE = "aws_core"


def secret_ref_of(qualified: str) -> SecretRef:
    """The ``SecretRef`` a run configuration's ``secret_ref`` (``scope:key``) names.

    Raises ``CredentialError`` when it names none, or names an envelope outside this plugin's scope: a run of this
    collector always reads an ``aws_core`` envelope."""
    scope, sep, key = (qualified or "").partition(":")
    if not sep or not scope or not key:
        raise CredentialError("the run configuration names no secret_ref (scope:key of an aws_core envelope)")
    if scope != ENVELOPE_SCOPE:
        raise CredentialError(
            f"the run configuration's secret_ref is in scope {scope!r}; it must name an aws_core envelope"
        )
    return SecretRef(scope=scope, key=key)


def resolve_run(settings: Mapping[str, Any], secret_ref: str) -> tuple[Secret, dict[str, Any]]:
    """The run's envelope and the data its helpers read: the envelope's data beside the configuration's settings.

    Raises ``SecretError`` subclasses for the envelope (missing, wrong kind, malformed, a moved key) and
    ``CredentialError`` for the configuration (no secret_ref, settings failing the schema, an access mode that does not
    name the envelope's kind). Nothing falls back from one source to the other (``run_settings.run_data``).
    """
    secret = resolve_aws_secret(secret_ref_of(secret_ref))
    try:
        return secret, run_data(secret.kind, secret.data, settings)
    except SettingsError as exc:
        raise CredentialError(str(exc)) from exc


def is_assumed_role(data: Mapping[str, Any]) -> bool:
    """True when the run's ``data`` describes a cross-account assume.

    Presence of ``role_arn`` is the discriminator: it comes only from a configuration whose
    ``access.mode`` is ``assume_role``, which ``run_settings.run_data`` accepts only on an
    ``aws_assumed_role`` envelope, and the envelope schemas refuse the key outright.
    """
    return "role_arn" in data


def base_creds(data: Mapping[str, Any]) -> dict[str, Any]:
    """``data['base']`` (the ``aws_assumed_role`` kind's calling identity), with the secret's
    top-level ``use_fips_endpoint`` merged in.

    ``data['base']``'s own schema (``_STATIC_CREDS_PROPS``) carries no ``use_fips_endpoint`` of
    its own — FIPS is a property of the *secret*, declared once, not duplicated per credential
    set. Every ``build_session(data["base"])`` call site should go through this instead of
    reading ``data["base"]`` directly, so the base session — used only to call AssumeRole, but
    still a real client-bearing ``boto3.session.Session`` — is pinned the same way the working
    session ``assume_role_session`` returns already is, rather than defaulting to whatever
    ambient environment/shared-config FIPS setting happens to be in effect.
    """
    return {**data["base"], "use_fips_endpoint": data.get("use_fips_endpoint")}


def resolve_regions(data: Mapping[str, Any]) -> list[str]:
    """The regions the run reads: the configuration's ``regions``, which its schema requires and keeps non-empty.

    Raises ``CredentialError`` if there are none, which only data that skipped the schema can reach.
    """
    regions = data.get("regions")
    if regions:
        return list(regions)
    raise CredentialError("the run configuration names no region: set regions (a non-empty list)")


def liveness_region(data: Mapping[str, Any]) -> str:
    """The region a liveness check calls STS in: the envelope's partition's home region.

    The envelope alone decides it (``req-tap-cares-runconfig-credential``, the destination rule): a credential is
    checked as alive by the STS of the partition it lives in, whatever regions a run will read.
    """
    return home_region(str(data["partition"]))


def resolve_partition(data: Mapping[str, Any], regions: list[str]) -> str:
    """The single AWS partition this run is scoped to (req-aws-collector-partition).

    The envelope's ``partition`` names it, and the configuration's regions must all be in it
    (``us-gov-*`` -> ``aws-us-gov``; otherwise commercial). Fails visibly — never quietly
    picks one — when:

    - a region is not recognised as belonging to ANY partition, by botocore's own bundled
      endpoint data or this collector's own table (:func:`partition.known_region`) — a typo of
      a GovCloud/China/iso region name (``us-gvo-west-1``) matches none of the specific
      patterns and must never be silently classified as commercial (see
      ``known_region``'s docstring for exactly what this does and does not catch);
    - the regions span partitions (one credential cannot reach both);
    - the envelope's ``partition`` disagrees with the regions;
    - the partition is not one this collector supports (``aws-cn`` and the isolated
      partitions are recognised but untested; see ``SUPPORTED_PARTITIONS``);
    - on an ``assume_role`` configuration, ``role_arn`` names a different partition than the
      envelope (a commercial role ARN cannot be assumed against GovCloud STS, and vice versa),
      or its account disagrees with ``expected_account_id`` (a role always lands in the
      account its own ARN names, so that mismatch is knowable before any AWS call).
    """
    unrecognised = [region for region in regions if not known_region(region)]
    if unrecognised:
        raise CredentialError(
            f"AWS region(s) {unrecognised} are not recognised by botocore or this collector's "
            "own partition table — check for a typo in the run configuration's regions"
        )
    partitions = {partition_of_region(region) for region in regions}
    if len(partitions) > 1:
        raise CredentialError(
            f"AWS region scope spans partitions {sorted(partitions)}: one credential cannot reach "
            "more than one partition. Use one configuration and envelope per partition."
        )
    partition = partitions.pop()
    declared = data.get("partition")
    if declared != partition:
        raise CredentialError(
            f"the envelope's partition is {declared!r} but the regions {regions} belong to partition {partition!r}"
        )
    if partition not in SUPPORTED_PARTITIONS:
        raise CredentialError(
            f"AWS partition {partition!r} is not supported (supported: {', '.join(SUPPORTED_PARTITIONS)})"
        )
    role_arn = data.get("role_arn")
    if role_arn:
        parsed = parse_arn(role_arn)
        if parsed is None or parsed.service != "iam" or not parsed.resource.startswith("role/"):
            raise CredentialError(f"access.role_arn is not an IAM role ARN: {role_arn!r}")
        if parsed.partition != partition:
            raise CredentialError(
                f"access.role_arn is in partition {parsed.partition!r} but the envelope is in {partition!r}: "
                "AssumeRole cannot cross partitions"
            )
        expected = data.get("expected_account_id")
        if expected and parsed.account != expected:
            raise CredentialError(
                f"access.role_arn is in account {parsed.account} but expected_account_id is {expected}"
            )
    return partition


def fips_requested(data: Mapping[str, Any]) -> bool:
    """Whether FIPS endpoints will be used for this secret's run: the secret's explicit
    ``use_fips_endpoint`` if set, else botocore's own effective resolution of
    ``use_fips_endpoint`` — the ``AWS_USE_FIPS_ENDPOINT`` environment variable, then the shared
    AWS config file (``~/.aws/config`` / ``AWS_CONFIG_FILE``), in botocore's own precedence
    order.

    This is what ``_botocore_session`` and every client it builds actually resolve to when the
    secret sets nothing — it is used for the ``self_test`` ``AWS_PARTITION`` check and the
    ``IDENTITY_RESOLVED`` log line precisely so those match a real client's own posture: reading
    only the secret and the environment variable would report FIPS "off" for a deployment that
    enables it only through ``~/.aws/config``, even though every client built here would still
    use FIPS endpoints. A throwaway ``botocore.session.Session()`` read-only queries the same
    resolution chain botocore always consults; nothing here constructs a client or makes a
    network call.
    """
    explicit = data.get("use_fips_endpoint")
    if explicit is not None:
        return bool(explicit)
    return bool(botocore.session.Session().get_config_variable("use_fips_endpoint"))


#: Connection timeout of every collection client, seconds. Reaching an AWS regional endpoint takes well
#: under a second; ten times that is generous, and it bounds what an endpoint that does not answer
#: (Inspector classic in GovCloud) costs per attempt. botocore's default of 60 s made one such service
#: cost ~312 s of a run (five attempts), measured in the 2026-11-01 GovCloud wave-0 run.
CONNECT_TIMEOUT_SECONDS = 5
#: Read timeout, seconds: the longest a call may wait for the response once connected. botocore's own
#: default, kept explicit so it is not an accident; the slowest legitimate listing page seen returns
#: in a few seconds.
READ_TIMEOUT_SECONDS = 60
#: Retry posture of every collection client. ``adaptive`` is ``standard`` plus client-side rate
#: limiting that slows the caller when the service throttles, which absorbs the burst a fan-out makes
#: (Athena ``ListCapacityReservations`` and SageMaker ``ListDevices`` exhausted botocore's default five
#: attempts in the wave-0 run). Eight attempts is deliberately finite: a connection error is retried
#: too, so an unreachable endpoint costs at most ~8 x ``CONNECT_TIMEOUT_SECONDS`` plus backoff (about a
#: minute) instead of five minutes, and the collector learns the endpoint is unreachable once per
#: (service, region) rather than once per entry. botocore offers no separate budget for connection
#: errors; this is the smallest finite one that still leaves room to absorb throttling.
# ``total_max_attempts`` counts the first request; ``max_attempts`` counts only the retries after it (nine requests).
RETRIES: dict[str, Any] = {"mode": "adaptive", "total_max_attempts": 8}


def client_config(**overrides: Any) -> Config:
    """The one ``Config`` every collection client is built with: timeouts and retry posture above.

    ``overrides`` replace a keyword (``Config`` is built from the merged mapping); none of the callers
    in this package passes one today, the parameter exists so a caller that must differ says so by name.
    """
    options: dict[str, Any] = {
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "read_timeout": READ_TIMEOUT_SECONDS,
        "retries": dict(RETRIES),
    }
    options.update(overrides)
    return Config(**options)


def _botocore_session(use_fips_endpoint: bool | None) -> botocore.session.Session:
    """A botocore session with FIPS pinned when the secret says so.

    Pinning it on the SESSION (not per-client ``Config``) is what makes it reach every client
    made from it — the manifest engine's, the custom fns', the RGTA sweep's and the
    falsifiers' — without each call site threading a Config. ``None`` leaves botocore's own
    resolution (``AWS_USE_FIPS_ENDPOINT`` / shared config) untouched.
    """
    session = botocore.session.Session()
    if use_fips_endpoint is not None:
        session.set_config_variable("use_fips_endpoint", use_fips_endpoint)
    # The same single Config as a default of the session, so a client a custom fn builds directly
    # (``session.client("s3")``) has the timeouts and retry posture too. A client built with an
    # explicit ``config=`` merges over it.
    session.set_default_client_config(client_config())
    # Inside a run, every session shares the run's one model loader (req-aws-collector-phased-batches-6).
    return model_loader.attach(session)


def build_session(creds: Mapping[str, Any]) -> boto3.session.Session:
    """A boto3 Session bound to a static credential set.

    ``creds`` is the ``aws_static_access_key`` kind's ``data`` (our own account) or, for the
    ``aws_assumed_role`` kind's calling identity, the result of :func:`base_creds` — never
    ``data['base']`` directly, which carries no ``use_fips_endpoint`` of its own. Both carry
    ``access_key_id`` / ``secret_access_key`` / optional ``session_token`` /
    ``use_fips_endpoint``.
    """
    return boto3.session.Session(
        aws_access_key_id=creds["access_key_id"],
        aws_secret_access_key=creds["secret_access_key"],
        aws_session_token=creds.get("session_token"),
        botocore_session=_botocore_session(creds.get("use_fips_endpoint")),
    )


def assume_role_session(
    base: boto3.session.Session,
    data: Mapping[str, Any],
    region: str,
    *,
    role_session_name: str,
    timeout_seconds: int | None = None,
) -> boto3.session.Session:
    """Assume ``data['role_arn']`` (the configuration's ``access.role_arn``) from ``base``; return a session on the
    returned short-lived credentials (cross-account collection).

    The External ID (``data['external_id']``) is always sent — the target role's
    trust policy requires it (req-aws-core-secret-aws-assumed-role-2). The
    returned session carries only STS-issued temporary credentials; nothing is
    persisted. ``RoleSessionName`` is the caller's, naming the run that assumes
    (req-aws-core-secret-aws-assumed-role-5); there is no default.
    """
    retries = {"max_attempts": 1}
    fips = data.get("use_fips_endpoint")
    fips_kwargs: dict[str, Any] = {} if fips is None else {"use_fips_endpoint": bool(fips)}
    config = (
        Config(
            connect_timeout=timeout_seconds,
            read_timeout=timeout_seconds,
            retries=retries,
            **fips_kwargs,
        )
        if timeout_seconds is not None
        else Config(retries=retries, **fips_kwargs)
    )
    sts = base.client("sts", region_name=region, config=config)
    kwargs: dict[str, Any] = {
        "RoleArn": data["role_arn"],
        "RoleSessionName": role_session_name,
        "ExternalId": data["external_id"],
    }
    duration = data.get("duration_seconds")
    if duration:
        kwargs["DurationSeconds"] = duration
    creds = sts.assume_role(**kwargs)["Credentials"]
    return boto3.session.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
        botocore_session=_botocore_session(fips),
    )


def account_mismatch_error(data: Mapping[str, Any], account_id: str) -> str | None:
    """Assert-on-land: a message if the resolved account ≠ expected, else None.

    ``data['expected_account_id']`` is the operator's declaration of the target
    account. Kind-agnostic by design: on ``aws_assumed_role`` a mismatch means the
    assumed role landed somewhere unexpected (req-aws-core-secret-aws-assumed-role-4);
    on ``aws_static_access_key`` it means the keys belong to a different account than
    the operator declared (req-aws-core-secret-aws-static-5). Account ids are
    non-secret identifiers and are safe to surface in the message.
    """
    expected = data.get("expected_account_id")
    if expected and account_id != expected:
        return f"resolved AWS account {account_id} does not match the expected " f"account {expected}"
    return None


def client_factory(session: boto3.session.Session, region: str) -> Callable[[str], Any]:
    """A ``client_for(service)`` bound to ``region`` (for ``iter_source``)."""

    def client_for(service: str) -> Any:
        return session.client(service, region_name=region, config=client_config())

    return client_for


def caller_account_id(session: boto3.session.Session, region: str, *, timeout_seconds: int) -> str:
    """The AWS account id via STS ``GetCallerIdentity``.

    A cheap read-only reachability probe requiring no resource permissions
    (also the self-test live check). Bounded by ``timeout_seconds``.
    """
    sts = session.client(
        "sts",
        region_name=region,
        config=Config(
            connect_timeout=timeout_seconds,
            read_timeout=timeout_seconds,
            retries={"max_attempts": 1},
        ),
    )
    return str(sts.get_caller_identity()["Account"])
