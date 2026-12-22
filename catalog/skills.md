# Skills

Third-party content is collated from upstream sources, provided as is, and used at your own risk. vibedata does not review each upstream change.

| Skill | Bundle | Description |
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

----

Generated by `scripts/build_catalog.py`. Do not edit by hand.
