#!/usr/bin/env python3
"""Read-only check that a Google Cloud project is ready for a Vibedata install.

Runs the core checks the Cloud Installer's wizard runs, from the operator's
`gcloud` login, ahead of the install. It only reads. The one REST call
(`projects.testIamPermissions`) is a permission test: it changes nothing.

Exit code: 0 no FAIL/UNKNOWN, 1 any FAIL, 2 any UNKNOWN and no FAIL.
"""

from __future__ import annotations

import argparse
import math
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
    first_line,
    load_text_source,
    needs_file_sentence,
    positive_int,
    source_file_commands,
    subprocess_runner,
    unknown_from,
    urllib_http,
)

ROLE_URL = "https://docs.getvibedata.ai/gcp-installer-role.yaml"
# The role id the published role file's header creates, so a later run finds it.
ROLE_ID = "vibedataInstaller"
# What a downloaded role file is called in the commands.
ROLE_FILE = "gcp-installer-role.yaml"
# The user's own sign-in, the one command every sign-in failure shares.
LOGIN_COMMANDS = [cmd("gcloud", "auth", "login")]

# cli/cloud-installer/src/server/preflight/requirements.ts GCP_RECOMMENDED_MACHINE_TYPE
DEFAULT_MACHINE_TYPE = "e2-standard-4"
# cli/cloud-installer/src/server/preflight/gcp-preflight.ts DEFAULT_NODES
DEFAULT_NODES = 3
# cli/cloud-installer/src/shared/cluster-sizing.ts MAX_NODE_COUNT
MAX_NODES = 10
# cli/cloud-installer/src/server/preflight/requirements.ts MIN_VCPUS_NEW_CLUSTER, MIN_MEMORY_GIB
MIN_VCPUS = 4
MIN_MEMORY_GIB = 16

# cli/cloud-installer/src/server/gcp/requirements.ts isGcpProjectId
PROJECT_ID = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
# A region or machine type name goes into a gcloud filter, so nothing else is let in.
NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")

# cli/cloud-installer/src/server/gcp/requirements.ts GCP_REQUIRED_SERVICES, then
# FREE_ADDRESS_SERVICES (gcpRequiredServices adds both for every domain mode).
REQUIRED_SERVICES = [
    "compute.googleapis.com",
    "container.googleapis.com",
    "file.googleapis.com",
    "secretmanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "storage.googleapis.com",
    "dns.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "serviceusage.googleapis.com",
    "cloudbilling.googleapis.com",
    "orgpolicy.googleapis.com",
    "cloudquotas.googleapis.com",
    "servicemanagement.googleapis.com",
    "servicecontrol.googleapis.com",
]
# cli/cloud-installer/src/server/gcp/requirements.ts GCP_CHECK_ONLY_SERVICES:
# only the installer's checks read through these, so an off one never blocks.
CHECK_ONLY_SERVICES = {
    "cloudbilling.googleapis.com",
    "orgpolicy.googleapis.com",
    "cloudquotas.googleapis.com",
}
# cli/cloud-installer/src/server/gcp/requirements.ts ENABLE_SERVICES_PERMISSION
ENABLE_SERVICES_PERMISSION = "serviceusage.services.enable"

# cli/cloud-installer/src/server/gcp/requirements.ts BUCKET_LEVEL_PERMISSIONS:
# Google's project-level test never answers these, so they read as missing for everyone.
BUCKET_LEVEL_PERMISSIONS = {
    "storage.buckets.get",
    "storage.buckets.update",
    "storage.buckets.delete",
    "storage.buckets.getIamPolicy",
    "storage.buckets.setIamPolicy",
    "storage.objects.create",
    "storage.objects.get",
    "storage.objects.list",
    "storage.objects.delete",
}
# cli/cloud-installer/src/server/gcp/requirements.ts CUSTOMER_NETWORK_PERMISSIONS
CUSTOMER_NETWORK_PERMISSIONS = {
    "compute.networks.list",
    "compute.subnetworks.list",
    "compute.routes.list",
    "compute.routers.list",
}
# cli/cloud-installer/src/server/gcp/requirements.ts STUDIO_ALLOW_LIST_PERMISSIONS
STUDIO_ALLOW_LIST_PERMISSIONS = {
    "compute.securityPolicies.create",
    "compute.securityPolicies.get",
    "compute.securityPolicies.update",
    "compute.securityPolicies.use",
    "compute.securityPolicies.delete",
    "compute.backendServices.setSecurityPolicy",
}
# gcp-installer-role.yaml header: the cloudkms.* permissions are checked on the
# customer's own key, which can sit in another project.
KMS_PREFIX = "cloudkms."
# cli/cloud-installer/src/server/gcp/requirements.ts DNS_PERMISSIONS (all `dns.`)
DNS_PREFIX = "dns."

