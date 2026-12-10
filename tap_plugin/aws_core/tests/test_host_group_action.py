"""The host groups action, aws_core:host_groups (req-aws-core-host-group-action; SAV-2 stackarmor-vdr-tap#61).

Every test runs the registered action through ``run_action`` against EC2 instances, hosts, Auto Scaling groups and
their edges written to the grid first, as aws_core's collection would leave them. The action reads through Gryphon on
the read-only connection, which sees only committed rows, so the tests are transactional.

Every account, instance, group and tag here is invented (RFC-style example values).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

KEY = "aws_core:host_groups"
EC2 = "aws_core__aws_ec2_instance"
ASG = "aws_core__aws_autoscaling_auto_scaling_group"
HOST = "computing_core__host"
HOST_GROUP = "computing_core__host_group"
REPRESENTS_HOST = "REPRESENTS_HOST__aws_core"
MANAGES = "MANAGES_EC2_INSTANCE__aws_core"
MEMBER_OF = "MEMBER_OF_HOST_GROUP__computing_core"

ACCOUNT_A = "111111111111"
ACCOUNT_B = "222222222222"
ASG_ARN = (
    "arn:aws:autoscaling:us-east-1:111111111111:autoScalingGroup:"
    "0f1e2d3c-4b5a-4978-8a9b-0c1d2e3f4a5b:autoScalingGroupName/example-app-group"
)

on_the_grid = pytest.mark.django_db(
    transaction=True, databases=["default", "search_readonly"]
)


@pytest.fixture
def action(transactional_db: Any) -> Any:
    """The action's ``Action`` node, materialized as boot does it."""
    from tap_auth.actors import BOOTLOADER, acting_as, get_builtin_actor
    from tap_cares.models import Action
    from tap_cares.registry import reconcile_action_nodes

    with acting_as(get_builtin_actor(BOOTLOADER)):
        reconcile_action_nodes()
    return Action.objects.get(action_registry=KEY)


# --- staging the grid aws_core's collection would leave ---------------------------------------------------------------


def _write(ops: list[Any], what: str) -> Any:
    from tap_grid.services import write_batch

    # One label for every staging write: the harness's default context joins one batch per test, which keeps its name.
    result = write_batch(
        ops, batch_name="host groups test", batch_description="host groups action test"
    )
    assert (
        what
    )  # names the step for a reader of the test; the joined batch keeps one label
    assert result.success, [r.errors for r in result.results]
    return result


def _instance(
    instance_id: str,
    *,
    account: str = ACCOUNT_A,
    tags: dict[str, str] | None = None,
    host: bool = True,
) -> dict[str, str]:
    """An EC2 instance in ``account`` with ``tags``, and (``host``) the aws-ec2 host it REPRESENTS_HOST."""
    from tap_grid.service_types import WriteOperation

    ids = {"instance": str(uuid.uuid7())}
    ops = [
        WriteOperation(
            verb="create_node",
            type_slug=EC2,
            entity_id=ids["instance"],
            payload={
                "name": instance_id,
                "instance_id": instance_id,
                "tags": tags or {},
            },
            dimensions={"aws.account": account},
        )
    ]
    if host:
        ids["host"] = str(uuid.uuid7())
        ops += [
            WriteOperation(
                verb="create_node",
                type_slug=HOST,
                entity_id=ids["host"],
                payload={"stable_id": instance_id, "name": instance_id},
                dimensions={"tap.computing.host_type": "aws-ec2"},
            ),
            WriteOperation(
                verb="create_edge",
                from_target=ids["instance"],
                to_target=ids["host"],
                edge_type=REPRESENTS_HOST,
            ),
        ]
    _write(ops, f"instance {instance_id}")
    return ids


def _asg(
    arn: str = ASG_ARN,
    *,
    name: str = "example-app-group",
    members: list[dict[str, str]] = (),
) -> dict[str, Any]:
    """An Auto Scaling group managing ``members``' instances; returns its id and each MANAGES edge by instance id."""
    from tap_grid.service_types import WriteOperation

    asg_id = str(uuid.uuid7())
    _write(
        [
            WriteOperation(
                verb="create_node",
                type_slug=ASG,
                entity_id=asg_id,
                payload={"name": name, "auto_scaling_group_arn": arn},
                dimensions={"aws.account": ACCOUNT_A},
            )
        ],
        f"asg {name}",
    )
    manages = {m["instance"]: _manage(asg_id, m) for m in members}
    return {"asg": asg_id, "manages": manages}


