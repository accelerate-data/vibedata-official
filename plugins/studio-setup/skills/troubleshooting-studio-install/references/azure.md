# Troubleshooting an Azure Marketplace install: reference

## Cause classes from `collect`

| `cause.class` | Who acts                      | Repair                                   |
| ------------- | ----------------------------- | ---------------------------------------- |
| `customer`    | The user or their Azure admin | Only after the cause is fixed.           |
| `temporary`   | Nobody                        | Yes, from the Cloud Installer.           |
| `unknown`     | Vibedata support              | No. Send the support email with the zip. |

A full Container Instances quota is a `customer` cause: each failed run holds 4 cores. Free them by deleting an earlier failed application (after its zip), or ask for a quota increase with an Azure support request, or choose another region.

Repair runs from the Cloud Installer after the user imports the managed resource group. See `docs/user-guide/install/lifecycle.md`. Repair cannot fix a cause on the user's side that is still there.

## Support email

`collect` returns the draft in `email`, and `watch` prints it after `[email]` when the install fails. Show it to the user as it is. Ask the user to replace `<your own words>` with what they saw and `<your name>` with their name.

Any other cause addresses support@acceleratedata.ai, Vibedata's support intake. A `customer` cause addresses the person who can fix it, not Vibedata. Say what to fix first; the email is for when the user wants to ask that person in writing.

## Cleanup

`cleanup` refuses until `collect` made a zip for the application. Without `--yes` it deletes nothing and shows what stays:

- The Protected Store, with its managed resource group. Azure locks each record for 7 years, and refuses to delete the store while a record is locked. `until` is the last date a lock can end.
- The resource group chosen on the form.
- With an own key: the vault, the key and both identities. With an own network: the network identity.

With an own subnet, `next` gives the `prepare --item leftover-network-rules` command. It removes only the install's own security rules. Offer it as its own approved step.
