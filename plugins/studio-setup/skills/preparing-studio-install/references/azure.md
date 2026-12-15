# Preparing an Azure Marketplace install: reference

## Choices and their flags

The recommended value comes first. Every flag works the same on `review`, `prepare` and `create`.

| Choice             | Flags                                                                                                                   | Recommended                               |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| Application name   | `--app-name`                                                                                                            | asked                                     |
| Resource groups    | `--resource-group`, `--managed-group`                                                                                   | `rg-<app-name>`, `mrg-<app-name>-<6 hex>` |
| Plan               | `--plan production\|staging`                                                                                            | `production`                              |
| Access             | `--access public\|private`                                                                                              | `public`                                  |
| Domain             | `--domain-mode providerManaged\|custom`, `--domain`                                                                     | Vibedata's own domain                     |
| Size               | `--vm-size`, `--nodes`                                                                                                  | `Standard_D4s_v6`, 3                      |
| Pods               | `--backend-pods`, `--frontend-pods`                                                                                     | 2, 2                                      |
| Pod limits         | `--lgtm-vcpu`, `--lgtm-memory-gb`, `--postgres-vcpu`, `--postgres-memory-gb`, `--obot-mcp-vcpu`, `--obot-mcp-memory-gb` | 2/4, 2/0.5, 2/1                           |
| Network            | `--network-mode new\|existing`, `--subnet`, `--network-identity`                                                        | new                                       |
| Private install    | `--gateway-subnet`, `--ca-certificate-file`, `--gateway-certificate-file`                                               | not used                                  |
| Storage access     | `--storage-connectivity restricted\|private`                                                                            | `restricted`                              |
| Allowed addresses  | `--studio-allowed-cidrs`                                                                                                | everyone                                  |
| Own encryption key | `--customer-key-vault`, `--customer-key-name`, `--key-identity`, `--app-identity`                                       | Microsoft-managed keys                    |
| Tags               | `--tag NAME=VALUE`, repeatable                                                                                          | none                                      |

A private install always uses your own network, whatever `--network-mode` says: give its subnet, a gateway subnet and both certificates. `--gateway-certificate-file` is read only by `create`, never by the agent.

## Prerequisites

`review` lists each prerequisite of the chosen options with `ready`, `who` and `steps`. An item with a maker can be made by `prepare --item <id>` when the user has the rights. A maker never changes a subnet or vault the user already has.

| Needed by          | Items                                                                          |
| ------------------ | ------------------------------------------------------------------------------ |
| Every install      | providers, terms, rights, purchase-policy, quota, azure-policy, script-storage |
| Own network        | vnet-subnet, network-identity, network-identity-roles                          |
| Private install    | the above, and gateway-subnet, gateway-feature, certificate, dns-record        |
| Own domain         | dns-record                                                                     |
| Own encryption key | key-vault, rsa-key, key-identity, app-identity                                 |
| After a delete     | leftover-network-rules                                                         |
