"""End-to-end vertical-slice proof: canned AWS payload -> real grid.

Drives the real Boto3Collector.run(ctx) pipeline (credentials -> manifest ->
source -> projection -> two-phase edges -> one GRIFT batch -> submit_grift)
with the AWS boundary stubbed by canned ListFunctions + ListRoles
responses, and asserts the typed nodes and the non-dangling ASSUMES_ROLE
edge actually landed on the grid, found by natural key.

This is the make-it-work proof for the aws_op path; fan-out (S3, Route 53
custom_fn) and the hydrate seam are the next increment.
"""

from __future__ import annotations

import json
import uuid

import pytest
from tap_plugin.aws_core.collectors.boto3_collector import collector as collector_mod
from tap_plugin.aws_core.collectors.boto3_collector import credentials as cred
from tap_plugin.aws_core.collectors.boto3_collector.collector import Boto3Collector
from tap_plugin.aws_core.collectors.boto3_collector.manifest import manifest_entries
from tap_plugin.aws_core.tests.grid_keys import edge_between, find_node_id, node_id

from tap_cares.secrets.models import Secret, SecretRef
from tap_cares.tests.fakes import fake_config
from tap_plugin.aws_core.tests.run_context_support import run_with_context

_ACCOUNT = "111122223333"
_FN_ARN = f"arn:aws:lambda:us-east-1:{_ACCOUNT}:function:sam-handler"
_ROLE_ARN = f"arn:aws:iam::{_ACCOUNT}:role/sam-exec"
_DIST_ARN = f"arn:aws:cloudfront::{_ACCOUNT}:distribution/E1ABCDEF"
_LOG_GROUP = "/aws/lambda/sam-handler"  # == the Lambda's LoggingConfig.LogGroup
# The log group's natural key: its ARN without the ``:*`` suffix (req-aws-collector-identity-2).
_LOG_GROUP_ARN = f"arn:aws:logs:us-east-1:{_ACCOUNT}:log-group:{_LOG_GROUP}"
_ZONE_ID = "/hostedzone/ZSLICE000001"
_CF_DOMAIN = "d111abcdef.cloudfront.net"  # == _CANNED list_distributions DomainName
_ENV_CANARY = "canary-db-password-5f1e"  # a Lambda env value that must never persist
_BUCKET = "sam-site"
# Secret-shaped canaries planted at each manifest-declared credential location
# whose entry has persist_configuration: false. None may persist anywhere.
_CF_CANARY = "canary-origin-verify-9c2a"
_APIGW_CANARY = "canary-backend-api-key-41d7"
_COGNITO_CANARY = "canary-sns-external-id-7b30"
_API_ID = "sliceapi01"
_API_ARN = f"arn:aws:apigateway:::/apis/{_API_ID}"  # canned clients carry no region
_POOL_ID = "us-east-1_Slice0001"
_BUCKET_ARN = f"arn:aws:s3:::{_BUCKET}"
_FN_NO_VPC_ARN = f"arn:aws:lambda:us-east-1:{_ACCOUNT}:function:sam-edge"
_ECS_CLUSTER = f"arn:aws:ecs:us-east-1:{_ACCOUNT}:cluster/slice"
_ECS_SERVICE = f"arn:aws:ecs:us-east-1:{_ACCOUNT}:service/slice/web"
_ECS_TASK = f"arn:aws:ecs:us-east-1:{_ACCOUNT}:task/slice/aaaa1111"
_ECS_CONTAINER = f"arn:aws:ecs:us-east-1:{_ACCOUNT}:container/slice/aaaa1111/c1"
_ECS_DIGEST = "sha256:" + "cd" * 32
# Planted at overrides.containerOverrides[].environment / .command: both are declared credential locations
# of the ECS task entry (persist_configuration: false), so neither may persist anywhere.
_ECS_ENV_CANARY = "canary-ecs-env-token-3e8b"
_ECS_CMD_CANARY = "canary-ecs-command-arg-62d0"
# Planted at PendingModifiedValues.MasterUserPassword, the RDS entry's declared credential location.
_RDS_CANARY = "canary-rds-pending-master-pw-7c19"
_RDS_ARN = f"arn:aws:rds:us-east-1:{_ACCOUNT}:db:slice-db"
_DMS_CANARY = "canary-dms-endpoint-password-8b3d"
_DMS_ARN = f"arn:aws:dms:us-east-1:{_ACCOUNT}:endpoint:EP1"
_IPAM_TOKEN_CANARY = "canary-ipam-token-value-91ab"
_IPAM_TOKEN_ARN = f"arn:aws:ec2:us-east-1:{_ACCOUNT}:ipam-token/ipam-ext-ver-tok-0a1"
_WEBHOOK_CANARY = "canary-webhook-secret-token-4c7e"
_WEBHOOK_ARN = f"arn:aws:codepipeline:us-east-1:{_ACCOUNT}:webhook:hook-1"
_FSX_BACKUP_CANARY = "canary-fsx-admin-password-5d2c"
_FSX_BACKUP_ARN = f"arn:aws:fsx:us-east-1:{_ACCOUNT}:backup/backup-0a1"
_RDS_CLUSTER_CANARY = "canary-rds-cluster-pending-pw-3e5a"
_RDS_CLUSTER_ARN = f"arn:aws:rds:us-east-1:{_ACCOUNT}:cluster:slice-cluster"
# Planted at authKey, the Direct Connect virtual interface entry's declared credential location.
_DX_CANARY = "canary-dx-bgp-md5-key-90ab"
_DX_VIF = "dxvif-slice001"
# Planted in a CodeBuild environment variable and in a CodePipeline action configuration: both are declared
# credential locations of entries with persist_configuration: false.
_CB_CANARY = "canary-codebuild-env-token-51ce"
_CB_ARN = f"arn:aws:codebuild:us-east-1:{_ACCOUNT}:project/slice-build"
_CP_CANARY = "canary-codepipeline-action-secret-8d24"
_CP_ARN = f"arn:aws:codepipeline:us-east-1:{_ACCOUNT}:slice-pipe"
# Planted as a byte-match search string (a shared-secret header value) in a web ACL and a rule group.
_WAF_CANARY = "canary-waf-origin-verify-2f77"
_WAF_ACL_ARN = f"arn:aws:wafv2:us-east-1:{_ACCOUNT}:regional/webacl/slice-acl/acl-1"
_WAF_GROUP_ARN = f"arn:aws:wafv2:us-east-1:{_ACCOUNT}:regional/rulegroup/slice-group/grp-1"
_WAF_REGEX_ARN = f"arn:aws:wafv2:us-east-1:{_ACCOUNT}:regional/regexpatternset/slice-regex/rx-1"
# Planted at an authenticate-oidc ClientSecret, a Cognito app client secret and an identity provider's client_secret.
_LISTENER_CANARY = "canary-listener-oidc-secret-6a10"
_CLIENT_CANARY = "canary-cognito-client-secret-d4e2"
_IDP_CANARY = "canary-cognito-idp-client-secret-91fb"
_LB_ARN = f"arn:aws:elasticloadbalancing:us-east-1:{_ACCOUNT}:loadbalancer/app/slice-lb/abc"
# Planted in a stage-variable value of a REST stage and of an HTTP stage: both are declared credential locations.
_STAGE_CANARY = "canary-apigw-stage-var-7b52"
_REST_STAGE_ARN = "arn:aws:apigateway:::/restapis/rest1/stages/prod"  # canned clients carry no region
_HTTP_STAGE_ARN = f"arn:aws:apigateway:::/apis/{_API_ID}/stages/prod"
_LISTENER_ARN = f"arn:aws:elasticloadbalancing:us-east-1:{_ACCOUNT}:listener/app/slice-lb/abc/def"

