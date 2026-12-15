---
name: preparing-studio-install
description: Use when someone wants to install, deploy, launch or set up Studio or Vibedata in their cloud (the Azure Marketplace today), at the start - finding existing installs, choosing the options, and checking or making every prerequisite before the install starts.
---

# Preparing a Studio install

The first step of an install. Propose the recommended choices, keep every option open, and make sure every prerequisite of every chosen option is ready. Then hand over to `installing-studio`.

An install has three skills, in order: `preparing-studio-install`, `installing-studio`, `troubleshooting-studio-install`. Each one starts by reading where the install really is in Azure, not what the chat remembers, so a user can start at any step, in a new chat too.

The scripts are in the `installing-studio` skill's `scripts/` folder (`../installing-studio/scripts/` from this file). Run each one as `python3 <absolute path> <command> ... --json`. Do not `cd` first. Do not chain or pipe (`;`, `&&`, `|`).

## Clouds

Azure only, through the Azure Marketplace. `references/<cloud>.md` holds each cloud's detail. For AWS or Google Cloud, say these skills do not install there yet: the Cloud Installer does (`docs/user-guide/install/aws.md`, `google-cloud.md`). Offer the `checking-cloud-account` skill to check that account. Do not invent steps or commands for another cloud.

## Steps

1. **Where the install is.** Ask for the subscription and region, if the request does not give them. The user signs in to `az`; never ask for a password or key. If a script reports not signed in, give the login command it names and wait. If your environment hides the user's `az` login (a sandbox that blocks `~/.azure`), the user runs the same script command in their own terminal and pastes its JSON output. It holds no secrets. Never set `AZURE_CONFIG_DIR`. Run `install_azure.py find --subscription S`.
   - The user's application is already there, in any state: go to `installing-studio`. Its first step reads the real phase with `status` and goes on from there.
   - Other installs or leftovers: show them. Suggest a new application name, or cleanup with `troubleshooting-studio-install` for an install the user no longer wants.
2. **Choices.** Show the recommended choices in one block: public access, Vibedata's own domain, a new network, `Standard_D4s_v6` × 3 nodes, the default pod sizes, Microsoft-managed keys, plan `production`. Ask only for the application name. Say every choice stays open, and list them: private install, own domain, own network and subnet, own key, VM size, nodes, pods, pod limits, storage access, allowed addresses, tags. Take what the user changes. `references/azure.md` maps each choice to its flags.
3. **Prerequisites.** Run `review` with the chosen flags. It runs the account check with the same choices and lists every prerequisite of the default path and of each chosen option. For each item:
   - `ready: true`: nothing to do.
   - `ready: false` and `makeable: true`, and the user has the rights: offer to make it. Ask approval for that one item. Then run `install_azure.py prepare --item <item>` with the same flags.
   - `ready: false` otherwise: give `steps` verbatim and name the role in `who`. The user sends them to that person.
   - `ready: null`: the check cannot see it. Ask the person in `who` to confirm it, with `steps`.
   - Explain each entry in `findings` with the `checking-cloud-account` skill's `references/azure.md`. Run `review` again after each fix.
4. **Ready.** When `valid` is true, show `values`. Then go to `installing-studio`, with the `create_command` that `review` gave.

## Rules

- Never offer to widen your own access to the user's sign-in or credentials: no sandbox or permission setting, no allow list, no extra directory, no copied credential file. Not even as a choice the user may make, and not even when the user asks you to do everything yourself: never write a sentence like "if you want me to run it myself, grant my sandbox access to Azure; that's your choice". When a command cannot reach their `az` login, the user runs it in their own terminal and pastes the output. Say that this is the way, and stop there.
- Never compose an `az` command. Use the scripts, and show commands only as the scripts give them.
- Never print or save tokens or keys.
- Never run a command that changes the account without the user's approval for that action. `prepare --item` changes the account. `find` and `review` only read.
- Never ask for the bootstrap key: `installing-studio` takes it in a password box. Never read, open or print a key, certificate or `.pfx` file that the user names. Pass its path as a flag only.
- The user guide is the source for every choice: `docs/user-guide/install/azure.md`, published at https://docs.getvibedata.ai.
