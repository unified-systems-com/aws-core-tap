# AWS Core Secrets Specification (v0)

## Philosophy

The `tap_cares` secrets subsystem owns the *mechanics* of secret handling —
file discovery, the in-process registry, `resolve_secret`, the
`require_secret_kind` validation harness, redaction, and string-keyed kind
dispatch — and is deliberately kind-agnostic
(`tap_cares` `req-tap-cares-secrets-consumer-kinds`).

The *shape* of a given secret kind's `data` — which fields exist, which are
required, and the JSON Schema it validates against — is owned by the consuming
plugin or collector, not by `tap_cares`. This spec is the canonical owner of
the AWS credential kind(s) consumed by `aws_core` collectors. It is the first
concrete instance of the consumer-owned-shape contract.

`aws_core` supplies its schema to the subsystem at the consumer boundary via
`require_secret_kind(secret, "aws_static_access_key", data_schema=<aws_core schema>)`;
`tap_cares` enumerates none of these fields. The boto3 collector also declares both kinds
to core as its `SECRET_KINDS`, so core validates the envelope a run configuration names
against the same schema at save and at run start (`req-tap-cares-runconfig-credential`).

**The envelope holds the credential and what a liveness check needs, nothing else**
(core's destination rule, `req-tap-cares-runconfig-credential`; owner ruling 2026-12-03,
cares-config Q48). For AWS that is the credential itself, its `partition` (only the STS of
the partition a credential lives in can say whether it authenticates) and
`use_fips_endpoint` (which host the call goes to); on the assumed-role kind also the
External ID. Everything a run does once authenticated is a setting of the boto3
collector's run configuration (`spec-aws-core-collector-v0.md`,
`req-aws-collector-run-configuration`): the regions, the role to assume and for how long,
the expected account, the selection, the findings trims, the compliance projections and
credential-report generation. Until v0.10.x those keys rode the envelope because the
collector had no configuration; an envelope that still carries one is refused, naming the
key, never read and never ignored (`req-aws-core-secret-moved-settings`).

## Requirements