_CANNED = {
    "list_web_acls": {"WebACLs": [{"Name": "slice-acl", "Id": "acl-1", "ARN": _WAF_ACL_ARN}]},
    "get_web_acl": {
        "WebACL": {
            "Name": "slice-acl",
            "Id": "acl-1",
            "ARN": _WAF_ACL_ARN,
            "DefaultAction": {"Block": {}},
            "Capacity": 10,
            "Rules": [
                {
                    "Name": "origin-verify",
                    "Priority": 0,
                    "Statement": {"ByteMatchStatement": {"SearchString": _WAF_CANARY, "PositionalConstraint": "EXACTLY"}},
                }
            ],
        }
    },
    "list_regex_pattern_sets": {"RegexPatternSets": [{"Name": "slice-regex", "Id": "rx-1", "ARN": _WAF_REGEX_ARN}]},
    "get_regex_pattern_set": {
        "RegexPatternSet": {
            "Name": "slice-regex",
            "Id": "rx-1",
            "ARN": _WAF_REGEX_ARN,
            "RegularExpressionList": [{"RegexString": _WAF_CANARY}, {"RegexString": "other"}],
        }
    },
    "list_rule_groups": {"RuleGroups": [{"Name": "slice-group", "Id": "grp-1", "ARN": _WAF_GROUP_ARN}]},
    "get_rule_group": {
        "RuleGroup": {
            "Name": "slice-group",
            "Id": "grp-1",
            "ARN": _WAF_GROUP_ARN,
            "Capacity": 20,
            "Rules": [{"Name": "origin-verify", "Statement": {"ByteMatchStatement": {"SearchString": _WAF_CANARY}}}],
        }
    },
    "list_projects": {"projects": ["slice-build"]},
    "batch_get_projects": {
        "projects": [
            {
                "name": "slice-build",
                "arn": _CB_ARN,
                "source": {"type": "GITHUB", "location": "https://github.com/example/slice"},
                "environment": {
                    "type": "LINUX_CONTAINER",
                    "image": "aws/codebuild/standard:7.0",
                    "computeType": "BUILD_GENERAL1_SMALL",
                    "privilegedMode": True,
                    "environmentVariables": [{"name": "TOKEN", "value": _CB_CANARY, "type": "PLAINTEXT"}],
                },
                "serviceRole": _ROLE_ARN,
                "tags": [{"key": "owner", "value": "ci"}],
            }
        ]
    },
    "list_pipelines": {"pipelines": [{"name": "slice-pipe"}]},
    "get_pipeline": {
        "pipeline": {
            "name": "slice-pipe",
            "roleArn": _ROLE_ARN,
            "pipelineType": "V2",
            "executionMode": "QUEUED",
            "stages": [
                {
                    "name": "Source",
                    "actions": [
                        {
                            "name": "src",
                            "actionTypeId": {"category": "Source", "provider": "GitHub"},
                            "configuration": {"OAuthToken": _CP_CANARY, "Repo": "slice"},
                        }
                    ],
                },
                {"name": "Build", "actions": []},
            ],
        },
        "metadata": {"pipelineArn": _CP_ARN},
    },
    "describe_virtual_interfaces": {
        "virtualInterfaces": [
            {
                "virtualInterfaceId": _DX_VIF,
                "virtualInterfaceName": "slice-vif",
                "virtualInterfaceType": "private",
                "vlan": 101,
                "asn": 65001,
                "connectionId": "dxcon-slice001",
                "authKey": _DX_CANARY,
            }
        ]
    },
    "describe_db_instances": {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "slice-db",
                "DBInstanceArn": _RDS_ARN,
                "Engine": "postgres",
                "EngineVersion": "16.4",
                "DBInstanceClass": "db.t3.micro",
                "DBInstanceStatus": "available",
                "MultiAZ": False,
                "StorageEncrypted": True,
                "PubliclyAccessible": True,
                "DeletionProtection": False,
                "BackupRetentionPeriod": 7,
                "PendingModifiedValues": {"MasterUserPassword": _RDS_CANARY},
                "TagList": [{"Key": "owner", "Value": "data"}],
            }
        ]
    },
    "describe_endpoints": {
        "Endpoints": [
            {
                "EndpointIdentifier": "src-mysql",
                "EndpointArn": _DMS_ARN,
                "EngineName": "mysql",
                "MySQLSettings": {"Password": _DMS_CANARY, "ServerName": "db.internal"},
            }
        ]
    },
    "describe_ipam_external_resource_verification_tokens": {
        "IpamExternalResourceVerificationTokens": [
            {
                "IpamExternalResourceVerificationTokenArn": _IPAM_TOKEN_ARN,
                "TokenName": "tok-1",
                "TokenValue": _IPAM_TOKEN_CANARY,
                "Tags": [{"Key": "owner", "Value": "net"}],
            }
        ]
    },
    "list_webhooks": {
        "webhooks": [
            {
                "arn": _WEBHOOK_ARN,
                "definition": {"name": "hook-1", "authenticationConfiguration": {"SecretToken": _WEBHOOK_CANARY}},
                "tags": [{"key": "owner", "value": "dev"}],
            }
        ]
    },
    "describe_backups": {
        "Backups": [
            {
                "BackupId": "backup-0a1",
                "ResourceARN": _FSX_BACKUP_ARN,
                "FileSystem": {"OntapConfiguration": {"FsxAdminPassword": _FSX_BACKUP_CANARY}},
                "Tags": [{"Key": "owner", "Value": "storage"}],
            }
        ]
    },
    "describe_db_clusters": {
        "DBClusters": [
            {
                "DBClusterIdentifier": "slice-cluster",
                "DBClusterArn": _RDS_CLUSTER_ARN,
                "Engine": "aurora-postgresql",
                "StorageEncrypted": True,
                "PubliclyAccessible": False,
                "DeletionProtection": True,
                "BackupRetentionPeriod": 14,
                "PendingModifiedValues": {"MasterUserPassword": _RDS_CLUSTER_CANARY},
            }
        ]
    },
    "list_functions": {
        "Functions": [
            {
                "FunctionName": "sam-handler",
                "FunctionArn": _FN_ARN,
                "Runtime": "python3.13",
                "Handler": "app.handler",
                "MemorySize": 256,
                "Timeout": 30,
                "Role": _ROLE_ARN,
                "LoggingConfig": {"LogGroup": "/aws/lambda/sam-handler"},
                "LastModified": "2026-01-02T03:04:05.000+0000",
                # Environment variables are stored (aws-core-tap#264, Q114d); the value under a
                # secret-named key is still removed by the key scrub (req-aws-collector-redaction-3).
                "Environment": {"Variables": {"DB_PASSWORD": _ENV_CANARY, "STAGE": "prod"}},
                "VpcConfig": {
                    "SubnetIds": ["subnet-0aaa1111", "subnet-0bbb2222"],
                    "SecurityGroupIds": ["sg-0ccc3333"],
                    "VpcId": "vpc-0ddd4444",
                },
            },
            {
                # Not in a VPC: ListFunctions returns empty VpcConfig lists.
                "FunctionName": "sam-edge",
                "FunctionArn": _FN_NO_VPC_ARN,
                "Runtime": "python3.13",
                "Handler": "edge.handler",
                "VpcConfig": {"SubnetIds": [], "SecurityGroupIds": [], "VpcId": ""},
            },
        ]
    },
    "list_roles": {
        "Roles": [
            {
                "RoleName": "sam-exec",
                "Arn": _ROLE_ARN,
                "Path": "/",
                "MaxSessionDuration": 3600,
            }
        ]
    },
    # Exercises CloudFront's RETRIEVES_CONTENT_FROM edge rule and its
    # s3_bucket_name_from_origin_domain transform (now registered); the
    # classify-skip regression test forces an empty registry to re-trigger
    # the EdgeError path deterministically.
    "list_distributions": {
        "DistributionList": {
            "Items": [
                {
                    "ARN": _DIST_ARN,
                    "DomainName": "d111abcdef.cloudfront.net",
                    "Status": "Deployed",
                    "Enabled": True,
                    "Origins": {
                        "Items": [
                            {
                                "Id": "sam-site-s3",
                                "DomainName": "sam-site.s3.amazonaws.com",
                                "OriginAccessControlId": "E2SLICEOAC0001",
                                "CustomHeaders": {
                                    "Quantity": 1,
                                    "Items": [{"HeaderName": "X-Origin-Verify", "HeaderValue": _CF_CANARY}],
                                },
                            },
                            {
                                # A custom origin with no OAC or OAI, and no custom
                                # header (ListDistributions reports Quantity 0).
                                "Id": "sam-api",
                                "DomainName": "api.samsite.example",
                                "CustomOriginConfig": {"OriginProtocolPolicy": "https-only"},
                                "CustomHeaders": {"Quantity": 0},
                            },
                        ]
                    },
                    "ViewerCertificate": {},
                }
            ]
        }
    },
    # CloudWatch log group — proves the WRITES_LOGS edge resolves
    # (req-aws-collector-edges-7): the log group is keyed by its ARN, and the
    # Lambda's bare LoggingConfig.LogGroup name is placed in the Lambda's own
    # region and account by the source-aware log_group_arn transform, so both
    # ends derive the identical natural_key and the edge is non-dangling.
    "describe_log_groups": {
        "logGroups": [
            {
                "logGroupName": _LOG_GROUP,
                "arn": f"arn:aws:logs:us-east-1:{_ACCOUNT}:log-group:{_LOG_GROUP}:*",
                "logGroupArn": f"arn:aws:logs:us-east-1:{_ACCOUNT}:log-group:{_LOG_GROUP}",
                "retentionInDays": 14,
            }
        ]
    },
    # Route 53: a hosted zone whose A-alias targets the canned CloudFront
    # distribution — proves ROUTES_TRAFFIC resolves non-dangling via the
    # route53 custom_fn's domain->ARN cross-join (req-aws-collector-edges-7;
    # no transform — the custom_fn does the join, edge keyed by CF ARN).
    "list_hosted_zones": {
        "HostedZones": [
            {
                "Id": _ZONE_ID,
                "Name": "samsite.unified-systems.com.",
                "Config": {"PrivateZone": False},
                "ResourceRecordSetCount": 2,
            }
        ]
    },
    "list_resource_record_sets": {
        "ResourceRecordSets": [
            {  # IPv4 alias -> CloudFront
                "Name": "samsite.unified-systems.com.",
                "Type": "A",
                "AliasTarget": {"DNSName": f"{_CF_DOMAIN}."},
            },
            {  # IPv6 alias -> same CloudFront (the standard pair; must
                # dedupe to ONE edge or GRIFT rejects on duplicate_entity_id)
                "Name": "samsite.unified-systems.com.",
                "Type": "AAAA",
                "AliasTarget": {"DNSName": f"{_CF_DOMAIN}."},
            },
            {  # non-alias record — ignored by the custom_fn
                "Name": "txt.samsite.unified-systems.com.",
                "Type": "TXT",
                "ResourceRecords": [{"Value": '"v=spf1 -all"'}],
            },
        ]
    },
    # S3 bucket + hydrate posture — the persist_configuration: true side of
    # the per-entry flag. get_bucket_versioning / get_bucket_policy_status /
    # get_bucket_location fall through to {} (a successful empty response).
    "list_buckets": {"Buckets": [{"Name": _BUCKET, "BucketArn": _BUCKET_ARN}]},
    "get_bucket_encryption": {
        "ServerSideEncryptionConfiguration": {
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
        }
    },
    "get_public_access_block": {
        "PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        }
    },
    # API Gateway v2 HTTP API with a static header mapping carrying a key.
    # get_stages / get_authorizers fall through to {} (no items).
    "get_apis": {"Items": [{"ApiId": _API_ID, "Name": "sam-api", "ProtocolType": "HTTP"}]},
    "get_rest_apis": {"items": [{"id": "rest1", "name": "slice-rest"}]},
    "get_stages": {
        "item": [{"stageName": "prod", "deploymentId": "d1", "tracingEnabled": True, "variables": {"token": _STAGE_CANARY}}],
        "Items": [{"StageName": "prod", "AutoDeploy": True, "StageVariables": {"token": _STAGE_CANARY}}],
    },
    "get_routes": {
        "Items": [
            {"RouteId": "r1", "RouteKey": "POST /orders", "AuthorizationType": "JWT", "AuthorizerId": "a1"},
            {"RouteId": "r2", "RouteKey": "GET /health", "AuthorizationType": "NONE"},
        ]
    },
    "get_integrations": {
        "Items": [
            {
                "IntegrationId": "int1",
                "IntegrationType": "HTTP_PROXY",
                "IntegrationUri": "https://backend.example.com",
                "RequestParameters": {"append:header.x-api-key": _APIGW_CANARY},
            }
        ]
    },
    # Cognito user pool whose SMS role assumption uses an external id.
    "list_user_pools": {"UserPools": [{"Id": _POOL_ID, "Name": "sam-pool"}]},
    "list_user_pool_clients": {"UserPoolClients": [{"ClientId": "clientabc", "UserPoolId": _POOL_ID, "ClientName": "web"}]},
    "describe_user_pool_client": {
        "UserPoolClient": {"UserPoolId": _POOL_ID, "ClientId": "clientabc", "ClientName": "web", "ClientSecret": _CLIENT_CANARY, "AllowedOAuthFlows": ["code"]}
    },
    "list_identity_providers": {"Providers": [{"ProviderName": "corp", "ProviderType": "OIDC"}]},
    "describe_identity_provider": {
        "IdentityProvider": {"UserPoolId": _POOL_ID, "ProviderName": "corp", "ProviderType": "OIDC", "ProviderDetails": {"client_id": "x", "client_secret": _IDP_CANARY}}
    },
    "describe_load_balancers": {"LoadBalancers": [{"LoadBalancerArn": _LB_ARN, "Type": "application", "LoadBalancerName": "slice-lb", "DNSName": "slice-lb.example"}]},
    "describe_listeners": {
        "Listeners": [
            {
                "ListenerArn": _LISTENER_ARN,
                "LoadBalancerArn": _LB_ARN,
                "Port": 443,
                "Protocol": "HTTPS",
                "DefaultActions": [{"Type": "authenticate-oidc", "AuthenticateOidcConfig": {"ClientId": "x", "ClientSecret": _LISTENER_CANARY}}],
            }
        ]
    },
    "describe_user_pool": {
        "UserPool": {
            "Id": _POOL_ID,
            "Name": "sam-pool",
            "Arn": f"arn:aws:cognito-idp:us-east-1:{_ACCOUNT}:userpool/{_POOL_ID}",
            "MfaConfiguration": "OFF",
            "SmsConfiguration": {
                "SnsCallerArn": f"arn:aws:iam::{_ACCOUNT}:role/sam-sms",
                "ExternalId": _COGNITO_CANARY,
            },
        }
    },
    "list_clusters": {"clusterArns": [_ECS_CLUSTER]},
    "describe_clusters": {
        "clusters": [{"clusterArn": _ECS_CLUSTER, "clusterName": "slice", "status": "ACTIVE", "tags": []}]
    },
    "list_services": {"serviceArns": [_ECS_SERVICE]},
    "describe_services": {
        "services": [
            {
                "serviceArn": _ECS_SERVICE,
                "serviceName": "web",
                "clusterArn": _ECS_CLUSTER,
                "status": "ACTIVE",
                "desiredCount": 1,
                "runningCount": 1,
                "launchType": "FARGATE",
                "tags": [{"key": "team", "value": "core"}],
            }
        ]
    },
    "list_tasks": {"taskArns": [_ECS_TASK]},
    "describe_tasks": {
        "tasks": [
            {
                "taskArn": _ECS_TASK,
                "clusterArn": _ECS_CLUSTER,
                "lastStatus": "RUNNING",
                "desiredStatus": "RUNNING",
                "launchType": "FARGATE",
                "platformVersion": "1.4.0",
                "group": "service:web",
                "tags": [{"key": "team", "value": "core"}],
                "containers": [
                    {
                        "containerArn": _ECS_CONTAINER,
                        "name": "app",
                        "image": "registry.example/app:latest",
                        "imageDigest": _ECS_DIGEST,
                        "runtimeId": "rt-1",
                        "lastStatus": "RUNNING",
                    }
                ],
                "overrides": {
                    "containerOverrides": [
                        {
                            "name": "app",
                            "environment": [{"name": "TOKEN", "value": _ECS_ENV_CANARY}],
                            "command": ["run", _ECS_CMD_CANARY],
                        }
                    ]
                },
            }
        ],
        "failures": [],
    },
    # IAM role tags — service side-quest (RGTA excludes IAM roles).
    "list_role_tags": {"Tags": [{"Key": "Owner", "Value": "sam-aydlette"}, {"Key": "Env", "Value": "prod"}]},
    # RGTA sweep result: the Lambda (rgta-source) tagged by its FunctionArn.
    "_rgta_pages": [
        {
            "ResourceTagMappingList": [
                {"ResourceARN": _FN_ARN, "Tags": [{"Key": "Owner", "Value": "sam"}]},
            ]
        }
    ],
}


