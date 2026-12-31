"""The boto3 collector's run configuration (req-aws-collector-run-configuration, req-aws-collector-runtime-8).

The collector declares a CONFIG_SCHEMA: the regions, the role to assume, the expected account, the selection, the
findings trims, the compliance projections and credential-report generation are settings of the configuration a run is
given, and the envelope its secret_ref names holds only the credential, its partition and the FIPS choice. The plugin
seeds no configuration, and its run-configuration bundle deletes the not-configurable one v0.10.x seeded
(req-tap-cares-runconfig-mode-switch-1, ruled Q122a). On tap 0.6.4 boot cannot apply that delete on an install that holds
the old configuration (unified-systems-com/tap#1502); a strict xfail pins the gap.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tap_plugin.aws_core.collectors.boto3_collector import collector as collector_mod
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector
from tap_plugin.aws_core.collectors.boto3_collector.run_settings import (
    CONFIG_SCHEMA,
    SCHEMA_ID,
    SettingsError,
    run_data,
    validate_settings,
)

from tap_cares.exceptions import SecretValidationError
from tap_cares.run_configuration import assert_config_schema, check_declaration, validation_errors

from .run_context_support import run_with_context
from .runconfig_support import REF, envelope_secret, fake_config, settings

pytestmark = pytest.mark.spec("req-aws-collector-run-configuration")

_PLUGIN = Path(__file__).resolve().parent.parent
#: The not-configurable configuration v0.10.x seeded for aws_core:boto3 (grift/run-configuration.grift.json at v0.10.3).
_SEEDED_THROUGH_0_10 = "01a225b2-d0dc-7624-bea7-324a1034415d"
#: The batch that carried it.
_V0_BATCH = "01a225b2-d0dc-7624-bea7-32499afe4ffe"
_ACCOUNT = "111122223333"
#: What these tests state for the two fields tap 0.10 requires on every collector configuration and fills in for none
#: (req-tap-cares-runconfig-reconcile-2): authority off and nothing probed. No test here reconciles.
_RECONCILE_OFF: dict[str, Any] = {"reconcile_authority": False, "reconcile_budget": 0}
_ROLE = f"arn:aws:iam::{_ACCOUNT}:role/tap-collector"

_STATIC = {"access_key_id": "AKIA", "secret_access_key": "shh", "partition": "aws"}
_ASSUMED = {
    "external_id": "ext",
    "base": {"access_key_id": "AKIA", "secret_access_key": "shh"},
    "partition": "aws",
}


def _serve(monkeypatch: pytest.MonkeyPatch, kind: str, data: dict[str, Any]) -> None:
    monkeypatch.setattr(cred, "resolve_secret", lambda ref: envelope_secret(kind, data, ref))


# --- the declaration ------------------------------------------------------------------------------------------------


def test_registration_accepts_the_declaration() -> None:
    declaration = assert_config_schema(Boto3Collector)
    assert declaration.configurable
    assert declaration.schema_id == SCHEMA_ID
    assert declaration.schema_version == 1
    assert declaration.overlap_within_configuration is False
    assert declaration.overlap_across_configurations is False
    assert set(declaration.secret_kinds) == {cred.AWS_SECRET_KIND, cred.AWS_ASSUMED_ROLE_KIND}
    assert declaration.secret_kinds[cred.AWS_SECRET_KIND] is cred.AWS_STATIC_SCHEMA
    assert declaration.secret_kinds[cred.AWS_ASSUMED_ROLE_KIND] is cred.AWS_ASSUMED_ROLE_SCHEMA


def test_every_setting_is_required_so_nothing_is_inferred_from_absence() -> None:
    assert set(CONFIG_SCHEMA["required"]) == set(CONFIG_SCHEMA["properties"])
    declaration = check_declaration(Boto3Collector)
    assert validation_errors(declaration, settings()) == []
    for key in CONFIG_SCHEMA["required"]:
        partial = {k: v for k, v in settings().items() if k != key}
        assert validation_errors(declaration, partial), f"{key} may be left out"


def test_the_schema_holds_no_credential_or_endpoint() -> None:
    """The destination rule (req-tap-cares-runconfig-credential-4): what the liveness check needs stays in the envelope."""
    for key in ("access_key_id", "secret_access_key", "session_token", "external_id", "base", "partition", "use_fips_endpoint"):
        assert key not in CONFIG_SCHEMA["properties"]
    for key in cred.MOVED_TO_CONFIGURATION:
        assert key not in cred.AWS_STATIC_SCHEMA["required"] and key not in cred.AWS_ASSUMED_ROLE_SCHEMA["required"]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"regions": []}, "regions"),
        ({"regions": ["us-east-1", "us-east-1"]}, "regions"),
        ({"access": {"mode": "assume_role", "duration_seconds": None}}, "access"),
        ({"access": {"mode": "assume_role", "role_arn": _ROLE, "duration_seconds": 899}}, "access"),
        ({"access": {"mode": "direct", "role_arn": _ROLE}}, "access"),
        ({"expected_account_id": "1234"}, "expected_account_id"),
        ({"include_types": []}, "include_types"),
        ({"findings_max_per_region": 0}, "findings_max_per_region"),
        ({"inspector_compliance_findings": None}, "inspector_compliance_findings"),
        ({"retire_within_selection": False}, ""),
    ],
)
def test_settings_outside_the_schema_are_refused_by_field(change: dict[str, Any], field: str) -> None:
    errors = validation_errors(check_declaration(Boto3Collector), {**settings(), **change})
    assert errors and errors[0][0].split(".")[0] == field
    with pytest.raises(SettingsError):
        validate_settings({**settings(), **change})


# --- the envelope beside the settings -------------------------------------------------------------------------------


def test_an_access_mode_must_name_the_envelope_kind() -> None:
    assumed = settings(access={"mode": "assume_role", "role_arn": _ROLE, "duration_seconds": None})
    data = run_data(cred.AWS_ASSUMED_ROLE_KIND, _ASSUMED, assumed)
    assert data["role_arn"] == _ROLE and "duration_seconds" in data and "access" not in data
    with pytest.raises(SettingsError, match="aws_assumed_role"):
        run_data(cred.AWS_SECRET_KIND, _STATIC, assumed)
    with pytest.raises(SettingsError, match="aws_static_access_key"):
        run_data(cred.AWS_ASSUMED_ROLE_KIND, _ASSUMED, settings())


@pytest.mark.parametrize("moved", ["regions_allowed", "region", "role_arn", "expected_account_id", "include_types"])
def test_an_envelope_still_carrying_a_run_setting_is_refused_by_name(monkeypatch: pytest.MonkeyPatch, moved: str) -> None:
    value: Any = ["us-east-1"] if moved in ("regions_allowed", "include_types") else "us-east-1"
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_STATIC, moved: value})
    with pytest.raises(SecretValidationError, match=moved) as caught:
        cred.resolve_aws_secret(REF)
    assert "us-east-1" not in str(caught.value), "the refusal names the key, never its value"


@pytest.mark.parametrize("moved", cred.MOVED_TO_CONFIGURATION)
def test_the_kind_schemas_refuse_each_moved_key_at_its_own_path(moved: str) -> None:
    """Core validates the envelope against SECRET_KINDS at run start; each moved key fails there by name too."""
    import jsonschema

    for schema, data in ((cred.AWS_STATIC_SCHEMA, _STATIC), (cred.AWS_ASSUMED_ROLE_SCHEMA, _ASSUMED)):
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors({**data, moved: True}))
        assert [list(e.absolute_path) for e in errors] == [[moved]]


def test_the_envelope_requires_its_partition(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {"access_key_id": "AKIA", "secret_access_key": "shh"})
    with pytest.raises(SecretValidationError):
        cred.resolve_aws_secret(REF)


def test_a_run_configuration_without_a_secret_ref_is_refused() -> None:
    with pytest.raises(cred.CredentialError, match="secret_ref"):
        cred.resolve_run(settings(), "")


def test_an_envelope_outside_the_plugins_scope_is_refused_before_it_is_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cred, "resolve_secret", lambda _ref: pytest.fail("no envelope may be resolved"))
    with pytest.raises(cred.CredentialError, match="'other_plugin'"):
        cred.resolve_run(settings(), "other_plugin:key")


@pytest.mark.django_db
def test_falsifier_regions_follow_each_runs_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """One registered falsifier instance serves every run: a region read from one run's revision is not reused by the
    next run, which may name another configuration."""
    from tap_plugin.aws_core import falsifiers

    regions = {"batch-1": ["us-west-2"], "batch-2": ["eu-west-1"]}
    monkeypatch.setattr(falsifiers, "run_data_of", lambda batch_id: {"regions": regions[batch_id]})
    for falsifier, read in (
        (falsifiers.OrganizationalUnitFalsifier(session=object(), account_id=_ACCOUNT), "_region"),
        (falsifiers.AccountAssignmentFalsifier(session=object(), account_id=_ACCOUNT), "_organizations_region"),
        (falsifiers.LandingZoneFalsifier(session=object(), account_id=_ACCOUNT), "_allowed_regions"),
    ):
        seen = []
        for batch_id in ("batch-1", "batch-2"):
            falsifier._begin_run(batch_id)
            got = getattr(falsifier, read)()
            seen.append(got if isinstance(got, str) else got[0])
        assert seen == ["us-west-2", "eu-west-1"], type(falsifier).__name__


# --- a run reads its settings from the configuration ----------------------------------------------------------------


class _FakeSession:
    """A boto3 Session stand-in the call ledger can attach to."""

    class events:  # noqa: N801 — mirrors boto3's attribute
        @staticmethod
        def register(*_args: Any, **_kwargs: Any) -> None:
            return None


def _collector(config_settings: dict[str, Any], secret_ref: str = "aws_core:boto_collector") -> Boto3Collector:
    return Boto3Collector(fake_config(settings=config_settings, secret_ref=secret_ref))


def test_a_run_reads_regions_role_and_assertion_from_the_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """The regions, the role and expected_account_id a run uses are the configuration's; the envelope names none."""
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, _ASSUMED)
    seen: dict[str, Any] = {}

    def assume(base: Any, data: Any, region: str, **kwargs: Any) -> object:
        seen.update(role_arn=data["role_arn"], duration=data["duration_seconds"], region=region, external_id=data["external_id"])
        seen["session_name"] = kwargs["role_session_name"]
        return _FakeSession()

    monkeypatch.setattr(collector_mod, "build_session", lambda _creds: _FakeSession())
    monkeypatch.setattr(collector_mod, "assume_role_session", assume)
    monkeypatch.setattr(collector_mod, "caller_account_id", lambda *a, **k: "999988887777")
    collector = _collector(
        settings(
            ["us-west-2", "us-east-1"],
            access={"mode": "assume_role", "role_arn": _ROLE, "duration_seconds": 3600},
            expected_account_id=_ACCOUNT,
        )
    )
    with pytest.raises(collector_mod.Boto3CollectorError):
        run_with_context(collector)
    assert seen == {
        "role_arn": _ROLE,
        "duration": 3600,
        "region": "us-west-2",
        "external_id": "ext",
        "session_name": f"tap-aws-core-{collector.config.collection_job_entity_id}",
    }
    [error] = collector._ctx.report.entries("error")
    assert error["message_code"] == "ACCOUNT_MISMATCH"
    assert "999988887777" in error["message"] and _ACCOUNT in error["message"]


