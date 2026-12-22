#!/usr/bin/env python3
"""Read-only check that an AWS account is ready for a Vibedata install.

Runs the same core checks the Cloud Installer runs in its wizard, from the
operator's AWS CLI login, ahead of the install. It only reads.

The Cloud Installer's own permission probe (one real call per AWS service) is
authoritative. This script asks IAM to simulate the published policy instead,
which needs `iam:SimulatePrincipalPolicy` and can disagree with a real call.

Exit code: 0 no FAIL/UNKNOWN, 1 any FAIL, 2 any UNKNOWN and no FAIL.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import sys

from _common import (
    FAIL,
    PASS,
    UNKNOWN,
    WARN,
    CliError,
    Http,
    Report,
    Result,
    Runner,
    chunks,
    cli_json,
    cmd,
    emit,
    load_text_source,
    needs_file_sentence,
    positive_int,
    refused,
    source_file_commands,
    subprocess_runner,
    unknown_from,
    urllib_http,
)

POLICY_URL = "https://docs.getvibedata.ai/aws-iam-policy.json"
# The name the published policy is created under. Nothing looks it up, so a second
# `create-policy` fails; the fix text tells the admin to skip it when the policy exists.
POLICY_NAME = "VibedataInstaller"

# cli/cloud-installer/src/server/preflight/requirements.ts AWS_RECOMMENDED_INSTANCE_TYPE
DEFAULT_INSTANCE_TYPE = "m6i.xlarge"
# cli/cloud-installer/src/shared/cluster-sizing.ts NODE_COUNT and MAX_NODE_COUNT
DEFAULT_NODES = 3
MAX_NODES = 10

# cli/cloud-installer/src/server/preflight/requirements.ts MIN_VCPUS_NEW_CLUSTER, MIN_MEMORY_GIB
MIN_VCPUS = 4
MIN_MEMORY_GIB = 16
# cli/cloud-installer/src/server/preflight/requirements.ts AWS_INSTANCE_TYPE
AWS_INSTANCE_TYPE = re.compile(r"^([a-z]+)(\d+)([a-z-]*)\.(nano|micro|small|medium|large|xlarge|\d+xlarge)$")
# cli/cloud-installer/src/server/preflight/requirements.ts AWS_FAMILY_LEFT_OUT
AWS_FAMILY_LEFT_OUT = re.compile(r"^(t|p|g|inf|trn|f|dl|vt|hpc)$")

# cli/cloud-installer/src/server/preflight/aws-quota.ts NODES_QUOTA_CODE
NODES_QUOTA_CODE = "L-1216C47A"
# cli/cloud-installer/src/server/preflight/aws-quota.ts ADDRESSES_QUOTA_CODE
ADDRESSES_QUOTA_CODE = "L-0263D0A3"
# cli/cloud-installer/src/server/preflight/aws-quota.ts STANDARD_FAMILY, OWN_QUOTA_FAMILY
STANDARD_FAMILY = re.compile(r"^[acdhimrtz]")
OWN_QUOTA_FAMILY = re.compile(r"^(inf|dl|trn|hpc)")
# cli/cloud-installer/src/server/preflight/preflight-engine.ts NAT_ADDRESSES and
# ENTRANCE_ADDRESSES_PER_GENERATION: a first install has one generation.
ADDRESSES_NEEDED = 1 + 2 * 1

# Instances read before the count is reported as incomplete. The installer caps
# by pages (aws-quota.ts MAX_PAGES); here the cap is on items, because the CLI
# does the paging.
MAX_INSTANCE_ITEMS = 5000
INSTANCE_PAGE_SIZE = 1000
# IAM takes many action names per call; this keeps each argv short.
SIMULATE_CHUNK = 50
MAX_SIMULATE_CHUNKS = 40

# cli/cloud-installer/src/server/preflight/aws-permission-probe.ts awsProbeTable:
# the concrete action the installer probes per service. A wildcard entry in the
# published policy (`ec2:*`) cannot be simulated, so it is tested through these.
PROBE_ACTIONS = [
    "ec2:DescribeVpcs",
    "ec2:CreateVpc",
    "ec2:AllocateAddress",
    "iam:GetRole",
    "iam:CreateRole",
    "iam:AttachRolePolicy",
    "eks:ListClusters",
    "elasticfilesystem:DescribeFileSystems",
    "elasticloadbalancing:DescribeLoadBalancers",
    "secretsmanager:ListSecrets",
    "s3:ListAllMyBuckets",
    "route53:ListHostedZones",
    "acm:ListCertificates",
    "servicequotas:GetServiceQuota",
    "cloudfront:ListDistributions",
    "wafv2:ListWebACLs",
]


# ---------------------------------------------------------------------------
# Rules


def instance_type_name_ok(name: str) -> bool:
    """cli/cloud-installer/src/server/preflight/requirements.ts isOfferedAwsInstanceType."""
    parsed = AWS_INSTANCE_TYPE.match(name)
    if not parsed:
        return False
    family, features, size = parsed.group(1), parsed.group(3), parsed.group(4)
    if AWS_FAMILY_LEFT_OUT.match(family):
        return False
    if "g" in features:  # Graviton (Arm)
        return False
    if size == "xlarge":
        vcpus = 4
    elif size.endswith("xlarge"):
        vcpus = int(size[: -len("xlarge")]) * 4
    else:
        vcpus = 2
    return vcpus >= MIN_VCPUS


def instance_problems(name: str, info: dict) -> list[str]:
    """cli/cloud-installer/src/server/preflight/requirements.ts suitsNewCluster."""
    problems = []
    if not instance_type_name_ok(name):
        problems.append(
            "the name marks a burstable, accelerated, HPC or Graviton family, or fewer than 4 vCPU"
        )
    vcpus = (info.get("VCpuInfo") or {}).get("DefaultVCpus", 0)
    memory_gib = ((info.get("MemoryInfo") or {}).get("SizeInMiB", 0)) / 1024
    archs = (info.get("ProcessorInfo") or {}).get("SupportedArchitectures") or []
    if "x86_64" not in archs:
        problems.append("it is not x86_64")
    if info.get("BurstablePerformanceSupported") is True:
        problems.append("it is burstable")
    if any(k in info for k in ("GpuInfo", "FpgaInfo", "InferenceAcceleratorInfo")):
        problems.append("it has an accelerator")
    if vcpus < MIN_VCPUS:
        problems.append(f"it has {vcpus} vCPU (needs at least {MIN_VCPUS})")
    if memory_gib < MIN_MEMORY_GIB:
        problems.append(f"it has {memory_gib:g} GiB (needs at least {MIN_MEMORY_GIB})")
    return problems


def policy_actions(text: str) -> list[str]:
    """Every action an Allow statement of the policy grants, once each, in order."""
    document = json.loads(text)
    statements = document.get("Statement", [])
    if isinstance(statements, dict):
        statements = [statements]
    seen: dict[str, None] = {}
    for statement in statements:
        if statement.get("Effect") != "Allow":
            continue
        actions = statement.get("Action", [])
        for action in [actions] if isinstance(actions, str) else actions:
            seen.setdefault(action, None)
    return list(seen)


def expand_actions(actions: list[str]) -> tuple[list[str], list[str]]:
    """(concrete actions to simulate, wildcard entries nothing could stand in for)."""
    concrete: dict[str, None] = {}
    untested: list[str] = []
    for action in actions:
        if "*" not in action and "?" not in action:
            concrete.setdefault(action, None)
            continue
        matches = [p for p in PROBE_ACTIONS if fnmatch.fnmatchcase(p.lower(), action.lower())]
        if matches:
            for match in matches:
                concrete.setdefault(match, None)
        else:
            untested.append(action)
    return list(concrete), untested


def principal_for_simulation(arn: str) -> tuple[str, str]:
    """(kind, value): `arn` to simulate as is, `role` (a role name to resolve), or `unsupported`."""
    parts = arn.split(":", 5)
    resource = parts[5] if len(parts) == 6 else ""
    if resource.startswith("assumed-role/"):
        return "role", resource.split("/")[1]
    if resource.startswith("user/"):
        return "arn", arn
    if resource == "root":
        return "unsupported", "the account root user"
    if resource.startswith("federated-user/"):
        return "unsupported", "a federated user"
    return "unsupported", resource or arn


def aws_cmd(*parts: str, region: str | None = None) -> str:
    """One `aws` line to paste. No --profile: an admin runs these with their own credentials."""
    argv = ["aws", *parts]
    if region:
        argv += ["--region", region]
    return cmd(*argv)


def sso_login(profile: str | None) -> str:
    """The user's own login, the one command that carries their profile."""
    return cmd("aws", "sso", "login", *(["--profile", profile] if profile else []))