class _RgtaPaginator:
    def paginate(self, **_kw):
        yield from _CANNED["_rgta_pages"]


class _CannedClient:
    """A boto3-client stand-in: canned ops return payloads, others empty."""

    def can_paginate(self, _method: str) -> bool:
        return False

    def get_paginator(self, _name: str) -> _RgtaPaginator:
        return _RgtaPaginator()

    def __getattr__(self, name: str):
        return lambda **_kw: _CANNED.get(name, {})


class _FakeEvents:
    """No-op botocore event emitter (fake clients fire no real events)."""

    def register(self, _name: str, _handler: object) -> None:
        return None


class _FakeSession:
    """Stands in for a boto3 Session for custom_fn (S3) paths."""

    events = _FakeEvents()

    def client(self, _service: str, **_kwargs: object) -> _CannedClient:
        return _CannedClient()


@pytest.fixture
def _stub_aws(monkeypatch):
    secret = Secret(
        ref=SecretRef(scope="aws_core", key="boto_collector"),
        kind="aws_static_access_key",
        description="test",
        data={
            "access_key_id": "AKIA",
            "secret_access_key": "shh",
            "regions_allowed": ["us-east-1"],
        },
        metadata={},
        source_path=__import__("pathlib").Path("/dev/null"),
    )
    monkeypatch.setattr(cred, "resolve_secret", lambda _ref: secret)
    monkeypatch.setattr(collector_mod, "build_session", lambda _data: _FakeSession())
    monkeypatch.setattr(collector_mod, "client_factory", lambda _s, _r: (lambda _svc: _CannedClient()))
    monkeypatch.setattr(collector_mod, "caller_account_id", lambda *a, **k: _ACCOUNT)