def test_a_run_whose_envelope_carries_a_run_setting_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_STATIC, "regions_allowed": ["us-east-1"]})
    monkeypatch.setattr(collector_mod, "build_session", lambda _creds: pytest.fail("no AWS call may be made"))
    collector = _collector(settings())
    with pytest.raises(collector_mod.Boto3CollectorError):
        run_with_context(collector)
    [error] = collector._ctx.report.entries("error")
    assert error["message_code"] == "SECRET_UNUSABLE" and "regions_allowed" in error["message"]
    assert collector._ctx.produced_batches == []


def test_a_run_whose_access_mode_disagrees_with_the_envelope_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_SECRET_KIND, _STATIC)
    monkeypatch.setattr(collector_mod, "build_session", lambda _creds: pytest.fail("no AWS call may be made"))
    collector = _collector(settings(access={"mode": "assume_role", "role_arn": _ROLE, "duration_seconds": None}))
    with pytest.raises(collector_mod.Boto3CollectorError):
        run_with_context(collector)
    [error] = collector._ctx.report.entries("error")
    assert error["message_code"] == "RUN_CONFIGURATION_UNUSABLE"


def test_a_run_whose_regions_leave_the_envelopes_partition_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_STATIC, "partition": "aws-us-gov"})
    monkeypatch.setattr(collector_mod, "build_session", lambda _creds: pytest.fail("no AWS call may be made"))
    collector = _collector(settings(["us-east-1"]))
    with pytest.raises(collector_mod.Boto3CollectorError):
        run_with_context(collector)
    [error] = collector._ctx.report.entries("error")
    assert error["message_code"] == "PARTITION_UNUSABLE" and "aws-us-gov" in error["message"]