def iam_principal(arn: str) -> tuple[str, str, str] | None:
    """(account, "user" or "role", name) for a principal a policy can be attached to.

    The caller passes the resolved ARN (`iam get-role` for a role), so a role's name is
    its last path segment: attach-role-policy takes the name, not the path. An SSO
    permission set is not attachable from the account (its policies come from IAM
    Identity Center), so it, the root user and a federated user give None.
    """
    parts = arn.split(":", 5)
    if len(parts) != 6:
        return None
    resource = parts[5]
    kind, _, rest = resource.partition("/")
    name = rest.split("/")[-1] if rest else ""
    if not name or "AWSReservedSSO_" in resource:
        return None
    if kind == "user":
        return parts[4], "user", name
    if kind == "role":
        return parts[4], "role", name
    return None


def attach_policy_commands(arn: str, policy_location: str) -> list[str]:
    """Download (when published at a URL), create and attach the installer policy.

    No --profile: the AWS admin runs these with their own credentials, not the user's.

    A local policy file is named by its basename, never by a path from this machine:
    the admin runs the commands elsewhere, with that file beside them.
    """
    principal = iam_principal(arn)
    if principal is None:
        return []
    account, kind, name = principal
    commands, document = source_file_commands(policy_location, "aws-iam-policy.json")
    commands.append(
        aws_cmd(
            "iam",
            "create-policy",
            "--policy-name",
            POLICY_NAME,
            "--policy-document",
            f"file://{document}",
        )
    )
    commands.append(
        aws_cmd(
            "iam",
            f"attach-{kind}-policy",
            f"--{kind}-name",
            name,
            "--policy-arn",
            f"arn:aws:iam::{account}:policy/{POLICY_NAME}",
        )
    )
    return commands