# Google's limit on one testIamPermissions call.
# cli/cloud-installer/src/server/discovery/gcp-discovery-adapter.ts PERMISSIONS_PER_CALL
PERMISSIONS_PER_CALL = 100
MAX_ROLE_PERMISSIONS = 1000
# Retries per chunk after Google rejects permissions as invalid for a project.
MAX_INVALID_RETRIES = 5
# Enabled services or clusters read before the list is reported as incomplete.
MAX_LISTED = 500
# cli/cloud-installer/src/server/gcp/requirements.ts GCP_REGIONAL_ADDRESSES and
# GCP_EDGE_QUOTAS are left out on purpose: this check covers vCPU only.

# cli/cloud-installer/src/server/estate/labels.ts MANAGED_BY_TAG, MANAGED_BY_VALUE, INSTALLATION_TAG
MANAGED_BY_LABEL = "vibedata-managed-by"
MANAGED_BY_VALUE = "vibedata-cloud-installer"
INSTALLATION_LABEL = "vibedata-installation-id"


class RestError(Exception):
    def __init__(self, status: int, message: str, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.reason = reason


# ---------------------------------------------------------------------------
# Rules


def role_permissions(text: str) -> list[str]:
    """The `includedPermissions` list of the role file, without needing a YAML library."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "includedPermissions:"), None)
    if start is None:
        raise ValueError("no includedPermissions list in the role file")
    found: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^-\s*([A-Za-z0-9_.]+)\s*(?:#.*)?$", stripped)
        if not match:
            break
        found.append(match.group(1))
    if not found:
        raise ValueError("the includedPermissions list is empty")
    return found


def permissions_to_test(
    all_permissions: list[str], free_address: bool, own_network: bool, address_list: bool
) -> list[str]:
    """cli/cloud-installer/src/server/gcp/requirements.ts gcpPermissionsToTest."""
    skip = set(BUCKET_LEVEL_PERMISSIONS) | {ENABLE_SERVICES_PERMISSION}
    if not own_network:
        skip |= CUSTOMER_NETWORK_PERMISSIONS
    if not address_list:
        skip |= STUDIO_ALLOW_LIST_PERMISSIONS
    seen: dict[str, None] = {}
    for name in all_permissions:
        if name in skip or name.startswith(KMS_PREFIX):
            continue
        if free_address and name.startswith(DNS_PREFIX):
            continue
        seen.setdefault(name, None)
    return list(seen)


def machine_type_problems(mt: dict) -> list[str]:
    """cli/cloud-installer/src/server/preflight/requirements.ts suitsNewCluster, on Compute's fields."""
    problems = []
    arch = str(mt.get("architecture", "")).upper()
    if arch not in ("", "X86_64"):
        problems.append("it is not x86_64")
    if mt.get("isSharedCpu"):
        problems.append("it is a shared-core type")
    if mt.get("accelerators"):
        problems.append("it has accelerators")
    if mt.get("guestCpus", 0) < MIN_VCPUS:
        problems.append(f"it has {mt.get('guestCpus', 0)} vCPU (needs at least {MIN_VCPUS})")
    if mt.get("memoryMb", 0) / 1024 < MIN_MEMORY_GIB:
        problems.append(f"it has {mt.get('memoryMb', 0) / 1024:g} GiB (needs at least {MIN_MEMORY_GIB})")
    return problems


def enable_services_command(project: str, services: list[str]) -> str:
    return cmd("gcloud", "services", "enable", *services, f"--project={project}")


def member_for(account: str) -> str:
    """The IAM member string for the signed-in account.

    A workforce identity federation login is already a member string.
    """
    if account.startswith("principal://"):
        return account
    kind = "serviceAccount" if account.endswith(".gserviceaccount.com") else "user"
    return f"{kind}:{account}"


def bind_command(project: str, account: str, role: str) -> str:
    # --condition=None: a project that already holds conditional bindings makes gcloud
    # ask which condition to use, and a pasted command cannot answer.
    return cmd(
        "gcloud",
        "projects",
        "add-iam-policy-binding",
        project,
        f"--member={member_for(account)}",
        f"--role={role}",
        "--condition=None",
    )


def role_file(role_source: str) -> str:
    """The file the role commands name (see source_file_commands)."""
    return source_file_commands(role_source, ROLE_FILE)[1]


def grant_role_commands(project: str, account: str, role_source: str) -> list[str]:
    """What the role file's own header documents: create the role, then bind it.

    A role published at a URL is downloaded first.
    """
    commands, role_file = source_file_commands(role_source, ROLE_FILE)
    commands.append(
        cmd("gcloud", "iam", "roles", "create", ROLE_ID, f"--project={project}", f"--file={role_file}")
    )
    commands.append(bind_command(project, account, f"projects/{project}/roles/{ROLE_ID}"))
    return commands


def quota_id(metric: str) -> str:
    """The Cloud Quotas id of a Compute CPU metric (`N2_CPUS` is `N2-CPUS-per-project-region`)."""
    if metric == "CPUS_ALL_REGIONS":
        return "CPUS-ALL-REGIONS-per-project"
    return metric.replace("_", "-") + "-per-project-region"


def quota_preference(project: str, region: str, metric: str, value: float, regional: bool) -> str:
    parts = [
        "gcloud",
        "quotas",
        "preferences",
        "create",
        "--service=compute.googleapis.com",
        f"--quota-id={quota_id(metric)}",
        f"--preferred-value={math.ceil(value)}",
        f"--project={project}",
    ]
    if regional:
        parts.append(f"--dimensions=region={region}")
    return cmd(*parts)


def last_segment(url: str) -> str:
    return url.rsplit("/", 1)[-1]


# ---------------------------------------------------------------------------
# gcloud and REST access


def gcloud(runner: Runner, args: list[str], timeout: int = 120) -> object:
    return cli_json(runner, ["gcloud", *args, "--format=json", "--quiet"], timeout=timeout)


class Token:
    """The access token, fetched on first use and kept in memory only."""

    def __init__(self, runner: Runner):
        self._runner = runner
        self._value: str | None = None

    def get(self) -> str:
        if self._value is None:
            result = self._runner(["gcloud", "auth", "print-access-token", "--quiet"], timeout=60)
            if result.missing or result.timed_out:
                raise CliError("missing" if result.missing else "timeout", "gcloud did not answer in time")
            if not result.ok or not result.stdout.strip():
                # stdout is the token: only stderr may be quoted.
                raise CliError(
                    "failed", first_line(result.stderr) or "gcloud printed no access token", result.stderr
                )
            self._value = result.stdout.strip()
        return self._value


def rest_error(response) -> RestError:
    body = response.body if isinstance(response.body, dict) else {}
    error = body.get("error") or {}
    reason = ""
    for detail in error.get("details") or []:
        if isinstance(detail, dict) and detail.get("reason"):
            reason = detail["reason"]
            break
    if not reason:
        for item in error.get("errors") or []:
            if isinstance(item, dict) and item.get("reason"):
                reason = item["reason"]
                break
    return RestError(
        response.status, first_line(str(error.get("message", ""))) or f"HTTP {response.status}", reason
    )


def test_permissions(
    http: Http, token: Token, project: str, permissions: list[str]
) -> tuple[set[str], list[str]]:
    """(permissions held, permissions Google will not test on a project).

    Google answers 400 and names the permissions it does not accept for a
    project. Those are dropped and the call retried, up to MAX_INVALID_RETRIES.
    """
    url = f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions"
    granted: set[str] = set()
    not_testable: list[str] = []
    for batch in chunks(permissions, PERMISSIONS_PER_CALL):
        remaining = list(batch)
        for _ in range(MAX_INVALID_RETRIES + 1):
            if not remaining:
                break
            headers = {"Authorization": f"Bearer {token.get()}", "x-goog-user-project": project}
            response = http("POST", url, headers=headers, body={"permissions": remaining})
            if response.status == 200:
                body = response.body if isinstance(response.body, dict) else {}
                granted |= set(body.get("permissions") or [])
                break
            error = rest_error(response)
            if response.status == 400:
                said = str(response.body or "")
                # A permission is named only when the text ends there, so
                # `compute.regions.get` is not matched inside `compute.regions.getX`.
                named = [
                    p for p in remaining if re.search(re.escape(p) + r"(?![A-Za-z0-9_]|\.[A-Za-z0-9_])", said)
                ]
                if named:
                    not_testable.extend(named)
                    remaining = [p for p in remaining if p not in named]
                    continue
            raise error
        else:
            raise RestError(400, f"Google kept rejecting permissions after {MAX_INVALID_RETRIES} retries")
    return granted, not_testable


# ---------------------------------------------------------------------------
# Checks


def login_for(error: CliError) -> list[str]:
    """The sign-in command only for an auth failure: a timeout or a missing CLI is not fixed by it."""
    return list(LOGIN_COMMANDS) if error.kind == "failed" else []


def check_signin(runner: Runner, report: Report, token: Token | None = None) -> str | None:
    rid, title = "gcp.signin.account", "gcloud installed with an active account"
    login = "Sign in yourself in a terminal with the command below, then run this check again."
    try:
        accounts = gcloud(runner, ["auth", "list", "--filter=status:ACTIVE"])
    except CliError as error:
        if error.kind == "missing":
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    "The Google Cloud CLI (`gcloud`) is not on PATH.",
                    "Install the Google Cloud CLI (https://cloud.google.com/sdk/docs/install), run `gcloud auth login`, then run this check again.",
                )
            )
        else:
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    f"gcloud could not list accounts: {error}",
                    login,
                    list(LOGIN_COMMANDS),
                )
            )
        return None
    active = [a.get("account") for a in accounts or [] if isinstance(a, dict) and a.get("account")]
    if not active:
        report.add(Result(rid, title, UNKNOWN, "gcloud has no active account.", login, list(LOGIN_COMMANDS)))
        return None
    if token is not None:
        # An account can stay listed as active after its credentials stop refreshing
        # (seen live: "Reauthentication failed"), so prove a token can still be issued.
        try:
            token.get()
        except CliError as error:
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    f"{active[0]} is the active account, but gcloud could not issue an access token: {error}",
                    login,
                    login_for(error),
                )
            )
            return None
    report.add(Result(rid, title, PASS, f"Active account: {active[0]}; gcloud can issue an access token."))
    return active[0]


