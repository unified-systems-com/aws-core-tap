"""Edge value transforms + registry population for the boto3 collector.

Spec: plugins/aws_core/specs/spec-aws-core-collector-v0.md
(req-aws-collector-edges — derived edge keys).

An edge ``transform`` maps the raw extracted value to the *target's natural
key* so the edge names its target by identity with no cross-resource lookup
(core finds the target's row by that key, ``req-aws-collector-identity``). Transforms are pure (value in, key out) and registered here — code is
never loaded from manifest data (``req-aws-collector-source-3``).

A transform returns ``None`` when the value is not a valid target of this
edge (e.g. a CloudFront origin that is not an S3 bucket); the edge pass drops
``None`` so no bogus edge is fabricated.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import partial
from typing import Any

from .edges import TransformRegistry
from .iam_trust import account_of_iam_arn
from .partition import PARTITION_AWS, PARTITION_RE, build_arn, parse_arn

# CloudFront S3 origin DomainName forms, all ending amazonaws.com (amazonaws.com.cn in the China
# partition; CloudFront itself does not exist in GovCloud, so a GovCloud run never reaches this):
#   bucket.s3.amazonaws.com
#   bucket.s3.us-east-1.amazonaws.com
#   bucket.s3-us-east-1.amazonaws.com
#   bucket.s3-website-us-east-1.amazonaws.com
#   bucket.s3-website.us-east-1.amazonaws.com
# The bucket is everything before the first ``.s3`` segment. A non-S3 origin
# (ALB, API Gateway, custom) does not match -> None (no edge).
# Segment content is [a-z0-9] WITHOUT the dash: every '-' acts as a separator starting a
# new segment instead of being ambiguous between separator and content. Same strings
# accepted ("s3-website-us-east-1" is just more, shorter segments), but the regex is
# linear — the old `(?:[.-][a-z0-9-]+)*` backtracked polynomially on crafted non-matching
# input (CodeQL py/redos).
_S3_ORIGIN_RE = re.compile(
    r"^(?P<bucket>[^/]+?)\.s3(?:[.-][a-z0-9]+)*\.amazonaws\.com(?:\.cn)?$",
    re.IGNORECASE,
)


def s3_bucket_name_from_origin_domain(value: object, *, partition: str = PARTITION_AWS) -> str | None:
    """A CloudFront origin DomainName -> the target S3 bucket's natural key.

    The S3 bucket natural key is its ARN, which is derivable from the name
    and the run's partition alone (``arn:<partition>:s3:::<bucket>`` — no
    account/region), so this stays a pure transform and the edge resolves by
    identity. ``partition`` is bound by ``build_transform_registry``.
    """
    if not isinstance(value, str):
        return None
    match = _S3_ORIGIN_RE.match(value.strip())
    if not match:
        return None
    return build_arn(partition, "s3", "", "", match.group("bucket"))


# A full KMS key ARN: arn:<partition>:kms:<region>:<acct>:key/<key-id>, any partition (a GovCloud
# key is arn:aws-us-gov:kms:...). Aliases (alias/...) and bare key ids don't match — see
# kms_key_arn_or_none.
_KMS_KEY_ARN_RE = re.compile(rf"^arn:{PARTITION_RE}:kms:[a-z0-9-]+:\d{{12}}:key/[0-9a-fA-F-]+$")


def kms_key_arn_or_none(value: object) -> str | None:
    """A KMS key reference -> the target key's natural key (its ARN), or None.

    AWS surfaces key references in three forms — full key ARN, bare key id,
    alias name. Only the full ARN equals the ``aws_kms_key`` natural key
    without an account/region join, so anything else drops (no bogus edge).
    """
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    return candidate if _KMS_KEY_ARN_RE.match(candidate) else None


_S3_ARN_PREFIX_RE = re.compile(rf"^arn:{PARTITION_RE}:s3:::")


def s3_bucket_arn_from_name(value: object, *, partition: str = PARTITION_AWS) -> str | None:
    """A bare S3 bucket name -> the bucket's natural key (its ARN).

    Like ``s3_bucket_name_from_origin_domain``, the S3 ARN is derivable from
    the name and the run's partition alone (``arn:<partition>:s3:::<bucket>``).
    A value that already is an S3 ARN — of ANY partition — passes through
    unchanged.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    if _S3_ARN_PREFIX_RE.match(candidate):
        return candidate
    return build_arn(partition, "s3", "", "", candidate)


