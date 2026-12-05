"""One botocore model loader per run (req-aws-collector-phased-batches-6): each service model is parsed once, whatever
the number of sessions the run builds, the endpoint probe's included, and nothing parsed outlives the run."""

from __future__ import annotations

import gc
import weakref

import pytest
from botocore.loaders import JSONFileLoader
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred
from tap_plugin.aws_core.collectors.boto3_collector import endpoint_probe, model_loader
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector

_REGION = "us-east-1"
#: Two calling identities, standing in for two account sessions of one run. Nothing is sent.
_IDENTITY_A = {"access_key_id": "AKIAEXAMPLEAAAAAAAAA", "secret_access_key": "example-a"}
_IDENTITY_B = {"access_key_id": "AKIAEXAMPLEBBBBBBBBB", "secret_access_key": "example-b"}


@pytest.fixture
def parsed(monkeypatch):
    """Every model document a loader parses from disk, by path."""
    paths: list[str] = []
    real = JSONFileLoader.load_file

    def spy(self, file_path):
        paths.append(str(file_path))
        return real(self, file_path)

    monkeypatch.setattr(JSONFileLoader, "load_file", spy)
    endpoint_probe.clear_cache()
    yield paths
    endpoint_probe.clear_cache()


def _ec2(paths: list[str], document: str) -> int:
    return sum(1 for p in paths if "/ec2/" in p and p.rsplit("/", 1)[-1] == document)


def _build_ec2_three_ways() -> None:
    """The run's session, a second account's session, and the endpoint probe each build an EC2 client."""
    for identity in (_IDENTITY_A, _IDENTITY_B):
        cred.build_session(identity).client("ec2", region_name=_REGION)
    endpoint_probe.request_host("ec2", _REGION, "DescribeInstances")


class TestModelsLoadedOnce:
    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_inside_a_run_each_model_is_parsed_once_across_sessions_and_the_probe(self, parsed):
        with model_loader.run_models():
            _build_ec2_three_ways()
        assert _ec2(parsed, "service-2") == 1
        assert _ec2(parsed, "endpoint-rule-set-1") == 1

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_outside_a_run_each_session_parses_its_own(self, parsed):
        """The contrast that keeps the test above honest: without the scope, the same three clients parse it thrice."""
        _build_ec2_three_ways()
        assert _ec2(parsed, "service-2") == 3

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_the_run_releases_its_loader_and_the_probe_clients(self, parsed):
        with model_loader.run_models() as loader:
            _build_ec2_three_ways()
            held = weakref.ref(loader)
            assert endpoint_probe._CLIENTS
        del loader
        gc.collect()
        assert model_loader.current() is None
        assert not endpoint_probe._CLIENTS
        assert endpoint_probe._SESSION is None
        assert held() is None

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_a_probe_client_built_before_the_run_is_not_reused_in_it(self, parsed):
        endpoint_probe.request_host("ec2", _REGION, "DescribeInstances")
        with model_loader.run_models():
            _build_ec2_three_ways()
        # One parse before the run on the probe's own loader, one inside it on the run's.
        assert _ec2(parsed, "service-2") == 2

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_scopes_nest_and_only_the_outermost_releases(self, parsed):
        with model_loader.run_models() as outer:
            with model_loader.run_models() as inner:
                assert inner is outer
            assert model_loader.current() is outer
        assert model_loader.current() is None

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_sessions_sharing_the_loader_do_not_grow_its_search_paths(self):
        with model_loader.run_models() as loader:
            cred.build_session(_IDENTITY_A)
            before = list(loader.search_paths)
            for _ in range(5):
                cred.build_session(_IDENTITY_B)
            assert loader.search_paths == before

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_a_collector_run_reads_inside_the_scope(self, monkeypatch):
        seen = []
        monkeypatch.setattr(Boto3Collector, "_run", lambda self, ctx: seen.append(model_loader.current()))
        Boto3Collector.run(object.__new__(Boto3Collector), None)
        assert seen and seen[0] is not None
        assert model_loader.current() is None