@pytest.mark.django_db
def test_canned_lambda_and_role_land_on_grid(_stub_aws):
    from tap_grid.services import get_edge, get_node

    collector = Boto3Collector(
        fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7())
    )
    run_with_context(collector)

    # Pipeline completed cleanly: a batch imported, no structured errors.
    assert collector._ctx.report.entries("error") == []
    assert any(disposition == "imported" for _, disposition in collector._ctx.produced_batches)
    assert "Collected" in collector._ctx.report.summary

    # The audit ledger drained as exactly one structured run-log entry
    # (req-aws-collector-audit-ledger). Fake clients don't fire botocore
    # events, so `calls` is empty here — the live run is the real proof;
    # this guards the drain wiring + shape.
    ledger_entries = [e for e in collector._ctx.report.entries("info") if e["message_code"] == "AWS_CALL_LEDGER"]
    assert len(ledger_entries) == 1
    assert isinstance(ledger_entries[0]["message_data"]["calls"], list)

    # The Lambda node landed, typed, found by its natural key. Its configuration is stored (every entry stores its
    # response) with its environment variables (aws-core-tap#264, Q114d), less the value under a secret-named key.
    fn = get_node(node_id("aws_core__aws_lambda", _FN_ARN))
    assert fn.name == "sam-handler"
    assert fn.function_arn == _FN_ARN
    assert fn.runtime == "python3.13"
    assert fn.handler == "app.handler"
    assert fn.memory_size == 256
    assert fn.timeout == 30
    assert fn.configuration["FunctionName"] == "sam-handler"
    assert fn.configuration["Environment"]["Variables"] == {"STAGE": "prod"}
    assert "Environment.Variables.DB_PASSWORD" in fn.configuration["_redacted"]

    # Lambda tags came via the RGTA path (joined by FunctionArn).
    assert fn.tags == {"Owner": "sam"}

    # The IAM role node landed (global-scope entry).
    role = get_node(node_id("aws_core__aws_iam_role", _ROLE_ARN))
    assert role.name == "sam-exec"
    assert role.role_arn == _ROLE_ARN
    # IAM role tags came via the service side-quest (ListRoleTags, list_kv).
    assert role.tags == {"Owner": "sam-aydlette", "Env": "prod"}

    # The ASSUMES_ROLE edge resolved by identity — non-dangling because both
    # endpoints were collected this run (two-phase, identity-resolved).
    edge = get_edge(
        edge_between("ASSUMES_ROLE__aws_core", "aws_core__aws_lambda", _FN_ARN, "aws_core__aws_iam_role", _ROLE_ARN).entity_id
    )
    assert edge.edge_type == "ASSUMES_ROLE__aws_core"
    assert str(edge.from_entity_id) == str(node_id("aws_core__aws_lambda", _FN_ARN))
    assert str(edge.to_entity_id) == str(node_id("aws_core__aws_iam_role", _ROLE_ARN))

    # WRITES_LOGS resolves non-dangling (req-aws-collector-edges-7): the log group is keyed by
    # its ARN, and the Lambda's bare LoggingConfig.LogGroup name becomes that same ARN through the
    # source-aware log_group_arn transform (region and account from the Lambda's own ARN).
    lg = get_node(node_id("aws_core__aws_cloudwatch_log_group", _LOG_GROUP_ARN))
    assert lg.name == _LOG_GROUP
    assert lg.log_group_arn == _LOG_GROUP_ARN
    log_edge = get_edge(
        edge_between(
            "WRITES_LOGS__aws_core", "aws_core__aws_lambda", _FN_ARN, "aws_core__aws_cloudwatch_log_group", _LOG_GROUP_ARN
        ).entity_id
    )
    assert log_edge.edge_type == "WRITES_LOGS__aws_core"
    assert str(log_edge.from_entity_id) == str(node_id("aws_core__aws_lambda", _FN_ARN))
    assert str(log_edge.to_entity_id) == str(node_id("aws_core__aws_cloudwatch_log_group", _LOG_GROUP_ARN))

    # The zone holds its record sets (HOLDS_RECORD_SET), and each alias record RESOLVES_TO_TARGET the already-collected
    # CloudFront node by ARN identity (aws-core-tap#220): the custom_fn did the domain->ARN join
    # (req-aws-collector-edges-7). The A and AAAA aliases are two record sets, so two edges, not a duplicate.
    zone = get_node(node_id("aws_core__aws_route53_zone", _ZONE_ID))
    assert zone.name == "samsite.unified-systems.com."
    for record_type in ("A", "AAAA"):
        key = f"ZSLICE000001/samsite.unified-systems.com./{record_type}/"
        record = get_node(node_id("aws_core__aws_route53_record_set", key))
        assert (record.record_name, record.record_type) == ("samsite.unified-systems.com.", record_type)
        held = get_edge(edge_between("HOLDS_RECORD_SET__aws_core", "aws_core__aws_route53_zone", _ZONE_ID, "aws_core__aws_route53_record_set", key).entity_id)
        assert str(held.from_entity_id) == str(node_id("aws_core__aws_route53_zone", _ZONE_ID))
        resolves = get_edge(
            edge_between("RESOLVES_TO_TARGET__aws_core", "aws_core__aws_route53_record_set", key, "aws_core__aws_cloudfront_distribution", _DIST_ARN).entity_id
        )
        assert str(resolves.to_entity_id) == str(node_id("aws_core__aws_cloudfront_distribution", _DIST_ARN))
        assert resolves.properties == {"via": "alias", "evaluate_target_health": None}


