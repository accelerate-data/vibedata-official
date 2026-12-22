---
name: troubleshooting-studio-install
description: Use when a Vibedata install failed or seems stuck, or someone wants an install's logs, why it failed, a support email, whether to Repair, or to clean up a failed or old install (the Azure Marketplace today).
---

# Troubleshooting a Vibedata install

Find why an install failed, pack its logs, and say who fixes it. Clean up last.

An install has three skills, in order: `preparing-studio-install`, `installing-studio`, `troubleshooting-studio-install`. Each one starts by reading where the install really is in Azure, not what the chat remembers, so a user can start at any step, in a new chat too.

The scripts are in the `installing-studio` skill's `scripts/` folder (`../installing-studio/scripts/` from this file). Run each one as `python3 <absolute path> <command> ... --json`. Do not `cd` first. Do not chain or pipe (`;`, `&&`, `|`).

## Clouds

Azure only, through the Azure Marketplace. `references/<cloud>.md` holds each cloud's detail. For AWS or Google Cloud, say these skills do not install there yet: the Cloud Installer does (`docs/user-guide/install/aws.md`, `google-cloud.md`). Offer the `checking-cloud-account` skill to check that account. Do not invent steps or commands for another cloud.

## Steps

1. **Where the install is.** You need the subscription, the application name and its resource group. The user signs in to `az`; never ask for a password or key. If a script reports not signed in, give the login command it names and wait. If your environment hides the user's `az` login (a sandbox that blocks `~/.azure`), the user runs the same script command in their own terminal and pastes its JSON output. It holds no secrets. Never set `AZURE_CONFIG_DIR`. Run `install_azure.py status --subscription S --application <name> --resource-group <rg>`.
   - `creating` or `installing`: it has not failed. Go to `installing-studio`, to watch it. With `taking_longer`, say it is slower than usual; with `dns_records`, show them: the install waits for them.
   - `succeeded`: the install works. When the user wants it removed, go to step 2, because cleanup needs the zip, then to step 4. Otherwise give its `studio_address`.
   - `failed`: go to step 2. This includes an application Azure never made: `status` then holds Azure's own error in `error_codes` and `cause`.
   - `not_found`: the name or the resource group is wrong, or the install is gone. Ask the user to check them.
   - The user pastes a `watch` output that ended with `[failed]`: it has failed, so skip `status` and go to step 2. The email draft's `Likely cause:` line is the cause; one that says the cause needs Vibedata support is `unknown`.
2. **Logs.** When `watch` already ended with `[failed]`, it made the zip (`[zip]`) and printed the email draft (`[email]`). Otherwise run `collect --application <name> --resource-group <rg> --out-dir <folder>`: it gives the zip and the draft in `email`.
3. **Cause.** Explain `cause.reason` and `cause.who` in plain words.
   - `customer`: say what to fix and who fixes it. Every next try waits for the fix: Repair, and also a cleanup with a new install, would fail the same way. Say that when you offer either. The email draft is addressed to the person in `cause.who`; show it when the user wants to ask them in writing.
   - `temporary`: suggest Repair from the Cloud Installer.
   - `unknown`: no Repair. Show the email draft as the script gave it. Ask the user to add what they saw and their name, and to attach the zip.
4. **Cleanup.** Offer it last, only after `collect` made a zip. Run `cleanup` without `--yes` first and show `remains`: the Protected Store stays until its date, and the resource group stays. Ask approval to delete the application. Then run it again with `--yes`. Azure deletes it in the background; `status` shows `not_found` when it is gone. If `next` has a command, offer it as its own approved step. For a new install after that, go to `preparing-studio-install`.

## Rules

- Never offer to widen your own access to the user's sign-in or credentials: no sandbox or permission setting, no allow list, no extra directory, no copied credential file. Not even as a choice the user may make, and not even when the user asks you to do everything yourself: never write a sentence like "if you want me to run it myself, grant my sandbox access to Azure; that's your choice". When a command cannot reach their `az` login, the user runs it in their own terminal and pastes the output. Say that this is the way, and stop there.
- Never compose an `az` command. Use the scripts, and show commands only as the scripts give them.
- Never print or save tokens or keys.
- Never run a command that changes the account without the user's approval for that action. `cleanup --yes` and `prepare --item` change the account. `status`, `watch` and `collect` only read.
- Day-2 operations (upgrade, repair, backup) are the Cloud Installer's. Point to `docs/user-guide/install/lifecycle.md`.
- Never read, open or print a key, certificate or `.pfx` file that the user names. Pass its path as a flag only.
- `references/azure.md` holds the cause classes, the support email and what cleanup leaves.
