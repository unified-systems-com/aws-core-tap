"""aws_core's own conventions for computing_core's generic host and host group keys.

computing_core declares the generic identities: ``host`` keyed ``(tap.computing.host_type, stable_id)`` and
``host_group`` keyed ``(tap.computing.host_group_type, stable_id)``, each type an OPEN dimension. Which values AWS
uses, and what shape their ``stable_id`` has, are AWS facts, so they live here, in aws_core, and nowhere in
computing_core. George, 2026-12-10, via atc2 (Q25): "Q25 computing core stays aws agnostic, forever, generic groups
can go in there, but nothnig related to aws. full stop. rip out anything that was accidentally put in, put it in aws
core."

The three conventions (spec: ``req-aws-core-host-keys``):

- ``aws-ec2`` host type: ``stable_id`` is the EC2 instance id as AWS returns it (``i-`` then hex).
- ``aws-autoscaling-group`` host group type: ``stable_id`` is ``<account>:<region>:<name>``, split on its first two
  ``:`` (``aws_autoscaling_group_stable_id``). George chose option b of atc2 Q20 ("re-key ASG groups by
  ``<account>:<region>:<name>`` so the tag and a collected ASG are one group", atc2's option text).
- ``aws-tag`` host group type: ``stable_id`` is ``<encoded Key>=<Value>`` (``aws_tag_group_stable_id``), ONE group
  across every AWS account (George, Q15: "Q15 recommendation 1, across accounts").

This module imports nothing from computing_core, so it holds no generic name either.
"""

from __future__ import annotations

import re
from typing import Final

#: The ``tap.computing.host_type`` value of a host that is an EC2 instance; ``stable_id`` is its instance id.
AWS_EC2: Final[str] = "aws-ec2"
#: An EC2 instance id as AWS returns it: ``i-`` then lowercase hex (8 digits for older instances, 17 today).
AWS_EC2_INSTANCE_ID_PATTERN: Final[str] = r"i-[0-9a-f]+"

#: The ``tap.computing.host_group_type`` value of an AWS Auto Scaling group.
AWS_AUTOSCALING_GROUP: Final[str] = "aws-autoscaling-group"
#: The ``tap.computing.host_group_type`` value of a group one AWS tag ``Key=Value`` declares.
AWS_TAG: Final[str] = "aws-tag"
#: Every host group type aws_core writes, and so every membership its host groups action owns.
AWS_HOST_GROUP_TYPES: Final[tuple[str, ...]] = (AWS_AUTOSCALING_GROUP, AWS_TAG)

#: An AWS account id as an ``aws-autoscaling-group`` id spells it: twelve digits.
AWS_ACCOUNT_ID_PATTERN: Final[str] = r"[0-9]{12}"
#: An AWS region code (``us-east-1``, ``us-gov-west-1``): it holds no ``:``, so an ``aws-autoscaling-group`` id's
#: first two ``:`` are its separators.
AWS_REGION_CODE_PATTERN: Final[str] = r"[a-z0-9-]+"

#: The shape of ``stable_id`` for each host group type aws_core writes. The action checks every key it builds
#: against these before it writes (req-aws-core-host-keys-4): computing_core no longer checks an AWS shape.
#: The Auto Scaling group name and the tag value may hold any character AWS allows, line breaks included.
GROUP_STABLE_ID_PATTERNS: Final[dict[str, str]] = {
    AWS_AUTOSCALING_GROUP: rf"(?s){AWS_ACCOUNT_ID_PATTERN}:{AWS_REGION_CODE_PATTERN}:.+",
    AWS_TAG: r"(?s)(?:[^=%]|%25|%3D)+=.*",
}


def aws_autoscaling_group_stable_id(account: str, region: str, name: str) -> str:
    """The ``stable_id`` of the ``aws-autoscaling-group`` host group for Auto Scaling group ``name``.

    ``<account>:<region>:<name>``: the 12-digit account id, the region code and the group's name as written. AWS
    makes a group name unique within one account and region, so the id names one group, and every source that knows
    those three (the group's own ARN, or an instance's ``aws:autoscaling:groupName`` tag read with the instance's
    account and region) builds the same id. The account is digits and the region code holds no ``:``, so the id
    splits on its first two ``:`` and a name holding ``:`` is kept whole. A value that would not read back is
    refused, never guessed.
    """
    if not re.fullmatch(AWS_ACCOUNT_ID_PATTERN, account):
        raise ValueError(f"an AWS account id is twelve digits, not {account!r}")
    if not re.fullmatch(AWS_REGION_CODE_PATTERN, region):
        raise ValueError(f"an AWS region code is lowercase letters, digits and '-', not {region!r}")
    if not name:
        raise ValueError("an Auto Scaling group name is never empty")
    return f"{account}:{region}:{name}"


def split_aws_autoscaling_group_stable_id(stable_id: str) -> tuple[str, str, str]:
    """``(account, region, name)`` from an ``aws-autoscaling-group`` id, split on its first two ``:`` only."""
    parts = stable_id.split(":", 2)
    if len(parts) != 3:
        raise ValueError(f"an aws-autoscaling-group id is <account>:<region>:<name>, not {stable_id!r}")
    account, region, name = parts
    aws_autoscaling_group_stable_id(account, region, name)  # refuses a part the builder would not take
    return account, region, name


def aws_tag_group_stable_id(key: str, value: str) -> str:
    """The ``stable_id`` of the ``aws-tag`` host group that tag ``key``/``value`` declares.

    ``<Key>=<Value>``, with ``%`` written ``%25`` and ``=`` written ``%3D`` in the KEY only (``%`` first, so an
    encoded key never reads back as another). An AWS tag key may itself contain ``=``; once the key is encoded, the
    first literal ``=`` is the separator, so the id is unambiguous. The value is kept as written.
    ``aws_tag_group_stable_id("team=a", "web")`` is ``"team%3Da=web"``. The group's ``name`` is ``<Key>=<Value>``
    as written, unencoded, for display.
    """
    if not key:
        raise ValueError("an AWS tag key is never empty")
    return f"{key.replace('%', '%25').replace('=', '%3D')}={value}"


def is_group_stable_id(group_type: str, stable_id: str) -> bool:
    """Whether ``stable_id`` has the shape aws_core's convention fixes for ``group_type`` (an AWS group type)."""
    return re.fullmatch(GROUP_STABLE_ID_PATTERNS[group_type], stable_id) is not None