def free_quota(value: float, in_use: float) -> float:
    return max(0.0, value - in_use)


# ---------------------------------------------------------------------------
# aws access


def aws(
    runner: Runner, args: list[str], profile: str | None, region: str | None, timeout: int = 120
) -> object:
    argv = ["aws", *args, "--output", "json", "--no-cli-pager"]
    if profile:
        argv += ["--profile", profile]
    if region:
        argv += ["--region", region]
    return cli_json(runner, argv, timeout=timeout, env={"AWS_PAGER": ""})


# Specific phrases only: a bare "sso" also appears in an endpoint such as
# portal.sso.us-east-1.amazonaws.com and in profile names.
SSO_SESSION_PHRASES = (
    "token has expired",
    "error loading sso token",
    "sso session",
    "the sso session associated",
    "aws sso login",
)


def sso_session_problem(error: CliError) -> bool:
    """True when the failure shows an IAM Identity Center session that needs `aws sso login`.

    A missing profile or a transport error that merely names an SSO host does not match.
    """
    if error.kind != "failed":
        return False
    text = f"{error} {error.stderr}".lower()
    return any(phrase in text for phrase in SSO_SESSION_PHRASES)


def signed_in(runner: Runner, profile: str | None, region: str, report: Report) -> dict | None:
    rid, title = "aws.signin.identity", "Signed in to AWS"
    sso_fix = (
        "Your IAM Identity Center session needs a new login. Run the command below yourself, "
        "then run this check again."
    )
    setup_fix = (
        "Check the profile name with `aws configure list-profiles`. If it is not listed, set one up "
        "with `aws configure sso` (IAM Identity Center) or `aws configure` (access keys), sign in, "
        "then run this check again."
    )
    try:
        identity = aws(runner, ["sts", "get-caller-identity"], profile, region)
    except CliError as error:
        if error.kind == "missing":
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    "The AWS CLI (`aws`) is not on PATH.",
                    "Install the AWS CLI v2, sign in (`aws sso login` for IAM Identity Center, or "
                    "`aws configure` for access keys), then run this check again.",
                )
            )
        else:
            if sso_session_problem(error):
                report.add(
                    Result(
                        rid,
                        title,
                        UNKNOWN,
                        f"Not signed in to AWS: {error}",
                        sso_fix,
                        [sso_login(profile)],
                    )
                )
            else:
                report.add(Result(rid, title, UNKNOWN, f"Not signed in to AWS: {error}", setup_fix))
        return None
    identity = identity if isinstance(identity, dict) else {}
    report.add(
        Result(rid, title, PASS, f"Account {identity.get('Account', '?')} as {identity.get('Arn', '?')}.")
    )
    return identity


