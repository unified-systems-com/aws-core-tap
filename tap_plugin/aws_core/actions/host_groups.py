"""HostGroupsAction: fill computing_core's host groups from what aws_core collected (req-aws-core-host-group-action).

One configurable action maps AWS onto computing_core's generic host group. Each source is declared in its
configuration, and nothing is mapped unless it is declared:

- ``autoscaling_groups: true`` makes one ``aws-autoscaling-group`` host group per Auto Scaling group, keyed
  ``<account>:<region>:<name>`` (aws_core's ``host_keys.aws_autoscaling_group_stable_id``; ``name`` the group's own
  name), from two sources that name the same group: an Auto Scaling group aws_core collected (its ARN gives the
  account, region and name) with a membership for each instance it manages (``MANAGES_EC2_INSTANCE__aws_core``), and
  an EC2 instance's own ``aws:autoscaling:groupName`` tag, read with the instance's own account and region
  (its ``aws.account`` and ``aws.region`` dimensions). An instance in both is one membership of one group. An
  instance whose account or region cannot be read joins no group from its tag and is counted, never guessed;
- each key in ``tag_keys`` makes one ``aws-tag`` host group per value an EC2 instance carries for it, ONE group across
  every AWS account (``stable_id`` ``<encoded Key>=<Value>``, ``name`` ``<Key>=<Value>``), and a membership for each
  instance carrying that pair.

A membership is ``<host> MEMBER_OF_HOST_GROUP__computing_core <host_group>``, where the host is the one the instance
represents (``<aws_ec2_instance> REPRESENTS_HOST__aws_core <host>``). An instance with no host yet has no membership:
the next run after its host is written adds it.

**Stale memberships end on the next run.** The action reads every membership into a group of its two types, works out
what should exist, and removes the difference in a GRIFT ``deletes`` section, each removal conditional on the version
it read (req-tap-cares-action-writes, "Safe to run again"; ``-writes-3``: core retires nothing on an action's behalf).
So a host that leaves an Auto Scaling group, an instance whose tag is removed or changed, a group that no longer
exists, a tag key taken out of ``tag_keys`` and ``autoscaling_groups`` turned off all end their memberships on the
next run, with no stale membership left (SAV-2 V5).

**Group nodes are kept.** A group with no members is not removed. A host profile attaches to its group
(stackarmor_vdr's ``PROFILES_HOST_GROUP``); removing a group while an Auto Scaling group is scaled to zero or its
instances are being replaced would end the profile's edge with it, and the next host launched into the group would
be scored with no profile (SAV-2 V3). An empty group holds no membership, so nothing is scored from it.

**What it owns** (atc2, 2026-12-10, Q-HG3). aws_core is the sole writer of the ``aws-autoscaling-group`` and
``aws-tag`` group types, and this action owns every membership into them. The membership edge carries no properties,
so it cannot be marked with the configuration that wrote it (req-tap-cares-action-writes, "An action knows which
persistent results are its own"); its ownership is the group type instead.

**One configuration** (atc2, 2026-12-10, Q-HG2). One configuration declares both sources. Two would each remove the
other's memberships, so a run refuses, writing nothing, while the action has more than one live configuration, and
its failure names both.

It reads the grid and writes the grid only: no secret, no outbound call, no file.

Ruled by George, 2026-12-10 (stackarmor_vdr critical path, handoffs/2026-12-10-stackarmor-vdr/RULING.md):
"Q12: let's make it a configurable action in aws_core" and "Q15 recommendation 1, across accounts". The instance tag
as a second source, and the re-key: George, verbatim, "20: yes - aws:autoscaling:groupName, b re-key, c one setting"
(aws-core-tap#347). He chose option a of atc2 Q20 ("the source is the ``aws:autoscaling:groupName`` tag on each EC2
instance"), option b ("re-key ASG groups by ``<account>:<region>:<name>`` so the tag and a collected ASG are one
group") and option c ("one setting covering both sources (``autoscaling_groups: true`` means collected membership or
the instance tag)"); the quoted option text is atc2's. A group keyed by its ARN under v0.10.7 is re-keyed, not
migrated: it keeps no membership after the next run, and is kept as an empty node.

Spec: specs/spec-aws-core-v0.md (req-aws-core-host-group-action); SAV-2 stackarmor-vdr-tap#61.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, ClassVar

from tap_cares.actions import NO_SECRETS, NO_SELF_TEST, ActionBase
from tap_plugin.aws_core.host_keys import (
    AWS_AUTOSCALING_GROUP,
    AWS_HOST_GROUP_TYPES,
    AWS_TAG,
    aws_autoscaling_group_stable_id,
    aws_tag_group_stable_id,
    is_group_stable_id,
)
from tap_plugin.computing_core.key_dimensions import HOST_GROUP_TYPE

#: The registry key's short half; the action is ``aws_core:host_groups``.
ACTION_KEY = "host_groups"

EC2_INSTANCE = "aws_core__aws_ec2_instance"
AUTO_SCALING_GROUP = "aws_core__aws_autoscaling_auto_scaling_group"
HOST = "computing_core__host"
HOST_GROUP = "computing_core__host_group"
MANAGES_EC2_INSTANCE = "MANAGES_EC2_INSTANCE__aws_core"
REPRESENTS_HOST = "REPRESENTS_HOST__aws_core"
MEMBER_OF_HOST_GROUP = "MEMBER_OF_HOST_GROUP__computing_core"

#: The two group types this action fills, and so the memberships it owns.
OWNED_GROUP_TYPES: frozenset[str] = frozenset(AWS_HOST_GROUP_TYPES)

BATCH_SOURCE = "plugins.aws_core.actions.host_groups"
#: Report call-site tokens (4 hex, the run report's diagnostic site).
_SITE_INSTANCE_WITHOUT_HOST = "0b40"
_SITE_AUTOSCALING_GROUP_UNKEYED = "affc"
_SITE_AUTOSCALING_TAG_UNKEYED = "5e17"
_SITE_MORE_THAN_ONE_CONFIGURATION = "acd3"
#: Why a membership is removed: the grid no longer says the host is in the group (tap_grid DELETE_REASONS).
REMOVAL_REASON = "dropped_from_observation"

#: The tag AWS itself puts on every instance an Auto Scaling group launches: the group's name.
AUTOSCALING_GROUP_NAME_TAG = "aws:autoscaling:groupName"
#: The instance dimensions the collector stamps with the account that owns it and the region it was listed in.
ACCOUNT_DIMENSION = "aws.account"
REGION_DIMENSION = "aws.region"

#: An Auto Scaling group's ARN, as AWS documents it, naming its region, account and name:
#: ``arn:<partition>:autoscaling:<region>:<account>:autoScalingGroup:<uuid>:autoScalingGroupName/<name>``. The name may
#: hold any character AWS allows, so it is any non-empty text, matched across line breaks.
_ASG_ARN = re.compile(
    r"(?s)arn:aws[a-z-]*:autoscaling:(?P<region>[a-z0-9-]+):(?P<account>[0-9]{12}):autoScalingGroup:"
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r":autoScalingGroupName/(?P<name>.+)"
)

SCHEMA_ID = "https://unified-systems-com.github.io/aws-core-tap/schemas/host_groups_action.schema.json"

CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": SCHEMA_ID,
    "title": "AWS host groups action (settings)",
    "description": (
        "Which AWS sources fill computing_core's host groups (req-aws-core-host-group-action). Every setting is "
        "required and nothing is mapped unless it is declared: false and [] map nothing."
    ),
    "type": "object",
    "additionalProperties": False,
    "required": ["autoscaling_groups", "tag_keys"],
    "properties": {
        "autoscaling_groups": {
            "title": "Auto Scaling groups",
            "description": (
                "true: one aws-autoscaling-group host group per Auto Scaling group, keyed account:region:name, "
                "holding the hosts of the instances it manages or that carry its aws:autoscaling:groupName tag. "
                "false: none, and any such membership is ended on the next run."
            ),
            "type": "boolean",
        },
        "tag_keys": {
            "title": "Tag keys",
            "description": (
                "The EC2 tag keys that declare host groups, matched exactly (AWS tag keys are case-sensitive). Each "
                "Key=Value an instance carries is one aws-tag host group across every AWS account. A key taken out of "
                "the list ends its groups' memberships on the next run. [] declares none."
            ),
            "type": "array",
            "uniqueItems": True,
            "items": {"type": "string", "minLength": 1},
        },
    },
}


class MoreThanOneConfiguration(RuntimeError):
    """The action has more than one live configuration; each would remove the other's memberships."""