@pytest.mark.django_db
def test_unregistered_custom_fn_is_classified_not_fatal(_stub_aws, monkeypatch):
    """An unregistered custom_fn classifies-and-skips; the run still succeeds.

    route53_zones_with_alias_targets and s3_buckets_hydrated now ship
    registered (#19), so — exactly like the transform regression below —
    this forces an empty custom_fn registry to re-trigger the
    classify-and-skip path deterministically, independent of which
    custom_fns ship registered.
    """
    from tap_plugin.aws_core.collectors.boto3_collector.source import CustomFnRegistry

    monkeypatch.setattr(collector_mod, "build_custom_fn_registry", CustomFnRegistry)

    collector = Boto3Collector(
        fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7())
    )
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []
    assert collector._ctx.produced_batches  # run reached submit_grift
    skips = [w for w in collector._ctx.report.entries("warn") if w["message_code"] == "ENTRY_SKIPPED"]
    assert any("route53_zones_with_alias_targets" in s["message"] for s in skips)


@pytest.mark.django_db
def test_unregistered_edge_transform_is_classified_not_fatal(_stub_aws, monkeypatch):
    """Regression (found on a live run): an EdgeError from the edge pass

    (a manifest transform with no registered callable) must be
    classified-and-skipped exactly like an unregistered custom_fn — it must
    not escape and abort the whole run before submit_grift. Forced
    deterministically with an empty transform registry, independent of which
    transforms ship registered.
    """
    from tap_plugin.aws_core.collectors.boto3_collector.edges import TransformRegistry

    from tap_grid.services import get_node

    # build_transform_registry now takes the run's partition (GovCloud readiness,
    # tap-plugin-aws-core#GovCloud); the empty-registry substitution just needs to accept and
    # discard it.
    monkeypatch.setattr(collector_mod, "build_transform_registry", lambda _partition=None: TransformRegistry())

    collector = Boto3Collector(
        fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7())
    )
    run_with_context(collector)

    assert collector._ctx.report.entries("error") == []
    assert collector._ctx.produced_batches  # run reached submit_grift
    skips = [w for w in collector._ctx.report.entries("warn") if w["message_code"] == "ENTRY_SKIPPED"]
    assert any("s3_bucket_name_from_origin_domain" in s["message"] for s in skips)

    # The distribution node still landed — it is appended before the edge
    # pass runs, so the skipped edge does not lose the node.
    dist = get_node(node_id("aws_core__aws_cloudfront_distribution", _DIST_ARN))
    assert dist.distribution_arn == _DIST_ARN