def denied_fix(
    commands: list[str], causes: set[str], policy_location: str, account: str, plain_denial: bool
) -> str:
    needs = []
    if "scp" in causes:
        needs.append("the organization admin must lift the SCP denial")
    if "boundary" in causes:
        needs.append("the owner of the permissions boundary must allow the action")
    if "explicit" in causes:
        needs.append("an explicit deny must be removed from the identity's policies")
    if not plain_denial:
        # Every denial comes from above: attaching the policy would change nothing.
        text = "; ".join(needs)
        return f"Attaching the policy would not help. {text[0].upper()}{text[1:]}."
    if not commands:
        return (
            "The AWS admin must attach the published policy to this role or user (for an SSO role, add "
            "it to the permission set). For an SCP or permissions boundary denial, the organization admin "
            "must allow the action for this account."
        )
    fix = (
        "The AWS admin runs the commands below with their own AWS credentials for "
        f"{whose(account)} to create the published policy and attach it to this role or user. If a policy named "
        f"{POLICY_NAME} already exists, skip create-policy and run only the attach command."
    )
    fix += needs_file_sentence(policy_location, os.path.basename(policy_location), "--policy-file")
    if needs:
        fix += (
            " Attaching the policy fixes the rest, but it cannot lift every denial: " + "; ".join(needs) + "."
        )
    return fix


