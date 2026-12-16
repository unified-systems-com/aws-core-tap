"""The AWS Core boto3 collector — one CollectorBase for all of AWS.

Spec: plugins/aws_core/specs/spec-aws-core-collector-v0.md
(req-aws-collector-runtime).

Exactly one ``CollectorBase`` subclass drives every AWS resource type via the
manifest engine — no per-service classes (``req-aws-collector-runtime-7``).
The pipeline composes the pure engine collaborators:

    resolve credentials → load+validate manifest → for each entry, per region,
    drive source → project fields → emit nodes → emit edges → assemble one
    GRIFT batch → submit_grift → one-line summary.

Trust posture: this reads our own account with our own read-only credentials.
That input is trusted; the KSI-style paranoid denylist / mass-deletion layer
is deliberately not replicated (``req-aws-collector-runtime-6``).

Resilience: a per-(entry, region) failure — a missing permission, a region
where the service is absent, an unregistered ``custom_fn`` (e.g. Route 53
before its fan-out increment lands) — is classified, recorded as a structured
``warn``, and skipped; the run continues and never corrupts already-collected
data (``req-aws-collector-regions-2/-4``). Only an unrecoverable condition
(bad/missing secret, no region scope, unreachable STS) records a structured
error and raises, so core closes the run ``failed`` and keeps its report
(``req-aws-collector-runtime-3``, ``req-tap-cares-run-report-3``).

Reporting: the collector reports only through the run context core hands
``run(self, ctx)`` (``req-tap-cares-run-report``). The context is bound to
``self._ctx`` for the run, beside this collector's other run-scoped state, so the
helpers report without threading it through every signature; core reads only the
context, never the instance. The run declares one scope, ``account:<id>``, once
the credential's account is resolved, and ends it ``complete`` when the
collection batch has imported. A per-entry skip stays a warning and a not-complete
completeness surface, not a ``partial`` scope (see the cutover PR for why).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from botocore.exceptions import BotoCoreError, ClientError, EndpointConnectionError

from tap_cares.collectors import (
    CollectorBase,
    CollectorDocRef,
    CollectorReadinessStatus,
    CollectorSelfTestResult,
    check_fail,
    check_pass,
)
from tap_cares.collectors.config import CollectorConfig
from tap_cares.exceptions import (
    SecretError,
    SecretNotFoundError,
    SecretValidationError,
)
from tap_cares.run_report import Scope

from . import compliance, iam_credentials, iam_inline_policies, model_loader, ssm_compliance, ssm_patch
from .authority import (
    COMPLETE,
    anchor_reads,
    claims_for,
    importer_accepts_edge_cases,
    merge_claims,
    shared_scopes,
)
from .batch import (
    UNREAD,
    Unread,
    address_batch,
    assemble_batch,
    entry_redact_paths,
    envelope_ref,
    node_anchor,
    node_envelope,
    resolve_subject,
    withhold_retired_undeclared_edges,
)
from .containment import (
    Listing,
    containment_envelopes,
    footprint_envelopes,
    footprint_ref,
    owner_of,
    resource_owner,
    surface_of,
)
from .credentials import (
    KIND_SCHEMAS,
    CredentialError,
    account_mismatch_error,
    assume_role_session,
    base_creds,
    build_session,
    caller_account_id,
    client_config,
    client_factory,
    fips_requested,
    is_assumed_role,
    liveness_region,
    resolve_partition,
    resolve_regions,
    resolve_run,
    secret_ref_of,
)
from .customfns import build_custom_fn_registry
from .ec2_hosts import INSTANCE_TYPE as EC2_INSTANCE_TYPE
from .ec2_hosts import host_writes
from .ecs import CONTAINER_TYPE as ECS_CONTAINER_TYPE
from .ecs import image_writes, revision_label, walks_of, withhold_undescribed_task_definitions
from .edges import EdgeError, account_ref, emit_containment, emit_edges
from .elb_topology import walks_of as listener_walks_of
from .elb_topology import withhold_unreplaced_lb_routes
from .endpoint_probe import EndpointProbe, request_host
from .envelope import jsonable
from .findings import READ_THROUGH, FindingsLimits, read_through_of
from .hydrate import hydrate_item
from .identity import IdentityError, node_ref
from .landing_zone import LandingZoneRead, collect_landing_zone
from .ledger import CallLedger
from .listing import ListingWalk, surface_statement
from .manifest import load_manifest, manifest_entries
from .organizations import OrganizationTree, collect_organization, organizations_client
from .outcomes import (
    NOT_CONFIGURED,
    NOT_READABLE,
    NOT_TAGGABLE,
    THROTTLED,
    UNSUPPORTED_IN_PARTITION,
    Outcome,
    classify,
    classify_tag_read,
)
from .partition import PARTITION_AWS, entry_unavailable_reason
from .paths import eval_path
from .progress import Progress
from .projection import ProjectionError, project_item
from .regions import (
    STATUS_DISABLED,
    RegionFacts,
    global_service_region,
    partition_of,
    read_region_facts,
)
from .rgta import rgta_resource_type_filters, sweep_tags
from .route53_records import walk_of as route53_walk_of
from .route53_records import withhold_unreplaced_zone_routes
from .run_settings import CONFIG_SCHEMA as SETTINGS_SCHEMA
from .run_settings import SCHEMA_VERSION as SETTINGS_SCHEMA_VERSION
from .selection import (
    SelectionError,
    apply_type_selection,
    parse_selection,
)
from .selection import (
    echo as selection_echo,
)
from .source import SourceError, UndescribedError, iter_source
from .tags import normalize_tags, rgta_join_arn
from .transforms import build_transform_registry

_SOURCE = "tap_plugin.aws_core.collectors.boto3_collector.collector"

# record_* call-site tokens (minted by scripts/log-site-id; held unique by
# the repo-wide site-uniqueness test).

if TYPE_CHECKING:
    from tap_cares.run_context import CollectionContext

_SITE_RUN_STARTED = "ad94"
_SITE_IDENTITY = "2897"
_SITE_ENTRY_SKIPPED = "6946"
_SITE_EDGE_DROPPED = "9072"
_SITE_GRIFT_SUBMITTED = "18fc"
_SITE_RUN_COMPLETED = "2de7"
_SITE_ABORT_SECRET = "2d64"
_SITE_ABORT_CONFIGURATION = "3064"
_SITE_ABORT_REGIONS = "b528"
_SITE_ABORT_IDENTITY = "0623"
_SITE_ABORT_ACCOUNT_MISMATCH = "005c"
_SITE_HYDRATE_GAP = "bfd4"
# The hydrate-slot statuses that are a gap: a read that should have answered and did not. `absent`, `not_taggable` and
# `not_readable` are answers (or permanent, expected refusals) and raise none.
HYDRATE_GAP_STATUSES = ("denied", "error")
_SITE_CALL_LEDGER = "bdf3"
_SITE_RGTA_SKIPPED = "f74e"
_SITE_REGION_INVARIANT = "b349"
_SITE_ABORT_PARTITION = "7a1d"
_SITE_SERVICE_UNAVAILABLE = "c58e"
_SITE_REGION_STATUS_UNREADABLE = "3a71"
_SITE_REGION_DISABLED = "c5e2"
_SITE_MIXED_PARTITIONS = "91b8"
_SITE_DUPLICATE_IDENTITY = "e40d"
_SITE_REGION_SKIPPED = "7f2a"
_SITE_ORG_NOTICE = "c81a"
_SITE_ORG_DUPLICATE_ACCOUNT = "e6b2"
_SITE_ORG_READ_FAILED = "a4f0"
_SITE_LZ_NOTICE = "7e19"
_SITE_LZ_READ_FAILED = "b3c6"
_SITE_ECS_IMAGE_NOTICE = "e5c9"
_SITE_ECS_TASK_DEFINITION_GAP = "7d4e"
_SITE_EDGE_AUTHORITY = "f237"
_SITE_ABORT_IDENTITY_INCOMPLETE = "93cd"
_SITE_ADDRESSING = "7f5b"
_SITE_ENTRY_NOT_CONFIGURED = "d4e8"
_SITE_ENTRY_THROTTLED = "a9c3"
_SITE_SELECTION_APPLIED = "5e1c"
_SITE_GAP_LEARNED = "b81d"
_SITE_LIST_STALE = "e07a"
_SITE_PROBE_SUMMARY = "8c2f"
_SITE_EDGES_NOT_SELECTED = "c47e"
_SITE_ABORT_SELECTION = "d2a9"
_SITE_ABORT_ACCOUNT_NOT_SELECTED = "6b84"
# The Inspector compliance projection (req-aws-landing-zone-inspector-compliance).
_SITE_COMPLIANCE_FAILED = "f728"
_SITE_COMPLIANCE_NOTICE = "9116"
_SITE_COMPLIANCE_SUBMITTED = "054f"
# The credential report generation option (req-aws-core-secret-credential-report).
_SITE_CREDENTIAL_REPORT_GENERATION = "3c71"
# The SSM patch-state projection (req-aws-core-ssm-compliance).
_SITE_SSM_COMPLIANCE_FAILED = "4abb"
_SITE_SSM_COMPLIANCE_NOTICE = "e362"
_SITE_SSM_COMPLIANCE_SUBMITTED = "1775"
# The host each EC2 instance is (req-aws-collector-ec2-host).
_SITE_EC2_HOST_NOTICE = "6721"
_SITE_EC2_HOST_WRITES_FAILED = "d6fa"

#: How many non-complete claims the run log names one by one; the counts always cover all of them.
_AUTHORITY_DETAIL_CAP = 200

_DOCS = (
    CollectorDocRef(
        plugin="aws_core",
        doc="collector",
        section="self-test",
        label="AWS Core collector self-test",
    ),
)


def enrich_item(block: dict[str, Any], item: Any, *, service: str, client_for: Any) -> dict[str, Any]:
    """The detail call of one listed resource (``req-aws-collector-enrich-1``): the slot that goes under
    ``_hydrate.detail``, with the status of any hydrate slot. Parameters are read off the listed item.

    The slot is attached to ``configuration`` after projection, which is where the rest of it is made
    JSON-safe, so it is normalised here: a raw ``datetime`` in a detail response rejects the whole batch
    (aws-core-tap#213).
    """
    call_kwargs: dict[str, Any] = {}
    for name, spec in block["params"].items():
        call_kwargs[name] = spec["literal"] if "literal" in spec else eval_path(item, spec["from"])
    env = hydrate_item(client_for(service), {}, [{"key": "detail", "op": block["op"], "why": block["why"]}], call_kwargs=call_kwargs)
    return jsonable(env["_hydrate"]["detail"])


def resolve_node_tags(
    entry: dict[str, Any],
    item: Any,
    *,
    rgta_map: dict[str, dict[str, str]],
    client_for: Any,
    rgta_unread: bool = False,
) -> tuple[dict[str, str] | Unread, dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve one node's canonical tags (``req-aws-collector-tags``).

    Returns ``(tags, hydrate_slot, hydrate_mapping)``. ``tags`` is :data:`UNREAD` when the read did
    not answer (the node envelope then omits ``tags`` and the stored ones stay); ``{}`` is only ever
    a successful read of an untagged resource.

    - ``rgta`` source — join by ARN against the per-run RGTA map;
      ``{}`` if untagged (correct, not a gap). ``rgta_unread`` (the sweep of the item's region
      failed, so an absent ARN proves nothing) gives UNREAD. No raw slot (RGTA's
      ``list_kv``↔``map`` is information-preserving).
    - ``field`` source — the enumeration itself already carried the tags
      (an inline response field, or a ``_``-prefixed slot a custom fn
      hydrated); normalize straight off the item. The cheapest lane: zero
      extra API calls. No raw slot (normalization is shape-preserving). An item carrying
      ``_tags_unread`` (a custom fn whose own tag call failed) gives UNREAD.
    - ``service`` side-quest — the tag op run through the hydrate template
      (so ``ok|absent|denied|error`` status + raw land in ``_hydrate``,
      and a ``denied``/``error`` is surfaced as ``HYDRATE_GAP`` by the
      existing run scan); the slot's data is normalized to ``{str:str}``. ``denied`` and ``error``
      give UNREAD; ``absent`` and ``ok`` are answers.
    - no ``tags`` block, or ``{"source": "none", ...}`` (AWS cannot tag the
      type, ``req-aws-collector-tags-12``) — ``({}, None, None)``.

    Tags reach the node envelope ONLY through this resolver — a manifest
    entry must never project tags via its ``fields`` map (the envelope
    stamps the resolved map after the projected fields, so a projected
    ``tags`` field is silently clobbered; the v0.4.0 scar).
    """
    block = entry.get("tags")
    if not block or block["source"] == "none":
        return {}, None, None
    if block["source"] == "rgta":
        if rgta_unread:
            return UNREAD, None, None
        return rgta_map.get(rgta_join_arn(entry, item) or "", {}), None, None
    if block["source"] == "field":
        if isinstance(item, Mapping) and item.get("_tags_unread"):
            return UNREAD, None, None
        return normalize_tags(eval_path(item, block["from"]), block["shape"]), None, None

    call_kwargs: dict[str, Any] = {}
    for param_name, spec in block["params"].items():
        if "literal" in spec:
            call_kwargs[param_name] = spec["literal"]
        else:
            value = eval_path(item, spec["from"])
            call_kwargs[param_name] = [value] if spec.get("list") and value not in (None, "") else value
    env = hydrate_item(
        client_for(entry["service"]),
        {},
        [{"key": "tags", "op": block["op"], "why": block.get("why", "resource tags")}],
        call_kwargs=call_kwargs,
        # A refusal that a reviewed row names is an answer, not a failed read (req-aws-collector-tags): the
        # resource cannot hold tags (none), or its tags are another account's to read (unread, no gap).
        reclassify=lambda exc: outcome.kind if (outcome := classify_tag_read(entry, exc)) else None,
    )
    slot = env["_hydrate"]["tags"]
    mapping = env["_hydrate_mapping"]["tags"]
    status = slot.get("status")
    if status in ("denied", "error"):
        return UNREAD, slot, mapping
    if status == NOT_READABLE:
        return UNREAD, slot, mapping  # a shared resource's tags are its owner's to read; unread, and no gap to raise
    tags: dict[str, str] = {}
    if status == NOT_TAGGABLE:
        return {}, slot, mapping
    if status == "ok":
        tags = normalize_tags(eval_path(slot.get("data"), block["path"]), block["shape"])
    return tags, slot, mapping


class _Unreadable:
    """A stand-in EC2 client whose only call raises: what `read_region_facts` sees when the client
    itself could not be built, so that path yields the same all-unknown answer as a refused call."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def describe_regions(self, **_kw: Any) -> Any:
        raise ClientError({"Error": {"Code": "ClientUnavailable", "Message": str(self._exc)}}, "DescribeRegions")


class Boto3CollectorError(Exception):
    """An unrecoverable collector condition; the run aborts (FAILED)."""


def _anchor_name(anchor: Mapping[str, Any]) -> str:
    """An authority anchor as a hashable lookup key."""
    return json.dumps(anchor, sort_keys=True, default=str)


class Boto3Collector(CollectorBase):
    """AWS resource collector — manifest-driven, single account, no deletes."""

    # The run configuration (req-aws-collector-run-configuration, req-tap-cares-runconfig-schema): the regions, the
    # role to assume, the expected account, the selection, the findings trims, the compliance projections and
    # credential-report generation are settings of the configuration a run is given (run_settings.CONFIG_SCHEMA), read
    # from `self.config.settings`; the configuration's `secret_ref` names the envelope, which holds the credential, its
    # partition and the FIPS choice (credentials.KIND_SCHEMAS). The plugin seeds no configuration: every setting is a
    # fact of the deployment (req-tap-cares-runconfig-mode-switch).
    CONFIG_SCHEMA = SETTINGS_SCHEMA
    CONFIG_SCHEMA_VERSION = SETTINGS_SCHEMA_VERSION
    SECRET_KINDS = KIND_SCHEMAS
    # Two runs of one configuration read the same account into the same rows: they would race each other's surfaces
    # and retirements, so one at a time. Two configurations are refused together too: they may name the same account
    # (another region list, another selection), and nothing here can tell beforehand that they do not.
    OVERLAP_WITHIN_CONFIGURATION = False
    OVERLAP_ACROSS_CONFIGURATIONS = False

    def _abort(
        self,
        site: str,
        code: str,
        message: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Record a structured error and raise to halt the run."""
        self._ctx.report.error(site, code, message, message_data=context)
        raise Boto3CollectorError(message)

    def _settle_outcome(
        self,
        entry: Mapping[str, Any],
        region_label: str,
        partition: str,
        outcome: Outcome,
        *,
        listing: Listing | None,
        walk: ListingWalk | None,
    ) -> None:
        """Record a listing that yielded nothing for a named reason that is not a failed call.

        The completeness consequence first (``Listing``/``ListingWalk`` say "not complete" with the
        reason, so nothing is licensed to retire), then the structured result: an info for
        ``not_configured`` and ``unsupported_in_partition`` (the existing
        ``SERVICE_NOT_AVAILABLE_IN_PARTITION`` code for the latter), a warning for ``throttled``,
        which is a defect of the run (retry it), not a fact about the account.
        """
        if walk is not None:
            walk.not_observed(outcome.kind, outcome.reason, authorized=True if outcome.kind == NOT_CONFIGURED else None)
        if listing is not None:
            listing.outcome = outcome
            listing.done()
        data = {
            "entity_type": entry["entity_type"],
            "service": entry["service"],
            "region": region_label,
            "partition": partition,
            "outcome": outcome.kind,
            "error_code": outcome.code,
        }
        label = f"{entry['entity_type']} in {region_label}"
        if outcome.kind == THROTTLED:
            self._ctx.report.warn(
                _SITE_ENTRY_THROTTLED,
                "ENTRY_THROTTLED",
                f"{label}: throttled past the client's retries ({outcome.code}); nothing was listed and the "
                "result is not an empty listing.",
                message_data=data,
            )
        elif outcome.kind == UNSUPPORTED_IN_PARTITION:
            self._ctx.report.info(
                _SITE_SERVICE_UNAVAILABLE,
                "SERVICE_NOT_AVAILABLE_IN_PARTITION",
                f"{label}: not available in partition {partition} ({outcome.code}) — {outcome.why}",
                message_data=data,
            )
        else:
            self._ctx.report.info(
                _SITE_ENTRY_NOT_CONFIGURED,
                "ENTRY_NOT_CONFIGURED",
                f"{label}: not configured in this account ({outcome.code}) — {outcome.why} "
                "Nothing was listed; this is not an observation that the set is empty.",
                message_data=data,
            )

    def _read_region_facts(self, session: Any, regions: list[str]) -> dict[str, RegionFacts]:
        """Region facts for the run's scope, warning once for what could not be established.

        The client is built inside the guard: botocore can refuse a region name before any call.
        """
        try:
            client = session.client("ec2", region_name=regions[0], config=client_config())
            facts, error = read_region_facts(client, regions)
        except (BotoCoreError, ValueError) as exc:
            facts = read_region_facts(_Unreadable(exc), regions)[0]
            error = f"ec2 client unavailable: {type(exc).__name__}"
        if error:
            self._ctx.report.warn(
                _SITE_REGION_STATUS_UNREADABLE,
                "REGION_STATUS_UNREADABLE",
                f"{error}: regional listings that return nothing will not be counted as observed-empty.",
                message_data={"regions": regions},
            )
        for region, fact in facts.items():
            if fact.status == STATUS_DISABLED:
                self._ctx.report.warn(
                    _SITE_REGION_DISABLED,
                    "REGION_DISABLED",
                    f"Region {region} is not enabled for this account ({fact.opt_in_status}); nothing is read from it.",
                    message_data={"region": region, "opt_in_status": fact.opt_in_status},
                )
        return facts

    def _record_authority(
        self, claims: list[dict[str, Any]], *, emitted: bool, node_envelopes: list[dict[str, Any]]
    ) -> None:
        """One run-log entry for the run's edge-authority claims (req-aws-collector-edge-authority).

        The counts by read status cover every claim; the claims that are not ``complete`` are named
        (entity type, name, edge type, direction, read) up to a cap, so a reader can see which anchors
        could not be read without opening the batch. ``emitted`` is false when the importer this run
        submits to does not accept an ``edge_cases`` section: the claims were judged and not sent.
        """
        counts = {"complete": 0, "partial": 0, "failed": 0}
        for claim in claims:
            counts[claim["read"]] = counts.get(claim["read"], 0) + 1
        names = {_anchor_name(node_anchor(n)): n["entity"].get("name", "") for n in node_envelopes}
        incomplete = [
            {
                "entity_type": claim["anchor"]["entity_type"],
                "name": names.get(_anchor_name(claim["anchor"]), ""),
                "edge_type": claim["edge_type"],
                "direction": claim["direction"],
                "read": claim["read"],
            }
            for claim in claims
            if claim["read"] != COMPLETE
        ]
        sent = "sent in the batch" if emitted else "not sent: the importer does not accept edge_cases"
        self._ctx.report.info(
            _SITE_EDGE_AUTHORITY,
            "EDGE_AUTHORITY_CLAIMS",
            f"{len(claims)} edge-authority claim(s), {sent}: {counts['complete']} complete, "
            f"{counts['partial']} partial, {counts['failed']} failed.",
            message_data={
                "emitted": emitted,
                "counts": counts,
                "incomplete": incomplete[:_AUTHORITY_DETAIL_CAP],
                "incomplete_truncated": len(incomplete) > _AUTHORITY_DETAIL_CAP,
            },
        )

    @staticmethod
    def _probe_target(entry: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The operation and parameters to build a request from, for an entry one call can read: no parent to fan out
        from and no custom function. Anything else cannot be probed, and the probe says nothing."""
        source = entry.get("source") or {}
        if "aws_op" not in source or "per" in source or "bind" in source:
            return None
        return str(source["aws_op"]), dict(source.get("params") or {})

    def _entry_host(self, entry: dict[str, Any], region: str, fips: bool | None) -> str | None:
        target = self._probe_target(entry)
        if target is None:
            return None
        # Building the request costs a client; an operation's host is worked out once per run.
        key = (entry["service"], region, target[0], json.dumps(target[1], sort_keys=True, default=str), fips)
        cache = self.__dict__.setdefault("_host_cache", {})
        if key not in cache:
            cache[key] = request_host(entry["service"], region, target[0], target[1], use_fips=fips)
        return cache[key]

    def _check_listed_host(
        self, probe: EndpointProbe, entry: dict[str, Any], regions: list[str], partition: str, fips: bool | None
    ) -> None:
        """An entry the manifest marks not offered whose host now resolves in any region of the run: the claim may no
        longer hold there. A claim is made for the partition on evidence from one region and one FIPS setting, so every
        selected region is checked (not only the first); a host is reported once per entry."""
        if not probe.usable:  # DNS here cannot be trusted: build nothing
            return
        reported: set[str] = set()
        probed = False
        for region in regions:
            host = self._entry_host(entry, region, fips)
            if host is None:
                continue
            probed = True
            if host not in reported and probe.resolves(host):
                reported.add(host)
                probe.stale += 1
                self._ctx.report.warn(
                    _SITE_LIST_STALE,
                    "PARTITION_LIST_STALE",
                    f"{entry['entity_type']} is marked not offered in partition {partition}, but the host its call would "
                    f"use in {region}, {host}, resolves; re-run wave 0 with WAVE0_IGNORE_AVAILABILITY=1 to see whether it can be read.",
                    message_data={"entity_type": entry["entity_type"], "service": entry["service"], "host": host, "region": region, "partition": partition},
                )
        if not probed:
            probe.not_probed += 1

    def _check_unlisted_host(
        self, probe: EndpointProbe, entry: dict[str, Any], region: str, region_label: str, partition: str, fips: bool | None
    ) -> None:
        """A service the manifest does not mark whose host does not resolve: a gap nobody has listed. Each distinct host
        of a service is checked (its operations can go to different hosts) and reported once per (service, region, host);
        the entry is still called, as it was before the probe."""
        if not probe.usable:  # DNS here cannot be trusted: build nothing
            return
        host = self._entry_host(entry, region, fips)
        if host is None:
            if entry["entity_type"] not in probe.unprobed:
                probe.unprobed.add(entry["entity_type"])
                probe.not_probed += 1
            return
        key = (entry["service"], region_label, host)
        if probe.resolves(host) is False and key not in probe.reported:
            probe.reported.add(key)
            probe.gaps += 1
            self._ctx.report.warn(
                _SITE_GAP_LEARNED,
                "PARTITION_GAP_LEARNED",
                f"{entry['service']} in {region_label}: the host {host} does not resolve in partition {partition}, and "
                f"{entry['entity_type']} is not marked not offered. Add a not_offered block for it to the manifest.",
                message_data={"entity_type": entry["entity_type"], "service": entry["service"], "region": region_label, "host": host, "partition": partition},
            )

    def _submit(self, document: dict[str, Any], **kwargs: Any) -> Any:
        """Import a GRIFT document through the run context (req-tap-cares-run-report): the one seam tests replace."""
        return self._ctx.submit_grift(document, **kwargs)

    def run(self, ctx: CollectionContext) -> None:
        # Every session this run builds, the endpoint probe's included, shares one botocore model loader, released
        # when the run ends (req-aws-collector-phased-batches-6).
        with model_loader.run_models():
            self._run(ctx)

    def _run(self, ctx: CollectionContext) -> None:
        #: Core's run context (req-tap-cares-run-report): every report this run makes goes through it.
        self._ctx = ctx
        self._ctx.report.info(_SITE_RUN_STARTED, "RUN_STARTED", "AWS Core collection started.")
        run_started = datetime.now(UTC)

        # --- credentials / run configuration / region scope / account identity (unrecoverable) ---
        # The envelope the configuration names, and the configuration's settings beside it (req-aws-collector-run-
        # configuration): neither falls back to the other, and an envelope still carrying a run setting is refused.
        try:
            _secret, data = resolve_run(self.config.settings, self.config.secret_ref)
        except SecretError as exc:
            self._abort(
                _SITE_ABORT_SECRET,
                "SECRET_UNUSABLE",
                f"AWS secret unusable: {exc}",
            )
        except CredentialError as exc:
            self._abort(
                _SITE_ABORT_CONFIGURATION,
                "RUN_CONFIGURATION_UNUSABLE",
                f"AWS run configuration unusable: {exc}",
            )
        try:
            regions = resolve_regions(data)
        except CredentialError as exc:
            self._abort(_SITE_ABORT_REGIONS, "NO_REGION_SCOPE", str(exc))
        # The partition (commercial / GovCloud) is derived from the regions and checked against the
        # optional declared partition and the role ARN, so a wrong-partition secret fails here,
        # by name, rather than as an opaque InvalidClientTokenId from the wrong STS
        # (req-aws-collector-partition).
        try:
            partition = resolve_partition(data, regions)
        except CredentialError as exc:
            self._abort(_SITE_ABORT_PARTITION, "PARTITION_UNUSABLE", str(exc))
        # --- collection selection (req-aws-collector-selection): which entries and which account this run reads ---
        # Decided from the manifest and the secret alone, before the first call: a pattern that matches no entry
        # stops the run here, naming it, rather than narrow or widen it silently (`-4`).
        manifest = load_manifest()
        all_entries = manifest_entries()
        try:
            selection = parse_selection(data, partition=partition)
            type_selection = apply_type_selection(all_entries, selection)
        except SelectionError as exc:
            self._abort(_SITE_ABORT_SELECTION, exc.code, f"Collection selection unusable: {exc}")
            raise  # unreachable: _abort raises; keeps the names bound for the type checker
        entries = type_selection.selected
        # A run that leaves any type unselected states no completeness (`-5`): core reads a surface the run leaves out
        # as a narrowed scope and would withdraw what the run chose not to read.
        selected_run = type_selection.leaves_unselected
        unselected_types = frozenset(e["entity_type"] for e in type_selection.skipped)
        edges_not_selected = 0
        # Attach the audit ledger before any client/STS call so every AWS call
        # this run makes is recorded — including a cross-account AssumeRole,
        # which is captured on the base session
        # (req-aws-collector-audit-ledger, req-aws-core-secret-aws-assumed-role-6).
        ledger = CallLedger()
        try:
            if is_assumed_role(data):
                base = build_session(base_creds(data))
                ledger.attach(base)
                session = assume_role_session(
                    base,
                    data,
                    regions[0],
                    role_session_name=f"tap-aws-core-{self.config.collection_job_entity_id}",
                    timeout_seconds=self.SELF_TEST_LIVE_CHECK_TIMEOUT_SECONDS,
                )
            else:
                session = build_session(data)
            ledger.attach(session)
            account_id = caller_account_id(
                session,
                regions[0],
                timeout_seconds=self.SELF_TEST_LIVE_CHECK_TIMEOUT_SECONDS,
            )
        except (BotoCoreError, ClientError) as exc:
            self._abort(
                _SITE_ABORT_IDENTITY,
                "STS_UNREACHABLE",
                f"STS AssumeRole/GetCallerIdentity failed (partition {partition}, region {regions[0]}): {exc}",
            )
        # Assert-on-land: the resolved account must match the operator's declared
        # `expected_account_id` when one is set. Applies to BOTH kinds — a
        # cross-account role that landed in the wrong account
        # (req-aws-core-secret-aws-assumed-role-4), and static keys that belong to a
        # different account than declared (req-aws-core-secret-aws-static-5). A
        # secret that omits the field is unaffected.
        mismatch = account_mismatch_error(data, account_id)
        if mismatch:
            self._abort(_SITE_ABORT_ACCOUNT_MISMATCH, "ACCOUNT_MISMATCH", mismatch)
        if not selection.account_selected(account_id):
            self._abort(
                _SITE_ABORT_ACCOUNT_NOT_SELECTED,
                "ACCOUNT_NOT_SELECTED",
                f"resolved AWS account {account_id} is not in accounts_allowed; nothing was collected",
            )
        # The rotation contract (req-tap-cares-runconfig-credential-5): this configuration's previous run reached an
        # account, and a credential replaced at the same secret_ref must reach the same one. Core refuses the run
        # (misconfigured, before any batch) when it does not, and stamps the account on every batch when it does.
        ctx.confirm_account(account_id)
        self._ctx.report.info(
            _SITE_IDENTITY,
            "IDENTITY_RESOLVED",
            f"Collecting AWS account {account_id} ({partition}) across {len(regions)} region(s).",
            message_data={
                "account_id": account_id,
                "regions": regions,
                "partition": partition,
                "use_fips_endpoint": fips_requested(data),
            },
        )
        # The one unit of work this run declares (req-tap-cares-run-conclusion): the account its credential reached.
        account_scope = Scope("account", account_id)
        ctx.report.declare_scopes([account_scope])
        # The effective selection, once and aggregated (`-9`): the secret cannot be inspected by the operators who
        # would audit it, so the run is where the scope it had is read. Scope, not secret material.
        echoed = selection_echo(selection, entries_total=len(all_entries), type_selection=type_selection)
        self._ctx.report.info(
            _SITE_SELECTION_APPLIED,
            "SELECTION_APPLIED",
            (
                f"Collection selection: {echoed['entries_selected']} of {echoed['entries_total']} manifest entries selected"
                + (f", {len(selection.accounts_allowed)} account(s) allowed" if selection.accounts_allowed else "")
                + (
                    "; this run states no completeness and retires nothing."
                    if selected_run
                    else "; every entry is selected."
                )
            ),
            message_data=echoed,
        )

        # --- manifest + engine collaborators ---
        # The manifest was loaded and the selection applied above. An edge to a type this run did not select is not
        # emitted (`req-aws-collector-selection-3`): the type is still modelled, but the run never read the far end.
        modeled_types = {e["entity_type"] for e in all_entries}
        custom_fns = build_custom_fn_registry()
        # The credential report is read, never generated, unless the operator turned generation on
        # (req-aws-core-secret-credential-report): the one call this collector can make that changes state in the
        # account, so it is named in the run record whenever it is allowed.
        generate_report = iam_credentials.generate_enabled(data)
        # The credential walk lists only the credential kinds this run selected (req-aws-collector-selection-2).
        iam_credentials.configure(
            session, generate=generate_report, selected_types={e["entity_type"] for e in entries}
        )
        if generate_report:
            self._ctx.report.info(
                _SITE_CREDENTIAL_REPORT_GENERATION,
                "CREDENTIAL_REPORT_GENERATION_ON",
                f"{iam_credentials.GENERATE_OPTION} is on: this run may call iam:GenerateCredentialReport, which makes "
                "AWS build a new credential report (it changes no configuration and no access).",
                message_data={"option": iam_credentials.GENERATE_OPTION},
            )
        transforms = build_transform_registry(partition)

        # --- partition + region facts (req-aws-core-regional-containment) ---
        # A credential resolves in exactly one partition, so a scope that spans two cannot be read
        # whole: name it once rather than let every entry in the far partition fail on its own.
        partitions = {partition_of(r) for r in regions}
        if len(partitions) > 1:
            self._ctx.report.warn(
                _SITE_MIXED_PARTITIONS,
                "MIXED_PARTITION_SCOPE",
                f"Region scope spans partitions {sorted(partitions)}: a credential resolves in one, so the "
                "regions of the others cannot be read and will be recorded as unreadable.",
                message_data={"regions": regions, "partitions": sorted(partitions)},
            )
        # --- per-run RGTA tag sweep (req-aws-collector-tags -2/-6/-7) ---
        # The partition's global-service home region: us-east-1 commercial, us-gov-west-1
        # GovCloud, None for a partition with no settled answer (req-aws-core-regional-containment).
        # Deliberately NOT partition.home_region: that function always returns a concrete
        # region (falling back to the commercial anchor) because customfns.py needs one to bind
        # an actual client to; here a guess would misname the invariant for an unsettled
        # partition, so the None case is "nothing to warn about", not "assume commercial".
        home_region = global_service_region(partition)
        if home_region is not None and home_region not in regions:
            self._ctx.report.warn(
                _SITE_REGION_INVARIANT,
                "REGION_INVARIANT",
                f"Region scope omits {home_region}: global-resource tags"
                + (" and CloudFront-bound ACM certs" if partition == PARTITION_AWS else "")
                + " are silently missed.",
                message_data={"regions": regions, "partition": partition, "home_region": home_region},
            )
        facts = self._read_region_facts(session, regions)
        rgta_filters = rgta_resource_type_filters(entries)
        rgta_map: dict[str, dict[str, str]] = {}
        rgta_failed: set[str] = set()
        for region in regions:
            try:
                rgta_map.update(
                    sweep_tags(
                        session.client(
                            "resourcegroupstaggingapi",
                            region_name=region,
                            config=client_config(),
                        ),
                        rgta_filters,
                    )
                )
            except (BotoCoreError, ClientError) as exc:
                rgta_failed.add(region)
                self._ctx.report.warn(
                    _SITE_RGTA_SKIPPED,
                    "RGTA_SWEEP_SKIPPED",
                    f"RGTA tag sweep failed in {region}: {exc}",
                    message_data={"region": region},
                )

        node_envelopes: list[dict[str, Any]] = []
        edge_envelopes: list[dict[str, Any]] = []
        skipped = 0
        unavailable = 0
        not_configured = 0
        #: (service, region) -> the outcome of the first connection-level "not offered here" answer. A
        #: service whose endpoint does not respond is learned once, not once per entry that reads it
        #: (qbusiness has seven entries, each of which would otherwise wait out its own timeouts).
        unreachable: dict[tuple[str, str], Outcome] = {}
        # Refs already in this batch. Two refs describing one source object are a batch-fatal
        # duplicate_entity_id at import (the whole run's data lost); skip the repeat and say so instead.
        seen_nodes: set[str] = set()
        seen_edges: set[str] = set()
        # One completeness surface per contained (entry, region) listing, region-scoped containment
        # only (tap-plugin-aws-core#49, req-grid-reconcile-evidence).
        surfaces: list[dict[str, Any]] = []
        #: One (containment declaration, walk) per account-scoped listing this run attempted — region-
        #: scoped containment's counterpart to `surfaces` above; turned into completeness surfaces
        #: after the batch is submitted (tap-plugin-aws-core#43, req-aws-collector-reconcile).
        listings: list[tuple[dict[str, Any], ListingWalk]] = []
        #: Edge-authority claims (req-aws-collector-edge-authority): one per (edge type, anchor,
        #: direction) the manifest's edge rules cover at a node this run emitted, and the Organizations
        #: tree's reference edges (organizations.py, "Edge authority"), each with how it was read.
        #: Held as (sent node envelope, its per-scope reads) and made into claims once the batch is
        #: addressed, when every node's key is known to be whole.
        judged: list[tuple[dict[str, Any], dict[tuple[str, str], str]]] = []
        unclaimable = shared_scopes(all_entries)

        # The parent of every regional containment: one footprint per (account, region) in scope,
        # emitted whether or not the region turned out readable.
        for region in regions:
            for envelope in footprint_envelopes(
                account_id,
                region,
                facts[region],
                {"aws.account": account_id, "aws.region": region},
            ):
                bucket = node_envelopes if envelope["entity"]["entity_type"] != "edge" else edge_envelopes
                (seen_edges if bucket is edge_envelopes else seen_nodes).add(envelope_ref(envelope))
                bucket.append(envelope)

        # The endpoint probe (`req-aws-collector-partition-13`): a detector for the manifest's "not offered" claims, never a
        # reason to skip. Its control host is STS's, which this run has already called.
        fips = fips_requested(data)
        probe = EndpointProbe(request_host("sts", regions[0], "GetCallerIdentity", use_fips=fips))
        listed_checked: set[str] = set()
        listed_checked_regions: set[tuple[str, str]] = set()
        # The footprints are built; read the entries.
        progress = Progress(len(entries))
        progress.start(regions=len(regions), partition=partition, selected_run=selected_run)
        for done, entry in enumerate(entries):
            progress.tick(done, entry, nodes=len(node_envelopes), edges=len(edge_envelopes))
            # A service the partition does not offer is a clear result, not a failed call.
            not_offered = entry_unavailable_reason(partition, entry, None, fips)
            if not_offered:
                unavailable += 1
                self._ctx.report.info(
                    _SITE_SERVICE_UNAVAILABLE,
                    "SERVICE_NOT_AVAILABLE_IN_PARTITION",
                    f"{entry['entity_type']}: not available in partition {partition} — {not_offered}",
                    message_data={
                        "entity_type": entry["entity_type"],
                        "service": entry["service"],
                        "partition": partition,
                    },
                )
                if entry["entity_type"] not in listed_checked:
                    listed_checked.add(entry["entity_type"])
                    entry_regions_for_probe = regions if entry["scope"] == "regional" else [regions[0]]
                    self._check_listed_host(probe, entry, entry_regions_for_probe, partition, fips)
                continue
            entry_regions = regions if entry["scope"] == "regional" else [regions[0]]
            contained = entry.get("containment")
            for region in entry_regions:
                region_label = region if entry["scope"] == "regional" else "global"
                # A block limited to some regions of the partition (offered in gov-west, not in gov-east).
                region_reason = (
                    entry_unavailable_reason(partition, entry, region, fips)
                    if "regions" in ((entry.get("not_offered") or {}).get(partition) or {})
                    else None
                )
                if region_reason:
                    unavailable += 1
                    self._ctx.report.info(
                        _SITE_SERVICE_UNAVAILABLE,
                        "SERVICE_NOT_AVAILABLE_IN_PARTITION",
                        f"{entry['entity_type']} in {region_label}: not available in partition {partition} — {region_reason}",
                        message_data={
                            "entity_type": entry["entity_type"],
                            "service": entry["service"],
                            "partition": partition,
                            "region": region_label,
                        },
                    )
                    if (entry["entity_type"], region) not in listed_checked_regions:
                        listed_checked_regions.add((entry["entity_type"], region))
                        self._check_listed_host(probe, entry, [region], partition, fips)
                    continue
                # No "cloud" key: it duplicated tap.computing.cloud (the type default) and was retired 2026-11-12.
                dimensions = {
                    "aws.account": account_id,
                    "aws.region": region_label,
                }
                self._check_unlisted_host(probe, entry, region, region_label, partition, fips)
                region_facts = facts[region]
                if entry["scope"] == "regional" and region_facts.status == STATUS_DISABLED:
                    # Positively known not opted in: no call would be honoured, and an "empty" answer
                    # would be a lie. Say so on the surface instead of reading an empty region.
                    if contained:
                        surfaces.append(
                            surface_of(
                                relation=contained["relation"],
                                edge_type=contained["edge_type"],
                                subject=footprint_ref(account_id, region),
                                facts=region_facts,
                                listing=None,
                            )
                        )
                    continue
                # Region-scoped containment (tap-plugin-aws-core#49) drives a `Listing`, tallied into
                # `surfaces` below; account-scoped containment (tap-plugin-aws-core#43) drives a
                # `ListingWalk`, tallied into `listings` and recorded once per run after the batch
                # (its subject is the account itself, not a per-region footprint). `entry["scope"]`
                # decides which applies — no entry declares both.
                listing = Listing() if (contained and entry["scope"] == "regional") else None
                walk = ListingWalk() if (contained and entry["scope"] != "regional") else None
                if walk is not None:
                    listings.append((contained, walk))
                listed = False
                known_unreachable = unreachable.get((entry["service"], region))
                if known_unreachable is not None:
                    self._settle_outcome(entry, region_label, partition, known_unreachable, listing=listing, walk=walk)
                    unavailable += 1
                    if contained and entry["scope"] == "regional":
                        surfaces.append(
                            surface_of(
                                relation=contained["relation"],
                                edge_type=contained["edge_type"],
                                subject=footprint_ref(account_id, region),
                                facts=region_facts,
                                listing=listing,
                            )
                        )
                    continue
                try:
                    items: list[Any] = []
                    # A reader that described what it could and then raised UndescribedError has read
                    # its listing to the end: keep what it yielded, process it, and raise once that is
                    # done, so the entry is reported as read-but-not-processed (aws-core-tap#265).
                    undescribed: UndescribedError | None = None
                    try:
                        for item in iter_source(
                            entry,
                            client_for=client_factory(session, region),
                            custom_fns=custom_fns,
                            fn_context=session,
                            walk=walk,
                            truncated=listing.truncated if listing else None,
                            account_id=account_id,
                            scope={"partition": partition, "region": region, "account": account_id},
                        ):
                            items.append(item)  # noqa: PERF402 — list() would lose the items on a late raise
                    except UndescribedError as exc:
                        undescribed = exc
                    listed = True
                    if listing:
                        listing.count = len(items)
                        listing.done()
                    for item in items:
                        node = project_item(entry, item, {"region": region if entry["scope"] == "regional" else None})
                        if node.ref in seen_nodes:
                            self._ctx.report.warn(
                                _SITE_DUPLICATE_IDENTITY,
                                "DUPLICATE_IDENTITY",
                                f"{node.entity_type} {node.natural_key} appeared twice in one run "
                                f"(second sighting in {region_label}); the repeat is skipped.",
                                message_data={"entity_type": node.entity_type, "region": region_label},
                            )
                            if listing:
                                listing.processing.append(f"duplicate identity {node.natural_key}")
                            continue
                        seen_nodes.add(node.ref)
                        # aws.account is the account that OWNS the resource (Q57), which differs from the run's
                        # account for a resource shared in, or an AWS-managed one.
                        owned = {**dimensions, "aws.account": resource_owner(entry, node, account_id)}
                        tags, tag_slot, tag_mapping = resolve_node_tags(
                            entry,
                            item,
                            rgta_map=rgta_map,
                            client_for=client_factory(session, region),
                            rgta_unread=(region if entry["scope"] == "regional" else home_region) in rgta_failed,
                        )
                        if tag_slot is not None:
                            node.configuration.setdefault("_hydrate", {})["tags"] = tag_slot
                            node.configuration.setdefault("_hydrate_mapping", {})["tags"] = tag_mapping
                        if entry.get("enrich"):
                            node.configuration.setdefault("_hydrate", {})["detail"] = enrich_item(
                                entry["enrich"], item, service=entry["service"], client_for=client_factory(session, region)
                            )
                        node_envelopes.append(
                            node_envelope(
                                node,
                                owned,
                                tags,
                                persist_configuration=entry["persist_configuration"],
                                redact_paths=entry_redact_paths(entry),
                            )
                        )
                        for slot, rec in node.configuration.get("_hydrate", {}).items():
                            if rec.get("status") in HYDRATE_GAP_STATUSES:
                                self._ctx.report.warn(
                                    _SITE_HYDRATE_GAP,
                                    "HYDRATE_GAP",
                                    f"{node.entity_type} {node.natural_key}: "
                                    f"hydrate slot {slot!r} {rec['status']} "
                                    f"({rec.get('error_code')})",
                                    message_data={
                                        "entity_type": node.entity_type,
                                        "slot": slot,
                                        "status": rec["status"],
                                    },
                                )
                        emission = emit_edges(
                            node,
                            entry,
                            modeled_types=modeled_types,
                            transforms=transforms,
                            dimensions=owned,
                            unselected_types=unselected_types,
                        )
                        edges_not_selected += emission.skipped_unselected
                        new_edges = list(emission.envelopes)
                        if contained and entry["scope"] == "regional":
                            new_edges.extend(
                                containment_envelopes(
                                    node,
                                    entry,
                                    account_id=account_id,
                                    region=region,
                                    dimensions=owned,
                                )
                            )
                            if listing and owner_of(entry, node.raw_item, account_id) != account_id:
                                listing.not_hosted += 1
                        for envelope in new_edges:
                            if envelope_ref(envelope) not in seen_edges:
                                seen_edges.add(envelope_ref(envelope))
                                edge_envelopes.append(envelope)
                        # Only once the node's edges are in the batch: a node whose edge pass raised
                        # gets no claim, so no scope is ever claimed over edges that were not sent.
                        # The claim is made once the batch is addressed (its anchor is the node's
                        # checked natural key), from the envelope this node was sent as.
                        judged.append(
                            (
                                node_envelopes[-1],
                                anchor_reads(node, entry, modeled_types=modeled_types, transforms=transforms),
                            )
                        )
                        for warning in emission.warnings:
                            self._ctx.report.warn(_SITE_EDGE_DROPPED, "EDGE_DROPPED", warning)
                        if contained and entry["scope"] != "regional":
                            edge_envelopes.append(
                                emit_containment(
                                    node, contained, account_id=account_id, dimensions=owned
                                )
                            )
                    if undescribed is not None:
                        raise undescribed
                except (
                    SourceError,
                    EdgeError,
                    ProjectionError,
                    BotoCoreError,
                    ClientError,
                ) as exc:
                    outcome = None if listed else classify(entry, exc, partition)
                    if outcome is not None:
                        # A named result, not a failed call (outcomes.py): the listing yielded nothing and
                        # says why, and it is not a complete one. The walk, if any, is told so with the
                        # named reason in place of the generic `fail` ones.
                        self._settle_outcome(entry, region_label, partition, outcome, listing=listing, walk=walk)
                        if outcome.kind == NOT_CONFIGURED:
                            not_configured += 1
                        elif outcome.kind == UNSUPPORTED_IN_PARTITION:
                            unavailable += 1
                            if isinstance(exc, BotoCoreError):
                                unreachable[(entry["service"], region)] = outcome
                        else:
                            skipped += 1
                    else:
                        if walk is not None:
                            # A listing that ended before the failure was read to the end but not carried
                            # to the batch (admitted=false); one that had not ended is simply not known
                            # to be complete (fail).
                            if walk.complete is True:
                                walk.drop(f"{type(exc).__name__} while processing the listed items")
                            else:
                                walk.fail(exc)
                        skipped += 1
                        hint = ""
                        if isinstance(exc, EndpointConnectionError) and partition != PARTITION_AWS:
                            hint = (
                                f" (no reachable {entry['service']} endpoint in partition {partition}: "
                                "the service may not be offered there)"
                            )
                        self._ctx.report.warn(
                            _SITE_ENTRY_SKIPPED,
                            "ENTRY_SKIPPED",
                            f"Skipped {entry['entity_type']} in {region_label}: {exc}{hint}",
                            message_data={
                                "entity_type": entry["entity_type"],
                                "region": region_label,
                            },
                        )
                        if listing:
                            listing.done()
                            if not listed:
                                # The source could not be read to its end: a fact about the source.
                                listing.error = exc
                            else:
                                # The listing was read; what was done with it was not finished.
                                listing.processing.append(f"{type(exc).__name__}: {exc}")
                if contained and entry["scope"] == "regional":
                    # `listing` is always set here (`Listing() if ... else None`, above) —
                    # `surface_of`'s own `listing: Listing | None` parameter tolerates None
                    # regardless, so no assert is needed to narrow the type for a check that
                    # would vanish under `-O` anyway (Bandit B101).
                    surfaces.append(
                        surface_of(
                            relation=contained["relation"],
                            edge_type=contained["edge_type"],
                            subject=footprint_ref(account_id, region),
                            facts=region_facts,
                            listing=listing,
                        )
                    )

        # One line that says whether the probe could speak: a run that found nothing and a run whose DNS could not be trusted
        # would otherwise look the same (`req-aws-collector-partition-13`).
        self._ctx.report.info(
            _SITE_PROBE_SUMMARY,
            "ENDPOINT_PROBE",
            (
                f"Endpoint probe: {probe.hosts_checked} host(s) checked, {probe.gaps} unmarked gap(s), "
                f"{probe.stale} marked entr(ies) now resolving, {probe.not_probed} entr(ies) it could not probe."
                if probe.usable
                else "Endpoint probe disabled for this run: the control host did not resolve, so DNS here cannot be believed."
            ),
            message_data={
                "usable": probe.usable,
                "hosts_checked": probe.hosts_checked,
                "gaps": probe.gaps,
                "stale": probe.stale,
                "not_probed": probe.not_probed,
            },
        )

        # --- AWS Organizations tree (req-aws-core-organizations-collect, tap-plugin-aws-core#50) ---
        # One structure, not a per-account resource list, so it is its own read rather than a
        # manifest entry — see collectors/boto3_collector/organizations.py. Global scope, the run's
        # own first region: the endpoint (and with it the partition — GovCloud, commercial or China)
        # follows the credential exactly as every other global-scope entry's client does.
        # collect_organization itself never lets an AWS call escape (every one is wrapped in
        # ClientError/BotoCoreError handling and degrades to a reasoned, incomplete Listing). This
        # try/except is defense against a defect INSIDE this collector's own shaping code — an
        # unregistered entity type, a malformed schema lookup, an unexpected None — the same
        # failure class every per-entry manifest read below is already isolated against
        # (ENTRY_SKIPPED); the Organizations tree is one more optional surface, not a reason to
        # fail the whole run and lose every already-gathered resource.
        org_dimensions = {"aws.account": account_id, "aws.region": "global"}
        try:
            if selected_run:
                # Neither the Organizations tree nor the landing-zone read is a manifest entry, so the type patterns
                # cannot name them; a run that chose its types reads neither (it makes no call it did not select).
                org_tree = OrganizationTree()
            else:
                org_tree = collect_organization(organizations_client(session, regions[0]), org_dimensions)
        except Exception as exc:  # noqa: BLE001 — isolates a defect in this read, never the run
            self._ctx.report.warn(
                _SITE_ORG_READ_FAILED,
                "ORG_READ_FAILED",
                f"Organizations tree collection failed unexpectedly and was skipped: "
                f"{type(exc).__name__}: {exc}",
            )
            org_tree = OrganizationTree()
        for org_notice in org_tree.notices:
            (self._ctx.report.warn if org_notice.level == "warn" else self._ctx.report.info)(
                _SITE_ORG_NOTICE, org_notice.code, org_notice.message, message_data=org_notice.data
            )
        # The account this run is scoped to may itself be a member the tree walk names: the
        # manifest's `aws_account_singleton` entry above already wrote a node under that same ref
        # (same entity_type + account_id). A batch cannot carry two refs for one source object
        # (req-grid-import-grift-identity-3), so the richer org-tree node (email, status, tags, its
        # OU) wins and the plainer singleton envelope is dropped, never the reverse — the singleton
        # exists so a non-organization account still gets one.
        existing_ids = {envelope_ref(n) for n in node_envelopes}
        org_node_ids = {envelope_ref(n) for n in org_tree.nodes}
        overridden = existing_ids & org_node_ids
        if overridden:
            self._ctx.report.info(
                _SITE_ORG_DUPLICATE_ACCOUNT,
                "ORG_ACCOUNT_NODE_MERGED",
                "The collector's own account is also a member the Organizations tree named; "
                "its richer node from the tree replaces the manifest singleton.",
                message_data={"count": len(overridden)},
            )
            node_envelopes = [n for n in node_envelopes if envelope_ref(n) not in overridden]
        node_envelopes.extend(org_tree.nodes)
        edge_envelopes.extend(org_tree.edges)
        # The tree's reference edges are claimed per node as well (req-aws-collector-edge-authority-7,
        # -8): only nodes the tree wrote, each with the read organizations.py judged for it.
        judged.extend(
            (envelope, org_tree.edge_reads[envelope_ref(envelope)])
            for envelope in org_tree.nodes
            if envelope_ref(envelope) in org_tree.edge_reads
        )

        # --- Landing-zone governance (aws-core-tap#66, spec-aws-core-landing-zone.md) ---
        # Control Tower, Identity Center and the per-region security services of this run's account:
        # its own collaborator for the same reason the Organizations tree is (collectors/boto3_collector/
        # landing_zone.py). Collect-only: every surface it records is inert until reconcile authority is
        # armed. It never lets an AWS call escape; this guard isolates a defect in its own shaping code,
        # exactly as the Organizations read above is isolated.
        landing_zone = LandingZoneRead()
        # The findings watermark (req-aws-landing-zone-findings-10): read through to the previous committed batch of
        # this collector; a source with no value is read in full.
        previous_read_through = read_through_of(_SOURCE)
        try:
            if not selected_run:  # not a manifest entry: a run that chose its types does not read it
                landing_zone = collect_landing_zone(
                    lambda service, region: session.client(service, region_name=region, config=client_config()),
                    account_id=account_id,
                    partition=partition,
                    regions=regions,
                    facts=facts,
                    member_accounts=org_tree.member_accounts,
                    limits=FindingsLimits.of(data),
                    read_through=previous_read_through,
                    run_started=run_started,
                    inspector_finding_types=tuple(data["inspector_finding_types"])
                    if data.get("inspector_finding_types")
                    else None,
                )
        except Exception as exc:  # noqa: BLE001 — isolates a defect in this read, never the run
            self._ctx.report.warn(
                _SITE_LZ_READ_FAILED,
                "LANDING_ZONE_READ_FAILED",
                f"Landing-zone collection failed unexpectedly and was skipped: {type(exc).__name__}: {exc}",
            )
            landing_zone = LandingZoneRead()
        for lz_notice in landing_zone.notices:
            (self._ctx.report.warn if lz_notice.level == "warn" else self._ctx.report.info)(
                _SITE_LZ_NOTICE, lz_notice.code, lz_notice.message, message_data=lz_notice.data
            )
        present = {envelope_ref(n) for n in node_envelopes}
        node_envelopes.extend(n for n in landing_zone.nodes if envelope_ref(n) not in present)
        edge_envelopes.extend(landing_zone.edges)
        surfaces.extend(landing_zone.regional_surfaces)
        # The two account settings are typed fields on nodes this run already writes: EBS default
        # encryption on each footprint, the S3 account public-access block on the run's own account
        # node (whichever path wrote it, the manifest singleton or the Organizations tree).
        by_ref = {envelope_ref(n): n for n in node_envelopes}
        for region, fields in landing_zone.footprint_fields.items():
            footprint = by_ref.get(footprint_ref(account_id, region))
            if footprint is not None:
                footprint["node"].update(fields)
        own_account = by_ref.get(account_ref(account_id))
        if own_account is not None and landing_zone.account_fields:
            own_account["node"].update(landing_zone.account_fields)

        # --- The images ECS containers run (req-aws-collector-ecs-20 .. -23) ---
        # computing_core's image host and tag, and the RUNS_IMAGE / TAGS_IMAGE edges to them, for the containers
        # this batch carries (collectors/boto3_collector/ecs.py, image_writes). Staged here, after every reader, so
        # only a container that reached the batch gets an image. A defect in this shaping keeps the run and its
        # containers but is not quiet about the images it lost: the failure is an error diagnostic on the run report
        # and named in the run summary (it does not end the account scope partial; see the cutover PR). Failing the run would lose every node it read for one defect here.
        images_failed: str | None = None
        container_dimensions = {
            envelope_ref(n): n["entity"]["dimensions"]
            for n in node_envelopes
            if n["entity"]["entity_type"] == ECS_CONTAINER_TYPE
        }
        if container_dimensions:
            try:
                images = image_writes(walks_of(session), container_dimensions)
            except Exception as exc:  # noqa: BLE001 — isolates a defect in this shaping, never the run
                images_failed = type(exc).__name__
                self._ctx.report.error(
                    _SITE_ECS_IMAGE_NOTICE,
                    "ECS_IMAGE_WRITES_FAILED",
                    f"ECS container images were not staged: {type(exc).__name__}: {exc}. The containers were "
                    "collected; no RUNS_IMAGE or TAGS_IMAGE edge was written this run.",
                    message_data={"containers": len(container_dimensions), "exception": type(exc).__name__},
                )
            else:
                for code, message in images.notices:
                    self._ctx.report.warn(_SITE_ECS_IMAGE_NOTICE, code, message)
                present = {envelope_ref(n) for n in node_envelopes}
                node_envelopes.extend(n for n in images.nodes if envelope_ref(n) not in present)
                edge_envelopes.extend(images.edges)

        # --- The host each EC2 instance is (req-aws-collector-ec2-host; George: option b of atc2 Q9) ---
        # computing_core's aws-ec2 host for every instance this batch carries, created under the shared-fact rule, and
        # REPRESENTS_HOST to it, with one complete claim per instance so the edge is withdrawn by scope (ec2_hosts.py).
        # Staged after every reader, so only an instance that reached the batch gets a host. A defect here keeps the
        # instances and makes no claim, so nothing is proposed for removal on a read that did not happen.
        ec2_hosts_failed: str | None = None
        instances = [n for n in node_envelopes if n["entity"]["entity_type"] == EC2_INSTANCE_TYPE]
        if instances:
            try:
                hosts = host_writes(instances)
            except Exception as exc:  # noqa: BLE001 — isolates a defect in this shaping, never the run
                ec2_hosts_failed = type(exc).__name__
                self._ctx.report.error(
                    _SITE_EC2_HOST_WRITES_FAILED,
                    "EC2_HOST_WRITES_FAILED",
                    f"EC2 instance hosts were not staged: {type(exc).__name__}: {exc}. The instances were collected; "
                    "no REPRESENTS_HOST edge was written or claimed this run.",
                    message_data={"instances": len(instances), "exception": type(exc).__name__},
                )
            else:
                for code, message in hosts.notices:
                    self._ctx.report.warn(_SITE_EC2_HOST_NOTICE, code, message)
                present = {envelope_ref(n) for n in node_envelopes}
                node_envelopes.extend(n for n in hosts.nodes if envelope_ref(n) not in present)
                edge_envelopes.extend(hosts.edges)
                judged.extend(hosts.judged)

        # --- one GRIFT batch per run, everything named by identity (req-aws-collector-identity) ---
        # A node whose declared key has a hole would be created afresh on every run, so the run
        # fails here rather than send it. Permissive dangling mode: an endpoint naming a node no
        # live row matches skips that edge and core records a skip event, never a failure.
        progress.reads_finished(nodes=len(node_envelopes), edges=len(edge_envelopes))
        # The zones' replaced direct routes are claimed only for a zone whose record sets all resolved and reached the
        # batch, which is known only now that every reader has run (aws-core-tap PR 223 review).
        withhold_unreplaced_zone_routes(judged, route53_walk_of(session))
        # Likewise a load balancer's replaced routes: claimed only once its listeners and rules all reached the batch.
        withhold_unreplaced_lb_routes(judged, listener_walks_of(session))
        # A revision a task or service names that the task definition entry could not describe (-25): its
        # USES_TASK_DEFINITION scope reads partial, and the omission is an error entry, never a quietly smaller set.
        for revision, slot, naming in withhold_undescribed_task_definitions(judged, walks_of(session)):
            region = revision.split(":")[3] if revision.count(":") >= 5 else ""
            self._ctx.report.error(
                _SITE_ECS_TASK_DEFINITION_GAP,
                "ECS_TASK_DEFINITION_NOT_DESCRIBED",
                f"ECS task definition {revision_label(revision)} in {region or 'its region'} is named by {naming} "
                f"task(s) or service(s) but could not be described ({slot.get('error_code')}): it and its "
                "REFERENCES_SECRET / REFERENCES_PARAMETER edges are missing from this run, and USES_TASK_DEFINITION "
                "reads partial at each.",
                message_data={
                    "region": region,
                    "revision": revision_label(revision),
                    "status": slot.get("status"),
                    "error_code": slot.get("error_code"),
                    "named_by": naming,
                },
            )
        try:
            addressed = address_batch(node_envelopes, edge_envelopes)
        except IdentityError as exc:
            self._abort(_SITE_ABORT_IDENTITY_INCOMPLETE, "IDENTITY_INCOMPLETE", str(exc))
            raise  # unreachable: _abort raises; keeps `addressed` bound for the type checker
        withhold_retired_undeclared_edges(addressed)
        for code, message in addressed.notices:
            self._ctx.report.warn(_SITE_ADDRESSING, code, message)
        node_envelopes, edge_envelopes = addressed.nodes, addressed.edges
        # A selected run claims no edge authority: a claim for a source it did not read would propose removing edges it
        # never looked at (`req-aws-collector-selection-5`).
        claims = (
            []
            if selected_run
            else merge_claims(
                claim
                for envelope, reads in judged
                for claim in claims_for(node_anchor(envelope), reads, unclaimable=unclaimable)
            )
        )
        authority_emitted = bool(claims) and importer_accepts_edge_cases()
        document = assemble_batch(
            source=_SOURCE,
            manifest_version=manifest["manifest_version"],
            account_id=account_id,
            regions=regions,
            node_envelopes=node_envelopes,
            edge_envelopes=edge_envelopes,
            authority=claims if authority_emitted else None,
            # Every source this run did not read cleanly keeps its previous value.
            batch_metadata={READ_THROUGH: {**previous_read_through, **landing_zone.read_through}},
        )
        self._record_authority(claims, emitted=authority_emitted, node_envelopes=node_envelopes)
        # Abort-on-rejection is owned by the run context's submit_grift
        # (on_rejection="abort" default): a rejected batch records a
        # structured GRIFT_BATCH_REJECTED error and raises GriftRejectedError,
        # so core closes the run failed. No per-collector guard — see
        # req-tap-cares-collector-grift-import-9.
        result = self._submit(document, dangling_edge_mode="permissive")
        # Every listing this run read is recorded against the batch that carries its observations;
        # `applied` is derived by the recorder from that batch's commit. Each surface's subject was
        # written as the parent's ref (the footprint for region-scoped containment,
        # tap-plugin-aws-core#49; the account for account-scoped, #43); here it becomes the grid id
        # core found or assigned for that ref, read from the import result. Candidate derivation
        # resolves the subject as a grid entity id and needs the parent observed this run before it
        # fans out from it (tap_grid/candidates.py::_derive_surface). A run that read no contained
        # listing of either kind says so (a statement with zero surfaces, not no statement).
        collection_batch_id = str(document["batches"][0]["batch_entity"]["entity_id"])
        resolved_refs: dict[str, str] = {}
        for imported_batch in result.imported_batches:
            resolved_refs.update(imported_batch.resolved_refs)
        # A selected run states no completeness at all: no surface, and not `declare_no_surfaces` either, which would
        # say "this run covered nothing" (`req-aws-collector-selection-5`). Every row of an unselected type is left as
        # it was (keep-absent upsert).
        if not selected_run:
            for surface in surfaces:
                surface = {**surface, "subject": resolve_subject(surface["subject"], addressed, resolved_refs)}
                self._ctx.record_surface(**surface, applied_batches=[collection_batch_id])
            for containment, walk in listings:
                self._ctx.record_surface(
                    **surface_statement(
                        walk,
                        relation=containment["relation"],
                        edge_type=containment["edge_type"],
                        subject=resolve_subject(account_ref(account_id), addressed, resolved_refs),
                        applied_batches=[collection_batch_id],
                    )
                )
            if not surfaces and not listings:
                self._ctx.declare_no_surfaces()
        # The account's collection batch has imported: its one scope is complete. A per-entry skip is a warning and a
        # not-complete surface, never a better scope than the run had (req-tap-cares-run-conclusion).
        ctx.report.scope_done(account_scope, "complete")
        self._ctx.report.info(
            _SITE_GRIFT_SUBMITTED,
            "GRIFT_SUBMITTED",
            "AWS Core GRIFT batch submitted.",
            message_data={"imported": [str(b.batch_entity_id) for b in result.imported_batches]},
        )
        if edges_not_selected:
            self._ctx.report.info(
                _SITE_EDGES_NOT_SELECTED,
                "EDGES_NOT_SELECTED",
                f"{edges_not_selected} edge(s) to a type this run did not select were not emitted.",
                message_data={"edges": edges_not_selected, "types": sorted(unselected_types)},
            )

        # Completeness surfaces for the Organizations tree and the landing zone
        # (req-grid-reconcile-evidence): each `subject` was recorded as the parent's ref and becomes
        # the grid id the import resolved it to, so the surfaces are authored once the batch that
        # carries their observations has imported, which `submit_grift` above just did (a rejected
        # batch aborts the run before this line is reached — `submit_grift`'s default `on_rejection`).
        applied_batches = [str(b.batch_entity_id) for b in result.imported_batches]
        if not selected_run:
            for parent_listing in [*org_tree.listings, *landing_zone.listings]:
                statement = parent_listing.surface(applied_batches)
                statement["subject"] = resolve_subject(statement["subject"], addressed, resolved_refs)
                self._ctx.record_surface(**statement)
            # ECS: a cluster's running tasks and each task's containers (aws-core-tap#211). The parent is
            # the cluster or task node itself, so its ref resolves to its grid id like any other subject.
            ecs_listings = [listing for ecs_walk in walks_of(session) for listing in ecs_walk.listings]
            for ecs_listing in ecs_listings:
                self._ctx.record_surface(
                    **surface_statement(
                        ecs_listing.walk,
                        relation=ecs_listing.relation,
                        edge_type=ecs_listing.edge_type,
                        subject=resolve_subject(
                            node_ref(ecs_listing.parent_type, ecs_listing.parent_key), addressed, resolved_refs
                        ),
                        applied_batches=applied_batches,
                    )
                )
            # Route 53: each hosted zone's record sets (aws-core-tap#220), the zone node as the parent.
            record_walk = route53_walk_of(session)
            zone_listings = record_walk.surface_listings() if record_walk is not None else []
            for zone_listing in zone_listings:
                self._ctx.record_surface(
                    **surface_statement(
                        zone_listing.walk,
                        relation=zone_listing.relation,
                        edge_type=zone_listing.edge_type,
                        subject=resolve_subject(
                            node_ref(zone_listing.parent_type, zone_listing.parent_key), addressed, resolved_refs
                        ),
                        applied_batches=applied_batches,
                    )
                )
            # IAM credentials: each user's access keys, SSH public keys, signing certificates and service-specific
            # credentials (aws-core-tap#282), the user node as the parent.
            credential_walk = iam_credentials.walk_of(session)
            credential_listings = credential_walk.surface_listings() if credential_walk is not None else []
            for credential_listing in credential_listings:
                self._ctx.record_surface(
                    **surface_statement(
                        credential_listing.walk,
                        relation=credential_listing.relation,
                        edge_type=credential_listing.edge_type,
                        subject=resolve_subject(
                            node_ref(credential_listing.parent_type, credential_listing.parent_key),
                            addressed,
                            resolved_refs,
                        ),
                        applied_batches=applied_batches,
                    )
                )
            # IAM inline policies: each user's, role's and group's listing of its inline policies (aws-core-tap#358), the
            # principal node as the parent.
            inline_walk = iam_inline_policies.walk_of(session)
            inline_listings = inline_walk.surface_listings() if inline_walk is not None else []
            for inline_listing in inline_listings:
                self._ctx.record_surface(
                    **surface_statement(
                        inline_listing.walk,
                        relation=inline_listing.relation,
                        edge_type=inline_listing.edge_type,
                        subject=resolve_subject(
                            node_ref(inline_listing.parent_type, inline_listing.parent_key),
                            addressed,
                            resolved_refs,
                        ),
                        applied_batches=applied_batches,
                    )
                )
            if (
                not org_tree.listings
                and not landing_zone.listings
                and not ecs_listings
                and not zone_listings
                and not credential_listings
                and not inline_listings
            ):
                self._ctx.declare_no_surfaces()

        # --- Inspector findings into compliance_core (req-aws-landing-zone-inspector-compliance) ---
        # The run's last write, after the collection batch imported: it reads the stored Inspector rows, so turning
        # the option on later back-fills. A failure here never touches what was collected.
        projection_failed = self._project_inspector_findings(data, account_id) if compliance.enabled(data) else None
        # --- SSM patch state into compliance_core (req-aws-core-ssm-compliance): its own gate (Q141c), same shape ---
        ssm_projection_failed = (
            self._project_ssm_compliance(
                data,
                account_id,
                # Q161a: this run's complete REPORTS_PATCH reads, only once the collection batch they fed imported (the
                # run's one batch, batch.py assemble_batch; a rejected batch aborted the run at submit_grift above), and
                # only when the run wrote what they read: a run that left out the instance or patch type may still
                # have walked SSM for the patch groups, but its reads landed no edge.
                walks=ssm_patch.walks_of(session)
                if result.imported_batches and not (unselected_types & ssm_compliance.READ_TYPES)
                else [],
            )
            if ssm_compliance.enabled(data)
            else None
        )

        imported = result.counts.batches_imported
        progress.finished(batches_imported=imported)
        summary = (
            f"Collected {len(node_envelopes)} nodes, {len(edge_envelopes)} "
            f"edges for account {account_id} ({partition}) across {len(regions)} region(s) "
            f"({skipped} skipped, {unavailable} not offered in this partition, {not_configured} not configured, "
            f"{imported} batch imported)."
        )
        if images_failed is not None:
            summary += (
                f" ECS container images NOT staged ({images_failed}): no RUNS_IMAGE or TAGS_IMAGE edge this run."
            )
        if ec2_hosts_failed is not None:
            summary += f" EC2 instance hosts NOT staged ({ec2_hosts_failed}): no REPRESENTS_HOST edge this run."
        if projection_failed is not None:
            summary += f" Inspector findings NOT projected into compliance_core: {projection_failed}"
        if ssm_projection_failed is not None:
            summary += f" SSM patch state NOT projected into compliance_core: {ssm_projection_failed}"
        ctx.report.set_summary(summary)
        # Drain the per-run AWS call audit ledger as one structured run-log
        # entry (req-aws-collector-audit-ledger): the evidentiary spine for
        # the future audit-verifiability theme. One event, full machine
        # ledger in message_data — not one row per call.
        self._ctx.report.info(
            _SITE_CALL_LEDGER,
            "AWS_CALL_LEDGER",
            ledger.summary(),
            message_data={"calls": ledger.entries},
        )
        self._ctx.report.info(_SITE_RUN_COMPLETED, "RUN_COMPLETED", "AWS Core collection complete.")

    def _project_inspector_findings(self, data: Mapping[str, Any], account_id: str) -> str | None:
        """Write the account's stored Inspector rows as compliance_core findings, in a batch of their own.

        Returns None when the projection was written, else why not, which is also an error diagnostic on the run report:
        compliance_core missing, too old or short of a type (:func:`.compliance.readiness`), a batch the importer
        rejected, or a defect in the shaping. The collection batch has already imported, so the AWS data stands.
        """

        def failed(reason: str) -> str:
            self._ctx.report.error(
                _SITE_COMPLIANCE_FAILED,
                "INSPECTOR_COMPLIANCE_PROJECTION_FAILED",
                f"Inspector findings were collected but not projected into compliance_core: {reason}",
                message_data={"option": compliance.OPTION, "reason": reason},
            )
            return reason

        reason = compliance.readiness()
        if reason is not None:
            return failed(reason)
        try:
            rows = compliance.stored_rows(account_id)
            projection = compliance.project(rows, compliance.held_vulnerabilities(compliance.names_of(rows)))
            for code, message in projection.notices:
                self._ctx.report.warn(_SITE_COMPLIANCE_NOTICE, code, message)
            if not projection.nodes and not projection.edges:
                return None
            addressed = address_batch(projection.nodes, projection.edges)
            document = assemble_batch(
                source=f"{_SOURCE}.inspector_compliance",
                manifest_version=str(load_manifest()["manifest_version"]),
                account_id=account_id,
                regions=[],
                node_envelopes=addressed.nodes,
                edge_envelopes=addressed.edges,
            )
            outcome = self._submit(document, dangling_edge_mode="permissive", on_rejection="return")
        except Exception as exc:  # noqa: BLE001 — isolates a defect in the projection, never the run
            return failed(f"{type(exc).__name__}: {exc}")
        if getattr(outcome, "errors", None):
            return failed(f"the projection batch was rejected: {outcome.errors[0]}")
        self._ctx.report.info(
            _SITE_COMPLIANCE_SUBMITTED,
            "INSPECTOR_COMPLIANCE_PROJECTED",
            f"{projection.projected} Inspector finding(s) projected into compliance_core ({projection.skipped} skipped).",
            message_data={"projected": projection.projected, "skipped": projection.skipped},
        )
        return None

    def _project_ssm_compliance(
        self, data: Mapping[str, Any], account_id: str, *, walks: Iterable[Any] = ()
    ) -> str | None:
        """Write the account's stored SSM patch state into compliance_core, in a batch of its own.

        The Inspector projection's twin (:meth:`_project_inspector_findings`), behind ``ssm_compliance_findings``:
        each patch links to the vulnerability of every CVE it names, and each (instance, CVE) pair a patch leaves
        exposed is a neutral finding carried by the instance. Returns None when written, else why not, which is also
        an error diagnostic on the run report. The collection batch has already imported, so the AWS data stands.

        ``walks`` are this run's SSM walks: an instance whose ``REPORTS_PATCH`` read in them was complete is projected
        from that read, and its held open findings the read asserted nothing exposed for are resolved (Q161a).
        """

        def failed(reason: str) -> str:
            self._ctx.report.error(
                _SITE_SSM_COMPLIANCE_FAILED,
                "SSM_COMPLIANCE_PROJECTION_FAILED",
                f"SSM patch state was collected but not projected into compliance_core: {reason}",
                message_data={"option": ssm_compliance.OPTION, "reason": reason},
            )
            return reason

        reason = compliance.readiness()
        if reason is not None:
            return failed(reason)
        try:
            complete = ssm_compliance.complete_reads(walks)
            reports = ssm_compliance.merged_reports(ssm_compliance.stored_reports(account_id), complete)
            held_open = ssm_compliance.held_open_findings(
                ssm_compliance.resolvable_keys(account_id, reports)
            ) | ssm_compliance.held_open_for_instances(account_id, complete)
            names = ssm_compliance.names_of(reports) | {
                parsed[1] for key in held_open if (parsed := ssm_compliance.parse_source_key(account_id, key))
            }
            projection = ssm_compliance.project(
                reports,
                compliance.held_vulnerabilities(names),
                account_id=account_id,
                held_open=held_open,
                complete=complete,
            )
            for code, message in projection.notices:
                self._ctx.report.warn(_SITE_SSM_COMPLIANCE_NOTICE, code, message)
            if not projection.nodes and not projection.edges:
                return None
            addressed = address_batch(projection.nodes, projection.edges)
            document = assemble_batch(
                source=f"{_SOURCE}.ssm_compliance",
                manifest_version=str(load_manifest()["manifest_version"]),
                account_id=account_id,
                regions=[],
                node_envelopes=addressed.nodes,
                edge_envelopes=addressed.edges,
            )
            outcome = self._submit(document, dangling_edge_mode="permissive", on_rejection="return")
        except Exception as exc:  # noqa: BLE001 — isolates a defect in the projection, never the run
            return failed(f"{type(exc).__name__}: {exc}")
        if getattr(outcome, "errors", None):
            return failed(f"the projection batch was rejected: {outcome.errors[0]}")
        self._ctx.report.info(
            _SITE_SSM_COMPLIANCE_SUBMITTED,
            "SSM_COMPLIANCE_PROJECTED",
            f"{projection.projected} SSM patch finding(s) projected into compliance_core ({projection.skipped} skipped).",
            message_data={"projected": projection.projected, "skipped": projection.skipped},
        )
        return None

    @classmethod
    def self_test(cls, config: CollectorConfig) -> CollectorSelfTestResult:
        """Whether a run of ``config`` can start: its envelope, its settings, its partition, the compliance projections
        it turns on, and AWS answering for its credential (req-tap-cares-runconfig-self-test-1)."""
        checks = []

        # 1. The configuration names an envelope, which resolves and is the right kind/shape, with no run setting left
        #    in it.
        try:
            secret_ref_of(config.secret_ref)
        except CredentialError as exc:
            checks.append(
                check_fail(
                    "AWS_SECRET_PRESENT",
                    str(exc),
                    readiness_status=CollectorReadinessStatus.UNCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector run configuration names no secret.",
                docs=_DOCS,
            )
        try:
            _secret, data = resolve_run(config.settings, config.secret_ref)
        except SecretNotFoundError as exc:
            checks.append(
                check_fail(
                    "AWS_SECRET_PRESENT",
                    f"AWS collector secret is not configured: {exc}",
                    readiness_status=CollectorReadinessStatus.UNCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector secret is not configured.",
                docs=_DOCS,
            )
        except (SecretValidationError, SecretError) as exc:
            checks.append(
                check_fail(
                    "AWS_SECRET_VALID",
                    f"AWS collector secret is malformed: {exc}",
                    readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector secret is malformed.",
                docs=_DOCS,
            )
        except CredentialError as exc:
            checks.append(
                check_pass("AWS_SECRET_VALID", "AWS collector secret resolves and is the expected kind.", docs=_DOCS)
            )
            checks.append(
                check_fail(
                    "AWS_RUN_CONFIGURATION",
                    str(exc),
                    readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector run configuration is not usable.",
                docs=_DOCS,
            )
        checks.append(
            check_pass(
                "AWS_SECRET_VALID",
                "AWS collector secret resolves and is the expected kind.",
                docs=_DOCS,
            )
        )

        # 1b. The selection is coherent (grammar, account forms, the contradiction with expected_account_id).
        try:
            parse_selection(data)
        except SelectionError as exc:
            checks.append(
                check_fail(
                    "AWS_RUN_CONFIGURATION",
                    f"Collection selection unusable: {exc}",
                    readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector run configuration is not usable.",
                docs=_DOCS,
            )
        checks.append(
            check_pass("AWS_RUN_CONFIGURATION", "AWS collector run configuration fits its envelope.", docs=_DOCS)
        )

        # 2. Region scope is defined.
        try:
            regions = resolve_regions(data)
        except CredentialError as exc:
            checks.append(
                check_fail(
                    "AWS_REGION_SCOPE",
                    str(exc),
                    readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector has no region scope.",
                docs=_DOCS,
            )
        checks.append(
            check_pass(
                "AWS_REGION_SCOPE",
                f"AWS collector will sweep {len(regions)} region(s).",
                context={"regions": regions},
                docs=_DOCS,
            )
        )

        # 2b. Partition is coherent (the envelope's partition, the regions, the role ARN) and supported.
        try:
            partition = resolve_partition(data, regions)
        except CredentialError as exc:
            checks.append(
                check_fail(
                    "AWS_PARTITION",
                    str(exc),
                    readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                    docs=_DOCS,
                )
            )
            return CollectorSelfTestResult.from_checks(
                checks,
                summary="AWS collector partition is not usable.",
                docs=_DOCS,
            )
        checks.append(
            check_pass(
                "AWS_PARTITION",
                f"AWS collector is scoped to partition {partition} "
                f"(FIPS endpoints {'on' if fips_requested(data) else 'off'}).",
                context={"partition": partition, "use_fips_endpoint": fips_requested(data)},
                docs=_DOCS,
            )
        )

        # 2c. The Inspector compliance projection, when the credential turns it on, needs compliance_core
        #     (req-aws-landing-zone-inspector-compliance-3). Off, nothing is looked for.
        if compliance.enabled(data):
            reason = compliance.readiness()
            if reason is not None:
                checks.append(
                    check_fail(
                        "INSPECTOR_COMPLIANCE_READY",
                        f"{compliance.OPTION} is on, but {reason}. Install compliance_core >= {compliance.MIN_VERSION} "
                        "or turn the option off; the AWS data is collected either way.",
                        readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                        context={"option": compliance.OPTION, "min_version": compliance.MIN_VERSION},
                        docs=_DOCS,
                    )
                )
            else:
                checks.append(
                    check_pass(
                        "INSPECTOR_COMPLIANCE_READY",
                        f"{compliance.OPTION} is on and compliance_core carries what the projection writes.",
                        docs=_DOCS,
                    )
                )

        # 2d. The SSM patch-state projection, its own gate (req-aws-core-ssm-compliance, Q141c), needs the same.
        if ssm_compliance.enabled(data):
            reason = compliance.readiness()
            if reason is not None:
                checks.append(
                    check_fail(
                        "SSM_COMPLIANCE_READY",
                        f"{ssm_compliance.OPTION} is on, but {reason}. Install compliance_core >= "
                        f"{compliance.MIN_VERSION} or turn the option off; the AWS data is collected either way.",
                        readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                        context={"option": ssm_compliance.OPTION, "min_version": compliance.MIN_VERSION},
                        docs=_DOCS,
                    )
                )
            else:
                checks.append(
                    check_pass(
                        "SSM_COMPLIANCE_READY",
                        f"{ssm_compliance.OPTION} is on and compliance_core carries what the projection writes.",
                        docs=_DOCS,
                    )
                )

        # 3. Read-only reachability: STS within budget, in the envelope's partition's home region, so the envelope
        #    alone decides where the credential is sent (liveness_region; the destination rule). For an assume_role
        #    configuration this also performs the AssumeRole (proving the cross-account trust is wired) before the
        #    GetCallerIdentity probe; the session is named for the self-test's job, as a run's is for its own.
        sts_region = liveness_region(data)
        try:
            if is_assumed_role(data):
                session = assume_role_session(
                    build_session(base_creds(data)),
                    data,
                    sts_region,
                    role_session_name=f"tap-aws-core-{config.collection_job_entity_id}",
                    timeout_seconds=cls.SELF_TEST_LIVE_CHECK_TIMEOUT_SECONDS,
                )
            else:
                session = build_session(data)
            account_id = caller_account_id(
                session,
                sts_region,
                timeout_seconds=cls.SELF_TEST_LIVE_CHECK_TIMEOUT_SECONDS,
            )
        except (BotoCoreError, ClientError) as exc:
            checks.append(
                check_fail(
                    "AWS_STS_REACHABLE",
                    f"STS AssumeRole/GetCallerIdentity failed: {exc}",
                    readiness_status=CollectorReadinessStatus.ERROR,
                    docs=_DOCS,
                )
            )
        else:
            mismatch = account_mismatch_error(data, account_id)
            if mismatch:
                checks.append(
                    check_fail(
                        "AWS_STS_REACHABLE",
                        mismatch,
                        readiness_status=CollectorReadinessStatus.MISCONFIGURED,
                        docs=_DOCS,
                    )
                )
            else:
                checks.append(
                    check_pass(
                        "AWS_STS_REACHABLE",
                        f"AWS reachable; collecting account {account_id}.",
                        context={"account_id": account_id},
                        docs=_DOCS,
                    )
                )

        return CollectorSelfTestResult.from_checks(
            checks,
            summary=(
                "AWS collector is ready."
                if all(not c.is_failure for c in checks)
                else "AWS collector cannot reach AWS."
            ),
            docs=_DOCS,
        )
