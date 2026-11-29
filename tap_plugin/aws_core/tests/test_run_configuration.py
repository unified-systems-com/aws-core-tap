"""The boto3 collector's run configuration: declared not-configurable, and seeded once (req-aws-collector-runtime-8).

TAP 0.6.0 runs a collector only through a run configuration and refuses a collector class that declares none
(req-tap-cares-runconfig-schema). The account, regions, partition and collection selection stay in the credential
envelope, so the boto3 collector has nothing to configure per run, and this plugin seeds its one configuration.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tap_cares.run_configuration import check_declaration
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector

pytestmark = pytest.mark.spec("req-aws-collector-runtime-8")

_BUNDLE = Path(__file__).resolve().parent.parent / "grift" / "run-configuration.grift.json"
_KEY = "aws_core:boto3"


def _bundle() -> dict:
    return json.loads(_BUNDLE.read_text(encoding="utf-8"))


def test_the_collector_is_declared_not_configurable_one_run_at_a_time() -> None:
    declaration = check_declaration(Boto3Collector)
    assert not declaration.configurable
    assert declaration.overlap_within_configuration is False
    assert declaration.overlap_across_configurations is False


def test_the_bundle_seeds_one_not_configurable_configuration_for_the_collector() -> None:
    doc = _bundle()
    [batch] = doc["batches"]
    configs = [n for n in batch["nodes"] if n["entity"]["entity_type"] == "run_configuration"]
    assert len(configs) == 1
    [config] = configs
    assert config["node"]["configurability"] == "not_configurable"
    assert config["node"]["settings"] == {}
    assert "secret_ref" not in config["node"], "a not-configurable configuration names no secret"
    [edge] = batch["edges"]
    assert edge["edge"]["edge_type"] == "CONFIGURES"
    assert edge["edge"]["from_entity_id"] == config["entity"]["entity_id"]
    assert edge["edge"]["to_key"] == {"entity_type": "collector", "key": {"collector_registry": _KEY}}


def test_the_bundle_is_declared_and_stamped_at_the_060_floors() -> None:
    import tomllib

    manifest = tomllib.loads((_BUNDLE.parent.parent / "tap-plugin.toml").read_text(encoding="utf-8"))
    assert manifest["grift"]["run_configuration"] == "grift/run-configuration.grift.json"
    header = _bundle()["metadata"]
    assert header["spine_version"] == 2
    assert header["type_versions"]["batch"] == 2
    assert header["type_versions"]["collector"] == 2


@pytest.mark.django_db
def test_the_seed_guard_accepts_the_plugins_bundles() -> None:
    from tap_cares.seed_guard import seed_problems

    from tap_plugins.seeding import all_tap_plugins

    ours = [p for p in all_tap_plugins() if getattr(getattr(p, "manifest", None), "slug", None) == "aws_core"]
    assert ours, "aws_core is not installed in this process"
    assert seed_problems(ours) == []