def _manage(asg_id: str, member: dict[str, str]) -> str:
    from tap_grid.service_types import WriteOperation

    result = _write(
        [
            WriteOperation(
                verb="create_edge",
                from_target=asg_id,
                to_target=member["instance"],
                edge_type=MANAGES,
            )
        ],
        "manages",
    )
    return str(result.results[0].entity_id)


def _retag(instance: dict[str, str], tags: dict[str, str]) -> None:
    from tap_grid.service_types import WriteOperation

    # A patch deep-merges a JSON object, so clear the tags first: the collector replaces them whole.
    _write(
        [
            WriteOperation(
                verb="patch_node", target=instance["instance"], payload={"tags": None}
            )
        ],
        "clear tags",
    )
    if tags:
        _write(
            [
                WriteOperation(
                    verb="patch_node",
                    target=instance["instance"],
                    payload={"tags": tags},
                )
            ],
            "retag",
        )


def _end_edge(edge_id: str) -> None:
    from tap_grid.service_types import WriteOperation

    _write(
        [
            WriteOperation(
                verb="delete_edge", target=edge_id, reason="dropped_from_observation"
            )
        ],
        "end edge",
    )


# --- configuring and running ------------------------------------------------------------------------------------------


def _configure(settings: dict[str, Any], name: str | None = None) -> Any:
    from tap_cares.services import create_run_configuration

    return create_run_configuration(
        component=KEY,
        name=name or f"host groups {uuid.uuid4().hex[:6]}",
        settings=settings,
    )


def _run(action: Any, config: Any) -> Any:
    from tap_cares.services import run_action

    job = run_action(
        action, run_configuration=config, manual_run=True, manual_run_source="test"
    )
    job.refresh_from_db()
    return job


def _complete(job: Any) -> Any:
    assert (job.status, job.conclusion) == ("complete", "complete"), job.failure
    return job


# --- reading what it wrote --------------------------------------------------------------------------------------------


def _groups() -> dict[tuple[str, str], Any]:
    """Every live host group by (host group type, stable_id)."""
    from tap_plugin.computing_core.models.host_group import HostGroup

    return {
        (g.host_group_type(), g.stable_id): g
        for g in HostGroup.objects.filter(entity__deleted_at__isnull=True)
    }


def _memberships() -> set[tuple[str, tuple[str, str]]]:
    """Every live membership as (host entity id, (group type, stable_id))."""
    from tap_grid.models import Edge

    by_id = {str(g.entity_id): key for key, g in _groups().items()}
    return {
        (str(e.from_entity_id), by_id[str(e.to_entity_id)])
        for e in Edge.objects.filter(
            edge_type=MEMBER_OF, entity__deleted_at__isnull=True
        )
    }


def _membership_versions() -> dict[str, int]:
    from tap_grid.models import Edge

    return {
        str(e.entity_id): e.entity.version
        for e in Edge.objects.filter(
            edge_type=MEMBER_OF, entity__deleted_at__isnull=True
        )
    }


ASG_KEY = ("aws-autoscaling-group", ASG_ARN)


# --- the sources ------------------------------------------------------------------------------------------------------