# --- the self-test takes the configuration --------------------------------------------------------------------------


def test_the_self_test_checks_the_liveness_in_the_envelopes_partition(monkeypatch: pytest.MonkeyPatch) -> None:
    """The STS a self-test calls is the envelope's partition's, whatever the configuration's regions are."""
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_STATIC, "partition": "aws-us-gov"})
    regions: list[str] = []
    monkeypatch.setattr(collector_mod, "build_session", lambda _creds: _FakeSession())
    monkeypatch.setattr(collector_mod, "caller_account_id", lambda _s, region, **k: regions.append(region) or _ACCOUNT)
    result = Boto3Collector.self_test(fake_config(settings=settings(["us-gov-east-1"]), secret_ref="aws_core:boto_collector"))
    assert regions == ["us-gov-west-1"]
    assert all(not c.is_failure for c in result.checks), [c.message for c in result.checks if c.is_failure]


def test_the_self_test_refuses_an_envelope_still_carrying_a_run_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_SECRET_KIND, {**_STATIC, "generate_credential_report": True})
    result = Boto3Collector.self_test(fake_config(settings=settings(), secret_ref="aws_core:boto_collector"))
    [check] = result.checks
    assert check.code == "AWS_SECRET_VALID" and check.is_failure
    assert "generate_credential_report" in check.message