@dataclass(frozen=True)
class Group:
    """A host group the configuration says should exist: its type, ``stable_id`` and display name."""

    group_type: str
    stable_id: str
    name: str

    def __post_init__(self) -> None:
        # aws_core's own convention is the only shape check an AWS group gets (computing_core is AWS-agnostic, Q25):
        # a key the builders produced in another shape is a defect here, so the run fails rather than writing it.
        if not is_group_stable_id(self.group_type, self.stable_id):
            raise ValueError(f"{self.stable_id!r} is not an {self.group_type} stable_id (req-aws-core-host-keys-4)")

    @property
    def key(self) -> tuple[str, str]:
        return (self.group_type, self.stable_id)


@dataclass
class Plan:
    """What one run works out: the groups that should exist and which hosts should be in each."""

    groups: dict[tuple[str, str], Group] = field(default_factory=dict)
    #: (host entity id, group key) for every membership that should exist.
    memberships: set[tuple[str, tuple[str, str]]] = field(default_factory=set)
    #: Instances a source names that represent no host yet, so make no membership.
    instances_without_host: set[str] = field(default_factory=set)
    #: Auto Scaling groups skipped because their ARN is missing or not an Auto Scaling group ARN.
    unkeyed_autoscaling_groups: set[str] = field(default_factory=set)
    #: Instances carrying ``aws:autoscaling:groupName`` whose account or region cannot be read, so join no group from
    #: the tag (never guessed).
    unkeyed_autoscaling_tag_instances: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class HeldGroup:
    entity_id: str
    key: tuple[str, str]
    name: str


