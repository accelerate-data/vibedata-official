<p align="left">
  <a href="https://www.getvibedata.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://www.getvibedata.ai/brand/vibedata-lockup-horizontal-dark.png">
      <img src="https://www.getvibedata.ai/brand/vibedata-lockup-horizontal-light.png" alt="vibedata" height="48">
    </picture>
  </a>
</p>

# Vibedata, the platform that runs your data product factory.

This repository is here for you to inspect. It holds the plugins and skills you can add to the data engineering agent in Vibedata, so you can read what each one tells the agent to do.

## Read a skill

Take net revenue. If the instructions leave refunds open, the agent has to guess. The [semantic model skill](plugins/vibedata-dbt-skills/skills/dbt-semantic-layer/SKILL.md) is what the agent reads before it defines a measure for dbt on Microsoft Fabric.

The [agent skills reference](https://docs.getvibedata.ai/reference/agent-skills) covers the skills already built into the agent: what each one does and how to ask for it.

## Use them in Vibedata

We list these plugins and skills for the agent inside Vibedata, which has the tools, the connections to your data platform and an isolated workspace for each change. A Vibedata Owner turns plugins on in [plugin settings](https://docs.getvibedata.ai/settings/plugins). We do not support copying a skill or a plugin into another coding agent.

`studio-setup` is the exception. It prepares your cloud account before Vibedata is installed, so it runs outside. Follow the [install guide](https://docs.getvibedata.ai/install/how-it-works).

To see Vibedata at work, [try the sandbox](https://www.getvibedata.ai/sandbox) or [find a Recipe](https://www.getvibedata.ai/cookbook) for a change you need.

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

Check [platform support](https://docs.getvibedata.ai/reference/platform-support) for the work you want to do. A catalog entry alone does not establish support on your platform.

Third-party content is provided as is. Vibedata does not review every upstream change. The catalog names the source and license of each plugin.

## Contribute or report a problem

Read the [contribution guide](CONTRIBUTING.md) and [repository conventions](AGENTS.md). Put standalone skills in [skills/](skills/) and plugin bundles in [plugins/](plugins/). [manifest.json](manifest.json) lists the catalog sources. The [catalog generator](scripts/build_catalog.py) builds the catalog pages and the table above. Leave generated content to the generator.

Follow the [security policy](SECURITY.md) to report vulnerabilities privately. Keep them out of public issues.

## License

Elastic License 2.0. See [LICENSE](./LICENSE).