def check_permissions(
    runner: Runner,
    http: Http,
    identity: dict,
    profile: str | None,
    region: str,
    policy_location: str,
    report: Report,
) -> None:
    rid, title = "aws.permissions.policy", "Caller holds the installer's published IAM policy"
    fix_sim = (
        "Ask the AWS admin to allow `iam:SimulatePrincipalPolicy` and `iam:GetRole` for you (both are in the "
        "published policy), or rely on the Cloud Installer's own permission probe, which is authoritative."
    )
    try:
        actions = policy_actions(load_text_source(policy_location, http))
    except (OSError, ValueError) as error:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"The policy file could not be read: {error}",
                "Pass --policy-file with a local copy of the published policy.",
            )
        )
        return
    concrete, untested = expand_actions(actions)
    if not concrete:
        # An empty simulation proves nothing; it must never read as "all allowed".
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                "Nothing could be simulated: the policy file yields no concrete action to test.",
                "Pass --policy-file with the published policy, or rely on the Cloud Installer's own permission probe.",
            )
        )
        return
    if len(concrete) > SIMULATE_CHUNK * MAX_SIMULATE_CHUNKS:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"The policy lists more than {SIMULATE_CHUNK * MAX_SIMULATE_CHUNKS} actions; not all were simulated.",
                "Pass a smaller --policy-file.",
            )
        )
        return
    kind, value = principal_for_simulation(identity.get("Arn", ""))
    if kind == "unsupported":
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"IAM cannot simulate {value}.",
                "Sign in as an IAM user or an assumed role, or rely on the Cloud Installer's own probe.",
            )
        )
        return
    arn = value
    if kind == "role":
        # An SSO session's ARN carries the session name and drops the role's
        # path (`aws-reserved/sso.amazonaws.com/...`), which simulation needs.
        try:
            role = aws(runner, ["iam", "get-role", "--role-name", value], profile, region)
        except CliError as error:
            report.add(unknown_from(error, rid, title, f"Reading role {value}", fix_sim))
            return
        arn = ((role or {}).get("Role") or {}).get("Arn", "") if isinstance(role, dict) else ""
        if not arn:
            report.add(Result(rid, title, UNKNOWN, f"IAM returned no ARN for role {value}.", fix_sim))
            return

    denied: list[str] = []
    # What each denial needs besides the policy: an attached policy cannot lift an
    # SCP, a boundary or an explicit deny, so the fix names who must.
    causes: set[str] = set()
    # An attached policy fixes a denial only when no SCP or boundary is the cause.
    plain_denial = False
    evaluated: set[str] = set()
    for batch in chunks(concrete, SIMULATE_CHUNK):
        try:
            data = aws(
                runner,
                ["iam", "simulate-principal-policy", "--policy-source-arn", arn, "--action-names", *batch],
                profile,
                region,
            )
        except CliError as error:
            report.add(unknown_from(error, rid, title, "Simulating the policy", fix_sim))
            return
        for entry in (data or {}).get("EvaluationResults", []) if isinstance(data, dict) else []:
            name = entry.get("EvalActionName", "")
            evaluated.add(name.lower())
            if entry.get("EvalDecision") == "allowed":
                continue
            why = "not allowed"
            # IAM reports an SCP or boundary denial as explicitDeny with the detail
            # marking where it came from, so "explicit" means the identity's own policy
            # only when neither detail says no.
            by_scp = (entry.get("OrganizationsDecisionDetail") or {}).get("AllowedByOrganizations") is False
            by_boundary = (entry.get("PermissionsBoundaryDecisionDetail") or {}).get(
                "AllowedByPermissionsBoundary"
            ) is False
            if by_scp:
                why = "denied by an organization policy (SCP)"
                causes.add("scp")
            if by_boundary:
                if not by_scp:
                    why = "denied by the permissions boundary"
                causes.add("boundary")
            if not by_scp and not by_boundary:
                plain_denial = True
                if entry.get("EvalDecision") == "explicitDeny":
                    why = "explicitly denied"
                    causes.add("explicit")
            denied.append(f"{name} ({why})")
    unread = [a for a in concrete if a.lower() not in evaluated]
    if unread:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"IAM returned no verdict for {len(unread)} action(s), for example {unread[0]}.",
                fix_sim,
            )
        )
        return
    note = f" Wildcard entries not simulated: {', '.join(untested)}." if untested else ""
    if denied:
        shown = "; ".join(denied[:30]) + (f"; and {len(denied) - 30} more" if len(denied) > 30 else "")
        commands = attach_policy_commands(arn, policy_location) if plain_denial else []
        fix = denied_fix(commands, causes, policy_location, identity.get("Account") or "", plain_denial)
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{len(denied)} of {len(concrete)} simulated actions are denied for {arn}: {shown}.{note}",
                fix,
                commands,
            )
        )
        return
    if untested:
        report.add(
            Result(
                rid,
                title,
                WARN,
                f"All {len(concrete)} simulated actions are allowed for {arn}, but these published wildcard "
                f"entries were not simulated: {', '.join(untested)}.",
                "The Cloud Installer's own probe checks these.",
            )
        )
        return
    probed = [a for a in actions if ("*" in a or "?" in a)]
    via = (
        f" Wildcard entries ({', '.join(probed)}) were tried through one representative action each, not in full."
        if probed
        else ""
    )
    report.add(
        Result(
            rid,
            title,
            PASS,
            f"All {len(concrete)} simulated actions are allowed for {arn}.{via}",
        )
    )