@dataclass(frozen=True)
class HeldMembership:
    entity_id: str
    version: int
    host_id: str
    group_key: tuple[str, str]


class HostGroupsAction(ActionBase):
    """Fill every aws-autoscaling-group and aws-tag host group from the grid, and end memberships no longer true.

    TAP-IMPLEMENTS: req-aws-core-host-group-action (derivation) — the configurable aws_core action of George's Q12
        and Q15 rulings: declared sources only, ASG and tag groups, memberships through REPRESENTS_HOST, and stale
        memberships removed by name on the next run.
    """

    ACTION_VERSION: ClassVar[int] = 1
    # A run reads the EC2 instances, Auto Scaling groups and memberships on the grid and writes one batch.
    # George approved atc2 Q16 (30 minutes), 2026-12-10, RULING.md ("Q16 approved."); to be re-sized from a measured
    # run on the X1 proof stack.
    DEADLINE: ClassVar[timedelta] = timedelta(minutes=30)
    CONFIG_SCHEMA: ClassVar[dict[str, Any]] = CONFIG_SCHEMA
    CONFIG_SCHEMA_VERSION: ClassVar[int] = 1
    SECRETS: ClassVar[Any] = NO_SECRETS
    SELF_TEST: ClassVar[Any] = NO_SELF_TEST
    # One run at a time: two would race for the same memberships. A second configuration is refused at run start.
    OVERLAP_WITHIN_CONFIGURATION: ClassVar[bool] = False
    OVERLAP_ACROSS_CONFIGURATIONS: ClassVar[bool] = False

    def act(self, ctx: Any) -> None:
        from tap_cares.run_report import Scope

        configuration_id = str(self.config.run_configuration_entity_id)
        scope = Scope("run_configuration", configuration_id)
        ctx.report.declare_scopes([scope])

        others = other_live_configurations(
            self.config.action_entity_id, self.config.run_configuration_entity_id
        )
        if others:
            message = (
                f"aws_core:{ACTION_KEY} has {len(others) + 1} live configurations ({configuration_id} and "
                f"{', '.join(sorted(others))}); it owns every aws-autoscaling-group and aws-tag membership, so two "
                "configurations would each end the other's. Keep one (req-aws-core-host-group-action-9)."
            )
            ctx.report.error(
                _SITE_MORE_THAN_ONE_CONFIGURATION,
                "MORE_THAN_ONE_CONFIGURATION",
                message,
                message_data={
                    "configuration": configuration_id,
                    "others": sorted(others),
                },
            )
            raise MoreThanOneConfiguration(message)

        settings = self.config.settings
        autoscaling_groups = settings["autoscaling_groups"]
        tag_keys = list(settings["tag_keys"])

        plan = plan_from_grid(autoscaling_groups=autoscaling_groups, tag_keys=tag_keys)
        held_groups, held_memberships = read_held()
        document, written = build_document(plan, held_groups, held_memberships)
        if document is not None:
            ctx.submit_grift(document)

        for label, value in (
            ("groups", len(plan.groups)),
            ("groups_created", written["groups_created"]),
            ("memberships", len(plan.memberships)),
            ("memberships_added", written["memberships_added"]),
            ("memberships_ended", written["memberships_ended"]),
            ("instances_without_host", len(plan.instances_without_host)),
            ("autoscaling_tag_instances_unkeyed", len(plan.unkeyed_autoscaling_tag_instances)),
        ):
            ctx.report.count(label, value)
        if plan.instances_without_host:
            ctx.report.info(
                _SITE_INSTANCE_WITHOUT_HOST,
                "INSTANCE_WITHOUT_HOST",
                f"{len(plan.instances_without_host)} EC2 instance(s) in a declared group represent no host yet, so "
                "have no membership; a later run adds it once aws_core has written the host.",
            )
        if plan.unkeyed_autoscaling_groups:
            ctx.report.warn(
                _SITE_AUTOSCALING_GROUP_UNKEYED,
                "AUTOSCALING_GROUP_UNKEYED",
                f"{len(plan.unkeyed_autoscaling_groups)} Auto Scaling group(s) carry no Auto Scaling group ARN, so "
                "make no host group.",
                message_data={"entity_ids": sorted(plan.unkeyed_autoscaling_groups)},
            )
        if plan.unkeyed_autoscaling_tag_instances:
            ctx.report.warn(
                _SITE_AUTOSCALING_TAG_UNKEYED,
                "AUTOSCALING_TAG_UNKEYED",
                f"{len(plan.unkeyed_autoscaling_tag_instances)} EC2 instance(s) carry {AUTOSCALING_GROUP_NAME_TAG} but "
                "their account or region cannot be read, so join no Auto Scaling host group from the tag.",
                message_data={"entity_ids": sorted(plan.unkeyed_autoscaling_tag_instances)},
            )
        ctx.report.scope_done(scope, "complete")
        ctx.report.set_summary(
            f"aws_core host groups: {len(plan.groups)} group(s), {len(plan.memberships)} membership(s); "
            f"{written['memberships_added']} added, {written['memberships_ended']} ended."
        )