| RID | Name | Status | Notes |
| --- | --- | :---: | --- |
| req-aws-core-secret-aws-static | [AWS Static Access Key Kind](#aws-static-access-key-kind) | Approved for Development | `aws_static_access_key` `data` shape + region scope; relocated from `req-tap-cares-secrets-aws-static` |
| req-aws-core-secret-aws-assumed-role | [AWS Assumed-Role Kind (cross-account)](#aws-assumed-role-kind-cross-account) | Proposed | `aws_assumed_role` `data` shape; STS AssumeRole + mandatory External ID for cross-account read-only collection; supersedes the deferral in `req-aws-core-secret-aws-static-3` |
| req-aws-core-secret-moved-settings | [Run Settings Leave The Envelope](#run-settings-leave-the-envelope) | Proposed | Every key that tells a run what to do is a run-configuration setting; an envelope carrying one is refused by name |
| req-aws-core-secret-member-fanout | [Member Fan-Out Settings](#member-fan-out-settings) | Proposed | The run configuration's `member_fanout` (role name, exclude list, cap, account concurrency, session duration) and the envelope's `member_external_id`; consumed by `req-aws-collector-fanout` |
| req-aws-core-secret-selection | [Collection Selection Settings](#collection-selection-settings) | Proposed | `include_types`, `exclude_types` and `accounts_allowed`: which types and which accounts a run collects; run-configuration settings since the collector became configurable (`req-aws-collector-run-configuration`); consumed by `req-aws-collector-selection` |
| req-aws-core-secret-findings-settings | [Findings Settings](#findings-settings) | Proposed | Run-configuration settings (`req-aws-collector-run-configuration`) that trim what the findings readers collect, each declared every time: `inspector_compliance_findings` (project Inspector rows into compliance_core), `ssm_compliance_findings` (project the SSM patch state into compliance_core, its own switch), `inspector_finding_types` (down-select Inspector's finding types), `findings_max_per_region` and `findings_read_budget_seconds` (limit the findings reads); consumed by `req-aws-landing-zone-inspector`, `req-aws-landing-zone-findings-3` and `req-aws-core-ssm-compliance` |
| req-aws-core-secret-credential-report | [Credential Report Setting](#credential-report-setting) | Implemented | `generate_credential_report`, a run-configuration setting declared every time (`req-aws-collector-run-configuration`): when true the run calls `iam:GenerateCredentialReport` before reading the report, the one state-changing call aws_core makes; consumed by `req-aws-core-iam-credentials` |

## AWS Static Access Key Kind
----
RID: `req-aws-core-secret-aws-static`

Status: `Approved for Development`

The first AWS collector credential mode is static AWS access keys. The
`aws_static_access_key` secret kind carries:

- `kind`: `aws_static_access_key`
- `data.access_key_id` — required
- `data.secret_access_key` — required
- optional `data.session_token`
- `data.partition` — required: `aws` or `aws-us-gov`, the partition the key lives in
- optional `data.use_fips_endpoint` — true, false, or absent to defer to
  `AWS_USE_FIPS_ENDPOINT` and the shared AWS config (`req-aws-collector-partition`)

`data.partition` and `data.use_fips_endpoint` stay with the credential because a
liveness check cannot work without them: a GovCloud key is unknown to commercial
STS and the reverse, and the FIPS choice decides the host the check is sent to.
The self-test calls STS in the partition's home region (`credentials.liveness_region`),
so the envelope alone decides where the credential goes. The regions a run reads
are the run configuration's `regions`, which must all be in this partition
(`req-aws-collector-regions-5`).

`aws_core` owns the JSON Schema for this `data` shape and applies it
consumer-side via `require_secret_kind(..., data_schema=...)`
(`tap_cares` `req-tap-cares-secrets-validation`). A missing or malformed
secret fails the run visibly with a structured, redacted error
(`tap_cares` `req-tap-cares-secrets-redaction-3`); secret material is never
logged and the collector capability is never disabled by a bad secret.

Assume-role support is no longer deferred: the samsite next-iteration app runs
in a **separate AWS account**, which is the concrete collector need that lifts
the deferral. Cross-account collection is specified by
[`req-aws-core-secret-aws-assumed-role`](#aws-assumed-role-kind-cross-account)
(the `aws_assumed_role` kind). Other credential modes (e.g. keyless/ambient
base identity, web-identity/OIDC) remain backlog until a collector needs them.

#### Lineage

This requirement was relocated from `tap_cares` `req-tap-cares-secrets-aws-static`
(and its ACIDs `-1`..`-4`) when the subsystem/shape ownership boundary was
made explicit: the AWS credential *shape* belongs to `aws_core`, not the
generic secrets subsystem. The `tap_cares` requirement is now the generic
`req-tap-cares-secrets-consumer-kinds`, which links here as its reference
example.

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-aws-static-1 | Static Key First | Approved for Development | The first AWS collector credential mode is static access keys (`access_key_id` + `secret_access_key`, optional `session_token`). | Was `req-tap-cares-secrets-aws-static-1`. |
| req-aws-core-secret-aws-static-2 | aws_core Owns The Schema | Approved for Development | `aws_core` defines the `data` JSON Schema and validates consumer-side via `require_secret_kind(..., data_schema=...)`. | Was `req-tap-cares-secrets-aws-static-2`; built in the source-driver increment. |
| req-aws-core-secret-aws-static-3 | Assume Role Deferred | Superseded | Deferral lifted by the samsite cross-account need; assume-role is now specified by `req-aws-core-secret-aws-assumed-role`. | Was `req-tap-cares-secrets-aws-static-3`; Backlog → Superseded. |
| req-aws-core-secret-aws-static-4 | Region Scope Carried | Superseded | The region scope is the run configuration's `regions` (`req-aws-collector-run-configuration`, `req-aws-collector-regions-5`); the kind refuses `data.region` and `data.regions_allowed` by name (`req-aws-core-secret-moved-settings`). | Was `req-tap-cares-secrets-aws-static-4`. Superseded when the collector became configurable. |
| req-aws-core-secret-aws-static-6 | Partition Carried | Proposed | The kind requires `data.partition` (`aws` or `aws-us-gov`) and accepts optional boolean `data.use_fips_endpoint`; an envelope without a partition is refused at validation. The self-test's STS call goes to that partition's home region. | The liveness check's host (owner ruling 2026-12-03, cares-config Q48). `tests/test_run_configuration.py`, `tests/test_govcloud.py`. |
| req-aws-core-secret-aws-static-5 | Assert-On-Land | Approved for Development | The run configuration's `expected_account_id` applies to runs on this kind as on the assumed-role kind; if set, the account resolved by `GetCallerIdentity` must equal it or the run fails visibly. | Mirrors `req-aws-core-secret-aws-assumed-role-4`. The enforcement was already kind-agnostic (`account_mismatch_error` reads `data` without consulting `kind`, and both call sites invoke it unconditionally); only the strict `additionalProperties: false` schema withheld the field, so an operator declaring it got a validation failure instead of a guard. Catches keys belonging to a different account than declared — which otherwise collects a real but *wrong* system and reports success. |

## AWS Assumed-Role Kind (cross-account)
----
RID: `req-aws-core-secret-aws-assumed-role`

Status: `Proposed`

The second AWS collector credential mode is **cross-account role assumption**.
It exists because the collector must reach a *running service in an AWS account
we do not own* (the samsite next-iteration app in a partner account). Handing
long-lived keys across an account boundary is the anti-pattern this mode
forecloses: instead the partner (the account owner) creates a read-only IAM
**role**, and the collector assumes it via STS to obtain **short-lived**
credentials scoped to that account.

This is the industry-standard third-party-access pattern (Datadog, Wiz, Prowler,
Steampipe all onboard this way). The three guards it composes:

1. **A dedicated collector principal** in *our* account whose only privilege is
   `sts:AssumeRole` on the partner's role ARN — so the base credential is
   near-worthless if leaked (it can mint nothing but a read-only session the
   partner controls).
2. **An External ID** — a shared secret the partner's trust policy requires via
   `sts:ExternalId`. It defeats the confused-deputy problem: only a caller who
   knows the agreed ID can assume the role, so the partner cannot be tricked
   into lending its account to another of our tenants. For cross-account /
   cross-org access it is **mandatory here**, not optional (see ACID `-2`).
3. **A least-privilege, read-only grant** — the partner attaches AWS-managed
   `SecurityAudit` (config/metadata read, no data-plane object reads), which the
   partner can inspect before accepting.

The `aws_assumed_role` secret kind carries:

- `kind`: `aws_assumed_role`
- `data.external_id` — required; the confused-deputy guard (see `-2`)
- `data.base` — required (this increment); the base identity used to *call*
  `AssumeRole`: `{ access_key_id, secret_access_key, session_token? }`. A
  keyless/ambient base (instance/task role, web-identity) is a declared future
  branch, deferred until the collector runs on AWS compute.
- `data.partition` — required, and optional `data.use_fips_endpoint`, exactly as
  on the static kind (`req-aws-core-secret-aws-static-6`)

The role itself and how long to hold it are the run configuration's
`access.role_arn` and `access.duration_seconds` (`access.mode: assume_role`,
`req-aws-collector-run-configuration`), with `expected_account_id` beside them:
`sts:GetCallerIdentity` on the base credential proves the envelope alive without a
role. The External ID stays here: it is the credential half of the trust the role's
owner granted, held as secret material and never logged. Every `RoleSessionName`
names the run, or the self-test's job, that assumed the role (`-5`); it is not a
setting.

`aws_core` owns this `data` JSON Schema and validates it consumer-side via
`require_secret_kind(secret, "aws_assumed_role", data_schema=...)` exactly as the
static kind does. A missing/malformed secret — including a missing `external_id`
— fails the run visibly with a structured, redacted error; secret material
(including `base` credentials and the external ID) is never logged.

Collector semantics live in `spec-aws-core-collector-v0.md`
(`req-aws-collector-credentials`): build a base session from `data.base` →
attach the audit ledger to it → `sts:AssumeRole(RoleArn, ExternalId,
RoleSessionName, DurationSeconds?)` → build the working session from the returned
short-lived credentials → run the existing `GetCallerIdentity` reachability
probe, now doubling as the assert-on-land check. The `AssumeRole` call is itself
captured by the run ledger (`req-aws-collector-audit-ledger`).

#### Operator handoff (the partner-side bootstrap)

Correctness of the *trust* side is ours, not the partner's: the External-ID
condition, the trust principal, and the read-only scope are security-sensitive
and easy to fumble in the console. So `aws_core` ships the grant as a
**declarative, reviewable, committed artifact** the partner merely runs — the
open-source analog of the vendor onboarding wizard:

- a canonical **CloudFormation template** (role + External-ID trust condition +
  `SecurityAudit`), launched via a console deep-link with parameters pre-filled;
  the stack **Outputs the Role ARN**, and deleting the stack is the clean
  uninstall/revoke;
- an equivalent **Terraform module** for partners already on IaC;
- a short **one-pager** carrying the minted External ID, the launch link, a
  "what am I granting?" summary, and the "send us the Role ARN" step.

**We** mint the External ID (per-partner, never partner-chosen) and hand the
partner our collector principal ARN; the partner returns the Role ARN + target
account id + region(s), which populate the `aws_assumed_role` secret.

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-aws-assumed-role-1 | Assume-Role Mode | Proposed | The `aws_assumed_role` kind assumes a target-account role via STS and collects with the returned short-lived credentials. | Coexists with `aws_static_access_key`; additive. |
| req-aws-core-secret-aws-assumed-role-2 | External ID Mandatory | Proposed | `data.external_id` is required for this kind; a secret lacking it fails validation and the run never calls `AssumeRole` without the confused-deputy guard. | Cheap foundational security edge; stricter than a generic optional external id. |
| req-aws-core-secret-aws-assumed-role-3 | Explicit Base Identity | Proposed | This increment requires a static `data.base` credential set to call `AssumeRole`; keyless/ambient base is a declared future branch. | Validated consumer-side; keeps the base identity legible, not implicit. |
| req-aws-core-secret-aws-assumed-role-4 | Assert-On-Land | Proposed | If the run configuration's `expected_account_id` is set, the post-assume `GetCallerIdentity` account must equal it or the run fails visibly. | Reuses the existing STS probe; catches a misconfigured/misrouted role. |
| req-aws-core-secret-aws-assumed-role-5 | Session-Name Legibility | Proposed | The `RoleSessionName` carries a run-identifying value into the target account's CloudTrail: `tap-aws-core-<job id>` for a run and for a self-test, `tap-aws-core-falsify-<lifecycle batch id>` for a falsifier; there is no default and no setting. | AI/audit legibility on the partner side; partner can trace every call to a run. |
| req-aws-core-secret-aws-assumed-role-6 | Audited Assume | Proposed | The `AssumeRole` call is captured by the per-run audit ledger. | Ledger attaches to the base session before the STS call. |
| req-aws-core-secret-aws-assumed-role-7 | Least-Privilege Grant Artifact | Proposed | The committed handoff artifacts request AWS-managed `SecurityAudit` (read-only config) and a trust policy naming a specific collector principal + the External ID; broader `ReadOnlyAccess` is opt-in, named where used. | Honest-risk: names what is deliberately granted vs. left out. |

#### Lineage

This requirement lifts the deferral recorded in
`req-aws-core-secret-aws-static-3` (Assume Role Deferred → Superseded). The
concrete collector need is the samsite next-iteration app running in a separate
AWS account.

## Run Settings Leave The Envelope
----
RID: `req-aws-core-secret-moved-settings`

Status: `Proposed`

Owner ruling 2026-12-03 (cares-config Q48): the envelope holds the credential and what a liveness check needs to
reach the destination (host, scheme, TLS), and every other setting is the run configuration's. Through v0.10.x the
boto3 collector had no configuration, so these keys rode both kinds' `data`; they are settings of
`req-aws-collector-run-configuration` now, or gone:

`region`, `regions_allowed` (now the one required list `regions`), `role_arn` and `duration_seconds` (now under
`access`), `expected_account_id`, `include_types`, `exclude_types`, `accounts_allowed`, `findings_max_per_region`,
`findings_read_budget_seconds`, `inspector_finding_types`, `inspector_compliance_findings`,
`ssm_compliance_findings`, `generate_credential_report`; and `role_session_name` (every AssumeRole names its run)
and `retire_within_selection` (not accepted until core honours it), which are not settings.

An envelope carrying any of them is refused, naming every such key and never its value, before anything reads the
envelope: by `resolve_aws_secret` (a `SecretValidationError`, so a run ends `SECRET_UNUSABLE` and a self-test fails
`AWS_SECRET_VALID`), and by each kind's schema, which names every moved key with a schema no value satisfies, so
core's own envelope check at run start (`SECRET_KINDS`, `req-tap-cares-runconfig-credential-2`) refuses it at that
key's path. Nothing falls back from the configuration to the envelope.

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-moved-settings-1 | Refused By Name | Proposed | An envelope of either kind carrying any key above is refused at resolution, the error naming the key and not its value, and a run of it writes nothing. | `tests/test_run_configuration.py`. |
| req-aws-core-secret-moved-settings-2 | Refused By Core Too | Proposed | Each kind's schema fails an envelope carrying a moved key at that key's own path. | `tests/test_run_configuration.py::test_the_kind_schemas_refuse_each_moved_key_at_its_own_path`. |
| req-aws-core-secret-moved-settings-3 | No Fallback | Proposed | No setting is read from the envelope: a run whose configuration lacks a setting is refused by the settings schema even when an envelope carries it. | |

## Member Fan-Out Settings
----
RID: `req-aws-core-secret-member-fanout`

Status: `Proposed`

The data shape behind `req-aws-collector-fanout` (`spec-aws-core-collector-v0.md`). Ruling
(George, 2026-09-30): the first GovCloud run uses static access keys for a read-only IAM user in the
GovCloud organization's **management account**. So fan-out rides the existing
`aws_static_access_key` kind as an optional block. It is not a third kind, and the base is not an
assumed role.

Amended 2026-12-05 (aws-parallel, PR# 333 - aws-core-tap). Run settings left the envelope on 2026-12-02
(`req-aws-core-secret-moved-settings`), and the fan-out settings follow them. The envelope carries one fan-out key;
everything else is the run configuration's `member_fanout` setting (`req-aws-collector-run-configuration`).

**In the envelope.** The `aws_static_access_key` kind gains one optional key:

- `data.member_external_id` — the External ID every member role's trust demands (ruling 2026-10-01). It stays in the
  envelope because it is the confused-deputy secret, as the assumed-role kind's `external_id` is. One value serves
  every member, because one baseline deploys the role everywhere. A run whose configuration sets `member_fanout` on
  an envelope without it is refused before any `AssumeRole`.

**Who can widen a run to the organization.** Moving these settings to the run configuration does not let whoever can
write a run configuration reach further than the credential's operator allowed. Three things the configuration
cannot change bound it:

- the envelope, under the operator's file-system control: fan-out runs only when it carries `member_external_id`,
  so an operator who has not placed one has not opted the credential into fan-out (`-7`);
- the caller policy: the base principal may assume only `role/<member_role_name>`, by its exact name, inside the
  organization (`req-aws-collector-fanout-19`), so a configuration naming another role is denied by IAM;
- the member role's trust: only the collector's principal, only with the External ID (`req-aws-collector-fanout-12`).

What a configuration writer does choose is the scope within that: which members, how many at once, and how long a
session lasts. Writing a run configuration needs `cares.configure` (`req-tap-cares-runconfig-capabilities`).

**In the run configuration.** `member_fanout` is required, and null means today's single-account run. When it is set:

- `member_role_name` — required. A plain IAM role **name**, matching `^[A-Za-z0-9_+=,.@-]{1,64}$`, the ASCII set IAM
  documents for role names. The committed CloudFormation template uses `^[\w+=,.@-]{1,64}$`
  (`cross-account-role.yaml:70`); `\w` matches non-ASCII letters in Python's regex engine, which the repository's
  JSON Schema validation uses, so the template, the schema and the tests all move to the explicit ASCII class, never
  an ARN and never a path. The member role is deployed at the root path `/`, so the ARN the collector builds,
  `…:role/<member_role_name>`, is the role's real ARN. A role under a non-root path is not supported here; supporting
  one needs a separate `member_role_path` field and template parameter, and is Future. The collector builds the ARN
  from the run's resolved partition and each member's id, so a configuration cannot carry a wrong-partition ARN. It
  names the dedicated read-only member role (`req-aws-collector-fanout`, ruling 2026-10-01). No default: the roles a
  member has by default (`OrganizationAccountAccessRole`, `AWSControlTowerExecution`) are administrator roles, and
  the collector never assumes one silently.
- `exclude_account_ids` — a non-empty array of 12-digit ids never assumed into (for example a break-glass account),
  or null. Each one is reported as `skipped: excluded`. This is a scope control, not a security boundary: the base
  credential's AssumeRole grant (`req-aws-collector-fanout-19`) still names every account. An account that must be
  unreachable is kept out of the member-role deployment, and where the operator wants a belt-and-braces guard the
  caller policy adds an explicit `Deny sts:AssumeRole` on each excluded account's member-role ARN; the handoff
  template generates that deny from this list.
- `max_member_accounts` — required integer ≥ 1. A larger organization refuses fan-out; it never collects a silent
  prefix.
- `account_concurrency` — required integer ≥ 1: the most member accounts collected at once
  (`req-aws-collector-fanout`, Bounds and concurrency).
- `duration_seconds` — 900 to 43200, or null for AWS's one hour, as `access.duration_seconds` is. Every member
  session is named for its run, as every AssumeRole is.

The base keys' own `expected_account_id` (`req-aws-core-secret-aws-static-5`) still asserts the
**management** account. Each member is asserted against its own id by the collector
(`req-aws-collector-fanout-3`), never against a value in the secret.

The committed handoff artifacts (`collectors/boto3_collector/handoff/`) are commercial-only today.
The CFN parameter pattern and the managed-policy ARN are `arn:aws:` literals (`cross-account-role.yaml:51,103`,
`cross-account-role.tf:72`, `collector-principal-policy.json:9`). Fixing them is in scope for the
fan-out step (`req-aws-collector-fanout-13`; ruling 2026-10-01). The member-role artifact is a
StackSet- or Terraform-deployable role, deployed per account by the account baseline (an
organization StackSet or the Gruntwork account baseline). Unlike the existing cross-account role, it
attaches no AWS-managed policy: its only permissions are the repo-owned, generated
`member-read-policy.json` (`req-aws-collector-fanout-17`). It uses `${AWS::Partition}` /
`data.aws_partition`, so it is correct in `aws-us-gov` on first use.

### Base credential blast radius

**The risk.** Fan-out turns one long-lived access key, for a read-only IAM user in the management
account, into read access to every member account: whoever holds the key can assume the member
role in each of them. The role is read-only, but it reads configuration across the whole
organization. So one leaked key exposes the organization's full configuration, not one
account's. Static keys do not expire on their own, and the 2026-09-30 ruling chose them for the
first GovCloud run.

**Already in place.** The member role trusts only the collector's one management-account principal,
and only with the External ID (`req-aws-collector-fanout-12`, `-7` below).

**Open decision (pending maintainer, Q118).** This block is not normative. Nothing in it is a
requirement or an acceptance criterion until it is ruled. A ruling turns the chosen items into
criteria, with their secret and template inputs defined. The candidates are:

- **Enforced key rotation:** a declared maximum key age, checked by `self_test` against the key's
  `CreateDate` (`iam:ListAccessKeys` on the collector's own user), failing past the limit. Needs a
  new secret field for the maximum age.
- **A network condition on the member-role trust:** `aws:SourceIp` or `aws:SourceVpc` limiting
  `sts:AssumeRole` to where the collector runs. Needs a template parameter for the range or VPC.
- **Short-lived credentials, as a target state:** replace the static key with IAM Roles Anywhere or
  OIDC / workload-identity federation, so no long-lived secret exists to leak. The first fan-out
  implementation stays on `aws_static_access_key` (ruling 2026-09-30). This is a direction for a
  later credential kind, not a requirement on this one.

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-member-fanout-1 | Optional, Additive | Proposed | A configuration whose `member_fanout` is null runs exactly as a single-account run, and an envelope without `member_external_id` validates as before. | Amended 2026-12-05: the settings moved to the run configuration. |
| req-aws-core-secret-member-fanout-2 | Role Name, Never ARN | Proposed | `member_role_name` validates against `^[A-Za-z0-9_+=,.@-]{1,64}$` (ASCII only; never `\w`): a plain role name, so a value containing `/` (a path) or an ARN is refused at validation; every handoff variant deploys the member role at path `/` and validates its role-name input with the same pattern; a test feeds a non-ASCII letter (for example `é`) and asserts the secret schema, every template pattern and the collector all refuse it. | The partition comes from the run, never from the secret. |
| req-aws-core-secret-member-fanout-3 | No Default Role | Proposed | A `member_fanout` without `member_role_name` fails validation; the collector never falls back to `OrganizationAccountAccessRole` or `AWSControlTowerExecution`. | Both are administrator roles. |
| req-aws-core-secret-member-fanout-4 | Cap Required | Proposed | A `member_fanout` without an integer `max_member_accounts` ≥ 1, or without an integer `account_concurrency` ≥ 1, fails validation. | `req-aws-collector-fanout-10`. |
| req-aws-core-secret-member-fanout-5 | Partition-Neutral Member Artifact | Proposed | The member-role handoff artifact uses the deploying partition (`${AWS::Partition}` / `data.aws_partition`) for every ARN, deploys in `aws-us-gov` without edits, and attaches only the repo-owned `member-read-policy.json`, never an AWS-managed policy. | `req-aws-collector-fanout-13`, `-17`; the same templates unified-systems-com/aws-core-tap#51 names. |
| req-aws-core-secret-member-fanout-6 | Redacted | Proposed | `member_external_id` is never logged, matching the assumed-role kind. | |
| req-aws-core-secret-member-fanout-7 | External ID Required | Proposed | A run whose configuration sets `member_fanout` on an envelope without a non-empty `member_external_id` is refused before any `AssumeRole`, and the collector never calls `AssumeRole` into a member without it. | Ruling 2026-10-01; mirrors `req-aws-core-secret-aws-assumed-role-2`. |

## Findings Settings
----
RID: `req-aws-core-secret-findings-settings`

Status: `Proposed`

Ruled by the maintainer on 2026-11-20 (aws-core-tap#261, Q124a, Q125a and b): "our goal is to collect everything by
default and allow people to trim as necessary". These settings trim. They are settings of the boto3 collector's run configuration
(`req-aws-collector-run-configuration`), each required there, so "read everything" is the explicit `null` or `false`
below rather than an absent key:

- `inspector_compliance_findings` — boolean. `false`: no compliance_core node or edge is written
  and compliance_core is not looked for. `true`: the run projects its account's stored Inspector findings into
  compliance_core as its last step, and the self-test checks that compliance_core is installed, at least 0.10.0,
  and carries the types, fields and edges the projection writes
  (`spec-aws-core-landing-zone.md`, `req-aws-landing-zone-inspector-compliance`).
- `ssm_compliance_findings` — boolean, a switch of its own, independent of `inspector_compliance_findings`
  (ruling Q141c, 2026-11-23). `false`: no compliance_core node or edge is written from the SSM patch state
  and compliance_core is not looked for. `true`: the run links its account's stored SSM patches to compliance_core's
  vulnerabilities and writes a neutral finding per exposed (instance, CVE) as its last step, and the self-test makes
  the same compliance_core check (`spec-aws-core-v0.md`, `req-aws-core-ssm-compliance`).
- `inspector_finding_types` — non-empty array of distinct values from `PACKAGE_VULNERABILITY`,
  `CODE_VULNERABILITY` and `NETWORK_REACHABILITY`, or `null` for all three (`req-aws-landing-zone-inspector-7`).
- `findings_max_per_region` — integer, at least 1, or `null` for no limit: every findings read (GuardDuty,
  Security Hub, Access Analyzer, Inspector) runs to its last page. Set, it is the most findings one service writes
  per region per run, shared by that service's reads there, and a read it stops is recorded truncated
  (`req-aws-landing-zone-findings-3`).
- `findings_read_budget_seconds` — integer, at least 1, or `null` for no budget. Set, each findings read
  stops at its next page boundary once it has run that long, and is recorded truncated.

They are scope, not secret material. An envelope that still carries one is refused by name
(`req-aws-core-secret-moved-settings`).

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-findings-settings-1 | Everything, Declared | Proposed | Settings with `null` for the type list, the limit and the budget and `false` for both projections read every finding type, run every read to its end, and write no compliance_core data. | Was "Optional, Everything By Default": absence is no longer a choice (`req-aws-collector-run-configuration-2`). |
| req-aws-core-secret-findings-settings-2 | Required Settings | Proposed | The five keys are required settings of the run configuration; a missing key, a non-boolean toggle, an unknown or repeated finding type, an empty type list, and a limit or budget below 1 are refused at validation. | `tests/test_findings_stubbed.py`, `tests/test_inspector_compliance.py`, `tests/test_ssm_compliance.py`. |

## Credential Report Setting
----
RID: `req-aws-core-secret-credential-report`

Status: `Implemented`

Ruled by the maintainer on 2026-11-23 (aws-core-tap#282, Q143a). The credential report is the only source of the
root user's password and key use (`spec-aws-core-v0.md`, `req-aws-core-iam-credentials`). Reading an existing report
changes nothing; asking AWS to build one does. So generation is an operator's choice, declared in every run configuration
(`req-aws-collector-run-configuration`) beside the findings settings:

- `generate_credential_report` — boolean. `false`: the run reads whatever report exists and never
  calls `GenerateCredentialReport`; no report is recorded on the account as `credential_report_state:
  not_present`, distinct from a report that could not be read (`null`). `true`: the run first calls
  `iam:GenerateCredentialReport` and waits a bounded time (ten polls, two seconds apart) for AWS to finish, then
  reads the report; a denied or failed generation is not fatal, and the run reads whatever report exists.

This is the one written exception to the collector's read-only invariant, and it applies only when the operator
sets the setting. The action is never in the generated read policy: on the least-privilege path (the
`collector-policy-NN.json` documents) the operator who sets the key also attaches
`handoff/gated-generate-credential-report-policy.json` (`spec-aws-core-collector-v0.md`,
`req-aws-collector-iam-policy-2`), so that document gates the call only there. The AWS-managed policies the other
handoff templates attach already grant the action: `SecurityAudit` names `iam:GenerateCredentialReport`, and
`ReadOnlyAccess` covers it with `iam:Generate*`. On that managed-policy path the setting is the only gate: only an
explicit `true` lets the run call `GenerateCredentialReport`. A run with it on says so in its run record
(`CREDENTIAL_REPORT_GENERATION_ON`). It is scope, not secret material.

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-credential-report-1 | Off When False | Implemented | A run whose setting is `false` never calls `GenerateCredentialReport`. | `tests/test_iam_credentials.py::TestCredentialReport`. |
| req-aws-core-secret-credential-report-2 | A Required Setting | Implemented | The run configuration requires the setting; a missing or non-boolean value is refused at validation, and an envelope carrying it is refused by name. | `tests/test_iam_credentials.py::TestOption`. |

## Collection Selection Settings
----
RID: `req-aws-core-secret-selection`

Status: `Proposed`

Requested by George on 2026-11-03 in conversation, for field testing: a run must be narrowable to chosen
types and chosen accounts. The selection rode the credential's `data` until the collector gained a run
configuration; it is three required settings there now (`req-aws-collector-run-configuration`), under the same
names and meanings. Built and tested (`test_boto3_collector_credentials.py`, `test_boto3_collector_selection.py`), not
yet run live, and not ruled as normative.

- `include_types` — non-empty array of type patterns, or `null` for every type.
- `exclude_types` — non-empty array of type patterns, or `null` for none.
- `accounts_allowed` — non-empty array of account references: the accounts the run **collects from**, or `null` for every account the run can reach. It is a collection scope, not a disclosure control: a fan-out run still reads the organization listing and writes its tree (`req-aws-collector-selection`, open questions).
- `retire_within_selection` is not a setting until core honours it (`req-aws-collector-selection-12` and `-13`):
  the settings schema refuses the key, and an envelope carrying it is refused by name. It would permit a selected
  run to state its completeness for what it read (so that what it read can become a retirement candidate).

**Type pattern.** `<service>:<entity>`, both halves required, matching `^[a-z0-9*?-]+:[a-z0-9_*?]+$`, with `*`
and `?` as the only glob characters, allowed in either half (no character classes). `<service>` is the manifest entry's `service`
(`ec2`, `eks`, `elbv2`, `sso-admin`: the botocore service name, which is not always the IAM prefix, for example
`elbv2` against `elasticloadbalancing`). `<entity>` is the entry's `entity_type` with the `aws_core__aws_` prefix
removed (`ec2:vpc`, `eks:eks_cluster`). `ec2:*` selects every EC2 entry, `*:*_policy` every entry whose entity
ends in `_policy`, `*:*` everything. Matching is case-sensitive.

**Account reference.** Either a 12-digit account id, or an ARN. An ARN names an account by its account field
(`arn:<partition>:iam::<account>:role/x`), except an Organizations account ARN
(`arn:<partition>:organizations::<management account>:account/<org id>/<account>`), which names the account in
its last segment. An ARN is refused at validation when it contains a wildcard, has an empty account field (an
S3 bucket ARN), or carries a partition other than the one the run's regions resolve to. Every reference is
normalised to a 12-digit id, de-duplicated and sorted before use.

#### Transition

Done. These keys describe scope, not credentials, and sat in the secret only while the collector had nowhere else to
read them. In the run configuration a selection change takes effect on the next run without a restart, and the
configuration's page shows it; the collector still echoes the effective selection in every run
(`req-aws-collector-selection-9`).

### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-aws-core-secret-selection-1 | No Narrowing, Declared | Proposed | Settings with `null` for the three keys select every type and every account the run can reach. | Was "Optional, Additive". |
| req-aws-core-secret-selection-2 | Settings, Not Envelope | Superseded | The three keys are settings of the run configuration, whatever the envelope's kind; the envelope schemas refuse them by name (`req-aws-core-secret-moved-settings`). | Was "Shared Fragment, Both Kinds". |
| req-aws-core-secret-selection-3 | Pattern Grammar | Proposed | A type pattern that does not match the grammar is refused at validation; an empty `include_types`, `exclude_types` or `accounts_allowed` array is refused. A test feeds a missing colon, an uppercase letter, a character class and an empty array, and asserts `*:*`, `*:*_policy`, `e*:vpc` and `ec2:vpc` all validate. | A typo must fail where the operator can see it. |
| req-aws-core-secret-selection-4 | Account Forms | Proposed | An id of 12 digits and an ARN naming an account validate and normalise to the same id; an ARN with a wildcard, an empty account field or another partition is refused; duplicates collapse. | A test covers an IAM role ARN, an Organizations account ARN and an S3 ARN. |
| req-aws-core-secret-selection-5 | No Contradiction With The Assertion | Proposed | When `expected_account_id` is also set, it must be in the normalised `accounts_allowed`, or the self-test and the run refuse the configuration. | Two statements about the same scope that disagree are an error, not a precedence rule. |
| req-aws-core-secret-selection-6 | Not Logged As Credential | Proposed | The four keys are scope, not secret material: they are echoed in the run record (`req-aws-collector-selection-9`). The credential values beside them stay redacted as before. | |
| req-aws-core-secret-selection-7 | Retire Flag | Proposed | `retire_within_selection` is not accepted anywhere until core honours it (`req-aws-collector-selection-13`): the settings schema refuses the key, and an envelope carrying it is refused by name, so there is no case where it is accepted and ignored. | Names what it does: it is not `retire`. Authority, budget and a falsifier are still required (`spec-grid-reconcile.md`). |