def check_instance_type(
    runner: Runner, profile: str | None, region: str, instance_type: str, report: Report
) -> dict | None:
    rid, title = "aws.instance-type.offered", "Instance type offered here and suitable for nodes"
    fix_read = (
        "Check the instance type in the EC2 console (Instance types) for the region, or pick another type."
    )
    try:
        offered = aws(
            runner,
            [
                "ec2",
                "describe-instance-type-offerings",
                "--location-type",
                "region",
                "--filters",
                f"Name=location,Values={region}",
                f"Name=instance-type,Values={instance_type}",
            ],
            profile,
            region,
        )
        listed = (offered or {}).get("InstanceTypeOfferings", []) if isinstance(offered, dict) else []
        if not listed:
            report.add(
                Result(
                    rid,
                    title,
                    FAIL,
                    f"{instance_type} is not offered in {region}.",
                    "Choose another instance type or region; the user decides.",
                )
            )
            return None
        details = aws(
            runner, ["ec2", "describe-instance-types", "--instance-types", instance_type], profile, region
        )
    except CliError as error:
        report.add(unknown_from(error, rid, title, f"Reading {instance_type} in {region}", fix_read))
        return None
    types = (details or {}).get("InstanceTypes", []) if isinstance(details, dict) else []
    info = next((t for t in types if t.get("InstanceType") == instance_type), None)
    if info is None:
        report.add(Result(rid, title, UNKNOWN, f"EC2 returned no details for {instance_type}.", fix_read))
        return None
    problems = instance_problems(instance_type, info)
    if problems:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{instance_type} does not suit Vibedata nodes: " + "; ".join(problems) + ".",
                f"Choose an x86_64 type with at least {MIN_VCPUS} vCPU and {MIN_MEMORY_GIB} GiB, not burstable, "
                f"accelerated or Graviton (for example {DEFAULT_INSTANCE_TYPE}).",
            )
        )
        return None
    vcpus = info["VCpuInfo"]["DefaultVCpus"]
    report.add(
        Result(
            rid,
            title,
            PASS,
            f"{instance_type} is offered in {region}: {vcpus} vCPU, {info['MemoryInfo']['SizeInMiB'] / 1024:g} GiB, x86_64.",
        )
    )
    return info


def read_quota(runner: Runner, profile: str | None, region: str, code: str) -> tuple[float | None, bool]:
    data = aws(
        runner,
        ["service-quotas", "get-service-quota", "--service-code", "ec2", "--quota-code", code],
        profile,
        region,
    )
    quota = (data or {}).get("Quota") if isinstance(data, dict) else None
    if not quota or quota.get("Value") is None:
        return None, False
    # cli/cloud-installer/src/server/preflight/aws-quota.ts readQuota
    return float(quota["Value"]), quota.get("ErrorReason") == "CASE_OPENED"


def running_standard_vcpus(runner: Runner, profile: str | None, region: str) -> tuple[int, bool]:
    """vCPUs of pending and running standard-family instances, and whether the read was cut short."""
    data = aws(
        runner,
        [
            "ec2",
            "describe-instances",
            "--filters",
            "Name=instance-state-name,Values=pending,running",
            "--page-size",
            str(INSTANCE_PAGE_SIZE),
            "--max-items",
            str(MAX_INSTANCE_ITEMS),
        ],
        profile,
        region,
        timeout=300,
    )
    data = data if isinstance(data, dict) else {}
    total = 0
    for reservation in data.get("Reservations", []):
        for instance in reservation.get("Instances", []):
            kind = instance.get("InstanceType", "")
            if not STANDARD_FAMILY.match(kind) or OWN_QUOTA_FAMILY.match(kind):
                continue
            cpu = instance.get("CpuOptions") or {}
            total += cpu.get("CoreCount", 0) * cpu.get("ThreadsPerCore", 1)
    return total, bool(data.get("NextToken"))


