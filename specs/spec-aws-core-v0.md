# AWS Core Plugin Specification

## Philosophy

The AWS Core plugin provides the foundational resource-type models needed to represent a modern AWS cloud application inside TAP's graph. The plugin favors granularity over abstraction — each AWS resource type that matters for security, compliance, or operations is its own model with typed fields, rather than a generic "cloud resource" blob. This makes the graph queryable, the edges meaningful, and the visualization useful.

The plugin deliberately models resource types, not the AWS service catalog itself. EC2 Instance, S3 Bucket, and VPC are resource types that exist in a running AWS account. "Amazon EC2" as a product page on aws.amazon.com is not modeled — it has no state to track and no edges to traverse.

v0 is intentionally scoped to the "meat and potatoes" AWS resources common to most major infrastructures. The plugin is designed to grow as new resource types prove necessary, with a catalog refresh skill that can detect and propose additions.

## Goals

|    |              |                                                                 |
| :---: | ---       | ---                                                             |
| 1. | Granular      | Each resource type is its own model with typed fields and a configuration JSONField for full metadata |
| 2. | Queryable     | Key fields (instance IDs, ARNs, states) are indexed Django fields, not buried in JSON |
| 3. | Connected     | Semantically meaningful edge types express security, operational, and structural relationships |
| 4. | Refreshable   | Reference data (regions, AZs) is maintained by an automated catalog refresh skill |
| 5. | Portable      | The plugin lives in its own git repo and integrates into TAP as a git submodule |

## Requirements

| RID | Name | Status | Notes |
| --- | --- | :---: | --- |
| req-aws-core-scope | [Plugin Scope](#plugin-scope) | Implemented | Defines what the plugin covers and excludes |
| req-aws-core-models | [Resource-Type Models](#resource-type-models) | Implemented | Typed resource-type models; manifest is the canonical inventory |
| req-aws-core-fields | [Field Design](#field-design) | Implemented | Hybrid typed fields + configuration JSONField |
| req-aws-core-edges | [Edge Types](#edge-types) | Implemented | Semantic edge vocabulary; manifest is the canonical inventory |
| req-aws-core-reference | [Reference Data](#reference-data) | Implemented | Regions and AZs as GRIFT seed data |
| req-aws-core-icons | [Icon Assets](#icon-assets) | Implemented | SVG icons per the TAP grid icon spec |
| req-aws-core-computing-core | [Computing Core Alignment](#computing-core-alignment) | Proposed | Future AWS-to-generic mapping belongs here rather than in `computing_core` |
| req-aws-core-validation | [Plugin Validation](#plugin-validation) | Implemented | Passes TAP plugin validation at all three levels |
| req-aws-core-organizations | [Organizations Tree](#organizations-tree) | Implemented | Organization (as its own root), OU and SCP design vocabulary; the tree and SCP attachment edges |
| req-aws-core-organizations-collect | [Organizations Tree Collection And Reconciliation](#organizations-tree-collection-and-reconciliation) | Implemented | A collector for the Organizations tree; two new parent -> child containment edges with completeness surfaces; `OrganizationalUnitFalsifier` / `AccountFalsifier` |
| req-aws-core-identity-center | [IAM Identity Center](#iam-identity-center) | Implemented | Identity Center instance design vocabulary and its open edge to an external identity provider |
| req-aws-core-iam-credentials | [IAM Credential Hygiene](#iam-credential-hygiene) | Implemented | Access keys, SSH public keys, signing certificates and service-specific credentials as nodes contained by their user, each with a surface per user and a falsifier; the root user from the credential report; the password policy on the account; the login profile on the user. `GenerateCredentialReport` only behind an operator option, a written exception to the read-only invariant (aws-core-tap#282) |
| req-aws-core-iam-policy-documents | [IAM Policy Documents, Inline Policies And Group Membership](#iam-policy-documents-inline-policies-and-group-membership) | Proposed | A customer-managed policy's default-version document on the policy node; inline policies as nodes contained by their user, role or group, each with its document, a surface per principal and a falsifier; group membership as `MEMBER_OF_IAM_GROUP` from each user to its group, read with `GetGroup`. Documents stored as AWS returns them, never evaluated (aws-core-tap#358) |
| req-aws-core-transit-gateway | [Transit Gateway](#transit-gateway) | Implemented | Transit gateway and attachment design vocabulary; attachment, VPC and peering edges |
| req-aws-core-placement | [Resource Placement](#resource-placement) | Implemented | Account, VPC and subnet placement edges; a VPC contains its subnets |
| req-aws-core-account-dimension | [Account Membership Is A Dimension](#account-membership-is-a-dimension) | Implemented | A resource's account is the `aws_account` dimension; `BELONGS_TO_ACCOUNT` is written only for a different owner (aws-core-tap#81) |
| req-aws-core-direct-connect | [Direct Connect](#direct-connect) | Implemented | Connection, DX gateway and virtual interface design vocabulary; the TGW association reuses the attachment |
| req-aws-core-privatelink | [PrivateLink](#privatelink) | Implemented | Endpoint service and VPC endpoint design vocabulary |
| req-aws-core-dns-firewall | [Route 53 Resolver DNS Firewall](#route-53-resolver-dns-firewall) | Implemented | Rule group with typed domain-list summary; VPC association edge |
| req-aws-core-private-ca | [ACM Private CA](#acm-private-ca) | Implemented | Private CA design vocabulary and the issuer edge |
| req-aws-core-codepipeline | [CodePipeline Pipeline](#codepipeline-pipeline) | Implemented | Pipeline design vocabulary: ARN identity, stage names, pipeline type, execution mode. No collector yet |
| req-aws-core-codebuild | [CodeBuild Project](#codebuild-project) | Implemented | Build project design vocabulary: ARN identity, image, compute type, source type, VPC attachment. No collector yet |
| req-aws-core-deploy-flow-edges | [Deploy-Flow Edges](#deploy-flow-edges) | Implemented | A pipeline retrieves its S3 source and runs a build project; a function writes a bucket; a function or project retrieves a secret; the pipeline and project assume a role |
| req-aws-core-page-dashboard | [AWS Pages](#aws-pages) | Implemented | `/aws`: count tiles, the estate as one picture, accounts per OU, boundary scope |
| req-aws-core-page-organization | [AWS Pages](#aws-pages) | Implemented | `/aws/organization`: the OU tree as nested boxes, SCP attachments, account placement |
| req-aws-core-page-network | [AWS Pages](#aws-pages) | Implemented | `/aws/network`: transit gateways, attachments, VPCs around their subnets, gateways, firewalls, Direct Connect |
| req-aws-core-panel-counts | [AWS Pages](#aws-pages) | Implemented | The `aws-counts` panel type: count tiles over the estate |
| req-aws-core-page-scps | [AWS Pages](#aws-pages) | Implemented | `/aws/scps`: every SCP, its statements and attachments, the Deny statements as a rulebook |
| req-aws-core-page-security-groups | [AWS Pages](#aws-pages) | Implemented | `/aws/security-groups`: security groups by VPC with rule counts, groups open to the internet or allowing every protocol |
| req-aws-core-page-baseline | [AWS Pages](#aws-pages) | Implemented | `/aws/baseline`: the security baseline per account and region, each control on, off or unknown |
| req-aws-core-panel-baseline | [AWS Pages](#aws-pages) | Implemented | The `aws-baseline` panel type: the baseline matrix, unknown never shown as off |
| req-aws-core-panel-scp-rulebook | [AWS Pages](#aws-pages) | Implemented | The `aws-scp-rulebook` panel type: SCP statements of one effect written out as rules |
| req-aws-core-layout-hints | [AWS Pages](#aws-pages) | Implemented | Placement read from a node's own `layout:*` tags; where the organization's top level carries none, it is placed best-effort by OU role (amended 2026-10-02) |
| req-aws-core-nongoals | [v0 Non-Goals](#v0-non-goals) | Proposed | Explicitly deferred concerns |
| req-aws-core-reconcile-falsifiers | [Reconciliation Foundation — Falsifiers](#reconciliation-foundation--falsifiers) | Amended | `[falsifiers]` manifest table, base `_AwsFalsifier`, `SubnetFalsifier`; account/org's original "excluded by design" is narrowed — `AwsAccount` now has both a falsifier and containment, see the rows below |
| req-aws-core-reconcile-containment | [Account-Scoped Containment — IAM & S3 Reconcile](#account-scoped-containment--iam--s3-reconcile) | Implemented | Five NEW `AwsAccount` → owned-type containment edges (IAM role/user/policy, OIDC provider, S3 bucket); `IamOidcProviderFalsifier`; collector-emitted completeness per listing |
| req-aws-core-regional-containment | [Region-Scoped Containment](#region-scoped-containment) | Implemented | `aws_account_region` (account × region footprint), `HOSTS_*` containment edges, per-region completeness surfaces; VPC, subnet, EC2 instance, security group |
| req-aws-core-organization-membership | [Organization Membership](#organization-membership) | Proposed | An account leaving the organization ends its membership, never the account: `aws_organization_membership` contained by the organization, `ENROLLS_ACCOUNT` re-sourced as a reference, `MembershipFalsifier` replaces `AccountFalsifier` (ruling 2026-09-30) |
| req-aws-core-organizations-completeness | [Organizations Completeness](#organizations-completeness) | Proposed | Root tags, enabled policy types, enabled service access, delegated administration, the other GovCloud-allowed policy types, a retirement path for policies; SCP and RCP statements and tag-policy rules as contained nodes |
| req-aws-core-network-plane | [Network Plane Collection](#network-plane-collection) | Proposed | Route tables + routes, IGW, NAT, EIP, NACLs + entries, SG rules, VPC endpoints, flow logs, ENIs, TGW + attachments + route tables + routes, peering, Route 53 Resolver; each with tags lane and retirement path |
| req-aws-core-account-footprint | [Account Owns Its Region Footprints](#account-owns-its-region-footprints) | Proposed | `OWNS_REGION_FOOTPRINT` account → footprint containment; a never-drop `FootprintFalsifier` |
| req-aws-core-contained-type-triple | [Every Contained Type Has Its Three Parts](#every-contained-type-has-its-three-parts) | Proposed | Every (parent, edge type) the epic adds has containment, a completeness surface and a falsifier; empty parents are complete-empty; unfinished listings are incomplete |
| req-aws-core-reference-derivation | [Reference Edges Declare What They Derive From](#reference-edges-declare-what-they-derive-from) | Proposed | Every emitted reference edge names its source payload, ready for core edge re-derivation; last-seen edges listed |
| req-aws-core-partition-pairing | [Account Partition And GovCloud Pairing](#account-partition-and-govcloud-pairing) | Proposed | `AwsAccount.partition`; `PAIRED_WITH_ACCOUNT` GovCloud → commercial, declared (not discoverable from the GovCloud side); no vending model (ruling 2026-09-30) |
| req-aws-core-ssm-patch-state | [SSM Patch And Compliance State](#ssm-patch-and-compliance-state) | Implemented | Managed instances with their last patch operation as typed fields, the EC2 instance and baseline they link to, shared patch nodes reached by `REPORTS_PATCH` for the patches that need action only (Q147), compliance summaries and non-Patch items as nodes; no cap (aws-core-tap#281) |
| req-aws-core-ssm-baselines | [SSM Patch Baselines, Defaults And Patch Groups](#ssm-patch-baselines-defaults-and-patch-groups) | Implemented | Every patch baseline, AWS's as one shared node per region keyed by its ARN under AWS's account, each account's default baseline per operating system and region, and patch groups with their baselines and member instances (aws-core-tap#281, Q139a option 2, Q139b) |
| req-aws-core-ssm-compliance | [SSM Patch State In compliance_core](#ssm-patch-state-in-compliance_core) | Implemented | Behind its own off-by-default switch `ssm_compliance_findings`, the run's last step links each patch to compliance_core's vulnerability for every CVE it names (`RESOLVES_VULNERABILITY`) and writes a neutral finding per exposed (instance, CVE), carried by the instance, from the stored patch state (aws-core-tap#281, Q141a to c) |
| req-aws-core-host-group-action | [Host Group Action](#host-group-action) | Implemented | One configurable action, `aws_core:host_groups`, fills computing_core's host groups from the grid: one per Auto Scaling group and one per declared EC2 tag `Key=Value` across every account, each holding the hosts its instances represent; each source declared, memberships no longer true removed on the next run (SAV-2 stackarmor-vdr-tap#61; George 2026-12-10, Q12 and Q15) |
| req-aws-core-host-keys | [AWS Host And Group Keys](#aws-host-and-group-keys) | Implemented | aws_core owns the AWS conventions on computing_core's generic host and host group keys: the `aws-ec2` host type, the `aws-autoscaling-group` (`account:region:name`) and `aws-tag` (encoded `Key=Value`) group types, their builders and shape checks; it imports no AWS name from computing_core (George, 2026-12-10, via atc2, Q25) |
| req-aws-core-lambda-policy | [Lambda Resource Policy](#lambda-resource-policy) | Implemented | Each Lambda function's, alias's and published version's own resource-based policy (`lambda:GetPolicy`), stored raw and summarised: other accounts, services, wildcard, unconditioned; `PERMITS_ACCOUNT` to each other account; no policy kept apart from not read (aws-core-tap#290) |

### Plugin Scope
----
RID: `req-aws-core-scope`

Status: `Implemented`

The AWS Core plugin models the resource types needed to represent a running AWS cloud environment.

#### Implementation

The plugin covers:

- compute resources (EC2, Lambda, ECS, EKS)
- container infrastructure (ECR)
- storage (S3, EBS)
- databases (RDS, DynamoDB, ElastiCache, Elasticsearch/OpenSearch)
- networking (VPC, Subnet, Security Group, Network ACL, Internet Gateway, NAT Gateway, Elastic IP, Route Table, ALB, ELB, Target Group, Route 53, Network Firewall, Transit Gateway, Transit Gateway Attachment, Direct Connect connection / gateway / virtual interface, VPC endpoint and endpoint service, Route 53 Resolver DNS Firewall rule group)
- identity and access (IAM User, IAM Role, IAM Policy, IAM OIDC Provider, IAM Identity Center instance, and an IAM user's access keys, SSH public keys, signing certificates and service-specific credentials, and the root user)
- organization structure (Organization, Organizational Unit, Service Control Policy)
- security and configuration (ACM Certificate, ACM Private CA, Secrets Manager, SSM Parameter Store)
- developer tools (CodePipeline pipeline, CodeBuild project)
- AI services (Bedrock, SageMaker)
- infrastructure reference (Region, Availability Zone, Account)

The plugin's reference data covers the commercial (`aws`) and AWS GovCloud (US) (`aws-us-gov`) partitions; the China and isolated partitions are excluded. The collector reads either supported partition (`spec-aws-core-collector-v0.md` `req-aws-collector-partition`).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-scope-1 | Resource Type Granularity | Implemented | Each AWS resource type is modeled as its own TAP model, not a generic cloud resource. | |
| req-aws-core-scope-2 | Commercial and GovCloud Regions | Implemented | Reference data covers the standard commercial AWS regions and the two AWS GovCloud (US) regions (`us-gov-west-1`, `us-gov-east-1`); the China and isolated partitions are excluded. | GovCloud regions added in regions seed v0.2.0. Collection in GovCloud is `req-aws-collector-partition`. |
| req-aws-core-scope-3 | Common Infrastructure Focus | Implemented | v0 covers resource types common to most major AWS deployments. | |

#### Future

Expand to include additional services as they prove necessary for security, compliance, or operations use cases. CloudFront, WAF, CloudWatch, SNS/SQS, Step Functions, and API Gateway are likely candidates. The catalog refresh skill should detect and propose additions.

### Resource-Type Models
----
RID: `req-aws-core-models`

Status: `Implemented`

The plugin declares TAP-managed resource-type models organized by category. The
plugin manifest (`tap-plugin.toml`) is the authoritative inventory and
`validate_plugin` enforces that every declared model loads and creates — the
spec documents the categories, not a frozen count (a count is derived state that
drifts on every model added; the manifest + validator own "which models exist").

#### Implementation

| Category | Models |
| --- | --- |
| Infrastructure | AwsRegion, AvailabilityZone, AwsAccount |
| Organization | AwsOrganization, AwsOrganizationalUnit, AwsServiceControlPolicy |
| Compute | Ec2Instance, LambdaFunction, EcsCluster, EcsService, EcsTask, EksCluster |
| Containers | EcrRepository |
| Storage | S3Bucket, EbsVolume |
| Database | RdsInstance, DynamoDbTable, ElasticsearchDomain, ElasticacheCluster |
| Networking | Vpc, Subnet, SecurityGroup, NetworkAcl, InternetGateway, NatGateway, ElasticIp, RouteTable, Alb, Elb, TargetGroup, Route53HostedZone, NetworkFirewall, CloudfrontDistribution, TransitGateway, TransitGatewayAttachment, DxConnection, DxGateway, DxVirtualInterface, VpcEndpointService, VpcEndpoint, Route53ResolverFirewallRuleGroup |
| Identity/Security | IamUser, IamRole, IamPolicy, IamAccessKey, IamSshPublicKey, IamSigningCertificate, IamServiceSpecificCredential, IamRootUser, AcmCertificate, SecretsManagerSecret, SsmParameter, AwsIdentityCenterInstance, AcmPrivateCa |
| AI | BedrockModel, SagemakerEndpoint |
| Observability | CloudwatchLogGroup |
| Integration | EventbridgeRule |
| Developer tools | CodepipelinePipeline, CodebuildProject |

All models follow the TAP BaseModel contract with `ENTITY_TYPE`, `ENTITY_NAME`, `ENTITY_DESCRIPTION`, `ENTITY_ICON`, `FIELD_CRUD_SCHEMA`, `FIELD_VALIDATION_SCHEMA`, and `CREATE_REQUIRED`.

#### Known Constraints

The Django field name `instance_type` collides with `django-simple-history`'s `HistoricalRecord.instance_type` internal attribute. Models that would naturally use `instance_type` must use an alternative name:

- `Ec2Instance` uses `ec2_type`
- `ElasticsearchDomain` uses `node_type`
- `SagemakerEndpoint` uses `endpoint_instance_type`

This is a django-simple-history limitation, not a TAP design choice. The collision was detected by the plugin validation system's `runs` level.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-models-1 | Manifest-Canonical Inventory | Implemented | Models are declared in `tap-plugin.toml` and enforced by `validate_plugin` (every declared model loads and `create_node` succeeds). The spec documents categories, not a frozen count. | Replaces the prior "N models declared" census — derived state that drifted on every add. |
| req-aws-core-models-2 | BaseModel Contract | Implemented | All models follow TAP's BaseModel contract. | |
| req-aws-core-models-3 | History Tracking | Implemented | Every model keeps automatic history tracking via django-simple-history, except the published-version types, which declare `TRACK_HISTORY = False` (tap `req-grid-history-optout`, core >= 0.4.0) because AWS never changes a published version: BedrockFlowVersion, ConnectContactFlowModuleVersion, ConnectContactFlowVersion, the eight Greengrass v1 `*DefinitionVersion`/`GroupVersion` types, LambdaLayerVersion and StepfunctionsStateMachineVersion. A "version" type that stores a field AWS can change after publishing (a status, a default flag, an updatable description, tags, or a listing that includes the mutable draft) keeps history. | Ruled aws-build Q86a-c (2026-11-17). Migration 0056 drops the history tables. `tests/test_history_optout.py`. |
| req-aws-core-models-4 | Collector Demo Models | Implemented | CloudfrontDistribution, CloudwatchLogGroup, EventbridgeRule added for the boto3 collector demo (see `spec-aws-core-collector-v0.md` req-aws-collector-model-deps). | Migration 0002; validate_plugin `runs` PASS; aws_core suite 15/15. |
| req-aws-core-models-5 | Event Time Declared | In Development | Every model is in one of three states (tap `req-grid-entity-event-time`). **Declared**: an `Interval` (or, for a thing that happened at one time, a `Moment`) on AWS's own value, never a collection time. Either a typed field that holds a zoned date-time or FHIR text, or a member of `configuration` (core rules 29 and 30, core with tap PR 1340), where the collector stores the AWS answer as sent: the item at the root, a detail call under `_hydrate.detail.data`, a hydrate slot under `_hydrate.<slot>.data`. A value in a form of AWS's own is read through a reader function (core rules 23 to 28): core's `from_epoch_seconds` / `from_epoch_milliseconds` where AWS documents the unit, or `tap_plugin.aws_core.times` (`offset_without_colon`, Lambda's `+0000`; `either_created_date`, given an API Gateway stage's whole `configuration`, since REST stages spell the member `createdDate` and HTTP/WebSocket stages `CreatedDate`). A long-lived type starts at its creation (kind `created`) and names an end only where AWS states one, such as an expiry, a deletion or a stop, read from the same answer as its start (core rule 8). A finding is declared at its creation (core rule 13), or, for Inspector, which states none, at its first observation (`first_seen`). An ECS task is the interval it ran (`occurred`). A network analysis is a run that happened (`occurred`), read from typed fields (`req-aws-core-fields-11`): a Network Access Analyzer access scope analysis is the interval from its `StartDate` to its `EndDate` (none while it runs), a Reachability Analyzer analysis the moment of its `StartDate`, since AWS states no end for it. No last-seen or last-changed time is declared or used as an end (core rules 7, 13 and 14). **`NO_EVENT_TIME`**: AWS states no time for the thing itself, or none that the four kinds name; an `EVENT_TIME_REASON` names the AWS call. **Undeclared, pending**: AWS states a time that cannot be read truthfully: text with no zone AWS documents (no reader assumes one, core rule 24), an epoch number whose unit AWS does not state, a string whose form AWS does not document, Route 53 Resolver's `Rfc3339TimeString` that AWS's documentation calls Unix time or a time the collector stores nowhere. An `EVENT_TIME_PENDING` note names the member and why (aws-core-tap#287). The collector converts no time: the stored value keeps the form AWS gave it (core rule 22). No edge type declares one, which is the default (core rule 20). The one edge with a time property, `REPORTS_PATCH` (`installed_time`, when that instance installed the patch), is left undeclared: what a report's time is has not been ruled. | `tests/test_event_time.py` (the exact declared, pending and timeless tables; each declared member path checked against the botocore output shape), `tests/test_times.py`. aws-core-tap#283, aws-core-tap#287, aws-core-tap#296. |

#### Future

New models should be added through the catalog refresh skill when new AWS resource types become relevant to security, compliance, or operations tracking.

### Field Design
----
RID: `req-aws-core-fields`

Status: `Implemented`

Each model uses a hybrid approach: key typed fields for queryable data, plus a `configuration` JSONField for the full metadata payload.

#### Implementation

Every AWS resource model has:

- **Key typed fields** — the most important attributes for querying, filtering, and display. These are indexed Django fields (CharField, IntegerField, BooleanField, GenericIPAddressField). Examples: `instance_id`, `vpc_id`, `engine`, `status`, `encrypted`.
- **`configuration` JSONField** — holds the complete resource configuration as received from AWS plus whatever does not fit a typed field (hydrate posture, `custom_fn` additions, `_source` provenance), so the graph carries full metadata without a schema change for every new attribute AWS adds; the raw responses in it are also future audit evidence, so its contents are never masked or redacted. Whether the collector persists it is decided per resource type by the collection manifest's `persist_configuration` flag and its `persist_configuration_why` reason (`spec-aws-core-collector-v0.md` `req-aws-collector-field-projection-7`). Every entry persists it (`req-aws-collector-redaction-1`, George 2026-11-05): the declared secret paths (`redact: true` credential locations) and any string under a secret-named key are removed before storage and listed under `_redacted` (`req-aws-collector-redaction-2`, `-3`), and the rest of the response is stored. The four types that once stored `{}` (Lambda, CloudFront distribution, API Gateway HTTP API, Cognito user pool) now store their response less those paths; Lambda's environment variables are stored, less values under secret-named keys (aws-core-tap#264). A type whose response has not been reviewed for sensitive values is never persisted (`req-aws-collector-manifest-7`). The field stays on every model with no migration.
- **Security facts kept as typed fields** — for the types whose configuration was once not stored, three security facts are typed fields as well, and stay so now that it is (`spec-aws-core-collector-v0.md` `req-aws-collector-field-projection-8`): Lambda `vpc_subnet_ids` and `vpc_security_group_ids` (both empty means not in a VPC), CloudFront distribution `origin_access` (each origin's `oac`, `oai` or `none`, where `none` means no OAC or OAI, not necessarily public) and `origin_custom_headers_present` (whether each origin is sent any custom header: presence only, the header value and name are never stored), and API Gateway HTTP API `route_authorization_types` (each route's `NONE`, `AWS_IAM`, `JWT` or `CUSTOM`, the last being a Lambda authorizer).
- **`tags` JSONField** — the resource's AWS tags as a canonical flat `{str: str}` map, with the **same field name and shape on every `aws_core` model** so a cross-resource tag query ("everything `Owner=X` across `aws_*`") works by convention. Default `dict`, blank; populated by the collector (`spec-aws-core-collector-v0.md` `req-aws-collector-tags`), which normalizes AWS's varied tag wire shapes. It is deliberately **not** an Entity-spine facet — `dimensions` is the spine's key/value system and owns scoping; AWS tags are mutable source-owned descriptive metadata and must never re-partition the grid. v0 implements the field on the 8 manifest-collected models; rolling it onto the remaining uncollected models is a tracked mechanical follow-up (the contract is family-wide; the v0 *implementation* is scoped to what the collector populates).
- **`name` field** — human-readable name, typically from the AWS Name tag or resource display name.
- **Identity** — every model declares `NATURAL_KEY` (`req-grid-entity-natural-key`): the AWS identifier that stays stable across renames — the ARN where the model carries one, otherwise the AWS-assigned resource ID (`vpc-…`, `subnet-…`, `sg-…`, `i-…`, `vol-…`, `igw-…`, `nat-…`, `acl-…`, `rtb-…`, `eipalloc-…`). AWS does not document those IDs as unique across accounts and regions; if two ever clashed, the generated search raises `AmbiguousIdentity` rather than merging, and a blank key is "not found", never a match (`req-grid-entity-natural-key-12`). Where the boto3 collector already collects a type, the key is the field its manifest `natural_key` projects to, so the model and the collector name the same fact. Owner-chosen names are never the key where AWS offers better: RDS instances and ElastiCache clusters carry `db_instance_arn` / `cluster_arn` columns for that reason. One exception is stated where it is declared: a Classic Load Balancer has no ARN and keys on its assigned DNS name. A CloudWatch log group keys on its ARN (`log_group_arn`, without the `:*` suffix): a name is unique only within one account and region, so keying on it made same-named groups in two regions one identity (`spec-aws-core-collector-v0.md` `req-aws-collector-identity-2`).
- **Null is not observed** — a structured field a collector fills (Lambda `vpc_subnet_ids` / `vpc_security_group_ids`, CloudFront `origin_access`) defaults to null, never `[]` or `{}`: null means not observed, and an empty value is an observation (the collector writes `[]` for a function outside a VPC). Rows written before migration `0011` keep their stored value.
- **S3 public access is observed, not assumed** — S3 bucket `public_access_blocked` is nullable with no default. The collector fills it from the bucket's own `GetPublicAccessBlock`: `true` when all four Block Public Access settings are on, `false` when any is off or the bucket has no Block Public Access configuration (`NoSuchPublicAccessBlockConfiguration`), null when the read was denied or failed. It describes the bucket-level configuration only, so `false` does not mean the bucket is reachable from the internet; account-level Block Public Access is read separately, once per account, onto the account node's `s3_block_public_*` fields (`spec-aws-core-landing-zone.md` `req-aws-landing-zone-security-services`). Migration `0014` clears the old default (`true`, never observed) on stored rows to null.

The `FIELD_CRUD_SCHEMA` (service layer) and `FIELD_VALIDATION_SCHEMA` (validation layer with `validation`/`schema` wrappers) both declare every field. Nullable fields use `{"type": ["integer", "null"]}` or `{"type": ["string", "null"]}`.

`CREATE_REQUIRED` is set to the minimum fields that meaningfully identify a resource — typically the AWS resource ID (e.g. `instance_id`, `vpc_id`) or `name`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-fields-1 | Hybrid Field Approach | Implemented | Key typed fields for queries plus a configuration JSONField for full metadata. The collector persists it per resource type, as the collection manifest's `persist_configuration` declares: every entry persists it, less the declared secret paths and secret-named keys (`req-aws-collector-redaction`); an unreviewed response is not stored. | No masking, because masked evidence is not evidence; per-entry flag (`req-aws-collector-field-projection-7`); sensitive locations tracked in the manifest (`req-aws-collector-manifest-6`); unreviewed is not stored (`req-aws-collector-manifest-7`). |
| req-aws-core-fields-2 | Dual Schema Declaration | Implemented | Both FIELD_CRUD_SCHEMA and FIELD_VALIDATION_SCHEMA are declared on every model. | |
| req-aws-core-fields-3 | Nullable Fields Correct | Implemented | Fields using `null=True` on the Django model declare nullable types in their schemas. | |
| req-aws-core-fields-10 | Unobserved Is Null | In Development | An observed-fact column (a string, number or boolean the source reports) is nullable and starts null: null means nothing was read, `""` means the source returned an empty value. The natural-key columns and `name` keep their blank default: they are identity, not an observation. A field the manifest does not map therefore reads as unobserved, never as an empty fact. | The models (`0001_baseline` creates the columns nullable; the pre-reset `0050_observed_fields_are_nullable`, which nulled old defaults on upgraded rows, went with the TAP 0.6.0 migration reset); `tests/test_gap_sweep.py`. |
| req-aws-core-fields-4 | Canonical Tags Field | In Development | Every `aws_core` resource model declares a `tags` JSONField — canonical flat `{str:str}`, default empty, uniform name+shape across the family; collector-populated; never an Entity-spine facet. | 2026-05-19: implemented for the 8 manifest-collected models (migration 0003); the remaining ~32 uncollected models are a tracked mechanical rollout (no behavior change) — board follow-up. |
| req-aws-core-fields-5 | Off-Type Security Facts | Implemented | Lambda `vpc_subnet_ids` / `vpc_security_group_ids`, CloudFront distribution `origin_access` and API Gateway HTTP API `route_authorization_types` are typed fields with item-level schemas, so these facts survive configuration not being stored for those types. | Migration 0007 (additive `AddField` only). See `req-aws-collector-field-projection-8`. |
| req-aws-core-fields-6 | CloudFront Origin Header Presence | Implemented | CloudFront distribution `origin_custom_headers_present` is `{origin Id: bool}` with an item-level boolean schema, nullable only for rows not yet re-collected; it records whether each origin is sent a custom header and never the header's value or name. | Migration 0008 (additive `AddField` only). See `req-aws-collector-field-projection-9`. |
| req-aws-core-fields-7 | Every Type Declares Its Identity | Implemented | Every `aws_core` model declares a `NATURAL_KEY` whose fields are model fields; where the boto3 manifest collects the type, the key is the field its `natural_key` path projects to. | `tests/test_natural_keys.py` |
| req-aws-core-fields-8 | Unobserved Is Null | Implemented | Lambda `vpc_subnet_ids` / `vpc_security_group_ids` and CloudFront `origin_access` default to null and their schemas accept null. Migration 0011. | `tests/test_natural_keys.py` |
| req-aws-core-fields-9 | S3 Public Access Observed | Implemented | S3 bucket `public_access_blocked` is nullable with no default and is projected from the `GetPublicAccessBlock` hydrate slot: all four flags on → `true`; any off, or no bucket-level configuration → `false`; denied or errored → null. Bucket-level only; account-level Block Public Access is on the account node (`req-aws-landing-zone-security-services`). Migration 0014. | `tests/test_s3_public_access.py`, `tests/test_aws_core_models.py` |
| req-aws-core-fields-11 | Network Analysis Results Typed | In Development | The results of VPC Network Access Analyzer and Reachability Analyzer are typed fields, each AWS's own value as `DescribeNetworkInsightsAccessScopeAnalyses`, `DescribeNetworkInsightsAnalyses` and `DescribeNetworkInsightsPaths` return it, null when AWS omits it. An access scope analysis carries `status`, `findings_found` (AWS's text `true`, `false` or `unknown`, kept as text), `analyzed_eni_count` (`AnalyzedEniCount`: the network interfaces analyzed), `start_date`, `end_date` and `access_scope_id` (`NetworkInsightsAccessScopeId`). A Reachability Analyzer analysis carries `status`, `network_path_found`, `start_date` and `network_insights_path_id`. Its source and destination are members of the path, not the analysis, so the path carries `source`, `source_arn`, `destination` and `destination_arn`. A time is ISO 8601 UTC text, the form the envelope gives every botocore timestamp; nothing else is converted. | aws-core-tap#248. Migration `0062_network_analysis_fields` (additive `AddField` only). `tests/test_manifest_batch_collection.py`, `tests/test_event_time.py`, `tests/test_boto3_collector_batch.py`. An edge from an analysis to the resources its findings name waits for core compound edges (tap#1261). |

#### Future

Consider adding `"default"` values to `FIELD_CRUD_SCHEMA` entries to support a "create with just a name" workflow. This is a TAP-wide discussion, not plugin-specific.

### Edge Types
----
RID: `req-aws-core-edges`

Status: `Implemented`

The plugin declares a semantic edge vocabulary organized by relationship
category. The plugin manifest (`tap-plugin.toml`) is the authoritative inventory
and `validate_plugin` enforces that every declared edge loads and `create_edge`
succeeds for constrained types — the spec documents the categories and the
naming convention, not a frozen count (a count is derived state that drifted on
every edge added; the manifest + validator own "which edges exist").

#### Implementation

Edge slugs follow the consolidated naming convention canonical in
`tap_grid/skills/add-edge/SKILL.md`: mechanical-not-philosophical;
`<ACTION>_<OBJECT>`; the edge points in the direction of action initiation;
`_TO` is never used (forward is unmarked); `_FROM` is reserved for a
data-backwards edge (data flows opposite the action/edge direction); and
locative/relational prepositions (e.g. `FEDERATES_INTO_ROLE`) keep their inherent
preposition. Lineage: `e5229d4` renamed terse predicates to explicit
`<ACTION>_<OBJECT>` forms; the subsequent refinement dropped redundant `_TO` and
reserved `_FROM` for data-reversal.

**Dead-edge prune (pre-eviction, 2026-07-08).** The vocabulary previously declared
~23 edge types, but only the ones the collector actually emits (or the region seed
creates) carried any data. 15 defined-but-never-emitted edge types were deleted
rather than frozen into the release tag as speculative surface (an AI-legibility trap:
the schema implied aws_core modeled containment/attachment/protection when it modeled
none). Specific edges will be re-introduced — correctly named per the add-edge skill —
when a collector rule actually emits them. The generic `CONTAINS` edge (region→AZ seed)
was replaced by the specific `DIVIDED_INTO_AZ` (region → az, parent→child).

The categories (representative; the manifest is the canonical, enforced list):

| Category | Edge Types | Description |
| --- | --- | --- |
| Provisioning | USES_LAUNCH_TEMPLATE, LAUNCHED_FROM_LAUNCH_TEMPLATE, MANAGES_EC2_INSTANCE | An Auto Scaling group's launch template and instances; an instance's launch template, from the `aws:ec2launchtemplate:id` tag EC2 stamps on it (a filtering transform: any other tag is out of scope, a malformed template id is a partial read) |
| Structural | DIVIDED_INTO_AZ, NESTED_UNDER_PARENT, BELONGS_TO_ACCOUNT, RESIDES_IN_VPC, PARTITIONED_INTO_SUBNET, RESIDES_IN_SUBNET, USES_SECURITY_GROUP, ATTACHED_TO_VPC, RESIDES_IN_AZ | Region → availability zone reference topology (parent→child); the Organizations tree (child→parent) |
| Network attachment | ATTACHED_TO_TRANSIT_GATEWAY, ATTACHES_VPC, PEERS_WITH_TRANSIT_GATEWAY, ATTACHES_DX_GATEWAY, CARRIED_ON_CONNECTION, ATTACHED_TO_DX_GATEWAY, TERMINATES_AT_CUSTOMER_DEVICE, CONSUMES_ENDPOINT_SERVICE | Transit gateway attachments, Direct Connect, and PrivateLink |
| Operational | INVOKES_LAMBDA, ROUTES_TRAFFIC, WRITES_LOGS, RETRIEVES_CONTENT_FROM, RETRIEVES_CERT_FROM, RETRIEVES_SOURCE_FROM, RETRIEVES_SECRET_FROM, RUNS_BUILD, WRITES_OBJECT | Runtime actions, traffic, and data retrieval (`_FROM` = data-backwards) |
| Access/Security | ASSUMES_ROLE, FEDERATES_INTO_ROLE, TRUSTS_ACCOUNT, PERMITS_ACCOUNT, ATTACHED_TO_TARGET, TRUSTS_IDENTITY_SOURCE, FILTERS_VPC_DNS, ISSUED_BY_CA | IAM role assumption and federated identity; SCP attachment; Identity Center's external identity provider |

Edge types use explicit `sources` and `targets` constraints where the relationship is well-defined (e.g. `ASSUMES_ROLE` from IAM users/roles, Lambda functions, and EventBridge rules to IAM roles; `RETRIEVES_CONTENT_FROM` from CloudFront distributions to S3 buckets). Where one end is genuinely open, only the other is constrained (e.g. `INVOKES_LAMBDA` fixes its target to `aws_lambda` and leaves the source open).

Several edge types declare `property_schema` for structured edge metadata (e.g. `ROUTES_TRAFFIC` has optional `destination_cidr` and `port`; `INVOKES_LAMBDA` has an optional `method`).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-edges-1 | Manifest-Canonical Inventory | Implemented | Edge types are declared in `tap-plugin.toml` and enforced by `validate_plugin` (every declared edge loads; `create_edge` succeeds for constrained types). The spec documents categories + convention, not a frozen count. | Replaces the prior "N edge types" census — derived state that drifted on every add. |
| req-aws-core-edges-2 | Constrained Where Appropriate | Implemented | Edge types with well-defined relationships use explicit source/target constraints. | |
| req-aws-core-edges-3 | Property Schemas | Implemented | Edge types that carry structured metadata declare property_schema. | |
| req-aws-core-edges-4 | Naming Convention | Implemented | Edge slugs follow the convention canonical in `tap_grid/skills/add-edge/SKILL.md` (mechanical; `<ACTION>_<OBJECT>`; action-direction; `_TO` never; `_FROM` = data-backwards; locative carve-out). | |

#### Open Questions

**Compliance-boundary membership needs a real design (revisit — 2026-08-10).** Today
every `aws_account` node is auto-enrolled in the compliance boundary: samsite's
compliance collector synthesizes `SCOPED_TO_COMPLIANCE_BOUNDARY__compliance_core`
edges from the presence of `aws_account` nodes, carrying
`properties.kludge = "all-aws-accounts-auto-in-boundary-v0"` — a self-confessed
placeholder rule. That field is being schema'd **as-is** (per the mandatory
edge-property-schema work in core's `spec-grid-edge.md`,
`req-grid-edge-schema-required`) so the v0 behavior is at least typed and honest.
The open design questions before renaming it to a real `membership_rule`:
which accounts belong to which boundary (all-in is only right for single-account
deployments); who declares membership (operator boot-profile config, account
tags/OU structure pulled by the collector, or explicit grid authoring); and where
the rule lives (aws_core owns account semantics, compliance_core owns the boundary
vocabulary, consumers like samsite currently hard-code the synthesis). Resolve the
design first; the field rename rides it.

**Generic vs. specific edge types (resolved toward specific).** The vocabulary
formerly carried broad generic edges (`ATTACHED_TO`, `DEPENDS_ON`, `CONTAINS`,
`RESIDES_IN`, `PROTECTS`) meant to be reusable across resource types. In practice none
of them were ever emitted, and a generic edge conflates unrelated relationships (one
`ATTACHED_TO` bundled EBS↔EC2, policy↔role, EIP↔instance). The pre-eviction prune
resolved the trade-off toward **specific**: delete the unused generics, and add a
precise `<ACTION>_<OBJECT>` edge (per the add-edge skill) when a collector actually
emits that relationship. Generalized "what is inside what" is deferred to reified paths
over specific edges (`docs/misc/grid-native-paths-notes.md`), not a generic containment edge.

#### Future

CloudWatch logging (`WRITES_LOGS`) and the CloudFront retrieval edges landed with the boto3 collector demo set. Additional edge types will emerge for cross-account trust, VPC peering, and Transit Gateway connectivity. The deferred policy-document edge resolver (`spec-aws-core-collector-v0.md` req-aws-collector-nongoals) will add IAM/resource-policy-derived access edges as a post-ingestion pass.

### Reference Data
----
RID: `req-aws-core-reference`

Status: `Implemented`

Regions and availability zones are seeded as GRIFT data with `DIVIDED_INTO_AZ` edges
(region → az, parent→child; formerly the generic `CONTAINS`, replaced in the
pre-eviction edge prune).

#### Implementation

The `grift/regions.grift.json` file contains:

- 34 commercial AWS regions with region code, display name, and geographic area
- 108 availability zones with zone name and zone ID
- 108 DIVIDED_INTO_AZ edges linking each region to its AZs

Entity IDs use deterministic UUID ranges so that repeated GRIFT imports (upsert mode) update existing entities rather than creating duplicates:

- Regions: `01965b00-1000-7000-8000-*`
- AZs: `01965b00-2000-7000-8000-*`
- Edges: `01965b00-3000-7000-8000-*`

Data source: AWS official documentation at `docs.aws.amazon.com/global-infrastructure/latest/regions/`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-reference-1 | Commercial Regions Complete | Implemented | All standard commercial AWS regions are represented. | |
| req-aws-core-reference-2 | AZs Per Region | Implemented | All availability zones per region are represented with zone IDs. | |
| req-aws-core-reference-3 | DIVIDED_INTO_AZ Edges | Implemented | Every AZ has a DIVIDED_INTO_AZ edge from its parent region (region → az). | |
| req-aws-core-reference-4 | Deterministic IDs | Implemented | Entity IDs are deterministic for GRIFT upsert compatibility. | |
| req-aws-core-reference-5 | Schema Validated | Implemented | GRIFT file validates against `tap_grid/schemas/grift-document.schema.json`. | |

#### Future

Add Local Zones and Wavelength Zones when they become relevant for the compliance/operations use cases.

### Icon Assets
----
RID: `req-aws-core-icons`

Status: `Implemented`

Every model type has a corresponding SVG icon per the TAP grid icon specification.

#### Implementation

32 unique SVG icons live at `static/aws_core/icons/`. Icon keys use kebab-case (e.g. `aws-ec2`, `aws-vpc`). Several models share icon keys where the AWS service is the same:

- `aws-ecs` — EcsCluster, EcsService, EcsTask
- `aws-iam` — IamUser, IamRole, IamPolicy
- `aws-vpc` — Vpc, Subnet

Icons follow the TAP icon contract: 24x24 viewBox, `currentColor` fill, `aria-hidden="true"`, SVG format only. The plugin validation system's `loads` level verifies that every declared `ENTITY_ICON` resolves to an existing SVG file.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-icons-1 | All Models Have Icons | Implemented | Every model declares ENTITY_ICON and the corresponding SVG exists. | |
| req-aws-core-icons-2 | TAP Icon Contract | Implemented | Icons follow the TAP grid icon specification (kebab-case, SVG, currentColor). | |
| req-aws-core-icons-3 | Validation Enforced | Implemented | Plugin validation at loads level checks icon key format and file existence. | |

#### Future

Replace placeholder icons with proper AWS Architecture Icons simplified to TAP's 24x24 single-color convention. The catalog refresh skill should handle icon updates.

### Computing Core Alignment
----
RID: `req-aws-core-computing-core`

Status: `Proposed`

Future alignment between AWS-native resource types and generic computing primitives is the responsibility of `aws_core`, not `computing_core`.

#### Implementation

`computing_core` defines the lower generic substrate. When TAP is ready to model cross-plugin relationships and dependencies, `aws_core` should adapt its provider-native resources to those generic primitives rather than requiring `computing_core` to carry AWS-specific accommodation logic.

Examples of future alignment work in `aws_core` may include:

- relating `aws_elastic_ip` to generic `ip_address`
- relating `aws_subnet` to generic `ip_subnet`
- relating `aws_ebs_volume` to generic `storage_volume` or `filesystem`
- relating AWS compute and container resources to `virtual_machine` or `container`
- introducing hotlink-backed synchronization where provider-native fields embed generic identifiers and TAP benefits from enforcing that contract

This specification does not yet define the exact cross-plugin edge family, hotlink contracts, dependency semantics, or load ordering rules. Those belong to a later phase once `computing_core` is stable and TAP is ready for plugin dependency design.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-computing-core-1 | AWS Adapts Downward | Proposed | Future AWS-to-generic mapping is defined in `aws_core` rather than in `computing_core`. | First instance: an ECS container's `RUNS_IMAGE` to computing_core's image host, written by aws_core (`req-aws-collector-ecs-20`). |
| req-aws-core-computing-core-2 | Generic Substrate Respected | Proposed | `aws_core` treats `computing_core` as the lower generic substrate for relevant concepts. | |

#### Open Questions

Should `aws_elastic_ip.public_ip` eventually participate in a hotlink contract to a generic `ip_address` node across a future provider-to-generic edge such as `PROVIDES`, or should AWS/generic correspondence stay as ordinary graph relationships only? This is intentionally left open so TAP can decide later whether the embedded AWS field plus materialized generic node relationship is strong enough to justify hotlink synchronization.

### Plugin Validation
----
RID: `req-aws-core-validation`

Status: `Implemented`

The plugin passes TAP's centralized plugin validation system at all three levels.

#### Implementation

- **structure** — manifest, paths, edge files, directories, undeclared files
- **loads** — class imports, ENTITY_TYPE matching, icon validation
- **runs** — create_node for all 37 models, create_edge for constrained edge types, GRIFT import

Plugin-specific tests cover only domain behavior (field defaults, configuration round-trips). All structural, load, and runtime smoke testing is delegated to the centralized validator.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-validation-1 | Structure Level Passes | Implemented | Plugin passes `validate_plugin --level structure`. | |
| req-aws-core-validation-2 | Loads Level Passes | Implemented | Plugin passes `validate_plugin --level loads`. | |
| req-aws-core-validation-3 | Runs Level Passes | Implemented | Plugin passes `validate_plugin --level runs`. | |

### Organizations Tree
----
RID: `req-aws-core-organizations`

Status: `Implemented`

The plugin can draw an AWS Organizations tree: the organization, its organizational units, the
member accounts in them, and the service control policies attached anywhere in it. This started as
**design vocabulary** with no collector, and every field is still one AWS reports; a collector now
fills it (`req-aws-core-organizations-collect`, below) as its own read rather than a
collection-manifest entry, since the tree is one connected structure and not a per-account
resource list.

#### Implementation

- `aws_core__aws_organization`: `name`, `organization_id` (`o-…`), `root_id` (`r-…`),
  `management_account_id`, `feature_set` (`ALL` / `CONSOLIDATED_BILLING`), `partition` (`aws`,
  `aws-us-gov` or `aws-cn`, the three partitions AWS Organizations runs in). Source: `organizations:DescribeOrganization` and `ListRoots`; the partition is the
  organization ARN's partition segment. An organization has no name in AWS, so `name` is the label
  its author or collector gives it. It carries no `tags`: AWS cannot tag an organization.
  *(Proposed amendment, `req-aws-core-organizations-completeness-1`: the organization stands for
  its root, and AWS can tag a root — `organizations:TagResource` accepts an `r-…` id — so the
  organization node carries the root's tags.)*
  Blank means not observed for every id and enum field on these types, as on
  `aws_elb.lb_type`: `""` is in each enum, and nothing here is nullable except the transit
  gateway's integer and boolean options.
- `aws_core__aws_organizational_unit`: `name`, `ou_id` (`ou-…`), `tags`.
- `aws_core__aws_service_control_policy`: `name`, `policy_arn`, `policy_id` (`p-…`), `description`,
  `aws_managed` (null when not observed), `tags`. The policy document is not stored. No source fills a typed summary of it
  yet, and a raw document blob is the unsourced JSON the model contract forbids; `description`
  carries the author's statement of what the policy does.
- **SCP identity is the ARN.** AWS documents no global uniqueness for a customer policy's `p-…` id,
  but its ARN is scoped by management account and organization, so `policy_arn` is the key. An
  AWS-managed policy such as FullAWSAccess has one ARN in every organization because it is one
  AWS-owned object, so it is one node, and each organization's use of it is its own
  `ATTACHED_TO_TARGET` edge.
- **The organization is its own root.** AWS allows exactly one root per organization and the root
  has no facts of its own besides its id (and which policy types are enabled on it). A separate root
  node would stand for the same thing as the organization node. So the root's id is `root_id` on the
  organization, and every edge that lands on "the root" (a top-level OU, an account directly under
  the root, a policy attached at the root) lands on the organization node.
- `NESTED_UNDER_PARENT` (OU or account → OU or organization): AWS's single parent/child
  relationship. `organizations:ListParents` takes an account or an OU and returns an OU or the root,
  so OU nesting and account placement are one edge type, not two.
- `ATTACHED_TO_TARGET` (service control policy → OU, account or organization):
  `organizations:AttachPolicy(PolicyId, TargetId)`. The `_TO` is the locative preposition of
  "attached to" (the add-edge carve-out), and the edge is scoped to SCPs, not a generic attachment.
- Account membership is an edge and not a field on the account: the tree changes when an account
  is moved, and an edge is what `MoveAccount` changes.
- **Declared, not enforced on write.** tap_grid checks an edge by permission union
  (`spec-grid-edge.md`): an edge is allowed if the edge type's declaration *or* the source and
  target nodes' own `OUTBOUND_EDGES` / `INBOUND_EDGES` permit it. aws_core models declare neither,
  so today any aws_core node pair passes the node side and a write outside an edge's declared pairs
  still succeeds. This holds for every aws_core edge type, not only these; the declarations are what
  `validate_plugin`, queries and readers rely on.
- No containment is declared. Both edges point child → parent (and policy → target), and
  `CONTAINMENT_EDGES` can only name outbound edges; an account also outlives its organization.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-organizations-1 | Keyed On AWS Ids | Implemented | Organization, OU and SCP declare `NATURAL_KEY` on `organization_id`, `ou_id` and `policy_arn`. | |
| req-aws-core-organizations-2 | Designable Before AWS Mints Ids | Implemented | Each type creates with only `name`; a blank id is not observed, and two id-less designs stay two nodes. | |
| req-aws-core-organizations-3 | Ids Validated | Implemented | Each id field validates against AWS's documented id pattern, or is blank. | |
| req-aws-core-organizations-4 | Organization Is Its Own Root | Implemented | There is no root type; `root_id` is a field on the organization, and root-level edges target the organization. | |
| req-aws-core-organizations-5 | Tree Edge | Implemented | `NESTED_UNDER_PARENT` declares OU or account → OU or organization and no other pair. | |
| req-aws-core-organizations-6 | SCP Attachment Edge | Implemented | `ATTACHED_TO_TARGET` declares SCP → OU, account or organization and no other pair. | |
| req-aws-core-organizations-7 | No Policy Document Blob | Implemented | The SCP model carries no policy document or `configuration` field. | A typed summary field can be added when a source fills it. Proposed (landing-zone epic): statements become typed nodes instead, and this criterion stands (`req-aws-core-organizations-completeness-7`). |

### Organizations Tree Collection And Reconciliation
----
RID: `req-aws-core-organizations-collect`

Status: `Implemented`

The design vocabulary above (`req-aws-core-organizations`) is now collected, and its removal
detectable, by `collectors/boto3_collector/organizations.py` (tap-plugin-aws-core#50). Org-level
rollout is the first thing a management or delegated-administrator credential does, so this is a
first-class read alongside the manifest-driven resource sweep, not a manifest entry: the
Organizations tree is one connected structure, not a per-account resource list.

#### Implementation

- **What it reads**, every call read-only: `DescribeOrganization`, `ListRoots`,
  `ListOrganizationalUnitsForParent` (recursive — nested OUs, so "sub-orgs" are walked to
  whatever depth AWS holds them), `ListAccounts` (organization-wide membership) and
  `ListAccountsForParent` (per-parent placement), `ListPolicies(Filter=SERVICE_CONTROL_POLICY)`
  and `ListTargetsForPolicy`, `ListTagsForResource`.
- **Two NEW parent → child containment edges**, because the existing tree edges are references
  that must stay references (`req-aws-core-organizations`'s own ruling: `NESTED_UNDER_PARENT`
  points child → parent, and an account moves between OUs under `MoveAccount` with nothing ending
  the old edge, so a cascade through it would tombstone a live account):
  - `PARTITIONED_INTO_OU` (organization/OU → OU): safe as containment because AWS has no
    operation that re-parents an OU and refuses to delete a non-empty one, so an OU's parent is
    fixed for its life. Declared on `AwsOrganization` and `AwsOrganizationalUnit`.
  - `ENROLLS_ACCOUNT` (organization → account): the organization-wide membership, deliberately
    NOT the OU-level listing, so `MoveAccount` never touches it and a moved account is never
    mistaken for a departed one. Declared on `AwsOrganization` only.
  - An account's current OU is also carried on the node (`configuration.ParentId`), because the
    reference edge alone cannot say which of two `NESTED_UNDER_PARENT` edges is stale after a
    move.
- **Completeness surfaces** (`req-grid-reconcile-evidence`) are recorded for every parent's OU
  listing and for the organization-wide account listing — the two relations the new containment
  edges cover — never for the per-parent `ListAccountsForParent` placement reads or the SCP calls,
  which back a reference, not a containment edge. A failed or denied listing is recorded as
  incomplete with a reason, never as an empty "no children" result; a listing whose model refused
  one of its items withdraws `admitted` rather than silently dropping that item's evidence
  (`req-aws-core-organizations-collect-4`).
- **`OrganizationalUnitFalsifier`** (`DescribeOrganizationalUnit` + `ListParents`) and
  **`AccountFalsifier`** (`DescribeAccount`), both subclassing `_AwsFalsifier`
  (`tap_plugin/aws_core/falsifiers.py`) and both registered in `[falsifiers]`. Neither probes
  without first proving **reach**: the credential's own `DescribeOrganization` + `ListRoots`
  must show it is inside an organization, and — because `AccountNotFoundException` is documented
  as raised both for "no such account" and for "the calling credential is not in an
  organization" — that organization must be the one the candidate was recorded under (its `o-…`
  id for an account, embedded in its ARN; the OU id's own root suffix for an OU). A candidate
  outside that reach is `UNDETERMINED(scope_unknown)` without a probe, mirroring
  `req-aws-core-reconcile-falsifiers-3`'s single-account check, which still runs first and needs
  no organization read at all.
- **What "gone" means, decided explicitly:**
  - An OU is deleted only when AWS has already emptied it, so `OrganizationalUnitNotFoundException`
    is unambiguous — `DROPPED_FROM_OBSERVATION`.
  - An account **moved** to another OU never reaches either falsifier: `ENROLLS_ACCOUNT` is
    organization-wide and `MoveAccount` does not change it; only its `NESTED_UNDER_PARENT` edge
    goes stale until the next run re-collects it.
  - A **closed or suspended** account is still named by `ListAccounts` and still describable
    (`Account.State` `SUSPENDED` / `PENDING_CLOSURE` / `CLOSED`, with the deprecated `Status`
    field as a fallback) — it is `PRESENT_AT_PROBE` with a note, never retired here; only its
    `status` field changes. A **removed** account (left the organization, or finally purged by
    AWS after closure) is `DROPPED_FROM_OBSERVATION`.
  - An account whose ARN reports a **different organization** than the one it was recorded under
    is `RELOCATED(transferred)` — the standing verdict semantics
    (`req-grid-reconcile-observation-lifetime`), not a new case invented here.
- **GovCloud.** Region and partition are never hardcoded: the `organizations` client is built in
  the collector's own first region, exactly like every other global-scope manifest entry, so
  botocore resolves the GovCloud endpoint (`organizations.us-gov-west-1.amazonaws.com`) and
  partition (`aws-us-gov`) from the credential's own region scope — verified offline against
  botocore 1.43.103's endpoint data, not against a live GovCloud organization. The organization's
  `partition` field is read from the ARN `DescribeOrganization` returns, never constructed.
  **Assumed, not verified**, because no GovCloud organization was reachable to confirm it: that
  GovCloud Organizations exposes the same operations and response shapes read above (in
  particular `Account.State`), and that service control policies are enabled on a GovCloud root.
  Flagged here rather than silently relied on.
- **Credential postures.** A member-account credential can `DescribeOrganization` but not
  `ListRoots`; a delegated administrator may hold some Organizations actions and not others. Both
  degrade to a recorded, reasoned incompleteness — never an exception that aborts the run (the
  manifest-driven sweep's own foundation-abort posture does not apply here: the Organizations
  tree is an optional structure this credential may simply not have visibility into, not a
  failure of the credential's own identity).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-organizations-collect-1 | Nested OUs Walked | Implemented | `ListOrganizationalUnitsForParent` recurses from the root through every depth AWS returns. | `test_organizations.py::TestCollectOrganizationTree::test_full_tree_nodes_edges_and_surfaces` |
| req-aws-core-organizations-collect-2 | New Containment Edges | Implemented | `PARTITIONED_INTO_OU` and `ENROLLS_ACCOUNT` are declared in `CONTAINMENT_EDGES` on their parent model(s); `NESTED_UNDER_PARENT` is unchanged and stays a reference. | `test_falsifiers.py::TestOrganizationContainment`. The `ENROLLS_ACCOUNT` half is proposed to be superseded by `req-aws-core-organization-membership-2` (ruling 2026-09-30). |
| req-aws-core-organizations-collect-3 | Falsifiers Registered | Implemented | `OrganizationalUnitFalsifier` and `AccountFalsifier` subclass `_AwsFalsifier`, are registered in `[falsifiers]`, and pass the four-case proof harness. | `test_organizations.py::TestOrganizationalUnitFalsifierFourCases`, `TestAccountFalsifierFourCases`. The `AccountFalsifier` half is proposed to be superseded by `req-aws-core-organization-membership-4`. |
| req-aws-core-organizations-collect-4 | Failed Listing Is Incomplete, Never Empty | Implemented | A denied or failing parent listing records `enumeration_complete: false` with a reason; no node is fabricated and no candidate is derivable from it. | `test_organizations.py::test_ou_listing_failure_is_incomplete_not_empty`, `test_list_roots_denied_refuses_both_child_surfaces_but_keeps_the_org_node` |
| req-aws-core-organizations-collect-5 | Reach Gates Every Probe | Implemented | Neither falsifier probes without first proving the credential is inside the candidate's own organization (account id / OU root suffix); a mismatch is `UNDETERMINED(scope_unknown)`. | `test_ou_from_another_organizations_root_is_scope_unknown`, `test_wrong_organization_reach_is_scope_unknown` |
| req-aws-core-organizations-collect-6 | Closed/Suspended Present, Moved Invisible, Removed Dropped | Implemented | A suspended/closed account is `PRESENT_AT_PROBE` with its status noted; a moved account never reaches the falsifier (organization-wide membership); a removed one is `DROPPED_FROM_OBSERVATION`. | `test_closed_account_is_reported_present_not_dropped`, `test_account_moved_mid_walk_still_placed_and_enrolled`, `TestAccountFalsifierFourCases::test_four_cases` Proposed: "removed" retires the **membership**, not the account (`req-aws-core-organization-membership-5`; ruling 2026-09-30). |
| req-aws-core-organizations-collect-7 | Partition Never Hardcoded | Implemented | The `organizations` client is built from the credential's own resolved region; the organization's `partition` field is read from the returned ARN. | `test_govcloud_partition_read_from_arn` (offline, against botocore's own endpoint resolution — not a live GovCloud organization) |

### Organization Membership
----
RID: `req-aws-core-organization-membership`

Status: `Proposed`

When an account disappears from the organization's listing, what ends is its **membership**: the
fact that this organization enrolls it. The account is not retired, and nothing it holds is retired
with it.

#### Status Details

Proposed by the landing-zone epic, step 8. Ruling (George, 2026-09-30): an account that leaves
the organization's listing has its membership ended, meaning the `ENROLLS_ACCOUNT` and placement
edges. The account is not retired, and nothing cascades to its IAM or S3. Retiring or deleting an
account is a **separate later step and out of scope here**.

#### Why the current design cannot honour the ruling (read, aws_core@d5b1cf8)

- `ENROLLS_ACCOUNT` (organization → account) is containment
  (`models/aws_organization.py:87`). So the account itself is the reconcile candidate.
- `AccountFalsifier` answers `AccountNotFoundException` with `DROPPED_FROM_OBSERVATION`
  (`falsifiers.py:934-937`).
- Core applies `DROPPED_FROM_OBSERVATION` as `delete_node(cascade="contained")`
  (`spec-grid-reconcile.md`, the verb). That walks `AwsAccount.CONTAINMENT_EDGES`
  (`OWNS_IAM_ROLE/USER/POLICY`, `OWNS_OIDC_PROVIDER`, `OWNS_BUCKET`; `models/aws_account.py:64-70`)
  and tombstones the account's IAM and S3 inventory. The AWS account still exists after
  `RemoveAccountFromOrganization`.
- Re-mapping the verdict cannot fix it inside core's canon. `RELOCATED(transferred)` ends only the
  parent's containment edge, but it fires **only when the probe succeeded and returned a different
  owner**. A transfer out of reach "presents as a probe that answers not-found … and is handled like
  any other loss of observation" (`req-grid-reconcile-observation-lifetime`, ruled 2026-09-15). An
  account removed from this organization answers not-found to this organization's credential.

So the epic follows canon's own sentence: "retirement ends an observation, not a thing". The
membership becomes the observed thing, and the thing that retires.

#### Implementation

- **`aws_core__aws_organization_membership`** — one node per (organization, member account), with
  `NATURAL_KEY = ("organization_id", "account_id")`. Fields: `organization_id`, `account_id`,
  `state` (`Account.State`, falling back to `Status`, as `account_state` does today), `joined_method`,
  `joined_at`, `email` (the address the organization records), and the `tags` field
  (`req-aws-core-fields-4`). Source: the organization-wide `ListAccounts` the reader already makes
  (`organizations.py:630-659`). AWS cannot tag a membership, so its declaration is
  `{"source": "none", ...}` (`req-aws-collector-tags-12`). Account tags set through Organizations
  stay on `aws_account.tags` (ruling 2026-10-01), not here.
- **`HOLDS_MEMBERSHIP`** (organization → membership), containment, declared in
  `AwsOrganization.CONTAINMENT_EDGES` **in place of** `ENROLLS_ACCOUNT`. The `ListAccounts` listing's
  completeness surface names this edge type. The surface rules, the reach gate and the
  failed-listing rules are unchanged (`req-aws-core-organizations-collect-4`, `-5`).
- **`ENROLLS_ACCOUNT`** is re-sourced from the organization to the membership (membership → account)
  and becomes a **reference**. Retiring a membership ends it by core's endpoint rule: node
  retirement ends every incident edge, and the far node stays live
  (`req-grid-service-delete-baseline-2`).
- **`MembershipFalsifier`** replaces `AccountFalsifier` in `[falsifiers]`. Its probe, its reach gate
  and its verdict table are `AccountFalsifier`'s (`DescribeAccount`; closed or suspended is
  present with a note; `AccountNotFoundException` after reach is proven is
  `DROPPED_FROM_OBSERVATION`). The verdict now lands on the membership, which declares no
  containment, so the cascade closure of a retired membership is the membership alone.
- **What retiring a membership touches:** the membership node; its `HOLDS_MEMBERSHIP` and
  `ENROLLS_ACCOUNT` edges. **What it does not touch:** the account node, the account's
  `OWNS_*` children, its region footprints, anything collected inside it.
- **Placement stays on the account** (ruling 2026-10-01). The 2026-09-30 ruling names
  placement edges too: `NESTED_UNDER_PARENT` (account → OU) and `ATTACHED_TO_TARGET` (SCP →
  account). Both start at, or land on, the account, which stays live, so retiring the membership
  does not end them. Moving placement onto the membership was considered and declined for now: it
  would change `req-aws-core-organizations-5` and the `/aws/organization` tree, which nests accounts
  on `NESTED_UNDER_PARENT` (`grift/pages.grift.json:265`). So a departed account keeps its last-seen
  placement edges until core's edge re-derivation (`req-grid-reconcile-falsifier-5`, Proposed) can end
  them. That gap is named here (`-6`) and in `req-aws-core-reference-derivation-2`, so a reader does
  not read those edges as current.
- **Email and status move to the membership** (ruling 2026-10-01). The organization-sourced
  lifecycle facts from `ListAccounts` (`email`, `state`, `joined_method`, `joined_at`) live on the
  membership and nowhere else: no `aws_account` envelope carries them, as typed fields or in
  `configuration` (`State`, `Status`, `JoinedMethod`, `JoinedTimestamp` leave the account's
  `configuration` too). `AwsAccount.email` and `AwsAccount.status`
  are deprecated: the collector stops writing them, and they are removed by a later migration once
  nothing reads them. No page reads either today (grep of `grift/pages.grift.json` and
  `static/aws_core/js`). That gives those facts one writer and closes their half of the cross-run
  clobber `req-aws-collector-fanout` leaves open. The other half is not closed here: Organizations
  account tags stay on `aws_account.tags` (ruling 2026-10-01), so the account's `tags` still has two writers. A
  member-scoped run that cannot read them writes `{}`, which is the false-empty write named under
  `req-aws-collector-tags` and waits on core's GRIFT replacement semantics
  (unified-systems-com/tap#886).
- **Organization cascade.** A deliberate `delete_node(cascade="contained")` of the organization
  tombstones everything it contains: its OUs, memberships, delegations, customer-managed SCPs and
  other customer-managed policies, and through those policies their statements and tag-policy
  rules (`req-aws-core-organizations-completeness`). It does **not** reach its accounts, or
  AWS-managed policies and their statements, which no organization contains. That narrows the blast radius
  `models/aws_organization.py:61-79` flags for human sign-off.
- **Migration.** Existing grids hold organization → account `ENROLLS_ACCOUNT` edges. They are
  retired once, by an operator-run GRIFT bundle with a `deletes` section
  (`req-grift-import-deletes`). The collector never retires anything.
- **Out of scope:** retiring or deleting an `aws_account` node, and any account falsifier. After this
  change no containment edge targets `aws_account` except through a deliberate manual delete, so an
  account has no automatic retirement path. That is deliberate (ruling 2026-09-30).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-organization-membership-1 | Membership Node | Proposed | `aws_core__aws_organization_membership` exists, keyed `(organization_id, account_id)`, one per account `ListAccounts` returns, carrying `state`, `joined_method`, `joined_at`, `email` and the `tags` field (declared `none`). | Ruling 2026-10-01: the node design is approved for specification. |
| req-aws-core-organization-membership-2 | Organization Holds Memberships | Proposed | `AwsOrganization.CONTAINMENT_EDGES` names `HOLDS_MEMBERSHIP` and not `ENROLLS_ACCOUNT`; the `ListAccounts` surface's `edge_type` is `HOLDS_MEMBERSHIP`. | Supersedes `req-aws-core-organizations-collect-2`'s `ENROLLS_ACCOUNT` half on approval. |
| req-aws-core-organization-membership-3 | Enrollment Is A Reference | Proposed | `ENROLLS_ACCOUNT` declares membership → account and is in no model's `CONTAINMENT_EDGES`. | |
| req-aws-core-organization-membership-4 | Membership Falsifier | Proposed | `MembershipFalsifier` is registered for the membership type and passes the four-case harness; `AccountFalsifier` is no longer registered. | Supersedes `req-aws-core-organizations-collect-3`'s `AccountFalsifier` half. |
| req-aws-core-organization-membership-5 | Account Untouched | Proposed | Applying `DROPPED_FROM_OBSERVATION` to a membership tombstones the membership only: the account node, its `OWNS_*` children and its footprints stay live, and `contained_closure` of the membership is the membership alone. | The done-test for the 2026-09-30 ruling. |
| req-aws-core-organization-membership-6 | Placement Gap Named | Proposed | The spec states which placement edges a departed account keeps (`NESTED_UNDER_PARENT`, `ATTACHED_TO_TARGET`) and why: they stay last seen until core edge re-derivation can end them. | Ruling 2026-10-01: placement stays on the account. |
| req-aws-core-organization-membership-7 | One Writer Per Account Fact | Proposed | `email`, `state`, `joined_method` and `joined_at` live on the membership only; the collector no longer writes `AwsAccount.email` or `AwsAccount.status`, and no account envelope carries `State`, `Status`, `JoinedMethod` or `JoinedTimestamp` in `configuration`; a member-scoped run writing the account node cannot blank them. | Ruling 2026-10-01. Closes the email and status half of `req-aws-collector-fanout-8`'s cross-run case; the tags and `name` halves depend on unified-systems-com/tap#886 (`req-aws-collector-fanout-15`). |
| req-aws-core-organization-membership-8 | Account Retirement Out Of Scope | Proposed | No requirement here retires an `aws_account`; a later requirement owns it. | Ruling 2026-09-30. |

### Organizations Completeness
----
RID: `req-aws-core-organizations-completeness`

Status: `Proposed`

What a landing zone's management account holds in AWS Organizations beyond the tree and its SCPs:
the root's tags, which policy types and which AWS services are enabled, who is a delegated
administrator, and the other policy types GovCloud allows.

#### Status Details

Proposed by the landing-zone epic, step 4. The reader's own op list (`organizations.py:14-23`) is
what is read today. Everything below is absent from it (read). Policy bodies follow the 2026-10-01
rule on what becomes a node (*Policy Statements*, below).

#### Implementation

- **Root tags.** The organization stands for its root (`req-aws-core-organizations-4`).
  `organizations:TagResource` accepts a root id (`r-…`) as a taggable resource (read: botocore
  1.43.104 `organizations` model, `TagResource.ResourceId` documentation). So the sentence "It carries
  no tags: AWS cannot tag an organization" in `req-aws-core-organizations` is true of the
  organization and false of its root. `AwsOrganization` gains the `tags` field, filled by `tags_of(root_id)`
  under the Organizations lane (`req-aws-collector-tags-10`), with the same unread rule: an unreadable
  root tag set withholds the organization node, as it withholds OUs and accounts today.
  **Root unreadable** (the finding carried from aws-core-tap#71, settled in aws-core-tap#65): when
  `ListRoots` itself fails or is refused, there is no root id to read tags for, and
  `req-aws-core-organizations-collect-4` keeps the organization node. Withholding it would break
  `-collect-4`, and writing `{}` would claim an observed empty. So the node is kept with
  `tags: null`, meaning not read, and `enabled_policy_types` is `null` for the same reason. The
  organization's `tags` field is the one aws_core `tags` field that accepts `null`; a root whose tag
  read failed still withholds the node, so `null` is never written over a failed tag read.
- **Enabled policy types.** `ListRoots` returns `Root.PolicyTypes` (read: botocore `Root` shape),
  and the reader drops it today (`organizations.py:485-487`). `AwsOrganization` gains
  `enabled_policy_types`, a typed list of the API's `PolicyType` enum values whose status is
  `ENABLED`. `null` means not read, and `[]` is an observed empty.
- **Enabled service access.** `ListAWSServiceAccessForOrganization` →
  `AwsOrganization.enabled_service_principals`, a typed list of `{service_principal, enabled_at}`.
  A denied call leaves it `null`, never `[]`.
- **Delegated administration.** `ListDelegatedAdministrators`, then `ListDelegatedServicesForAccount`
  per delegated account → **`aws_core__aws_delegated_administration`**, keyed
  `(organization_id, account_id, service_principal)`. AWS addresses a delegation by exactly that pair:
  `DeregisterDelegatedAdministrator(AccountId, ServicePrincipal)`. Edges: `HOLDS_DELEGATION`
  (organization → delegation, containment) and `DELEGATES_TO_ACCOUNT` (delegation → account,
  reference). Falsifier: `ListDelegatedServicesForAccount(AccountId)`, after the same reach gate.
  A successful answer that no longer names the service principal is `DROPPED_FROM_OBSERVATION`.
  So is `AccountNotRegisteredException`, which botocore documents as "the specified account is not
  a delegated administrator" (read: botocore 1.43.103 `organizations` model). That is the answer
  AWS gives when the account's last delegation is removed. `AccessDeniedException` and every other
  error are `UNDETERMINED`. During collection, `AccountNotRegisteredException` for an account the
  outer listing named means the two reads disagree: the aggregate surface is recorded incomplete
  with that reason (`req-aws-core-organizations-completeness-13`). AWS cannot tag a delegation, so
  its tags are declared `none` (`req-aws-collector-tags-12`).
  **One surface for the nested listings.** Every delegation hangs directly off the organization, but
  the inventory comes from one outer listing plus one inner listing per delegated account. Core
  derives candidates by fanning out from the surface's parent through its edge type
  (`req-grid-reconcile-candidates`: `children(P, R) − observed`), so a surface recorded for any one
  inner call would nominate every other account's delegations. The rule is one organization-wide
  `HOLDS_DELEGATION` surface, recorded complete only when `ListDelegatedAdministrators` read to its
  end **and** `ListDelegatedServicesForAccount` read to its end for every account it returned; any
  failed or partial call records it `enumeration_complete: false` with the reason, and no
  per-account surface is recorded. A per-account parent node was considered and declined: AWS
  addresses a delegation by (account, service principal), and has no object for "the delegations of
  one account" to retire, so the parent would be a node AWS does not address
  (`req-aws-core-network-plane`'s rule). The cost of the aggregate is that one failed inner listing
  defers every delegation's retirement for that run, which fails closed.
  Landing-zone relevance: Control Tower 4.0 makes the audit account the Config delegated administrator
  ([C-CFGV4](https://docs.aws.amazon.com/controltower/latest/userguide/config-updates-v4.html)), and GuardDuty and Security Hub are commonly delegated to the security account
  (inferred from [CT-SECB](https://docs.gruntwork.io/reference/modules/terraform-aws-control-tower/control-tower-security-account-baseline/); not stated there).
- **Other policy types.** **`aws_core__aws_organizations_policy`**, keyed `policy_arn`, with
  `policy_type` drawn from the API's `PolicyType` enum. It is read with
  `ListPolicies(Filter=<type>)` only for types in `enabled_policy_types`, so an unavailable type is
  never called and so never misread. GovCloud's allowed set is SCP, RCP, TAG, declarative EC2 and S3
  (web, [C-GCORG](https://docs.aws.amazon.com/govcloud-us/latest/UserGuide/govcloud-organizations.html)). Backup, chat and AI opt-out policies are not available there.
  SCPs keep their own model, `req-aws-core-organizations`; this adds no second SCP node.
  `ATTACHED_TO_TARGET` gains the new type as a source. Tags: the Organizations lane, for customer-managed policies.
- **Policies get a retirement path.** `HOLDS_SERVICE_CONTROL_POLICY` and
  `HOLDS_ORGANIZATIONS_POLICY` (organization → policy, containment) carry the org-wide `ListPolicies`
  listing's completeness. `HOLDS_ORGANIZATIONS_POLICY` is filled by one `ListPolicies(Filter=<type>)`
  per enabled non-SCP type, all under the same parent and edge type, so it follows the delegation
  rule: one surface, complete only when `enabled_policy_types` was read (not `null`) and every
  per-type listing read to its end. The falsifier is `DescribePolicy`, where `PolicyNotFoundException` is
  `DROPPED_FROM_OBSERVATION`. An AWS-managed policy (one ARN in every organization,
  `req-aws-core-organizations`) is never a containment child of one organization, so the edge is
  emitted for customer-managed policies only. Today an SCP has no containment parent and no falsifier (`models/aws_service_control_policy.py`, `tap-plugin.toml` `[falsifiers]`), so it can never retire; this closes that for SCPs.
- **Tag policies are collected** (ruling 2026-10-01). A `TAG_POLICY` is AWS's own tag governance.
  Collecting it as policy nodes adds nothing to TAP's tag normalization and is not a new tag system.

#### Policy Statements

**The rule, and this spec's reading of it.** George's rule (2026-10-01): if statement, action and
effect would make sense to reference independently, break them into nodes, with cascade delete and
the ability to update them thoughtfully as they change; if they always ship together and make no
sense alone, keep them together. This section is this spec's reading of that rule. It is open to
override in review.

- **A statement is independently meaningful, so it is a node.** A statement has its own name (`Sid`),
  and the questions asked of policies are statement questions: "which policy denies
  `iam:CreateUser`", "which statements restrict regions", "what did this `Sid` say last month". So
  each statement of an authorization policy (SCP, RCP) is a node contained by its policy.
- **Effect, actions, resources and conditions ship together, so they are fields.** An effect means
  nothing without the actions it applies to, and an action list means nothing without its effect and
  conditions. They are typed fields on the statement, not nodes.
- **An action is not a node.** `s3:PutObject` has no identity outside the statement that names it:
  the same string in two statements is two different facts. "Which statements deny `s3:PutObject`"
  is a query over the `actions` field, and IAM wildcard matching (`s3:*`, `s3:Put*`) is the query's
  concern, not the model's.

**`aws_core__aws_policy_statement`.** One node per statement of an SCP or RCP document read by
`DescribePolicy`.

| Field | Meaning |
| --- | --- |
| `policy_arn` | The containing policy's ARN. |
| `statement_key` | Identity within the policy (below). `NATURAL_KEY = ("policy_arn", "statement_key")`. |
| `sid` | The statement's `Sid`, blank when it has none. |
| `effect` | `Allow` or `Deny`. |
| `actions`, `not_actions` | Lists of action strings, de-duplicated and sorted; exactly one is non-empty. |
| `resources`, `not_resources` | Lists of resource ARN patterns, de-duplicated and sorted. |
| `principals`, `not_principals` | RCP only: a list of `{type, value}` (for example `{"type": "AWS", "value": "*"}`); `[]` on an SCP, whose grammar has no principal. |
| `conditions` | A list of `{operator, condition_key, values}`, one entry per key under each operator of the `Condition` block, `values` a sorted list of strings. `[]` when there is no `Condition`. |
| `positions` | The sorted 0-based indices at which this statement appears in the document as last read: one entry normally, `occurrences` entries when identical statements share the node. Informational, never identity. |
| `occurrences` | How many identical statements the document holds under this key (normally 1). |
| `content_sha256` | SHA-256 of the canonical form (below), as a change detector. |
| `tags` | Declared `{"source": "none", ...}`: a statement is not an AWS resource. |

Each JSON-typed field carries a schema with a description of the field and of each entry
(`req-aws-core-fields`). Statement content is access-control configuration and is classified
`access_policy` (`req-aws-collector-manifest-6`).

**Canonical form.** The hash is computed from the normalized typed fields, never from the raw
statement. The canonical form is the JSON object `{effect, actions, not_actions, resources,
not_resources, principals, not_principals, conditions}`, exactly as those fields are stored,
serialized with sorted keys and no insignificant whitespace. So two statements that store the same
fields have the same hash, and every spelling AWS treats as one value is folded before storage:

- Every member AWS allows as a string or a list becomes a de-duplicated, sorted list. That covers
  `Action`, `NotAction`, `Resource`, `NotResource`, each condition value, and each principal type's
  value under `Principal` and `NotPrincipal` (`{"AWS": "arn:…"}` and `{"AWS": ["arn:…"]}` store the
  same entries).
- `principals` and `not_principals` are lists of `{type, value}`, one entry per value, sorted by
  `(type, value)`. A bare `"Principal": "*"` is stored as `{type: "*", value: "*"}`. It is not
  folded into `{type: "AWS", value: "*"}`: IAM's documentation describes the two as equivalent
  (inferred, not verified against the page for SCPs and RCPs), and folding them is left to an
  amendment that cites it.
- Action names are lowercased, since IAM matches action names case-insensitively. Condition
  operator names and condition-key names are lowercased, since IAM matches both case-insensitively
  (inferred from IAM's policy-grammar documentation). Condition values, resource ARNs and principal
  values keep their case.
- `conditions` entries are sorted by `(operator, condition_key)`.
- `Sid` is excluded.

`content_sha256` is the SHA-256 of that serialization. A test recomputes it from the stored fields
of every statement node and asserts equality, and asserts that each pair of equivalent spellings
above hashes the same.

**Identity.**

- A statement with a `Sid` is keyed `sid:<Sid>`. IAM's policy grammar requires a `Sid` to be unique
  within a policy (inferred to hold for SCPs and RCPs, which use that grammar; to be confirmed
  against AWS's SCP syntax page before build).
- A statement without a `Sid` is keyed `content:<content_sha256>`.
- If a document repeats a `Sid`, every statement carrying that `Sid` is keyed
  `dupsid:<sha256>`, hashing the canonical serialization with a `sid` member added, and a
  `DUPLICATE_SID` warning names the
  policy. The Sid is in the hash because the canonical form excludes it: without it, a duplicate-Sid
  statement and a Sid-less statement with the same content, or statements under two different
  duplicated Sids, would get one key and be merged although their `sid` values differ. The distinct
  `dupsid:` prefix keeps the fallback apart from `content:` keys. Two statements are never merged by
  a shared `Sid` alone; two statements under the same duplicated `Sid` with identical content are one
  node with `occurrences`, as identical Sid-less statements are.
- Identical statements without a `Sid` share one key. Repeating a statement changes nothing in IAM
  evaluation, so they are one node with `occurrences` counting them.

**Update semantics.**

| Change in AWS | What the grid shows |
| --- | --- |
| Statements reordered | Same nodes. `positions` changes; nothing retires. Statement order has no effect on IAM evaluation (every statement is evaluated, and an explicit deny wins). |
| A statement with a `Sid` is edited | Same node, fields replaced in place. `content_sha256` changes, and the node's history holds the before and after. |
| A statement without a `Sid` is edited | Its content key changes. The old node retires and a new node is created. This is the honest reading: AWS gives such a statement no identity beyond its content. Authors who want edits to read as edits give their statements a `Sid`. |
| A `Sid` is added, removed or renamed, or becomes or stops being duplicated | The key changes: the old node retires and a new one is created. |
| A statement is removed | Its node retires (below). |
| The policy is deleted | The policy retires, and the cascade retires its statements (containment). |

**Retirement.** `DECLARES_STATEMENT` (policy → statement) is containment. The listing behind it is
the policy's own `DescribePolicy` document: complete when the call succeeded and the document parsed,
and recorded `enumeration_complete: false` with the reason otherwise, so a failed read never derives a
candidate. `PolicyStatementFalsifier` re-reads `DescribePolicy`: the key present is
`PRESENT_AT_PROBE`; the policy found and the key absent, or `PolicyNotFoundException`, is
`DROPPED_FROM_OBSERVATION`; a denied call or an unparseable document is `UNDETERMINED`. It uses the
same reach gate as the other Organizations falsifiers (`req-aws-core-organizations-collect-5`). An
AWS-managed policy (one ARN in every organization) is not a containment child of the organization,
but its statements are containment children of it, so an AWS edit to `FullAWSAccess` retires and
creates statements like any other.

**No edges from statements yet.** Resolving a statement's actions and resources to grid nodes is the
policy-document edge resolver, which stays deferred (`spec-aws-core-collector-v0.md`, v0 Non-Goals).

**`req-aws-core-organizations-7` stands.** It forbids a policy document blob on the policy model,
and nothing here stores one: the statement fields are typed, and the document itself is not kept.

**Management policy types.** Tag policies and the declarative EC2 and S3 policies are not statement
documents. They are trees of settings with inheritance operators (`@@assign`, `@@append`,
`@@remove`). Read by the same rule, their independently meaningful unit is the setting, not the
document:

- **Tag policies.** The unit is one tag key's rule. **`aws_core__aws_tag_policy_rule`**, keyed
  `(policy_arn, tag_key_lower)`, contained by its policy (`DECLARES_TAG_RULE`), with `tag_key` (the
  capitalization the rule assigns), `allowed_values` (null when the rule does not constrain values),
  `enforced_for` (null when absent) and `inheritance_operators` (the operators the rule uses). Its
  tags are declared `none`. An edit to a key's rule updates the node in place; removing the key
  retires it. Same falsifier shape as statements, and the same surface: `DECLARES_TAG_RULE` is
  backed by the policy's `DescribePolicy` document, complete when the call succeeded and the
  document parsed (a policy with no keys is complete-empty), and incomplete with the reason
  otherwise (`req-aws-core-contained-type-triple`).
- **Declarative EC2 and S3 policies.** The unit is one top-level attribute (for example an EC2 image
  block-public-access setting). The typed fields differ per attribute, and this spec does not yet
  name them. Their bodies are **not read** until an amendment specifies each attribute's fields from
  AWS's declarative-policy syntax reference. The policy node and its attachments are collected.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-organizations-completeness-1 | Root Tags | Proposed | `AwsOrganization.tags` holds the root's Organizations tags via the Organizations lane; an unreadable root tag set withholds the organization node (`req-aws-collector-tags-10`). When `ListRoots` fails, the node is kept (`req-aws-core-organizations-collect-4`) with `tags: null` (not read), never `{}`. | Amends `req-aws-core-organizations`' "carries no tags". The root-unreadable case settles the Copilot finding carried from aws-core-tap#71. |
| req-aws-core-organizations-completeness-2 | Enabled Policy Types | Proposed | `enabled_policy_types` lists the root's `ENABLED` policy types; `null` = not read, `[]` = observed none. | |
| req-aws-core-organizations-completeness-3 | Enabled Service Access | Proposed | `enabled_service_principals` lists `{service_principal, enabled_at}`; a denied call leaves `null`. | |
| req-aws-core-organizations-completeness-4 | Delegated Administration | Proposed | One `aws_delegated_administration` per (organization, account, service principal), keyed `NATURAL_KEY = ("organization_id", "account_id", "service_principal")`, contained by the organization, with a registered falsifier passing the four-case harness. | |
| req-aws-core-organizations-completeness-5 | Other Policy Types | Proposed | Non-SCP policies of each enabled type are `aws_organizations_policy` nodes with `policy_type`; a type not enabled on the root is never listed. | GovCloud: SCP, RCP, TAG, declarative EC2, S3. |
| req-aws-core-organizations-completeness-6 | Policies Contained | Proposed | Customer-managed SCPs and other policies are containment children of the organization with registered falsifiers; AWS-managed policies are not. | |
| req-aws-core-organizations-completeness-7 | Statements Are Nodes | Proposed | Each statement of a customer-managed or AWS-managed SCP or RCP read by `DescribePolicy` is an `aws_policy_statement` node contained by its policy (`DECLARES_STATEMENT`), with `effect`, `actions`, `not_actions`, `resources`, `not_resources`, `principals`, `not_principals` and `conditions` as typed fields. No action is a node, and no policy document is stored. | The 2026-10-01 rule, as read in *Policy Statements*. `req-aws-core-organizations-7` stands. |
| req-aws-core-organizations-completeness-8 | Statement Identity | Proposed | A statement is keyed `sid:<Sid>` when it has a unique `Sid`; `content:<content_sha256>` when it has no `Sid`; and `dupsid:<sha256 of the Sid and the canonical form>`, with a `DUPLICATE_SID` warning, when its `Sid` is repeated. The canonical form is built from the normalized typed fields, principals and not-principals included, never the raw statement. Identical statements under one key are one node with `occurrences`. Tests: a duplicate-Sid statement and a Sid-less statement with identical content get different nodes; statements under two different duplicated Sids get different nodes; a string and a singleton-list spelling of an action, resource, condition value or principal value hash the same; `content_sha256` recomputed from the stored fields equals the stored value. | The canonical form excludes `Sid`, so the Sid enters the fallback hash explicitly. |
| req-aws-core-organizations-completeness-9 | Statement Update Semantics | Proposed | Reordering changes only `positions`; editing a statement with a `Sid` updates its node in place; editing a Sid-less statement, or adding, removing or renaming a `Sid`, retires the old node and creates a new one; deleting the policy cascades to its statements. | Each row of the update table is a test. |
| req-aws-core-organizations-completeness-10 | Statement Retirement Path | Proposed | `DECLARES_STATEMENT` is containment, its listing is the policy's `DescribePolicy` document (incomplete when the call or the parse fails), and `PolicyStatementFalsifier` is registered and passes the four-case harness. | |
| req-aws-core-organizations-completeness-11 | Tag Policy Rules | Proposed | Each tag key in a `TAG_POLICY` is an `aws_tag_policy_rule` node keyed `(policy_arn, tag_key_lower)` and contained by its policy, with a registered falsifier. Each containment pair also records the completeness surface `req-aws-core-contained-type-triple` lists for it. | Ruling 2026-10-01: collecting tag policies is in scope. |
| req-aws-core-organizations-completeness-12 | Declarative Bodies Not Yet Read | Proposed | Declarative EC2 and S3 policies are collected as policy nodes with their attachments; their bodies are not read until an amendment specifies each attribute's typed fields. | |
| req-aws-core-organizations-completeness-13 | Delegation Surface Spans Nested Listings | Proposed | The collector records exactly one `HOLDS_DELEGATION` surface per organization, complete only when `ListDelegatedAdministrators` and every `ListDelegatedServicesForAccount` it implies read to their end; otherwise it is recorded incomplete with the reason. No surface is recorded per delegated account. A test fails one inner listing and asserts the surface is incomplete and no delegation is a candidate. | Core fans candidates out from parent and edge type (`req-grid-reconcile-candidates`), so a per-call surface would nominate other accounts' delegations. |
| req-aws-core-organizations-completeness-14 | Policy Surface Spans Per-Type Listings | Proposed | The collector records exactly one `HOLDS_ORGANIZATIONS_POLICY` surface per organization, complete only when `enabled_policy_types` was read and every per-type `ListPolicies` read to its end; otherwise it is recorded incomplete. | Same rule as `-13`. |

### IAM Identity Center
----
RID: `req-aws-core-identity-center`

Status: `Implemented`

The plugin can draw an IAM Identity Center instance and the external identity provider it takes its
workforce users from (for example Okta). Design vocabulary, as above.

#### Implementation

- `aws_core__aws_identity_center_instance`: `name`, `instance_arn`, `identity_store_id`,
  `owner_account_id`, `home_region`, `tags`. Source: `sso-admin:ListInstances` /
  `DescribeInstance`; `home_region` is the region that call is made in, because the instance ARN
  carries no region. When collected (aws-core-tap#66), `home_region` is `ListInstances`'
  `PrimaryRegion`, falling back to the region of the call when the response names none, and
  `regions` and `status` are added (`req-aws-landing-zone-identity-center-1`).
- `TRUSTS_IDENTITY_SOURCE` (instance → external identity provider). AWS calls the provider the
  instance's *identity source*; the instance accepts SAML 2.0 assertions from it. The target is
  **open** (omitted): the provider is another plugin's node, most often an Okta application, and
  aws_core declares no plugin dependency. identity_core's `oidc_issuer` is not the target either:
  Identity Center federates over SAML, not OIDC. An instance that uses its own identity store or
  Active Directory has no edge of this type.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-identity-center-1 | Keyed On Instance ARN | Implemented | The instance declares `NATURAL_KEY = ("instance_arn",)`; the ARN validates against AWS's pattern or is blank. | |
| req-aws-core-identity-center-2 | Designable Before AWS Mints Ids | Implemented | The instance creates with only `name`. | |
| req-aws-core-identity-center-3 | Open Identity-Source Edge | Implemented | `TRUSTS_IDENTITY_SOURCE` declares only an Identity Center instance as its source, and leaves its target open. | aws_core stays dependency-free. |

### IAM Credential Hygiene
----
RID: `req-aws-core-iam-credentials`

Status: `Implemented`

aws-core-tap#282 (omissions row U5), part 1. aws_core collected IAM users, roles, groups, policies and virtual
MFA devices, but none of the credential facts that FedRAMP and CIS checks rest on: a user's access keys and their
last use, SSH public keys, signing certificates, service-specific credentials, the console login profile, the
account password policy, and the root user's credential use. George's rulings of 2026-11-23 (Q142, Q143) and
2026-11-24 (Q150) settle the shape below. Built and tested against fake sources (aws-core-tap#282, closed 2026-12-17 on the maintainer's approval, Q192d). Follow-ups: the live trial, which waits on the seeder's permissions, and the review mop-up aws-core-tap#362.

#### Implementation

**Four credential types, each its own node** (Q142a, Q142b). `aws_iam_access_key`, `aws_iam_ssh_public_key`,
`aws_iam_signing_certificate` and `aws_iam_service_specific_credential`. None has an ARN, so each is keyed by
`(partition, account_id, <credential id>)`: AWS's own id for it (`AccessKeyId`, `SSHPublicKeyId`, `CertificateId`,
`ServiceSpecificCredentialId`), scoped by partition and account. The access key follows CloudFormation's
`AWS::IAM::AccessKey` identifier (the coverage ledger's former exclusion, "a property of the user", is flipped);
the other three have no CloudFormation type and say so in their identity declaration. Each carries its holding
user's name and ARN, its status (`Active`, `Inactive`, `Expired`) and its creation or upload time. The access key
also carries `GetAccessKeyLastUsed`'s date, service and region (`""` when AWS reports the key never used, `null`
when the call did not answer). The service-specific credential carries its service, service user name, alias and
expiry. AWS has no tag operation for any of the four (botocore 1.44.7), so `tags` is always `{}`.

**No secret; public material only where ruled.** Never a secret, a password or a private key. AWS returns a secret
access key or service password only from the Create/Reset calls, which are never made. The SSH public key carries
its `fingerprint`, from `GetSSHPublicKey` called per key with `Encoding="SSH"` (a hydrate op, slot `public_key`;
`null` when the call did not answer); the public key body that call returns beside it is kept in the stored
configuration (George Q204, 2026-12-17: a public key is not secret, and only secrets are withheld under ruling
Q192c; ruling Q150a, 2026-11-24, which removed it, is replaced).
`ListSigningCertificates` returns each certificate's body (public PEM text) with its row, and it is kept in
`configuration` as AWS sent it (ruling Q150b, 2026-11-24): its notAfter is the certificate's end.

**Containment and retirement.** `aws_iam_user` holds each credential through its own edge type:
`HOLDS_ACCESS_KEY`, `HOLDS_SSH_PUBLIC_KEY`, `HOLDS_SIGNING_CERTIFICATE`, `HOLDS_SERVICE_CREDENTIAL`, all in the
user's `CONTAINMENT_EDGES`. One edge type per credential type, so a run can say "access keys were read to the
end" without saying anything about SSH keys. `collectors/boto3_collector/iam_credentials.py` lists the account's
users once per run and, per user, the four listings (`ListAccessKeys`, `ListSSHPublicKeys`,
`ListSigningCertificates`, `ListServiceSpecificCredentials` with no service filter), each read to its last page.
A run that selected only some of the four types (`req-aws-collector-selection-2`) shares `ListUsers` but lists,
and hydrates (`GetAccessKeyLastUsed`, `GetSSHPublicKey`), only the selected kinds.
Each (user, edge type) is recorded as a completeness surface after import, the user node as the subject
(`req-aws-core-contained-type-triple`): a user with none of a kind is complete and empty; a denied, failed or
short listing is incomplete with its reason and contributes no items. Each type has a falsifier
(`IamAccessKeyFalsifier` and its siblings) that lists the user's credentials of that kind and looks for the id. The
virtual MFA device, the precedent for a credential-like node linked to a user, has neither containment nor a
falsifier (it has no Get call and no per-user listing); these four do, so a deleted key does not stay `Active`.

**The credential report** (Q143a). `GetCredentialReport` is the only source of the root user's password, key and
certificate use. The run reads an existing report and never generates one, unless the operator sets
`data.generate_credential_report` to `true` (`spec-aws-core-secrets.md`, `req-aws-core-secret-credential-report`;
default off). Then, and only then, it calls `GenerateCredentialReport` first and waits a bounded time for it.

> **Written exception to the read-only invariant.** aws_core's collector reads; its generated policy grants no
> write verb (`req-aws-collector-iam-policy-1`). `iam:GenerateCredentialReport` is the one call it can make that
> changes state in the account: it makes AWS build a new credential report (it changes no configuration and no
> access). The exception applies only when the operator enables `generate_credential_report`. The call is never
> in the read policy; it is granted by its own document, `handoff/gated-generate-credential-report-policy.json`,
> which no handoff template attaches by default (`req-aws-collector-iam-policy-2`). A run with the option on says
> so in its run record (`CREDENTIAL_REPORT_GENERATION_ON`).

The account records the report's state: `credential_report_state` is `present`, `not_present` (AWS has none),
`expired` or `in_progress`, and `null` only when the read was denied or failed, so "no report" is never "not
read". `credential_report_generated_at` is when AWS built it.

**The root user** (Q143b). `aws_iam_root_user`, keyed on the root ARN the report's `arn` column states
(`req-aws-collector-identity-12`: read, never built). Its fields are the report's root row: creation time,
password enabled and last used, MFA active, and each of the two access keys' and two signing certificates' state,
rotation and use, as of `report_generated_at`. A report time the report gives as `N/A`, `no_information` or
`not_supported` is `""`, and the raw row in `configuration` keeps which. No report, an expired one or one in
progress yields no root node; a report that could not be read fails the entry. The root user has no containment
edge: it exists as long as the account does, and the account is its `aws_account` dimension
(`req-aws-core-account-dimension`).

**The password policy** (Q143c) is fields on the account: `password_policy_present` (`true`, `false` when AWS
answers `NoSuchEntity`, `null` when the read was denied or failed) and each setting AWS returns
(`password_minimum_length`, `password_require_symbols`, `_numbers`, `_uppercase`, `_lowercase`,
`password_allow_users_to_change`, `password_expire_passwords`, `password_max_age_days`,
`password_reuse_prevention`, `password_hard_expiry`), `null` when AWS leaves a member out.

**The login profile** (Q143d) is fields on the user, from a `GetLoginProfile` hydrate op: `login_profile_exists`
(`false` on `NoSuchEntity`, `null` when not read), `login_profile_created_at` and `password_reset_required`. Never
the password, which AWS does not return.

**Configuration and names** (Q143e, Q192c). Every new entry stores its configuration (metadata only). The user name
wherever it appears (`UserName`, the reader's `_user_name` and `_user_arn`, the hydrate slots, the service user name)
is an identifier, stored as AWS returns it and not declared as `personal_data`: IAM names are essential data on the
grid, and only secret material is withheld (ruling Q192c, 2026-12-17).

**Dimensions** (ruling Q146, 2026-11-23). Each of the four types declares, in its `DEFAULT_DIMENSIONS`, aws_core's
cloud default (`tap.computing.cloud: aws`) and computing_core's standard credential dimension,
`tap.computing.credential`, whose value is the kind of credential: `access_key`, `ssh_key`, `certificate`, and
`password` for a service-specific credential (a generated user name and password). computing_core owns and seeds
the dimension; aws_core only writes it. The root user, the IAM user, and the password-policy and login-profile
fields carry no credential dimension.

**Event time** (`req-aws-core-models-5`). The access key starts at `create_date` and the SSH key at `upload_date`
(kind `created`, no end: AWS states none). The signing certificate runs from `upload_date` to the certificate's own
notAfter: the end is the `configuration` member `CertificateBody`, read by the plugin reader
`tap_plugin.aws_core.times.certificate_not_after` (pure, module-level; it parses the PEM with `cryptography`, which
every tap install already carries, and returns a zoned datetime, or None when the text holds no readable
certificate, so the row has no end rather than a guessed one; ruling Q150b). The service-specific credential runs from `create_date` to `expiration_date`, the end
AWS states for a credential created with one. The root user starts at the report's `created_at`. Last-used and
rotation times are other times and stay typed fields.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-iam-credentials-1 | Four Credential Types | Implemented | Access keys, SSH public keys, signing certificates and service-specific credentials are four node types, each keyed by `(partition, account_id, <credential id>)`, each carrying its holding user, status and creation time, collected for every user the account lists. | `tests/test_iam_credentials.py::TestReaders`. |
| req-aws-core-iam-credentials-2 | No Secret | Implemented | No secret or password reaches an item, the batch, a field or the stored configuration. Public material is kept: the SSH public key body `GetSSHPublicKey` returns is in the stored configuration, as the signing certificate's public body is (`-11`). | `tests/test_iam_credentials.py::TestWalk::test_an_ssh_key_body_is_kept_with_its_fingerprint`. Rulings Q142a, George Q204 (2026-12-17; replaces Q150a). |
| req-aws-core-iam-credentials-3 | Contained Per User, Surface Per Listing | Implemented | The user contains each credential through that type's `HOLDS_*` edge; every observed user records one surface per edge type; a user with none is complete-empty; a denied, failed or short listing is incomplete and contributes no items; a reader that did not finish leaves its surfaces not admitted. A run that selected some of the four types lists and hydrates only those. | `tests/test_iam_credentials.py::TestContainment`, `::TestWalk`, `::TestSelectedKinds`, `tests/test_boto3_collector_selection_run.py::TestIncludeOneCredentialType`. |
| req-aws-core-iam-credentials-4 | A Falsifier Per Type | Implemented | Each type's falsifier answers present, dropped and forbidden from the user's listing, refuses before any call when the row's user name, ARN or account disagree, treats a deleted user as undetermined, and reaches the GovCloud endpoint for a GovCloud ARN. | `tests/test_iam_credentials.py::TestFalsifiers`. |
| req-aws-core-iam-credentials-5 | Credential Report Read, Generated Only When Asked | Implemented | With the option absent or false the run never calls `GenerateCredentialReport`; with it true the run calls it before reading. "No report", "expired" and "in progress" are states, distinct from "not read". | `tests/test_iam_credentials.py::TestCredentialReport`. Ruling Q143a. |
| req-aws-core-iam-credentials-6 | Password Policy On The Account | Implemented | The account carries the password policy's settings; "no policy" (`NoSuchEntity`) is `password_policy_present: false`, and a denied or failed read leaves it `null`. | `tests/test_iam_credentials.py::TestAccountPosture`, `tests/test_boto3_collector_customfns.py`. Ruling Q143c. |
| req-aws-core-iam-credentials-7 | Login Profile On The User | Implemented | The user carries whether a login profile exists, when it was created and whether a reset is required; `NoSuchEntity` is "no console password", a denied read is `null`. | `tests/test_iam_credentials.py::TestLoginProfile`. Ruling Q143d. |
| req-aws-core-iam-credentials-8 | Root User From The Report | Implemented | The report's root row becomes one `aws_iam_root_user` node keyed on the ARN the report states, its flags and times taken from the row; no report yields no root node; an unreadable report fails the entry. | `tests/test_iam_credentials.py::TestCredentialReport`. Ruling Q143b. |
| req-aws-core-iam-credentials-10 | SSH Key Fingerprint | Implemented | Each SSH public key carries the `fingerprint` `GetSSHPublicKey` (`Encoding="SSH"`) states; a denied or failed call leaves it `null` and the key is still a node of a complete listing. `iam:GetSSHPublicKey` is in the read policy. | `tests/test_iam_credentials.py::TestWalk`, `::TestPolicy`. Ruling Q150a. |
| req-aws-core-iam-credentials-11 | Signing Certificate Kept, Ends At Its notAfter | Implemented | The certificate body is stored in `configuration`; the type's event time ends at the certificate's notAfter, read by `times.certificate_not_after`, which returns a zoned datetime or None and never raises. | `tests/test_iam_credentials.py::TestWalk::test_a_signing_certificates_public_body_is_kept_in_configuration`, `tests/test_times.py`, `tests/test_event_time.py::test_a_signing_certificate_holds_from_its_upload_until_its_not_after`. Ruling Q150b. |
| req-aws-core-iam-credentials-9 | Credential Dimension | Implemented | The four credential types carry `tap.computing.credential` (`access_key`, `ssh_key`, `certificate`, `password`) beside the cloud default; the root user, the user and the account do not. | `tests/test_iam_credentials.py::TestReaders::test_each_credential_type_carries_its_kind_on_the_credential_dimension`, `tests/test_credential_dimension.py`, `tests/test_dimension_seed.py`. Ruling Q146; computing_core seeds the dimension from 0.10.11 (`req-aws-core-credential-dimension`). |

### IAM Policy Documents, Inline Policies And Group Membership
----
RID: `req-aws-core-iam-policy-documents`

Status: `Proposed`

aws-core-tap#358, the follow-up `req-aws-core-iam-credentials` named (omissions rows U6, U7). aws_core collected
users, roles, groups and customer-managed policies and the attachments between them. It did not collect what the
policies say or who is in a group: a customer-managed policy carried its metadata but not its document, principals
carried no inline policies, and groups carried no members. A consumer asking "who can act as this role, or use this
policy?" could answer only from trust policies and attachments, so its holder list could be too short. George ruled
the shape on 2026-12-16 (aws-core-tap#358 rulings b and c, relayed by atc2): the model below, the per-principal
List/Get reads, and never `GetAccountAuthorizationDetails`.

#### Implementation

**The customer-managed policy's document.** The policy entry reads `GetPolicyVersion` for the version
`ListPolicies` names as `DefaultVersionId` (a hydrate op, slot `default_version`). The document lands on the existing
`aws_iam_policy` node as `policy_document`, stored as AWS returns it and URL-decoded to JSON
(`iam_inline_policies.decoded_document`). botocore already decodes it to a dict. A string is parsed as JSON first
and URL-decoded only when that fails, so a percent sequence inside a JSON document is kept. Neither form is
normalised. It is `null` when the call was denied or failed, and the slot's status
(`denied`, `error`) says which, so "not read" is never "no document". It is also `null`, with no call made, when the
listing named no default version. The document is moved out of the hydrate slot, so the node does not carry it twice.
AWS-managed policies are not this account's and are not collected (unchanged).

**Inline policies: their own node type** (ruling b). `aws_iam_inline_policy` is one inline policy of one user, role or
group, keyed by `(principal_arn, policy_name)`. An inline policy name is unique only within its principal, and the
principal's ARN carries the partition, the account and whether it is a user, a role or a group. It carries
`principal_type` (`user`, `role` or `group`), `principal_name` and `policy_document`, stored like the managed policy's:
as AWS returns it, URL-decoded to JSON, and `null` when its `Get` was denied or failed. CloudFormation's
`AWS::IAM::UserPolicy`, `AWS::IAM::RolePolicy` and `AWS::IAM::GroupPolicy` are each keyed
`(PolicyName, <principal name>)`; this one type covers all three and keys by the ARN (the identity declaration
says so). AWS has no tag operation for an inline policy, so `tags` is always `{}`, and it states no time for one, so
the type declares no event time.

**Containment and retirement.** The holding principal contains the policy through `HOLDS_INLINE_POLICY` (user, role
or group -> inline policy), in each of the three models' `CONTAINMENT_EDGES`. That is the plugin's existing
containment pattern (`req-aws-core-iam-credentials`, `HOLDS_ACCESS_KEY`): an inline policy is embedded in exactly
one principal and goes when it does. `collectors/boto3_collector/iam_inline_policies.py` lists the account's users,
roles and groups once per run. Per principal it lists the policy names (`ListUserPolicies`, `ListRolePolicies`,
`ListGroupPolicies`, each read to its last page) and reads each document with the matching `Get*Policy` (a hydrate op
per kind: `user_policy`, `role_policy`, `group_policy`). Each (principal, `HOLDS_INLINE_POLICY`) is recorded as a
completeness surface after import, the principal node as the subject (`req-aws-core-contained-type-triple`):

- a principal with no inline policy is complete and empty;
- a denied, failed or short listing is incomplete with its reason and contributes no items, so it never reads as
  "no inline policies";
- a reader that did not finish leaves every surface not admitted;
- a `ListUsers`, `ListRoles` or `ListGroups` whose final page still says there is more fails the entry, which the run
  reports as not read: the principals it did not return would otherwise have no surface and no items, a gap nothing
  else would show;
- a policy the listing named and `Get` then answered `NoSuchEntity` for was deleted in between: it is dropped, and
  the listing is not admitted.

`IamInlinePolicyFalsifier` lists the principal's policy names and looks for the name. `Get*Policy` cannot be the
probe, because it answers `NoSuchEntity` both when the policy is gone and when the principal is. A principal that is
gone is `UNDETERMINED`: its own falsifier retires it, and a contained cascade takes its policies.

**Group membership: an edge from each user to its group** (ruling b). `MEMBER_OF_IAM_GROUP` (user -> group) is a
reference, not containment: users and groups each exist on their own, and a user can be in several groups. The
members are read from the group side with `GetGroup`, paginated to its last page, inside the group reader
(`customfns.iam_groups_listed`). `GetGroup` was chosen over `ListGroupsForUser` (ruling c left the choice) for three
reasons:

- **Fewer calls.** It makes one paginated read per group, and an account has fewer groups than users.
- **One complete answer per group.** Each group's read is the whole answer to "who is in this group". That is the
  question the issue asks: expanding a group attachment into its users.
- **One authority claim per group.** The edge's claim is anchored at the group (direction inbound) and rests on that
  group's one read. A user-side read would need every user's read to be complete before any group could say its
  member set is whole.

The group keeps only the member ARNs (`_member_user_arns`). The rest of each user record is the user node's.
`_member_read` records the read's status (`complete`, `partial`, `failed`) and reason, and the edge rule's read
status is that same value. So a group whose members could not be read makes no claim that it has none: it never
proposes removing a membership.

**Reads and policy** (ruling c). Every call is recorded by the run's call ledger (`ledger.py`), and every per-item
read by its hydrate slot (`ok`, `absent`, `denied`, `error`; `hydrate.py`). The generated read policy (`iam_policy.py`)
gains the eight new read actions: `iam:GetPolicyVersion`, `iam:GetGroup`, `iam:ListUserPolicies`,
`iam:GetUserPolicy`, `iam:ListRolePolicies`, `iam:GetRolePolicy`, `iam:ListGroupPolicies` and `iam:GetGroupPolicy`.
Each one's mapping was read from the Service Authorization Reference on 2026-12-16, and each is a read.
aws-core-tap#358 states that all eight are in the AWS-managed `SecurityAudit` and `ReadOnlyAccess` policies; that was
not re-checked here. The walk also lists roles and groups (`iam:ListRoles`, `iam:ListGroups`). It declares those calls
in its module, so the generated policy now grants them too; before this change, the per-function scan did not see the
calls in the existing role and group readers. `iam:GetAccountAuthorizationDetails` is not called and not granted.

**Not evaluated, not parsed into statements.** A document is stored whole and never evaluated: deciding who can do
what is the consumer's job (aws-core-tap#358, "Not asking for"). Splitting documents into statement nodes, as
`policy_documents.py` does for Organizations policies (`req-aws-core-organizations-completeness-7`), is not built.
Whether it is worth building is an open question below.

**Sensitivity.** Each document is declared `access_policy`. Principal names and ARNs, and the member ARNs on a group,
are identifiers, stored as AWS returns them and not declared (ruling Q192c, 2026-12-17).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-iam-policy-documents-1 | Managed Policy Document | Proposed | Each customer-managed policy carries `policy_document`: its default version's document from `GetPolicyVersion(PolicyArn, VersionId=DefaultVersionId)`, a JSON object; a string is parsed as JSON first and URL-decoded only when that fails. A denied or failed call leaves it `null`, with the slot's status saying which; a policy with no default version is `null` and no call is made. The document is not kept a second time in the hydrate slot. | `tests/test_iam_policy_documents.py::TestManagedPolicyDocument`. |
| req-aws-core-iam-policy-documents-2 | Inline Policy Nodes | Proposed | Every user's, role's and group's inline policies are `aws_iam_inline_policy` nodes keyed `(principal_arn, policy_name)`, carrying `principal_type`, `principal_name` and `policy_document` (`null` when its `Get` was denied or failed), with no event time and `tags` `{}`. | `tests/test_iam_policy_documents.py::TestInlineWalk`, `::TestReaders`. |
| req-aws-core-iam-policy-documents-3 | Contained Per Principal, Surface Per Listing | Proposed | The principal contains each inline policy through `HOLDS_INLINE_POLICY`; every observed principal records one surface; a principal with none is complete-empty; a denied, failed or short listing is incomplete and contributes no items; a policy `Get` answers `NoSuchEntity` for is dropped and leaves the listing not admitted; a reader that did not finish leaves its surfaces not admitted; a principal listing whose final page says there is more fails the entry. | `tests/test_iam_policy_documents.py::TestInlineWalk`, `::TestContainment`. |
| req-aws-core-iam-policy-documents-4 | Group Membership From GetGroup | Proposed | Each group's members are read with `GetGroup`, paginated to the end; each member user gets one `MEMBER_OF_IAM_GROUP` edge to the group; only the members' ARNs are kept; a failed read is `failed` and a read whose last page says more is `partial`, in both `_member_read` and the edge rule's read status, never `complete`. | `tests/test_iam_policy_documents.py::TestGroupMembership`. |
| req-aws-core-iam-policy-documents-5 | Inline Policy Falsifier | Proposed | The falsifier answers present, dropped and forbidden from the principal's `List*Policies`, refuses before any call when the row's principal name, principal type, ARN or account disagree, treats a gone principal as undetermined, and reaches the GovCloud endpoint for a GovCloud ARN. | `tests/test_iam_policy_documents.py::TestFalsifier`. |
| req-aws-core-iam-policy-documents-6 | Read Policy Gains The Eight Reads Only | Proposed | The generated read policy grants `iam:GetPolicyVersion`, `iam:GetGroup` and the six inline List/Get actions, and still grants neither `iam:GetAccountAuthorizationDetails` nor any write. | `tests/test_iam_policy_documents.py::TestPolicy`. |

#### Open Questions

- Statement-level parsing of IAM documents (managed and inline), like `policy_documents.py` does for SCPs and RCPs,
  is not built. It is proposed to the maintainer, not decided.

### Transit Gateway
----
RID: `req-aws-core-transit-gateway`

Status: `Implemented`

The plugin can draw transit gateways, their VPC attachments, and transit gateway peering. Design
vocabulary, as above.

#### Implementation

- `aws_core__aws_transit_gateway`: `name`, `transit_gateway_id` (`tgw-…`), `owner_account_id`,
  `region`, `amazon_side_asn`, `auto_accept_shared_attachments`,
  `default_route_table_association`, `default_route_table_propagation`, `tags`. Source:
  `ec2:DescribeTransitGateways`; the three flags come from its `Options` (`enable` / `disable`
  there, `true` / `false` here, null when not observed).
- `aws_core__aws_transit_gateway_attachment`: `name`, `attachment_id` (`tgw-attach-…`),
  `resource_type` (AWS's `TransitGatewayAttachmentResourceType` enum: `vpc`, `vpn`,
  `vpn-concentrator`, `direct-connect-gateway`, `connect`, `peering`, `tgw-peering`,
  `network-function`), `resource_owner_account_id`, `tags`. Source:
  `ec2:DescribeTransitGatewayAttachments`.
- **Account ownership.** aws_core attaches a collected resource to its account through the
  collection-path dimension (`aws_account`), not through an edge or field. These two types add a
  typed owner field only where AWS reports one on the item and it can differ from the observing
  account: a transit gateway is routinely shared through AWS RAM (`OwnerId` →
  `owner_account_id`), and a cross-account attachment's VPC belongs to another account
  (`ResourceOwnerId` → `resource_owner_account_id`). The attachment does not repeat its gateway's
  owner; that is on the gateway node.
- `ATTACHED_TO_TRANSIT_GATEWAY` (attachment → its transit gateway, `TransitGatewayId`).
- `ATTACHES_VPC` (VPC attachment → VPC, `ResourceId` when `ResourceType` is `vpc`).
- `PEERS_WITH_TRANSIT_GATEWAY` (peering attachment → peer transit gateway, `ResourceId` when
  `ResourceType` is `peering`). A separate edge from `ATTACHED_TO_TRANSIT_GATEWAY` because the local
  and the far gateway are two relationships.
- `ROUTES_TRAFFIC` is not reused: attachment is a structural connection, not a route. Transit
  gateway route tables, when modelled, are where `ROUTES_TRAFFIC` applies. VPN, Direct Connect and
  Connect attachments have no far-side node type in aws_core yet, so they carry no far-side edge.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-transit-gateway-1 | Keyed On AWS Ids | Implemented | Transit gateway and attachment declare `NATURAL_KEY` on `transit_gateway_id` and `attachment_id`; each validates against AWS's id pattern or is blank. | |
| req-aws-core-transit-gateway-2 | Designable Before AWS Mints Ids | Implemented | Each type creates with only `name`. | |
| req-aws-core-transit-gateway-3 | Typed Options | Implemented | `amazon_side_asn` is null or an integer in one of AWS's two private ranges (64512-65534, 4200000000-4294967294); the three option flags are nullable booleans; `resource_type` is AWS's enum. | |
| req-aws-core-transit-gateway-4 | Attachment Edges | Implemented | `ATTACHED_TO_TRANSIT_GATEWAY` and `PEERS_WITH_TRANSIT_GATEWAY` declare attachment → transit gateway; `ATTACHES_VPC` declares attachment → VPC; none declares any other pair. | |

### AWS Pages
----
RIDs: `req-aws-core-page-dashboard`, `req-aws-core-page-organization`, `req-aws-core-page-network`,
`req-aws-core-page-scps`, `req-aws-core-page-security-groups`, `req-aws-core-page-baseline`,
`req-aws-core-panel-counts`, `req-aws-core-panel-baseline`, `req-aws-core-panel-scp-rulebook`,
`req-aws-core-layout-hints`

Status: `Implemented`

Reusable pages over whatever AWS nodes a grid holds. Nothing on them names a deployment: a consumer
that wants them in its own navigation adds a `NESTS_UNDER` edge from `/aws` to its page (highbar does,
under `/highbar`). `/aws/organization`, `/aws/network`, `/aws/scps`, `/aws/security-groups` and
`/aws/baseline` nest under `/aws` by URL. URLs carry no entity id.

#### Implementation

- Bundle `grift/pages.grift.json` (`pages` in `tap-plugin.toml`): six pages, three graph panels
  with their projections, elevations, layouts and scene searches, standard table and text panels,
  `aws-counts` panels (one per page that shows tiles), one `aws-baseline` and one `aws-scp-rulebook`
  panel. v0.4.0 added the last three pages and the side columns on `/aws` and `/aws/network`
  (aws-core-tap#75, George, highbar Q135, 2026-10-02). v0.4.1 split `roles-federated` out of `roles-other` and corrected the public-subnet
  wording, after the pages were checked against the Gruntwork-built GovCloud organization (aws-core-tap#75).
- `/aws` (**AWS**): `counts` (aws-counts), `estate` (graph: organisation tree, transit gateways and
  their attachments, VPCs, internet and NAT gateways, network firewalls, the boundaries OUs are scoped
  to), `per-ou` (projection table: accounts directly in each OU), `scope` (projection table: what each
  compliance boundary is scoped from). Beside them, a side column (`col-2-iam`, 1fr against the main
  column's 2fr): `iam` (aws-counts: roles AWS services assume, roles other accounts assume, roles anyone
  can assume, IAM users without MFA), then one table per trust type from the role's trust-policy summary
  fields — `roles-services` (`trusted_services`), `roles-accounts` (`trusted_account_ids`, never the
  role's own account), `roles-anyone` (`trusts_wildcard_principal`), `roles-federated` (the raw trust
  policy names a `Federated` principal: a SAML provider such as IAM Identity Center's, or an OIDC provider
  such as GitHub Actions; matched as text, as the security-group flags are), `roles-other` (none of the
  four: only principals in the role's own account) — and `users-no-mfa` (`mfa_enabled`
  false; a user whose MFA was not read is not listed). Side tables use `chrome: minimal` with every row
  loaded: the tiles above them carry the counts.
- `/aws/organization` (**Organization**): `tree` (graph: organization ⊃ OU ⊃ account and nothing
  else, laid out by `aws-organization.js`), `scp` (SCP attachments), `placement` (each account and
  its parent). Policies, boundaries and Identity Center stay in the tables and on `/aws`; drawing
  them as lines across the tree made it unreadable (George, 2026-09-24).
- `/aws/network` (**Network**): `plane` (graph: each transit gateway around its attachments, a line
  from each VPC attachment to its VPC, peering attachments to their peer; each VPC around its subnets
  and its internet gateway; NAT gateways and network firewalls placed by `RESIDES_IN_SUBNET`),
  `attachments` (gateway, attachment, VPC, CIDR), `subnets` (VPC, subnet, availability zone, CIDR,
  public), `igw` (every internet gateway), `dx` (Direct Connect: a text panel that says plainly that
  no connection is on the grid; the table of connections is future work). Beside them (`col-2-exposure`):
  `exposure` (aws-counts: default VPCs, public subnets, internet gateways), `default-vpcs` (each VPC with
  `is_default`, by the footprint that `HOSTS_VPC` it) and `public-subnets` (each subnet with `public`,
  which is `MapPublicIpOnLaunch`: it assigns a public IP at launch, not proof of a route to the internet,
  since route tables are not collected). The collector has no internet-gateway listing yet, so the
  internet-gateway tile counts only what is on the grid and the exposure intro says so.
- `/aws/scps` (**Service control policies**, nav weight 230): main column `counts` (aws-counts: SCPs,
  customer SCPs, SCP statements, Deny statements), `policies` (each SCP: AWS-managed or customer, its
  description and how many targets it is `ATTACHED_TO_TARGET`, counted through Gryphon's one optional
  hop), `statements` (each `aws_policy_statement` a policy `DECLARES_STATEMENT`: Sid, effect, actions,
  NotAction, resources, conditions; NotResource is written out by the rulebook), `attachments` (the
  same panel instance as `/aws/organization`'s `scp`); side column `rulebook` (aws-scp-rulebook, Deny).
- `/aws/security-groups` (**Firewall rules**, nav weight 240): `counts` (aws-counts: security groups,
  groups open to the internet inbound, groups with an all-protocol inbound rule, groups open to the
  internet outbound), `groups` (each group the footprint `HOSTS_SECURITY_GROUP`, the VPC it
  `RESIDES_IN_VPC`, inbound and outbound rule counts and the raw inbound list), `open` and
  `all-protocols` (the groups each flag matches); side column `reach` (a text panel saying what the
  page can and cannot see). **Narrowed:** rules exist only inside each group's raw `configuration`
  (`IpPermissions`, `IpPermissionsEgress`). Gryphon cannot walk into a JSON list
  (`req-grid-traversal-lang-filters-jsonpath` is Proposed), so a rule count is the list's length
  (`arrayCount`) and each flag is a `=~` match over the list as Postgres prints it as text: `"0.0.0.0/0"`
  or `"::/0"` quoted, and `"IpProtocol": "-1"`. A flag says some rule of the group matches; it cannot say
  that the open range and the all-protocol entry are the same rule, which ports a rule opens, or what a
  rule references. Outbound `0.0.0.0/0` is AWS's default for a new group, so it is counted, not flagged.
  Per-rule nodes are aws-core-tap#64.
- `/aws/baseline` (**Security baseline**, nav weight 250): `matrix` (aws-baseline).
- Panel type `aws-baseline` (`panels/baseline/__init__.py`, `templates/aws_core/panels/baseline.html`,
  `static/aws_core/css/posture.css`): one row per `aws_account_region` footprint, one column per
  control, each on, off or unknown with the reason in the cell's title. EBS default encryption is the
  footprint's `ebs_encryption_by_default`. The S3 public-access block is the four flags on the account
  node whose `account_id` is the footprint's (on when all four are on, off when any is off). Config recorder,
  GuardDuty, Security Hub and Access Analyzer are the nodes the footprint `HOSTS_*`: on when one is
  recording / `ENABLED` / present / `ACTIVE`, off when one exists and none is. Control Tower is on when
  an enabled baseline with status `SUCCEEDED` `APPLIES_TO_TARGET` the account or an OU above it
  (`NESTED_UNDER_PARENT`, any depth), off when every covering baseline `FAILED`. Everything else is
  unknown: a null field is not read, and a missing node is not seen. The collector proves a service is
  off only with a complete, empty listing (spec-aws-core-landing-zone.md § Security Services), and that
  completeness statement is kept on the run's batch, which Gryphon does not read; so absence is never
  drawn as off. One Gryphon read per control (OPTIONAL MATCH v0 admits one optional hop and returns only
  its count); folding is pure (`fold_baseline`); a failed read marks its column failed.
- Panel type `aws-scp-rulebook` (`panels/scp_rulebook/__init__.py`,
  `templates/aws_core/panels/scp_rulebook.html`, `static/aws_core/css/posture.css`): the statements of
  `config.effect` (default `Deny`) grouped by policy, each policy with the targets it is
  `ATTACHED_TO_TARGET` (or "attached to nothing — has no effect"), each statement one numbered rule:
  "Denies every action on any resource when `aws:principalarn` matches `arn:…:root`". `*` reads as every
  action / any resource, NotAction and NotResource as "every action except" / "any resource except",
  and condition operators in words (`stringlike` → matches, `ForAllValues:` → every value, `IfExists` →
  if present); an operator outside the vocabulary is shown as AWS spells it. Turning a statement into
  words is pure (`rule_of`).
- Layout module `static/aws_core/js/projections/aws-organization.js` (the organization graph): nests
  on `NESTED_UNDER_PARENT` only and drops any other node a search brings in. The organization lays
  its children out in columns; each OU lays its children out in rows, wrapping at its
  `layout:columns`; both from the nodes' layout tags (below). With no tags each OU still draws its
  children in rows by label, and the organization's top level is placed best-effort by OU role
  (below).
- Best-effort organization rows `static/aws_core/js/runtime/org-rows.js` (George, 2026-10-02,
  Q139/Q146: ordering of OUs on the org diagram belongs in the layout code). It applies only when no
  direct child of the organization carries a placement tag (`layout:order`, `layout:column`,
  `layout:row`); one such tag on any of them keeps the tag-driven columns above for the whole level,
  so a design that places its top level explicitly (highbar's) does not move. `layout:fill` and
  `layout:columns` size a box and do not count as placement. Otherwise:
  **foundational OUs**, a top-level OU whose name, compared case-insensitively, is one of the OU
  names AWS recommends in *Organizing Your AWS Environment Using Multiple Accounts* (Security,
  Infrastructure, Sandbox, Suspended, Exceptions, Policy Staging, Transitional, Deployments,
  Individual Business Users), share one bottom row in name order, followed in that row by the
  accounts the organization holds directly (the management account), in name order. **Every other
  top-level OU is a workload OU** and takes a row of its own above the foundational row, the largest
  subtree first (OUs plus accounts beneath it, at any depth), ties in name order; a workload OU
  stretches across the organization. This is the one place a layout reads a name, and only against
  AWS's published list: no deployment's names are in the code. Below the top level nothing changes.
  Tags on the real AWS resources are never used to declare ordering; using them as layout hints is
  backlogged, not built (aws-core-tap#83). Pure functions, unit-tested under node in
  `tests/js/org_rows.test.mjs`; no CI lane runs JavaScript yet, so that file is run by hand.
- Layout hints `static/aws_core/js/runtime/layout-hints.js`, importable by any layout module: neutral
  tag keys on the node itself. `layout:order` (integer) orders siblings; unordered siblings follow,
  by label. `layout:column` (integer, default 0) picks a column where the parent lays out in columns.
  `layout:columns` (integer, on a parent) wraps its children at that many per row; 1 stacks them.
  `layout:row` (integer) groups a parent's children into rows where the layout asks for rows by tag; inside a row, siblings sharing a `layout:column` stack in one column.
  `layout:fill` (`"true"`) widens a box that shares its column with other siblings to the
  parent's inner width (when every sibling is in that one column) or to the column's widest box;
  a box alone in its column is a row cell and takes the rest of its row. The helpers
  stamp `_stage` / `_order` for tap_viz's `ranked` inner layout; a parent with more than one row
  gets an invisible row box per row (view-only `_layout_row` nodes and `_LAYOUT_ROW` edges, sized
  bottom-up by the projection like any box). They name no entity type and no deployment; the tag
  values come from whatever seeds or collects the node. tap_viz is the natural long-term home.
- Layout module `static/aws_core/js/projections/aws-estate.js`, shared by the dashboard and network graphs: nests on
  `NESTED_UNDER_PARENT` (organization and OU around their children), `ATTACHED_TO_TRANSIT_GATEWAY`
  (a gateway around its attachments), `PARTITIONED_INTO_SUBNET` (a VPC around its subnets),
  `ATTACHED_TO_VPC` (a VPC around its internet gateway) and the collector's `aws_account` dimension
  (an account around what was collected in it). A `RESIDES_IN_SUBNET` source in exactly one subnet of
  the scene nests in that subnet and its line is hidden; one in several subnets of a single VPC (a
  network firewall's per-zone endpoints) nests in the VPC and keeps a line to each subnet. The
  derivation is a `_PLACED_IN` scene edge the module adds and removes itself (the shadow-nodes
  pattern); it is never stored. Inside a VPC, subnets stand in one column per availability zone (the
  subnet's `availability_zone`, zones in name order), public subnets first, then by label; what the
  VPC holds directly stands in a column to their left. **Known gap:** tap_viz's graph panel lifts only a
  node's `tags` onto the scene, not its model fields, so today no zone reaches the layout and a VPC's
  subnets stand as a compact square-ish block in label order instead. Every other edge is a line; roots stack in
  bands. Nothing is placed by name or id. Standard icon-badge node style.
- Panel type `aws-counts` (`panels/counts/__init__.py`, `templates/aws_core/panels/counts.html`,
  `static/aws_core/css/counts.css`), registered in `AppConfig.ready()`. `config.tiles` picks tiles
  from a fixed catalogue (default: the dashboard set — accounts, OUs, SCPs, VPCs, internet gateways,
  internet-facing load balancers, buckets not blocking public access, network firewalls, transit
  gateways, attachments, KMS keys). The catalogue's later tiles appear only where an instance names
  them, each narrowed by a Gryphon `WHERE`, never by Python over raw configuration: customer SCPs, SCP
  statements, Deny statements, security groups, the three security-group rule flags, default VPCs,
  public subnets, roles by trust type and IAM users without MFA; `config.boundaries` (default true) adds one tile per compliance boundary
  counting the accounts inside it, where an account is inside when it or any OU above it is
  `SCOPED_TO_COMPLIANCE_BOUNDARY` the boundary. Reads go through Gryphon; folding is pure.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-page-dashboard-1 | Dashboard Seeded | Implemented | `/aws` exists and mounts counts, estate, per-ou and scope. | Observed on the highbar dev grid, 2026-09-24. |
| req-aws-core-page-organization-1 | Organization Page Seeded | Implemented | `/aws/organization` exists, mounts tree, scp and placement, and its breadcrumb parent is `/aws`. | |
| req-aws-core-page-organization-2 | Tree Only | Implemented | The tree graph's searches return organizations, OUs, accounts and `NESTED_UNDER_PARENT` edges, nothing else: no policy, boundary or Identity Center node or line. | Observed on the highbar dev grid, 2026-09-24. |
| req-aws-core-layout-hints-1 | Order And Column From Tags | Implemented | Siblings are placed by `layout:order`, and under the organization by `layout:column`; a node's name and id are never read for placement, save the organization's untagged top level, which is matched against AWS's recommended OU names only (`req-aws-core-layout-hints-4`). | Observed on the highbar dev grid, 2026-09-24. |
| req-aws-core-layout-hints-2 | Fill To Lane | Implemented | A `layout:fill` box sharing its column with siblings widens to the parent's inner width when all siblings share that column, else to the column's widest box; a box alone in its column takes the rest of its row. | Observed on the highbar dev grid, 2026-09-24. |
| req-aws-core-layout-hints-3 | Rows From Tags | Implemented | A parent's `layout:columns` wraps its children into rows of at most that many (1 stacks them); where the layout groups by `layout:row`, children sharing a value share a row, and those in a row sharing a `layout:column` stack in one column. | Observed on the highbar dev grid, 2026-09-24. |
| req-aws-core-layout-hints-4 | Organization Rows By OU Role | Implemented | When no direct child of the organization carries `layout:order`, `layout:column` or `layout:row`, each top-level OU not named in AWS's recommended OU list (case-insensitive) takes its own row, largest subtree first, ties by name, above one bottom row holding the listed (foundational) OUs by name and then the organization's own accounts by name; any one placement tag keeps the tag-driven placement for the whole level; deeper levels are unchanged; tags on collected AWS resources are not read for ordering. | `tests/js/org_rows.test.mjs` (node, run by hand). Rendered in headless Chromium with the real layout module on synthetic scenes, 2026-10-02; not yet observed on a running stack. |
| req-aws-core-page-network-1 | Network Page Seeded | Implemented | `/aws/network` exists, mounts plane, attachments, igw and dx, and its breadcrumb parent is `/aws`. | |
| req-aws-core-page-network-2 | Direct Connect Stated, Not Invented | Implemented | With no Direct Connect data, the dx section says no connection is on the grid; it draws no placeholder site. | |
| req-aws-core-page-network-3 | VPCs Hold Their Subnets | Implemented | The plane nests each subnet in the VPC that `PARTITIONED_INTO_SUBNET` it, in its availability zone's column (a compact block while the scene carries no zone), and each internet gateway in the VPC it is `ATTACHED_TO_VPC`; a resource in one subnet nests in it, a resource in several subnets of one VPC nests in the VPC with a line to each. | `tests/test_network_page_bundle.py` (scene searches). The layout itself has no JS test and is not yet observed in a browser. |
| req-aws-core-page-network-4 | Subnets Table | Implemented | `/aws/network` mounts `subnets`, one row per subnet a VPC is partitioned into, with zone, CIDR and public. | `tests/test_network_page_bundle.py`. |
| req-aws-core-panel-counts-1 | Counts Fold Purely | Implemented | Tiles fold from Gryphon envelopes by pure functions; a failed read renders "read failed", never 0. | `tests/test_counts_panel.py` |
| req-aws-core-panel-counts-2 | Design Marked | Implemented | A tile whose counted nodes are all dcom=design is marked design. | `tests/test_counts_panel.py` |
| req-aws-core-panel-counts-3 | Boundary Membership Follows The Tree | Implemented | An account counts inside a boundary when it or an OU above it at any depth is scoped to the boundary. | `tests/test_counts_panel.py` |
| req-aws-core-panel-counts-4 | Dashboard Set By Default | Implemented | An instance with no `config.tiles` shows the eleven dashboard tiles; every later tile appears only where an instance names it, and narrows in Gryphon. | `tests/test_counts_panel.py` |
| req-aws-core-page-dashboard-2 | IAM Side Column | Implemented | `/aws` mounts iam, roles-services, roles-accounts, roles-anyone, roles-federated, roles-other and users-no-mfa in a side column beside the existing four. | `tests/test_demo_pages_bundle.py`; rendered on the GovCloud demo grid, 2026-10-02. |
| req-aws-core-page-network-5 | Exposure Side Column | Implemented | `/aws/network` mounts exposure, default-vpcs and public-subnets in a side column; the main column is unchanged. | `tests/test_demo_pages_bundle.py`; rendered on the GovCloud demo grid, 2026-10-02. |
| req-aws-core-page-scps-1 | SCP Page Seeded | Implemented | `/aws/scps` exists, mounts counts, policies, statements, attachments and rulebook, and its attachments slot is the same panel instance as `/aws/organization`'s scp slot. | `tests/test_demo_pages_bundle.py` |
| req-aws-core-page-security-groups-1 | Firewall Page Seeded | Implemented | `/aws/security-groups` exists and mounts counts, groups, open, all-protocols and reach. | `tests/test_demo_pages_bundle.py` |
| req-aws-core-page-security-groups-2 | Flags Say What They Are | Implemented | The open-to-the-internet and all-protocol searches and tiles use one pattern each, matched over the group's rule list as text; the page states that a flag marks the group, not the rule. | `tests/test_counts_panel.py`, `tests/test_demo_pages_bundle.py` |
| req-aws-core-page-baseline-1 | Baseline Page Seeded | Implemented | `/aws/baseline` exists and mounts matrix. | `tests/test_demo_pages_bundle.py` |
| req-aws-core-panel-baseline-1 | Unknown Is Never Off | Implemented | A null setting, a missing service node, a missing account link and an uncovered account each render unknown; a failed read renders failed; only a value AWS answered renders off. Design (`dcom=design`) footprints get no row, and design accounts, service nodes and baselines are never read as observed. | `tests/test_baseline_panel.py` |
| req-aws-core-panel-baseline-2 | One Row Per Footprint | Implemented | The matrix has one row per `aws_account_region`, each with a cell per control in a fixed order, and a service node lands on the footprint that hosts it. | `tests/test_baseline_panel.py` |
| req-aws-core-panel-scp-rulebook-1 | Statements In Words | Implemented | `*`, NotAction, NotResource and condition operators read as words; an unknown operator is shown as AWS spells it; rules are numbered across the book in policy order. | `tests/test_scp_rulebook_panel.py` |
| req-aws-core-panel-scp-rulebook-2 | Unattached Is Said | Implemented | A policy attached to nothing says it has no effect; when attachments could not be read it says that instead. | `tests/test_scp_rulebook_panel.py` |

#### Future

- Nest VPCs in their accounts on the network graph from the `aws_account` dimension, as the estate projection
  does (`req-aws-core-account-dimension`).
- Replace the dx text panel with a table of connections, virtual interfaces and Direct Connect
  gateways (`req-aws-core-direct-connect`) once a grid holds one.
- Per-rule security-group flags once rules are nodes (aws-core-tap#64): the open range, ports and
  protocol of the same rule, and what a rule references.
- An "off" for Config, GuardDuty, Security Hub and Access Analyzer when the collector's completeness
  statement says the listing was complete and empty: needs that statement readable from a page.

### Resource Placement
----
RID: `req-aws-core-placement`

Status: `Implemented`

Edges that say which account owns a resource, which VPC holds a VPC-wide resource, and which subnet
a networked resource sits in, so a page can nest account → VPC → subnet → resource from real edges.

#### Implementation

- `BELONGS_TO_ACCOUNT` (resource → `aws_account`): ownership by an account **other than the one the run
  collects in** (`req-aws-core-account-dimension`). A resource the collecting account owns carries that
  account as its `aws_account` dimension and has no edge. The sources are listed, so a type that can be
  owned from elsewhere is added on purpose. Excluded: region, AZ, the account itself, the Organizations
  types (their placement is `NESTED_UNDER_PARENT`) and Bedrock foundation models, which AWS owns.
- `RESIDES_IN_VPC` (security group, network ACL, route table, target group, VPC endpoint → VPC):
  VPC-wide resources that are not placed in a subnet. A gateway-type VPC endpoint has no subnet.
- `PARTITIONED_INTO_SUBNET` (VPC → subnet): the one containment edge.
- `RESIDES_IN_SUBNET` (EC2 instance, Lambda, ECS service and task, EKS cluster, RDS, ElastiCache,
  OpenSearch, NAT gateway, ALB, ELB, network firewall, VPC endpoint, SageMaker endpoint → subnet):
  one edge per subnet. A resource in subnets reaches its VPC through the subnet, so its VPC is never
  recorded twice.
- `USES_SECURITY_GROUP` (EC2 instance, network interface → security group): one edge per group the resource
  uses. The groups guard its traffic, so this is the edge a reachability question follows. A reference, not
  containment. Other resources that use groups (Lambda, RDS, ALB, ECS awsvpc) are added as sources on purpose.
- `ATTACHED_TO_VPC` (internet gateway → VPC): kept apart from `RESIDES_IN_VPC` because an internet
  gateway exists on its own and can be detached and attached elsewhere.
- `RESIDES_IN_AZ` (subnet → `aws_az`): the zone a subnet was created in. A subnet lives in exactly one
  zone and cannot span zones or move, so there is one edge per subnet; the edge schema has no
  cardinality field, so the rule is stated in the edge description and not enforced on write
  (unified-systems-com/tap#794). Subnet-placed resources reach their zone through the subnet and do
  not carry it, as they do not carry `RESIDES_IN_VPC`. It is a reference: the zone is AWS's reference
  topology, never retires with a subnet, and is not a second containing parent (the VPC is the only
  one). The subnet's `availability_zone` field is the AWS-reported string the collector derives this
  edge from (matched to the `aws_az` node of that name); placement queries use the edge.
- **Delete tree.** Only `PARTITIONED_INTO_SUBNET` is containment, declared on `Vpc` through
  `CONTAINMENT_EDGES` and `OUTBOUND_EDGES`. A subnet exists only inside its VPC. The cascade stops at
  the subnet, which declares nothing. VPC-wide resources point child → VPC, and a cascade cannot
  follow an inbound edge, so they stay live, with their edge ended. Account ownership is a
  reference, not containment: a RAM-shared resource is used from other accounts, and an account's
  subtree can exceed `TAP_CASCADE_MAX_CLOSURE`. Containment takes effect only on a core that
  implements `req-grid-service-delete-cascade`. On the plugin's floor core, the declaration is inert.
- **VPC becomes a constrained source.** `OUTBOUND_EDGES` on `Vpc` means an edge type whose sources
  are undeclared can no longer start at a VPC. Edge types that list the VPC, or leave the source
  WILDCARD, are unaffected (permission union). No shipped grift has an edge out of a VPC.
- **How a collector derives them later** (no collector change in this PR; collector changes are
  additive and separate): from the raw item, not from typed fields, which these resource models
  mostly do not carry. `BELONGS_TO_ACCOUNT` comes from the item's owner field (`OwnerId`,
  `OwnerAccountId`, `ownerAccount`), and is written only when that owner is not the run's account. `RESIDES_IN_VPC` comes from
  `VpcId`. `PARTITIONED_INTO_SUBNET` comes from the subnet's `VpcId`. `RESIDES_IN_SUBNET` comes from
  `SubnetId` or each entry of the item's subnet list. `USES_SECURITY_GROUP` comes from the instance's
  `SecurityGroups[].GroupId` or the interface's `Groups[].GroupId`. `ATTACHED_TO_VPC` comes from
  `Attachments[].VpcId`. `RESIDES_IN_AZ` comes from the subnet's `AvailabilityZone`.
  These are manifest `edges` entries like the existing ones.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-placement-1 | Account Ownership Edge | Implemented | `BELONGS_TO_ACCOUNT` declares every account-owned aws_core type as a source and `aws_account` as its target, and excludes region, AZ, account, the Organizations types and Bedrock models. The edge is written only for an owner other than the collecting account (`req-aws-core-account-dimension-2`). | |
| req-aws-core-placement-2 | VPC And Subnet Placement | Implemented | `RESIDES_IN_VPC`, `RESIDES_IN_SUBNET` and `ATTACHED_TO_VPC` declare the pairs above and no others; a subnet-placed resource is not a `RESIDES_IN_VPC` source. | |
| req-aws-core-placement-3 | VPC Contains Its Subnets | Implemented | `Vpc.CONTAINMENT_EDGES == ("PARTITIONED_INTO_SUBNET__aws_core",)`; a contained cascade from a VPC retires its subnets and leaves a security group that `RESIDES_IN_VPC` live. | Cascade test skips on a core without `cascade`. |
| req-aws-core-placement-4 | Owner Not Duplicated | Implemented | The network-plane types added with these edges carry no `owner_account_id`; ownership is the edge. | The transit gateway types keep the AWS-reported owner field from `req-aws-core-transit-gateway`. |
| req-aws-core-placement-6 | Security Group Use | Proposed | `USES_SECURITY_GROUP` declares the EC2 instance and the network interface as its only sources and `aws_security_group` as its only target; no model lists it in `CONTAINMENT_EDGES`. | `test_network_plane_vocabulary.py::TestEdges`. |
| req-aws-core-placement-5 | Subnet Zone Edge | Implemented | `RESIDES_IN_AZ` declares `aws_subnet` as its only source and `aws_az` as its only target; no model lists it in `CONTAINMENT_EDGES`, so a contained cascade from a VPC retires its subnets and leaves their zones live. | Exactly-one per subnet is stated, not enforced (unified-systems-com/tap#794). |

### Account Membership Is A Dimension
----
RID: `req-aws-core-account-dimension`

Status: `Implemented`

Which account a resource is in is recorded **once**, as the `aws_account` dimension the collector stamps on every node and edge it writes (`collector.py`, the run's account id). It is not also written as an edge from every resource to the account, because an edge from every resource makes the account node a hub that hides the structure that matters (VPC to subnet to instance, role to policy) and grows with every resource collected (aws-core-tap#81, ruled 2026-10-28). The project's own description of a dimension is a concept used to stand in for a super node that is not worth drawing edges to everywhere.

#### Implementation

- **Same account: dimension only.** A resource the collecting account owns carries `aws_account = <that account>` and no `BELONGS_TO_ACCOUNT` edge. A footprint (`aws_account_region`) is always the collecting account's, so it carries none either; its account is its `account_id` field and the dimension.
- **Different owner: the edge, because the dimension would be wrong.** A resource observed from an account that does not own it (shared in through AWS RAM) gets `BELONGS_TO_ACCOUNT` to its real owner, read from its owner field (`owner_path`, `req-aws-core-regional-containment-5`). There the dimension records who observed it, not who owns it.
- **Reading the owner.** A reader takes a resource's owner from its `BELONGS_TO_ACCOUNT` target when it has one, otherwise from its `aws_account` dimension.
- **The account node keeps its own structure.** Its attributes, its place in the organization (`NESTED_UNDER_PARENT`, `ENROLLS_ACCOUNT`) and its footprints are real graph structure and stay edges.
- **A type collected from now on** adds no account edge. A manifest `edges` rule never writes `BELONGS_TO_ACCOUNT`; a `containment` block does, through `containment.py`, and only for a different owner.
- **Not done here: existing edges.** Grids already hold same-account `BELONGS_TO_ACCOUNT` edges. They are not removed by this change; retiring them is a separate issue that removes them by identity (ruled 2026-10-28). The dimension key is still the bare `aws_account`; renaming it is aws-core-tap#16.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-account-dimension-1 | The Dimension Is The Membership | Implemented | A collected resource carries `aws_account` set to the collecting account in its dimensions. | `tests/test_boto3_collector_regional_containment.py::TestEnabledRegion::test_own_vpc_has_no_account_edge_and_carries_the_account_dimension` |
| req-aws-core-account-dimension-2 | The Edge Only For A Different Owner | Implemented | `containment_envelopes` writes `BELONGS_TO_ACCOUNT` only when `owner_of` differs from the collecting account; for the same account it writes the footprint's `HOSTS_*` edge and no account edge. | The shared-VPC test in the same file covers the other branch. |
| req-aws-core-account-dimension-3 | The Footprint Carries No Account Edge | Implemented | `footprint_envelopes` returns the footprint node alone. | `test_footprint_has_no_edge_to_its_account` |
| req-aws-core-account-dimension-4 | No Manifest Rule Writes The Edge | Implemented | No manifest entry's `edges` rule has `BELONGS_TO_ACCOUNT` as its `edge_type`. | `tests/test_account_dimension.py` |
| req-aws-core-account-dimension-5 | The Baseline Panel Joins By Account Id | Implemented | The baseline panel matches a footprint to its account node by `account_id`, not by an edge. | `tests/test_baseline_panel.py` |
| req-aws-core-account-dimension-6 | Existing Same-Account Edges Retire By Identity | Proposed | The same-account `BELONGS_TO_ACCOUNT` edges already on a grid are removed by identity in a separate change. | aws-core-tap#109; not part of this requirement's code. |
| req-aws-core-account-dimension-7 | Every Key Written Has A Declared Dimension Node | Implemented | `grift/dimension.grift.json` declares one Dimension node per dimension key aws_core writes, named exactly as the key: `tap.cloud` (the model and edge default) and `cloud`, `aws_account` and `aws_region` (the collector's stamp). Nodes are never minted on the fly (George, 2026-11-12, aws-build Q50), so core's id-keyed dimension map (tap#711) can resolve every key. The v0.1.0 node named `tap.cloud: aws` keeps its id and is renamed to its key; the seed batch id changed so an existing grid re-seeds it. | `tests/test_dimension_seed.py` |
| req-aws-core-account-dimension-8 | aws_core's Dimension Keys Are Renamed, cloud Retired | Implemented | George 2026-11-12 (aws-build Q55a, Q56): computing_core owns the cloud dimension as `tap.computing.cloud`, keeping the id of aws_core's former `tap.cloud` node, so every aws_core model's `DEFAULT_DIMENSIONS` and every edge type's `default_dimensions` stamp `tap.computing.cloud: aws` and aws_core's seed no longer declares that id. `aws_account` and `aws_region` are renamed `aws.account` and `aws.region`, keeping their node ids. `cloud`, which duplicated the cloud dimension, is retired: never stamped, still declared so old rows resolve. Migration `0055_rename_aws_dimensions` renamed `tap.cloud` and `aws_region` and dropped `cloud` and `aws_account` on upgraded rows (Q60a: old `aws_account` values named the observer, not the owner); it went with the TAP 0.6.0 migration reset, which reloads rather than migrates a pre-reset grid, so that clause is Retired and its three migration tests with it. Seed v0.4.0, new batch id. | `tests/test_dimension_seed.py` |
| req-aws-core-account-dimension-9 | aws.account Is The Owning Account | Implemented | George 2026-11-12 (aws-build Q57). `aws.account` names the account that OWNS a resource, filled in order: the account segment of the resource's own ARN when its natural key is one (`aws` for AWS-managed resources); else an explicit owner field (the entry's `containment.owner_path`, or a projected `owner_account_id` / `resource_owner_account_id`); else the account whose credential listed it (`containment.resource_owner`). Organizations: an account node carries its own id; the organization, roots, OUs, policies and every edge of the tree carry the management account (`organizations._Reader._owned_by`). No second, observing-account dimension (the run records that), and no data migration of values: the next collection re-stamps. The falsifiers' scope check now compares with the owner, which closes the RAM-share misread; the Organizations falsifiers' reach is organization membership, not the dimension. | `tests/test_owner_account.py` |
| req-aws-core-account-dimension-10 | AWS-Managed Resources Are Outside Deletion Checking | Implemented | George 2026-11-12 (aws-build Q60b). A resource AWS itself owns carries `aws.account = "aws"` (its ARN's account segment), which never equals a customer credential's account: `_scope_check` answers `scope_unknown` for it, and `_AwsFalsifier.batch_falsify` declines it before any credential is resolved or AWS call made, so every falsifier, including one added later, refuses it the same way. `IamPolicyFalsifier` also declines AWS-managed policies by `is_aws_managed`, by design. A new falsifier for a type that can be AWS-owned must decide this explicitly. | `tests/test_aws_managed_guard.py` |

### Credential Types Carry tap.computing.credential
----
RID: `req-aws-core-credential-dimension`

Status: `Implemented`

Every aws_core type whose instances **are** credentials declares `tap.computing.credential` in its
`DEFAULT_DIMENSIONS`, valued by the kind of credential it is, beside `tap.computing.cloud: aws`. The
dimension is computing_core's (George 2026-11-23, aws-build Q146a). It is open (Q151a): its seed declares
no `values`, and its description documents the kinds `access_key`, `password`, `ssh_key`, `certificate`,
`api_key`, `token`, `crypto_key`, `secret_store` (Q146b) and `mfa_device` (Q151d). aws_core uses only
documented kinds, so one filter finds every credential across all plugins and the value splits the kinds.

#### Implementation

The type is tagged by what the thing is, read from its description and the AWS resource behind it:

| Type | Kind | Why |
| --- | --- | --- |
| `aws_kms_key` | `crypto_key` | A key that encrypts and signs (Q146b names KMS keys). |
| `aws_acm_certificate` | `certificate` | An X.509 TLS certificate. |
| `aws_iam_server_certificate` | `certificate` | An X.509 server certificate stored in IAM. |
| `aws_iot_certificate` | `certificate` | The X.509 certificate a device authenticates with. |
| `aws_iot_ca_certificate` | `certificate` | A CA certificate registered to verify device certificates; a certificate is a credential even when not secret (Q146). |
| `aws_dms_certificate` | `certificate` | A certificate (PEM or Oracle wallet) DMS presents for SSL endpoints. |
| `aws_transfer_certificate` | `certificate` | A signing, encryption or TLS certificate a Transfer Family profile uses, optionally imported with its private key. |
| `aws_apigateway_client_certificate` | `certificate` | The client certificate API Gateway presents to a backend. |
| `aws_apigateway_api_key` | `api_key` | A key callers present to an API Gateway stage. |
| `aws_location_api_key` | `api_key` | A key callers present to Amazon Location Service. |
| `aws_secrets_manager_secret` | `secret_store` | A container whose value is a credential (Q146b names it). |
| `aws_codebuild_source_credential` | `token` | The credential CodeBuild uses to reach a source provider: an OAuth token, a personal access token, a CodeConnections connection or a Secrets Manager secret holding one. Bitbucket's `BASIC_AUTH` form is a username and app password; the type cannot be split per instance, and most forms are tokens. |
| `aws_transfer_host_key` | `ssh_key` | The SSH host key an SFTP server proves itself with; `ssh_key` names the SSH use, which is what a reader filters on, where `crypto_key` would hide it among KMS keys. |
| `aws_ec2_key_pair` | `ssh_key` | The SSH key pair an instance is launched with. |
| `aws_certificatemanager_acme_external_account_binding` | `access_key` | An ACME external account binding: a key id and an HMAC key a client presents to bind an ACME account, the same id-and-secret shape as an access key (kept as `access_key`, Q151c). |
| `aws_iam_virtual_mfa_device` | `mfa_device` | A virtual MFA device: the second factor an IAM user authenticates with (Q151d). |
| `aws_iam_access_key` | `access_key` | An IAM user's long-term access key id and secret (`req-aws-core-iam-credentials`). |
| `aws_iam_ssh_public_key` | `ssh_key` | The SSH public key an IAM user authenticates to CodeCommit with. |
| `aws_iam_signing_certificate` | `certificate` | An X.509 signing certificate an IAM user signs requests with. |
| `aws_iam_service_specific_credential` | `password` | A generated user name and password (or API key) an IAM user holds for one AWS service. |

Not tagged: identities (`aws_iam_user`, `aws_iam_role`, the account root (`aws_iam_root_user`), `aws_elasticache_user`,
`aws_memorydb_user`, `aws_transfer_user`, `aws_cognito_user_pool_client`), policies and configuration
(`aws_iam_policy`, `aws_lambda_code_signing_config`, `aws_signer_signing_profile`,
`aws_redshift_snapshot_copy_grant`), issuers and trust anchors (`aws_acm_private_ca`,
`aws_eks_certificate_authority`, `aws_rolesanywhere_trust_anchor`,
`aws_elasticloadbalancingv2_trust_store`), things that only reference a credential (`aws_kms_alias`,
`aws_eventbridge_connection`, `aws_glue_connection`, `aws_codestarconnections_connection`,
`aws_iot_role_alias`, `aws_iot_certificate_provider`), challenges and endpoints
(`aws_certificatemanager_acme_domain_validation`, `aws_certificatemanager_acme_endpoint`,
`aws_ec2_ipam_external_resource_verification_token`), a Keyspaces keyspace (`aws_cassandra_keyspace`, a
database namespace), and `aws_ssm_parameter`, whose instances are
credentials only when their `type` is `SecureString`: a type default would tag every `String` and
`StringList` parameter too, so the type carries none and a reader filters SecureString parameters on
`type` until the collector stamps `secret_store` per SecureString parameter (ruled Q151b, not built
yet: unified-systems-com/aws-core-tap#295).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-credential-dimension-1 | The Credential Types Are Tagged | Implemented | Exactly the twenty types in the table above declare `tap.computing.credential`, each with the value shown, and every value is one of the kinds computing_core's seed documents. | `tests/test_credential_dimension.py` |
| req-aws-core-credential-dimension-2 | computing_core Declares The Dimension | Implemented | aws_core does not seed `tap.computing.credential`; computing_core does, open (no `values`) with every kind aws_core uses documented in its description, so a computing_core release carrying it precedes this change and the `depends_on` entry names that release as its floor. | `tests/test_dimension_seed.py` |

### Direct Connect
----
RID: `req-aws-core-direct-connect`

Status: `Implemented`

Design vocabulary for AWS Direct Connect, so the network page can draw the full path from the
customer router to a transit gateway.

#### Implementation

- `aws_core__aws_dx_connection`: `name`, `connection_id` (`dxcon-…`), `location` (the DX location
  code), `bandwidth` (AWS's string, e.g. `10Gbps`), `is_hosted` (null until observed), `region`,
  `tags`. Source: `directconnect:DescribeConnections` / `DescribeHostedConnections`.
- `aws_core__aws_dx_gateway`: `name`, `direct_connect_gateway_id` (a UUID), `amazon_side_asn` (AWS's
  two private ranges, or null). Source: `DescribeDirectConnectGateways`. It is global, so it has no
  region. It has no tags, because that call returns none.
- `aws_core__aws_dx_virtual_interface`: `name`, `virtual_interface_id` (`dxvif-…`),
  `virtual_interface_type` (`private` / `public` / `transit`), `vlan` (1-4094), `customer_asn` (AWS's
  `asn`: the customer side), `region`, `tags`. Source: `DescribeVirtualInterfaces`.
- `CARRIED_ON_CONNECTION` (VIF → connection) and `ATTACHED_TO_DX_GATEWAY` (VIF → DX gateway).
- **DX gateway ↔ transit gateway reuses the attachment.** AWS represents a DX gateway association on
  the transit gateway side as a transit gateway attachment of resource type
  `direct-connect-gateway`, with its own `tgw-attach-…` id. So the association is that
  `aws_transit_gateway_attachment` node: `ATTACHED_TO_TRANSIT_GATEWAY` to the gateway, and the new
  `ATTACHES_DX_GATEWAY` to the DX gateway. A direct DX-gateway-to-TGW edge would record the same fact
  a second time.
- **The customer end is open.** `TERMINATES_AT_CUSTOMER_DEVICE` (connection → WILDCARD) points at
  whatever node represents the customer's router or colocation device. aws_core does not model
  on-premises equipment.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-direct-connect-1 | Keyed On AWS Ids | Implemented | Connection, gateway and VIF declare `NATURAL_KEY` on `connection_id`, `direct_connect_gateway_id` and `virtual_interface_id`; each validates against AWS's id shape or is blank. | |
| req-aws-core-direct-connect-2 | Typed Fields | Implemented | Bandwidth pattern, VIF type enum, VLAN 1-4094, and the DX gateway's ASN limited to AWS's private ranges. | |
| req-aws-core-direct-connect-3 | Edges | Implemented | `CARRIED_ON_CONNECTION`, `ATTACHED_TO_DX_GATEWAY` and `ATTACHES_DX_GATEWAY` declare the pairs above; `TERMINATES_AT_CUSTOMER_DEVICE` leaves its target open. | |

### PrivateLink
----
RID: `req-aws-core-privatelink`

Status: `Implemented`

The provider and consumer sides of AWS PrivateLink: how tenants reach highbar privately.

#### Implementation

- `aws_core__aws_vpc_endpoint_service`: `name`, `service_id` (`vpce-svc-…`), `service_name`,
  `acceptance_required`, `private_dns_name`, `region`, `tags`. Source:
  `ec2:DescribeVpcEndpointServiceConfigurations`.
- `aws_core__aws_vpc_endpoint`: `name`, `vpc_endpoint_id` (`vpce-…`), `endpoint_type` (AWS's enum),
  `service_name`, `private_dns_enabled`, `region`, `tags`. Source: `ec2:DescribeVpcEndpoints`.
- `CONSUMES_ENDPOINT_SERVICE` (endpoint → endpoint service), for an endpoint whose service is a
  modelled PrivateLink service. An AWS-service endpoint (for example S3) is recorded only in
  `service_name`.
- The service's load balancer **reuses `ROUTES_TRAFFIC`**, with the endpoint service added as a
  source. The service forwards consumer traffic to the NLB or GWLB behind it, which is the same
  relationship a load balancer or route table already records with that edge.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-privatelink-1 | Keyed On AWS Ids | Implemented | Endpoint service and endpoint declare `NATURAL_KEY` on `service_id` and `vpc_endpoint_id`. | |
| req-aws-core-privatelink-2 | Consumer Edge | Implemented | `CONSUMES_ENDPOINT_SERVICE` declares endpoint → endpoint service only. | |
| req-aws-core-privatelink-3 | Provider Routing Reuses ROUTES_TRAFFIC | Implemented | The endpoint service is a `ROUTES_TRAFFIC` source. | |

### Route 53 Resolver DNS Firewall
----
RID: `req-aws-core-dns-firewall`

Status: `Implemented`

#### Implementation

- `aws_core__aws_route53_resolver_firewall_rule_group`: `name`, `rule_group_id` (`rslvr-frg-…`),
  `rule_count`, `block_domain_lists`, `allow_domain_lists`, `alert_domain_lists`, `region`, `tags`.
  The rules are summarised as typed name lists, one per action, with no rule blob. Source:
  `route53resolver:ListFirewallRules` (`FirewallDomainListId`, `Action`) joined to
  `GetFirewallDomainList` (`Name`; AWS-managed lists keep AWS's name).
- `FILTERS_VPC_DNS` (rule group → VPC), one per `FirewallRuleGroupAssociation`, with
  `additionalProperties: false` properties `priority` (100-9900) and `mutation_protection`, both from
  `AssociateFirewallRuleGroup`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-dns-firewall-1 | Keyed On AWS Id | Implemented | The rule group declares `NATURAL_KEY = ("rule_group_id",)`. | |
| req-aws-core-dns-firewall-2 | Typed Rule Summary | Implemented | Domain lists are arrays of non-empty name strings per action; no rule or domain blob. | |
| req-aws-core-dns-firewall-3 | Association Edge | Implemented | `FILTERS_VPC_DNS` declares rule group → VPC and validates `priority` and `mutation_protection`, refusing any other property. | |

### ACM Private CA
----
RID: `req-aws-core-private-ca`

Status: `Implemented`

#### Implementation

- `aws_core__aws_acm_private_ca`: `name`, `ca_arn`, `ca_type` (`ROOT` / `SUBORDINATE`),
  `key_algorithm`, `status`, `usage_mode` (all AWS's enums), `subject_common_name`, `tags`. Source:
  `acm-pca:DescribeCertificateAuthority`.
- `ISSUED_BY_CA` (subordinate CA or ACM certificate → issuing private CA): the CA chain for the
  `pki` account, and which private CA issued an ACM private certificate (`CertificateAuthorityArn`).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-private-ca-1 | Keyed On CA ARN | Implemented | The CA declares `NATURAL_KEY = ("ca_arn",)`; the ARN validates against the acm-pca shape or is blank. | |
| req-aws-core-private-ca-2 | Typed Enums | Implemented | CA type, key algorithm, status and usage mode are AWS's enums (blank = not observed). | |
| req-aws-core-private-ca-3 | Issuer Edge | Implemented | `ISSUED_BY_CA` declares private CA or ACM certificate → private CA. | |

### CodePipeline Pipeline
----
RID: `req-aws-core-codepipeline`

Status: `Implemented`

Design vocabulary for an AWS CodePipeline pipeline, so a deploy flow (a pipeline that pulls a Terraform
bundle from S3, plans, waits for a human, and applies) can be drawn from real nodes. Raised as
Issue# 96 - aws-core-tap (https://github.com/unified-systems-com/aws-core-tap/issues/96).

#### Implementation

- `aws_core__aws_codepipeline_pipeline`: `name`, `pipeline_arn`, `stage_names` (the stage names in pipeline
  order), `pipeline_type` (`V1` / `V2`), `execution_mode` (`QUEUED` / `SUPERSEDED` / `PARALLEL`), `region`,
  `tags`. Source: `codepipeline:GetPipeline` (`pipeline.stages[].name`, `pipelineType`, `executionMode`,
  `metadata.pipelineArn`) and `ListTagsForResource`. No collector emits it yet.
- Identity is the ARN: a pipeline name is unique only within one account and region.
- Stages are names, not nodes. The actions inside a stage appear only as the edges they imply
  (`RETRIEVES_SOURCE_FROM`, `RUNS_BUILD`, `ASSUMES_ROLE`); a manual approval action has no node, because
  nothing outside the pipeline refers to it.
- No `configuration` blob: no source fills one, and no typed field needs the action configuration.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-codepipeline-1 | Keyed On Pipeline ARN | Implemented | The pipeline declares `NATURAL_KEY = ("pipeline_arn",)`; the ARN validates against the CodePipeline shape in any supported partition or is blank. | `tests/test_codepipeline_codebuild_vocabulary.py` |
| req-aws-core-codepipeline-2 | Typed Fields | Implemented | `pipeline_type` and `execution_mode` are AWS's enums (blank = not observed); `stage_names` is an array of non-empty strings; `tags` is a flat string map. | |
| req-aws-core-codepipeline-3 | No Blob, No Owner Copy | Implemented | The type has no `configuration` and no `owner_account_id`; the owning account is `BELONGS_TO_ACCOUNT`. | |

### CodeBuild Project
----
RID: `req-aws-core-codebuild`

Status: `Implemented`

Design vocabulary for an AWS CodeBuild project (Issue# 96 - aws-core-tap).

#### Implementation

- `aws_core__aws_codebuild_project`: `name`, `project_arn`, `environment_image`, `compute_type`,
  `source_type`, `vpc_attached`, `region`, `tags`. Source: `codebuild:BatchGetProjects`
  (`arn`, `environment.image`, `environment.computeType`, `source.type`, `vpcConfig.vpcId`, `tags`).
  No collector emits it yet.
- Identity is the ARN, as for the pipeline. The name part of the ARN follows botocore's `ProjectName` shape
  (2-150 characters, letters, digits, hyphen and underscore, starting alphanumeric); the longest valid ARN fits
  the column.
- `compute_type` is AWS's string, not an enum, because AWS adds compute types with new environment types.
  `source_type` is AWS's enum (blank = not observed).
- `vpc_attached` is null until observed; `false` means observed, with no VPC configuration. The project's
  VPC, subnets and security groups are not edges yet (see Deliberately Not Included).
- **No environment variables, buildspec or source credentials.** A project's `environment.environmentVariables`
  can hold plaintext secrets and its `source.buildspec` can inline commands; nothing here needs them, so there
  is no `configuration` field and no field for either. A collector must also keep them out of any persisted
  payload (`persist_configuration: false`, with the sensitivity review in the `add-aws-type` skill).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-codebuild-1 | Keyed On Project ARN | Implemented | The project declares `NATURAL_KEY = ("project_arn",)`; the ARN validates against the CodeBuild project shape in any supported partition or is blank. | `tests/test_codepipeline_codebuild_vocabulary.py` |
| req-aws-core-codebuild-2 | Typed Fields | Implemented | `source_type` is AWS's enum (blank = not observed); `vpc_attached` is boolean or null; `tags` is a flat string map. | |
| req-aws-core-codebuild-3 | Nothing That Can Carry A Secret | Implemented | The type has no `configuration`, environment-variable or buildspec field. | |
| req-aws-core-codebuild-4 | Null Is Unobserved | Implemented | A project created without `vpc_attached` stores null, and one created with `false` stores false. | |

### Deploy-Flow Edges
----
RID: `req-aws-core-deploy-flow-edges`

Status: `Implemented`

The edges that connect the two types above, and the Lambda and secret that feed them, to the rest of the
vocabulary (Issue# 96 - aws-core-tap). Names follow `<ACTION>_<OBJECT>` (`req-tap-plugin-edge-naming`); the
edge points from the initiator, and `_FROM` is used only where data flows against the edge.

#### Implementation

- `RETRIEVES_SOURCE_FROM` (pipeline → S3 bucket): the pipeline's S3 source action. The pipeline initiates
  the pull and the object flows back, so it is data-backwards and takes `_FROM`. It is its own edge, apart
  from `RETRIEVES_CONTENT_FROM` (a CDN fetching an origin): one edge, one relationship. Which object key the
  action names is not a property: a pipeline can have several S3 source actions on one bucket, and an edge
  found by type, source and target holds one.
- `RUNS_BUILD` (pipeline → CodeBuild project): a build or test action starts a build of the project. The
  stage and action are not modelled; the stage names are on the pipeline.
- `WRITES_OBJECT` (Lambda → S3 bucket): the function uploads objects, for example the Terraform bundle a
  pipeline later pulls. Data flows the way the edge points, so no `_FROM`. Sources are Lambda functions
  only; a second writer type is added on purpose.
- `RETRIEVES_SECRET_FROM` (Lambda or CodeBuild project → Secrets Manager secret): the reader calls
  `GetSecretValue` or has the secret mapped into its environment. The value flows back, so `_FROM`. The edge
  states that the read exists, never the value.
- `ASSUMES_ROLE` gains the pipeline and the project as sources (their service roles); its target is still
  `aws_iam_role`.
- `BELONGS_TO_ACCOUNT` gains the pipeline and the project as sources.
- **Delete tree.** None of these is containment. A pipeline does not own its bucket, role, project or
  secret, and the types declare no `CONTAINMENT_EDGES`.
- **GovCloud.** CodePipeline and CodeBuild are available in both GovCloud (US) regions. The CodeConnections
  source actions (GitHub and others) exist only in GovCloud (US-East), and the CodeBuild action has no batch
  builds there. Both statements are taken from Issue# 96 - aws-core-tap, which cites the AWS GovCloud User
  Guide; they were not re-checked against AWS here. They constrain what a collector can read, not the
  vocabulary, and the partition-aware ARN patterns above accept `aws-us-gov`.

#### Deliberately Not Included

- **A collector.** No manifest entry exists for either type, so nothing populates them yet. Adding one is
  the `add-aws-type` skill's work: a sensitivity declaration for every call (`GetPipeline`,
  `ListPipelines`, `BatchGetProjects`, `ListProjects` and the tag calls; a project's environment variables
  and a pipeline's action configuration are the locations to review), the requester's ruling on
  `persist_configuration`, edge derivation from the pipeline's action configuration (`S3Bucket`,
  `ProjectName`) and the project's `serviceRole`, and the live trial run. The edges above are declared
  now so those emitters have somewhere to land.
- **Edges the demo does not need:** a pipeline's artifact-store KMS key (`ENCRYPTED_WITH_KEY`), a CodeBuild
  project's VPC, subnets and security groups (`RESIDES_IN_VPC`, `RESIDES_IN_SUBNET`), its log group
  (`WRITES_LOGS`, being retired), and an S3-sourced build project (`RETRIEVES_SOURCE_FROM` with a project
  source).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-deploy-flow-edges-1 | Four New Edges | Implemented | `RETRIEVES_SOURCE_FROM` (pipeline → bucket), `RUNS_BUILD` (pipeline → project), `WRITES_OBJECT` (Lambda → bucket) and `RETRIEVES_SECRET_FROM` (Lambda or project → secret) declare exactly those endpoints. | `tests/test_codepipeline_codebuild_vocabulary.py` (declarations and accepted pairs). The write path does not reject other pairs (tap#794), so the rejection cases test the declaration. |
| req-aws-core-deploy-flow-edges-2 | Existing Edges Extended | Implemented | `ASSUMES_ROLE` and `BELONGS_TO_ACCOUNT` list the pipeline and the project as sources. | |
| req-aws-core-deploy-flow-edges-3 | Data-Backwards Edges Take `_FROM` | Implemented | The three retrieval-style edges are named `RETRIEVES_*_FROM`; `WRITES_OBJECT` is not. | |
| req-aws-core-deploy-flow-edges-4 | No Containment | Implemented | Neither new type declares `CONTAINMENT_EDGES`. | |

### v0 Non-Goals
----
RID: `req-aws-core-nongoals`

Status: `Proposed`

The following are explicitly deferred from v0:

- live AWS account discovery (querying a running account to populate the grid)
- AWS service catalog modeling (products vs. resource types)
- cross-account and cross-region edge inference
- CloudFormation/Terraform state import
- cost and billing data
- CloudWatch metrics and alarm integration
- Local Zones and Wavelength Zones
- China and isolated-partition support (GovCloud is in scope: `req-aws-core-scope-2`, `req-aws-collector-partition`)
- plugin dependency declarations
- API endpoints for AWS-specific queries

#### Future

Live account discovery is the next major capability. It will require AWS credentials (assumed role or org-level access) and should populate all resource types, edges, and configuration metadata for a running AWS environment. The catalog refresh skill provides the foundation for this by maintaining the reference data that live discovery will build on.

**Editor's note (tap-plugin-aws-core#42):** live account discovery shipped since this section
was written — `collectors/boto3_collector` — but this list is otherwise accurate: the grid it
writes is still add/update only. See [Reconciliation Foundation — Falsifiers](#reconciliation-foundation--falsifiers) below and `req-aws-collector-reconcile`
(`specs/spec-aws-core-collector-v0.md`, Backlog) for what "grid-state reconciliation" now
means and how much of it exists.

### Reconciliation Foundation — Falsifiers
----
RID: `req-aws-core-reconcile-falsifiers`

Status: `Implemented`

`tap-plugin-aws-core#42`. This plugin had zero falsifier/reconciliation infrastructure: no
`[falsifiers]` manifest table, no base `Falsifier` subclass, nothing registered — the grid
accumulates AWS resources that no longer exist (`README.md`'s Roadmap item 1). This
requirement is the foundation two sibling PRs build specific-resource-type falsifiers on top
of, mirroring `tap-plugin-github-core`'s already-shipped `falsifiers.py` (github-core#151) and
core's `tap_grid.falsifiers` / `tap_grid.falsifier_testing`.

#### Implementation

- **`[falsifiers]` manifest table**, `tap-plugin.toml`: the foundation registered one entry,
  `aws_core__aws_subnet = "tap_plugin.aws_core.falsifiers.SubnetFalsifier"`; `tap-plugin-aws-core#43`
  adds `VpcFalsifier`, `Ec2InstanceFalsifier` and `SecurityGroupFalsifier` beside it, on a shared
  `_Ec2Falsifier(_AwsFalsifier)` (region from the `aws_region` dimension, else a type hint, else a
  fallback sweep that may find but never drop — `falsifiers.py`'s module docstring). `requires_tap`
  moved to `>=0.2.1` — 0.1.6, the release before it, refuses the `[falsifiers]` key at
  manifest parse (`tap_plugins/manifest.py::_parse_falsifiers`).
- **`tap_plugin/aws_core/falsifiers.py`**: a base `_AwsFalsifier(Falsifier)` mirroring
  `_GithubFalsifier`'s shape but simpler — `Boto3Collector` is single-account
  ("manifest-driven, single account, no deletes", its own docstring), so there is no
  GitHub-App-style `Reach`; the analogous check compares the resolved credential's STS
  caller-identity account against the candidate's own `aws_account` dimension
  (`collectors/boto3_collector/collector.py` stamps `dimensions = {"cloud": "aws",
  "aws_account": account_id, "aws_region": region_label}` on every node it writes). A mismatch,
  or a candidate with no `aws_account` dimension at all, is `UNDETERMINED(scope_unknown)`
  without a probe.
- **Subnet, not VPC, is the concrete proof — the task that opened this requirement suggested
  VPC, and that turned out to be wrong.** `tap_plugins/validate/service.py`'s
  `_check_falsifier_coverage` (a `loads`-level check every plugin repo's CI runs under
  `--strict`, promoting its warning to a hard failure) reads a model's `CONTAINMENT_EDGES` to
  find the edge's declared TARGETS, not the declaring model itself — a candidate is a child
  held under a parent, never the parent. `Vpc.CONTAINMENT_EDGES ==
  ("PARTITIONED_INTO_SUBNET__aws_core",)` (`req-aws-core-placement`) and that edge's target
  is `aws_core__aws_subnet`, so **Subnet** is the one type this plugin's existing containment
  declaration already marks reconcilable — not VPC, which nothing today makes a containment
  target of anything. Registering a `VpcFalsifier` instead would have been unreachable
  infrastructure that also left the coverage check's one real warning unaddressed, which
  would red `validate_plugin --strict` the moment `requires_tap` moved to a core release
  that carries the check (as this PR's own `requires_tap` bump does).
- **`SubnetFalsifier(_AwsFalsifier)`**: probes `ec2:DescribeSubnets(SubnetIds=[subnet_id])`
  in the candidate's own region; compares AWS's `SubnetId` (the grid's `NATURAL_KEY`) and
  `OwnerId`. `InvalidSubnetID.NotFound` (and the generic `*.NotFound` / `*NotFoundException`
  AWS error-code shapes every service follows) is `not_found`; `UnauthorizedOperation` /
  `AccessDenied(Exception)` is `forbidden`; a rate-limit code is `rate_limited`; anything else,
  including a `BotoCoreError`, is `errored` — never guessed at.
- **`AwsAccount` / `AwsOrganization` declare `CONTAINMENT_EDGES = ()` explicitly**, each with a
  comment citing why, rather than leaving it an unexplained inherited default:
  - Cascade requires the retiring node to be the edge's SOURCE
    (`tap_grid/models.py::BaseModel.__init_subclass__`: `CONTAINMENT_EDGES ⊆ OUTBOUND_EDGES`;
    `tap_grid/services/_impl.py::_contained_children` walks `from_entity_id=<parent>`).
    `BELONGS_TO_ACCOUNT` (resource → account) and `NESTED_UNDER_PARENT` (OU/account →
    OU/organization) both point child → parent, so neither model is ever a source of an edge
    reaching something it "owns" — this was already the `req-aws-core-organizations` ruling
    above ("Both edges point child → parent... an account also outlives its organization"),
    restated here as an explicit class-level declaration.
  - `edges/BELONGS_TO_ACCOUNT.edge.json` and `edges/RESIDES_IN_VPC.edge.json` both carry the
    same disclaimer in their own manifest description: "a reference, not containment" — RAM
    sharing and `TAP_CASCADE_MAX_CLOSURE` fan-out for `BELONGS_TO_ACCOUNT` specifically. A
    blanket account-level cascade over all 52 `BELONGS_TO_ACCOUNT` source types would
    contradict that already-documented design, not fix a gap.
  - Retiring an account therefore ends the `BELONGS_TO_ACCOUNT` edges that point at it (only a resource owned by this account and observed from another has one, `req-aws-core-account-dimension`) (the
    tombstone endpoint rule) and leaves the resources themselves live; each resource type's
    own truth is a question for that type's own falsifier (the sibling PRs' work), never a
    blanket account-level cascade.
- **`AwsOrganization` has no falsifier; `AwsAccount` now does (amended by tap-plugin-aws-core#50,
  `req-aws-core-organizations-collect` below).** The account-identity reasoning above
  (`Boto3Collector.run()` treats the run's OWN credential/region-scope/account-identity failure
  as unrecoverable, mirroring `tap-plugin-github-core`'s foundation-layer abort,
  `specs/spec-github-core-reliability.md` `req-github-core-reliability-absence`) still holds for
  the boto3 manifest engine's single-account scope, and is why `AwsOrganization` — the credential
  cannot lose sight of its OWN account, and nothing contains the organization — has none. It does
  not apply to which OUs and accounts an **organization** holds: that is an external,
  independently-falsifiable fact (`req-grid-reconcile-falsifier`), which is what
  `OrganizationalUnitFalsifier` and `AccountFalsifier` (`req-aws-core-organizations-collect`)
  judge. `AwsOrganization` additionally still has no collector emitting a candidate FOR it (it is
  never itself a containment target), so this paragraph's original "no collector at all"
  observation is retired without contradicting the row below it.
- **Candidates now flow from a live run for the Organizations tree only.** `boto3_collector`
  still does not produce completeness statements for its manifest-driven resource types
  (`req-aws-collector-reconcile`, `specs/spec-aws-core-collector-v0.md`, still Backlog) — Subnet
  stays judging-layer-only, proved by `tap_grid.falsifier_testing.run_four_cases` against a fake
  `ec2` client (`tap_plugin/aws_core/tests/test_falsifiers.py`) with no live surface behind it.
  The Organizations tree is the exception: `collectors/boto3_collector/organizations.py` records
  one completeness surface per parent listing it reads to the end
  (`req-aws-core-organizations-collect-4`), so `OrganizationalUnitFalsifier` and
  `AccountFalsifier` are reachable from a real run today.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-reconcile-falsifiers-1 | Manifest Table | Implemented | `tap-plugin.toml` declares `[falsifiers]` with `aws_core__aws_subnet`; `requires_tap` is `>=0.2.1` or later (now `>=0.3.0`). | |
| req-aws-core-reconcile-falsifiers-2 | Four Proof Cases | Implemented | `SubnetFalsifier` produces `PRESENT_AT_PROBE` / `DROPPED_FROM_OBSERVATION` / `UNDETERMINED(forbidden)` / `REIDENTIFIED` against a fake `ec2` client, run through `tap_grid.falsifier_testing.run_four_cases`. | |
| req-aws-core-reconcile-falsifiers-3 | Single-Account Scope Check | Implemented | A candidate whose `aws_account` dimension does not match the falsifier's resolved credential account is `UNDETERMINED(scope_unknown)` without a probe. | |
| req-aws-core-reconcile-falsifiers-4 | Account/Org Declare No Containment Of Their Own | Superseded | Both originally declared `CONTAINMENT_EDGES == ()`. Neither does anymore, for two independent reasons: `AwsAccount`'s is superseded by `req-aws-core-reconcile-containment` below (containment for the five account-exclusive types it owns); `AwsOrganization`'s is superseded by `req-aws-core-organizations-collect-2` (its two OU/account containment edges). `BELONGS_TO_ACCOUNT` stays unreversed for every other type `AwsAccount` owns, and `AwsAccount` remains a containment TARGET of `AwsOrganization` (`ENROLLS_ACCOUNT`), never a reversal either. | Superseded by two separate PRs (tap-plugin-aws-core#43 and #50) for two separate reasons; neither reverses `BELONGS_TO_ACCOUNT`. |
| req-aws-core-reconcile-falsifiers-5 | Account/Org Falsifier Registration | Amended | `AwsOrganization` still has no falsifier (nothing contains it; it also still has no collector emitting a candidate for it). `AwsAccount` now does — `AccountFalsifier`, `req-aws-core-organizations-collect-3` — because which accounts an organization holds is an external, falsifiable fact distinct from the collector's own account identity, which is what the foundation-abort reasoning this row originally generalized from actually covers. | Superseded by tap-plugin-aws-core#50; the original all-or-nothing reading of this row was too broad. |
| req-aws-core-reconcile-falsifiers-6 | Completeness Statements — First Surfaces (tap-plugin-aws-core#43, #49, #50) | Implemented | `boto3_collector` now produces completeness surfaces from three independent sources: its five account-scoped `containment` manifest entries (IAM role/user/policy, OIDC provider, S3 bucket — `req-aws-core-reconcile-containment-2`), its four region-scoped `containment` manifest entries (VPC, subnet, EC2 instance, security group — `req-aws-core-regional-containment`), and, independent of the manifest engine entirely, its own Organizations-tree read (`req-aws-core-organizations-collect-4`). Every other manifest-driven listing still records none. | Narrowed by tap-plugin-aws-core#43, #49 and #50: this row no longer describes every reconcilable type as backlog; see [Account-Scoped Containment](#account-scoped-containment--iam--s3-reconcile) and [Region-Scoped Containment](#region-scoped-containment). |

### Account-Scoped Containment — IAM & S3 Reconcile

RID: `req-aws-core-reconcile-containment`

Status: `Implemented`

`tap-plugin-aws-core#43`. The falsifier foundation above (`req-aws-core-reconcile-falsifiers`)
and the sibling storage/IAM falsifiers (`aws-core-tap#41`) built the JUDGING half of reconcile
with nothing to judge: `AwsAccount.CONTAINMENT_EDGES` was empty, so no IAM role, IAM user,
customer-managed IAM policy, IAM OIDC provider or S3 bucket could ever become a retirement
candidate, however correct its falsifier. This requirement builds the missing FAN-OUT half for
exactly those five types — the ones an AWS account owns exclusively, never shares, and whose
account-scoped listing is a complete inventory of them.

#### Implementation

- **Five NEW parent → child edge types**, each `aws_core__aws_account` → one owned type:
  `OWNS_IAM_ROLE__aws_core`, `OWNS_IAM_USER__aws_core`, `OWNS_IAM_POLICY__aws_core` (scoped to
  customer-managed policies — an AWS-managed policy belongs to AWS, not the account),
  `OWNS_OIDC_PROVIDER__aws_core`, `OWNS_BUCKET__aws_core`. Declared on `AwsAccount`'s
  `OUTBOUND_EDGES` and `CONTAINMENT_EDGES` (superseding the empty declaration
  `req-aws-core-reconcile-falsifiers-4` made, with the comment there rewritten to say why:
  these five are account-EXCLUSIVE — never RAM-shared, never regional — which is exactly the
  property `BELONGS_TO_ACCOUNT` lacks for the general resource population and why that edge
  stays an unreversed reference). `ATTACHES_POLICY__aws_core` (role/user → customer-managed
  policy) and `TRUSTS_ACCOUNT__aws_core` (role → the cross-account accounts its trust policy
  names) are two further edges the same fan-out work makes possible, not containment
  themselves.
- **A `containment` manifest block** (`aws_resource_manifest.schema.json`), on the four entries
  it now names (`aws_core__aws_iam_role`, `aws_core__aws_iam_user`, `aws_core__aws_iam_policy`,
  `aws_core__aws_iam_oidc_provider`, `aws_core__aws_s3_bucket`): `{parent: "account", relation,
  edge_type, why}`. The collector emits the account → item edge for every item a `containment`
  entry's listing returns (`collectors/boto3_collector/edges.py::emit_containment`), from the
  credential's own resolved account (STS `GetCallerIdentity`), never from anything the item
  itself claims.
- **The completeness seam** (`collectors/boto3_collector/listing.py`): a `ListingWalk` per
  `containment` entry, filled in by the source driver while it consumes pages
  (`source.py::iter_listing` for a plain `aws_op`; the four new `custom_fn`s —
  `iam_roles_described`, `iam_users_described`, `iam_customer_policies_listed`, and
  `iam_oidc_providers_described`'s existing one-call walk — for the rest) and turned into an
  authored completeness surface (`surface_statement`) after the batch is submitted
  (`collector.py::run`, mirroring `tap_plugin.github_core`'s `_note_listing` /
  `record_surface` sequencing: the subject is resolved to the account's own grid id, which this
  run's batch just wrote). `enumeration_complete` is derived from the walk itself — the final
  page's own continuation marker (`page_says_more`), never asserted by the collector — and
  `source_consistent` is always `"unknown"` with a reason: AWS documents no snapshot guarantee
  across the pages of any of these listings.
- **IAM role and user identity + posture fields.** `IamRole` gains `role_id`,
  `permissions_boundary_arn`, `last_used_at`, `attached_policy_arns`, `trusted_account_ids`,
  `trusted_services`, `trusts_wildcard_principal`; `IamUser` gains `user_id`,
  `permissions_boundary_arn`, `password_last_used`, `attached_policy_arns`, `mfa_enabled`
  (widened to nullable — `False` used to mean both "no MFA" and "not read"); `IamPolicy` gains
  `policy_id`, `default_version_id`, `attachment_count`, `is_attachable`. `role_id` / `user_id`
  / `policy_id` are AWS's own immutable ids, not reused across a delete-and-recreate under the
  same ARN — the concrete answer to `aws-core-tap#41`'s flagged gap ("a genuinely open
  follow-up... only AWS's own immutable RoleId/UserId would catch" a same-path recreation).
  `ListRoles` / `ListUsers` omit `PermissionsBoundary`, `RoleLastUsed` and `Tags` by AWS's own
  documented contract, so each role/user is read again with `GetRole` / `GetUser` (a `hydrate`
  op, per item, alongside `ListAttached*Policies`). `IamUser` and `IamPolicy` also gain the
  canonical `tags` field (`req-aws-core-fields-4`) — both were manifest-collected but had never
  carried it, a v0.4.0-scar shape `test_aws_core_tags_field.py` derives from the manifest
  specifically so this cannot recur silently.
- **The trust-policy summary** (`collectors/boto3_collector/iam_trust.py`,
  `summarize_trust_policy`): partition-aware ARN parsing (`aws`, `aws-us-gov`, `aws-cn`) reduces
  a role's `AssumeRolePolicyDocument` to `trusted_account_ids` (every OTHER account an `Allow`
  statement's `Principal.AWS` names — the cross-account assume-role targets an organization
  rollout needs), `trusted_services` and `trusts_wildcard_principal`. Only `Effect: Allow`
  grants; `Condition` is not evaluated, so the field says who is NAMED and the wildcard flag
  says the name is unconditional, without claiming to evaluate IAM. Feeds `TRUSTS_ACCOUNT__aws_core`.
- **`IamOidcProviderFalsifier`** (`falsifiers.py`, registered in `[falsifiers]`): the fifth
  falsifier this containment makes reachable; `GetOpenIDConnectProvider` by ARN, the same
  "looked up by the value under test" reasoning `aws-core-tap#41`'s `IamPolicyFalsifier` gives
  for why `REIDENTIFIED` cannot occur. The other four falsifiers this containment activates
  (`S3BucketFalsifier`, `IamRoleFalsifier`, `IamUserFalsifier`, `IamPolicyFalsifier`) are
  `aws-core-tap#41`'s and are not duplicated here.
- **GovCloud region handling.** IAM and STS are global per account AND PARTITION — there is no
  `us-east-1` in `aws-us-gov`. `aws_account_singleton`, `iam_roles_described`,
  `iam_users_described`, `iam_customer_policies_listed` and `iam_oidc_providers_described` all
  take the engine's region-bound `client_for` in preference to a hardcoded `us-east-1` session
  client, and `Boto3Collector.run`'s `us-east-1`-region-scope warning (CloudFront/ACM tags) is
  now conditioned on the region set actually being commercial-partition, so a GovCloud-only run
  is not warned about a commercial-only concern it cannot have.

#### What this deliberately does not do

- **The other ~47 `BELONGS_TO_ACCOUNT` source types stay references.** EC2 instances, VPCs and
  the rest are regional, some are RAM-shareable, and an account's full resource fan-out can
  exceed `TAP_CASCADE_MAX_CLOSURE`; each needs its own regional listing and its own
  containment decision, not a blanket account-level one. That remains
  `req-aws-collector-reconcile`, Backlog.
- **No scope/region node.** The design this requirement's predecessor named as "the real
  substrate" (a scope node per account and region) is still unbuilt; these five containment
  edges are account-global (IAM) or account-wide-across-regions (S3 `ListBuckets`), so they did
  not need it. A regional type still does.
- **Attached AWS-managed policies are not graph edges.** `ATTACHES_POLICY__aws_core` is scoped
  to customer-managed policies, whose nodes this collector holds; the full attachment list
  (AWS-managed included) lives on `attached_policy_arns`, since an edge to an uncollected node
  would only dangle.

### Region-Scoped Containment
----
RID: `req-aws-core-regional-containment`

Status: `Implemented`

`tap-plugin-aws-core#49`. Before this, no regional compute/network type had a containment
parent: `Vpc.CONTAINMENT_EDGES` reached only `aws_subnet` (`req-aws-core-placement`), and every
other type — VPC itself, EC2 instances, security groups, and the rest of the regional surface —
had none, so `req-aws-core-reconcile-falsifiers`' falsifiers (and the sibling PR,
tap-plugin-aws-core#44, that builds four of them) had no candidates to judge: the collector
recorded no completeness statement for any listing, so `tap_grid.candidates.derive_candidates`
had nothing to derive from. This closes that gap for four types and builds the substrate the
rest can extend.

#### Implementation

- **`aws_core__aws_account_region`** (`models/aws_account_region.py`): one node per (account,
  region) the collector's credential is scoped to — the parent every regional containment edge
  fans out from. Deliberately not `AwsRegion` (shared by every account; a listing read by one
  account says nothing about another's resources — see the model's own docstring) and
  deliberately not `AwsAccount` (`req-aws-core-reconcile-falsifiers-4`'s ruling stands: one
  account-wide fan-out would exceed the cascade cap and conflate independently-succeeding or
  -failing regional listings). Identity is `(account_id, region_code)`
  (`req-grid-entity-natural-key`). The footprint carries no edge to its account (`req-aws-core-account-dimension-3`): its account is the
  `account_id` field and the `aws_account` dimension.
- **One `HOSTS_*` containment edge per contained child type**
  (`tap_plugin/aws_core/regional.py`'s `REGIONAL_CHILDREN` table is the single place the shape is
  written down; `tests/test_regional_containment.py` checks every other source of truth — the
  `.edge.json` files, the manifest's `containment` blocks, `AwsAccountRegion`'s
  `OUTBOUND_EDGES`/`CONTAINMENT_EDGES` (written as literals — `validate_plugin`'s structure-level
  edge check reads them with an AST parser and refuses a computed expression), and the
  `[falsifiers]` table — against it). One edge type per child type, not one shared `HOSTS` edge:
  a completeness surface names the grid edge type its relation maps to, and candidate derivation
  fans out over every live edge of that type from the parent (`tap_grid.candidates._children`) —
  sharing one edge type across child types would let a complete VPC listing nominate an
  EC2 instance as a candidate whether or not the instance listing ever ran.
- **Four child types today: VPC, subnet, EC2 instance, security group** — the task's own
  priority order, and, together with existing `PARTITIONED_INTO_SUBNET` (VPC -> subnet), the
  ones tap-plugin-aws-core#44's falsifiers are built for. Route table, internet gateway, NAT
  gateway, network ACL, Elastic IP, VPC endpoint, EBS volume and RDS instance are all
  region-scoped and belong in this table, but are deliberately NOT added yet: each needs its own
  falsifier first, or `validate_plugin --level loads --strict`'s falsifier-coverage check reds
  the moment a `CONTAINMENT_EDGES` target has no `[falsifiers]` row — the exact trap
  `req-aws-core-reconcile-falsifiers` named for `VpcFalsifier`. `regional.py`'s `NOT_YET_WIRED`
  worklist names all eight, so the gap is tracked, not merely absent.
- **All four falsifiers were already on `main` before this PR merged (tap-plugin-aws-core#44),
  registered ahead of a containment path reaching them** (`falsifiers.py`'s own module docstring:
  "become live the moment a containment edge reaches them"). This PR is that containment edge:
  `VpcFalsifier` / `SubnetFalsifier` / `Ec2InstanceFalsifier` / `SecurityGroupFalsifier` all
  start producing real candidates from a real collector run the moment it lands, with no further
  change needed on the falsifier side. (During review this PR's base was #46 and #44 was a still-
  open sibling; #44 merged first, so by the time this PR itself merged the two were already
  reconciled — `tests/test_regional_containment.py::TestEveryRegionalChild::
  test_falsifier_registered` asserts every containment target has a live `[falsifiers]` row.)
- **Per-region completeness, never "observed empty" for a region the credential could not
  read** (`tap_grid/specs/spec-grid-reconcile.md`, `req-grid-reconcile-evidence`).
  `collectors/boto3_collector/regions.py::read_region_facts` calls `ec2:DescribeRegions
  (AllRegions=True)` once per run and classifies every region the run's scope names as
  `enabled` (`OptInStatus` `opt-in-not-required` / `opted-in`), `disabled`
  (`not-opted-in` — the account has not opted in to a commercial opt-in region, or, in
  practice, the shape a GovCloud credential sees for `us-gov-east-1` before it is enabled) or
  `unknown` (the call failed, or the region is absent from its answer). A `disabled` region's
  containment listings are never called at all — `collector.py`'s region gate skips them before
  any request — and every surface for that region is authored `scope_authorized: false` /
  `enumeration_complete: false` with a `region_disabled` reason
  (`tests/test_boto3_collector_regional_containment.py::TestDisabledRegion`, proving the call
  itself never happens, not merely that its result is discarded). An `unknown` region's *empty*
  listing is likewise never read as complete (`containment.py::surface_of`'s
  `empty_unverified` branch) — only a NON-empty listing, or a positively `enabled` region,
  licenses `enumeration_complete: true`. GovCloud is exactly the case this exists for: a fresh
  `aws-us-gov` credential commonly has one of `us-gov-west-1` / `us-gov-east-1` enabled and the
  other not, and the wrong read (silently treating the unauthorized region as "checked, found
  nothing") is precisely the false-retirement failure mode `req-grid-reconcile-falsifier`
  exists to rule out.
- **Partition-aware.** `regions.py::partition_of` derives `aws` / `aws-us-gov` (`us-gov-`) /
  `aws-cn` (`cn-`) from the region code prefix — GovCloud is `aws-us-gov`, matching AWS's own
  naming, never inferred from the operator's own region string some other way. Stamped on
  `AwsAccountRegion.partition`. A region scope spanning two partitions is warned about once
  (`MIXED_PARTITION_SCOPE`): a credential resolves in exactly one partition, so the regions of
  the other(s) can never be read by it.
- **Ownership, not mere presence — the AWS RAM case.** A `containment` manifest entry may name
  an `owner_path` (the item's own `OwnerId` field). `containment.py::owner_of` reads it; a
  resource whose owner differs from the observing account gets `BELONGS_TO_ACCOUNT` toward its
  REAL owner but NO `HOSTS_*` edge from the footprint — observed, not hosted, so an AWS RAM
  share later revoked can never read as this account's own resource having been deleted
  (`tests/test_boto3_collector_regional_containment.py::TestEnabledRegion::
  test_shared_vpc_is_not_hosted_by_this_account_footprint`).
- **A resource's persisted `name`** (`projection.py::_name_from_tag`): VPC/subnet/security-group
  entries declare `name_tag: "Name"`; a resource carrying that tag is named by it, matching every
  AWS console's own convention, with the natural key as the fallback (an entry declaring no
  `fields.name` at all — VPC, subnet, EC2 instance — gets it from the same fallback, so the
  persisted `name` column and the projection's own display name never disagree).
- **`iter_aws_op` now reports a continuation marker on a call it could not paginate itself**
  (`source.py::continuation_of` / the `truncated` parameter): a `containment` listing's
  completeness cannot say `enumeration_complete: true` if the response it read was only a
  partial page (`containment.py::surface_of`'s `truncated` branch). Only wired for
  `containment` entries; every existing entry is unaffected (`truncated=None`).
- **What this PR does NOT cover** (see `NOT_YET_WIRED`, above, and the priority order the task
  set): route table, internet gateway, NAT gateway, network ACL, Elastic IP, VPC endpoint, EBS
  volume, RDS instance (each needs its own falsifier, paired with its containment row, together);
  ELB/ALB and target group (VPC-scoped but reached only via `RESIDES_IN_VPC`, a reference, not a
  `HOSTS_*` target, so they are collected — where a manifest entry exists — but not yet
  region-footprint-contained); Lambda, DynamoDB, and every other already-collected type this PR
  does not touch, none of which had containment before and none of which loses anything by this
  PR's absence. `HOSTS_EC2_INSTANCE` does not reach a security-group MEMBERSHIP edge from the
  instance (dropped from the manifest entry rather than misusing `RESIDES_IN_VPC` for it — a
  correct instance -> security-group edge type is a small, separate follow-up).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-reconcile-containment-1 | Five Account-Owned Edge Types | Implemented | `OWNS_IAM_ROLE__aws_core`, `OWNS_IAM_USER__aws_core`, `OWNS_IAM_POLICY__aws_core`, `OWNS_OIDC_PROVIDER__aws_core`, `OWNS_BUCKET__aws_core` declared, each `aws_core__aws_account` → the owned type, on `AwsAccount.OUTBOUND_EDGES`/`CONTAINMENT_EDGES`. Four more follow the same shape (aws-core-tap#107): `OWNS_IAM_GROUP__aws_core`, `OWNS_IAM_INSTANCE_PROFILE__aws_core`, `OWNS_SAML_PROVIDER__aws_core`, `OWNS_SERVER_CERTIFICATE__aws_core`, each judged by a `Get` falsifier. A virtual MFA device has neither a containment edge nor a falsifier: IAM has no `Get` operation for it, and a falsifier would repeat the listing's own question. | |
| req-aws-core-reconcile-containment-2 | Collector Emits Containment + Records Completeness | Implemented | The five listings are driven through `ListingWalk`; the collector emits the account → item edge per item and records a completeness surface per listing after batch submission, `enumeration_complete` derived from the walk, never asserted. | |
| req-aws-core-reconcile-containment-3 | BELONGS_TO_ACCOUNT Unreversed | Implemented | `BELONGS_TO_ACCOUNT` stays a resource → account reference, written only for a different owner (`req-aws-core-account-dimension`); only the five new edges are containment. | |
| req-aws-core-reconcile-containment-4 | IAM Immutable Ids | Implemented | `IamRole.role_id`, `IamUser.user_id`, `IamPolicy.policy_id` are collected and stored, closing `aws-core-tap#41`'s flagged same-path-recreation gap. | |
| req-aws-core-reconcile-containment-5 | Trust Policy Summary | Implemented | `summarize_trust_policy` derives `trusted_account_ids` / `trusted_services` / `trusts_wildcard_principal` from a role's `AssumeRolePolicyDocument`, partition-aware; feeds `TRUSTS_ACCOUNT__aws_core`. | |
| req-aws-core-reconcile-containment-6 | Fifth Falsifier | Implemented | `IamOidcProviderFalsifier` registered in `[falsifiers]`; the other four this containment activates are `aws-core-tap#41`'s, not duplicated. | |
| req-aws-core-reconcile-containment-7 | GovCloud-Reachable | Implemented | The account/IAM listings use the engine's region-bound client rather than a hardcoded `us-east-1`; the CloudFront/ACM region-scope warning is conditioned on a commercial-partition region being in scope. | |
| req-aws-core-reconcile-containment-8 | Regional Types Remain Backlog | Proposed | The ~47 other `BELONGS_TO_ACCOUNT` source types (regional or RAM-shareable) are unaddressed except where `req-aws-core-regional-containment` (below) now covers four of them; `req-aws-collector-reconcile` still tracks the rest. | Narrowed by tap-plugin-aws-core#49. |
| req-aws-core-regional-containment-1 | Account-Region Footprint | Implemented | `aws_core__aws_account_region`, keyed on `(account_id, region_code)`, emitted for every region in the run's scope. | |
| req-aws-core-regional-containment-2 | One Containment Edge Per Child Type | Implemented | `REGIONAL_CHILDREN` declares `HOSTS_VPC` / `HOSTS_SUBNET` / `HOSTS_EC2_INSTANCE` / `HOSTS_SECURITY_GROUP`; `AwsAccountRegion.CONTAINMENT_EDGES` and every `.edge.json` file agree, checked by `test_regional_containment.py`. | |
| req-aws-core-regional-containment-3 | Per-Region Completeness, Not Observed-Empty | Implemented | A disabled or unknown-status region's listing is never called / never counted complete when empty; `region_disabled` / `empty_unverified` reasons are recorded. | |
| req-aws-core-regional-containment-4 | GovCloud Partition-Aware | Implemented | `partition_of` derives `aws-us-gov` from `us-gov-*`; a mixed-partition scope is warned once. | |
| req-aws-core-regional-containment-5 | RAM Share Observed, Not Hosted | Implemented | `owner_path` on a containment entry routes `BELONGS_TO_ACCOUNT` to the real owner and withholds the `HOSTS_*` edge when it differs from the observing account. | |
| req-aws-core-regional-containment-6 | All Four Falsifiers Live | Implemented | `VpcFalsifier` / `SubnetFalsifier` / `Ec2InstanceFalsifier` / `SecurityGroupFalsifier` (tap-plugin-aws-core#44, #46) are all registered in `[falsifiers]`; `validate_plugin --level loads --strict`'s falsifier-coverage check is green for every `REGIONAL_CHILDREN` target. | |
| req-aws-core-regional-containment-7 | Remaining Regional Types Named, Not Silently Skipped | Proposed | `NOT_YET_WIRED` names 8 region-scoped types with no containment yet, each blocked on pairing a new row with a new falsifier. | Backlog. `req-aws-core-network-plane-5` wires six of the eight; EBS volume and RDS instance remain. |

### Network Plane Collection
----
RID: `req-aws-core-network-plane`

Status: `Proposed`

Collect the network plane a landing zone deploys, so egress and segmentation questions are answered
from collected data. Today most of it is vocabulary only: route table, IGW, NAT, EIP, NACL, VPC endpoint, transit gateway and attachment are models with no manifest entry (`collectors/boto3_collector/aws_resource_manifest.json`; `regional.py:86-95`).

#### Status Details

Proposed by the landing-zone epic, step 3. What a Gruntwork landing zone deploys per account is
`vpc-app`: public, private-app and private-persistence subnets, a route table per tier, an IGW, NAT
gateways with EIPs, per-tier NACLs, gateway and interface endpoints, and flow logs. VPC peering to a
management VPC is optional. A transit gateway or network firewall appears only as an Enterprise
customisation ([VPC-APP](https://docs.gruntwork.io/reference/modules/terraform-aws-vpc/vpc-app/), [AF-NET](https://docs.gruntwork.io/2.0/docs/accountfactory/architecture/network-topology)). highbar's design adds a transit gateway
with four attachments (highbar `grift/design-staging.grift.json`, branch `feat/org-layout-v2`). `regional.py:86-95` (`NOT_YET_WIRED`) already names six of
these types as the next regional containment rows.

#### Rule for sub-resources: what AWS addresses individually is a node

A route, a NACL entry and a security-group rule each have an identity AWS itself uses to delete them:
`DeleteRoute(RouteTableId, DestinationCidrBlock|…)`, `DeleteNetworkAclEntry(NetworkAclId, RuleNumber, Egress)`,
`RevokeSecurityGroupIngress(SecurityGroupRuleIds)`. Each is therefore a node, keyed on that identity
and contained by its parent with a falsifier and a per-parent completeness surface
(`req-aws-core-contained-type-triple`). That gives them a retirement path. The edges they emit
(a route's target, a rule's referenced group) end when they retire, instead of staying stale while
both endpoints live (`req-aws-core-reference-derivation`, below).

The rule, stated in full, has three cases:

1. **A sub-structure is a node** when AWS gives it its own identity within its parent (a minted id
   such as `rtbassoc-…`, `aclassoc-…`, `eipassoc-…`, an `IpId` or a resolver-rule association id,
   or a key AWS defines within the parent, such as a route's destination or a NACL entry's
   direction and rule number), **and** it carries a reference edge or attributes of its own. So
   route-table associations, NACL associations, Elastic IP associations, resolver endpoint IP
   addresses, resolver-rule associations and Config delivery channels are nodes, alongside routes,
   NACL entries, SG rules and TGW routes. The edge each carries then ends when AWS deletes that
   identity, instead of staying last seen.
2. **A relationship AWS addresses only by naming the two resources it joins stays a reference
   edge.** Examples are a TGW route-table association or propagation
   (`DisassociateTransitGatewayRouteTable(TransitGatewayRouteTableId, TransitGatewayAttachmentId)`), a policy
   attachment (`DetachPolicy(PolicyId, TargetId)`), a VPC endpoint's subnets and security groups
   (`ModifyVpcEndpoint` by id lists), an ENI's security groups, and a detector's administrator.
   There is no identity to retire, only the pair, so these are listed **last seen** in
   `req-aws-core-reference-derivation` until core re-derivation exists.
3. **A sub-structure with no reference edge stays a typed field** on its parent, even when AWS
   can address it: enabled policy types, enabled service principals, Security Hub's enabled
   standards, Control Tower's governed regions, a permission set's managed policies. A typed field
   is replaced whole on every write of its parent, so it cannot go stale the way an edge can.

**Keys, normalized.** A route's key is `(route_table_id, destination_kind, destination)`, with
`destination_kind` ∈ `ipv4|ipv6|prefix_list` naming which of `DestinationCidrBlock`,
`DestinationIpv6CidrBlock` or `DestinationPrefixListId` is set. An IPv6 CIDR is stored in its
compressed lowercase form, so two spellings of one prefix are one key. A TGW route's key is
`(tgw_route_table_id, destination_kind, destination)` with `destination_kind` ∈
`ipv4|ipv6|prefix_list`. `DestinationCidrBlock` carries IPv4 and IPv6 alike, so its kind is the
parsed address family, never assumed, and an IPv6 CIDR is normalized to the same compressed
lowercase form before keying. The EC2 route key classifies the same way: each CIDR is parsed, and
a value in the wrong member for its family is still keyed by its parsed family. A NACL entry's key is `(network_acl_id, egress, rule_number)`. An SG rule's
key is its `SecurityGroupRuleId`. Each association node's key is its AWS-minted id.

#### Types, tags and retirement

"Lane" is the `req-aws-collector-tags` lane. Every EC2 `Describe*` below returns its tags inline as
`[{Key, Value}]` (read: botocore 1.43.104 `ec2` model), so the EC2 types use the `field` lane. That
costs no extra call and does not depend on the RGTA sweep, whose failure today writes a false empty
(`req-aws-collector-tags`, *Landing-Zone Amendments*).
"Contained by" is the containment parent and edge, so the type has a candidate. "Falsifier" is the
type's probe and what counts as gone. Edge names are working names, finalized through the
`add-edge` skill.

**Error codes are not verified.** The not-found codes in the falsifier columns come from AWS API knowledge (inferred). Each must be checked against the pinned botocore and the service's documented errors before a falsifier is written, as unified-systems-com/aws-core-tap#15 requires. A code that turns out to be shared with "you may not look" makes that type's falsifier `UNDETERMINED`, never `DROPPED`.

| Type | Model today | Enumerate (read: botocore) | Tags (lane, path, shape) | Contained by | Falsifier: gone when | Reference edges |
| --- | --- | --- | --- | --- | --- | --- |
| `aws_route_table` | exists, **no `tags`** | `ec2:DescribeRouteTables` | field, `Tags[]`, list_kv | footprint, `HOSTS_ROUTE_TABLE` | `InvalidRouteTableID.NotFound` | `RESIDES_IN_VPC` (exists) |
| `aws_route_table_association` **(new)** | — | inside `RouteTables[].Associations[]`, keyed `RouteTableAssociationId` | AWS cannot tag an association (the `RouteTableAssociation` shape has no tags) | route table, `DECLARES_RT_ASSOCIATION` | the table's describe no longer lists the id, **or `AssociationState.State` = `disassociated`** | `ROUTES_FOR_SUBNET` (→ subnet, when `SubnetId` is set; `GatewayId` and `Main` are typed fields) |
| `aws_route` **(new)** | — | inside `RouteTables[].Routes[]` | AWS cannot tag a route | route table, `DECLARES_ROUTE` | the route table's describe no longer lists that destination | `ROUTES_TRAFFIC` (exists; source becomes the route) → each modeled target in *Route targets* below; every target member is also kept as a typed field; `state` = `active\|blackhole\|filtered` |
| `aws_internet_gateway` | exists, **no `tags`** | `ec2:DescribeInternetGateways` | field, `Tags[]`, list_kv | footprint, `HOSTS_INTERNET_GATEWAY` | `InvalidInternetGatewayID.NotFound` | `ATTACHED_TO_VPC` (exists) |
| `aws_nat_gateway` | exists, **no `tags`** | `ec2:DescribeNatGateways` | field, `Tags[]`, list_kv | footprint, `HOSTS_NAT_GATEWAY` | not found, **or `State` = `deleted`** | `RESIDES_IN_SUBNET` (exists); `USES_ELASTIC_IP` (→ EIP) |
| `aws_elastic_ip` | exists, **no `tags`** | `ec2:DescribeAddresses` (unpaginated) | field, `Tags[]`, list_kv | footprint, `HOSTS_ELASTIC_IP` | `InvalidAllocationID.NotFound` | — |
| `aws_eip_association` **(new)** | — | `Addresses[]` carrying an `AssociationId`, keyed by it | AWS cannot tag an association (inferred: no tag field on the address's association members) | Elastic IP, `HOLDS_EIP_ASSOCIATION` | the EIP's describe no longer carries that `AssociationId` | `ASSOCIATED_WITH_INTERFACE` (→ ENI, from `NetworkInterfaceId`) |
| `aws_network_acl` | exists, **no `tags`** | `ec2:DescribeNetworkAcls` | field, `Tags[]`, list_kv | footprint, `HOSTS_NETWORK_ACL` | `InvalidNetworkAclID.NotFound` | `RESIDES_IN_VPC` (exists) |
| `aws_network_acl_association` **(new)** | — | inside `NetworkAcls[].Associations[]`, keyed `NetworkAclAssociationId` | AWS cannot tag an association (the shape has no tags) | NACL, `DECLARES_ACL_ASSOCIATION` | the NACL's describe no longer lists the id (`ReplaceNetworkAclAssociation` mints a new one) | `FILTERS_SUBNET` (→ subnet) |
| `aws_network_acl_entry` **(new)** | — | inside `NetworkAcls[].Entries[]` | AWS cannot tag an entry | NACL, `DECLARES_ACL_ENTRY` | the NACL no longer lists (egress, rule number) | — (CIDR, ports, action are typed fields) |
| `aws_security_group_rule` **(new)** | — | `ec2:DescribeSecurityGroupRules` | field, `Tags[]`, list_kv | security group, `DECLARES_SG_RULE` | `InvalidSecurityGroupRuleId.NotFound` | `REFERENCES_SECURITY_GROUP` (→ SG); prefix list id is a typed field |
| `aws_vpc_endpoint` | exists, has `tags` | `ec2:DescribeVpcEndpoints` | field, `Tags[]`, list_kv | footprint, `HOSTS_VPC_ENDPOINT` | not found, **or `State` = `Deleted`** | `RESIDES_IN_VPC`, `RESIDES_IN_SUBNET`, `CONSUMES_ENDPOINT_SERVICE` (exist); `USES_SECURITY_GROUP` |
| `aws_vpc_flow_log` **(new)** | — | `ec2:DescribeFlowLogs` | field, `Tags[]`, list_kv | footprint, `HOSTS_FLOW_LOG` | `InvalidFlowLogId.NotFound` | `MONITORS_TRAFFIC` (→ VPC / subnet / ENI / transit gateway / TGW attachment / NAT gateway, per every `FlowLogsResourceType` value); `WRITES_LOGS` (exists; → log group / S3 bucket, normalized by `LogDestinationType` per *Target keys*; the S3 prefix is the typed field `log_destination_prefix`) |
| `aws_network_interface` **(new)** | — | `ec2:DescribeNetworkInterfaces(IncludeManagedResources=true)` | field, **`TagSet[]`**, list_kv | footprint, `HOSTS_NETWORK_INTERFACE` (owner only) | `InvalidNetworkInterfaceID.NotFound` | `RESIDES_IN_SUBNET` (extend sources); `USES_SECURITY_GROUP` |
| `aws_transit_gateway` | exists, has `tags` | `ec2:DescribeTransitGateways` | field, `Tags[]`, list_kv | footprint, `HOSTS_TRANSIT_GATEWAY` (**owner only**, RAM) | not found, or `State` = `deleted` | — |
| `aws_transit_gateway_attachment` | exists, has `tags` | `ec2:DescribeTransitGatewayAttachments` | field, `Tags[]`, list_kv | transit gateway, `HOLDS_TGW_ATTACHMENT` (observed from the gateway owner) | not found, or `State` = `deleted` | `ATTACHED_TO_TRANSIT_GATEWAY`, `ATTACHES_VPC`, `PEERS_WITH_TRANSIT_GATEWAY` (exist); `ASSOCIATED_WITH_TGW_ROUTE_TABLE`, `PROPAGATES_TO_TGW_ROUTE_TABLE` |
| `aws_transit_gateway_route_table` **(new)** | — | `ec2:DescribeTransitGatewayRouteTables`, then `GetTransitGatewayRouteTablePropagations` per table (for `PROPAGATES_TO_TGW_ROUTE_TABLE`) | field, `Tags[]`, list_kv | transit gateway, `HOLDS_TGW_ROUTE_TABLE` | not found, or `deleted` | — |
| `aws_transit_gateway_route` **(new)** | — | `ec2:SearchTransitGatewayRoutes` per table | AWS cannot tag a route | TGW route table, `DECLARES_TGW_ROUTE` | the search no longer returns that destination | `ROUTES_TRAFFIC` → each `TransitGatewayAttachments[].TransitGatewayAttachmentId`; `ResourceId`, `ResourceType`, `Type`, `State` and `TransitGatewayRouteTableAnnouncementId` are typed fields; a blackhole route has no attachment and no edge |
| `aws_vpc_peering_connection` **(new)** | — | `ec2:DescribeVpcPeeringConnections` | field, `Tags[]`, list_kv | footprint of the **requester** owner, `HOSTS_VPC_PEERING_CONNECTION` | not found, or `Status.Code` ∈ `deleted\|rejected\|expired\|failed` | `CONNECTS_VPC` (→ requester and accepter VPC, `side` property) |
| `aws_route53_resolver_endpoint` **(new)** | — | `route53resolver:ListResolverEndpoints` | service, `ListTagsForResource(ResourceArn)`, `Tags`, list_kv | footprint, `HOSTS_RESOLVER_ENDPOINT` | `ResourceNotFoundException` | `USES_SECURITY_GROUP` |
| `aws_route53_resolver_endpoint_ip` **(new)** | — | `ListResolverEndpointIpAddresses(ResolverEndpointId)`, keyed `(resolver_endpoint_id, IpId)` | AWS cannot tag an endpoint IP (`IpAddressResponse` has no ARN) | resolver endpoint, `DECLARES_ENDPOINT_IP` | the listing no longer names the `IpId`, **or `Status` ∈ `DETACHING\|DELETING\|FAILED_RESOURCE_GONE`** | `RESIDES_IN_SUBNET` (extend sources; → subnet) |
| `aws_route53_resolver_rule` **(new)** | — | `route53resolver:ListResolverRules` | service, as above | footprint of the **owner**, `HOSTS_RESOLVER_RULE` (RAM-shareable) | `ResourceNotFoundException` | `FORWARDS_THROUGH_ENDPOINT` (→ outbound endpoint) |
| `aws_route53_resolver_rule_association` **(new)** | — | `route53resolver:ListResolverRuleAssociations`, keyed by the association `Id` | AWS cannot tag an association (the shape has no ARN) | footprint of the VPC owner (the account whose listing returns it), `HOSTS_RESOLVER_RULE_ASSOCIATION` | `GetResolverRuleAssociation` → `ResourceNotFoundException`, **or `Status` = `DELETING`** | `ASSOCIATES_RESOLVER_RULE` (→ rule), `FORWARDS_VPC_DNS` (→ VPC) |

**Route targets.** Every member of botocore 1.43.103's EC2 `Route` shape is classified below, and
a test fails when the pinned shape gains a member this table does not name. Every target member,
modeled or not, is kept verbatim on the route node in a typed `targets` map
(`{member: value}` for each target member present). So a target with no node type is preserved,
not dropped, and gains an edge when its type is modeled.

| `Route` member | Role | Edge |
| --- | --- | --- |
| `DestinationCidrBlock`, `DestinationIpv6CidrBlock`, `DestinationPrefixListId` | destination (the key) | — |
| `GatewayId` = `local` | the VPC's local route | none; `targets.GatewayId = "local"` |
| `GatewayId` = `igw-…` | internet gateway | `ROUTES_TRAFFIC` → `aws_internet_gateway` |
| `GatewayId` = `vpce-…` | gateway VPC endpoint (S3, DynamoDB) or Gateway Load Balancer endpoint | `ROUTES_TRAFFIC` → `aws_vpc_endpoint`. The pinned `Route` shape has no `VpcEndpointId` member, so endpoint targets arrive here (inferred from the id prefix) |
| `GatewayId` = `vgw-…` | virtual private gateway | none (not modeled); typed field |
| `NatGatewayId` | NAT gateway | `ROUTES_TRAFFIC` → `aws_nat_gateway` |
| `TransitGatewayId` | transit gateway | `ROUTES_TRAFFIC` → `aws_transit_gateway` |
| `VpcPeeringConnectionId` | peering connection | `ROUTES_TRAFFIC` → `aws_vpc_peering_connection` |
| `NetworkInterfaceId` | network interface | `ROUTES_TRAFFIC` → `aws_network_interface` |
| `InstanceId` (with `InstanceOwnerId`) | NAT instance or appliance | `ROUTES_TRAFFIC` → `aws_ec2_instance`; AWS also fills `NetworkInterfaceId`, which gets its own edge |
| `EgressOnlyInternetGatewayId` | egress-only internet gateway | none (not modeled); typed field |
| `LocalGatewayId`, `CarrierGatewayId`, `CoreNetworkArn`, `OdbNetworkArn` | Outposts, Wavelength, Cloud WAN, ODB network | none (not modeled); typed fields |
| `IpAddress` | next hop from VPC Route Server | none; typed field |
| `Origin`, `State` | how the route was created; `active\|blackhole\|filtered` | — (typed fields) |

A TGW route's targets are `TransitGatewayAttachments[]` (`ResourceId`, `TransitGatewayAttachmentId`,
`ResourceType`). Each attachment id gets a `ROUTES_TRAFFIC` edge to the attachment node, and the
resource fields are kept as typed fields.

The state values were read from botocore 1.43.104's enums: `NatGatewayState` includes `deleted`,
the EC2 `State` enum includes `Deleted`, `TransitGatewayState` and `TransitGatewayAttachmentState`
include `deleted`, and `VpcPeeringConnectionStateReasonCode` includes `deleted`, `rejected` and
`expired`. AWS keeps returning a deleted NAT gateway, endpoint, peering or attachment for a while
after deletion (inferred from those enums; the retention period is not verified). These are the
soft-delete hazards unified-systems-com/aws-core-tap#15 names: a falsifier that counted "the describe answered"
as present would never retire them. The collector filters these states out of the listing, with a
recorded count, so that it does not re-observe a dead object as live.

**Ownership, not presence.** A RAM-shared transit gateway, subnet or resolver rule, or the accepter
side of a peering connection, is observed from an account that does not own it. Each such entry
declares an `owner_path` (`req-aws-core-regional-containment-5`). `BELONGS_TO_ACCOUNT` goes to the
real owner, and no `HOSTS_*` edge is emitted from a non-owner's footprint.

**Tags field rollout.** Route table, IGW, NAT gateway, EIP and NACL have no `tags` field today (read:
`grep -c tags` is 0 in each model file). Each gains it, by an additive migration
(`req-aws-core-fields-4`). New types are born with it (`req-aws-collector-tags-13`). A type AWS
cannot tag (route, NACL entry, TGW route, route-table, NACL and EIP associations, resolver endpoint IP, resolver-rule association) declares `{"source": "none", ...}` (`req-aws-collector-tags-12`).

**Sensitivity.** Security-group rule and NACL descriptions are `free_text`. Resolver endpoint IPs and
flow-log destinations are `reviewer_judgement` reviews (`req-aws-collector-manifest-6`). No entry
persists `configuration` until it has been reviewed (`req-aws-collector-manifest-7`).

**GovCloud.** Every EC2 operation above is in `aws-us-gov` (read: botocore 1.43.104 endpoint data). Route 53 Resolver's availability in GovCloud is **not verified**. An
`EndpointConnectionError` there is reported by the existing partition hint (`collector.py:571-575`)
and is never read as an empty listing.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-network-plane-1 | Collected | Proposed | Each type in the table has a manifest entry (or, for sub-resources, is emitted from its parent's entry) and appears on the grid from a collection run against a fake source. | |
| req-aws-core-network-plane-2 | Tags On Every Type | Proposed | Route table, IGW, NAT gateway, EIP and NACL gain the `tags` field by additive migration; every type in the table carries it and declares its lane per the table. | `req-aws-collector-tags-13`. |
| req-aws-core-network-plane-3 | Field Lane For EC2 | Proposed | EC2 types take tags from the enumerate item (`field` lane, `Tags[]`, ENI `TagSet[]`), never from the RGTA sweep. | Keeps these types off the RGTA sweep and its false-empty write. |
| req-aws-core-network-plane-4 | Addressable Sub-Resources Are Nodes | Proposed | Routes, NACL entries, security-group rules, TGW routes, route-table associations, NACL associations, Elastic IP associations, resolver endpoint IPs and resolver-rule associations are nodes keyed on AWS's own identity (normalized as *Keys, normalized* states), contained by their parent, each with a registered falsifier; relationships AWS addresses only by their two ends stay reference edges, and sub-structures with no edge stay typed fields, per the three-case rule. | `req-aws-core-reference-derivation`, for these edges. |
| req-aws-core-network-plane-5 | Every Type Has A Retirement Path | Proposed | Every type in the table is a containment target with a `[falsifiers]` row; `validate_plugin --level loads --strict` is green; `NOT_YET_WIRED` no longer names route table, IGW, NAT gateway, NACL, EIP or VPC endpoint. Each containment pair also records the completeness surface `req-aws-core-contained-type-triple` lists for it. | EBS and RDS stay on the worklist (not network plane). |
| req-aws-core-network-plane-6 | Soft-Deleted Is Absent | Proposed | A NAT gateway, VPC endpoint, transit gateway, attachment, peering connection, route-table association, resolver endpoint IP or resolver-rule association in a deleted, disassociated, detaching, rejected, expired or failed state is not projected as live, and its falsifier treats that state as not found. | unified-systems-com/aws-core-tap#15 hazards. |
| req-aws-core-network-plane-7 | Owner, Not Observer | Proposed | RAM-shared and cross-account types route `BELONGS_TO_ACCOUNT` to the owner and emit `HOSTS_*` only from the owner's footprint. | `req-aws-core-regional-containment-5`. |
| req-aws-core-network-plane-8 | Edge Names Through The Skill | Proposed | Every new edge type is named and declared through the `add-edge` skill; the working names here are not canon. | |

### Account Owns Its Region Footprints
----
RID: `req-aws-core-account-footprint`

Status: `Proposed`

Close the break in the containment chain at account → footprint. Today
`aws_account_region` has no containing parent and no falsifier. Its link to the account is the
`account_id` field and the `aws_account` dimension, not an edge (`req-aws-core-account-dimension-3`). So
organization → account → {VPC, subnet, instance, SG} is not a chain, and a footprint, once written,
is never retired.

#### Implementation

- **Sequencing (binding).** This requirement ships only after `req-aws-core-organization-membership`
  (unified-systems-com/aws-core-tap#68). Before the membership exists, `AccountFalsifier` can retire
  an account, and this edge would extend that cascade to every footprint and its regional network
  plane. Epic unified-systems-com/aws-core-tap#62 records the order.
- `OWNS_REGION_FOOTPRINT` (account → footprint), containment, in `AwsAccount.CONTAINMENT_EDGES`
  beside the five `OWNS_*` edges. The listing behind it is the run's own region scope for that
  account, which the collector already iterates (`collector.py:401-410`). Its completeness surface
  is authored per account.
- **`FootprintFalsifier` never drops.** What would make a footprint "gone" is a region the account
  disabled, or a region the operator stopped scoping. Neither means the resources in it no longer
  exist: opting out of a region does not delete them. So the falsifier answers
  `PRESENT_AT_PROBE` when `DescribeRegions` reports the region enabled for the account, and
  `UNDETERMINED` otherwise. It never answers `DROPPED_FROM_OBSERVATION`. It exists so that the
  `falsifier-coverage` check passes honestly, which is the same "may find, never drop" posture as
  `_Ec2Falsifier`'s fallback sweep (`falsifiers.py` module docstring).
- **Consequence, stated:** a deliberate `delete_node(cascade="contained")` of an account now reaches
  its footprints and, through `HOSTS_*`, everything each footprint contains and everything below
  that (`req-aws-core-contained-type-triple`): the regional network plane with its routes,
  associations, rules, TGW children and resolver children, plus the landing-zone types hosted
  there (landing zone and its controls and baselines, the Identity Center instance and its
  children, the security services). The closure is bounded by
  `TAP_CASCADE_MAX_CLOSURE`. A closure over the cap refuses rather than half-applying.
  `req-aws-core-organization-membership` ensures no automatic path retires an account.
- **The cascade-cap reasoning still holds.**
  `req-aws-core-regional-containment` (Implemented) chose the footprint over `AwsAccount` as the
  parent of regional resources because "one account-wide fan-out would exceed the cascade cap and
  conflate independently-succeeding or -failing regional listings". Both halves of that reason are
  about the parent that **derives candidates** for regional resources, and that parent is still the
  footprint: each region's listing stays its own surface, so a failed region withdraws only its own
  candidates. This requirement adds one level above it, and the listing behind
  `OWNS_REGION_FOOTPRINT` is the run's region scope, a handful of rows. What changes is the reach of
  a cascade that starts at the account. No automatic path starts one: `FootprintFalsifier` never
  drops a footprint, and after `req-aws-core-organization-membership` no falsifier retires an
  account. The only such cascade is a deliberate operator delete, where a closure over
  `TAP_CASCADE_MAX_CLOSURE` is refused whole, never half-applied. That is the outcome the cap exists
  to produce: the operator retires footprints first, or raises the cap knowingly.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-account-footprint-1 | Account Contains Footprints | Proposed | `AwsAccount.CONTAINMENT_EDGES` includes `OWNS_REGION_FOOTPRINT`; every footprint the collector writes has that edge from its account. | |
| req-aws-core-account-footprint-2 | Never-Drop Falsifier | Proposed | `FootprintFalsifier` is registered, returns `PRESENT_AT_PROBE` or `UNDETERMINED`, and has a test proving it never returns `DROPPED_FROM_OBSERVATION`. | |
| req-aws-core-account-footprint-3 | Cascade Reach Tested | Proposed | A contained cascade from an account retires its footprints and their `HOSTS_*` children, and refuses past `TAP_CASCADE_MAX_CLOSURE`. | |

### Every Contained Type Has Its Three Parts
----
RID: `req-aws-core-contained-type-triple`

Status: `Proposed`

Core retires nothing unless three parts agree on the same (parent, edge type). Containment must be
declared in the parent's `CONTAINMENT_EDGES`. A completeness surface must name that edge type for
that parent. And the child type needs a registered falsifier. Candidate derivation is
`children(P, R) − observed(this run) − outside_scope`, read per parent from a surface whose
`edge_type` is `R` (`req-grid-reconcile-candidates`; `tap_grid.candidates`). A containment edge
with no surface never nominates anything, and a surface with no falsifier stops at dispatch. This
requirement lists every (parent, edge type) the landing-zone epic adds, across
`spec-aws-core-v0.md`, `spec-aws-core-landing-zone.md` and `spec-aws-core-collector-v0.md`. Each
row gives the listing that backs its surface and when that surface is complete.

#### Implementation

**Rules every row follows.**

- **One surface per observed parent.** It is recorded for every parent the run observed, and never
  omitted. A parent observed with no children records a **complete, empty** surface, for example
  a security group with zero rules, a transit gateway with no attachments, or an instance with no
  groups. That is what lets the last child's removal nominate it.
- **Incomplete, with the reason, when the listing did not finish.** That covers a failed call, a
  partial page, a filtered listing without a passing positive control (`req-grid-reconcile-evidence`),
  an unknown or disabled region (`req-aws-core-regional-containment-3`), and an unparseable
  document. A parent the run did not observe records no surface. Core's per-parent prerequisite
  already refuses to derive under it.
- **A child listing read once per region covers every parent it groups.** Security-group rules,
  TGW attachments and TGW route tables come from one regional listing, grouped by the parent's id.
  Each observed parent's surface is complete only if that regional listing read to its end.
- **Nested listings aggregate.** When one (parent, edge type) is filled by several listings, it
  gets one surface, complete only when every listing finished
  (`req-aws-core-organizations-completeness-13`, `-14`; `req-aws-landing-zone-identity-center-5`).
- **Owner only.** For a RAM-shareable parent (transit gateway), only the owner's run records the
  surface, matching where `HOSTS_*` is emitted (`req-aws-core-network-plane-7`).

**Listings read their full set.** Some listings return less than everything by default, and a
default-narrowed answer read as complete would nominate whatever it left out. Each listing below
is called with the flag that widens it. Each flag has a test, so that a child or hidden item
appears in the fake-source run (`-6`). The flags were read from botocore 1.43.103's input shapes:
every listing the PR names was scanned for `include*`, `*Children`, `All*`, `type` and status
filters.

| Listing | Default (read: botocore) | Called with |
| --- | --- | --- |
| `controltower:ListEnabledBaselines` | `includeChildren` defaults to false (documented) | `includeChildren: true`; child baselines carry `parentIdentifier`, kept as a typed field |
| `controltower:ListEnabledControls` | `includeChildren` default not documented | `includeChildren: true`, never left to the default |
| `ec2:DescribeNetworkInterfaces` | omits interfaces AWS services manage when managed-resource visibility is hidden | `IncludeManagedResources: true` |
| `config:DescribeConfigurationRecorders` | with no name, returns only the customer-managed recorder | not used to enumerate: `config:ListConfigurationRecorders` (paginated, unfiltered) lists customer-managed and service-linked recorders, then `DescribeConfigurationRecorders(Arn=…)` per recorder |
| `accessanalyzer:ListAnalyzers` | `type` optional; behavior when absent not documented | one call per value of the pinned `Type` enum (six), one aggregate surface complete only when all six finish |
| `sso-admin:ListPermissionSetsProvisionedToAccount` | `ProvisioningStatus` is a filter | never set |
| `ec2:DescribeRegions` | omits opt-in regions not enabled | `AllRegions: true` (already, `regions.py`) |

**The pairs.** "Regional" means the existing footprint mechanism (`containment.py::surface_of`,
per region, `req-aws-core-regional-containment`). A custom reader's footprint type follows the same
per-region rules.

| Parent | Edge type | Child | Surface backed by | Complete when | Falsifier |
| --- | --- | --- | --- | --- | --- |
| organization | `HOLDS_MEMBERSHIP` | membership | `ListAccounts` | read to its end | `MembershipFalsifier` |
| organization | `HOLDS_DELEGATION` | delegation | `ListDelegatedAdministrators` + every `ListDelegatedServicesForAccount` | all read to their end | delegation falsifier (`-organizations-completeness-4`) |
| organization | `HOLDS_SERVICE_CONTROL_POLICY` | customer-managed SCP | `ListPolicies(Filter=SERVICE_CONTROL_POLICY)` | read to its end | `DescribePolicy` |
| organization | `HOLDS_ORGANIZATIONS_POLICY` | customer-managed other policy | every per-type `ListPolicies` | `enabled_policy_types` read and all listings finished | `DescribePolicy` |
| SCP, RCP | `DECLARES_STATEMENT` | statement | the policy's `DescribePolicy` document | call succeeded and the document parsed | `PolicyStatementFalsifier` |
| tag policy | `DECLARES_TAG_RULE` | tag-policy rule | the policy's `DescribePolicy` document | call succeeded and the document parsed; a policy with no keys is complete-empty | `TagPolicyRuleFalsifier` (`DescribePolicy`) |
| account | `OWNS_REGION_FOOTPRINT` | footprint | the run's region scope for the account | `DescribeRegions` answered | `FootprintFalsifier` (never drops) |
| footprint | `HOSTS_ROUTE_TABLE`, `HOSTS_INTERNET_GATEWAY`, `HOSTS_NAT_GATEWAY`, `HOSTS_ELASTIC_IP`, `HOSTS_NETWORK_ACL`, `HOSTS_VPC_ENDPOINT`, `HOSTS_FLOW_LOG`, `HOSTS_NETWORK_INTERFACE`, `HOSTS_TRANSIT_GATEWAY`, `HOSTS_VPC_PEERING_CONNECTION`, `HOSTS_RESOLVER_ENDPOINT`, `HOSTS_RESOLVER_RULE` | the network-plane type | that type's regional `Describe*` / `List*` | regional rules | per `req-aws-core-network-plane`'s table |
| route table | `DECLARES_RT_ASSOCIATION` | route-table association | the table's own `Associations[]` in `DescribeRouteTables` | the regional `DescribeRouteTables` read to its end | association falsifier |
| network ACL | `DECLARES_ACL_ASSOCIATION` | NACL association | the ACL's own `Associations[]` in `DescribeNetworkAcls` | the regional `DescribeNetworkAcls` read to its end | association falsifier |
| Elastic IP | `HOLDS_EIP_ASSOCIATION` | EIP association | the address's own `AssociationId` in `DescribeAddresses` | `DescribeAddresses` answered (unpaginated); an unassociated address is complete-empty | association falsifier |
| resolver endpoint | `DECLARES_ENDPOINT_IP` | endpoint IP | `ListResolverEndpointIpAddresses(ResolverEndpointId)` | read to its end | endpoint-IP falsifier |
| footprint (VPC owner) | `HOSTS_RESOLVER_RULE_ASSOCIATION` | resolver-rule association | regional `ListResolverRuleAssociations` | regional rules | `GetResolverRuleAssociation` |
| route table | `DECLARES_ROUTE` | route | the table's own `Routes[]` in `DescribeRouteTables` | the regional `DescribeRouteTables` read to its end | route falsifier |
| network ACL | `DECLARES_ACL_ENTRY` | NACL entry | the ACL's own `Entries[]` in `DescribeNetworkAcls` | the regional `DescribeNetworkAcls` read to its end | NACL-entry falsifier |
| security group | `DECLARES_SG_RULE` | SG rule | regional `DescribeSecurityGroupRules`, grouped by `GroupId` | the regional listing read to its end; a group with no rules is complete-empty | `InvalidSecurityGroupRuleId.NotFound` |
| transit gateway | `HOLDS_TGW_ATTACHMENT` | attachment | regional `DescribeTransitGatewayAttachments`, grouped by `TransitGatewayId` (owner's run) | the regional listing read to its end | attachment falsifier |
| transit gateway | `HOLDS_TGW_ROUTE_TABLE` | TGW route table | regional `DescribeTransitGatewayRouteTables`, grouped by `TransitGatewayId` (owner's run) | the regional listing read to its end | TGW route-table falsifier |
| TGW route table | `DECLARES_TGW_ROUTE` | TGW route | `SearchTransitGatewayRoutes(TransitGatewayRouteTableId, Filters=[type ∈ static, propagated])` | read to its end, `AdditionalRoutesAvailable` false, and the filter's positive control passed (the call requires `Filters`; read: botocore) | TGW-route falsifier |
| footprint (management account) | `HOSTS_LANDING_ZONE` | landing zone | `ListLandingZones` in that region; only a landing zone whose ARN names this region is this footprint's child | regional rules | `ResourceNotFoundException` |
| landing zone | `HOLDS_ENABLED_CONTROL` | enabled control | `ListEnabledControls` with no `targetIdentifier` or filter and `includeChildren: true` (the input has no required members: read, botocore 1.43.103 `controltower` model) | read to its end | `GetEnabledControl` |
| landing zone | `HOLDS_ENABLED_BASELINE` | enabled baseline | `ListEnabledBaselines` with no filter and `includeChildren: true` (it defaults to false) | read to its end | `GetEnabledBaseline` |
| footprint | `HOSTS_IDENTITY_CENTER_INSTANCE` | instance | `sso-admin:ListInstances` in that region; only instances whose `PrimaryRegion` is this region are this footprint's children | regional rules | absent from `ListInstances` |
| instance | `HOLDS_PERMISSION_SET` | permission set | `ListPermissionSets(InstanceArn)` | read to its end | `DescribePermissionSet` |
| instance | `HOLDS_IDENTITY_GROUP` | group | `identitystore:ListGroups(IdentityStoreId)` with no `Filters` | read to its end | `DescribeGroup` |
| instance | `HOLDS_ACCOUNT_ASSIGNMENT` | assignment | `ListAccounts` + every `ListPermissionSetsProvisionedToAccount` + every `ListAccountAssignments` | all read to their end | assignment falsifier |
| footprint | `HOSTS_CONFIG_RECORDER`, `HOSTS_CONFIG_AGGREGATOR`, `HOSTS_GUARDDUTY_DETECTOR`, `HOSTS_ACCESS_ANALYZER` | the security-service type | `ListConfigurationRecorders` (paginated, unfiltered), `DescribeConfigurationAggregators`, `ListDetectors`, `ListAnalyzers` once per `Type` value (aggregated) | regional rules; the analyzer surface is complete only when all six per-type listings finish | per `req-aws-landing-zone-security-services`' table |
| footprint | `HOSTS_CONFIG_DELIVERY_CHANNEL` | delivery channel | `DescribeDeliveryChannels` (unpaginated) | regional rules | absent from `DescribeDeliveryChannels` |
| footprint | `HOSTS_SECURITYHUB_HUB` | hub | `DescribeHub` | a hub returned, or complete-empty only on the verified "not subscribed" error code; any other error is incomplete. botocore 1.43.107 documents `InvalidAccessException` as a permission refusal, so no such code is verified and that answer is incomplete (aws-core-tap#66) | per that table |
| footprint | `HOSTS_CONFIG_RULE`, `HOSTS_CONFORMANCE_PACK` | Config rule, conformance pack | `DescribeConfigRules` (no names or filters), `DescribeConformancePacks` (no names) | regional rules | absent from `DescribeConfigRules`; `NoSuchConformancePackException` |
| hub | `HOLDS_STANDARDS_SUBSCRIPTION` | enabled standard | `GetEnabledStandards` (unfiltered) | read to its end | absent from `GetEnabledStandards` |
| detector, hub, analyzer | `HOLDS_GUARDDUTY_FINDING`, `HOLDS_SECURITYHUB_FINDING`, `HOLDS_ACCESS_ANALYZER_FINDING` | finding | the filtered, capped findings read of `req-aws-landing-zone-findings` | **never**: filtered with no positive control, and capped (aws-core-tap#76) | per that requirement's table |

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-contained-type-triple-1 | Every Pair Has All Three | Proposed | Every (parent type, edge type) in an aws_core model's `CONTAINMENT_EDGES` has a child type with a `[falsifiers]` row and a collector path that records a surface naming that edge type. A test collects from the full fake source and fails if any live parent node observed in the run lacks a surface for any containment edge type its model declares. | The table above is the epic's list; the test is the guard against the next one. |
| req-aws-core-contained-type-triple-2 | Empty Parent Is Complete-Empty | Proposed | A parent observed with no children records a complete surface with zero items; a test removes a security group's last rule and asserts the rule becomes a candidate. | |
| req-aws-core-contained-type-triple-3 | Unfinished Listing Is Incomplete | Proposed | A failed, partial, unverified-empty or uncontrolled-filter listing records the surface `enumeration_complete: false` with the reason, for every parent it would have covered, and never omits it. | `req-grid-reconcile-evidence`. |
| req-aws-core-contained-type-triple-4 | Regional Child Listings Cover Each Parent | Proposed | For children read by one regional listing grouped by parent (SG rules, TGW attachments, TGW route tables), each observed parent's surface is complete only when that regional listing read to its end. | |
| req-aws-core-contained-type-triple-5 | TGW Route Search Is Controlled | Proposed | The `DECLARES_TGW_ROUTE` surface is complete only when `SearchTransitGatewayRoutes` reached its paginator's stop condition (no `NextToken` and `AdditionalRoutesAvailable` false on the last page), was called at the maximum `MaxResults`, and its required filter's positive control passed. `AdditionalRoutesAvailable: true` with no token leaves the surface incomplete, never partially complete. If the search is split by narrower filters to get under the cap, every filtered search must reach its stop condition and the union must be controlled. | `SearchTransitGatewayRoutes` requires `Filters`, and has `NextToken` in input and output with a paginator whose `more_results` is `AdditionalRoutesAvailable` (read: botocore 1.43.103). `req-aws-collector-pagination`. |
| req-aws-core-contained-type-triple-6 | Listings Read Their Full Set | Proposed | Every listing in *Listings read their full set* is called with the stated widening flag (or replacement call), never its narrowed default. Tests: a child enabled baseline and a control enabled on a nested OU and on an account appear; an AWS-managed network interface appears; a service-linked Config recorder appears; an analyzer of each `Type` appears; a provisioned permission set of either provisioning status is listed. | Read: botocore 1.43.103 input shapes. A default-narrowed listing read as complete would nominate what it omitted. |

### Reference Edges Declare What They Derive From
----
RID: `req-aws-core-reference-derivation`

Status: `Proposed`

No core verb ends a reference edge while both of its endpoints are live. Edge re-derivation,
`req-grid-reconcile-falsifier-5`, is Proposed and unbuilt. So `ATTACHES_POLICY` after a
detach, `TRUSTS_ACCOUNT` after a trust edit, `NESTED_UNDER_PARENT` after `MoveAccount`, and
`ATTACHED_TO_TARGET` after an SCP detach all persist as stale positive security facts. aws_core
cannot fix that alone. What it can do is (1) avoid it where AWS gives an identity
(`req-aws-core-network-plane-4`), and (2) declare, for every reference edge, which source node's
payload it is derived from, so that re-derivation can apply once core builds it.

#### Last-seen reference edges

Below is every reference edge this epic adds or newly collects, plus the four named above. "Last
seen" means AWS can change the edge's payload while both endpoints stay live. The edge then
persists after the change until core re-derivation exists. "Ends with its source" means the target
is part of the source node's key, or AWS offers no operation that changes it. Then a change retires
the source node, and core's endpoint rule ends the edge. The changing operations were read from
botocore 1.43.103's operation list (the local copy; the spec's pin is 1.43.104). Paths are relative
to the named call's response. `PAIRED_WITH_ACCOUNT` (declared, not collected; `-3` below) and
`TRUSTS_IDENTITY_SOURCE` (target open, not emitted by the collector) are not derived from a payload,
so they are not listed.

| Edge | Source → target | Derived from (call, payload path) | Lifetime | Changed by |
| --- | --- | --- | --- | --- |
| `ATTACHES_POLICY` | role / user → policy | role and user manifest entries, `value_path` `_attached_policy_arns` (`aws_resource_manifest.json:225-231,752-758`) | **last seen** | `DetachRolePolicy`, `DetachUserPolicy` |
| `TRUSTS_ACCOUNT` | role → account | role manifest entry, `value_path` `_trusted_account_ids` (`aws_resource_manifest.json:218-223`), derived from the trust policy | **last seen** | `UpdateAssumeRolePolicy` |
| `NESTED_UNDER_PARENT` | account → root / OU | `ListAccountsForParent(ParentId)` → `Accounts[].Id` under that parent (`organizations.py:636-661`) | **last seen** | `MoveAccount` |
| `NESTED_UNDER_PARENT` | OU → parent | `ListOrganizationalUnitsForParent(ParentId)` → `OrganizationalUnits[].Id` (`organizations.py:506-521`) | ends with its source (Organizations has no operation that moves an OU) | — |
| `ATTACHED_TO_TARGET` | SCP / organizations policy → root / OU / account | `ListTargetsForPolicy(PolicyId)` → `Targets[].TargetId`, `Targets[].Type` (`organizations.py:696-705`) | **last seen** | `DetachPolicy` |
| `ENROLLS_ACCOUNT` | membership → account | `ListAccounts` → `Accounts[].Id` | ends with its source (`account_id` is in the membership key) | — |
| `DELEGATES_TO_ACCOUNT` | delegation → account | `ListDelegatedAdministrators` → `DelegatedAdministrators[].Id` | ends with its source (in the key) | — |
| `ROUTES_FOR_SUBNET` | route-table association → subnet | `DescribeRouteTables` → `RouteTables[].Associations[].SubnetId` | ends with its source (`ReplaceRouteTableAssociation` mints a new association id) | — |
| `ROUTES_TRAFFIC` | route → IGW / VPC endpoint / NAT / TGW / peering / ENI / EC2 instance | `DescribeRouteTables` → `RouteTables[].Routes[].GatewayId` (`igw-…`, `vpce-…`) `\| NatGatewayId \| TransitGatewayId \| VpcPeeringConnectionId \| NetworkInterfaceId \| InstanceId` (*Route targets*) | **last seen** (the route keeps its destination key) | `ReplaceRoute` |
| `ROUTES_TRAFFIC` | TGW route → attachment | `SearchTransitGatewayRoutes` → `Routes[].TransitGatewayAttachments[].TransitGatewayAttachmentId` | **last seen** | `ReplaceTransitGatewayRoute` |
| `RESIDES_IN_VPC` | route table / NACL / endpoint → VPC | `RouteTables[].VpcId`, `NetworkAcls[].VpcId`, `VpcEndpoints[].VpcId` | ends with its source (no operation moves them) | — |
| `ATTACHED_TO_VPC` | IGW → VPC | `DescribeInternetGateways` → `InternetGateways[].Attachments[].VpcId` | **last seen** | `DetachInternetGateway`, `AttachInternetGateway` |
| `RESIDES_IN_SUBNET` | NAT gateway → subnet | `DescribeNatGateways` → `NatGateways[].SubnetId` | ends with its source | — |
| `RESIDES_IN_SUBNET` | VPC endpoint → subnet | `DescribeVpcEndpoints` → `VpcEndpoints[].SubnetIds[]` | **last seen** | `ModifyVpcEndpoint` (`RemoveSubnetIds`) |
| `RESIDES_IN_SUBNET` | ENI → subnet | `DescribeNetworkInterfaces` → `NetworkInterfaces[].SubnetId` | ends with its source | — |
| `RESIDES_IN_SUBNET` | resolver endpoint IP → subnet | `ListResolverEndpointIpAddresses` → `IpAddresses[].SubnetId` | ends with its source (`UpdateResolverEndpoint`'s `UpdateIpAddresses` takes only `IpId` and `Ipv6`) | — |
| `USES_ELASTIC_IP` | NAT gateway → EIP | `DescribeNatGateways` → `NatGateways[].NatGatewayAddresses[].AllocationId` | **last seen** (secondary addresses). The same link is also carried by the EIP association node, whose `ASSOCIATED_WITH_INTERFACE` reaches the NAT gateway's ENI and ends with that association; this edge is a convenience shortcut | `DisassociateNatGatewayAddress` |
| `ASSOCIATED_WITH_INTERFACE` | EIP association → ENI | `DescribeAddresses` → `Addresses[].NetworkInterfaceId` | ends with its source (a re-association mints a new `AssociationId`) | — |
| `FILTERS_SUBNET` | NACL association → subnet | `DescribeNetworkAcls` → `NetworkAcls[].Associations[].SubnetId` | ends with its source (`ReplaceNetworkAclAssociation` mints a new association id) | — |
| `REFERENCES_SECURITY_GROUP` | SG rule → SG | `DescribeSecurityGroupRules` → `SecurityGroupRules[].ReferencedGroupInfo.GroupId` | **last seen** (the rule id survives an edit) | `ModifySecurityGroupRules` |
| `CONSUMES_ENDPOINT_SERVICE` | VPC endpoint → endpoint service | `VpcEndpoints[].ServiceName` | ends with its source | — |
| `USES_SECURITY_GROUP` | VPC endpoint → SG | `VpcEndpoints[].Groups[].GroupId` | **last seen** | `ModifyVpcEndpoint` (`RemoveSecurityGroupIds`) |
| `USES_SECURITY_GROUP` | ENI → SG | `NetworkInterfaces[].Groups[].GroupId` | **last seen** | `ModifyNetworkInterfaceAttribute` |
| `USES_SECURITY_GROUP` | resolver endpoint → SG | `ListResolverEndpoints` → `ResolverEndpoints[].SecurityGroupIds[]` | ends with its source (set only by `CreateResolverEndpoint`) | — |
| `MONITORS_TRAFFIC` | flow log → VPC / subnet / ENI / transit gateway / TGW attachment / NAT gateway | `DescribeFlowLogs` → `FlowLogs[].ResourceId` | ends with its source (no modify operation for flow logs) | — |
| `WRITES_LOGS` | flow log → log group / bucket | `FlowLogs[].LogDestinationType` + `FlowLogs[].LogDestination`, normalized per *Target keys* below | ends with its source | — |
| `WRITES_LOGS` | Config delivery channel → bucket | `DescribeDeliveryChannels` → `DeliveryChannels[].s3BucketName` | **last seen** (the channel keeps its name when its bucket changes) | `PutDeliveryChannel` |
| `ATTACHED_TO_TRANSIT_GATEWAY`, `ATTACHES_VPC`, `PEERS_WITH_TRANSIT_GATEWAY` | attachment → TGW / VPC / peer TGW | `DescribeTransitGatewayAttachments` → `TransitGatewayAttachments[].TransitGatewayId`, `.ResourceId` | ends with its source | — |
| `ASSOCIATED_WITH_TGW_ROUTE_TABLE` | attachment → TGW route table | `TransitGatewayAttachments[].Association.TransitGatewayRouteTableId` | **last seen** | `DisassociateTransitGatewayRouteTable` |
| `PROPAGATES_TO_TGW_ROUTE_TABLE` | attachment → TGW route table | `GetTransitGatewayRouteTablePropagations(TransitGatewayRouteTableId)` → `TransitGatewayRouteTablePropagations[].TransitGatewayAttachmentId` (read per route table; this call is added to the network-plane reads) | **last seen** | `DisableTransitGatewayRouteTablePropagation` |
| `CONNECTS_VPC` | peering → requester / accepter VPC | `DescribeVpcPeeringConnections` → `RequesterVpcInfo.VpcId`, `AccepterVpcInfo.VpcId` | ends with its source | — |
| `FORWARDS_VPC_DNS` | resolver-rule association → VPC | `ListResolverRuleAssociations` → `ResolverRuleAssociations[].VPCId` | ends with its source | — |
| `ASSOCIATES_RESOLVER_RULE` | resolver-rule association → rule | `ResolverRuleAssociations[].ResolverRuleId` | ends with its source | — |
| `FORWARDS_THROUGH_ENDPOINT` | resolver rule → outbound endpoint | `ListResolverRules` → `ResolverRules[].ResolverEndpointId` | **last seen** | `UpdateResolverRule` |
| `BELONGS_TO_ACCOUNT` | a regional type → its owner account, only when that is not the collecting account | the entry's `owner_path` (`req-aws-core-regional-containment-5`) | ends with its source (an owner does not change) | — |
| `APPLIES_TO_TARGET` | enabled control / baseline → OU / account | `ListEnabledControls` → `enabledControls[].targetIdentifier`; `ListEnabledBaselines` → `enabledBaselines[].targetIdentifier` | ends with its source (`UpdateEnabledControl` and `UpdateEnabledBaseline` take no target) | — |
| `GRANTS_PERMISSION_SET`, `GRANTS_ACCESS_TO_ACCOUNT`, `GRANTED_TO_GROUP` | assignment → permission set / account / group | `ListAccountAssignments` → `AccountAssignments[].PermissionSetArn`, `.AccountId`, `.PrincipalId` | ends with its source (all three are in the key) | — |
| `REPORTS_TO_ADMINISTRATOR` | GuardDuty detector / Security Hub hub → account | `GetAdministratorAccount` → `Administrator.AccountId` | **last seen** | `DisassociateFromAdministratorAccount` |
| `PERMITS_ACCOUNT` | Lambda function / alias / published version → account | that entry's `value_path` `_resource_policy_account_ids`, derived from `GetPolicy` → `Policy` (`req-aws-core-lambda-policy`) | **last seen** | `RemovePermission`, `AddPermission` |

#### Target keys

An edge's payload value is not always its target's natural key. Where it is not, the derivation
names the normalization, and a test feeds each documented payload form and asserts the edge lands on
the target's key. Every other reference edge in the table above carries the target's own id, which
is its natural key (read: each target model's `NATURAL_KEY`).

| Edge | Payload | Normalized to |
| --- | --- | --- |
| `WRITES_LOGS` (flow log), `LogDestinationType` = `cloud-watch-logs` | a log-group ARN, possibly ending `:*` | the log group's natural key. On the fix-pack branch that is `log_group_arn`, the ARN without a trailing `:*` (DescribeLogGroups' `logGroupArn` form); on `main` today it is `name`, the ARN's `log-group:<name>` segment. The edge uses whichever key the model declares when this ships |
| `WRITES_LOGS` (flow log), `LogDestinationType` = `s3` | `arn:<partition>:s3:::<bucket>[/<prefix>/]` | the bucket's key, `arn:<partition>:s3:::<bucket>`. The object prefix is kept as the flow log's typed field `log_destination_prefix` (empty when none) |
| `WRITES_LOGS` (flow log), `LogDestinationType` = `kinesis-data-firehose` | a Firehose delivery-stream ARN | no edge: Firehose delivery streams are not modeled. `log_destination_type` and `log_destination` are typed fields, verbatim |
| `WRITES_LOGS` (Config delivery channel) | `s3BucketName`, a bare bucket name | `arn:<run partition>:s3:::<s3BucketName>`; `s3KeyPrefix` is a typed field |
| `APPLIES_TO_TARGET` | `targetIdentifier`, an OU ARN (`…:ou/o-…/ou-…`) or an account ARN (`…:account/o-…/<id>`) | the OU's `ou_id` or the account's `account_id`, the ARN's last segment, with the resource type naming the target type |
| `MONITORS_TRAFFIC` | `ResourceId` | the id itself. `FlowLog` carries no resource-type member, so the id prefix names the target type, covering every value of botocore 1.43.103's `FlowLogsResourceType` enum: `VPC` → `vpc-…` (`aws_vpc`), `Subnet` → `subnet-…` (`aws_subnet`), `NetworkInterface` → `eni-…` (`aws_network_interface`), `TransitGatewayAttachment` → `tgw-attach-…` (`aws_transit_gateway_attachment`, matched before `tgw-`), `TransitGateway` → `tgw-…` (`aws_transit_gateway`), `RegionalNatGateway` → `nat-…` (`aws_nat_gateway`; the prefix is inferred). An unrecognized prefix emits no edge and keeps `ResourceId` as a typed field |
| `GRANTED_TO_GROUP` | `PrincipalId` | `(identity_store_id, group_id)`, with the identity store id taken from the instance |

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-reference-derivation-1 | Derivation Source Declared | Proposed | Every reference edge type aws_core's collector emits names, in its manifest or edge file, the source node type and the payload path it is derived from. A test fails on an emitted reference edge without one. | Consumer: core's `req-grid-reconcile-falsifier-5`. |
| req-aws-core-reference-derivation-2 | Last-Seen Edges Listed | Proposed | *Last-seen reference edges* lists every reference edge this epic adds or newly collects, with its source call and payload path, and marks each **last seen** or ends-with-its-source. A test compares that table with `-1`'s machine-readable declarations and fails on an emitted reference edge the table omits. | Edges aws_core emitted before the epic, other than the four named, are covered by `-1`'s declaration, which is the exhaustive source once built. |
| req-aws-core-reference-derivation-3 | Payloads Normalized To Target Keys | Proposed | Every edge in *Target keys* normalizes its payload as stated; a test per row feeds each payload form (a log-group ARN with and without `:*`, an S3 destination with and without a prefix, a Firehose destination, a bare bucket name, an OU ARN and an account ARN, each `MONITORS_TRAFFIC` prefix, a group principal id) and asserts the edge lands on the target's natural key, or that no edge is emitted and the typed fields hold the value. | A raw payload that is not the target's key never matches a node. |

### Account Partition And GovCloud Pairing
----
RID: `req-aws-core-partition-pairing`

Status: `Proposed`

A GovCloud account is always created together with a commercial account. Its pair lives in a
separate commercial organization, in a separate partition. The grid should say which partition an
account is in, and which commercial account a GovCloud account is paired with.

#### Status Details

Proposed by the landing-zone epic, step 7. Ruling (George, 2026-09-30): model the pairing,
not the vending. Both initial accounts were created manually, so there is **no** Service Catalog
provisioned-product requirement and no `CreateGovCloudAccount` workflow model.

#### Implementation

- **`AwsAccount.partition`** (`""`, `aws`, `aws-us-gov`, `aws-cn`; blank = not observed), the same
  enum as `AwsOrganization.partition` (`models/aws_organization.py:95`). Read from the partition
  segment of the STS caller ARN for the account's own run, or of the account ARN `ListAccounts`
  returns for an organization-listed account. Never inferred from a region string. Today only the
  footprint and the organization carry a partition (`models/aws_account.py` has no `partition`).
- **Not a dimension.** An `aws_partition` dimension was considered. The ruling is to touch no
  dimension, so the partition is a field only. A query that separates GovCloud from commercial reads
  the field.
- **`PAIRED_WITH_ACCOUNT`** (GovCloud account → commercial account), a reference, at most one per
  GovCloud account. Neither account contains the other.
- **Not discoverable from the GovCloud side (read).** The Organizations `Account` shape a GovCloud
  management credential reads has `Id, Arn, Email, Name, Status, State, Paths, JoinedMethod,
  JoinedTimestamp`, and no paired-account member (botocore 1.43.104). The pair is recorded only on
  the commercial side: `CreateAccountStatus` carries both `AccountId` and `GovCloudAccountId`, read
  through `ListCreateAccountStatus` / `DescribeCreateAccountStatus` by the **commercial**
  management account, and only for accounts that organization created and still tracks (read:
  botocore shape and operation docs).
- **So the pairing is declared, in highbar's design** (ruling 2026-10-01). For the first GovCloud
  estate the edge is declared data with `declared` provenance in highbar's own GRIFT, never
  discovered or invented by the GovCloud collector, and never carried on a secret: the pairing is a
  fact about the estate, not about a credential. The edge points GovCloud → commercial because the
  GovCloud account exists by virtue of its commercial pair (`CreateGovCloudAccount` is called from
  the commercial side), and "at most one per GovCloud account" is then a per-source rule a test can
  check. A later commercial-side run may *observe* the pair from `ListCreateAccountStatus`. That is
  Future: it needs the commercial account collected in the same grid, with its own collector
  configuration, which is unified-systems-com/aws-core-tap#70 (Backlog).
- **Two organizations, one grid.** A commercial organization and a GovCloud organization in one grid
  are two `aws_organization` nodes with distinct `organization_id`s. Every Organizations falsifier
  already gates on the candidate's own organization (`req-aws-core-organizations-collect-5`).
  GovCloud account ids differ from their commercial pair's (web, [C-GCORG](https://docs.aws.amazon.com/govcloud-us/latest/UserGuide/govcloud-organizations.html): two accounts are created), so `account_id` stays a
  sufficient key. EC2 ids (`vpc-…`, `subnet-…`) carry no partition; that is unified-systems-com/aws-core-tap#14's concern.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-partition-pairing-1 | Account Partition Field | Proposed | `AwsAccount.partition` is filled from an ARN the run read, for both the self-collected and the organization-listed path; blank means not observed. | |
| req-aws-core-partition-pairing-2 | No Partition Dimension | Proposed | No dimension key is added or changed by this requirement. | Ruling 2026-09-30. |
| req-aws-core-partition-pairing-3 | Pairing Edge | Proposed | `PAIRED_WITH_ACCOUNT` declares GovCloud account → commercial account, reference, and the spec states it is declared, not collected, from the GovCloud side. | Ruling 2026-10-01: declared as data in highbar's design. |
| req-aws-core-partition-pairing-4 | No Vending Model | Proposed | No model or requirement here represents account vending (Service Catalog provisioned product, `CreateGovCloudAccount` request). | Ruling 2026-09-30. |

### SSM Patch And Compliance State
----
RID: `req-aws-core-ssm-patch-state`

Status: `Implemented`

Which instances SSM manages, what their last patch operation found, which patches each reports and in what state,
and how each stands on every compliance type. This is evidence for vulnerability (VDR) and compliance work. Before
this, aws_core called none of the calls below, and no patch state was on the grid. Raised as Issue# 281 -
aws-core-tap (https://github.com/unified-systems-com/aws-core-tap/issues/281). Ruled for build by George (Q116b,
reaffirmed Q137a). Design rulings, 2026-11-22: patch state is typed fields on the managed instance (A1); a patch
is a node shared by every instance that reports it, with the per-instance facts on the edge (B2). Ruled by George,
Q147 option 3: only the patches that need action on an instance are edges and nodes (`MISSING`, `FAILED`,
`INSTALLED_PENDING_REBOOT`, `INSTALLED_REJECTED`, `AVAILABLE_SECURITY_UPDATE`); the rest are counted on the instance,
and the per-patch list is not stored.

#### Implementation

- **One walk, four types** (`collectors/boto3_collector/ssm_patch.py`). The pattern is ECS's: `shared_walk`
  makes the calls once per run and region, and four `custom_fn` entries take their slice.
  - `DescribeInstanceInformation` lists every managed instance. A failure here skips all four entries for the
    region, rather than reading the region as having nothing managed.
  - `DescribeInstancePatchStates` reads 50 instances per call, the API's maximum.
  - `DescribePatchBaselines` is read with no filter, only to learn each baseline's operating system. It emits
    nothing.
  - `DescribeInstancePatches` is read per instance that has a patch state, to its end. Only its rows that need
    action become edges (below).
  - `ListResourceComplianceSummaries` is read once per region.
  - `ListComplianceItems` is read per instance, with `ComplianceType` `NOT_EQUAL` `Patch`.
  - `ListTagsForResource` (`ManagedInstance`) is read per hybrid node.
  - Every listing is read to its end, with no cap (ruling Q124a).
- **`aws_ssm_managed_instance`**, keyed by `instance_id`: the EC2 instance id, or SSM's `mi-` id for a hybrid
  node. AWS generates it, and the API returns no ARN. `ARN_RESOURCE = "ssm:managed-instance"`.
  - It carries the agent's fields: ping status and time, agent version, platform, and association status.
  - It carries the last patch operation's fields, all nullable: patch group, baseline id, operation, start and
    end, reboot option, snapshot, and the twelve counts.
  - Null means not observed: never scanned, or the read failed.
  - `OwnerInformation` is botocore-sensitive. It is operator-written text, not a secret, so it is kept in the
    stored patch state and is not a field (George Q204, 2026-12-17; A1 had it dropped).
  - `InstallOverrideList` is an https or `s3://` URL. An https URL can be presigned, with its signature and any
    session token in the query string, so it is reduced to scheme, host and path as the response is read (as
    EventBridge's `InvocationEndpoint` is).
  - `IPAddress` is botocore-sensitive. It is declared and not projected.
  - A hybrid node's tags are SSM's. An EC2 node's tags are the EC2 instance's, so on this node they stay unread
    (null).
- **`aws_ssm_patch`**, keyed by (`partition`, `operating_system`, `kb_id`). A patch is a node only when it is a gap on
  some instance the run read: a row in one of the five states that need action (Q147 option 3).
  - The operating system is the SSM `OperatingSystem` of the baseline the instance's last operation used, so a
    package name or KB number names one patch per operating system.
  - One node serves every instance, region and account that reports the patch. A run sends it once; its
    dimensions are those of the first region that reported it, since a vendor patch belongs to no account.
  - `cve_ids` is `CVEIds` split into a list of strings, in order, repeats dropped. It stays on the patch. The link to
    `compliance_core__compliance_vulnerability` is the optional projection of `req-aws-core-ssm-compliance` (ruling
    Q141a), off by default; this walk emits no edge to a vulnerability.
- **`aws_ssm_compliance_summary`**, keyed by (`account_id`, `region`, `resource_type`, `resource_id`,
  `compliance_type`). It carries status, overall severity, the last execution, and the compliant and
  non-compliant counts, in total and by severity.
- **`aws_ssm_compliance_item`**, keyed by (`account_id`, `region`, `resource_type`, `resource_id`,
  `compliance_type`, `item_id`). These are Association and Custom items only: an instance's Patch items are its
  `REPORTS_PATCH` edges, read from `DescribeInstancePatches`. `item_id` is AWS's `Id`, or the `Title` when a
  Custom item has none. `details` is the item's `Details` map, with any value whose key names a secret removed as the
  item is read and listed under `_redacted` (the configuration's scrub, `req-aws-collector-redaction`, does not reach a
  typed field).
- **Edges.** None of them is containment.
  - `REPRESENTS_EC2_INSTANCE` (managed instance → EC2 instance), only when `ResourceType` is `EC2Instance`.
  - `USES_PATCH_BASELINE` (managed instance → patch baseline): the `BaselineId` of the last operation, matched to
    the baseline's node key. `DescribeInstancePatchStates` names an AWS-provided baseline by its bare `pb-` id while
    `DescribePatchBaselines`, whose spelling keys the node, names it by its ARN; the walk matches the two by the ARN's
    last segment, and the instance's `patch_baseline_id` keeps the id as stated. An id no listed baseline matches
    (the listing failed) is sent as stated, with the read `partial`. (Found by the live trial of 4603045, where the
    edge was skipped.)
  - `REPORTS_PATCH` (managed instance → patch), carrying `state`, `severity` and `installed_time`. AWS's epoch
    means not installed and is stored as null. Only a row whose state needs action is an edge: `MISSING`, `FAILED`,
    `INSTALLED_PENDING_REBOOT`, `INSTALLED_REJECTED` and `AVAILABLE_SECURITY_UPDATE` (Q147 option 3, `GAP_STATES`).
    An `INSTALLED`, `INSTALLED_OTHER` or `NOT_APPLICABLE` row is no edge and makes no node; the instance's
    `patch_installed_count`, `patch_installed_other_count` and `patch_not_applicable_count` carry them.
  - **A closed gap retires.** The instance's `REPORTS_PATCH` read stays `complete` when only gaps are kept, so every
    run claims the instance's outbound `REPORTS_PATCH` scope whole (`req-aws-collector-edge-authority`). A patch the
    instance has since installed is sent as no edge, and core records the edge left from the earlier run as a removal
    proposal: a complete-surface absence, not a stale fact. Core applies the proposal when reconcile authority is
    armed (off by default), and holds a claim that asserts none of three or more live edges (an instance that closed
    all its gaps at once) until a later run supersedes it or an operator releases it (tap
    `req-grid-reconcile-edge-authority`). Until then the old edge stays live with its last state.
  - `HOLDS_COMPLIANCE_SUMMARY` and `HOLDS_COMPLIANCE_ITEM` (managed instance → summary or item), written from the
    summary's or item's `ResourceId`.
  - `CONCERNS_ASSOCIATION` (Association item → `aws_ssm_association`, by `AssociationId`).
- **An AWS-provided baseline.** `DescribePatchBaselines` names it by an ARN under AWS's own account; the patch state
  names it by the bare `pb-` id. Since Q139a it is collected as one node per region shared by every account
  (`req-aws-core-ssm-baselines`), keyed by the ARN, and `USES_PATCH_BASELINE` reaches it through the match above. The
  instance's `patch_baseline_id` keeps the id as stated.
- **Degradation.** A denied or failed per-instance call is a `_hydrate` slot, which the run records as
  `HYDRATE_GAP`. The edge reads it fed are `failed`, so no authority claim covers edges the run could not see. A
  gap row reported without a known operating system or a KBId makes that instance's `REPORTS_PATCH` read `partial`;
  a row that needs no action is never keyed, so it does not. An instance with no patch state
  (`DescribeInstancePatchStates` holds no scan result for it: never scanned, or the state aged out) makes its
  `REPORTS_PATCH` and `USES_PATCH_BASELINE` reads `partial`: no scan was observed, so the run claims neither scope
  whole and proposes removing no edge an earlier scan wrote (PR 302 review; the principle of Q161 below).
- **Stored, as every entry is** (`req-aws-collector-redaction-1`). `OwnerInformation` is stored in the patch state and
  declared `free_text` (George Q204, 2026-12-17). `IPAddress` is declared under its real category and stored, as `req-aws-collector-redaction-2`
  rules for a botocore-sensitive member that is not secret material. The per-patch list the `REPORTS_PATCH` edges
  are read from is not in the managed instance's stored configuration (Q147 option 3): the entry declares it
  `edge_only` (`req-aws-collector-source-12`). In its place an instance with a patch state stores `_patch_list`, a note
  naming `DescribeInstancePatches` as where AWS lists every patch of the instance with its state.
- **Event time** (`req-aws-core-models-5`), each type judged by its own record. The managed instance declares
  `Interval(start="registration_date", kind="created")`: `RegistrationDate` is when the node was registered as a
  managed node, which AWS states for a hybrid node; an EC2 node's record states none, and the EC2 instance's
  `LaunchTime` is that instance's, so its spine stays empty. The patch is `NO_EVENT_TIME`: its record states no time
  for the patch, and `InstalledTime` is one instance's, on its `REPORTS_PATCH`. The summary and the item are
  `NO_EVENT_TIME`: each states only the latest execution's `ExecutionTime`, which the next execution replaces, a
  last-change time.
- **Keys.** The patch, summary and item entries build their batch refs with `derive` from the run's scope. The walk
  makes no STS call; a summary and an item name their managed instance by `ResourceId`, an inbound rule.

#### Deliberately Not Included

- AWS-provided patch baselines, the per-OS default and patch groups: `req-aws-core-ssm-baselines` (Q139a, Q139b). The
  instance keeps `patch_group` as a field as well.
- The patch → vulnerability edge in the walk itself: it is written by the optional projection of
  `req-aws-core-ssm-compliance`, from the stored patches, and `cve_ids` stays a property.
- AWS-owned SSM documents, the other half of the same omission.
- The live trial, which needs a provisioned instance; credentials are pending.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-ssm-patch-state-1 | Managed Instances Keyed By Instance Id | Implemented | Every instance `DescribeInstanceInformation` returns, read to its end, is one `aws_ssm_managed_instance` keyed by its `InstanceId`. | `tests/test_ssm_patch_state.py` |
| req-aws-core-ssm-patch-state-2 | Patch State On The Instance | Implemented | The last patch operation's group, baseline, operation, times and counts are typed nullable fields of the instance (ruling A1). `OwnerInformation` is kept in the stored configuration and reaches no field (George Q204, 2026-12-17); the IP address reaches no field. | |
| req-aws-core-ssm-patch-state-3 | Linked To Its EC2 Instance And Baseline | Implemented | An EC2-backed instance has `REPRESENTS_EC2_INSTANCE` to the EC2 instance, a hybrid one does not. `USES_PATCH_BASELINE` names the baseline by the `BaselineId` AWS returns, an AWS-provided ARN included. | |
| req-aws-core-ssm-patch-state-4 | Tags From The Right Surface | Implemented | A hybrid node's tags are read by `ListTagsForResource` (`ManagedInstance`). An EC2 node's are left unread, because they are the EC2 instance's. | |
| req-aws-core-ssm-patch-state-5 | Shared Patch Nodes, Gaps Only | Implemented | A patch is one `aws_ssm_patch` per (partition, operating system, KBId), sent once per run, and made only when it is a gap on some instance. An instance reaches it by `REPORTS_PATCH` carrying its own `state`, `severity` and `installed_time` (null for not installed) only for a row in `MISSING`, `FAILED`, `INSTALLED_PENDING_REBOOT`, `INSTALLED_REJECTED` or `AVAILABLE_SECURITY_UPDATE`; an `INSTALLED`, `INSTALLED_OTHER` or `NOT_APPLICABLE` row is neither edge nor node and is carried by the instance's count fields. The per-patch list is not in the instance's stored configuration, which instead carries a note naming `DescribeInstancePatches`. A gap that closes is sent as no edge under a complete `REPORTS_PATCH` claim, so its old edge is a removal proposal, not left as a live claim the run made. | Rulings B2 and Q147 option 3. |
| req-aws-core-ssm-patch-state-6 | CVE Ids As A Property | Implemented | `cve_ids` is a list of the CVE ids AWS gives the patch. The walk emits no edge to a vulnerability node. | The link is `req-aws-core-ssm-compliance` (Q141a). |
| req-aws-core-ssm-patch-state-7 | Compliance Summaries | Implemented | Each `ListResourceComplianceSummaries` row is one `aws_ssm_compliance_summary`, scoped by account and region, held by its managed instance. | |
| req-aws-core-ssm-patch-state-8 | Non-Patch Compliance Items | Implemented | `ListComplianceItems` is read per instance with `ComplianceType` not `Patch`. Each item is an `aws_ssm_compliance_item` held by its instance, and an Association item has `CONCERNS_ASSOCIATION` to its association. | |
| req-aws-core-ssm-patch-state-9 | No Cap | Implemented | Every instance, patch, summary and item is read. Patch states are read in chunks of 50. A region with nothing managed makes only the two listings, and the walk never calls STS. | Ruling Q124a. |
| req-aws-core-ssm-patch-state-10 | A Failed Read Is Never Empty | Implemented | A denied per-instance call is a `_hydrate` gap, and the edge reads it fed are `failed`. A patch that cannot be keyed makes the read `partial`, and an instance with no patch state makes its `REPORTS_PATCH` and `USES_PATCH_BASELINE` reads `partial`. A failed `DescribeInstanceInformation` fails the listing. | |
| req-aws-core-ssm-patch-state-11 | Declared And Importable | Implemented | The four entries are registered `custom_fn` entries that store their configuration, with a reviewed sensitivity naming the botocore-sensitive members. Every payload passes the create schema, and a collector run imports the nodes and edges into the grid. | |

### SSM Patch Baselines, Defaults And Patch Groups
----
RID: `req-aws-core-ssm-baselines`

Status: `Implemented`

Which baseline governs a managed instance's patching, read from every side AWS states it: the baseline itself, the
account's default for each operating system, and the patch group an instance is in. Raised under Issue# 281 -
aws-core-tap (https://github.com/unified-systems-com/aws-core-tap/issues/281). Ruled by George, 2026-11-24:
**Q139a option 2**, AWS-owned patch baselines are one shared node per region keyed by their ARN (which names AWS's
account), never stamped with the collecting account's dimension, and each account's default baseline per operating
system per region is a small node keyed (partition, account, region, operating system) with an edge to the baseline it
names; **Q139b**, patch groups are nodes keyed (partition, account, region, group name), with an edge to the baseline
registered for the group and an edge from each managed instance in it.

#### Implementation

- **One walk, three types** (`collectors/boto3_collector/ssm_baselines.py`), made once per run and region as the SSM
  patch walk is.
  - `DescribePatchBaselines` with no filter, to its end. Its failure skips the baseline and default entries for the
    region rather than reading the region as having none.
  - `ListTagsForResource` (`PatchBaseline`) per own baseline.
  - `DescribePatchGroups`, to its end. Its failure skips the group entry only.
  - No `GetDefaultPatchBaseline` or `GetPatchBaselineForPatchGroup` call: the listing's `DefaultBaseline` flag and the
    group mapping's `BaselineIdentity` already state the answer. The one new permission is `ssm:DescribePatchGroups`.
- **`aws_ssm_patch_baseline`**, keyed by `BaselineId`, as before; the entry is now a `custom_fn` and lists every
  baseline, not `OWNER=Self` only. New nullable fields: `operating_system`, `description`, `aws_owned`.
  - An **own** baseline (`pb-...`) carries its tags. A failed tag read leaves them unread and is a `_hydrate` gap.
  - An **AWS-owned** baseline (an ARN under AWS's account) is one node per region, shared by every account that lists
    it. Its `aws.account` dimension is the ARN's own account segment (`resource_owner`, the Q57 rule), so it is AWS's
    and never the collecting account's. Its tags are AWS's and are not read (null). Its `DefaultBaseline` flag is the
    listing account's choice, not a fact of the shared baseline, so it is dropped from the item: the default node holds
    it.
- **`aws_ssm_default_patch_baseline`**, keyed (`partition`, `account_id`, `region`, `operating_system`): each listing
  row whose `DefaultBaseline` is true. It carries `baseline_id`, `baseline_name` and `aws_owned`, and has
  `DEFAULTS_TO_PATCH_BASELINE` to the baseline it names, AWS-owned or the account's own.
- **`aws_ssm_patch_group`**, keyed (`partition`, `account_id`, `region`, `patch_group`): each group `DescribePatchGroups`
  lists. It carries `baseline_ids`, every baseline registered for it (one per operating system), each by its node's key
  (a bare `pb-` id in the mapping is matched to the listing's ARN, as for `USES_PATCH_BASELINE`), and has
  `REGISTERED_TO_PATCH_BASELINE` to each.
- **`IN_PATCH_GROUP`** (managed instance → patch group), written from the group's side: each instance of the region
  whose last patch operation (`DescribeInstancePatchStates`) names the group as `PatchGroup`. An instance naming a group
  no baseline is registered for has no node to reach; its `patch_group` field keeps the name. A failed SSM walk makes
  the read `failed`, and a walk whose patch-state read failed for some instance, or that has an instance with no patch
  state, makes it `partial`, so no authority claim covers members the run could not see.
- **Keys and identity.** The default and group entries build their batch refs with `derive` from the run's scope; the
  walk makes no STS call. Neither has an ARN or a CloudFormation type of its own: CloudFormation sets both from the
  baseline's side (`AWS::SSM::PatchBaseline` `DefaultBaseline`, `PatchGroups`).
- **Retirement**, as the other SSM types: no containment and no falsifier. The edges are claimed by edge authority
  (`req-aws-collector-edge-authority`), so a group that moves to another baseline, a default that changes, or an instance
  that leaves a group is sent as no edge under a complete claim, and its old edge becomes a removal proposal.
- **Event time** (`req-aws-core-models-5`): all three are `NO_EVENT_TIME`. Neither listing states a time for a
  baseline, a default or a group.
- **Stored**, as every entry is (`req-aws-collector-redaction-1`). No member of the three output shapes is
  botocore-sensitive; names, descriptions, tags and group names are declared customer content.

#### Deliberately Not Included

- `GetPatchBaseline` (approval rules, sources, approved and rejected patch lists): not ruled.
- A patch group that is only an instance's tag value, registered with no baseline: no node (the instance uses its
  operating system's default).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-ssm-baselines-1 | Every Baseline, AWS's Shared | Implemented | `DescribePatchBaselines` is read with no filter. An own baseline is keyed by its `pb-` id and carries its tags; an AWS-owned one is keyed by its ARN, has no tags read and no `DefaultBaseline` in its item, and its `aws.account` dimension is the ARN's account, not the collecting account's. | Q139a option 2. `tests/test_ssm_baselines.py` |
| req-aws-core-ssm-baselines-2 | Default Baseline Per Operating System | Implemented | Each `DefaultBaseline` row is one `aws_ssm_default_patch_baseline` keyed (partition, account, region, operating system) with `DEFAULTS_TO_PATCH_BASELINE` to the baseline it names, AWS-owned or own. No `GetDefaultPatchBaseline` call is made. | Q139a. |
| req-aws-core-ssm-baselines-3 | Patch Groups | Implemented | Each group `DescribePatchGroups` lists is one `aws_ssm_patch_group` keyed (partition, account, region, group) with `REGISTERED_TO_PATCH_BASELINE` to every baseline registered for it. | Q139b. |
| req-aws-core-ssm-baselines-4 | Instances In Their Group | Implemented | Each managed instance whose patch state names a listed group has `IN_PATCH_GROUP` to it; the read is `failed` when the SSM walk failed and `partial` when some instance's patch state was not read or holds no scan result. | Q139b. |
| req-aws-core-ssm-baselines-5 | A Failed Read Is Never Empty | Implemented | A failed baseline listing skips the baseline and default entries, a failed group listing skips the group entry, and a failed own-baseline tag read is a `_hydrate` gap with the tags unread. | |
| req-aws-core-ssm-baselines-6 | Declared And Importable | Implemented | The three entries are registered `custom_fn` entries that store their configuration with a reviewed sensitivity; `ssm:DescribePatchGroups` is in the catalog and the generated policy; every payload passes the create schema, and a collector run imports the nodes and edges into the grid. | |

### SSM Patch State In compliance_core
----
RID: `req-aws-core-ssm-compliance`

Status: `Implemented`

An operator can turn on writing `compliance_core`'s vulnerability links and neutral findings from the stored SSM patch
state, so a VDR method reads which CVEs each instance is exposed to from SSM as it does from Inspector. Ruled by
George, 2026-11-23: each patch links to the vulnerability record of each CVE in its `cve_ids`, creating the record when
absent, in an optional config-gated last step built like the Inspector projection (Q141a); a patch that is MISSING or
FAILED on an instance also writes the neutral finding per (instance, CVE), carried by the instance, as Inspector does
(Q141b); the switch is its own, independent of Inspector's, and off by default as Inspector's is (Q141c). Ruled by
George, Q148: (a) the finding is carried by the EC2 instance for an EC2-backed host and by the managed instance for a
hybrid one; (b) `INSTALLED_PENDING_REBOOT` and `AVAILABLE_SECURITY_UPDATE` are exposure, as `MISSING` and `FAILED`
are, and `INSTALLED_REJECTED` is not.

**The cross-plugin dependency** is the one `req-aws-landing-zone-inspector-compliance` names: compliance_core is an
optional `depends_on` at `min_version = "0.10.0"`, written by slug and read through the registries, never imported.
This projection writes the same contract (`compliance_finding`, `compliance_vulnerability`,
`CONCERNS_COMPLIANCE_VULNERABILITY` with `fix_state`, `CARRIES_COMPLIANCE_FINDING`) and adds one edge type of
aws_core's own, `RESOLVES_VULNERABILITY`. Its readiness is the Inspector projection's check, since the contract is the
same.

#### Implementation

- **The switch.** `ssm_compliance_findings` in the collector's credential data (`spec-aws-core-secrets.md`,
  `req-aws-core-secret-findings-settings`). Absent or false: nothing is written into compliance_core and it is not
  looked for, whatever `inspector_compliance_findings` says; either switch works without the other.
- **From the stored rows, as the run's last step** (`collectors/boto3_collector/ssm_compliance.py`). After the
  collection batch has imported (and after the Inspector projection, when that is on), the projection reads the live
  `aws_ssm_managed_instance` rows whose `aws.account` dimension is the run's account, their live `REPORTS_PATCH` edges
  and the `aws_ssm_patch` nodes those reach, and writes one further GRIFT batch. So turning the switch on later
  back-fills, a projection failure never touches the collection, and a region whose walk failed this run is projected
  from the edges its last good read left (a failed read retires nothing, `req-aws-core-ssm-patch-state-10`).
- **Readiness.** The self-test fails (`SSM_COMPLIANCE_READY`, misconfigured) when the switch is on and compliance_core
  is not installed, older than 0.10.0, or lacks a type, field or edge the contract names. The run makes the same check
  before it projects: on a failure the AWS data is still collected and written, and the run records
  `SSM_COMPLIANCE_PROJECTION_FAILED` as an error with the reason, also named in the run summary. A rejected projection
  batch is recorded the same way.
- **The patch link (Q141a).** Each stored patch has one `RESOLVES_VULNERABILITY` (patch → vulnerability) for each CVE
  id in its `cve_ids`; AWS describes `CVEIds` as the CVEs the patch resolves. Every patch a live `REPORTS_PATCH` of
  the account's instances reaches is linked, whatever its state there; since Q147 option 3 those are the patches that
  are a gap on some instance. The vulnerability is looked up by the CVE id as a `vuln_id` or an alias
  of a live vulnerability, as the Inspector projection does: one found is linked to and keeps its `vuln_id`; two found
  is ambiguous, so that CVE is not projected and a warning names it; none found is created with `vuln_id` = the CVE id
  and `aliases` = `[]`. SSM states no CVSS, so the projection writes none and never touches a held vulnerability's
  fields. A token in `cve_ids` that is not a CVE id is skipped with a warning. `cve_ids` stays on the patch.
- **Which states are exposure (Q141b for `MISSING` and `FAILED`; Q148b for the three Q141b left open).** A finding is
  open for an (instance, CVE) pair while at least one patch the instance reports for that CVE is in one of:
  - `MISSING` and `FAILED`, as ruled.
  - `INSTALLED_PENDING_REBOOT`: the patch is installed, but AWS says it may not be in effect until the node reboots,
    and Patch Manager reports the node non-compliant for it. Until the reboot the vulnerable code can still be what
    runs, so the CVE is not yet remediated; the finding resolves on the first complete read after the reboot, which
    no longer reports the patch as a gap (Q161a, below).
  - `AVAILABLE_SECURITY_UPDATE`: a security patch the baseline has not approved is available and not installed. The
    CVE is as present as with `MISSING`; only the baseline's approval differs, and a VDR question is about exposure,
    not about the baseline.

  Not exposure: `INSTALLED` and `INSTALLED_OTHER` (in effect), `NOT_APPLICABLE`, and `INSTALLED_REJECTED`. A
  rejected patch is installed, so the fix it carries is in effect; that the baseline rejects it is a patch-policy
  fact, which the `REPORTS_PATCH` edge's `state` and the Patch compliance summary already hold.
- **The neutral finding.** `source` = `aws_ssm_patch`; `source_key` = `<account id>:<instance id>:<CVE id>`, one per
  (instance, CVE) whatever the number of patches naming the CVE, scoped by the account that owns the instance. `name` =
  `<CVE id> on <instance id>`; `summary` = the exposed patches' severities, the CVE id and their KBIds (500);
  `description` = the patches' titles, then each reported patch's KBId and state. SSM states no detection time, so
  `first_detected_at` is not written. `CONCERNS_COMPLIANCE_VULNERABILITY` goes to the vulnerability chosen above, with
  `fix_state` = `fixed` (the patch that names the CVE is its fix) and no `fixed_versions` (a KBId is a patch's name, not
  a version of the vulnerable component).
- **Resolved only on a positive record.** Only a held open `aws_ssm_patch` finding is ever written `resolved`, and only
  on one of two records:
  - its pair is still reported and none of its reported patches is exposed (`INSTALLED_REJECTED`, a gap that is not
    exposure): the stored states say the fix is in effect;
  - **George's ruling Q161 option a (2026-11-24):** the instance's latest complete `REPORTS_PATCH` read asserted no
    exposed patch for the CVE. Since Q147 an installed patch is no edge, so a closed gap is the pair's absence from a
    complete read. "Complete" is the instance's patch read status in this run (its `_edge_reads`), not failed, not
    partial, not denied. The run's complete reads are taken from its own SSM walk once the collection batch they fed
    has imported, and only when the run selected both the managed-instance and patch types (a run that left either
    out may still walk SSM for the patch groups, but its reads landed no edge); for those instances they replace the stored edges as the projection's input, so an edge a
    complete read left behind (a removal proposal reconcile has not applied, `req-aws-core-ssm-patch-state-5`) is
    never read as exposure.

  Nothing else resolves a finding. A failed or partial read resolves nothing. Nor does an instance with no patch state
  (`DescribeInstancePatchStates` holds no scan result for it: never scanned, or the state aged out): its empty read is
  an absence of evidence, not a scan showing its gaps gone, so it is treated as a vanished instance. Nor does an
  instance no longer reported at all (not in this run's walk): its findings retire with the instance. A run whose projection did not run
  (switch off, readiness failed) resolves nothing, and the next run's complete read does it.
- **The carrier (Q141b, "as Inspector does"; Q148a).** `CARRIES_COMPLIANCE_FINDING` comes from the EC2 instance for an
  EC2-backed managed instance, the node that carries Inspector's finding for the same host, and from the
  `aws_ssm_managed_instance` for a hybrid (`mi-`) node, which has no other node. Like Inspector's, the edge names the
  EC2 instance by its id and is written whether or not that instance was collected; the permissive import skips it
  when no such node is live.
- **Where it was found** (aws-core-tap#340, SAV-3; George chose option a of atc2 Q7 on 2026-12-10, tap-sessions
  handoffs RULING.md: "compliance_core declares a found-on edge from finding to where it was found, open on the target
  side; each scanner writes it"). An EC2-backed instance's finding also writes `FOUND_ON_COMPLIANCE_TARGET` to the
  computing_core host `(aws-ec2, instance id)`, named by key and never created here, so the permissive import skips it
  when no such host is live. A hybrid (`mi-`) node has no aws-ec2 host and writes none. Readiness is the shared check,
  which names this edge.

#### Deliberately Not Included

- CVSS, EPSS or exploit data: SSM states none.
- A finding resolved by absence alone: only the absence from a complete read of the instance (Q161a) resolves one.
- Event time on `RESOLVES_VULNERABILITY`: no time is stated for the link.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-ssm-compliance-1 | Off By Default, Its Own Switch | Implemented | With `ssm_compliance_findings` absent or false nothing is written into compliance_core and readiness is not checked, whatever `inspector_compliance_findings` says; the key is one boolean on both credential kinds. | Q141c. `tests/test_ssm_compliance.py` |
| req-aws-core-ssm-compliance-2 | Readiness Fails Loud | Implemented | With the switch on, the self-test fails when compliance_core is missing, too old or short of the contract; at run time the same failure collects the AWS data, skips the projection and records the reason as an error. | |
| req-aws-core-ssm-compliance-3 | Projected From Stored Rows | Implemented | The projection reads the account's stored managed instances, `REPORTS_PATCH` edges and patches, so state collected before the switch was on is projected on the first run after; an instance whose read in this run was complete is projected from that read instead (Q161a). | |
| req-aws-core-ssm-compliance-4 | Every Patch Links Its CVEs | Implemented | Each reported patch has one `RESOLVES_VULNERABILITY` per CVE id in `cve_ids` to the vulnerability found by id or alias, or created with the CVE id; an ambiguous CVE and a token that is not a CVE id are skipped and said; `cve_ids` stays on the patch. | Q141a. |
| req-aws-core-ssm-compliance-5 | A Finding Per Exposed Instance And CVE | Implemented | An (instance, CVE) pair with a patch in `MISSING`, `FAILED`, `INSTALLED_PENDING_REBOOT` or `AVAILABLE_SECURITY_UPDATE` is one open `compliance_finding` (`aws_ssm_patch`, `<account>:<instance>:<CVE>`) with `CONCERNS_COMPLIANCE_VULNERABILITY` (`fix_state` `fixed`) and one carrier edge; a pair whose patches are only `INSTALLED`, `INSTALLED_OTHER`, `INSTALLED_REJECTED` or `NOT_APPLICABLE` writes no new finding. | Q141b; Q148b for `INSTALLED_PENDING_REBOOT`, `AVAILABLE_SECURITY_UPDATE` and `INSTALLED_REJECTED`. |
| req-aws-core-ssm-compliance-6 | Resolved Only On A Positive Record | Implemented | A held open finding is written `resolved` when its pair is still reported with no exposed patch, or when the instance's `REPORTS_PATCH` read in this run was complete and asserted no exposed patch for the CVE; a failed or partial read, an instance with no patch state, an instance no longer reported at all, and a run that did not select the managed-instance and patch types resolve nothing. | George's ruling Q161 option a (2026-11-24). `tests/test_ssm_compliance.py` (pure rules; the grid cases need compliance_core loaded). |
| req-aws-core-ssm-compliance-7 | Carried By The Instance | Implemented | An EC2-backed instance's finding is carried by `aws_ec2_instance` (its instance id), a hybrid one's by its `aws_ssm_managed_instance`. | Q148a; as Inspector's EC2 finding is carried. |
| req-aws-core-ssm-compliance-8 | Found On The Instance's Host | Implemented | An EC2-backed instance's finding writes one `FOUND_ON_COMPLIANCE_TARGET` to the `(aws-ec2, instance id)` host, named by key and never created; a hybrid one writes none; readiness fails while the switch is on and compliance_core does not register the edge. | George chose option a of atc2 Q7 (2026-12-10); aws-core-tap#340. `tests/test_found_on.py` |

### Lambda Resource Policy
----
RID: `req-aws-core-lambda-policy`

Status: `Implemented`

`INVOKES_LAMBDA` shows the invokers aws_core found by reading the other side (an API Gateway integration, an
EventBridge target, a target group). It cannot show an invoker that is not on the grid: another account, a service
principal with no source condition, or `Principal: "*"`. The function's resource-based policy is what bounds those,
and until aws-core-tap#290 it was never read. `INVOKES_LAMBDA` is unchanged.

#### Status Details

Ruled by the maintainer on 2026-11-24 (aws-core-tap#290): the operation is `lambda:GetPolicy`, not the newer
`GetResourcePolicy` (botocore API version 2026-07-09), whose GovCloud coverage is not established; `GetPolicy` is
long-standing, takes a `Qualifier`, and is in the AWS managed read policies. The policy is read on the function and
on each alias and published version, since each carries its own; an alias-scoped grant is invisible on the function.

#### Implementation

- **Where it is read.** The three Lambda entries (`aws_core__aws_lambda`, `aws_core__aws_lambda_alias`,
  `aws_core__aws_lambda_function_version`) are `custom_fn` readers (`lambda_functions_described`,
  `lambda_aliases_described`, `lambda_function_versions_described`) that list as before (`ListFunctions`;
  `ListAliases` per function; `ListFunctions(FunctionVersion=ALL)`) and run the manifest's one `hydrate` op,
  `GetPolicy`, per item: unqualified for a function, `Qualifier` = the alias name or the version number. The
  `custom_fn` pattern of `iam_roles_described` and `s3_buckets_hydrated` was chosen over extending `enrich`: `enrich`
  is a single detail slot attached after projection, so neither typed fields nor edge rules can read from it, and it
  has no reclassify hook. A reader declares its listed item's own edge sources (`Role`, `LoggingConfig`) complete, as
  the engine judged them when the entry was an `aws_op`.
- **`$LATEST` is not read.** `ListFunctions(FunctionVersion=ALL)` lists the unpublished version beside the published
  ones; Lambda attaches no policy to it ("Lambda does not support adding policies to version $LATEST", botocore
  `AddPermission`). No call is made for it: its summary fields stay null (not read), and its `PERMITS_ACCOUNT` read is
  `partial`, never a "no policy" nobody asked AWS for.
- **Stored raw.** The `GetPolicy` answer is the `policy` hydrate slot, `configuration._hydrate.policy.data.Policy`
  (the JSON string AWS returns) and `RevisionId`, declared `access_policy` in each entry's sensitivity block and not
  redacted, as an S3 bucket policy is.
- **Summarised** (`iam_trust.summarize_resource_policy`, the trust-policy summary of `req-aws-core-reconcile-containment-5`
  generalised to a policy on a resource) into four nullable typed fields on each of the three models:
  `resource_policy_account_ids` (the OTHER accounts an `Allow` statement's `Principal.AWS` names, never the
  resource's own, from a bare id, a root ARN or a role or user ARN), `resource_policy_services` (service
  principals), `resource_policy_wildcard_principal` (an `Allow` names `*`, conditioned or not) and
  `resource_policy_unconditioned` (an `Allow` names another account, a service or `*` and carries no `Condition`; any
  non-empty `Condition` makes the statement conditioned and is not evaluated, so a function URL with auth type
  `NONE`, written as `*` with a `lambda:FunctionUrlAuthType` condition, reads wildcard `true`, unconditioned
  `false`). Only `Allow` statements grant. Principal ARNs are read whatever their partition. A document that cannot
  be read with certainty (unparseable, no statement list, `NotPrincipal`, a principal member other than `AWS` /
  `Service`, or an `AWS` principal that names no account, such as the opaque unique id IAM leaves for a deleted
  principal, whose account is unknown) gives no summary: Lambda builds policies only from `AddPermission` statements, so none is expected, and
  nothing is guessed if one appears.
- **No policy is not not read.** `GetPolicy` answers `ResourceNotFoundException` for a resource with no policy, which
  the hydrate template's own rule would call `error`. A reviewed row of `error_outcomes.json` (outcome `absent`,
  `req-aws-collector-outcome-7`) records it `absent`; its `why` notes the same code comes back if the resource was
  deleted between the listing and the read. Then every summary field is `[]` or `false`. A denied, errored or
  unreadable read leaves every summary field null. `AccessDeniedException` stays `denied`.
- **`PERMITS_ACCOUNT__aws_core`** (function, alias or version → `aws_core__aws_account`), from
  `_resource_policy_account_ids`, resolved by account id exactly as `TRUSTS_ACCOUNT__aws_core`'s target is. A
  reference. Its authority read is `complete` for a read policy or no policy, `partial` for an unreadable document
  or `$LATEST`, `failed` for a refused or errored read.
- **Grant.** `lambda:GetPolicy` reaches the generated collector policy through the manifest's `hydrate` op
  (`iam_policy.py`). The coverage ledger's `AWS::Lambda::Permission` and `AWS::Lambda::ResourcePolicy` rows stay
  excluded, now as collected on the function.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-lambda-policy-1 | Read On Every Qualifier | Implemented | `GetPolicy` is called for each function (unqualified), each alias (`Qualifier` = name) and each published version (`Qualifier` = version); never for `$LATEST`. | `tests/test_lambda_resource_policy.py::TestFunctionReader`, `::TestAliasReader`, `::TestVersionReader` |
| req-aws-core-lambda-policy-2 | Stored Raw As An Access Policy | Implemented | The answer is stored at `_hydrate.policy`, declared `access_policy`, not redacted. | `::TestFunctionReader::test_the_stored_configuration_keeps_the_raw_policy`, `::TestDeclarations` |
| req-aws-core-lambda-policy-3 | Summary Fields | Implemented | `resource_policy_account_ids`, `resource_policy_services`, `resource_policy_wildcard_principal`, `resource_policy_unconditioned` as stated above, over `Allow` statements only, partition-aware; an unreadable document gives no summary. Migration `0061_lambda_resource_policy`. | `::TestSummary` |
| req-aws-core-lambda-policy-4 | No Policy Distinct From Not Read | Implemented | `ResourceNotFoundException` is `absent` through its reviewed outcome row and reads `[]`/`false` on every field; denied, errored or unreadable reads null on every field. | `::TestOutcomeRow`, `::TestFunctionReader` |
| req-aws-core-lambda-policy-5 | Permits Account Edge | Implemented | `PERMITS_ACCOUNT__aws_core` runs from each of the three types to every other account its policy names, keyed as `TRUSTS_ACCOUNT`'s target is; its read is never `complete` for a policy that was not read. | `::TestPermitsAccountEdge` |

### AWS Host And Group Keys
----
RID: `req-aws-core-host-keys`

Status: `Implemented`

computing_core declares generic identities with open type dimensions: `computing_core__host` keyed
`(tap.computing.host_type, stable_id)` and `computing_core__host_group` keyed `(tap.computing.host_group_type,
stable_id)`. Which values AWS uses for those types, and what shape their `stable_id` has, are AWS facts. They live in
aws_core, in `host_keys.py`, and nowhere in computing_core.

#### Status Details

George, 2026-12-10, via atc2 (Q25): "Q25 computing core stays aws agnostic, forever, generic groups can go in there,
but nothnig related to aws. full stop. rip out anything that was accidentally put in, put it in aws core."

computing_core 0.13.3 still carries these conventions; computing_core 0.14.0 removes them. aws_core imports only
generic names from computing_core (`HOST_TYPE`, `HOST_GROUP_TYPE` and their key entries, `OCI_DIGEST`, the
`HostGroup` model), so it ran on both; it then pinned `computing-core-tap>=0.15.0,<0.17` (the package distro key, aws-core-tap#356), and now pins `computing-core-tap>=0.17.0,<0.18` (computing_core's release on tap 0.10; no older release boots on tap 0.10). On 0.14.0 computing_core no longer checks
an AWS group's shape, so aws_core's own check (`-4`) is the only one.

#### Implementation

| convention | dimension | `stable_id` | `name` | built by |
| --- | --- | --- | --- | --- |
| `aws-ec2` | `tap.computing.host_type` | the EC2 instance id as AWS returns it: `i-` then lowercase hex (`AWS_EC2_INSTANCE_ID_PATTERN`) | the instance id | the EC2 collection (`ec2_hosts.py`, `req-aws-collector-ec2-host` in `spec-aws-core-collector-v0.md`) |
| `aws-autoscaling-group` | `tap.computing.host_group_type` | `<account>:<region>:<name>`: the 12-digit account id, the region code (lowercase letters, digits and `-`, no `:`), and the Auto Scaling group's name as written. It splits on its **first two** `:` only, so a name holding `:` is kept whole. AWS makes a group name unique within one account and region, so a collected group's ARN and an instance's own `aws:autoscaling:groupName` tag (read with its account and region) name one group. George chose option b of atc2 Q20 ("re-key ASG groups by `<account>:<region>:<name>` so the tag and a collected ASG are one group", atc2's option text) | the group's own name | `aws_autoscaling_group_stable_id(account, region, name)`; `split_aws_autoscaling_group_stable_id` reads it back |
| `aws-tag` | `tap.computing.host_group_type` | `<Key>=<Value>`, with `%` written `%25` and `=` written `%3D` in the **key only** (`%` first), the value as written: the first literal `=` is the separator, so `team=a` / `web` is `team%3Da=web` and `a=b` / `c` and `a` / `b=c` stay two ids. ONE group across every AWS account (George, Q15: "Q15 recommendation 1, across accounts") | `<Key>=<Value>` as written, unencoded | `aws_tag_group_stable_id(key, value)` |

**Lengths.** No vendor length is assumed (owner ruling on vendor lengths). AWS documents an Auto Scaling group name of
up to 255 characters, a tag key of up to 128 and a tag value of up to 256, so an encoded `aws-tag` id can pass 385
characters once a key's `=` or `%` is encoded. aws_core writes the whole `stable_id`, never cut, into computing_core's
unbounded columns. Only a group's display `name` is clamped (`req-aws-core-host-group-action`, "Names").

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-host-keys-1 | Spelled Once, In aws_core | Implemented | `host_keys` spells `aws-ec2`, `aws-autoscaling-group` and `aws-tag` once; every aws_core writer and test uses those names. An EC2 instance id is `i-` then lowercase hex. | `tests/test_host_keys.py::test_the_conventions_are_spelled_once_here` |
| req-aws-core-host-keys-2 | Auto Scaling Group Key | Implemented | `aws_autoscaling_group_stable_id` builds `<account>:<region>:<name>` and refuses an account that is not 12 digits (empty, short, `aws`), an empty, upper-case or `:`-holding region, and an empty name; `split_aws_autoscaling_group_stable_id` splits on the first two `:` only, so a name holding `:` or a line break round-trips. One name in two accounts or two regions is two ids. The retired ARN form fails the shape check. | `tests/test_host_keys.py::TestAutoScalingGroupStableId` |
| req-aws-core-host-keys-3 | Tag Group Key | Implemented | `aws_tag_group_stable_id` encodes `%` then `=` in the key only and keeps the value raw; an empty key is refused; an id that is not an encoded tag fails the shape check. | `tests/test_host_keys.py::TestAwsTagStableId` |
| req-aws-core-host-keys-4 | The Action Checks Its Own Keys | Implemented | Every group the host groups action plans is checked against aws_core's `GROUP_STABLE_ID_PATTERNS` when it is built; a key in another shape fails the run rather than being written. | `tests/test_host_keys.py::test_the_action_refuses_to_build_a_group_in_another_shape` |
| req-aws-core-host-keys-5 | No AWS Name From computing_core | Implemented | No aws_core module imports, from `tap_plugin.computing_core`, a name beginning `AWS`/`aws`, `HOST_GROUP_TYPES` or `STABLE_ID_PATTERNS`. | George, 2026-12-10, via atc2 (Q25). `tests/test_host_keys.py::test_no_module_imports_an_aws_name_from_computing_core`, `::test_the_guard_catches_an_aws_import` |

### Host Group Action
----
RID: `req-aws-core-host-group-action`

Status: `Implemented`

computing_core has a generic host group (`computing_core__host_group`, keyed `(tap.computing.host_group_type,
stable_id)`) and a membership edge `MEMBER_OF_HOST_GROUP__computing_core` (host -> host group, a reference). A host
profile can describe a group, so a host launched into the group is scored from the group's profile on its first run
(SAV-2, stackarmor-vdr-tap#61, V3). aws_core maps AWS onto that group with one configurable action,
`aws_core:host_groups`. The collector writes no groups.

#### Status Details

Ruled by George on 2026-12-10 (stackarmor_vdr critical path, `handoffs/2026-12-10-stackarmor-vdr/RULING.md`, r6 and
r7), verbatim:

- "Q12: let's make it a configurable action in aws_core"
- "Q15 recommendation 1, across accounts"
- "20: yes - aws:autoscaling:groupName, b re-key, c one setting" (aws-core-tap#347). George chose option a of atc2 Q20
  ("the source is the `aws:autoscaling:groupName` tag on each EC2 instance"), option b ("re-key ASG groups by
  `<account>:<region>:<name>` so the tag and a collected ASG are one group") and option c ("one setting covering both
  sources (`autoscaling_groups: true` means collected membership or the instance tag)"). The quoted option text is
  atc2's, not George's.

Read by atc2 as: Q15a, ONE configurable aws_core action fills every host group from AWS, with each source declared in
its configuration (for example `autoscaling_groups: true`, `tag_keys: [...]`), and nothing is mapped unless it is
declared; Q15b, a tag group (`Key=Value`) is one group across all AWS accounts. The group types themselves
(`aws-autoscaling-group`, `aws-tag`) and their keys are aws_core's own conventions (`req-aws-core-host-keys`) on
computing_core's generic host group (`req-computing-core-host-group`); this requirement is the writer.

#### Implementation

- **The action.** `actions/host_groups.py`, `HostGroupsAction`, registered at `ready()` as `aws_core:host_groups`. It
  reads the grid and writes the grid only: no secret (`NO_SECRETS`), no self-test (`NO_SELF_TEST`), no outbound call,
  no file. It is configurable, so the plugin's bundle seeds no configuration and no schedule: an operator, or a boot
  profile's `configurations` section, creates its configuration, and an operator schedules it
  (`req-tap-cares-runconfig-seed-guard-2`, `req-tap-cares-action-schedule`). Run it after the EC2 and Auto Scaling
  collection it reads. `DEADLINE` is 30 minutes; a run past it is closed `abandoned` and the next run repairs what it
  left. George approved atc2 Q16 (30 minutes), 2026-12-10, RULING.md ("Q16 approved."); to be re-sized from a
  measured run on the X1 proof stack.
- **Configuration.** `CONFIG_SCHEMA` (`host_groups_action.schema.json`, version 1), both settings required and nothing
  else allowed:
  - `autoscaling_groups` (boolean): `true` maps every Auto Scaling group, `false` maps none;
  - `tag_keys` (array of unique non-empty strings, may be empty): the EC2 tag keys that declare groups, matched exactly
    (AWS tag keys are case-sensitive).

  A configuration missing either setting, or naming another, is refused when it is saved. There is no default for
  either: `false` and `[]` are the declarations that map nothing.
- **Where a host comes from.** A membership's host is the one the instance represents,
  `<aws_ec2_instance> REPRESENTS_HOST__aws_core <computing_core__host>` (SAV-3, aws-core-tap#340). An instance with no
  such edge has no membership; the run counts it (`instances_without_host`) and a later run adds the membership once
  the host is written. Its group is still made.
- **Auto Scaling groups** (`autoscaling_groups: true`). One `aws-autoscaling-group` host group per Auto Scaling group,
  keyed `<account>:<region>:<name>` by aws_core's `host_keys.aws_autoscaling_group_stable_id`
  (`req-aws-core-host-keys-2`); `name` is the group's own name. AWS makes a group name unique within one account
  and region, so two sources name the same group, and one setting covers both (Q20c):
  - **(a) a collected Auto Scaling group.** Every `aws_core__aws_autoscaling_auto_scaling_group` on the grid makes its
    group, whether it manages any instance or not; the account, region and name are read from its
    `auto_scaling_group_arn`. A group whose ARN is missing or is not an Auto Scaling group ARN makes no host group and
    is reported (`AUTOSCALING_GROUP_UNKEYED`). Members are the hosts of the instances it manages,
    `<asg> MANAGES_EC2_INSTANCE__aws_core <aws_ec2_instance>`, which the collection writes from the group's
    `Instances[].InstanceId`.
  - **(b) the instance's own tag.** An `aws_core__aws_ec2_instance` whose collected `tags` hold
    `aws:autoscaling:groupName = <name>` (AWS puts it on every instance a group launches) is a member of
    `<account>:<region>:<name>`, the account and region read from the instance's own `aws.account` and `aws.region`
    dimensions, which the collection stamps. This needs no Auto Scaling group collection, so a run whose scope or role
    leaves Auto Scaling out still makes the group.

  An instance both sources name is one membership of one group. A tagged instance whose `aws.account` is missing or is
  not a 12-digit account id, or whose `aws.region` is missing or is not a region code, joins no group from its tag:
  nothing is guessed. The run counts it (`autoscaling_tag_instances_unkeyed`) and names it in a warning
  (`AUTOSCALING_TAG_UNKEYED`, `message_data.entity_ids`). A membership ends only when neither source still gives it.
- **Re-keyed, not migrated.** A group keyed by its ARN under v0.10.7 is not rewritten (pre-users: the grid is reloaded
  rather than migrated, ruled 2026-11-13). It is still an `aws-autoscaling-group` group this action owns, so on the
  next run its memberships end, the host joins the `<account>:<region>:<name>` group, and the old node is kept empty
  (`-8`). A profile on the old node must be re-pointed by the operator.
- **Tag groups** (each key in `tag_keys`). One `aws-tag` host group per `Key=Value` an `aws_core__aws_ec2_instance`
  carries in its collected `tags` (the flat `{key: value}` map, `req-aws-core-fields-4`) for a declared key. ONE group
  across every AWS account: the account is never in the key, so `env=prod` in two accounts is one group (Q15b).
  `stable_id` is `<Key>=<Value>` with `%` written `%25` and `=` written `%3D` in the KEY only, the value raw, built by
  aws_core's `host_keys.aws_tag_group_stable_id` (`req-aws-core-host-keys-3`; `team=a` / `web` is `team%3Da=web`); `name` is
  `<Key>=<Value>` as written (`team=a=web`). Members are the hosts of the instances carrying that pair. An empty
  value is a value (`Key=`).
- **Names.** A group's `name`, and the batch envelope's, is cut to the shorter of the host group's `name` column and
  `Entity.name` (`clamp_to_fields`): a tag key and value together can run past 255 characters. `stable_id` is kept
  whole.
- **What it writes.** One GRIFT batch per run holding the difference between what the declared sources say and what
  the grid holds: a group not yet on the grid is named by a batch ref with its natural key and found or created; a
  group already held is not rewritten; a membership already held is left as it is; a new one is written; a held one
  the sources no longer give is removed in the batch's `deletes` section, reason `dropped_from_observation`, carrying
  the `entity_expected_version` read (`req-tap-cares-action-writes-5`). A run over an unchanged grid writes nothing.
- **Stale memberships end on the next run** (SAV-2 V5). Core retires nothing on an action's behalf
  (`req-tap-cares-action-writes-3`), and the action actor holds no `grid.reconcile`, so edge authority is not
  available to it. The action removes by name what it no longer asserts: a host whose instance left its Auto Scaling
  group and no longer carries its `aws:autoscaling:groupName` tag, an instance whose declared tag was removed or changed value (it moves to the new value's group), a group no
  longer on the grid, a key taken out of `tag_keys`, and every Auto Scaling group membership when `autoscaling_groups`
  is turned off. A host or instance retired from the grid takes its edges with it.
- **Group nodes are kept.** The action never removes a host group. A profile attaches to its group
  (stackarmor_vdr's `PROFILES_HOST_GROUP`, SAV-2); removing a group while its Auto Scaling group is scaled to zero, or
  while its instances are being replaced, would end the profile's edge, and the next host launched into it would be
  scored with no profile. An empty group holds no membership, so nothing is scored from it. Removing a group that is
  no longer wanted is an operator's delete. The platform supports either: an action may remove a node by naming it in
  `deletes`; keeping them is this requirement's choice.
- **What it owns** (atc2, 2026-12-10, Q-HG3, accepted). aws_core is the sole writer of the `aws-autoscaling-group`
  and `aws-tag` host group types, and this action owns every membership into a group of either type, whoever is
  recorded as having written it: no other component, in aws_core or elsewhere, writes those groups or their
  memberships. The membership edge carries no properties, so it cannot be marked with the configuration that wrote it
  (`req-tap-cares-action-writes`, "An action knows which persistent results are its own"); ownership is by group type.
- **One configuration** (atc2, 2026-12-10, Q-HG2, accepted). One configuration declares both sources. Two would each
  remove the other's memberships, so a run refuses (fails, writing nothing) while the action has more than one live
  configuration, and its run record names this configuration and every other live one. Neither overlap within nor
  across configurations is allowed.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-host-group-action-1 | Nothing Unless Declared | Implemented | Both settings are required and no other is allowed: a configuration missing either, naming another, or naming an empty key is refused at save. `autoscaling_groups: false` with `tag_keys: []` writes no group and no membership. | `tests/test_host_group_action.py::test_a_missing_or_unknown_setting_is_refused`, `::test_nothing_declared_writes_nothing` |
| req-aws-core-host-group-action-2 | Auto Scaling Groups | Implemented | With `autoscaling_groups: true` each collected Auto Scaling group is one `aws-autoscaling-group` host group, `stable_id` `<account>:<region>:<name>` read from its ARN and `name` its own name, holding the hosts of the instances it manages. | `::test_an_autoscaling_group_is_a_host_group_holding_the_hosts_of_its_instances` |
| req-aws-core-host-group-action-3 | Tag Groups Across Accounts | Implemented | Each declared key's `Key=Value` is ONE `aws-tag` host group whatever account its instances are in; an undeclared key makes none. | `::test_a_tag_group_spans_accounts_as_one_group` |
| req-aws-core-host-group-action-4 | The Tag Group's Key | Implemented | `stable_id` percent-encodes `%` and `=` in the key only, the value raw; `name` is `Key=Value` unencoded. | `::test_a_key_holding_equals_or_percent_is_encoded_in_the_id_and_written_as_is_in_the_name` |
| req-aws-core-host-group-action-5 | Hosts Through REPRESENTS_HOST | Implemented | A membership's host is the instance's `REPRESENTS_HOST__aws_core` target; an instance with none has no membership and is counted, and its group is still made. | `::test_an_instance_with_no_host_yet_makes_its_group_and_no_membership`, `::test_an_autoscaling_group_is_a_host_group_holding_the_hosts_of_its_instances` |
| req-aws-core-host-group-action-6 | Stale Memberships End | Implemented | On the next run no membership remains that the declared sources no longer give: a removed or changed tag, a host that left its Auto Scaling group, a key taken out of `tag_keys`, `autoscaling_groups` turned off (SAV-2 V5). | `::test_a_removed_or_changed_tag_and_a_host_leaving_its_group_end_the_membership_on_the_next_run`, `::test_a_source_turned_off_or_a_key_taken_out_ends_its_memberships` |
| req-aws-core-host-group-action-7 | The Difference, Conditionally | Implemented | A run writes only the difference; each removal carries the version read; a second run over an unchanged grid changes no group or membership. | `::test_a_second_run_over_an_unchanged_grid_changes_nothing`, `::test_a_removed_or_changed_tag_and_a_host_leaving_its_group_end_the_membership_on_the_next_run` |
| req-aws-core-host-group-action-8 | Group Nodes Kept | Implemented | A host group left with no members is not removed by the action. | `::test_a_removed_or_changed_tag_and_a_host_leaving_its_group_end_the_membership_on_the_next_run` |
| req-aws-core-host-group-action-9 | One Configuration | Implemented | A run fails, writing nothing, while the action has more than one live configuration; its failure names both configurations. atc2, 2026-12-10, Q-HG2. | `::test_a_run_refuses_while_the_action_has_a_second_configuration` |
| req-aws-core-host-group-action-10 | The Collector Writes No Groups | Implemented | The boto3 collector writes no host group and no membership; only the action does. | `::test_the_collector_writes_no_host_group` |
| req-aws-core-host-group-action-11 | The Instance's Own Auto Scaling Tag | Implemented | With `autoscaling_groups: true`, an instance whose tags hold `aws:autoscaling:groupName = <name>` is a member of the group `<account>:<region>:<name>`, read with its own `aws.account` and `aws.region`, with no Auto Scaling group collected (V1); a collected group naming the same account, region and name is the same group, holding the host once (V2); one name in two accounts, or two regions of one account, is two groups (V3); a new instance launched into a held group joins that same node on its first run from the tag alone (V5); a name holding `:` is kept whole. With `autoscaling_groups: false` the tag makes no group. | George chose options a and c of atc2 Q20, aws-core-tap#347. `::test_v1_the_tag_alone_makes_the_group_keyed_account_region_name`, `::test_v2_a_collected_group_and_the_tag_are_one_group_holding_the_host_once`, `::test_v3_one_name_in_two_accounts_or_two_regions_is_two_groups`, `::test_v5_a_new_instance_joins_the_held_group_on_its_first_run_from_the_tag_alone`, `::test_a_group_name_holding_colons_is_kept_whole`, `::test_the_tag_is_read_only_when_autoscaling_groups_is_declared` |
| req-aws-core-host-group-action-12 | Membership Ends When Both Sources Stop | Implemented | A membership both sources give survives the loss of either one; it ends on the next run only when the tag is gone and no collected group manages the instance, and the group node remains (V4). | `::test_v4_the_membership_ends_only_when_both_sources_stop` |
| req-aws-core-host-group-action-13 | Unreadable Account Or Region Is Counted | Implemented | A tagged instance whose `aws.account` or `aws.region` is missing or malformed joins no group from its tag; the run counts it (`autoscaling_tag_instances_unkeyed`) and names its entity id in an `AUTOSCALING_TAG_UNKEYED` warning (V6). | `::test_v6_a_tagged_instance_whose_account_or_region_cannot_be_read_joins_no_group_and_is_counted` |
| req-aws-core-host-group-action-14 | Re-Keyed, Not Migrated | Implemented | A group keyed by its ARN under v0.10.7 loses its memberships on the next run and is kept as an empty node; its hosts join the `<account>:<region>:<name>` group. | George chose option b of atc2 Q20. `::test_an_arn_keyed_group_is_re_keyed_not_migrated` |