def test_the_self_test_says_unconfigured_when_the_configuration_names_no_secret() -> None:
    from tap_cares.collectors import CollectorReadinessStatus

    result = Boto3Collector.self_test(fake_config(settings=settings(), secret_ref=""))
    [check] = result.checks
    assert check.code == "AWS_SECRET_PRESENT" and check.is_failure
    assert result.status == CollectorReadinessStatus.UNCONFIGURED


def test_the_self_test_refuses_settings_that_do_not_fit_the_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, cred.AWS_ASSUMED_ROLE_KIND, _ASSUMED)
    result = Boto3Collector.self_test(fake_config(settings=settings(), secret_ref="aws_core:boto_collector"))
    codes = {c.code: c for c in result.checks}
    assert not codes["AWS_SECRET_VALID"].is_failure
    assert codes["AWS_RUN_CONFIGURATION"].is_failure


# --- core saves it, and a falsifier reads the revision the run used --------------------------------------------------


@pytest.mark.django_db
def test_core_saves_a_configuration_and_a_falsifier_reads_the_revision_the_run_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings validate in core's configuration service; a falsifier probes with the revision its run's lifecycle
    batch names (req-tap-cares-runconfig-traceability-2), not the configuration as edited since."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.models import RunConfiguration
    from tap_cares.registry import reconcile_collector_nodes
    from tap_cares.services import create_run_configuration, update_run_configuration
    from tap_cares.tests.test_run_configuration_model import _operator
    from tap_plugin.aws_core import falsifiers

    from tap_grid.models import Batch
    from tap_grid.write_guard import below_pipeline_write

    with acting_as(get_builtin_actor(BOOTLOADER)):
        reconcile_collector_nodes()
    used = settings(["us-west-2"], expected_account_id=_ACCOUNT)
    with acting_as(_operator("cares.configure", "grid.write", "grid.read")):
        configuration = create_run_configuration(
            component="aws_core:boto3",
            name="prod",
            settings=used,
            secret_ref="aws_core:boto_collector",
            **_RECONCILE_OFF,
        )
        update_run_configuration(configuration.entity_id, settings=settings(["eu-west-1"]))
    assert configuration.schema_id == SCHEMA_ID and configuration.schema_version == 1
    first = RunConfiguration.history.model.objects.filter(entity_id=configuration.entity_id).order_by("history_id").first()

    batch = Batch.objects.get(entity_id=configuration.entity.last_changed_batch_id)
    batch.metadata = {**(batch.metadata or {}), "run_configuration": {"history_id": first.history_id}}
    with below_pipeline_write("bookkeeping"):
        batch.save(update_fields=["metadata"])

    assert falsifiers.run_configuration_of(str(batch.entity_id)) == (used, "aws_core:boto_collector")
    _serve(monkeypatch, cred.AWS_SECRET_KIND, _STATIC)
    assert falsifiers.run_data_of(str(batch.entity_id))["regions"] == ["us-west-2"]

    batch.metadata = {}
    with below_pipeline_write("bookkeeping"):
        batch.save(update_fields=["metadata"])
    with pytest.raises(cred.CredentialError, match="no run configuration revision"):
        falsifiers.run_configuration_of(str(batch.entity_id))