@pytest.mark.django_db
def test_rejected_grift_batch_fails_loudly_not_silently(_stub_aws, monkeypatch):
    """Regression (found live): GRIFT rejects a batch atomically on a hard
    error (e.g. duplicate_entity_id) -> imported=[] skipped=[]. A rejected
    batch is otherwise invisible (0 imported, 0 errors, false green). The
    abort-on-rejection guard now lives in CollectorBase.submit_grift
    (on_rejection="abort" default, req-tap-cares-collector-grift-import-9):
    it records GRIFT_BATCH_REJECTED on the collector's results and raises
    GriftRejectedError, which the task body turns into FAILED. End-to-end
    proof that the base guard fires through the real aws_core run path.
    """
    from tap_cares.exceptions import GriftRejectedError

    class _Issue:
        code = "duplicate_entity_id"
        message = "Duplicate entity_id 'deadbeef'"

    class _Counts:
        batches_imported = 0

    class _Result:
        imported_batches: list = []
        skipped_batches: list = []
        errors = [_Issue()]
        counts = _Counts()

    monkeypatch.setattr("tap_grid.grift.grift_import", lambda *a, **k: _Result())

    collector = Boto3Collector(
        fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7())
    )
    with pytest.raises(GriftRejectedError):
        run_with_context(collector)

    errs = [e for e in collector._ctx.report.entries("error") if e["message_code"] == "GRIFT_BATCH_REJECTED"]
    assert len(errs) == 1
    assert "duplicate_entity_id" in errs[0]["message"]
    assert "nothing landed" in errs[0]["message"]


def _run_collector():
    collector = Boto3Collector(fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7()))
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []


def _entry(entity_type: str) -> dict:
    return next(e for e in manifest_entries() if e["entity_type"] == entity_type)


