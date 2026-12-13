"""Inspector's vulnerable packages on the image host, keyed as computing_core's SBOM parser keys them (aws-core-tap#261,
req-aws-landing-zone-inspector-packages), by computing_core's package identity rules (George, Q95/Q96/Q98). fedramp_20x_vdr's reach walks finding <- CARRIES <- package <-
INSTALLS_PACKAGE <- host <- RUNS_IMAGE <- container; the last edge is the ECS reader's, the rest are written here.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from tap_plugin.aws_core.collectors.boto3_collector.compliance import CARRIES, finding_ref, project
from tap_plugin.aws_core.collectors.boto3_collector.identity import composite_natural_key, node_ref
from tap_plugin.computing_core.key_dimensions import HOST_TYPE, HOST_TYPE_ENTRY
from tap_plugin.computing_core.package_identity import DISTRO_PURL_TYPES, NO_DISTRO, distro_problem
from tap_plugin.aws_core.collectors.boto3_collector.inspector import (
    IMAGE_HOST,
    INSPECTOR_FINDING,
    INSTALLS_PACKAGE,
    LANGUAGE_ECOSYSTEMS,
    OS_DISTRIBUTIONS,
    PACKAGE,
    PLATFORM_VERSION,
    PURL_ONLY_ECOSYSTEMS,
    UNPROVEN_PLATFORMS,
    os_distribution,
    package_identities,
)

from .test_inspector_findings import (
    DIGEST,
    REGION,
    _nodes,
    _reader,
    _Stubbed,
    ec2_instance,
    ecr_image,
    expect_list,
    expect_status,
    expect_totals,
    finding_arn,
    package_finding,
)


def pkg(name: str, version: str, manager: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "version": version, "packageManager": manager, **extra}


KEY_FIELDS = ("ecosystem", "distro", "name", "version")


@pytest.mark.spec("req-aws-landing-zone-inspector-packages-1", "req-aws-landing-zone-inspector-packages-2")
@pytest.mark.parametrize(
    ("package", "platform", "key", "unmatched"),
    [
        (pkg("openssl", "3.0.8", "OS", release="1.amzn2023", epoch=1), "AMAZON_LINUX_2023", ("rpm", "amzn", "openssl", "1:3.0.8-1.amzn2023"), None),
        (pkg("libc6", "2.36", "OS", release="9+deb12u3", epoch=0), "DEBIAN_12", ("deb", "debian", "libc6", "2.36-9+deb12u3"), None),
        (pkg("musl", "1.2.4", "OS", release="r1"), "ALPINE_3_18", ("apk", "alpine", "musl", "1.2.4-r1"), None),
        (pkg("lodash", "4.17.20", "NPM"), None, ("npm", "none", "lodash", "4.17.20"), None),
        (pkg("requests", "2.25.0", "POETRY"), None, ("pypi", "none", "requests", "2.25.0"), None),
        (pkg("golang.org/x/net", "v0.7.0", "GOMOD"), None, ("golang", "none", "golang.org/x/net", "v0.7.0"), None),
        # The namespace comes from Inspector's purl, as the purl spells it (Q96).
        (pkg("core", "4.1.0", "NPM", purl="pkg:npm/%40angular/core@4.1.0"), None, ("npm", "none", "@angular/core", "4.1.0"), None),
        (pkg("net", "v0.7.0", "GOBINARY", purl="pkg:golang/golang.org/x/net@v0.7.0"), None, ("golang", "none", "golang.org/x/net", "v0.7.0"), None),
        (
            pkg("org.apache.logging.log4j:log4j-core", "2.14.1", "JAR", purl="pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1"),
            None,
            ("maven", "none", "org.apache.logging.log4j/log4j-core", "2.14.1"),
            None,
        ),
        # A language package keeps Inspector's own name when there is no purl; the platform plays no part.
        (pkg("lodash", "4.17.20", "NPM"), "AMAZON_LINUX_2023", ("npm", "none", "lodash", "4.17.20"), None),
        (pkg("org.apache.logging.log4j:log4j-core", "2.14.1", "JAR"), None, None, "gave no purl"),
        (pkg("lodash", "4.17.20", "NPM", purl="pkg:pypi/lodash@4.17.20"), None, None, "not a npm purl"),
        (pkg("openssl", "3.0.8", "OS"), "WINDOWS_SERVER_2022", None, "names no known distribution"),
        (pkg("openssl", "3.0.8", "OS"), None, None, "names no known distribution"),
        (pkg("openssl", "3.0.8", "OS"), "OPENSUSE_15_6", None, "Leap or Tumbleweed"),
        (pkg("glibc", "2.40", "OS", release="r1"), "CHAINGUARD", None, "wolfi or chainguard"),
        (pkg("thing", "1", "COMPOSER"), None, None, "composer"),
        (pkg("thing", "1", "SOMETHING_NEW"), None, None, "no mapped type"),
    ],
)
def test_a_package_is_keyed_as_the_sbom_parser_keys_it(package: dict[str, Any], platform: Any, key: Any, unmatched: Any) -> None:
    [identity] = package_identities([package], platform)
    if key is None:
        assert identity["key"] is None and unmatched in identity["unmatched"]
    else:
        assert identity["key"] == dict(zip(KEY_FIELDS, key, strict=True))
        assert identity["unmatched"] is None
        assert distro_problem(identity["key"]["ecosystem"], identity["key"]["distro"]) is None


#: Every platform prefix of the table, a platform string Inspector could spell with it, and the key parts it proves.
PLATFORMS: list[tuple[str, str, str]] = [
    ("AMAZON_LINUX_2023", "rpm", "amzn"),
    ("AMAZON_LINUX_2", "rpm", "amzn"),
    ("RHEL_9", "rpm", "rhel"),
    ("CENTOS_7", "rpm", "centos"),
    ("ORACLE_LINUX_9", "rpm", "ol"),
    ("ORACLE_9", "rpm", "ol"),
    ("ALMA_LINUX_9", "rpm", "almalinux"),
    ("ALMALINUX_9", "rpm", "almalinux"),
    ("ROCKY_LINUX_9", "rpm", "rocky"),
    ("ROCKY_9", "rpm", "rocky"),
    ("FEDORA_43", "rpm", "fedora"),
    ("SLES_15_7", "rpm", "sles"),
    ("SLES_15.7", "rpm", "sles"),
    ("SUSE_LINUX_15_7", "rpm", "sles"),
    ("SUSE_15", "rpm", "sles"),
    ("OPENSUSE_LEAP_15_6", "rpm", "opensuse-leap"),
    ("OPENSUSE_TUMBLEWEED", "rpm", "opensuse-tumbleweed"),
    ("AZURE_LINUX_3", "rpm", "azurelinux"),
    ("CBL_MARINER_2", "rpm", "mariner"),
    ("PHOTON_OS_5", "rpm", "photon"),
    ("PHOTON_5", "rpm", "photon"),
    ("DEBIAN_12", "deb", "debian"),
    ("UBUNTU_22_04", "deb", "ubuntu"),
    ("ALPINE_LINUX_3_22", "apk", "alpine"),
    ("ALPINE_3_18", "apk", "alpine"),
    ("WOLFI", "apk", "wolfi"),
]


@pytest.mark.spec("req-aws-landing-zone-inspector-packages-1")
@pytest.mark.parametrize(("platform", "ecosystem", "distro"), PLATFORMS)
def test_every_platform_in_the_table_names_its_distribution(platform: str, ecosystem: str, distro: str) -> None:
    assert os_distribution(platform) == (ecosystem, distro)
    assert os_distribution(platform.lower()) == (ecosystem, distro), "the platform is matched without regard to case"
    [identity] = package_identities([pkg("zlib", "1.3", "OS", release="1")], platform)
    assert identity["key"] == {"ecosystem": ecosystem, "distro": distro, "name": "zlib", "version": "1.3-1"}
    assert distro_problem(ecosystem, distro) is None


def test_the_table_and_its_tests_agree() -> None:
    """Every row of the table matches its own name, bare and versioned, and only that row; every row is exercised
    above; every distro is one computing_core accepts beside its type; and no unproven name is a proven one."""
    for name, ecosystem, distro in OS_DISTRIBUTIONS:
        assert os_distribution(name) == (ecosystem, distro)
        assert os_distribution(f"{name}_1") == (ecosystem, distro)
        assert ecosystem in DISTRO_PURL_TYPES and distro_problem(ecosystem, distro) is None
    names = [name for name, _, _ in OS_DISTRIBUTIONS]
    assert len(names) == len(set(names))
    exercised = {name for name in names for platform, _, _ in PLATFORMS if re.fullmatch(re.escape(name) + rf"(?:_{PLATFORM_VERSION})?", platform)}
    assert exercised == set(names)
    for ecosystem in {*LANGUAGE_ECOSYSTEMS.values(), *PURL_ONLY_ECOSYSTEMS.values()}:
        assert ecosystem not in DISTRO_PURL_TYPES and distro_problem(ecosystem, NO_DISTRO) is None
    for prefix in UNPROVEN_PLATFORMS:
        assert os_distribution(prefix) is None


@pytest.mark.spec("req-aws-landing-zone-inspector-packages-2")
@pytest.mark.parametrize(
    "platform",
    [
        None,
        "",
        "LINUX",
        "WINDOWS_SERVER_2022",
        "BOTTLEROCKET_1_0",
        "MINIMOS",
        "OPENSUSE",
        7,
        # A platform that only starts with a name is not that distribution: the match fails closed (#356 review).
        "RHELISH",
        "UBUNTU_WINDOWS",
        "AMAZON_LINUXX",
        "AMAZON_LINUX_",
        "SUSEX_15",
        "OPENSUSE_LEAPX",
        "DEBIAN_12_SLIM",
        "WOLFI_OS",
    ],
)
def test_a_platform_that_proves_no_distribution_gives_no_key_and_says_why(platform: Any) -> None:
    assert os_distribution(platform) is None
    [identity] = package_identities([pkg("zlib", "1.3", "OS")], platform)
    assert identity["key"] is None and identity["unmatched"].startswith("an OS package on an image whose platform")


@pytest.mark.spec("req-aws-landing-zone-inspector-packages-1")
def test_the_image_host_installs_each_keyed_package_sent_with_its_key_only() -> None:
    with _Stubbed() as aws:
        expect_status(aws.stub)
        expect_totals(aws.stub, "PACKAGE_VULNERABILITY", {"all": 2})
        expect_list(aws.stub, "PACKAGE_VULNERABILITY", "ACTIVE", [package_finding(1, ecr_image()), package_finding(2, ec2_instance())])
        expect_list(aws.stub, "PACKAGE_VULNERABILITY", "CLOSED", [])
        reader = _reader(aws)
        reader.inspector.read(REGION)
        aws.stub.assert_no_pending_responses()
    rows = {n["finding_arn"]: n for n in _nodes(reader, INSPECTOR_FINDING)}
    [identity] = rows[finding_arn(1)]["package_identities"]
    key = {"ecosystem": "rpm", "distro": "amzn", "name": "openssl", "version": "1:3.0.2-1.amzn2023"}
    assert identity["key"] == key
    assert rows[finding_arn(2)]["package_identities"] is None, "an EC2 finding gets no package chain"
    assert "AMAZON_LINUX" not in repr(rows), "the platform is read in memory, never stored"
    [package] = [n for n in reader.result.nodes if n["entity"]["entity_type"] == PACKAGE]
    assert package["node"] == key and "name" not in package["entity"]
    host = node_ref(IMAGE_HOST, composite_natural_key({HOST_TYPE_ENTRY: "oci-digest", "stable_id": DIGEST}))
    [edge] = [e["edge"] for e in reader.result.edges if e["edge"]["edge_type"] == INSTALLS_PACKAGE]
    assert (edge["from_ref"], edge["to_ref"]) == (host, node_ref(PACKAGE, composite_natural_key(key)))


@pytest.mark.spec("req-aws-landing-zone-inspector-packages-3")
def test_packages_carry_an_image_finding_instead_of_its_repository() -> None:
    key = {"ecosystem": "rpm", "distro": "amzn", "name": "openssl", "version": "1:3.0.2-1.amzn2023"}
    base = {
        "finding_arn": finding_arn(1),
        "status": "ACTIVE",
        "title": "CVE-2026-0001 - openssl",
        "vulnerability_id": "CVE-2026-0001",
        "resource_type": "AWS_ECR_CONTAINER_IMAGE",
        "resource_id": ecr_image()["id"],
    }
    keyed = project([{**base, "package_identities": [{"name": "openssl", "key": key, "unmatched": None}]}], [])
    [carrier] = [e["edge"] for e in keyed.edges if e["edge"]["edge_type"] == CARRIES]
    assert (carrier["from_ref"], carrier["to_ref"]) == (node_ref(PACKAGE, composite_natural_key(key)), finding_ref(finding_arn(1)))
    unkeyed = project([{**base, "package_identities": [{"name": "x", "key": None, "unmatched": "why"}]}], [])
    [carrier] = [e["edge"] for e in unkeyed.edges if e["edge"]["edge_type"] == CARRIES]
    assert carrier["from_ref"].startswith("aws_core__aws_ecr_repository:"), "no keyed package: the repository carries it"


@pytest.mark.django_db
@pytest.mark.spec("req-aws-landing-zone-inspector-packages-3")
def test_reach_walks_from_the_neutral_finding_to_the_container_running_the_image() -> None:
    """The same walk fedramp_20x_vdr's reach Search makes (searches/reach.py, read 2026-11-20), over real grid rows."""
    from tap_grid.models import Edge
    from tap_grid.services import create_edge, create_node, get_node

    from .test_inspector_compliance import ACCOUNT, _collector, _loaded

    if not _loaded():
        pytest.skip("compliance_core is not loaded on this stack")

    def node(entity_type: str, fields: dict[str, Any], dimensions: dict[str, str] | None = None) -> Any:
        result = create_node(entity_type, fields, dimensions=dimensions)
        assert result.success, result.errors
        return get_node(result.entity_id)

    key = {"ecosystem": "rpm", "distro": "amzn", "name": "openssl", "version": "1:3.0.2-1.amzn2023"}
    host = node(IMAGE_HOST, {"stable_id": DIGEST, "kind": "container"}, {HOST_TYPE: "oci-digest"})
    package = node(PACKAGE, dict(key))
    container = node("aws_core__aws_ecs_container", {"name": "web", "container_arn": "arn:aws-us-gov:ecs:us-gov-west-1:111122223333:container/c/1"})
    create_edge(host.entity, package.entity, INSTALLS_PACKAGE)
    create_edge(container.entity, host.entity, "RUNS_IMAGE__computing_core")
    node(
        INSPECTOR_FINDING,
        {
            "name": "f",
            "finding_arn": finding_arn(1),
            "account_id": ACCOUNT,
            "status": "ACTIVE",
            "vulnerability_id": "CVE-2026-0001",
            "resource_type": "AWS_ECR_CONTAINER_IMAGE",
            "resource_id": ecr_image()["id"],
            "image_digest": DIGEST,
            "package_identities": [{"name": "openssl", "version": "3.0.2", "package_manager": "OS", "key": key, "unmatched": None}],
        },
    )
    assert _collector()._project_inspector_findings({"inspector_compliance_findings": True}, ACCOUNT) is None

    live = Edge.objects.filter(entity__deleted_at__isnull=True)
    [(carrier, finding)] = live.filter(edge_type=CARRIES).values_list("from_entity_id", "to_entity_id")
    assert carrier == package.entity_id
    hosts = set(live.filter(edge_type=INSTALLS_PACKAGE, to_entity_id=carrier).values_list("from_entity_id", flat=True))
    containers = set(live.filter(edge_type="RUNS_IMAGE__computing_core", to_entity_id__in=hosts).values_list("from_entity_id", flat=True))
    assert containers == {container.entity_id}
    assert live.filter(edge_type="CONCERNS_COMPLIANCE_VULNERABILITY__compliance_core", from_entity_id=finding).exists()