# ---------------------------------------------------------------------------------------------------------------------
# Reading the grid
# ---------------------------------------------------------------------------------------------------------------------


def _read(query: str) -> dict[str, Any]:
    """One Gryphon read as the action actor: the grid's own read path (req-tap-cares-action-context)."""
    from tap_grid.gryphon.executor import execute_gryphon_raw

    return execute_gryphon_raw(query, {}, layer="full")


def _nodes_by_id(
    envelope: Mapping[str, Any], entity_type: str
) -> dict[str, dict[str, Any]]:
    return {
        n["entity_id"]: n
        for n in envelope.get("nodes") or []
        if n.get("entity_type") == entity_type
    }


def _edges(envelope: Mapping[str, Any], edge_type: str) -> list[dict[str, Any]]:
    return [
        e
        for e in envelope.get("edges") or []
        if (e.get("data") or {}).get("edge_type") == edge_type
    ]


def _group_type(node: Mapping[str, Any]) -> str | None:
    value = (node.get("dimensions") or {}).get(HOST_GROUP_TYPE)
    return value if isinstance(value, str) else None


def hosts_by_instance() -> tuple[dict[str, set[str]], dict[str, dict[str, Any]]]:
    """``{instance entity id: {host entity id}}`` over REPRESENTS_HOST, and every EC2 instance node by id."""
    instances = _nodes_by_id(_read(f"MATCH (i:{EC2_INSTANCE}) RETURN i"), EC2_INSTANCE)
    hosts: dict[str, set[str]] = {}
    for edge in _edges(
        _read(
            f"MATCH (i:{EC2_INSTANCE})-[r:{REPRESENTS_HOST}]->(h:{HOST}) RETURN i, r, h"
        ),
        REPRESENTS_HOST,
    ):
        data = edge["data"]
        hosts.setdefault(data["from_entity_id"], set()).add(data["to_entity_id"])
    return hosts, instances