def log_group_arn(value: object, *, source_key: object = None) -> str | None:
    """A log-group reference -> the group's natural key: its ARN without the ``:*`` suffix.

    A log-group name is unique only within one account and region, so the log group is keyed by
    ``logGroupArn`` (``arn:<partition>:logs:<region>:<account>:log-group:<name>``), which carries
    all three; two groups of the same name in two regions are two nodes. Referrers come in two
    forms:

    - an ARN (a trail's ``CloudWatchLogsLogGroupArn``, which ends ``:*``) — the suffix is dropped
      and the rest is the key;
    - a bare name (a Lambda's ``LoggingConfig.LogGroup``) — a Lambda can only log to a group in its
      own account and region, so partition, region and account are read from ``source_key``, the
      referring node's own ARN. A source key that is not a regional ARN drops the edge rather
      than guess.

    Anything else (a non-log-group ARN, an empty value) drops.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    if candidate.startswith("arn:"):
        parsed = parse_arn(candidate)
        if parsed is None or parsed.service != "logs" or not parsed.resource.startswith("log-group:"):
            return None
        name = parsed.resource.removeprefix("log-group:").removesuffix(":*")
        if not name:
            return None
        return build_arn(parsed.partition, "logs", parsed.region, parsed.account, f"log-group:{name}")
    source = parse_arn(source_key)
    if source is None or not source.region or not source.account.isdigit():
        return None
    return build_arn(source.partition, "logs", source.region, source.account, f"log-group:{candidate}")


def _sibling_arn(value: object, source_key: object, service: str, resource_prefix: str) -> str | None:
    """A bare name in the referring node's own account and region -> that resource's ARN.

    The referring value (a cluster's cache subnet group name, a snapshot's database identifier) names a
    resource of the same service in the same account and region; partition, region and account are read from
    ``source_key``, the referring node's own ARN. A source key that is not a regional ARN drops the edge.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    source = parse_arn(source_key)
    if source is None or not source.region or not source.account.isdigit():
        return None
    return build_arn(source.partition, service, source.region, source.account, f"{resource_prefix}:{value.strip()}")


def elasticache_subnet_group_arn(value: object, *, source_key: object = None) -> str | None:
    """A cluster's ``CacheSubnetGroupName`` -> the subnet group's ARN (its natural key)."""
    return _sibling_arn(value, source_key, "elasticache", "subnetgroup")


def rds_instance_arn(value: object, *, source_key: object = None) -> str | None:
    """A snapshot's ``DBInstanceIdentifier`` -> the DB instance's ARN (its natural key)."""
    return _sibling_arn(value, source_key, "rds", "db")


def rds_cluster_arn(value: object, *, source_key: object = None) -> str | None:
    """A cluster snapshot's ``DBClusterIdentifier`` -> the DB cluster's ARN (its natural key)."""
    return _sibling_arn(value, source_key, "rds", "cluster")


def customer_managed_policy_arn_or_none(value: object) -> str | None:
    """An attached managed-policy ARN -> the target policy's natural key, only if it is customer-managed.

    An AWS-managed policy is ``arn:<partition>:iam::aws:policy/...``: AWS's, identical in every account,
    and not a node of any account's collection, so an edge to it would dangle for ever. A
    customer-managed one carries the owning account id in that position and is collected by
    ``iam_customer_policies_listed``. The ARN is already the natural key, so it passes through unchanged;
    the partition is never assumed (a GovCloud ARN is ``arn:aws-us-gov:iam::...``).
    """
    return value.strip() if isinstance(value, str) and account_of_iam_arn(value) is not None else None


#: A Secrets Manager secret's own ARN: ``arn:<partition>:secretsmanager:<region>:<account>:secret:<name>-<6 chars>``.
#: A secret name holds no colon, and Secrets Manager appends a hyphen and six characters to it in the ARN.
_SECRET_ARN_RE = re.compile(
    rf"^arn:{PARTITION_RE}:secretsmanager:[a-z0-9-]+:\d{{12}}:secret:[A-Za-z0-9/_+=.@-]+-[A-Za-z0-9]{{6}}$"
)
#: A Parameter Store parameter name: letters, digits and ``_.-/`` (Systems Manager's rule for a name).
_PARAMETER_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-/]+$")