def judge(
    rid: str,
    title: str,
    value: float,
    in_use: float,
    needed: int,
    case_open: bool,
    unit: str,
    fix: str,
    commands: list[str] | None = None,
) -> Result:
    """cli/cloud-installer/src/server/preflight/aws-quota.ts evaluateQuota."""
    free = free_quota(value, in_use)
    spent = f"{in_use:g} of {value:g} {unit} are in use in the region"
    if case_open:
        return Result(
            rid,
            title,
            WARN,
            f"A quota increase is open. {spent}, and the install must fit in the {free:g} left.",
            "Wait for the increase, or accept building on the applied quota.",
        )
    if free >= needed:
        return Result(rid, title, PASS, f"{spent}, enough for {needed} more.")
    return Result(
        rid, title, FAIL, f"{spent}; the install needs {needed} and {free:g} are free.", fix, commands or []
    )


def whose(account: str) -> str:
    return f"account {account}" if account else "this account"


def quota_increase(region: str, code: str, desired: float) -> list[str]:
    """No --profile: the account admin runs it with their own credentials, not the user's profile."""
    return [
        aws_cmd(
            "service-quotas",
            "request-service-quota-increase",
            "--service-code",
            "ec2",
            "--quota-code",
            code,
            "--desired-value",
            str(math.ceil(desired)),
            region=region,
        )
    ]


def check_vcpu_quota(
    runner: Runner,
    profile: str | None,
    region: str,
    instance_type: str,
    nodes: int,
    info: dict | None,
    report: Report,
    account: str = "",
) -> None:
    rid, title = "aws.quota.vcpus", "On-Demand standard vCPU quota for the nodes"
    fix_read = f"Check Service Quotas > Amazon EC2 > Running On-Demand Standard instances ({NODES_QUOTA_CODE}) in {region}."
    if info is None:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"{instance_type}'s vCPU count is not known, so the quota was not compared.",
                "Fix the instance type result first, then run this check again.",
            )
        )
        return
    needed = nodes * info["VCpuInfo"]["DefaultVCpus"]
    try:
        value, case_open = read_quota(runner, profile, region, NODES_QUOTA_CODE)
        in_use, capped = running_standard_vcpus(runner, profile, region)
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the vCPU quota and running instances", fix_read))
        return
    if value is None:
        report.add(
            Result(rid, title, UNKNOWN, f"Service Quotas returned no value for {NODES_QUOTA_CODE}.", fix_read)
        )
        return
    if capped:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"More than {MAX_INSTANCE_ITEMS} reservations are running in {region}; not all were counted.",
                fix_read,
            )
        )
        return
    report.add(
        judge(
            rid,
            title,
            value,
            in_use,
            needed,
            case_open,
            "vCPUs",
            f"The account admin runs the command below with their own AWS credentials for {whose(account)}, "
            f"which requests an increase of quota {NODES_QUOTA_CODE} in {region} to at least {in_use + needed:g}.",
            quota_increase(region, NODES_QUOTA_CODE, in_use + needed),
        )
    )


def check_address_quota(
    runner: Runner, profile: str | None, region: str, report: Report, account: str = ""
) -> None:
    rid, title = "aws.quota.elastic-ips", "Elastic IP quota for the NAT gateway and entrance"
    fix_read = (
        f"Check Service Quotas > Amazon EC2 > EC2-VPC Elastic IPs ({ADDRESSES_QUOTA_CODE}) in {region}."
    )
    try:
        value, case_open = read_quota(runner, profile, region, ADDRESSES_QUOTA_CODE)
        addresses = aws(runner, ["ec2", "describe-addresses"], profile, region)
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the Elastic IP quota and addresses", fix_read))
        return
    if value is None or not isinstance(addresses, dict):
        report.add(
            Result(
                rid, title, UNKNOWN, f"Service Quotas returned no value for {ADDRESSES_QUOTA_CODE}.", fix_read
            )
        )
        return
    in_use = len(addresses.get("Addresses", []))
    report.add(
        judge(
            rid,
            title,
            value,
            in_use,
            ADDRESSES_NEEDED,
            case_open,
            "Elastic IP addresses",
            f"Release addresses nothing uses, or the account admin runs the command below with their own AWS "
            f"credentials for {whose(account)} to request an increase of quota {ADDRESSES_QUOTA_CODE} in "
            f"{region} to at least {in_use + ADDRESSES_NEEDED}.",
            quota_increase(region, ADDRESSES_QUOTA_CODE, in_use + ADDRESSES_NEEDED),
        )
    )


