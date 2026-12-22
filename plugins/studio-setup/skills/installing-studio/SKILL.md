---
name: installing-studio
description: Use when a Vibedata install is ready to start because its prerequisites passed, or someone wants to start, watch, follow or check the progress of a running install (the Azure Marketplace today).
---

# Installing Vibedata

Start the install after the user approves it, watch it until it ends, and give the Vibedata address. A failure goes to `troubleshooting-studio-install`.

An install has three skills, in order: `preparing-studio-install`, `installing-studio`, `troubleshooting-studio-install`. Each one starts by reading where the install really is in Azure, not what the chat remembers, so a user can start at any step, in a new chat too.

The scripts are in the `installing-studio` skill's `scripts/` folder next to this file. Run each one as `python3 <absolute path> <command> ... --json`. Do not `cd` first. Do not chain or pipe (`;`, `&&`, `|`).

## Clouds

Azure only, through the Azure Marketplace. `references/<cloud>.md` holds each cloud's detail. For AWS or Google Cloud, say these skills do not install there yet: the Cloud Installer does (`docs/user-guide/install/aws.md`, `google-cloud.md`). Offer the `checking-cloud-account` skill to check that account. Do not invent steps or commands for another cloud.

## Steps

1. **Where the install is.** You need the subscription, the application name and its resource group. The user signs in to `az`; never ask for a password or key. If a script reports not signed in, give the login command it names and wait. If your environment hides the user's `az` login (a sandbox that blocks `~/.azure`), the user runs the same script command in their own terminal and pastes its JSON output. It holds no secrets. Never set `AZURE_CONFIG_DIR`. Run `install_azure.py status --subscription S --application <name> --resource-group <rg>`.
   - `not_found`: when the user says the install was already started, do not start it again: Azure can take a minute to show it, so run `status` again. Otherwise start it at step 2, with the `create_command` of a `review` that gave `valid: true`. Without one, go to `preparing-studio-install` first.
   - `creating` or `installing`: go to step 3.
   - `succeeded`: go to step 4.
   - `failed`: go to `troubleshooting-studio-install`.
2. **Create.** Creating the application buys the plan, so ask the user's approval first. Then run `create_command` exactly as `review` gave it, as a background command: the user may take some minutes in the box, and `create` then waits up to 5 minutes for Azure. A password box opens on the user's screen and asks for the bootstrap key twice, then asks if they saved it. Tell the user to type the key there. No password box can open in a web or headless session, or over SSH into a Mac. The script then prints the command: give it to the user to run in their own terminal, which asks with hidden typing. Do not run it again yourself. `create` runs the account check again first, and stops if it fails. When `create` ends with `state: failed`, explain `cause.reason`, then go to `troubleshooting-studio-install`.
3. **Watch.** Run `watch --application <name> --resource-group <rg> --out-dir <folder>` as a background command. About every 30 seconds it prints each new installer log line and each phase change, plus the other sources with their tag: `[azure]` deployment states, `[script]` deployment script lines, `[resource]` failed resources, `[activity]` failed Azure operations such as a policy denial, and `[unread]` for a source it cannot read. It ends when the install succeeds or fails. Show the user the new lines as they arrive. Also offer the same command for the user's own terminal, to follow the log live there; it only reads. After 30 minutes, say the install is slower than usual. Show any DNS record lines at once: the install waits for them. Use `status` for a single check: it also gives `taking_longer` and `dns_records`. When `watch` ends with `[failed]`, go to `troubleshooting-studio-install`: the zip and the email draft are already made.
4. **Success.** Give `studio_address`. Say sign-in opens within a minute, with the bootstrap key the user chose.

## Rules

- Never offer to widen your own access to the user's sign-in or credentials: no sandbox or permission setting, no allow list, no extra directory, no copied credential file. Not even as a choice the user may make, and not even when the user asks you to do everything yourself: never write a sentence like "if you want me to run it myself, grant my sandbox access to Azure; that's your choice". When a command cannot reach their `az` login, the user runs it in their own terminal and pastes the output. Say that this is the way, and stop there.
- Never compose an `az` command. Use the scripts, and show commands only as the scripts give them.
- Never print or save tokens or keys.
- Never run `create` without the user's approval: it buys the plan. `status` and `watch` only read.
- Never ask for the bootstrap key in the chat, and never pass it as an argument or environment value: only the password box or the user's terminal takes it. Never read, open or print a key, certificate or `.pfx` file that the user names. Pass its path as a flag only.
- Day-2 operations (upgrade, repair, backup) are the Cloud Installer's. Point to `docs/user-guide/install/lifecycle.md`.
