---
name: checking-cloud-account
description: Use when someone wants to check or validate their Azure, AWS or Google Cloud (GCP) account for a Studio or Vibedata install, run a preflight, or asks whether their cloud is ready, what the install needs from their cloud admin, or whether their quota, roles or billing are enough.
---

# Checking a cloud account for a Studio install

Read-only. Run the check script for the cloud, then explain what it found and who must act.
The Cloud Installer's own checks stay the final word; these catch problems days earlier,
while fixes that need other teams can still be requested.

## Steps

1. Ask which cloud: Azure, AWS or Google Cloud. Ask for what they know, and use the script defaults otherwise. Only these are required: the Azure location (the subscription may be the one `az` has selected), the AWS region, and the Google Cloud project and region. If a required one is missing, ask for it and wait; never run the check with an invented value. Everything else is optional: when the request does not say, run with the default and mention it, rather than waiting.
   - Azure: subscription, location, and the route (`marketplace`, the default, or `installer` for the Cloud Installer). On the installer route, if the request names an existing resource group the install will use, pass it as `--resource-group RG`; if it does not, run without it and say the result assumes the installer creates the group.
   - AWS: profile and region.
   - Google Cloud: project id and region, and three install choices that add permission tests when switched on (leaving them off tests fewer permissions):
     - Your own network (the install uses a network you already have): `--own-network`.
     - An address list (only listed addresses may reach Studio, through Cloud Armor): `--address-list`.
     - The free address (a free `cloud.goog` name instead of your own domain, so no Cloud DNS): `--free-address`.
   - Node size and count, if chosen (`--vm-size` / `--instance-type` / `--machine-type`, and `--nodes`).
2. Make sure the right CLI is signed in to the right account. The user signs in; never ask for or handle a password or key. If the script reports not signed in, give the user the login command from its `commands` (when it has none, follow its `fix`) and wait. If your environment hides the user's CLI login (a sandbox that blocks `~/.aws`, `~/.azure` or `~/.config/gcloud`), ask the user to run the same command in their own terminal and paste the JSON output: it holds no secrets. Do not suggest loosening sandbox or permission settings to reach their credentials, and do not offer it as an option the user may choose: running the check in their own terminal is the only route. Do not work around a hidden login either: set no variable that points the CLI at the user's own configuration (`CLOUDSDK_CONFIG`, `AZURE_CONFIG_DIR`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE`), and do not list or read those folders. The script makes every cloud read, so run no cloud CLI command yourself.
3. Run the script with `--json`, by its absolute path in the `scripts/` folder next to this file. Start the command with `python3`, do not `cd` first, and do not chain or pipe it (`;`, `&&`, `|`), so a `Bash(python3:*)` permission rule matches it. The JSON `summary` already counts each status, so there is no need to echo the exit code:
   - `python3 <scripts>/check_azure.py --subscription S --location L --json`
   - `python3 <scripts>/check_aws.py --profile P --region R --json`
   - `python3 <scripts>/check_gcp.py --project P --region R --json`
4. Explain every result that is not PASS in plain words, with who must act (cloud admin, billing admin, the user). Use `references/<cloud>.md` for what each check means and what to ask whom. Put requests to other teams first: they take days. Then the user's own fixes. When a result has `commands`, show them verbatim in one code block, unchanged and in order, and say who runs them (the `fix` says). Never run them yourself.
5. Offer to run the script again after fixes.

## Reading results

- `FAIL` blocks the install. `WARN` works but needs attention. `UNKNOWN` means the read failed or was refused, so nothing is proven either way. When the check stops at sign-in or a result is UNKNOWN, do not answer "no" or "not yet" to whether the account is ready: say it could not be checked, and why. `MANUAL` cannot be checked from the CLI: relay who must confirm what.
- Exit code: 0 clean, 1 any FAIL, 2 any UNKNOWN and no FAIL. Exit 0 means none of these checks found a blocker, not that the install will pass: the Cloud Installer checks more (Filestore and address quotas on Google Cloud, DNS, and others listed in the references).

## Installing

To install Studio from the Azure Marketplace, use the `preparing-studio-install` skill: it runs this check again with the install choices. This skill stays read-only.

## Rules

- Never run a command that changes the account, even to fix a finding. Propose the change for the user or their admin; show a command only as text: the `commands` a result carries, verbatim; when a result has none, a command named in its `fix` text, as written there; and a command the `fix` names as the alternative to one in `commands` (for example `gcloud iam roles update` when the role exists), as written in the `fix`. Never compose a command of your own.
- Never print or save tokens, keys or session data.
- Do not repeat the full requirements. Point to the docs: `docs/user-guide/install/azure.md`, `aws.md`, `google-cloud.md` and `how-it-works.md`, published at https://docs.getvibedata.ai.
- The AWS policy and the Google role are fetched from https://docs.getvibedata.ai/aws-iam-policy.json and /gcp-installer-role.yaml. Offline, pass `--policy-file` / `--role-file` with a local copy.
