"""AWS IAM Access Analyzer finding — one active finding of one analyzer."""

from typing import Any, ClassVar

from django.db import models

from tap_grid.event_time import Interval
from tap_grid.models import BaseModel


class AwsAccessAnalyzerFinding(BaseModel):
    """One IAM Access Analyzer finding: active, or archived or resolved in the last 30 days.

    Read with ``accessanalyzer:ListFindings`` for an external-access analyzer (``ACCOUNT``,
    ``ORGANIZATION``) and ``ListFindingsV2`` for the others, on the run's own account's resources:
    ``status`` ACTIVE, and ``status`` ARCHIVED or RESOLVED kept when updated in the last 30 days, each
    read capped (aws-core-tap#264, ruling Q115a). ``status`` is Access Analyzer's own state: RESOLVED
    when the access was removed, ARCHIVED when an operator or an archive rule dismissed it. Keyed by (analyzer ARN, finding id). Contained by its analyzer
    (``HOLDS_ACCESS_ANALYZER_FINDING``). ``CONCERNS_RESOURCE`` points at the S3 bucket, IAM role or IAM
    user it names, by ARN.

    ``principal``, ``actions``, ``is_public``, ``condition_keys`` and ``condition`` come from the
    external-access summary and are null for a v2 summary, which carries none. ``condition_keys`` is the
    condition summary's keys; ``condition`` is the summary itself, each key with its value (George Q204,
    2026-12-17: the values are not secret, so they are kept).

    Spec: specs/spec-aws-core-landing-zone.md (req-aws-landing-zone-findings)
    """

    ENTITY_TYPE: ClassVar[str] = "aws_core__aws_access_analyzer_finding"
    ENTITY_NAME: ClassVar[str] = "AWS IAM Access Analyzer Finding"
    ENTITY_DESCRIPTION: ClassVar[str] = (
        "An IAM Access Analyzer finding, active or recently archived or resolved: a resource reachable "
        "from outside its zone of trust, or unused or internal access, on one resource."
    )
    ENTITY_ICON: ClassVar[str] = "aws-iam"
    DEFAULT_DIMENSIONS: ClassVar[dict[str, str]] = {"tap.computing.cloud": "aws"}
    DEFAULT_DISPLAY: ClassVar[dict[str, Any]] = {
        "tap_viz": {"shape": "rectangle", "colors": {"fill": "#F5C6CC", "border": "#DD344C", "label": "#3D0E15"}}
    }

    NATURAL_KEY: ClassVar[tuple[str, ...]] = ("analyzer_arn", "finding_id")
    # Event time (req-grid-entity-event-time, req-aws-core-models-5): createdAt, when the finding was created. An
    # interval with no end: the thing holds from then on and AWS states no end (core rule 8).
    EVENT_TIME: ClassVar[Interval] = Interval(start="created_at", kind="created")
    # Identity (req-aws-collector-identity-13): no manifest entry collects this type, so its declaration lives
    # here, in the shape of a manifest entry's `identity` block, checked against the CloudFormation ledger by
    # tests/test_identity_declarations.py.
    AWS_IDENTITY: ClassVar[dict[str, object]] = {
        "cfn_type": None,
        "reason": "not a CloudFormation resource: an Access Analyzer finding, named by its analyzer's ARN and the finding id the service gives it",
    }

    OUTBOUND_EDGES: ClassVar[list[dict[str, Any]]] = [
        {
            "nodes": [
                {"type": "aws_core__aws_s3_bucket"},
                {"type": "aws_core__aws_iam_role"},
                {"type": "aws_core__aws_iam_user"},
            ],
            "edges": [{"type": "CONCERNS_RESOURCE__aws_core"}],
        }
    ]

    FIELD_CRUD_SCHEMA: ClassVar[dict[str, Any]] = {
        "name": {"type": "string", "minLength": 1},
        "finding_id": {"type": "string"},
        "analyzer_arn": {"type": "string"},
        "resource_arn": {"type": ["string", "null"]},
        # AWS::S3::Bucket, AWS::IAM::Role, ... verbatim.
        "resource_type": {"type": ["string", "null"]},
        "resource_owner_account": {"type": ["string", "null"]},
        # ExternalAccess, UnusedIAMRole, UnusedPermission, InternalAccess, ... verbatim.
        "finding_type": {"type": ["string", "null"]},
        "status": {"type": ["string", "null"]},
        "is_public": {"type": ["boolean", "null"]},
        "principal": {"type": ["object", "null"], "additionalProperties": {"type": "string"}},
        "actions": {"type": ["array", "null"], "items": {"type": "string"}},
        "condition_keys": {"type": ["array", "null"], "items": {"type": "string"}},
        "condition": {"type": ["object", "null"], "additionalProperties": {"type": "string"}},
        "error": {"type": ["string", "null"]},
        "created_at": {"type": ["string", "null"]},
        "updated_at": {"type": ["string", "null"]},
        "analyzed_at": {"type": ["string", "null"]},
        "tags": {"type": ["object", "null"], "additionalProperties": {"type": "string"}},
    }

    FIELD_VALIDATION_SCHEMA: ClassVar[dict[str, Any]] = {
        name: {"validation": "jsonschema", "schema": schema} for name, schema in FIELD_CRUD_SCHEMA.items()
    }

    CREATE_REQUIRED: ClassVar[list[str]] = ["name"]

    name = models.CharField(max_length=255, blank=True, default="")
    finding_id = models.CharField(max_length=255, blank=True, default="", db_index=True)
    analyzer_arn = models.CharField(max_length=2048, blank=True, default="")
    resource_arn = models.CharField(max_length=2048, null=True, blank=True, default=None)
    resource_type = models.CharField(max_length=64, null=True, blank=True, default=None)
    resource_owner_account = models.CharField(max_length=12, null=True, blank=True, default=None)
    finding_type = models.CharField(max_length=64, null=True, blank=True, default=None)
    status = models.CharField(max_length=16, null=True, blank=True, default=None)
    is_public = models.BooleanField(null=True, blank=True, default=None)
    principal = models.JSONField(null=True, blank=True, default=None)
    actions = models.JSONField(null=True, blank=True, default=None)
    condition_keys = models.JSONField(null=True, blank=True, default=None)
    condition = models.JSONField(null=True, blank=True, default=None)
    error = models.CharField(max_length=255, null=True, blank=True, default=None)
    created_at = models.CharField(max_length=40, null=True, blank=True, default=None)
    updated_at = models.CharField(max_length=40, null=True, blank=True, default=None)
    analyzed_at = models.CharField(max_length=40, null=True, blank=True, default=None)
    # AWS cannot tag a finding: always {} (tag_lanes.json, lane `none`).
    tags = models.JSONField(null=True, blank=True, default=None)

    class Meta(BaseModel.Meta):
        db_table = "aws_core__aws_access_analyzer_finding"

    def get_name(self) -> str:
        return self.name or self.finding_id

    def __str__(self) -> str:
        return self.get_name()
