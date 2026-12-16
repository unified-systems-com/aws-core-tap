"""IAM Inline Policy — a policy document embedded in one IAM user, role or group."""

from typing import Any, ClassVar

from django.db import models

from tap_grid.event_time import NO_EVENT_TIME, NoEventTime
from tap_grid.models import BaseModel


class IamInlinePolicy(BaseModel):
    """An inline policy: a permission document embedded in exactly one IAM user, role or group (aws-core-tap#358).

    It has no ARN and no life of its own. AWS names it by its principal and a policy name, and it goes when the
    principal does, so the principal contains it (``HOLDS_INLINE_POLICY``). The document is stored as AWS returns it,
    URL-decoded to JSON, and is never evaluated here. ``policy_document`` is ``None`` when the read of it was denied
    or failed; the hydrate slot in ``configuration`` says which."""

    ENTITY_TYPE: ClassVar[str] = "aws_core__aws_iam_inline_policy"
    ENTITY_NAME: ClassVar[str] = "IAM Inline Policy"
    ENTITY_DESCRIPTION: ClassVar[str] = (
        "A permission policy embedded in one IAM user, role or group, with its document as AWS returns it."
    )
    ENTITY_ICON: ClassVar[str] = "aws-iam"
    DEFAULT_DIMENSIONS: ClassVar[dict[str, str]] = {"tap.computing.cloud": "aws"}
    # Identity (req-grid-entity-natural-key, req-aws-core-iam-policy-documents-2): the principal's ARN and the policy
    # name. An inline policy name is unique only within its principal, and the principal's ARN carries the partition,
    # the account and whether it is a user, a role or a group (ruled on aws-core-tap#358).
    NATURAL_KEY: ClassVar[tuple[str, ...]] = ("principal_arn", "policy_name")
    # Event time (req-grid-entity-event-time, req-aws-core-models-5): no typed field of this model says when the thing
    # happened in the world; EVENT_TIME_REASON says why.
    EVENT_TIME: ClassVar[NoEventTime] = NO_EVENT_TIME
    EVENT_TIME_REASON: ClassVar[str] = (
        "AWS states no time for an inline policy (GetUserPolicy, GetRolePolicy and GetGroupPolicy return only its name "
        "and document, and the List calls only its name)."
    )

    DEFAULT_DISPLAY: ClassVar[dict[str, Any]] = {
        "tap_viz": {
            "shape": "rectangle",
            "colors": {"fill": "#F5C6CC", "border": "#DD344C", "label": "#3D0E15"},
        }
    }

    FIELD_CRUD_SCHEMA: ClassVar[dict[str, Any]] = {
        "name": {"type": "string", "minLength": 1},
        "principal_arn": {"type": "string"},
        "policy_name": {"type": "string"},
        "principal_type": {"type": ["string", "null"]},
        "principal_name": {"type": ["string", "null"]},
        "policy_document": {"type": ["object", "null"]},
        "configuration": {"type": "object"},
        "tags": {"type": ["object", "null"]},
    }

    FIELD_VALIDATION_SCHEMA: ClassVar[dict[str, Any]] = {
        "name": {"validation": "jsonschema", "schema": {"type": "string", "minLength": 1}},
        "principal_arn": {"validation": "jsonschema", "schema": {"type": "string"}},
        "policy_name": {"validation": "jsonschema", "schema": {"type": "string"}},
        "principal_type": {"validation": "jsonschema", "schema": {"type": ["string", "null"]}},
        "principal_name": {"validation": "jsonschema", "schema": {"type": ["string", "null"]}},
        "policy_document": {"validation": "jsonschema", "schema": {"type": ["object", "null"]}},
        "configuration": {"validation": "jsonschema", "schema": {"type": "object"}},
        "tags": {"validation": "jsonschema", "schema": {"type": ["object", "null"]}},
    }
    CREATE_REQUIRED: ClassVar[list[str]] = ["name"]

    name = models.TextField(blank=True, default="")
    # Key columns: the ARN of the user, role or group that holds the policy, and the policy's name within it.
    principal_arn = models.TextField(blank=True, default="")
    policy_name = models.TextField(blank=True, default="")
    # "user", "role" or "group": which listing named the policy. NULL = not observed.
    principal_type = models.TextField(null=True, blank=True, default=None)
    # The principal's name, which the List*/Get*Policy calls take. NULL = not observed.
    principal_name = models.TextField(null=True, blank=True, default=None)
    # The policy document as Get{User,Role,Group}Policy returns it, URL-decoded to JSON; never evaluated.
    # NULL = not read (the call was denied or failed).
    policy_document = models.JSONField(null=True, blank=True, default=None)
    configuration = models.JSONField(default=dict, blank=True)
    # AWS has no tagging operation for an inline policy: always {} once collected.
    tags = models.JSONField(null=True, blank=True, default=None)

    class Meta(BaseModel.Meta):
        db_table = "aws_core__aws_iam_inline_policy"

    def get_name(self) -> str:
        return self.name or self.policy_name

    def __str__(self) -> str:
        return self.get_name()