def check_project(runner: Runner, project: str, report: Report) -> bool:
    rid, title = "gcp.project.active", "Project exists and is ACTIVE"
    try:
        info = gcloud(runner, ["projects", "describe", project])
    except CliError as error:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"The project could not be read: {error}. Google answers the same way for a project that does not exist and one you may not see.",
                "Check the project id (`gcloud projects list`). If it is right and gcloud says reauthentication failed, run `gcloud auth login` yourself. Otherwise ask a project Owner to grant you access.",
            )
        )
        return False
    state = (info or {}).get("lifecycleState") if isinstance(info, dict) else None
    if state != "ACTIVE":
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"Project {project} is {state or 'in an unknown state'}, not ACTIVE.",
                "A project Owner must restore the project (a project pending deletion can be restored for 30 "
                "days; the command below does it), or choose another."
                if state == "DELETE_REQUESTED"
                else "A project Owner must restore the project, or choose another.",
                [cmd("gcloud", "projects", "undelete", project)] if state == "DELETE_REQUESTED" else [],
            )
        )
        return False
    report.add(Result(rid, title, PASS, f"Project {project} is ACTIVE."))
    return True


def check_billing(runner: Runner, project: str, report: Report) -> None:
    rid, title = "gcp.billing.enabled", "Billing is enabled on the project"
    fix_read = "Ask a billing admin or project Owner to check Billing in the Google Cloud console."
    try:
        info = gcloud(runner, ["billing", "projects", "describe", project])
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the project's billing", fix_read))
        return
    enabled = (info or {}).get("billingEnabled") if isinstance(info, dict) else None
    if enabled is True:
        account = last_segment((info or {}).get("billingAccountName", "")) or "an account"
        report.add(Result(rid, title, PASS, f"Billing is on ({account})."))
    elif enabled is False:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"Project {project} has no billing account, so Google Cloud will create nothing in it.",
                "A billing admin must link a billing account to the project (Console > Billing).",
            )
        )
    else:
        report.add(Result(rid, title, UNKNOWN, "Google returned no billingEnabled value.", fix_read))


