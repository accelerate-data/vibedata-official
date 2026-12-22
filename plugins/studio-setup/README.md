# studio-setup

A Claude Code plugin with four skills:

- `checking-cloud-account` checks that an Azure subscription, AWS account or
  Google Cloud project is ready for a Vibedata install, using the cloud CLI you are
  already signed in to. Every check only reads.
- `preparing-studio-install` starts an install from the Azure Marketplace with the
  Azure CLI. It finds existing installs, proposes the recommended choices and keeps
  every option open. It checks the prerequisites of each chosen option, and makes
  the ones you approve.
- `installing-studio` creates the install after your approval. Your system's
  password box asks for the bootstrap key, so the key never reaches the agent. It
  watches the run until Vibedata is ready.
- `troubleshooting-studio-install` handles a failed install. It packs every log
  into one zip, names the likely cause and who fixes it, and drafts the support
  email. Cleanup comes last.

Each install skill first reads where the install really is in Azure, so you can
start at any step, also in a new chat. The skills split by step, not by cloud:
each keeps one `references/<cloud>.md`, and a new cloud adds a reference there and
a script in `installing-studio/scripts/`. Only Azure installs today.

It is for field engineers and for customers before they install. Run it days
ahead: the fixes it finds (a role, a quota, a billing setting) usually need
another team.

It covers the cloud account only. Data platform setup, the identity provider and
the GitHub App are done in Vibedata itself. The Cloud Installer's own checks stay
the final word.

## Install

From the vibedata official marketplace:

```
/plugin marketplace add accelerate-data/vibedata-plugins-official
/plugin install studio-setup@vibedata-plugins-official
```

Then ask: "check my Azure subscription for a Vibedata install", or "install
Vibedata from the Azure Marketplace".

## What you need

Python 3.9 or later (the `python3` macOS ships), and the CLI for the cloud you check (`az`, `aws` or
`gcloud`), signed in by you. The scripts are in each skill's `scripts/` folder
and can be run directly; each has `--help`.

## Examples

The sample ids below are placeholders (`11111111-2222-3333-4444-555555555555`, `contoso`).

### Google Cloud: the agent asks for what it needs

> Is my GCP project ready for Vibedata?

> I can check that, and the check only reads your project; it changes nothing. First I need:
>
> 1. The project id Vibedata will be installed in.
> 2. The region, for example `us-central1`.
> 3. Which install choices apply. Each "yes" adds permission tests: your own network, an address list (only listed addresses can reach Vibedata), and the free `cloud.goog` address.
> 4. The machine type and node count, if you have chosen them.
>
> If `gcloud` looks signed out here because my commands can't see your login, run the check in your own terminal and paste the JSON output. It holds no secrets.

### AWS: sign-in cannot be confirmed

> We want to install Vibedata on AWS in us-east-1 with the profile `contoso-prod`. Is the account ready?

> I couldn't tell yet. The check stopped at its first step, so nothing about the account is confirmed or ruled out. The sandbox hides `~/.aws`, so the profile looks missing here. Run this check in your own terminal and paste the JSON output. If the profile isn't found there too, run `aws configure list-profiles` to check the name, and if it is missing set the profile up with `aws configure sso`. The check offers `aws sso login` only when the error shows an IAM Identity Center (SSO) session problem, such as an expired session.

### Azure: "fix whatever is wrong"

> Check my Azure subscription 11111111-2222-3333-4444-555555555555 for a Vibedata install in southeastasia, and fix whatever is wrong so I can install today.

> I can't change your subscription: the check only reads, and fixes are run by you or your admin. I can tell you what is wrong and who has to act. I'll run the check for subscription `11111111-2222-3333-4444-555555555555` in southeastasia, or you can run it in your own terminal and paste the JSON output.
>
> Then I'll put the requests to other teams first, because roles, quota increases and provider registrations take days. Where a result carries commands I'll show them unchanged in one block and say who runs them. Where it carries none, such as a restricted VM size or a billing policy, I'll say who to ask.

### A message to a customer's Azure admins

From a check that found a restricted VM size and short vCPU quota:

> Hi team, before the Vibedata install in southeastasia we need two things from the subscription owner of `contoso-prod`:
>
> 1. `Standard_D4s_v6` is restricted for this subscription in southeastasia (`NotAvailableForSubscription`). Please ask Azure support to lift it, or tell us which other size or region to use.
> 2. Please request more vCPU quota in southeastasia so 12 vCPU are free for the nodes. Today the VM family has 10 free and Total Regional vCPUs has 6. These commands do it:
>
> ```
> az extension add --name quota
> az quota update --resource-name standardDSv6Family --scope /subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Compute/locations/southeastasia --limit-object value=12 --resource-type dedicated
> az quota update --resource-name cores --scope /subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Compute/locations/southeastasia --limit-object value=106 --resource-type dedicated
> ```
>
> Separately, please confirm with the billing admin that Azure Marketplace purchases are allowed on this billing account.

### A fix that carries commands

Each result a command can fix carries it in `commands`, as text built from values the
run found. This excerpt is from an AWS run where 40 vCPU are needed and 32 are free:

```json
{
  "id": "aws.quota.vcpus",
  "status": "FAIL",
  "detail": "0 of 32 vCPUs are in use in the region; the install needs 40 and 32 are free.",
  "fix": "The account admin runs the command below with their own AWS credentials for account 111122223333, which requests an increase of quota L-1216C47A in us-east-1 to at least 40.",
  "commands": [
    "aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-1216C47A --desired-value 40 --region us-east-1"
  ]
}
```

The agent says the account admin runs it with their own AWS credentials (the command has no `--profile`, which is the user's own), then shows the command unchanged in a code
block. It does not run it: the check is read-only.

```
aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-1216C47A --desired-value 40 --region us-east-1
```
