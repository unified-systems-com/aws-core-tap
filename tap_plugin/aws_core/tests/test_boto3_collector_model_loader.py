"""One botocore model loader per run (req-aws-collector-phased-batches-6): each service model is parsed once, whatever
the number of sessions the run builds, the endpoint probe's included, and nothing parsed outlives the run."""

from __future__ import annotations

import contextvars
import gc
import threading
import weakref

import pytest
from botocore.loaders import JSONFileLoader
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred
from tap_plugin.aws_core.collectors.boto3_collector import endpoint_probe, model_loader
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector

_REGION = "us-east-1"
#: Two calling identities, standing in for two account sessions of one run. Nothing is sent.
_IDENTITY_A = {"access_key_id": "AKIA", "secret_access_key": "shh"}
_IDENTITY_B = {"access_key_id": "AKIAGOV", "secret_access_key": "shh"}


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
        with model_loader.run_models() as scope:
            _build_ec2_three_ways()
            held = weakref.ref(scope.loader)
            assert scope.probe_clients
            # The run's probe clients are the run's: nothing reached the process-wide cache.
            assert not endpoint_probe._CLIENTS
            assert endpoint_probe._SESSION is None
        del scope
        gc.collect()
        assert model_loader.current() is None
        assert held() is None

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_a_probe_client_built_before_the_run_is_not_reused_in_it(self, parsed):
        endpoint_probe.request_host("ec2", _REGION, "DescribeInstances")
        with model_loader.run_models():
            _build_ec2_three_ways()
        # One parse before the run on the probe's own loader, one inside it on the run's.
        assert _ec2(parsed, "service-2") == 2

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_a_nested_scope_joins_the_open_one_and_only_the_opener_closes_it(self, parsed):
        with model_loader.run_models() as outer:
            with model_loader.run_models() as inner:
                assert inner is outer
            assert model_loader.current() is outer
        assert model_loader.current() is None

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_two_overlapping_runs_on_two_threads_keep_their_own_scopes(self, parsed):
        """Review of PR 335 (Codex): runs that overlap in one process must not share a loader or release each
        other's probe clients."""
        opened = threading.Barrier(2)
        first_closed = threading.Event()
        seen: dict[str, object] = {}

        def first():
            with model_loader.run_models() as scope:
                endpoint_probe.request_host("ec2", _REGION, "DescribeInstances")
                seen["first"] = scope.loader
                opened.wait()
            first_closed.set()

        def second():
            with model_loader.run_models() as scope:
                endpoint_probe.request_host("ec2", _REGION, "DescribeInstances")
                seen["second"] = scope.loader
                opened.wait()
                first_closed.wait()
                # The first run closed; this run's scope and its probe clients are untouched.
                seen["second_after"] = model_loader.current()
                seen["second_clients"] = len(scope.probe_clients)

        threads = [threading.Thread(target=first), threading.Thread(target=second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert seen["first"] is not seen["second"]
        assert seen["second_after"] is not None and seen["second_after"].loader is seen["second"]
        assert seen["second_clients"] == 1

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_threads_in_one_run_building_the_same_client_at_once_parse_it_once(self, parsed):
        """Review of PR 335 round 2 (Codex): botocore's loader cache is not atomic, so two first loads of one service on
        two threads would both parse it. Workers run in a copy of the run's context, as the module says they must."""
        start = threading.Barrier(4)

        def build(identity):
            start.wait()
            cred.build_session(identity).client("ec2", region_name=_REGION)

        with model_loader.run_models():
            threads = [
                threading.Thread(target=contextvars.copy_context().run, args=(build, identity))
                for identity in (_IDENTITY_A, _IDENTITY_B, _IDENTITY_A, _IDENTITY_B)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        assert _ec2(parsed, "service-2") == 1
        assert _ec2(parsed, "endpoint-rule-set-1") == 1

    @pytest.mark.spec("req-aws-collector-phased-batches-6")
    def test_sessions_sharing_the_loader_do_not_grow_its_search_paths(self):
        with model_loader.run_models() as scope:
            loader = scope.loader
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