@pytest.mark.django_db
def test_core_refuses_settings_that_fail_the_schema() -> None:
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.registry import reconcile_collector_nodes
    from tap_cares.services import create_run_configuration
    from tap_cares.services.run_configuration import RunConfigurationRefused
    from tap_cares.tests.test_run_configuration_model import _operator

    with acting_as(get_builtin_actor(BOOTLOADER)):
        reconcile_collector_nodes()
    with acting_as(_operator("cares.configure", "grid.write", "grid.read")), pytest.raises(RunConfigurationRefused):
        create_run_configuration(
            component="aws_core:boto3",
            name="no regions",
            settings={k: v for k, v in settings().items() if k != "regions"},
            secret_ref="aws_core:boto_collector",
        )


# --- the seed -------------------------------------------------------------------------------------------------------


def test_the_bundle_deletes_the_v0_10_configuration_and_seeds_none() -> None:
    """req-tap-cares-runconfig-mode-switch-1: the release that leaves NOT_CONFIGURABLE removes the old seed; a
    configurable component's plugin seeds no configuration unless it seeds a default (req-tap-cares-runconfig-boot)."""
    import tomllib

    manifest = tomllib.loads((_PLUGIN / "tap-plugin.toml").read_text(encoding="utf-8"))
    assert manifest["grift"]["run_configuration"] == "grift/run-configuration.grift.json"
    for path in manifest["grift"].values():
        document = json.loads((_PLUGIN / path).read_text(encoding="utf-8"))
        for batch in document["batches"]:
            assert not [n for n in batch.get("nodes", []) if n["entity"]["entity_type"] == "run_configuration"], path
            assert not [e for e in batch.get("edges", []) if e["edge"]["edge_type"] == "CONFIGURES"], path
    [batch] = json.loads((_PLUGIN / manifest["grift"]["run_configuration"]).read_text(encoding="utf-8"))["batches"]
    deletes = batch["deletes"]
    assert [(n["entity_id"], n["entity_type"]) for n in deletes["nodes"]] == [(_SEEDED_THROUGH_0_10, "run_configuration")]
    assert deletes["edges"] == []
    # A fresh install never had it and a later boot finds it gone: neither is an error.
    assert (deletes["on_missing"], deletes["on_tombstoned"]) == ("ignore", "ignore")
    # A new batch identity, so an install that imported the v0 batch applies this one rather than skipping it.
    assert batch["batch_entity"]["entity_id"] != _V0_BATCH


def _v0_bundle() -> dict[str, Any]:
    """The run-configuration bundle v0.10.3 shipped: the not-configurable configuration and its CONFIGURES edge."""
    entity = {"entity_id": _SEEDED_THROUGH_0_10, "entity_type": "run_configuration", "name": "AWS Core Collector (boto3)"}
    return {
        "metadata": {
            "grift_version": "1",
            "spine_version": 2,
            "type_versions": {"CONFIGURES": 1, "batch": 2, "collector": 2, "run_configuration": 1},
        },
        "_reserved": {},
        "batches": [
            {
                "batch_entity": {
                    "entity_id": _V0_BATCH,
                    "entity_type": "batch",
                    "name": "aws_core run configurations v0",
                    "dimensions": {},
                },
                "batch_node": {"source": "tap_plugin.aws_core.grift.run-configuration", "name": "aws_core run configurations v0"},
                "nodes": [
                    {
                        "entity": {**entity, "dimensions": {}},
                        "node": {
                            "name": entity["name"],
                            "configurability": "not_configurable",
                            "settings": {},
                            "seeded_by": "plugin:aws_core",
                            # Not in the bundle v0.10.3 shipped: tap 0.10 refuses a collector configuration that
                            # states neither, a seeded one included (req-tap-cares-runconfig-reconcile-2), so the
                            # row this test removes cannot be made without them.
                            **_RECONCILE_OFF,
                        },
                    }
                ],
                "edges": [
                    {
                        "entity": {"entity_id": "01a225b2-d0dc-7624-bea7-324bf206ced5", "entity_type": "edge", "dimensions": {}},
                        "edge": {
                            "edge_type": "CONFIGURES",
                            "properties": {},
                            "from_entity_id": _SEEDED_THROUGH_0_10,
                            "to_key": {"entity_type": "collector", "key": {"collector_registry": "aws_core:boto3"}},
                        },
                    }
                ],
            }
        ],
    }