def check_permissions(
    http: Http,
    token: Token,
    project: str,
    permissions: list[str],
    role_source: str,
    report: Report,
    account: str,
) -> None:
    rid, title = "gcp.permissions.role", "Caller holds the installer role's permissions"
    fix_read = "Ask a project Owner to confirm your roles, or run the Cloud Installer's own checks."
    total = permissions
    try:
        granted, not_testable = test_permissions(http, token, project, total)
    except RestError as error:
        if error.reason == "USER_PROJECT_DENIED":
            report.add(
                Result(
                    rid,
                    title,
                    FAIL,
                    "The account lacks serviceusage.services.use on the project, so Google refuses every read the checks make there.",
                    "A project Owner must grant it to you with the command below (the Owner role holds every "
                    "permission the install needs).",
                    [bind_command(project, account, "roles/serviceusage.serviceUsageConsumer")],
                )
            )
        else:
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    f"Testing permissions failed (HTTP {error.status}): {error}",
                    fix_read,
                )
            )
        return
    except CliError as error:
        result = unknown_from(
            error,
            rid,
            title,
            "Getting a token for the permission test",
            "Sign in yourself in a terminal with the command below, then run this check again.",
        )
        result.commands = login_for(error)
        report.add(result)
        return
    missing = [p for p in total if p not in granted and p not in set(not_testable)]
    skipped = (
        f" {len(not_testable)} permission(s) Google does not test on a project were skipped: {', '.join(not_testable)}."
        if not_testable
        else ""
    )
    if missing:
        update_command = cmd(
            "gcloud",
            "iam",
            "roles",
            "update",
            ROLE_ID,
            f"--project={project}",
            f"--file={role_file(role_source)}",
        )
        shown = ", ".join(missing[:40]) + (f" and {len(missing) - 40} more" if len(missing) > 40 else "")
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{len(missing)} of {len(total)} tested permissions are missing: {shown}.{skipped}",
                "A project Owner runs the commands below to create the custom role and bind it to you on the "
                "project (the Owner role also holds all of them). If the role already exists, run "
                f"`{update_command}` instead of the create command."
                + needs_file_sentence(role_source, role_file(role_source), "--role-file"),
                grant_role_commands(project, account, role_source),
            )
        )
    elif not_testable:
        report.add(
            Result(
                rid,
                title,
                WARN,
                f"All {len(total) - len(not_testable)} testable permissions are held.{skipped}",
                "Ask the project Owner to confirm the skipped permissions are in your role.",
            )
        )
    else:
        report.add(Result(rid, title, PASS, f"All {len(total)} tested permissions are held."))


