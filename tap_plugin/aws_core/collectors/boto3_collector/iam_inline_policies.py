"""IAM inline policies: every user's, role's and group's inline policies in one walk; and a group's members
(aws-core-tap#358).

Spec: ``specs/spec-aws-core-v0.md`` (``req-aws-core-iam-policy-documents``).

An inline policy is embedded in exactly one principal. Each is its own node type, ``aws_iam_inline_policy``, keyed by
the principal's ARN and the policy name, and contained by its principal through ``HOLDS_INLINE_POLICY`` (ruled on
aws-core-tap#358). :func:`walk_inline_policies` lists the account's users, roles and groups once, then, per principal,
its policy names (``ListUserPolicies``, ``ListRolePolicies``, ``ListGroupPolicies``, each read to its last page) and
each policy's document (``GetUserPolicy``, ``GetRolePolicy``, ``GetGroupPolicy``, a hydrate op). The calls are the
per-principal List/Get pairs, never ``GetAccountAuthorizationDetails`` (ruling (c) on aws-core-tap#358).

**Completeness.** Every principal's listing is recorded after import as a completeness surface for
``HOLDS_INLINE_POLICY``, the principal node as the subject (``req-aws-core-contained-type-triple``). A principal with
no inline policy is complete and empty; a denied, failed or short listing is incomplete with its reason and
contributes no items, so a principal whose listing could not be read never reads as "no inline policies". A document
whose ``Get`` was denied or failed leaves the node with ``policy_document`` ``None`` and its hydrate slot saying why;
the listing still named the policy, so the node is kept. A policy the listing named that ``Get`` then answers
``NoSuchEntity`` for was deleted in between: it is dropped and the listing is marked not admitted.

**A group's members** are read here too (:func:`read_group_members`, ``GetGroup`` paginated to its last page), for the
group reader in :mod:`.customfns`. The call is declared below rather than written in ``customfns``: the read policy's
per-function scan of that module would also attribute a bare ``get_group`` to Cognito's operation of the same name.

**The document** is stored as AWS returns it, URL-decoded to JSON (:func:`decoded_document`), and never evaluated.
It is moved out of the hydrate slot into the typed field, so the node holds one copy of it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote
from weakref import WeakKeyDictionary

from botocore.exceptions import BotoCoreError, ClientError

from .authority import COMPLETE, FAILED, PARTIAL
from .hydrate import hydrate_item
from .listing import ListingWalk, error_code, page_says_more
from .manifest import manifest_entries
from .source import SourceError, iter_listing, iter_pages

INLINE_POLICY_TYPE = "aws_core__aws_iam_inline_policy"
EDGE_TYPE = "HOLDS_INLINE_POLICY__aws_core"

#: Every IAM operation this module makes, for the generated read policy (``iam_policy.py`` reads these literals: the
#: client arrives as an argument, so its per-function scan cannot see the calls).
PAGINATED_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("iam", "list_users"),
    ("iam", "list_roles"),
    ("iam", "list_groups"),
    ("iam", "list_user_policies"),
    ("iam", "list_role_policies"),
    ("iam", "list_group_policies"),
)
SINGLE_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("iam", "get_group"),
    ("iam", "get_user_policy"),
    ("iam", "get_role_policy"),
    ("iam", "get_group_policy"),
)


@dataclass(frozen=True)
class PrincipalKind:
    """One kind of principal that can hold inline policies: its node type, how it is listed, and its policy calls."""

    kind: str
    entity_type: str
    list_method: str
    items_key: str
    name_member: str
    policies_method: str
    #: The manifest hydrate slot (on the inline policy entry) that reads one policy's document for this kind.
    hydrate_key: str

    @property
    def relation(self) -> str:
        return f"iam_{self.kind}.inline_policies"


KINDS: tuple[PrincipalKind, ...] = (
    PrincipalKind("user", "aws_core__aws_iam_user", "list_users", "Users", "UserName", "list_user_policies", "user_policy"),
    PrincipalKind("role", "aws_core__aws_iam_role", "list_roles", "Roles", "RoleName", "list_role_policies", "role_policy"),
    PrincipalKind("group", "aws_core__aws_iam_group", "list_groups", "Groups", "GroupName", "list_group_policies", "group_policy"),
)  # fmt: skip

#: The parent type -> the containment edges it records a surface for. It mirrors the three models'
#: ``CONTAINMENT_EDGES`` entries for inline policies (``req-aws-core-contained-type-triple-1``).
CONTAINMENT_SURFACES: dict[str, tuple[str, ...]] = {kind.entity_type: (EDGE_TYPE,) for kind in KINDS}

#: The member of a ``Get*Policy`` answer that holds the document.
DOCUMENT_MEMBER = "PolicyDocument"


def decoded_document(raw: Any) -> dict[str, Any] | None:
    """A policy document as JSON: the dict botocore already decoded, a JSON string as it is, or a URL-encoded JSON
    string (the form the IAM API itself returns) decoded here. ``None`` for anything that is not a JSON object once
    decoded; it is never evaluated or normalised.

    A string is parsed as JSON first and URL-decoded only when that fails: URL-decoding a document that is already
    JSON would rewrite any percent sequence inside it (``home/%2F`` would become ``home//``), so the stored document
    would no longer be the one AWS holds."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return None
    for text in (raw, unquote(raw)):
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        return parsed if isinstance(parsed, dict) else None
    return None


def take_document(envelope: dict[str, Any], slot_key: str, member: str) -> dict[str, Any] | None:
    """Move a document out of a hydrate slot that answered and return it decoded; ``None`` when the slot did not
    answer (denied, error) or held no readable document. The slot keeps its status, so "not read" says why."""
    slot = (envelope.get("_hydrate") or {}).get(slot_key) or {}
    data = slot.get("data")
    if slot.get("status") != "ok" or not isinstance(data, dict):
        return None
    return decoded_document(_pop_path(data, member))


def _pop_path(data: dict[str, Any], member: str) -> Any:
    """Pop ``a.b.c`` from nested dicts (``PolicyVersion.Document``); ``None`` when a step is missing."""
    *parents, last = member.split(".")
    node: Any = data
    for part in parents:
        node = node.get(part) if isinstance(node, dict) else None
    return node.pop(last, None) if isinstance(node, dict) else None


def _hydrate_ops() -> dict[str, dict[str, str]]:
    for entry in manifest_entries():
        if entry["entity_type"] == INLINE_POLICY_TYPE:
            return {op["key"]: dict(op) for op in entry.get("hydrate", [])}
    return {}


@dataclass(frozen=True)
class GroupMembers:
    """A group's members as ``GetGroup`` named them, and how the read went (authority.py's three values)."""

    user_arns: list[str]
    status: str
    reason: str = ""


def read_group_members(client: Any, group_name: str) -> GroupMembers:
    """Every member of a group, from ``GetGroup`` read to its last page: the members' ARNs only, sorted.

    A raised call is ``failed`` and carries no ARNs (what an errored walk returned is not the answer); a final page that
    still reports more is ``partial`` and keeps what was read. Neither is ever handed back as a complete answer, which
    is what lets an empty ``complete`` mean "no members" (``req-aws-core-iam-policy-documents-4``).
    """
    arns: set[str] = set()
    last: Any = None
    try:
        for page in iter_pages(client, "get_group", GroupName=group_name):
            last = page
            arns |= {str(user["Arn"]) for user in page.get("Users") or [] if isinstance(user, dict) and user.get("Arn")}
    except (BotoCoreError, ClientError) as exc:
        return GroupMembers([], FAILED, f"get_group: {error_code(exc) or type(exc).__name__}")
    if page_says_more(last):
        return GroupMembers(sorted(arns), PARTIAL, "get_group: the last page still reports more")
    return GroupMembers(sorted(arns), COMPLETE)


@dataclass
class PrincipalPolicyListing:
    """One principal's listing of its inline policies: what the collector turns into the principal's surface."""

    principal_arn: str
    kind: PrincipalKind
    walk: ListingWalk
    edge_type: str = EDGE_TYPE

    @property
    def parent_type(self) -> str:
        return self.kind.entity_type

    @property
    def relation(self) -> str:
        return self.kind.relation

    @property
    def parent_key(self) -> str:
        return self.principal_arn


@dataclass
class InlinePolicyWalk:
    """Every inline policy the walk read, and each principal's listing."""

    items: list[dict[str, Any]] = field(default_factory=list)
    listings: list[PrincipalPolicyListing] = field(default_factory=list)
    #: The reader yielded every item to the end. Until it has, no principal's surface may say its policies reached the
    #: batch (the route53_records rule).
    projected: bool = False

    def surface_listings(self) -> list[PrincipalPolicyListing]:
        """The listings to record as surfaces, each marked not carried when the reader did not finish."""
        if not self.projected:
            for listing in self.listings:
                listing.walk.drop("the inline policy reader did not finish; its policies were not all carried")
        return self.listings


def _item(kind: PrincipalKind, principal: Mapping[str, Any], policy_name: str) -> dict[str, Any]:
    arn = str(principal.get("Arn") or "")
    return {
        "PolicyName": policy_name,
        "_principal_type": kind.kind,
        "_principal_name": str(principal.get(kind.name_member) or ""),
        "_principal_arn": arn,
        # One holder per kind, so each manifest edge rule names one target type; the other two stay None.
        "_user_arn": arn if kind.kind == "user" else None,
        "_role_arn": arn if kind.kind == "role" else None,
        "_group_arn": arn if kind.kind == "group" else None,
    }


def walk_inline_policies(client: Any) -> InlinePolicyWalk:
    """List every user, role and group, then each one's inline policies to the end and each policy's document.

    A principal listing (``ListUsers``, ``ListRoles``, ``ListGroups``) that fails raises, as every other source does,
    and so does one whose final page still says there is more: the principals it did not return would have no surface
    and no items, a gap nothing else would show, so the entry fails and the run reports it as not read. A principal it
    returned with no name or ARN has no listing (it is not a parent the run can name). A policy listing
    that fails or stops short keeps its walk (so the principal's surface says why it is not an answer) and contributes
    no items: a partial listing would make the policies it missed look absent.
    """
    walk = InlinePolicyWalk()
    ops = _hydrate_ops()
    for kind in KINDS:
        principal_walk = ListingWalk()
        principals = list(iter_listing(client, kind.list_method, f"{kind.items_key}[]", principal_walk))
        if principal_walk.complete is not True:
            raise SourceError(
                f"{kind.list_method} did not reach the end of the account's {kind.kind}s, so the inline policies of the "
                f"{kind.kind}s it did not return cannot be read; no inline policy is carried this run"
            )
        get_op = [ops[kind.hydrate_key]] if kind.hydrate_key in ops else []
        for principal in principals:
            name, arn = principal.get(kind.name_member), principal.get("Arn")
            if not name or not arn:
                continue
            listing = ListingWalk()
            walk.listings.append(PrincipalPolicyListing(principal_arn=str(arn), kind=kind, walk=listing))
            call = {kind.name_member: name}
            try:
                names = list(iter_listing(client, kind.policies_method, "PolicyNames[]", listing, **call))
            except (BotoCoreError, ClientError) as exc:
                listing.fail(exc)
                continue
            if listing.complete is not True:
                listing.admitted = False
                listing.reasons.setdefault("admitted", "walk_capped: the listing stopped short, so none of it was processed")
                continue
            if listing.count is None:  # no page at all: the call answered nothing, which is not an empty list
                listing.reached_end(0)
            for policy_name in names:
                if not isinstance(policy_name, str) or not policy_name:
                    listing.drop("a listed policy name is empty")
                    continue
                item = hydrate_item(client, _item(kind, principal, policy_name), get_op, call_kwargs={**call, "PolicyName": policy_name})
                slot = (item.get("_hydrate") or {}).get(kind.hydrate_key) or {}
                if slot.get("status") == "absent":
                    listing.drop(f"{policy_name} was listed but its Get call answered that it no longer exists")
                    continue
                item["_policy_document"] = take_document(item, kind.hydrate_key, DOCUMENT_MEMBER)
                walk.items.append(item)
    return walk


#: One walk per session, kept even when it raised so a denied listing is not retried within the run.
_WALKS: WeakKeyDictionary[Any, InlinePolicyWalk | BaseException] = WeakKeyDictionary()


def walk_of(session: Any) -> InlinePolicyWalk | None:
    """The run's completed walk, or None when none was made or it raised (an unobserved principal has no surface)."""
    try:
        cached = _WALKS.get(session)
    except TypeError:
        return None
    return cached if isinstance(cached, InlinePolicyWalk) else None


def shared_walk(session: Any, client: Any) -> InlinePolicyWalk:
    """The run's :class:`InlinePolicyWalk`, made once per session (a session is the run's own and never reused)."""
    try:
        cached = _WALKS.get(session) if session is not None else None
    except TypeError:  # a session that cannot be weakly referenced: no sharing, still correct
        session, cached = None, None
    if isinstance(cached, BaseException):
        raise cached
    if cached is not None:
        return cached
    try:
        walk = walk_inline_policies(client)
    except (BotoCoreError, ClientError, SourceError) as exc:
        if session is not None:
            _WALKS[session] = exc
        raise
    if session is not None:
        _WALKS[session] = walk
    return walk
