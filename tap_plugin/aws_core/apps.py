"""TAP AWS Core plugin AppConfig."""

from tap_plugins.base import TapPluginConfig


class AwsCoreConfig(TapPluginConfig):
    def ready(self) -> None:
        # Base ready() loads tap-plugin.toml and registers the plugin's
        # edges/types/editors/searches. It MUST run — without it the manifest
        # is never loaded and `import_plugin_grift` skips this plugin.
        super().ready()

        # Dual-existence registration: registers the runner and upserts the
        # on-grid Collector node (req-aws-collector-runtime-4). Imported here,
        # not at module top, so the pure engine subpackage stays import-light
        # and apps loading does not eagerly pull boto3 / the GRIFT importer.
        from tap_plugin.aws_core.collectors.boto3_collector.collector import (
            Boto3Collector,
        )
        from tap_cares.registry import register_collector
        from tap_plugin.aws_core.panels.baseline import AwsBaselinePanelType
        from tap_plugin.aws_core.panels.counts import AwsCountsPanelType
        from tap_plugin.aws_core.panels.scp_rulebook import AwsScpRulebookPanelType
        from tap_web.registry import panel_type_registry

        for panel_type in (AwsCountsPanelType, AwsBaselinePanelType, AwsScpRulebookPanelType):
            panel_type_registry.register(panel_type.slug, panel_type)

        register_collector(
            key="boto3",
            # Stable scope (plugin slug) so the derived entity id survives module
            # renames — see the fuller note in fedramp_20x_ksi/apps.py and
            # req-tap-cares-collector-model-10.
            scope="aws_core",
            cls=Boto3Collector,
            name="AWS Core Collector (boto3)",
            description=(
                "Collects a single AWS account into the grid via boto3, "
                "driven entirely by the aws_core resource manifest: typed "
                "nodes and declarative edges, submitted as one GRIFT batch "
                "per run. Each manifest entry declares whether its "
                "configuration blob is persisted."
            ),
        )

        # The host groups action (req-aws-core-host-group-action): configurable, so an operator or a boot profile
        # creates its one configuration; the bundle seeds none (req-tap-cares-runconfig-seed-guard-2).
        from tap_cares.registry import register_action
        from tap_plugin.aws_core.actions.host_groups import ACTION_KEY, HostGroupsAction

        register_action(
            ACTION_KEY,
            HostGroupsAction,
            scope="aws_core",
            name="AWS host groups",
            description=(
                "Fills computing_core's host groups from what aws_core collected: one group per Auto Scaling group "
                "and one per declared EC2 tag Key=Value (across every account), each holding the hosts of its "
                "instances. Each source is declared in the configuration; memberships no longer true end on the "
                "next run. Reads and writes the grid only."
            ),
        )