def check_services(runner: Runner, http: Http, token: Token, project: str) -> tuple[Result, set[str] | None]:
    rid, title = "gcp.services.enabled", "Required Google Cloud services are enabled"
    fix_read = "Ask a project Owner to list enabled APIs (Console > APIs & Services)."
    try:
        rows = gcloud(
            runner, ["services", "list", "--enabled", "--project", project, "--limit", str(MAX_LISTED + 1)]
        )
    except CliError as error:
        return unknown_from(error, rid, title, "Listing the enabled services", fix_read), None
    rows = rows if isinstance(rows, list) else []
    if len(rows) > MAX_LISTED:
        return Result(
            rid, title, UNKNOWN, f"More than {MAX_LISTED} services are enabled; not all were read.", fix_read
        ), None
    enabled = {
        (r.get("config") or {}).get("name") or last_segment(r.get("name", ""))
        for r in rows
        if isinstance(r, dict)
    }
    off = [s for s in REQUIRED_SERVICES if s not in enabled]
    if not off:
        return Result(rid, title, PASS, f"All {len(REQUIRED_SERVICES)} required services are on."), set()
    # Whether an off service blocks depends on whether this account may turn it on.
    may_enable: bool | None
    try:
        granted, _ = test_permissions(http, token, project, [ENABLE_SERVICES_PERMISSION])
        may_enable = ENABLE_SERVICES_PERMISSION in granted
    except (RestError, CliError):
        may_enable = None
    command = enable_services_command(project, off)
    blocking = may_enable is False and any(s not in CHECK_ONLY_SERVICES for s in off)
    detail = f"Off: {', '.join(off)}."
    if blocking:
        return Result(
            rid,
            title,
            FAIL,
            detail + f" This account may not turn them on ({ENABLE_SERVICES_PERMISSION} is missing).",
            "A project Owner must run the command below.",
            [command],
        ), set(off)
    who = "The install turns them on." if may_enable else "The install turns them on if the account may."
    return Result(
        rid,
        title,
        WARN,
        f"{detail} {who}",
        "To check everything now, a project Owner (or you, if you may) can run the command below.",
        [command],
    ), set(off)