@on_the_grid
@pytest.mark.spec(
    "req-aws-core-host-group-action-2", "req-aws-core-host-group-action-5"
)
def test_an_autoscaling_group_is_a_host_group_holding_the_hosts_of_its_instances(
    action: Any,
) -> None:
    one = _instance("i-0a1b2c3d4e5f60001")
    two = _instance("i-0a1b2c3d4e5f60002")
    _asg(members=[one, two])

    job = _complete(
        _run(action, _configure({"autoscaling_groups": True, "tag_keys": []}))
    )

    groups = _groups()
    assert set(groups) == {ASG_KEY}
    group = groups[ASG_KEY]
    assert (
        group.name == "example-app-group" and group.entity.name == "example-app-group"
    )
    assert _memberships() == {(one["host"], ASG_KEY), (two["host"], ASG_KEY)}
    assert job.report["counts"]["component"]["memberships_added"] == 2


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-3")
def test_a_tag_group_spans_accounts_as_one_group(action: Any) -> None:
    east = _instance(
        "i-0a1b2c3d4e5f60003", account=ACCOUNT_A, tags={"env": "prod", "team": "web"}
    )
    west = _instance("i-0a1b2c3d4e5f60004", account=ACCOUNT_B, tags={"env": "prod"})
    _instance("i-0a1b2c3d4e5f60005", account=ACCOUNT_B, tags={"env": "dev"})

    _complete(
        _run(action, _configure({"autoscaling_groups": False, "tag_keys": ["env"]}))
    )

    groups = _groups()
    # One group per Key=Value, never per account; the undeclared key "team" makes none.
    assert set(groups) == {("aws-tag", "env=prod"), ("aws-tag", "env=dev")}
    assert groups[("aws-tag", "env=prod")].name == "env=prod"
    prod = {host for host, key in _memberships() if key == ("aws-tag", "env=prod")}
    assert prod == {east["host"], west["host"]}


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-4")
def test_a_key_holding_equals_or_percent_is_encoded_in_the_id_and_written_as_is_in_the_name(
    action: Any,
) -> None:
    host = _instance("i-0a1b2c3d4e5f60006", tags={"team=a": "web=1", "100%": ""})

    _complete(
        _run(
            action,
            _configure({"autoscaling_groups": False, "tag_keys": ["team=a", "100%"]}),
        )
    )

    groups = _groups()
    # The key is encoded (% first, then =), the value is raw: the first literal = is the separator.
    assert set(groups) == {("aws-tag", "team%3Da=web=1"), ("aws-tag", "100%25=")}
    assert groups[("aws-tag", "team%3Da=web=1")].name == "team=a=web=1"
    assert groups[("aws-tag", "100%25=")].name == "100%="
    assert {key for _, key in _memberships()} == set(groups)
    assert {h for h, _ in _memberships()} == {host["host"]}


# --- stale memberships end on the next run ----------------------------------------------------------------------------


@on_the_grid
@pytest.mark.spec(
    "req-aws-core-host-group-action-6", "req-aws-core-host-group-action-7"
)
def test_a_removed_or_changed_tag_and_a_host_leaving_its_group_end_the_membership_on_the_next_run(
    action: Any,
) -> None:
    stays = _instance("i-0a1b2c3d4e5f60007", tags={"env": "prod"})
    untagged = _instance("i-0a1b2c3d4e5f60008", tags={"env": "prod"})
    moved = _instance("i-0a1b2c3d4e5f60009", tags={"env": "prod"})
    asg = _asg(members=[stays, moved])
    config = _configure({"autoscaling_groups": True, "tag_keys": ["env"]})

    _complete(_run(action, config))
    prod = ("aws-tag", "env=prod")
    assert _memberships() == {
        (stays["host"], prod),
        (untagged["host"], prod),
        (moved["host"], prod),
        (stays["host"], ASG_KEY),
        (moved["host"], ASG_KEY),
    }

    _retag(untagged, {})  # the tag is removed
    _retag(moved, {"env": "staging"})  # the tag's value changes
    _end_edge(
        asg["manages"][moved["instance"]]
    )  # the host leaves the Auto Scaling group

    job = _complete(_run(action, config))

    assert _memberships() == {
        (stays["host"], prod),
        (stays["host"], ASG_KEY),
        (moved["host"], ("aws-tag", "env=staging")),
    }
    assert job.report["counts"]["component"]["memberships_ended"] == 3
    # Group nodes are kept, empty or not (req-aws-core-host-group-action-8).
    assert prod in _groups() and ASG_KEY in _groups()


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-6")
def test_a_source_turned_off_or_a_key_taken_out_ends_its_memberships(
    action: Any,
) -> None:
    host = _instance("i-0a1b2c3d4e5f60010", tags={"env": "prod", "tier": "web"})
    _asg(members=[host])
    config = _configure({"autoscaling_groups": True, "tag_keys": ["env", "tier"]})
    _complete(_run(action, config))
    assert len(_memberships()) == 3

    from tap_cares.services import update_run_configuration

    update_run_configuration(
        config.entity_id, settings={"autoscaling_groups": False, "tag_keys": ["tier"]}
    )
    _complete(_run(action, config))

    assert _memberships() == {(host["host"], ("aws-tag", "tier=web"))}


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-7")
def test_a_second_run_over_an_unchanged_grid_changes_nothing(action: Any) -> None:
    host = _instance("i-0a1b2c3d4e5f60011", tags={"env": "prod"})
    _asg(members=[host])
    config = _configure({"autoscaling_groups": True, "tag_keys": ["env"]})
    _complete(_run(action, config))
    before = (
        _membership_versions(),
        {k: g.entity.version for k, g in _groups().items()},
    )

    again = _complete(_run(action, config))

    assert (
        _membership_versions(),
        {k: g.entity.version for k, g in _groups().items()},
    ) == before
    assert again.report["counts"]["component"]["memberships_added"] == 0
    assert again.report["counts"]["component"]["memberships_ended"] == 0


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-5")
def test_an_instance_with_no_host_yet_makes_its_group_and_no_membership(
    action: Any,
) -> None:
    hostless = _instance("i-0a1b2c3d4e5f60012", tags={"env": "prod"}, host=False)
    _asg(members=[hostless])

    job = _complete(
        _run(action, _configure({"autoscaling_groups": True, "tag_keys": ["env"]}))
    )

    assert set(_groups()) == {ASG_KEY, ("aws-tag", "env=prod")}
    assert _memberships() == set()
    assert job.report["counts"]["component"]["instances_without_host"] == 1


