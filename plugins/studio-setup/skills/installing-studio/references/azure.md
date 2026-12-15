# Installing from the Azure Marketplace: reference

## Phases from `status`

| `phase`      | Meaning                                                                                                               |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| `not_found`  | No application with that name, and no deployment making it. Check the name and resource group.                        |
| `creating`   | Azure is making the application. The installer has not started.                                                       |
| `installing` | The installer runs. The log tail shows its progress.                                                                  |
| `succeeded`  | Studio is ready at `studio_address`.                                                                                  |
| `failed`     | Run `collect`. When the application was never made, `error_codes` and `cause` hold Azure's error from the deployment. |

An install takes about 30 minutes. `taking_longer` turns on after that. A run that waits for DNS records lists them in `dns_records`.

`reads_failed` names a part `status` could not read, often the managed resource group when the user has no access to it. That part is unknown, not empty.