def autoscaling_group_from_arn(arn: str) -> Group | None:
    """The ``aws-autoscaling-group`` host group an Auto Scaling group's ARN names, or None for anything else."""
    match = _ASG_ARN.fullmatch(arn)
    if match is None:
        return None
    return _autoscaling_group(match["account"], match["region"], match["name"])


def autoscaling_group_from_tag(node: Mapping[str, Any]) -> tuple[Group | None, bool]:
    """``(group, tagged)`` for an EC2 instance node: the group its ``aws:autoscaling:groupName`` tag names, read with
    the instance's own account and region, and whether it carries the tag at all.

    A tagged instance whose ``aws.account`` or ``aws.region`` is missing or not an account id and region code gives
    ``(None, True)``: no group, and the caller counts it. Nothing is guessed.
    """
    tags = (node.get("data") or {}).get("tags") or {}
    name = tags.get(AUTOSCALING_GROUP_NAME_TAG) if isinstance(tags, Mapping) else None
    if not isinstance(name, str) or not name:
        return None, False
    dimensions = node.get("dimensions") or {}
    account = dimensions.get(ACCOUNT_DIMENSION)
    region = dimensions.get(REGION_DIMENSION)
    if not isinstance(account, str) or not isinstance(region, str):
        return None, True
    return _autoscaling_group(account, region, name), True


def _autoscaling_group(account: str, region: str, name: str) -> Group | None:
    try:
        stable_id = aws_autoscaling_group_stable_id(account, region, name)
    except ValueError:
        return None
    return Group(AWS_AUTOSCALING_GROUP, stable_id, _clamped_name(name))


def _clamped_name(text: str) -> str:
    """``text`` cut to what both the group's ``name`` column and ``Entity.name`` hold (req-tap-cares-action-writes)."""
    from tap_grid.models import Entity, clamp_to_fields
    from tap_plugin.computing_core.models.host_group import HostGroup

    return clamp_to_fields(text, (HostGroup, "name"), (Entity, "name"))