def check_machine_and_quota(
    runner: Runner,
    project: str,
    region: str,
    machine_type: str,
    nodes: int,
    off: set[str] | None,
    report: Report,
) -> None:
    rid_m, title_m = "gcp.machine-type.offered", "Machine type offered in the region's zones and suitable"
    rid_q, title_q = "gcp.quota.cpus", "Regional CPU quota for the nodes"
    fix_read = "Check Compute Engine > Quotas in the console for the region."
    if off and "compute.googleapis.com" in off:
        why = "compute.googleapis.com is off, so machine types and quota could not be read."
        fix = (
            "A project Owner, or you if you may enable services, runs the command below, then run this "
            "check again."
        )
        turn_on = [enable_services_command(project, ["compute.googleapis.com"])]
        report.add(Result(rid_m, title_m, UNKNOWN, why, fix, turn_on))
        report.add(Result(rid_q, title_q, UNKNOWN, why, fix, list(turn_on)))
        return
    try:
        region_info = gcloud(runner, ["compute", "regions", "describe", region, "--project", project])
    except CliError as error:
        report.add(unknown_from(error, rid_m, title_m, f"Reading region {region}", fix_read))
        report.add(unknown_from(error, rid_q, title_q, f"Reading region {region}", fix_read))
        return
    region_info = region_info if isinstance(region_info, dict) else {}
    zones = [last_segment(z) for z in region_info.get("zones") or []]
    mt = None
    if not zones:
        # A region read with no zones says nothing about the machine type: an
        # empty list from a read must not turn into "not offered".
        why = f"The region read for {region} listed no zones, so machine types were not read."
        report.add(Result(rid_m, title_m, UNKNOWN, why, fix_read))
        report.add(Result(rid_q, title_q, UNKNOWN, "The machine type's vCPU count is not known.", fix_read))
        return
    if zones:
        try:
            types = gcloud(
                runner,
                [
                    "compute",
                    "machine-types",
                    "list",
                    "--project",
                    project,
                    "--zones",
                    ",".join(zones),
                    f"--filter=name={machine_type}",
                ],
                timeout=180,
            )
        except CliError as error:
            report.add(unknown_from(error, rid_m, title_m, f"Reading machine types in {region}", fix_read))
            report.add(
                Result(
                    rid_q,
                    title_q,
                    UNKNOWN,
                    "The machine type's vCPU count is not known.",
                    "Fix the machine type result first.",
                )
            )
            return
        offered = [t for t in types or [] if isinstance(t, dict) and t.get("name") == machine_type]
        mt = offered[0] if offered else None
    if mt is None:
        report.add(
            Result(
                rid_m,
                title_m,
                FAIL,
                f"{region} does not offer {machine_type} in project {project}.",
                "Choose another region or machine type; the user decides.",
            )
        )
        report.add(
            Result(
                rid_q,
                title_q,
                UNKNOWN,
                "The machine type is not offered, so its quota was not compared.",
                "Fix the machine type result first.",
            )
        )
        return
    problems = machine_type_problems(mt)
    if problems:
        report.add(
            Result(
                rid_m,
                title_m,
                FAIL,
                f"{machine_type} does not suit Vibedata nodes: " + "; ".join(problems) + ".",
                f"Choose an x86_64 type with at least {MIN_VCPUS} vCPU and {MIN_MEMORY_GIB} GiB, not shared-core or accelerated (for example {DEFAULT_MACHINE_TYPE}).",
            )
        )
        report.add(
            Result(
                rid_q,
                title_q,
                UNKNOWN,
                "The machine type does not suit, so its quota was not compared.",
                "Fix the machine type result first.",
            )
        )
        return
    in_zones = sorted({last_segment(t.get("zone", "")) for t in types if t.get("name") == machine_type})
    report.add(
        Result(
            rid_m,
            title_m,
            PASS,
            f"{machine_type} is offered in {', '.join(in_zones)}: {mt['guestCpus']} vCPU, {mt['memoryMb'] / 1024:g} GiB.",
        )
    )

    needed = nodes * mt["guestCpus"]
    quotas = {q.get("metric"): q for q in region_info.get("quotas") or [] if isinstance(q, dict)}
    family = f"{machine_type.split('-')[0].upper()}_CPUS"
    # cli/cloud-installer/src/server/preflight/gcp-preflight.ts checkQuota: the
    # family row when Google reports one, else the plain regional CPUS row.
    metric = family if family in quotas else "CPUS"
    lines: list[tuple[str, dict | None, str]] = [(metric, quotas.get(metric), region)]
    try:
        info = gcloud(runner, ["compute", "project-info", "describe", "--project", project])
        project_quotas = {q.get("metric"): q for q in (info or {}).get("quotas", []) if isinstance(q, dict)}
        if "CPUS_ALL_REGIONS" in project_quotas:  # absent for some projects: the regional limit applies
            lines.append(("CPUS_ALL_REGIONS", project_quotas["CPUS_ALL_REGIONS"], "the project"))
    except CliError as error:
        report.add(unknown_from(error, rid_q, title_q, "Reading the project-wide quota", fix_read))
        return
    short, absent = [], []
    raise_rows: list[tuple[str, float, bool]] = []
    for name, row, where in lines:
        if row is None:
            absent.append(f"{name} in {where}")
            continue
        free = float(row.get("limit", 0)) - float(row.get("usage", 0))
        if free < needed:
            short.append(f"{name} in {where}: limit {row.get('limit'):g}, {row.get('usage'):g} in use")
            raise_rows.append((name, float(row.get("usage", 0)) + needed, name != "CPUS_ALL_REGIONS"))
    if short:
        report.add(
            Result(
                rid_q,
                title_q,
                FAIL,
                f"{nodes} nodes of {machine_type} need {needed} vCPU, but " + "; ".join(short) + ".",
                "Ask Google for a higher quota (Console > IAM & Admin > Quotas, or the commands below; a project "
                "Owner or quota admin asks), or choose another region or a smaller type.",
                [quota_preference(project, region, n, v, regional) for n, v, regional in raise_rows],
            )
        )
    elif absent:
        report.add(
            Result(
                rid_q,
                title_q,
                WARN,
                f"Google reported no {', '.join(absent)}, so room for {needed} vCPU is not confirmed.",
                "Check the quota in Console > IAM & Admin > Quotas.",
            )
        )
    else:
        report.add(
            Result(
                rid_q,
                title_q,
                PASS,
                f"{', '.join(n for n, _, _ in lines)} have at least {needed} vCPU free for {nodes} x {machine_type}.",
            )
        )


