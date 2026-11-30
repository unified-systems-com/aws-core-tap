"""Unit tests for edge value transforms (boto3-free, no DB).

Covers req-aws-collector-edges (derived edge keys): the
s3_bucket_name_from_origin_domain transform yields the target S3 bucket's
natural key (its ARN) purely from a CloudFront origin DomainName, and
returns None for non-S3 origins so no bogus edge is fabricated.
"""

from __future__ import annotations

import pytest
from tap_plugin.aws_core.collectors.boto3_collector.customfns import (
    build_custom_fn_registry,
)
from tap_plugin.aws_core.collectors.boto3_collector.transforms import (
    build_transform_registry,
    launch_template_id_from_tag,
    s3_bucket_name_from_origin_domain,
)


class TestLaunchTemplateIdFromTag:
    def test_the_template_tag_gives_its_id(self) -> None:
        assert launch_template_id_from_tag({"Key": "aws:ec2launchtemplate:id", "Value": "lt-0123456789abcdef0"}) == "lt-0123456789abcdef0"

    @pytest.mark.parametrize(
        "tag",
        [
            {"Key": "Name", "Value": "web-1"},
            {"Key": "aws:ec2launchtemplate:version", "Value": "3"},
            {"Key": "aws:ec2launchtemplate:id", "Value": "lt-short"},
            {"Key": "aws:ec2launchtemplate:id", "Value": None},
            "aws:ec2launchtemplate:id",
        ],
    )
    def test_anything_else_names_no_template(self, tag: object) -> None:
        assert launch_template_id_from_tag(tag) is None

    def test_it_is_registered(self) -> None:
        assert build_transform_registry().get("launch_template_id_from_tag") is launch_template_id_from_tag


class TestS3BucketNameFromOriginDomain:
    @pytest.mark.parametrize(
        "domain",
        [
            "sam-site.s3.amazonaws.com",
            "sam-site.s3.us-east-2.amazonaws.com",
            "sam-site.s3-us-east-2.amazonaws.com",
            "sam-site.s3-website-us-east-2.amazonaws.com",
            "sam-site.s3-website.us-east-2.amazonaws.com",
        ],
    )
    def test_s3_origin_forms_yield_bucket_arn(self, domain):
        assert s3_bucket_name_from_origin_domain(domain) == "arn:aws:s3:::sam-site"

    def test_non_s3_origin_is_none(self):
        # ALB / API Gateway / custom origins are not S3 buckets -> no edge.
        assert s3_bucket_name_from_origin_domain("api.example.com") is None
        assert s3_bucket_name_from_origin_domain("lb-123.us-east-2.elb.amazonaws.com") is None

    def test_non_string_is_none(self):
        assert s3_bucket_name_from_origin_domain(None) is None
        assert s3_bucket_name_from_origin_domain(123) is None


class TestRegistryBuilders:
    def test_transform_registry_resolves_declared_transform(self):
        reg = build_transform_registry()
        fn = reg.get("s3_bucket_name_from_origin_domain")
        assert fn("sam-site.s3.amazonaws.com") == "arn:aws:s3:::sam-site"

    def test_custom_fn_registry_has_s3_hydrated(self):
        # S3 fan-out is registered; Route 53 lands with the edge-identity work.
        assert callable(build_custom_fn_registry().get("s3_buckets_hydrated"))
