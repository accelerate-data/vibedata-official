<p align="left">
  <a href="https://www.getvibedata.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://www.getvibedata.ai/brand/vibedata-lockup-horizontal-dark.png">
      <img src="https://www.getvibedata.ai/brand/vibedata-lockup-horizontal-light.png" alt="vibedata" height="48">
    </picture>
  </a>
</p>

# Vibedata, the platform that runs your data product factory.

Use this marketplace to find skills for your data engineering agent. A skill gives the agent written instructions for a task. A plugin bundles skills you can install together in Claude Code or Codex.

## See what a skill does

A column called `amount` leaves an agent guessing whether Finance wants revenue before or after refunds. Your team decides what the number means. For dbt on Microsoft Fabric, the [semantic model skill](plugins/vibedata-dbt-skills/skills/dbt-semantic-layer/SKILL.md) shows how to define measures and metrics so the calculation is explicit.

For a change that needs several skills, browse the [Cookbook](https://www.getvibedata.ai/cookbook). A Recipe describes one change and the checks it must pass.

## Install a plugin

The GitHub repository is `accelerate-data/vibedata-official`. The marketplace name in both [Claude Code](.claude-plugin/marketplace.json) and [Codex](.agents/plugins/marketplace.json) is `vibedata-plugins-official`.

### Claude Code

Run these commands in Claude Code to add the marketplace and install the bundle that includes the semantic model skill.

```text
/plugin marketplace add accelerate-data/vibedata-official
/plugin install vibedata-dbt-skills@vibedata-plugins-official
```

### Codex

Run these commands in your terminal to install the same bundle.

```bash
codex plugin marketplace add accelerate-data/vibedata-official
codex plugin add vibedata-dbt-skills@vibedata-plugins-official
```

### Use a standalone skill

Copy a directory from [skills/](skills/), including its `SKILL.md` and any supporting files, into your project's `.agents/skills/` directory.

## Browse the catalog

<!-- BEGIN GENERATED: catalog-summary -->
| Catalog | Entries | Browse |
| --- | --- | --- |
| Plugins | 10 | [catalog/plugins.md](catalog/plugins.md) |
| Skills | 18 | [catalog/skills.md](catalog/skills.md) |
| Recipes | 163 | [catalog/recipes.md](catalog/recipes.md) |
| Connector sources | 1 | [catalog/connectors.md](catalog/connectors.md) |
| Themes | 9 | [catalog/themes.md](catalog/themes.md) |
| MCP servers | 214 | [catalog/mcp.md](catalog/mcp.md) |
<!-- END GENERATED: catalog-summary -->

Check [platform support](https://docs.getvibedata.ai/reference/platform-support) for the work you want to do. A catalog entry alone does not establish support on your platform. The Skills table covers standalone skills and those in Vibedata's own plugins. For a third-party plugin, see its source.

Third-party content is provided as is. Vibedata does not review every upstream change. Review the source and license before you install it. Use it at your own risk.

<details>
<summary>Plugins, licenses and Claude Code install commands</summary>

<!-- BEGIN GENERATED: available-plugins -->
| Plugin | What it does | License | Install |
| --- | --- | --- | --- |
| `databricks` | Databricks skills for the CLI, Apps, Lakebase, Model Serving, Lakeflow Jobs, Spark Declarative Pipelines, Declarative Automation Bundles, and classic-to-serverless migration | Databricks License | `/plugin install databricks@vibedata-plugins-official` |
| `dbt` | Analytics engineering with dbt — building models, writing tests, querying the semantic layer, and troubleshooting jobs | Apache-2.0 | `/plugin install dbt@vibedata-plugins-official` |
| `dbt-extras` | Miscellaneous dbt skills | Apache-2.0 | `/plugin install dbt-extras@vibedata-plugins-official` |
| `dbt-migration` | Migrating dbt projects — dbt Core to the Fusion engine, or across data platforms | Apache-2.0 | `/plugin install dbt-migration@vibedata-plugins-official` |
| `fabric-cli` | Microsoft Fabric CLI operations — workspace management, notebook execution, pipeline orchestration, OneLake file I/O, lakehouse tables, and MCP server integration | Elastic-2.0 | `/plugin install fabric-cli@vibedata-plugins-official` |
| `fabric-skills` | Microsoft Skills for Fabric — semantic model authoring, Spark and warehouse CLI operations, migration, and end-to-end medallion architecture | MIT | `/plugin install fabric-skills@vibedata-plugins-official` |
| `studio-setup` | Checks that an Azure, AWS or Google Cloud account is ready for a Vibedata install, and installs Vibedata from the Azure Marketplace with the Azure CLI | Elastic-2.0 | `/plugin install studio-setup@vibedata-plugins-official` |
| `vibedata-dbt-skills` | Customize vibedata dbt agents with Fabric modeling, snapshot, semantic layer, and Elementary quality standards | Elastic-2.0 | `/plugin install vibedata-dbt-skills@vibedata-plugins-official` |
| `vibedata-dlt-skills` | Customize vibedata ingestion agents with dlt REST API standards for ADLS Gen2, OneLake, and Fabric lakehouses | Elastic-2.0 | `/plugin install vibedata-dlt-skills@vibedata-plugins-official` |
| `vibedata-repo-skills` | Onboard repositories for VibeData with preserved instructions, mapped context, and explicit readiness. | Elastic-2.0 | `/plugin install vibedata-repo-skills@vibedata-plugins-official` |
<!-- END GENERATED: available-plugins -->

</details>

<details>
<summary>Standalone skills and skills in this repository's plugins</summary>

<!-- BEGIN GENERATED: skill-library -->
| Skill | Bundle | What it encodes |
| --- | --- | --- |
| `modeling-revenue-recognition` | Skill Library | Use when modeling ASC 606 revenue recognition in dbt on Microsoft Fabric, including performance obligations, transaction price allocation, deferred revenue, contract modifications, or silver/gold revenue reporting layers. |
| `salesforce-extraction` | Skill Library | Extract Salesforce data via dlt into dbt on Microsoft Fabric. Use when building Salesforce pipelines, handling CPQ overrides, soft deletes, or managed package fields. Also use when choosing CDC timestamps or debugging missing Salesforce records. |
| `fabric-cli-basics` | fabric-cli | Core Fabric CLI (fab) operations — workspace navigation, item management, authentication, resource types, path format, output formatting. Use when listing workspaces/items, creating/deleting resources, checking existence, describing items, or configuring the CLI. |
| `fabric-cli-lakehouse` | fabric-cli | Fabric CLI lakehouse operations — create lakehouses, inspect table schemas, load data into tables, optimize and vacuum tables, and run table maintenance jobs. Use when working with .Lakehouse items and Delta tables via the fab CLI. |
| `fabric-cli-notebook` | fabric-cli | Fabric CLI notebook operations — list, create, export, import, edit, run, schedule, and monitor notebooks in Microsoft Fabric. Use when working with .Notebook items via the fab CLI. |
| `fabric-cli-onelake` | fabric-cli | Fabric CLI OneLake file operations — upload, download, copy, move, list, create, and delete files and folders in OneLake storage. Use when working with files inside Lakehouse Files/ or Tables/ paths. |
| `fabric-cli-pipeline` | fabric-cli | Fabric CLI data pipeline operations — list, create, run with parameters, monitor, schedule, cancel, export, and import DataPipeline items. Use when working with .DataPipeline items via the fab CLI. |
| `fabric-mcp` | fabric-cli | Microsoft Fabric MCP Server setup and usage — provides AI agents with access to Fabric public APIs, item definitions, OneLake data operations, and best-practice guidance. Use when configuring the Fabric MCP Server for Claude Code or other AI clients. |
| `checking-cloud-account` | studio-setup | Use when someone wants to check or validate their Azure, AWS or Google Cloud (GCP) account for a Vibedata install, run a preflight, or asks whether their cloud is ready, what the install needs from their cloud admin, or whether their quota, roles or billing are enough. |
| `installing-studio` | studio-setup | Use when a Vibedata install is ready to start because its prerequisites passed, or someone wants to start, watch, follow or check the progress of a running install (the Azure Marketplace today). |
| `preparing-studio-install` | studio-setup | Use when someone wants to install, deploy, launch or set up Vibedata in their cloud (the Azure Marketplace today), at the start - finding existing installs, choosing the options, and checking or making every prerequisite before the install starts. |
| `troubleshooting-studio-install` | studio-setup | Use when a Vibedata install failed or seems stuck, or someone wants an install's logs, why it failed, a support email, whether to Repair, or to clean up a failed or old install (the Azure Marketplace today). |
| `dbt-fabric-patterns` | vibedata-dbt-skills | Practitioner-level dbt patterns for Microsoft Fabric. Covers materialization decisions, incremental model gotchas, snapshot strategies, selector/tag patterns, ref() chain rules, and Fabric-specific T-SQL quirks. Use when writing, reviewing, or debugging dbt models on Fabric. Also use when setting up dbt_project.yml configuration or CI/CD pipelines for dbt-fabric projects. |
| `dbt-semantic-layer` | vibedata-dbt-skills | Define semantic models and MetricFlow metrics in dbt on Microsoft Fabric. Use when creating semantic model YAML, defining entities, dimensions, and measures, or configuring metric types. Also use when choosing between denormalized marts and semantic layer queries. |
| `dbt-snapshot-scd2` | vibedata-dbt-skills | Implement SCD Type 2 snapshots in dbt on Microsoft Fabric. Use when building snapshot models, choosing between timestamp and check strategies, or handling Fabric-specific datetime2 quirks. Also use when tracking slowly changing dimensions or debugging snapshot drift. |
| `elementary-data-quality` | vibedata-dbt-skills | Configure Elementary anomaly detection for dbt on Microsoft Fabric. Use when placing data quality tests by medallion layer, setting up volume or column anomalies, or configuring timestamp_column. Also use when debugging silent test failures or choosing severity levels. |
| `dlt-rest-api-connector` | vibedata-dlt-skills | Build dlt REST API pipelines to ADLS Gen2 and OneLake. Use when configuring RESTAPIConfig, handling pagination, or setting schema contracts for REST sources. Also use when landing REST API data into Fabric lakehouses or debugging schema evolution. |
| `onboarding-vibedata` | vibedata-repo-skills | Prepare or refresh a data-engineering repository for VibeData while preserving existing code and conventions. |
<!-- END GENERATED: skill-library -->

</details>

## Contribute or report a problem

Read the [contribution guide](CONTRIBUTING.md) and [repository conventions](AGENTS.md). Put standalone skills in [skills/](skills/) and plugin bundles in [plugins/](plugins/). [manifest.json](manifest.json) lists the catalog sources. The [catalog generator](scripts/build_catalog.py) builds the catalog pages and the tables above. Leave generated content to the generator.

Follow the [security policy](SECURITY.md) to report vulnerabilities privately. Keep them out of public issues.

## License

Elastic License 2.0. See [LICENSE](./LICENSE).