def check_organization(runner: Runner, profile: str | None, region: str, report: Report) -> None:
    rid, title = "aws.organization.membership", "AWS Organization membership (informational)"
    try:
        data = aws(runner, ["organizations", "describe-organization"], profile, region)
    except CliError as error:
        text = error.stderr or str(error)
        if "AWSOrganizationsNotInUseException" in text:
            report.add(
                Result(
                    rid,
                    title,
                    PASS,
                    "The account is not in an AWS Organization, so no service control policies apply.",
                )
            )
        elif refused(error):
            report.add(
                Result(
                    rid,
                    title,
                    WARN,
                    "Organization membership could not be read (access refused). The install still works.",
                    "Ask the AWS admin whether the account sits in an Organization and whether SCPs restrict EC2, EKS, IAM or S3.",
                )
            )
        else:
            report.add(
                unknown_from(
                    error,
                    rid,
                    title,
                    "Reading the organization",
                    "Ask the AWS admin whether the account sits in an Organization.",
                )
            )
        return
    org = data.get("Organization") if isinstance(data, dict) else None
    if not isinstance(org, dict) or not org:
        # An empty or odd body must not read as a verdict about the Organization.
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                "The organization read succeeded but returned no Organization object.",
                "Ask the AWS admin whether the account sits in an Organization.",
            )
        )
        return
    report.add(
        Result(
            rid,
            title,
            PASS,
            f"The account is in organization {org.get('Id', '?')}. Service control policies may apply: "
            "ask the organization admin for any that restrict regions or services.",
        )
    )


# ---------------------------------------------------------------------------


def run_checks(args: argparse.Namespace, runner: Runner, http: Http) -> Report:
    report = Report(
        "AWS",
        {
            "profile": args.profile,
            "region": args.region,
            "instance_type": args.instance_type,
            "nodes": args.nodes,
        },
    )
    identity = signed_in(runner, args.profile, args.region, report)
    if identity is None:
        return report
    report.target["account"] = identity.get("Account")
    check_permissions(runner, http, identity, args.profile, args.region, args.policy_file, report)
    info = check_instance_type(runner, args.profile, args.region, args.instance_type, report)
    account = str(identity.get("Account") or "")
    check_vcpu_quota(runner, args.profile, args.region, args.instance_type, args.nodes, info, report, account)
    check_address_quota(runner, args.profile, args.region, report, account)
    check_organization(runner, args.profile, args.region, report)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only check that an AWS account is ready for a Vibedata install."
    )
    parser.add_argument("--profile", help="AWS CLI profile (default: the CLI's default credentials)")
    parser.add_argument("--region", required=True, help="AWS region, for example us-east-1")
    parser.add_argument(
        "--instance-type",
        default=DEFAULT_INSTANCE_TYPE,
        help=f"node instance type (default {DEFAULT_INSTANCE_TYPE})",
    )
    parser.add_argument(
        "--nodes",
        type=positive_int(MAX_NODES),
        default=DEFAULT_NODES,
        help=f"node count, 1 to {MAX_NODES} (default {DEFAULT_NODES})",
    )
    parser.add_argument(
        "--policy-file",
        default=POLICY_URL,
        help=f"the installer's IAM policy: a path or an https URL (default {POLICY_URL})",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    return parser


def main(argv: list[str] | None = None, runner: Runner | None = None, http: Http | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = run_checks(args, runner or subprocess_runner, http or urllib_http)
    return emit(report, args.json)


if __name__ == "__main__":
    sys.exit(main())