def check_other_installation(runner: Runner, project: str, off: set[str] | None, report: Report) -> None:
    rid, title = "gcp.estate.other-installation", "No other Vibedata installation in the project"
    if off and "container.googleapis.com" in off:
        report.add(Result(rid, title, PASS, "Kubernetes Engine is off, so no cluster stands in the project."))
        return
    try:
        clusters = gcloud(
            runner, ["container", "clusters", "list", "--project", project, "--limit", str(MAX_LISTED + 1)]
        )
    except CliError as error:
        # Google's refusal for a disabled API is itself proof that no cluster exists,
        # even when the service list could not be read.
        said = f"{error} {error.stderr}"
        if "Kubernetes Engine API has not been used" in said or (
            "container.googleapis.com" in said and ("SERVICE_DISABLED" in said or "it is disabled" in said)
        ):
            report.add(
                Result(rid, title, PASS, "Kubernetes Engine is off, so no cluster stands in the project.")
            )
            return
        report.add(
            unknown_from(
                error,
                rid,
                title,
                "Listing the project's clusters",
                "Ask a project Owner to list GKE clusters.",
            )
        )
        return
    if not isinstance(clusters, list):
        # An unreadable body must not read as "no clusters".
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                "The cluster list came back in a shape this check does not understand.",
                "Ask a project Owner to list GKE clusters.",
            )
        )
        return
    if len(clusters) > MAX_LISTED:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"More than {MAX_LISTED} clusters; not all were read.",
                "Ask a project Owner to check for Vibedata clusters.",
            )
        )
        return
    ids = sorted(
        {
            c["resourceLabels"][INSTALLATION_LABEL]
            for c in clusters
            if isinstance(c, dict)
            and (c.get("resourceLabels") or {}).get(MANAGED_BY_LABEL) == MANAGED_BY_VALUE
            and (c.get("resourceLabels") or {}).get(INSTALLATION_LABEL)
        }
    )
    if not ids:
        report.add(Result(rid, title, PASS, "No other Vibedata installation runs in this project."))
        return
    report.add(
        Result(
            rid,
            title,
            WARN,
            f"Another Vibedata installation already runs here ({', '.join(ids)}). Google gives both the same identity, so each can read the other's secrets.",
            "Use a separate project for each installation, or accept the risk. The user decides.",
        )
    )