def plan_from_grid(*, autoscaling_groups: bool, tag_keys: Iterable[str]) -> Plan:
    """The groups and memberships the declared sources say should exist, read from the grid now."""
    plan = Plan()
    keys = list(tag_keys)
    if not autoscaling_groups and not keys:
        return plan
    hosts, instances = hosts_by_instance()

    def join(instance_id: str, group: Group) -> None:
        plan.groups.setdefault(group.key, group)
        members = hosts.get(instance_id)
        if not members:
            plan.instances_without_host.add(instance_id)
            return
        for host_id in members:
            plan.memberships.add((host_id, group.key))

    if autoscaling_groups:
        groups: dict[str, Group] = {}
        for asg_id, node in _nodes_by_id(
            _read(f"MATCH (a:{AUTO_SCALING_GROUP}) RETURN a"), AUTO_SCALING_GROUP
        ).items():
            arn = str((node.get("data") or {}).get("auto_scaling_group_arn") or "")
            group = autoscaling_group_from_arn(arn)
            if group is None:
                plan.unkeyed_autoscaling_groups.add(asg_id)
                continue
            groups[asg_id] = group
            plan.groups.setdefault(group.key, group)
        managed = _read(
            f"MATCH (a:{AUTO_SCALING_GROUP})-[m:{MANAGES_EC2_INSTANCE}]->(i:{EC2_INSTANCE}) RETURN a, m, i"
        )
        for edge in _edges(managed, MANAGES_EC2_INSTANCE):
            data = edge["data"]
            group = groups.get(data["from_entity_id"])
            if group is not None:
                join(data["to_entity_id"], group)
        # The second source: the instance's own aws:autoscaling:groupName tag names the same group (atc2 Q20a, b).
        for instance_id, node in instances.items():
            group, tagged = autoscaling_group_from_tag(node)
            if group is not None:
                join(instance_id, group)
            elif tagged:
                plan.unkeyed_autoscaling_tag_instances.add(instance_id)

    for instance_id, node in instances.items():
        tags = (node.get("data") or {}).get("tags") or {}
        if not isinstance(tags, Mapping):
            continue
        for key in keys:
            value = tags.get(key)
            if not isinstance(value, str):
                continue
            join(
                instance_id,
                Group(
                    AWS_TAG,
                    aws_tag_group_stable_id(key, value),
                    _clamped_name(f"{key}={value}"),
                ),
            )
    return plan


def read_held() -> tuple[dict[str, HeldGroup], list[HeldMembership]]:
    """Every live group of the two owned types by entity id, and every membership into one of them."""
    groups: dict[str, HeldGroup] = {}
    for entity_id, node in _nodes_by_id(
        _read(f"MATCH (g:{HOST_GROUP}) RETURN g"), HOST_GROUP
    ).items():
        group_type = _group_type(node)
        if group_type in OWNED_GROUP_TYPES:
            stable_id = str((node.get("data") or {}).get("stable_id") or "")
            groups[entity_id] = HeldGroup(
                entity_id, (group_type, stable_id), str(node.get("name") or "")
            )
    memberships = []
    held = _read(
        f"MATCH (h:{HOST})-[m:{MEMBER_OF_HOST_GROUP}]->(g:{HOST_GROUP}) RETURN h, m, g"
    )
    for edge in _edges(held, MEMBER_OF_HOST_GROUP):
        data = edge["data"]
        group = groups.get(data["to_entity_id"])
        if group is not None:
            memberships.append(
                HeldMembership(
                    edge["entity_id"],
                    int(edge["version"]),
                    data["from_entity_id"],
                    group.key,
                )
            )
    return groups, memberships


def other_live_configurations(
    action_entity_id: uuid.UUID, configuration_entity_id: uuid.UUID
) -> set[str]:
    """The live run configurations of this action other than ``configuration_entity_id``."""
    from tap_grid.models import Edge

    rows = Edge.objects.filter(
        edge_type="CONFIGURES",
        to_entity_id=action_entity_id,
        entity__deleted_at__isnull=True,
        from_entity__deleted_at__isnull=True,
    ).values_list("from_entity_id", flat=True)
    return {str(row) for row in rows if row != configuration_entity_id}


