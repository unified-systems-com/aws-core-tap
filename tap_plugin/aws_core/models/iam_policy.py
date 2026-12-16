"""IAM Policy — an AWS Identity and Access Management policy."""

from typing import Any, ClassVar

from django.db import models

from tap_grid.event_time import Interval
from tap_grid.models import BaseModel


class IamPolicy(BaseModel):
    """An AWS IAM customer-managed policy, with its default version's document."""

    ENTITY_TYPE: ClassVar[str] = "aws_core__aws_iam_policy"
    ENTITY_NAME: ClassVar[str] = "IAM Policy"
    ENTITY_DESCRIPTION: ClassVar[str] = "An AWS IAM permission policy."
    ENTITY_ICON: ClassVar[str] = "aws-iam"
    DEFAULT_DIMENSIONS: ClassVar[dict[str, str]] = {"tap.computing.cloud": "aws"}
    # Identity (req-grid-entity-natural-key): The policy's ARN: AWS-managed policies share a name
    # across accounts but not an ARN with customer policies.
    NATURAL_KEY: ClassVar[tuple[str, ...]] = ("policy_arn",)
    ARN_RESOURCE: ClassVar[str | None] = "iam:policy"
    # Event time (req-grid-entity-event-time, req-aws-core-models-5): when AWS created it (ListPolicies
    # Policies[].CreateDate, a botocore timestamp), read from configuration['CreateDate'], where the collector stores it
    # as AWS sent it. AWS states no end for it.
    EVENT_TIME: ClassVar[Interval] = Interval(start="configuration", kind="created", member="CreateDate")

    DEFAULT_DISPLAY: ClassVar[dict[str, Any]] = {
        "tap_viz": {
            "shape": "rectangle",
            "colors": {"fill": "#F5C6CC", "border": "#DD344C", "label": "#3D0E15"},
        }
    }

    FIELD_CRUD_SCHEMA: ClassVar[dict[str, Any]] = {
        "name": {"type": "string", "minLength": 1},
        "policy_arn": {"type": "string"},
        "path": {"type": ["string", "null"]},
        "is_aws_managed": {"type": ["boolean", "null"]},
        "policy_id": {"type": ["string", "null"]},
        "default_version_id": {"type": ["string", "null"]},
        "attachment_count": {"type": ["integer", "null"]},
        "is_attachable": {"type": ["boolean", "null"]},
        "policy_document": {"type": ["object", "null"]},
        "configuration": {"type": "object"},
        "tags": {"type": ["object", "null"]},
    }

    FIELD_VALIDATION_SCHEMA: ClassVar[dict[str, Any]] = {
        "name": {"validation": "jsonschema", "schema": {"type": "string", "minLength": 1}},
        "policy_arn": {"validation": "jsonschema", "schema": {"type": "string"}},
        "path": {"validation": "jsonschema", "schema": {"type": ["string", "null"]}},
        "is_aws_managed": {"validation": "jsonschema", "schema": {"type": ["boolean", "null"]}},
        "policy_id": {"validation": "jsonschema", "schema": {"type": ["string", "null"]}},
        "default_version_id": {"validation": "jsonschema", "schema": {"type": ["string", "null"]}},
        "attachment_count": {"validation": "jsonschema", "schema": {"type": ["integer", "null"]}},
        "is_attachable": {"validation": "jsonschema", "schema": {"type": ["boolean", "null"]}},
        "policy_document": {"validation": "jsonschema", "schema": {"type": ["object", "null"]}},
        "configuration": {"validation": "jsonschema", "schema": {"type": "object"}},
        "tags": {"validation": "jsonschema", "schema": {"type": ["object", "null"]}},
    }
    CREATE_REQUIRED: ClassVar[list[str]] = ["name"]

    name = models.CharField(max_length=255, blank=True, default="")
    policy_arn = models.CharField(max_length=512, blank=True, default="")
    path = models.CharField(max_length=512, null=True, blank=True, default=None)
    is_aws_managed = models.BooleanField(null=True, blank=True, default=None)
    # AWS's immutable policy id (ANPA...); NULL = not observed. A policy is looked up by its full ARN, so the id
    # is what distinguishes a delete-and-recreate under the same ARN.
    policy_id = models.CharField(max_length=64, db_index=True, null=True, blank=True, default=None)
    default_version_id = models.CharField(max_length=32, null=True, blank=True, default=None)
    # How many principals the policy is attached to. NULL = not observed.
    attachment_count = models.IntegerField(null=True, blank=True, default=None)
    is_attachable = models.BooleanField(null=True, blank=True, default=None)
    # The default version's document (GetPolicyVersion for default_version_id), as AWS returns it, URL-decoded to
    # JSON; never evaluated (req-aws-core-iam-policy-documents-1). NULL = not read: the call was denied or failed, and
    # the default_version hydrate slot in configuration says which.
    policy_document = models.JSONField(null=True, blank=True, default=None)
    configuration = models.JSONField(default=dict, blank=True)
    tags = models.JSONField(null=True, blank=True, default=None)

    class Meta(BaseModel.Meta):
        db_table = "aws_core__aws_iam_policy"

    def get_name(self) -> str:
        return self.name

    def __str__(self) -> str:
        return self.name