# ---------------------------------------------------------------------------


def run_checks(args: argparse.Namespace, runner: Runner, http: Http) -> Report:
    report = Report(
        "Google Cloud",
        {
            "project": args.project,
            "region": args.region,
            "machine_type": args.machine_type,
            "nodes": args.nodes,
        },
    )
    token = Token(runner)
    account = check_signin(runner, report, token)
    if account is None:
        return report
    if not check_project(runner, args.project, report):
        return report
    check_billing(runner, args.project, report)

    try:
        permissions = permissions_to_test(
            role_permissions(load_text_source(args.role_file, http)),
            args.free_address,
            args.own_network,
            args.address_list,
        )
        if len(permissions) > MAX_ROLE_PERMISSIONS:
            raise ValueError(f"the role lists more than {MAX_ROLE_PERMISSIONS} permissions")
    except (OSError, ValueError) as error:
        report.add(
            Result(
                "gcp.permissions.role",
                "Caller holds the installer role's permissions",
                UNKNOWN,
                f"The role file could not be read: {error}",
                "Pass --role-file with a local copy of the published role.",
            )
        )
    else:
        check_permissions(http, token, args.project, permissions, args.role_file, report, account)

    services, off = check_services(runner, http, token, args.project)
    report.add(services)
    check_machine_and_quota(runner, args.project, args.region, args.machine_type, args.nodes, off, report)
    check_other_installation(runner, args.project, off, report)
    return report


def _name(value: str) -> str:
    if not NAME.match(value):
        raise argparse.ArgumentTypeError("use lower-case letters, digits and hyphens")
    return value


def _project(value: str) -> str:
    if not PROJECT_ID.match(value):
        raise argparse.ArgumentTypeError(
            "not a Google Cloud project id (6 to 30 lower-case letters, digits, hyphens)"
        )
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only check that a Google Cloud project is ready for a Vibedata install."
    )
    parser.add_argument("--project", required=True, type=_project, help="project id")
    parser.add_argument("--region", required=True, type=_name, help="region, for example us-central1")
    parser.add_argument(
        "--machine-type",
        default=DEFAULT_MACHINE_TYPE,
        type=_name,
        help=f"node machine type (default {DEFAULT_MACHINE_TYPE})",
    )
    parser.add_argument(
        "--nodes",
        type=positive_int(MAX_NODES),
        default=DEFAULT_NODES,
        help=f"node count, 1 to {MAX_NODES} (default {DEFAULT_NODES})",
    )
    parser.add_argument(
        "--role-file",
        default=ROLE_URL,
        help=f"the installer's custom role: a path or an https URL (default {ROLE_URL})",
    )
    parser.add_argument(
        "--free-address",
        action="store_true",
        help="use the free cloud.goog address, so skip the Cloud DNS permissions",
    )
    parser.add_argument(
        "--own-network",
        action="store_true",
        help="the install uses your own network, so test those permissions",
    )
    parser.add_argument(
        "--address-list",
        action="store_true",
        help="the install limits who reaches Vibedata, so test the Cloud Armor permissions",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    return parser


def main(argv: list[str] | None = None, runner: Runner | None = None, http: Http | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = run_checks(args, runner or subprocess_runner, http or urllib_http)
    return emit(report, args.json)


if __name__ == "__main__":
    sys.exit(main())