# ---------------------------------------------------------------------------------------------------------------------
# Writing the difference
# ---------------------------------------------------------------------------------------------------------------------


def _group_ref(key: tuple[str, str]) -> str:
    return f"{HOST_GROUP}:{key[0]}:{key[1]}"


def build_document(
    plan: Plan,
    held_groups: Mapping[str, HeldGroup],
    held_memberships: Iterable[HeldMembership],
) -> tuple[dict[str, Any] | None, dict[str, int]]:
    """One GRIFT document holding the difference between the plan and the grid, or None when there is none.

    New groups are named by a batch ref with their natural key, so the import finds or creates each. A group
    already held is not rewritten. A membership already held is left as it is; a new one is written; a held one
    the plan does not contain is removed, conditional on the version read (req-tap-cares-action-writes-5).
    """
    group_ids = {group.key: entity_id for entity_id, group in held_groups.items()}
    nodes: list[dict[str, Any]] = []
    for key, group in sorted(plan.groups.items()):
        if key in group_ids:
            continue
        nodes.append(
            {
                "entity": {
                    "ref": _group_ref(key),
                    "entity_type": HOST_GROUP,
                    "name": group.name,
                    "dimensions": {HOST_GROUP_TYPE: group.group_type},
                },
                "node": {"stable_id": group.stable_id, "name": group.name},
            }
        )

    held: dict[tuple[str, tuple[str, str]], list[HeldMembership]] = {}
    for membership in held_memberships:
        held.setdefault((membership.host_id, membership.group_key), []).append(
            membership
        )

    edges: list[dict[str, Any]] = []
    for host_id, key in sorted(plan.memberships - held.keys()):
        target: dict[str, Any] = (
            {"to_entity_id": group_ids[key]}
            if key in group_ids
            else {"to_ref": _group_ref(key)}
        )
        edges.append(
            {
                "entity": {
                    "ref": f"{MEMBER_OF_HOST_GROUP}:{host_id}:{key[0]}:{key[1]}",
                    "entity_type": "edge",
                    "dimensions": {},
                },
                "edge": {
                    "from_entity_id": host_id,
                    **target,
                    "edge_type": MEMBER_OF_HOST_GROUP,
                    "properties": {},
                },
            }
        )

    removals = [
        {
            "entity_id": membership.entity_id,
            "entity_type": "edge",
            "reason": REMOVAL_REASON,
            "entity_expected_version": membership.version,
        }
        for pair, memberships in sorted(held.items())
        for membership in memberships
        if pair not in plan.memberships
    ]

    written = {
        "groups_created": len(nodes),
        "memberships_added": len(edges),
        "memberships_ended": len(removals),
    }
    if not nodes and not edges and not removals:
        return None, written
    return _document(nodes, edges, removals), written


def _document(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    removals: list[dict[str, Any]],
) -> dict[str, Any]:
    from tap_grid.grift.upgrade import build_header

    name = "aws_core host groups action"
    batch: dict[str, Any] = {
        "batch_entity": {
            "entity_id": str(uuid.uuid7()),
            "entity_type": "batch",
            "name": name,
            "dimensions": {},
        },
        "batch_node": {
            "source": BATCH_SOURCE,
            "name": name,
            "description": "One run of aws_core:host_groups: the host groups and memberships it adds and ends.",
        },
        "nodes": nodes,
        "edges": edges,
    }
    if removals:
        # A membership already gone (its host or group removed since the read) is not an error: it is what the
        # removal wanted. A stale version still rejects the batch whole (entity_expected_version).
        batch["deletes"] = {
            "on_missing": "ignore",
            "on_tombstoned": "ignore",
            "edges": removals,
            "nodes": [],
        }
    document: dict[str, Any] = {"metadata": {}, "_reserved": {}, "batches": [batch]}
    document["metadata"] = build_header(document)
    return document