@pytest.mark.django_db
def test_s3_bucket_persists_its_configuration_with_posture(_stub_aws):
    """A persist_configuration: true entry stores the full envelope,
    hydrate posture and _source included."""
    from tap_grid.services import get_node

    assert _entry("aws_core__aws_s3_bucket")["persist_configuration"] is True
    _run_collector()
    bucket = get_node(node_id("aws_core__aws_s3_bucket", _BUCKET_ARN))
    config = bucket.configuration
    assert config["BucketArn"] == _BUCKET_ARN
    assert config["_source"]["op"] == "s3_buckets_hydrated"
    assert config["_hydrate"]["encryption"]["status"] == "ok"
    rule = config["_hydrate"]["encryption"]["data"]["ServerSideEncryptionConfiguration"]["Rules"][0]
    assert rule["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256"
    pab = config["_hydrate"]["public_access_block"]["data"]["PublicAccessBlockConfiguration"]
    assert pab["BlockPublicPolicy"] is True
    # The typed field is projected from that slot (req-aws-core-fields-9): all four flags on.
    assert bucket.public_access_blocked is True
    assert config["_hydrate_mapping"]["policy"]["op"] == "GetBucketPolicy"


# (entity_type, natural_key, canary, typed field name, expected typed value)
_OFF_CASES = [
    ("aws_core__aws_lambda", _FN_ARN, _ENV_CANARY, "runtime", "python3.13"),
    ("aws_core__aws_cloudfront_distribution", _DIST_ARN, _CF_CANARY, "domain_name", _CF_DOMAIN),
    ("aws_core__aws_apigateway_http_api", _API_ARN, _APIGW_CANARY, "api_id", _API_ID),
    ("aws_core__aws_cognito_user_pool", _POOL_ID, _COGNITO_CANARY, "mfa_configuration", "OFF"),
    ("aws_core__aws_ecs_task", _ECS_TASK, _ECS_ENV_CANARY, "last_status", "RUNNING"),
    ("aws_core__aws_ecs_task", _ECS_TASK, _ECS_CMD_CANARY, "last_status", "RUNNING"),
    ("aws_core__aws_rds_instance", _RDS_ARN, _RDS_CANARY, "publicly_accessible", True),
    ("aws_core__aws_rds_db_cluster", _RDS_CLUSTER_ARN, _RDS_CLUSTER_CANARY, "deletion_protection", True),
    ("aws_core__aws_ec2_ipam_external_resource_verification_token", _IPAM_TOKEN_ARN, _IPAM_TOKEN_CANARY, "name", "tok-1"),
    ("aws_core__aws_dms_endpoint", _DMS_ARN, _DMS_CANARY, "dms_endpoint_arn", _DMS_ARN),
    ("aws_core__aws_codepipeline_webhook", _WEBHOOK_ARN, _WEBHOOK_CANARY, "webhook_arn", _WEBHOOK_ARN),
    ("aws_core__aws_fsx_backup", _FSX_BACKUP_ARN, _FSX_BACKUP_CANARY, "backup_arn", _FSX_BACKUP_ARN),
    ("aws_core__aws_dx_virtual_interface", _DX_VIF, _DX_CANARY, "vlan", 101),
    ("aws_core__aws_codebuild_project", _CB_ARN, _CB_CANARY, "compute_type", "BUILD_GENERAL1_SMALL"),
    ("aws_core__aws_codepipeline_pipeline", _CP_ARN, _CP_CANARY, "execution_mode", "QUEUED"),
    ("aws_core__aws_wafv2_web_acl", _WAF_ACL_ARN, _WAF_CANARY, "default_action", "BLOCK"),
    ("aws_core__aws_wafv2_rule_group", _WAF_GROUP_ARN, _WAF_CANARY, "capacity", 20),
    ("aws_core__aws_wafv2_regex_pattern_set", _WAF_REGEX_ARN, _WAF_CANARY, "pattern_count", 2),
    ("aws_core__aws_elb_listener", _LISTENER_ARN, _LISTENER_CANARY, "port", 443),
    ("aws_core__aws_apigateway_stage", _REST_STAGE_ARN, _STAGE_CANARY, "tracing_enabled", True),
    ("aws_core__aws_apigateway_stage", _HTTP_STAGE_ARN, _STAGE_CANARY, "auto_deploy", True),
    ("aws_core__aws_cognito_user_pool_client", f"{_POOL_ID}:clientabc", _CLIENT_CANARY, "has_secret", True),
    ("aws_core__aws_cognito_identity_provider", f"{_POOL_ID}:corp", _IDP_CANARY, "provider_type", "OIDC"),
]
_OFF_IDS = [f"{case[0]}-{case[2]}" for case in _OFF_CASES]


def _row_dump(node) -> str:
    """Every concrete column value on the node row plus its history rows."""
    values = [getattr(node, f.attname) for f in node._meta.concrete_fields]
    values += [getattr(h, f.attname) for h in node.history.all() for f in h._meta.concrete_fields]
    return json.dumps(values, default=str)


#: Canaries planted where the response holds operator-authored content that AWS does not mark sensitive and no secret
#: key names: a header mapping, a command line, a WAF match string. These are collected (req-aws-collector-redaction-4).
_STORED_BY_POLICY = {_ECS_CMD_CANARY, _WAF_CANARY}


@pytest.mark.django_db
@pytest.mark.parametrize(("entity_type", "natural_key", "canary", "field", "value"), _OFF_CASES, ids=_OFF_IDS)
def test_secret_material_is_removed_and_the_rest_is_stored(_stub_aws, monkeypatch, entity_type, natural_key, canary, field, value):
    """Every entry stores its response (req-aws-collector-redaction-1). A secret planted in it (a password, a key, an
    environment variable, a client secret) is in neither the GRIFT document nor the stored row nor its history; content an
    operator wrote that is not secret material is stored.

    Checked at both boundaries: the document handed to submit_grift, and the stored node row with its history rows.
    """
    from tap_grid.services import get_node

    assert _entry(entity_type)["persist_configuration"] is True
    submitted: list[str] = []
    real_submit = Boto3Collector._submit

    def _capture(self, document, **kwargs):
        submitted.append(json.dumps(document, default=str))
        return real_submit(self, document, **kwargs)

    monkeypatch.setattr(Boto3Collector, "_submit", _capture)
    _run_collector()

    assert len(submitted) == 1
    node = get_node(node_id(entity_type, natural_key))
    assert node.configuration["_source"]["why"] == _entry(entity_type)["why"]
    assert getattr(node, field) == value  # typed projection unaffected
    if canary in _STORED_BY_POLICY:
        assert canary in json.dumps(node.configuration)
    else:
        assert canary not in submitted[0]
        assert canary not in _row_dump(node)
        assert node.configuration["_redacted"]


@pytest.mark.django_db
@pytest.mark.parametrize(("entity_type", "natural_key", "canary", "field", "value"), _OFF_CASES, ids=_OFF_IDS)
def test_flag_is_what_stores_the_response(_stub_aws, monkeypatch, entity_type, natural_key, canary, field, value):
    """The entry's flag is the only switch: false, the next collection replaces the stored configuration with ``{}``."""
    from tap_grid.services import get_node

    entry = _entry(entity_type)
    _run_collector()
    assert get_node(node_id(entity_type, natural_key)).configuration != {}

    monkeypatch.setitem(entry, "persist_configuration", False)
    _run_collector()
    node = get_node(node_id(entity_type, natural_key))
    assert node.configuration == {}
    assert getattr(node, field) == value


@pytest.mark.django_db
def test_promoted_security_facts_land_with_the_stored_configuration(_stub_aws):
    """The security facts are typed fields, and the four types that used to be off now store their configuration
    without the secret material."""
    from tap_grid.services import get_node

    _run_collector()

    fn = get_node(node_id("aws_core__aws_lambda", _FN_ARN))
    assert fn.vpc_subnet_ids == ["subnet-0aaa1111", "subnet-0bbb2222"]
    assert fn.vpc_security_group_ids == ["sg-0ccc3333"]
    edge_fn = get_node(node_id("aws_core__aws_lambda", _FN_NO_VPC_ARN))
    assert edge_fn.vpc_subnet_ids == []  # not in a VPC
    assert edge_fn.vpc_security_group_ids == []

    dist = get_node(node_id("aws_core__aws_cloudfront_distribution", _DIST_ARN))
    assert dist.origin_access == {"sam-site-s3": "oac", "sam-api": "none"}

    api = get_node(node_id("aws_core__aws_apigateway_http_api", _API_ARN))
    assert api.route_authorization_types == {"POST /orders": "JWT", "GET /health": "NONE"}

    for node in (fn, edge_fn, dist, api):
        assert node.configuration["_source"]
    assert get_node(node_id("aws_core__aws_cognito_user_pool", _POOL_ID)).configuration["_source"]


@pytest.mark.django_db
def test_denied_routes_listing_stores_null_over_an_earlier_map(_stub_aws, monkeypatch):
    """A later denied GetRoutes must replace the stored map with NULL, not
    leave the last map in place: a stale map could hide a newly open route."""
    from botocore.exceptions import ClientError

    from tap_grid.services import get_node

    _run_collector()
    api_id = node_id("aws_core__aws_apigateway_http_api", _API_ARN)
    assert get_node(api_id).route_authorization_types == {"POST /orders": "JWT", "GET /health": "NONE"}

    def _denied(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetRoutes")

    monkeypatch.setattr(_CannedClient, "get_routes", _denied, raising=False)
    _run_collector()
    assert get_node(api_id).route_authorization_types is None


@pytest.mark.django_db
def test_origin_header_presence_lands_and_the_value_never_does(_stub_aws, monkeypatch):
    """Each origin's custom-header presence is a typed
    field; the secret-shaped header value (and the header name) appears in no
    field, not in the GRIFT batch, and not in the stored row or its history.
    An origin without headers records ``False``, an observed absence, not a
    missing key or ``null``."""
    from tap_grid.services import get_node

    submitted: list[str] = []
    real_submit = Boto3Collector._submit

    def _capture(self, document, **kwargs):
        submitted.append(json.dumps(document, default=str))
        return real_submit(self, document, **kwargs)

    monkeypatch.setattr(Boto3Collector, "_submit", _capture)
    _run_collector()

    dist = get_node(node_id("aws_core__aws_cloudfront_distribution", _DIST_ARN))
    assert dist.origin_custom_headers_present == {"sam-site-s3": True, "sam-api": False}
    assert dist.origin_custom_headers_present["sam-api"] is False  # absence, not unobserved

    assert len(submitted) == 1
    assert _CF_CANARY not in json.dumps(dist.origin_custom_headers_present)
    assert _CF_CANARY not in submitted[0]
    assert _CF_CANARY not in _row_dump(dist)
    assert "X-Origin-Verify" not in json.dumps(dist.origin_custom_headers_present)  # the typed field holds presence only
    assert dist.history.exists()


@pytest.mark.django_db
def test_ecs_tree_lands_with_the_digest_and_its_edges(_stub_aws):
    """req-aws-collector-ecs-3, -4, -6, -7, -8: one run imports the cluster, service, task and container
    through core's GRIFT validation (so the tags trap would reject the batch here), with the digest verbatim
    and the RUNS_* edges wired."""
    from tap_grid.services import get_node

    _run_collector()
    container = get_node(node_id("aws_core__aws_ecs_container", _ECS_CONTAINER))
    assert container.image == "registry.example/app:latest"
    assert container.image_digest == _ECS_DIGEST
    assert container.configuration["_source"]
    task = get_node(node_id("aws_core__aws_ecs_task", _ECS_TASK))
    assert (task.cluster_arn, task.group, task.platform_version) == (_ECS_CLUSTER, "service:web", "1.4.0")
    assert task.tags == {"team": "core"}
    assert task.started_at is None  # canned task has no startedAt: unobserved, not ""
    assert get_node(node_id("aws_core__aws_ecs_service", _ECS_SERVICE)).tags == {"team": "core"}
    cluster, service = "aws_core__aws_ecs_cluster", "aws_core__aws_ecs_service"
    edge_between("RUNS_SERVICE__aws_core", cluster, _ECS_CLUSTER, service, _ECS_SERVICE)
    edge_between("RUNS_TASK__aws_core", cluster, _ECS_CLUSTER, "aws_core__aws_ecs_task", _ECS_TASK)
    edge_between("RUNS_TASK__aws_core", service, _ECS_SERVICE, "aws_core__aws_ecs_task", _ECS_TASK)
    edge_between(
        "RUNS_CONTAINER__aws_core", "aws_core__aws_ecs_task", _ECS_TASK, "aws_core__aws_ecs_container", _ECS_CONTAINER
    )


@pytest.mark.django_db
def test_ecs_describe_denied_still_imports_the_nodes_with_a_gap(_stub_aws, monkeypatch):
    """req-aws-collector-ecs-10: with every Describe denied, the cluster, service and task still pass core's
    GRIFT validation from their listed ARNs (nulls for what was not read), each denial is a HYDRATE_GAP
    warning, and no container is invented."""
    from botocore.exceptions import ClientError

    from tap_grid.services import get_node

    def _denied(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "Describe")

    for op in ("describe_clusters", "describe_services", "describe_tasks"):
        monkeypatch.setattr(_CannedClient, op, _denied, raising=False)
    collector = Boto3Collector(fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7()))
    run_with_context(collector)
    assert collector._ctx.report.entries("error") == []

    cluster = get_node(node_id("aws_core__aws_ecs_cluster", _ECS_CLUSTER))
    service = get_node(node_id("aws_core__aws_ecs_service", _ECS_SERVICE))
    task = get_node(node_id("aws_core__aws_ecs_task", _ECS_TASK))
    assert (cluster.name, service.name, task.name) == ("slice", "web", "aaaa1111")
    assert task.last_status is None and task.group is None  # not read: null, never ""
    gaps = [w for w in collector._ctx.report.entries("warn") if w["message_code"] == "HYDRATE_GAP"]
    assert {g["message_data"]["entity_type"] for g in gaps} >= {
        "aws_core__aws_ecs_cluster",
        "aws_core__aws_ecs_service",
        "aws_core__aws_ecs_task",
    }
    assert find_node_id("aws_core__aws_ecs_container", _ECS_CONTAINER) is None


def _collect_once() -> Boto3Collector:
    collector = Boto3Collector(
        fake_config(collector_entity_id=uuid.uuid7(), collection_job_entity_id=uuid.uuid7())
    )
    run_with_context(collector)
    return collector


@pytest.mark.django_db
def test_a_failed_tag_read_leaves_stored_tags_and_an_empty_read_clears_them(_stub_aws, monkeypatch):
    """aws-core-tap#111 on core >= 0.3.1 (keep-absent upsert, tap#1128).

    Run 1 stores tags through both lanes (RGTA for the Lambda, ListRoleTags for the role). Run 2 has
    the RGTA sweep refused and ListRoleTags denied: both tag sets must survive the upsert. Run 3
    answers an empty tag set for both: that is a real answer and clears them.
    """
    from botocore.exceptions import ClientError

    from tap_grid.services import get_node

    _collect_once()
    lam, role = node_id("aws_core__aws_lambda", _FN_ARN), node_id("aws_core__aws_iam_role", _ROLE_ARN)
    assert get_node(lam).tags == {"Owner": "sam"}
    assert get_node(role).tags == {"Owner": "sam-aydlette", "Env": "prod"}

    def denied_sweep(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetResources")

    def denied_role_tags(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "ListRoleTags")

    with monkeypatch.context() as m:
        m.setattr(_RgtaPaginator, "paginate", denied_sweep)
        m.setattr(_CannedClient, "list_role_tags", denied_role_tags, raising=False)
        second = _collect_once()
    assert any(w["message_code"] == "RGTA_SWEEP_SKIPPED" for w in second._ctx.report.entries("warn"))
    assert get_node(lam).tags == {"Owner": "sam"}
    assert get_node(role).tags == {"Owner": "sam-aydlette", "Env": "prod"}

    with monkeypatch.context() as m:
        m.setitem(_CANNED, "_rgta_pages", [{"ResourceTagMappingList": []}])
        m.setitem(_CANNED, "list_role_tags", {"Tags": []})
        _collect_once()
    assert get_node(lam).tags == {}
    assert get_node(role).tags == {}


@pytest.mark.django_db
def test_a_node_first_seen_on_an_unread_run_has_null_tags_not_an_empty_map(_stub_aws, monkeypatch):
    """`tags` is nullable and starts null (migration 0021): "not read" is not "read, untagged"."""
    from botocore.exceptions import ClientError

    from tap_grid.services import get_node

    def denied_sweep(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetResources")

    def denied_role_tags(self, **_kw):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "ListRoleTags")

    monkeypatch.setattr(_RgtaPaginator, "paginate", denied_sweep)
    monkeypatch.setattr(_CannedClient, "list_role_tags", denied_role_tags, raising=False)
    _collect_once()
    assert get_node(node_id("aws_core__aws_lambda", _FN_ARN)).tags is None
    assert get_node(node_id("aws_core__aws_iam_role", _ROLE_ARN)).tags is None