def secrets_manager_secret_arn_or_none(value: object) -> str | None:
    """A task definition's ``secrets[].valueFrom`` -> the Secrets Manager secret's natural key (its ARN), or None.

    ECS takes the secret's full ARN, optionally followed by ``:json-key:version-stage:version-id`` (each part may be
    empty, the colons are written), to pick a JSON key or a version of the secret. The secret is the first seven
    colon-separated segments either way. A partial ARN (without the six-character suffix Secrets Manager adds) does
    not equal the secret's key, and anything else, a Parameter Store ARN or name included, is not a secret: both are
    None (no edge).
    """
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) not in (7, 10):
        return None
    candidate = ":".join(parts[:7])
    return candidate if _SECRET_ARN_RE.match(candidate) else None


def ssm_parameter_arn(value: object, *, source_key: object = None) -> str | None:
    """A task definition's ``secrets[].valueFrom`` -> the Parameter Store parameter's natural key (its ARN), or None.

    ECS takes a parameter's full ARN, or, for a parameter in the task's own region, its name. A name is turned into
    ``arn:<partition>:ssm:<region>:<account>:parameter/<name without its leading slash>``, the ARN
    ``DescribeParameters`` reports, with partition, region and account read from ``source_key``, the task
    definition's own ARN (a task definition reads parameters of its own account). Anything else, a Secrets Manager
    ARN included, is None (no edge).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    if candidate.startswith("arn:"):
        parsed = parse_arn(candidate)
        if parsed is None or parsed.service != "ssm" or not parsed.resource.startswith("parameter/"):
            return None
        return candidate
    if not _PARAMETER_NAME_RE.match(candidate) or not candidate.strip("/"):
        return None
    source = parse_arn(source_key)
    if source is None or not source.region or not source.account.isdigit():
        return None
    return build_arn(source.partition, "ssm", source.region, source.account, "parameter/" + candidate.lstrip("/"))


# Manifest transform name -> callable. The single source of truth wired into
# the engine's TransformRegistry by build_transform_registry().
#: The tag EC2 stamps on every instance launched from a launch template; ``aws:`` tags cannot be set or removed.
LAUNCH_TEMPLATE_TAG = "aws:ec2launchtemplate:id"
_LAUNCH_TEMPLATE_ID_RE = re.compile(r"lt-[0-9a-f]{17}")


def launch_template_id_from_tag(value: object) -> str | None:
    """A ``Tags[]`` element's launch template id: the value of the ``aws:ec2launchtemplate:id`` tag.

    Every other tag is not a reference to a template and gives None, as does a template tag whose value is not
    an ``lt-`` id (which the edge authority reads as a reference it could not map).
    """
    if not isinstance(value, dict) or value.get("Key") != LAUNCH_TEMPLATE_TAG:
        return None
    found = value.get("Value")
    return found if isinstance(found, str) and _LAUNCH_TEMPLATE_ID_RE.fullmatch(found) else None


_TRANSFORMS: dict[str, Callable[..., Any]] = {
    "launch_template_id_from_tag": launch_template_id_from_tag,
    "customer_managed_policy_arn_or_none": customer_managed_policy_arn_or_none,
    "s3_bucket_name_from_origin_domain": s3_bucket_name_from_origin_domain,
    "kms_key_arn_or_none": kms_key_arn_or_none,
    "s3_bucket_arn_from_name": s3_bucket_arn_from_name,
    "log_group_arn": log_group_arn,
    "elasticache_subnet_group_arn": elasticache_subnet_group_arn,
    "rds_instance_arn": rds_instance_arn,
    "rds_cluster_arn": rds_cluster_arn,
    "secrets_manager_secret_arn_or_none": secrets_manager_secret_arn_or_none,
    "ssm_parameter_arn": ssm_parameter_arn,
}


# Transforms that MINT an ARN from a partition-less value (a bucket name) and so need the run's
# partition. The rest only read an ARN they were handed, which already carries its partition.
_PARTITION_AWARE = frozenset({"s3_bucket_name_from_origin_domain", "s3_bucket_arn_from_name"})

# Transforms that read the REFERRING node's natural key (its ARN) for the region and account the
# referring value does not carry (TransformRegistry.register(source_aware=True)).
_SOURCE_AWARE = frozenset(
    {"log_group_arn", "elasticache_subnet_group_arn", "rds_instance_arn", "rds_cluster_arn", "ssm_parameter_arn"}
)


def build_transform_registry(partition: str = PARTITION_AWS) -> TransformRegistry:
    """The populated edge-transform registry for the collector, bound to the run's ``partition``."""
    registry = TransformRegistry()
    for name, fn in _TRANSFORMS.items():
        registry.register(
            name,
            partial(fn, partition=partition) if name in _PARTITION_AWARE else fn,
            source_aware=name in _SOURCE_AWARE,
        )
    return registry