def _grid_that_ran_0_10(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Seed the v0.10.3 not_configurable configuration as its own bundle did, under the v0.10 declaration; return the
    bootloader."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares import NOT_CONFIGURABLE
    from tap_cares.models import RunConfiguration
    from tap_cares.registry import reconcile_collector_nodes

    from tap_grid.grift import grift_import
    from tap_grid.seed_scope import plugin_seed_scope

    bootloader = get_builtin_actor(BOOTLOADER)
    with acting_as(bootloader):
        reconcile_collector_nodes()
    with monkeypatch.context() as v0:
        for attr in ("CONFIG_SCHEMA", "CONFIG_SCHEMA_VERSION", "SECRET_KINDS"):
            v0.delattr(Boto3Collector, attr)
        v0.setattr(Boto3Collector, "RUN_CONFIGURATION", NOT_CONFIGURABLE, raising=False)
        with acting_as(bootloader), plugin_seed_scope("aws_core"):
            seeded = grift_import(_v0_bundle(), dangling_edge_mode="warn", actor=bootloader)
        assert seeded.success, seeded.errors
    assert RunConfiguration.objects.get(entity_id=_SEEDED_THROUGH_0_10).configurability == "not_configurable"
    return bootloader


def _seed_this_release(actor: Any) -> Any:
    from tap_auth.actors import acting_as

    from tap_plugins.seeding import all_tap_plugins, seed_plugin

    [ours] = [p for p in all_tap_plugins() if getattr(getattr(p, "manifest", None), "slug", None) == "aws_core"]
    with acting_as(actor):
        [outcome] = seed_plugin(ours, actor=actor, bundle_name="run_configuration")
    assert outcome.read_error is None, outcome.read_error
    return outcome.result


@pytest.mark.django_db
def test_the_bundle_tombstones_exactly_the_v0_10_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Imported by an actor that may delete, the bundle removes the configuration v0.10 seeded and nothing else; a
    configurable configuration beside it survives, and a second import is no error."""
    from tap_auth.actors import acting_as, get_builtin_actor
    from tap_cares.models import RunConfiguration
    from tap_cares.services import create_run_configuration
    from tap_cares.tests.test_run_configuration_model import _operator

    _grid_that_ran_0_10(monkeypatch)
    with acting_as(_operator("cares.configure", "grid.write", "grid.read")):
        kept = create_run_configuration(
            component="aws_core:boto3",
            name="prod",
            settings=settings(),
            secret_ref="aws_core:boto_collector",
            **_RECONCILE_OFF,
        )
    deleter = get_builtin_actor("tap_test")
    for _boot in range(2):
        result = _seed_this_release(deleter)
        assert result.success and not result.errors, result.errors
    assert not RunConfiguration.objects.filter(entity_id=_SEEDED_THROUGH_0_10).exists()
    assert RunConfiguration.all_objects.get(entity_id=_SEEDED_THROUGH_0_10).entity.deleted_at is not None
    assert RunConfiguration.objects.filter(entity_id=kept.entity_id).exists()


@pytest.mark.django_db
def test_a_fresh_grid_seeds_the_bundle_cleanly_at_boot() -> None:
    """Nothing to delete: boot's own actor imports the bundle without error (on_missing: ignore)."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.registry import reconcile_collector_nodes

    bootloader = get_builtin_actor(BOOTLOADER)
    with acting_as(bootloader):
        reconcile_collector_nodes()
    result = _seed_this_release(bootloader)
    assert result.success and not result.errors, result.errors


@pytest.mark.xfail(
    strict=True,
    reason=(
        "core gap at tap v0.6.4, unified-systems-com/tap#1502: req-tap-cares-runconfig-mode-switch-1 removes a "
        "not_configurable seed with a GRIFT `deletes` entry, but boot seeds plugins as tap_bootloader, whose role "
        "deliberately excludes grid.delete, so the import is refused ('actor lacks capability grid.delete') on a grid "
        "that ran 0.10. A fresh grid has nothing to delete and seeds cleanly. Strict: when core lets a plugin's seed "
        "delete its own seeds, this passes and the marker must go."
    ),
)
@pytest.mark.django_db
def test_boot_can_seed_the_0_11_bundle_on_a_grid_that_ran_0_10(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _seed_this_release(_grid_that_ran_0_10(monkeypatch))
    assert result.success and not result.errors, result.errors


@pytest.mark.django_db
def test_the_seed_guard_accepts_the_plugins_bundles() -> None:
    from tap_cares.seed_guard import seed_problems

    from tap_plugins.seeding import all_tap_plugins

    ours = [p for p in all_tap_plugins() if getattr(getattr(p, "manifest", None), "slug", None) == "aws_core"]
    assert ours, "aws_core is not installed in this process"
    assert seed_problems(ours) == []
