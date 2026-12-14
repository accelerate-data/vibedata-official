# AWS checks

Source: `docs/user-guide/install/aws.md`; the thresholds mirror `cli/cloud-installer/src/server/preflight/`
(`requirements.ts`, `aws-quota.ts`, `aws-permission-probe.ts`).

| Check id                      | What it means                                                                                                             | If not PASS, ask                                                                              |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `aws.signin.identity`         | `aws sts get-caller-identity` works; reports account and principal.                                                       | The user signs in: `aws sso login --profile P`, or `aws configure`.                           |
| `aws.permissions.policy`      | IAM simulates every action of the published policy (https://docs.getvibedata.ai/aws-iam-policy.json) for the caller.      | The AWS admin attaches the policy to the role or user. An SCP denial: the organization admin. |
| `aws.instance-type.offered`   | The type is offered in the region and is x86_64, at least 4 vCPU and 16 GiB, not burstable, accelerated, HPC or Graviton. | The user picks another type or region.                                                        |
| `aws.quota.vcpus`             | Quota `L-1216C47A` (Running On-Demand Standard) minus running standard-family vCPUs is at least nodes x vCPUs.            | The account admin requests a Service Quotas increase.                                         |
| `aws.quota.elastic-ips`       | Quota `L-0263D0A3` has 3 free: one NAT gateway address and two for the entrance.                                          | Release unused addresses, or request an increase.                                             |
| `aws.organization.membership` | Informational: whether the account is in an AWS Organization. WARN when the read is refused.                              | The AWS admin: which SCPs apply.                                                              |

Each result that a command can fix carries it in `commands` (text only, built from the account and region the run found; only the user's own `aws sso login` carries `--profile`, because the policy and quota commands are run by an admin with their own credentials): sign-in (`aws sso login`, only when the error shows an IAM Identity Center (SSO) session problem, matched on specific phrases such as "token has expired" or "error loading SSO token"; a missing profile gets prose), the policy create and attach for an IAM user or non-SSO role, and the vCPU and Elastic IP quota increases. An SSO permission set gets no policy commands. An SCP, permissions boundary or explicit deny does not remove them: the fix names who must lift that denial, since attaching the policy cannot. The commands name a local `--policy-file` by its basename; `create-policy` fails if `VibedataInstaller` already exists, so the fix says to run only the attach command then.

## Traps

- The Cloud Installer's own permission probe (one real call per service) is authoritative. Simulation is a model of the policy and can disagree with a real call.
- Wildcard entries such as `ec2:*` cannot be simulated. They are tried through one representative probe action each, not in full. An entry with no probe action (for example `cloudformation:*`) is not simulated at all: the result is WARN listing them, and the Cloud Installer's own probe checks them. PASS means everything in the policy was covered. If nothing could be simulated the result is UNKNOWN.
- An SSO session ARN (`assumed-role/AWSReservedSSO_.../name`) is resolved with `iam get-role` to the role's real ARN, which includes `aws-reserved/sso.amazonaws.com/`. That needs `iam:GetRole`.
- UNKNOWN on permissions with "refused" means `iam:SimulatePrincipalPolicy` (or `iam:GetRole`) is not allowed. Both are in the published policy; the admin can add them or the user can rely on the installer.
- The instance count is capped. A region with many running instances gives UNKNOWN, never a partial pass.
- `aws login` users also need the managed policy `SignInLocalDevelopmentAccess`; it is not in the published policy.
