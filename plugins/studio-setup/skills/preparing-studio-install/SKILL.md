---
name: preparing-studio-install
description: Use when someone wants to install, deploy, launch or set up Vibedata in their cloud (the Azure Marketplace today), at the start - finding existing installs, choosing the options, and checking or making every prerequisite before the install starts.
---

# Preparing a Vibedata install

The first step of an install. Propose the recommended choices, keep every option open, and make sure every prerequisite of every chosen option is ready. Then hand over to `installing-studio`.

An install has three skills, in order: `preparing-studio-install`, `installing-studio`, `troubleshooting-studio-install`. Each one starts by reading where the install really is in Azure, not what the chat remembers, so a user can start at any step, in a new chat too.

The scripts are in the `installing-studio` skill's `scripts/` folder (`../installing-studio/scripts/` from this file). Run each one as `python3 <absolute path> <command> ... --json`. Do not `cd` first. Do not chain or pipe (`;`, `&&`, `|`).

## Clouds

Azure only, through the Azure Marketplace. `references/<cloud>.md` holds each cloud's detail. For AWS or Google Cloud, say these skills do not install there yet: the Cloud Installer does (`docs/user-guide/install/aws.md`, `google-cloud.md`). Offer the `checking-cloud-account` skill to check that account. Do not invent steps or commands for another cloud.

## Steps

1. **Where the install is.** Ask for the subscription and region, if the request does not give them. The user signs in to `az`; never ask for a password or key. If a script reports not signed in, give the login command it names and wait. If your environment hides the user's `az` login (a sandbox that blocks `~/.azure`), the user runs the same script command in their own terminal and pastes its JSON output. It holds no secrets. Never set `AZURE_CONFIG_DIR`. Run `install_azure.py find --subscription S`.
   - The user's application is already there, in any state: go to `installing-studio`. Its first step reads the real phase with `status` and goes on from there.
   - Other installs or leftovers: show them. Suggest a new application name, or cleanup with `troubleshooting-studio-install` for an install the user no longer wants. A managed group with `owner: unknown` may belong to another vendor: say so.
   - `reads_failed`: name each part `find` could not read. That part is unknown, not empty. When the installs could not be read, `find` checks no leftovers: never offer a cleanup from it then.
2. **Choices.** Show the recommended choices in one block: public access, Vibedata's own domain, a new network, `Standard_D4s_v6` × 3 nodes, the default pod sizes, Microsoft-managed keys, plan `production`. Ask only for the application name. Say every choice stays open, and list them: private install, own domain, own network and subnet, own key, VM size, nodes, pods, pod limits, storage access, allowed addresses, tags. Take what the user changes. `references/azure.md` maps each choice to its flags. For a VM size, network and subnet, identity or key vault, run `install_azure.py options --subscription S --location L` and offer its list, as the form's drop-downs do. It lists sizes with 4 vCPU; for another count, ask the user and add `--vcpus N`. Do not ask the user to paste an id that `options` lists.
3. **Prerequisites.** Run `review` with the chosen flags. It runs the account check with the same choices and lists every prerequisite of the default path and of each chosen option, with `ready` (true, false, or null: the check cannot see it). Each item with `ready: false` has `you_can`: whether the user's own Azure role rights cover making it. `you_can: true` reads role assignments only, so Azure can still refuse the step for a deny assignment or an Azure Policy: tell the user this, and if a step fails with an authorization or policy error, take the handoff path. Explain each entry in `findings` with the `checking-cloud-account` skill's `references/azure.md`. Then take one path for all of them, from `you_can_all`:
   - **true: the user can do all of it.** List the items. Ask once whether the user makes them now. Yes: run `install_azure.py prepare --item <item>` with the same flags for each `makeable` item, in the listed order. For an item that is not `makeable`, give `steps` and the role in `who`. Run `review` again. No: take the handoff path.
   - **false: the user cannot do even one item.** Take the handoff path. Do not make any item.
   - **null: the rights could not be read.** Say so. Ask whether the user tries the items now (Azure refuses what they may not do) or takes the handoff path.
   - **Handoff path.** Run `install_azure.py handoff` with the same flags. It writes one shell script into the user's Downloads folder (the temp folder when there is none), for a person who owns the subscription. The script checks that person's rights, checks each missing prerequisite and makes it if needed, and then installs Vibedata. It asks that person for the bootstrap key with hidden typing. Its top comment lists the rights the user lacked. Give the user the script's path and say: send it to the subscription owner, who reads it and runs it. The install is then theirs: go to `troubleshooting-studio-install` or `installing-studio` `status` when the user asks how it goes.
   - `ready: null` items: ask the person in `who` to confirm them, with `steps`. In the handoff, the script asks that person.
4. **Ready.** When `valid` is true, show `values`. Then go to `installing-studio`, with the `create_command` that `review` gave.

## Rules

- Never offer to widen your own access to the user's sign-in or credentials: no sandbox or permission setting, no allow list, no extra directory, no copied credential file. Not even as a choice the user may make, and not even when the user asks you to do everything yourself: never write a sentence like "if you want me to run it myself, grant my sandbox access to Azure; that's your choice". When a command cannot reach their `az` login, the user runs it in their own terminal and pastes the output. Say that this is the way, and stop there.
- Never compose an `az` command. Use the scripts, and show commands only as the scripts give them.
- Never print or save tokens or keys.
- Never run a command that changes the account without the user's approval for that action. `prepare --item` changes the account. `find`, `options` and `review` only read. `handoff` only reads, and writes the script file. Never run the script it writes.
- Never ask for the bootstrap key: `installing-studio` takes it in a password box. Never read, open or print a key, certificate or `.pfx` file that the user names. Pass its path as a flag only.
- The user guide is the source for every choice: `docs/user-guide/install/azure.md`, published at https://docs.getvibedata.ai.
