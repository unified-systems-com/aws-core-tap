"""aws_core's own conventions for computing_core's generic host and host group keys (req-aws-core-host-keys).

George, 2026-12-10, via atc2 (Q25): "Q25 computing core stays aws agnostic, forever, generic groups can go in there,
but nothnig related to aws. full stop. rip out anything that was accidentally put in, put it in aws core."

Every account, region, group and tag here is invented.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tap_plugin.aws_core.host_keys import (
    AWS_AUTOSCALING_GROUP,
    AWS_EC2,
    AWS_EC2_INSTANCE_ID_PATTERN,
    AWS_HOST_GROUP_TYPES,
    AWS_TAG,
    aws_autoscaling_group_stable_id,
    aws_tag_group_stable_id,
    is_group_stable_id,
    split_aws_autoscaling_group_stable_id,
)

PACKAGE = Path(__file__).resolve().parent.parent


@pytest.mark.spec("req-aws-core-host-keys-1")
def test_the_conventions_are_spelled_once_here() -> None:
    assert AWS_EC2 == "aws-ec2"
    assert AWS_HOST_GROUP_TYPES == (AWS_AUTOSCALING_GROUP, AWS_TAG) == ("aws-autoscaling-group", "aws-tag")
    for instance_id in ("i-0a1b2c3d", "i-0abc1234def567890"):
        assert re.fullmatch(AWS_EC2_INSTANCE_ID_PATTERN, instance_id)
    for bad in ("0abc1234", "i-", "I-0ABC", "i-0abc 1"):
        assert not re.fullmatch(AWS_EC2_INSTANCE_ID_PATTERN, bad)


@pytest.mark.spec("req-aws-core-host-keys-2")
class TestAutoScalingGroupStableId:
    """``aws-autoscaling-group``: ``<account>:<region>:<name>``, split on the first two ``:`` (atc2 Q20b)."""

    @pytest.mark.parametrize(
        ("account", "region", "name"),
        [
            ("111111111111", "us-east-1", "example-app-asg"),
            ("111111111111", "us-gov-west-1", "example-app-asg"),
            ("111111111111", "cn-north-1", "example-app-asg"),
            ("111111111111", "us-east-1", "prod web (blue) #2"),
            ("111111111111", "us-east-1", "a:b::c:"),
            ("111111111111", "us-east-1", "line\nbreak"),
        ],
    )
    def test_the_id_round_trips_on_the_first_two_colons(self, account: str, region: str, name: str) -> None:
        stable_id = aws_autoscaling_group_stable_id(account, region, name)
        assert stable_id == f"{account}:{region}:{name}"
        assert split_aws_autoscaling_group_stable_id(stable_id) == (account, region, name)
        assert is_group_stable_id(AWS_AUTOSCALING_GROUP, stable_id)

    def test_one_name_in_two_accounts_or_two_regions_is_two_ids(self) -> None:
        ids = {
            aws_autoscaling_group_stable_id("111111111111", "us-east-1", "example-app-asg"),
            aws_autoscaling_group_stable_id("222222222222", "us-east-1", "example-app-asg"),
            aws_autoscaling_group_stable_id("111111111111", "us-west-2", "example-app-asg"),
        }
        assert len(ids) == 3

    @pytest.mark.parametrize(
        ("account", "region", "name"),
        [
            ("", "us-east-1", "example-app-asg"),
            ("12345", "us-east-1", "example-app-asg"),
            ("aws", "us-east-1", "example-app-asg"),
            ("111111111111", "", "example-app-asg"),
            ("111111111111", "US-EAST-1", "example-app-asg"),
            ("111111111111", "us:east-1", "example-app-asg"),
            ("111111111111", "us-east-1", ""),
        ],
    )
    def test_the_builder_refuses_what_would_not_read_back(self, account: str, region: str, name: str) -> None:
        with pytest.raises(ValueError):
            aws_autoscaling_group_stable_id(account, region, name)

    @pytest.mark.parametrize("bad", ["example-app-asg", "111111111111:us-east-1", "1:us-east-1:x", ":us-east-1:x"])
    def test_the_splitter_refuses_what_is_not_an_id(self, bad: str) -> None:
        with pytest.raises(ValueError):
            split_aws_autoscaling_group_stable_id(bad)

    @pytest.mark.parametrize(
        "bad",
        [
            (  # the retired ARN key
                "arn:aws:autoscaling:us-east-1:111111111111:autoScalingGroup:"
                "0f1e2d3c-4b5a-4978-8a9b-0c1d2e3f4a5b:autoScalingGroupName/example-app-asg"
            ),
            "example-app-asg",
            "12345:us-east-1:example-app-asg",
            "111111111111::example-app-asg",
            "111111111111:us-east-1:",
        ],
    )
    def test_the_shape_check_refuses_anything_else(self, bad: str) -> None:
        assert not is_group_stable_id(AWS_AUTOSCALING_GROUP, bad)


@pytest.mark.spec("req-aws-core-host-keys-3")
class TestAwsTagStableId:
    @pytest.mark.parametrize(
        ("key", "value", "expected"),
        [
            ("env", "prod", "env=prod"),
            ("team=a", "web", "team%3Da=web"),
            ("team", "a=web", "team=a=web"),
            ("50%", "x", "50%25=x"),
            ("a%3Db", "x", "a%253Db=x"),
            ("env", "", "env="),
        ],
    )
    def test_the_encoding(self, key: str, value: str, expected: str) -> None:
        assert aws_tag_group_stable_id(key, value) == expected
        assert is_group_stable_id(AWS_TAG, expected)

    def test_two_tags_that_join_alike_are_two_ids(self) -> None:
        assert aws_tag_group_stable_id("a=b", "c") != aws_tag_group_stable_id("a", "b=c")

    def test_an_empty_key_is_refused(self) -> None:
        with pytest.raises(ValueError):
            aws_tag_group_stable_id("", "x")

    @pytest.mark.parametrize("bad", ["env", "=prod", "50%=x", "a%41=x", "a%3=x"])
    def test_an_id_that_is_not_an_encoded_tag_is_refused(self, bad: str) -> None:
        assert not is_group_stable_id(AWS_TAG, bad)


@pytest.mark.spec("req-aws-core-host-keys-4")
def test_the_action_refuses_to_build_a_group_in_another_shape() -> None:
    from tap_plugin.aws_core.actions.host_groups import Group

    with pytest.raises(ValueError):
        Group(AWS_AUTOSCALING_GROUP, "example-app-asg", "example-app-asg")
    Group(AWS_AUTOSCALING_GROUP, "111111111111:us-east-1:example-app-asg", "example-app-asg")


def _aws_imports_from_computing_core(tree: ast.AST) -> list[str]:
    """Every name an ``import`` brings in from ``tap_plugin.computing_core`` that is about AWS: an ``AWS``/``aws``
    name, the group-type list that held AWS's, and the host group shape table that held AWS's patterns. (The host
    model's ``STABLE_ID_PATTERNS`` holds only the generic ``oci-digest`` shape, so it is not banned.)"""
    found = []
    for node in ast.walk(tree):
        module = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
        if not module.startswith("tap_plugin.computing_core"):
            continue
        for alias in node.names:
            name = alias.name
            if (
                name.lower().startswith("aws")
                or name == "HOST_GROUP_TYPES"
                or (name == "STABLE_ID_PATTERNS" and module.endswith("host_group"))
            ):
                found.append(f"{module}.{name}")
    return found


@pytest.mark.spec("req-aws-core-host-keys-5")
def test_no_module_imports_an_aws_name_from_computing_core() -> None:
    """computing_core stays AWS-agnostic (Q25): aws_core owns every AWS constant and helper and imports none."""
    offenders = {
        str(path.relative_to(PACKAGE)): names
        for path in sorted(PACKAGE.rglob("*.py"))
        if path.name != "test_host_keys.py"
        and (names := _aws_imports_from_computing_core(ast.parse(path.read_text(encoding="utf-8"))))
    }
    assert offenders == {}


@pytest.mark.spec("req-aws-core-host-keys-5")
def test_the_guard_catches_an_aws_import() -> None:
    caught = _aws_imports_from_computing_core(
        ast.parse(
            "from tap_plugin.computing_core.key_dimensions import AWS_EC2, HOST_TYPE\n"
            "from tap_plugin.computing_core.models.host_group import STABLE_ID_PATTERNS\n"
            "from tap_plugin.computing_core.models.host import STABLE_ID_PATTERNS as OCI_SHAPES\n"
            "def f():\n    from tap_plugin.computing_core.key_dimensions import aws_tag_group_stable_id\n"
        )
    )
    assert sorted(caught) == [
        "tap_plugin.computing_core.key_dimensions.AWS_EC2",
        "tap_plugin.computing_core.key_dimensions.aws_tag_group_stable_id",
        "tap_plugin.computing_core.models.host_group.STABLE_ID_PATTERNS",
    ]