# --- nothing unless declared ------------------------------------------------------------------------------------------


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-1")
def test_nothing_declared_writes_nothing(action: Any) -> None:
    host = _instance("i-0a1b2c3d4e5f60013", tags={"env": "prod"})
    _asg(members=[host])

    job = _complete(
        _run(action, _configure({"autoscaling_groups": False, "tag_keys": []}))
    )

    assert _groups() == {} and _memberships() == set()
    assert job.results_written == 0


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-1")
@pytest.mark.parametrize(
    "settings",
    [
        {"tag_keys": []},
        {"autoscaling_groups": True},
        {},
        {"autoscaling_groups": True, "tag_keys": [""]},
        {"autoscaling_groups": True, "tag_keys": [], "accounts": ["111111111111"]},
    ],
    ids=["no-autoscaling_groups", "no-tag_keys", "empty", "empty-key", "unknown-field"],
)
def test_a_missing_or_unknown_setting_is_refused(
    action: Any, settings: dict[str, Any]
) -> None:
    from tap_cares.services.run_configuration import RunConfigurationRefused

    with pytest.raises(RunConfigurationRefused):
        _configure(settings)


@on_the_grid
@pytest.mark.spec("req-aws-core-host-group-action-9")
def test_a_run_refuses_while_the_action_has_a_second_configuration(action: Any) -> None:
    host = _instance("i-0a1b2c3d4e5f60014", tags={"env": "prod"})
    first = _configure({"autoscaling_groups": False, "tag_keys": ["env"]})
    second = _configure({"autoscaling_groups": False, "tag_keys": []})

    job = _run(action, first)

    # Refused, nothing written, and the run record names both configurations (atc2, 2026-12-10, Q-HG2).
    assert job.status == "failed"
    failure = job.failure or ""
    assert "live configurations" in failure
    assert str(first.entity_id) in failure
    assert str(second.entity_id) in failure
    errors = job.report["diagnostics"]["error"]["entries"]
    [entry] = [e for e in errors if e["message_code"] == "MORE_THAN_ONE_CONFIGURATION"]
    assert entry["message_data"] == {
        "configuration": str(first.entity_id),
        "others": [str(second.entity_id)],
    }
    assert job.results_written == 0
    assert _groups() == {}
    assert _memberships() == set()
    assert host


def test_the_class_declares_every_choice_and_a_form_safe_schema() -> None:
    from tap_cares.run_configuration import check_declaration, form_safe_violations

    from tap_plugin.aws_core.actions.host_groups import CONFIG_SCHEMA, HostGroupsAction

    check_declaration(HostGroupsAction)
    assert form_safe_violations(CONFIG_SCHEMA) == []
    assert CONFIG_SCHEMA["required"] == ["autoscaling_groups", "tag_keys"]


@pytest.mark.spec("req-aws-core-host-group-action-10")
def test_the_collector_writes_no_host_group() -> None:
    """Only the action writes groups: nothing in the collector package names the group type or its membership edge."""
    from pathlib import Path

    from tap_plugin.aws_core import collectors

    named = [
        str(path)
        for path in Path(collectors.__file__).parent.rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".json", ".toml"}
        and (
            HOST_GROUP in (text := path.read_text(encoding="utf-8"))
            or MEMBER_OF in text
        )
    ]
    assert named == []
