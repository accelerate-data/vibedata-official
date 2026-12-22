#!/usr/bin/env python3
"""Read-only check that an Azure subscription is ready for a Vibedata install.

Mirrors the checks the Marketplace form and the Cloud Installer run, so a
problem that needs another team surfaces days before the install. It calls
only `az`, and only to read (the one POST is Azure Policy's evaluation call,
which changes nothing).

Exit code: 0 no FAIL/UNKNOWN, 1 any FAIL, 2 any UNKNOWN and no FAIL.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable

import azure_options as options
from _common import (
    FAIL,
    MANUAL,
    PASS,
    UNKNOWN,
    WARN,
    CliError,
    Http,
    Report,
    Result,
    Runner,
    cmd,
    collect_pages,
    emit,
    positive_int,
    refused,
    subprocess_runner,
    unknown_from,
    urllib_http,
)
from azure_options import ARM, az, az_rest

# Pages of the permissions API read before the answer is reported as incomplete.
MAX_PAGES = 20

# cli/cloud-installer/src/server/preflight/requirements.ts RECOMMENDED_SIZE
DEFAULT_VM_SIZE = "Standard_D4s_v6"
# cli/cloud-installer/src/shared/cluster-sizing.ts NODE_COUNT
DEFAULT_NODES = 3
# cli/cloud-installer/src/shared/cluster-sizing.ts MAX_NODE_COUNT
MAX_NODES = 10

# An explicit HTTP 404 in az's error text; a bare "404" would also match ids and ports.
HTTP_404 = re.compile(r"\b(?:http|status(?: code)?)\s*[:=]?\s*404\b|\b404 client error")

# cli/cloud-installer/src/server/preflight/requirements.ts MIN_VCPUS_NEW_CLUSTER
MIN_VCPUS = 4
# cli/cloud-installer/src/server/preflight/requirements.ts MIN_MEMORY_GIB
MIN_MEMORY_GIB = 16
# cli/cloud-installer/src/server/preflight/requirements.ts AZURE_SIZE
AZURE_SIZE = re.compile(r"^Standard_([A-Z]+)(\d+)(?:-(\d+))?([a-z]*)(?:_[A-Za-z0-9]+)*$")
# cli/cloud-installer/src/server/preflight/requirements.ts AZURE_FAMILY_LEFT_OUT
AZURE_FAMILY_LEFT_OUT = re.compile(r"^(B|N[A-Z]*|H[A-Z]*)$")

# cli/cloud-installer/src/server/preflight/requirements.ts REQUIRED_PROVIDERS
REQUIRED_PROVIDERS = [
    "Microsoft.Compute",
    "Microsoft.ContainerService",
    "Microsoft.Network",
    "Microsoft.Storage",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Cdn",
]

# deploy/marketplace/azure/createUiDefinition.json containerQuota: 4 vCPU for
# the installer container and 1 for the deployment script.
ACI_CORES_NEEDED = 5

# Built-in roles, named in the fix text.
CONTRIBUTOR = "Contributor"
RBAC_ADMIN = "Role Based Access Control Administrator"
SECRETS_OFFICER = "Key Vault Secrets Officer"

# cli/cloud-installer/src/server/preflight/requirements.ts CONTROL_ACTIONS
# (the always-needed ones) and KEY_VAULT_DATA_ACTIONS, with the smallest
# built-in role that covers each, as docs/user-guide/install/azure.md lists.
INSTALLER_ACTIONS = [
    ("Microsoft.Resources/subscriptions/resourceGroups/write", "action", CONTRIBUTOR),
    ("Microsoft.Network/virtualNetworks/write", "action", CONTRIBUTOR),
    ("Microsoft.ContainerService/managedClusters/write", "action", CONTRIBUTOR),
    (
        "Microsoft.ContainerService/managedClusters/listClusterUserCredential/action",
        "action",
        CONTRIBUTOR,
    ),
    ("Microsoft.Storage/storageAccounts/write", "action", CONTRIBUTOR),
    ("Microsoft.Storage/storageAccounts/fileServices/write", "action", CONTRIBUTOR),
    ("Microsoft.Storage/storageAccounts/blobServices/containers/write", "action", CONTRIBUTOR),
    (
        "Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies/lock/action",
        "action",
        CONTRIBUTOR,
    ),
    ("Microsoft.KeyVault/vaults/write", "action", CONTRIBUTOR),
    ("Microsoft.ManagedIdentity/userAssignedIdentities/write", "action", CONTRIBUTOR),
    (
        "Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials/write",
        "action",
        CONTRIBUTOR,
    ),
    ("Microsoft.Cdn/profiles/write", "action", CONTRIBUTOR),
    ("Microsoft.Authorization/roleAssignments/write", "action", RBAC_ADMIN),
    ("Microsoft.KeyVault/vaults/secrets/setSecret/action", "dataAction", SECRETS_OFFICER),
    ("Microsoft.KeyVault/vaults/secrets/readMetadata/action", "dataAction", SECRETS_OFFICER),
]

# cli/cloud-installer/src/server/preflight/requirements.ts CONTROL_ACTIONS: the
# one action that belongs to the subscription rather than to a resource group.
RESOURCE_GROUP_WRITE = "Microsoft.Resources/subscriptions/resourceGroups/write"

# cli/cloud-installer/src/server/preflight/preflight-engine.ts PUBLIC_IP_QUOTA
# and its judgeQuota call: the edge needs one public IP address.
PUBLIC_IP_QUOTA = "PublicIPAddresses"
PUBLIC_IPS_NEEDED = 1

# docs/user-guide/install/azure.md "Have ready": the Marketplace form needs
# Contributor or Owner on the subscription. These probe the part of that
# grant the form uses: a resource group, the managed application, a deployment.
MARKETPLACE_ACTIONS = [
    ("Microsoft.Resources/subscriptions/resourceGroups/write", "action", CONTRIBUTOR),
    ("Microsoft.Solutions/applications/write", "action", CONTRIBUTOR),
    ("Microsoft.Resources/deployments/write", "action", CONTRIBUTOR),
]

# docs/user-guide/install/azure.md "Subscription type": a free trial, Azure for
# Students or a sponsored subscription cannot buy from Azure Marketplace. The
# installer sources hold no offer-type rule. Visual Studio (MSDN) subscriptions
# are not named in the docs; their credit cannot pay for third-party offers, so
# they get WARN rather than FAIL.
CANNOT_BUY = {
    "freetrial": "a free trial",
    "azureforstudents": "Azure for Students",
    "azureforstudentsstarter": "Azure for Students",
    "sponsored": "a sponsored subscription",
}
MAY_NOT_BUY = {
    "msdn": "an MSDN / Visual Studio subscription, whose credit cannot pay for Marketplace offers",
    "msdndevtest": "an MSDN / Visual Studio dev-test subscription, whose credit cannot pay for Marketplace offers",
}
CAN_BUY = {"payasyougo", "enterpriseagreement"}


# Each control of deploy/marketplace/azure/createUiDefinition.json that reads Azure or refuses
# a value, and the check here that does the same. `input:` rules run in the install skill's
# form_contract.validate. tests/structural/studio-setup-form-parity.test.ts keeps this complete.
FORM_PARITY: dict[str, str] = {
    **{
        f"register{name}": "azure.providers.registered"
        for name in (
            "Compute",
            "ContainerService",
            "Network",
            "Storage",
            "KeyVault",
            "ManagedIdentity",
            "Cdn",
        )
    },
    "skus": "azure.vm-size.offered",
    "usages": "azure.quota.regional-vcpus",
    "containerUsages": "azure.quota.container-instances",
    "containerQuotaGate": "azure.quota.container-instances",
    **{
        name: "azure.size.pods-fit"
        for name in (
            "backendPods",
            "frontendPods",
            "lgtmVcpu",
            "lgtmMemoryGb",
            "postgresVcpu",
            "postgresMemoryGb",
            "obotMcpVcpu",
            "obotMcpMemoryGb",
        )
    },  # fmt: skip
    "subnets": "azure.network.subnet",
    "caCertificate": "input: the root certificate is PEM and holds no private key",
    "gatewayFeature": "azure.network.gateway-feature",
    "gatewayFeatureGate": "azure.network.gateway-feature",
    "vaultFacts": "azure.encryption.vault",
    "keyFacts": "azure.encryption.key",
    "keyName": "azure.encryption.key",
    "identities": "azure.encryption.app-identity",
    "applicationIdentity": "azure.encryption.app-identity",
    "appIdentityFacts": "azure.encryption.app-identity-role",
    "identityFacts": "azure.encryption.key-identity-role",
    "vaultGrants": "azure.encryption.key-identity-role",
    "operatorGrants": "azure.encryption.app-identity-role",
    "policyAssignments": "azure.policy.restrictions",
    "policyGate": "azure.policy.restrictions",
    "scriptStorageCheck": "azure.policy.script-storage",
    **{f"{probe['key']}Check": "azure.policy.restrictions" for probe in options.load_probes()["probes"]},
}


# ---------------------------------------------------------------------------
# Rules, kept free of I/O so the tests can drive them directly.


def vm_size_name_ok(name: str) -> bool:
    """cli/cloud-installer/src/server/preflight/requirements.ts isOfferedVmSize."""
    parsed = AZURE_SIZE.match(name)
    if not parsed:
        return False
    family, vcpus, constrained, features = parsed.group(1), parsed.group(2), parsed.group(3), parsed.group(4)
    if AZURE_FAMILY_LEFT_OUT.match(family):
        return False
    if "p" in (features or ""):
        return False
    return int(constrained or vcpus) >= MIN_VCPUS


def sku_facts(sku: dict) -> dict:
    """The facts the size rule reads, from one Compute SKU row."""
    caps = {c.get("name"): c.get("value") for c in sku.get("capabilities") or []}

    def number(key: str) -> float:
        try:
            return float(caps.get(key) or 0)
        except ValueError:
            return 0.0

    arch = caps.get("CpuArchitectureType")
    return {
        "vcpus": number("vCPUs"),
        "memory_gib": number("MemoryGB"),
        # An absent architecture is an old x64 size, not an unknown one.
        "x64": arch is None or arch == "x64",
        "burstable": bool(re.match(r"^Standard_B\d", sku.get("name", ""))),
        "gpu": number("GPUs") > 0,
        "family": sku.get("family", ""),
    }


def describe_restrictions(restrictions: list[dict], location: str) -> str:
    """Where a SKU is restricted: the zones a Zone restriction names, else the whole location."""
    parts: list[str] = []
    reasons, zones = set(), set()
    whole = False
    for item in restrictions:
        reasons.add(item.get("reasonCode") or "restricted")
        if str(item.get("type", "")).lower() == "zone":
            zones.update(str(z) for z in (item.get("restrictionInfo") or {}).get("zones") or [])
        else:
            whole = True
    ordered = sorted(zones, key=lambda z: (not z.isdigit(), int(z) if z.isdigit() else 0, z))
    named = f"zone{'s' if len(ordered) > 1 else ''} {', '.join(ordered)}"
    if whole and zones:
        parts.append(f"in all of {location} and in {named}")
    elif whole or not zones:
        parts.append(f"in {location}")
    else:
        parts.append(f"in {named} of {location}")
    return f"{parts[0]} ({', '.join(sorted(reasons))})"


def size_problems(name: str, facts: dict) -> list[str]:
    """cli/cloud-installer/src/server/preflight/requirements.ts suitsNewCluster."""
    problems = []
    if not vm_size_name_ok(name):
        problems.append("the name marks a burstable, GPU, HPC or Arm family or fewer than 4 vCPU")
    if not facts["x64"]:
        problems.append("it is not x64")
    if facts["burstable"]:
        problems.append("it is burstable")
    if facts["gpu"]:
        problems.append("it has a GPU")
    if facts["vcpus"] < MIN_VCPUS:
        problems.append(f"it has {facts['vcpus']:g} vCPU (needs at least {MIN_VCPUS})")
    if facts["memory_gib"] < MIN_MEMORY_GIB:
        problems.append(f"it has {facts['memory_gib']:g} GiB (needs at least {MIN_MEMORY_GIB})")
    return problems


def _pattern_regex(pattern: str) -> re.Pattern:
    # cli/cloud-installer/src/server/preflight/rbac-eval.ts toRegex: `*` matches
    # any characters including `/`, case does not matter, the rest is literal.
    escaped = re.escape(pattern).replace(r"\*", ".*")
    return re.compile(f"^{escaped}$", re.IGNORECASE)


def action_allowed(sets: list[dict], action: str, kind: str) -> bool:
    """cli/cloud-installer/src/server/preflight/rbac-eval.ts actionAllowed.

    A `notActions` entry subtracts only inside the role that declares it, so a
    second role granting the same action still allows it.
    """
    allow_key, deny_key = ("actions", "notActions") if kind == "action" else ("dataActions", "notDataActions")
    for entry in sets:
        allows = entry.get(allow_key) or []
        denies = entry.get(deny_key) or []
        if any(_pattern_regex(p).match(action) for p in allows) and not any(
            _pattern_regex(p).match(action) for p in denies
        ):
            return True
    return False


def offer_verdict(quota_id: str) -> tuple[str, str]:
    """(status, what the id means) for a subscription's quotaId."""
    prefix = quota_id.split("_", 1)[0].lower()
    if prefix in CANNOT_BUY:
        return FAIL, CANNOT_BUY[prefix]
    if prefix in MAY_NOT_BUY:
        return WARN, MAY_NOT_BUY[prefix]
    if prefix in CAN_BUY or prefix.startswith("mca") or prefix.startswith("microsoftcustomeragreement"):
        return PASS, quota_id.split("_", 1)[0]
    return WARN, quota_id


# ---------------------------------------------------------------------------
# az access


def location_key(location: str) -> str:
    return location.replace(" ", "").lower()


def quota_update(
    sub_id: str, provider: str, location: str, rows: list[tuple[str, int]], more: tuple[str, ...]
) -> list[str]:
    """`az quota` is an extension, so it is added first; each row is raised to what the install needs.

    The scope names the subscription, so the commands carry no --subscription.
    """
    scope = f"/subscriptions/{sub_id}/providers/{provider}/locations/{location_key(location)}"
    commands = [cmd("az", "extension", "add", "--name", "quota")]
    for name, value in rows:
        commands.append(
            cmd(
                "az",
                "quota",
                "update",
                "--resource-name",
                name,
                "--scope",
                scope,
                "--limit-object",
                f"value={value}",
                *more,
            )
        )
    return commands


# `az account show` reports a managed identity under these user names; none can be
# named in a role assignment from the name alone.
MANAGED_IDENTITY_NAMES = {"systemassignedidentity", "userassignedidentity"}

AssigneeArgs = Callable[[], list[str]]


def no_assignee() -> list[str]:
    return []


def assignee_resolver(runner: Runner, user: dict) -> AssigneeArgs:
    """The `az role assignment create` arguments that name the signed-in account, read lazily.

    A user is named by object id (the sign-in name can be a guest's `#EXT#` alias that
    `--assignee` does not resolve), read with the read-only `az ad signed-in-user show`.
    A service principal is named by its app id. When the account cannot be named, the
    result is empty: no command, rather than a placeholder that would be pasted.
    """

    def resolve() -> list[str]:
        name = str(user.get("name") or "")
        if not name or name.lower() in MANAGED_IDENTITY_NAMES:
            return []
        if str(user.get("type") or "").lower() == "serviceprincipal":
            return ["--assignee", name, "--assignee-principal-type", "ServicePrincipal"]
        try:
            oid = az(runner, ["ad", "signed-in-user", "show", "--query", "id"])
        except CliError:
            return []
        if not isinstance(oid, str) or not oid:
            return []
        return ["--assignee-object-id", oid, "--assignee-principal-type", "User"]

    return resolve


def assign_roles(assignee_args: AssigneeArgs, roles: list[str], scope: str) -> list[str]:
    """One assignment per role, or none when the account cannot be named."""
    assignee = assignee_args()
    if not assignee:
        return []
    return [
        cmd("az", "role", "assignment", "create", *assignee, "--role", role, "--scope", scope)
        for role in roles
    ]


# ---------------------------------------------------------------------------
# Checks


def signed_in(runner: Runner, subscription: str | None, report: Report) -> tuple[str, dict] | None:
    """Returns (subscription id, the `user` object of `az account show`) to check, or None
    after adding a stopping result."""
    rid, title = "azure.signin.subscription", "Signed in, subscription reachable and Enabled"
    login = "Sign in yourself in a terminal with the command below, then run this check again."
    try:
        az(runner, ["account", "show"])
    except CliError as error:
        if error.kind == "missing":
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    "The Azure CLI (`az`) is not on PATH.",
                    "Install the Azure CLI, run `az login`, then run this check again.",
                )
            )
        else:
            report.add(
                Result(rid, title, UNKNOWN, f"Not signed in to Azure: {error}", login, [cmd("az", "login")])
            )
        return None
    try:
        info = az(runner, ["account", "show", *(["--subscription", subscription] if subscription else [])])
    except CliError as error:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"Signed in, but the subscription could not be read: {error}",
                "Check the subscription id or name (`az account list`). If it is in another "
                "tenant, run `az login --tenant <tenant-id>`.",
            )
        )
        return None
    info = info if isinstance(info, dict) else {}
    sub_id = info.get("id") or subscription or ""
    state = info.get("state", "")
    user = info.get("user") if isinstance(info.get("user"), dict) else {}
    who = str(user.get("name") or "the signed-in account")
    if state != "Enabled":
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"Subscription {sub_id} ({info.get('name', '')}) is {state or 'in an unknown state'}, "
                "not Enabled.",
                "The subscription owner or the billing admin must re-enable it, or choose another subscription.",
            )
        )
        return None
    report.add(
        Result(
            rid,
            title,
            PASS,
            f"Signed in as {who}; subscription {info.get('name', '')} ({sub_id}) is Enabled.",
        )
    )
    return sub_id, user


def check_location(runner: Runner, sub_id: str, location: str, report: Report) -> bool:
    """False when the location is proven not to exist; the location-dependent checks then skip."""
    rid, title = "azure.location.valid", "Location is an Azure location for this subscription"
    fix_read = "Check the name against `az account list-locations -o table`."
    try:
        # The REST list is what `az account list-locations` calls, but it takes
        # the subscription id, where the CLI command reads only the selected one.
        data = az_rest(runner, "get", f"/subscriptions/{sub_id}/locations?api-version=2022-12-01")
        rows = data.get("value") if isinstance(data, dict) else None
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the locations", fix_read))
        return True
    if not isinstance(rows, list) or not rows:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                "Azure returned no usable list of locations, so the name was not checked.",
                fix_read,
            )
        )
        return True
    wanted = location_key(location)
    for row in rows:
        if wanted in (location_key(str(row.get("name", ""))), location_key(str(row.get("displayName", "")))):
            report.add(Result(rid, title, PASS, f"{location} is an Azure location for this subscription."))
            return True
    report.add(
        Result(
            rid,
            title,
            FAIL,
            f"{location} is not an Azure location for this subscription.",
            "Use a name such as southeastasia, see `az account list-locations -o table`.",
        )
    )
    return False


def check_resource_group(
    runner: Runner, sub_id: str, resource_group: str, location: str, report: Report
) -> bool | None:
    """Whether the group the installer is handed exists (None when that could not be read)."""
    rid, title = "azure.resource-group.exists", f"Resource group {resource_group} exists"
    fix_read = "Check the group under Resource groups in the portal, or run `az group show`."
    try:
        data = az_rest(
            runner, "get", f"/subscriptions/{sub_id}/resourcegroups/{resource_group}?api-version=2021-04-01"
        )
    except CliError as error:
        text = f"{error} {error.stderr}".lower()
        if not refused(error) and ("resourcegroupnotfound" in text or HTTP_404.search(text)):
            report.add(
                Result(
                    rid,
                    title,
                    FAIL,
                    f"Resource group {resource_group} does not exist in this subscription.",
                    "Someone with Contributor or Owner on the subscription creates it first with the command "
                    "below, or leave out --resource-group and the installer creates its own. The installer "
                    "builds inside the group it is given and does not create it.",
                    [
                        cmd(
                            "az",
                            "group",
                            "create",
                            "--name",
                            resource_group,
                            "--location",
                            location,
                            "--subscription",
                            sub_id,
                        )
                    ],
                )
            )
            return False
        report.add(unknown_from(error, rid, title, "Reading the resource group", fix_read))
        return None
    if not isinstance(data, dict) or not data.get("name") or not data.get("location"):
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"Azure returned no usable details for resource group {resource_group}, so its existence was not confirmed.",
                fix_read,
            )
        )
        return None
    actual = str(data["location"])
    if location_key(actual) != location_key(location):
        report.add(
            Result(
                rid,
                title,
                WARN,
                f"Resource group {resource_group} exists in {actual}, but the cluster is built in {location}.",
                f"Carry on if that is intended, or pass --location {actual} so the check matches the install.",
            )
        )
    else:
        report.add(Result(rid, title, PASS, f"Resource group {resource_group} exists in {actual}."))
    return True


def check_offer(runner: Runner, sub_id: str, report: Report) -> None:
    rid, title = "azure.subscription.marketplace-offer", "Subscription type can buy from Marketplace"
    fix_read = "Open the subscription in the Azure portal and read its offer under Overview, or ask the billing admin."
    try:
        data = az_rest(runner, "get", f"/subscriptions/{sub_id}?api-version=2022-12-01")
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the subscription's offer", fix_read))
        return
    policies = (data or {}).get("subscriptionPolicies") if isinstance(data, dict) else None
    quota_id = (policies or {}).get("quotaId")
    if not quota_id:
        report.add(Result(rid, title, UNKNOWN, "Azure returned no quotaId for this subscription.", fix_read))
        return
    status, meaning = offer_verdict(quota_id)
    if status == FAIL:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"Offer id {quota_id}: this is {meaning}, which cannot buy from Azure Marketplace.",
                "Use a pay-as-you-go or company (EA / MCA) subscription. The user or the billing admin chooses it.",
            )
        )
    elif status == PASS:
        report.add(
            Result(rid, title, PASS, f"Offer id {quota_id}: {meaning}, which can buy from Marketplace.")
        )
    else:
        report.add(
            Result(
                rid,
                title,
                WARN,
                f"Offer id {quota_id} is not one this check knows.",
                "Ask the billing admin whether this subscription type can buy from Azure Marketplace.",
            )
        )


def read_permissions(
    runner: Runner, sub_id: str, resource_group: str | None = None
) -> tuple[list[dict], bool]:
    """The caller's effective permission sets at the subscription (or one resource group), and whether the cap hit."""
    scope = f"/subscriptions/{sub_id}" + (f"/resourceGroups/{resource_group}" if resource_group else "")

    def fetch(token: str | None) -> tuple[list, str | None]:
        path = token or f"{scope}/providers/Microsoft.Authorization/permissions?api-version=2022-04-01"
        data = az_rest(runner, "get", path)
        data = data if isinstance(data, dict) else {}
        link = data.get("nextLink")
        # `az rest` signs whatever it is given, so a continuation is followed
        # only when it stays on the ARM host.
        if link and not link.startswith(f"{ARM}/"):
            raise CliError(
                "failed", "the permissions list continued to a host other than Azure Resource Manager"
            )
        return data.get("value") or [], link

    return collect_pages(fetch, MAX_PAGES)


def check_rights(
    sets: list[dict] | None,
    capped: bool,
    error: CliError | None,
    route: str,
    report: Report,
    resource_group: str | None = None,
    sub_id: str = "",
    assignee: AssigneeArgs = no_assignee,
) -> None:
    rid = "azure.rights.subscription"
    title = (
        f"Signed-in account's rights on resource group {resource_group}"
        if resource_group
        else "Signed-in account's rights at subscription scope"
    )
    fix_read = "Ask a subscription Owner to confirm your roles, or run the Cloud Installer's own checks."
    if error is not None:
        report.add(unknown_from(error, rid, title, "Reading your effective permissions", fix_read))
        return
    if capped:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"More than {MAX_PAGES} pages of permissions; not all were read.",
                fix_read,
            )
        )
        return
    required = MARKETPLACE_ACTIONS if route == "marketplace" else INSTALLER_ACTIONS
    scope = "the subscription"
    scope_id = f"/subscriptions/{sub_id}"
    if resource_group and route == "installer":
        # requirements.ts requiredControlActions(false): a run handed a group
        # never creates one, so the subscription-level write is not required.
        required = [entry for entry in required if entry[0] != RESOURCE_GROUP_WRITE]
        scope = f"resource group {resource_group}"
        scope_id += f"/resourceGroups/{resource_group}"
    missing = [(a, k, r) for a, k, r in required if not action_allowed(sets or [], a, k)]
    if not missing:
        what = (
            "Contributor-equivalent rights"
            if route == "marketplace"
            else "every action the installer plan needs"
        )
        report.add(Result(rid, title, PASS, f"The account holds {what} at {scope}."))
        return
    if resource_group and route == "installer" and all(k == "dataAction" for _, k, _ in missing):
        # preflight-engine.ts checkKeyVaultData: the installer accepts a grant
        # made on the vault itself, which this scope does not show.
        kv_commands = assign_roles(assignee, [SECRETS_OFFICER], scope_id)
        report.add(
            Result(
                rid,
                title,
                WARN,
                f"Key Vault secret rights are not granted on {scope}: "
                + ", ".join(a for a, _, _ in missing)
                + ". A grant on the vault itself is not visible at this scope.",
                "If the vault already carries a Key Vault Secrets Officer grant for this account, carry on: "
                "the installer accepts it. Otherwise a subscription or resource group Owner assigns "
                + (
                    "Key Vault Secrets Officer with the command below."
                    if kv_commands
                    else f"Key Vault Secrets Officer on {scope}."
                ),
                kv_commands,
            )
        )
        return
    roles = sorted({r for _, _, r in missing})
    names = ", ".join(a for a, _, _ in missing)
    role_commands = assign_roles(assignee, roles, scope_id)
    report.add(
        Result(
            rid,
            title,
            FAIL,
            f"{len(missing)} of {len(required)} required actions are not granted: {names}.",
            "A subscription Owner or User Access Administrator must assign: "
            + ", ".join(roles)
            + f" (smallest built-in roles) on {scope}"
            + (", with the commands below." if role_commands else "."),
            role_commands,
        )
    )


def check_providers(runner: Runner, sub_id: str, sets: list[dict] | None, report: Report) -> None:
    rid, title = "azure.providers.registered", "The 7 resource providers are registered"
    try:
        rows = az(
            runner,
            [
                "provider",
                "list",
                "--subscription",
                sub_id,
                "--query",
                "[].{namespace:namespace,registrationState:registrationState}",
            ],
        )
    except CliError as error:
        report.add(
            unknown_from(
                error,
                rid,
                title,
                "Reading the resource providers",
                "Ask a Contributor or Owner to list them under Subscription > Resource providers.",
            )
        )
        return
    states = {r.get("namespace", "").lower(): r.get("registrationState", "") for r in rows or []}
    missing = [ns for ns in REQUIRED_PROVIDERS if states.get(ns.lower()) != "Registered"]
    if not missing:
        report.add(Result(rid, title, PASS, f"All {len(REQUIRED_PROVIDERS)} are Registered."))
        return
    # The Marketplace form registers them with the account's own rights.
    detail = f"Not registered: {', '.join(missing)}."
    register = [
        cmd("az", "provider", "register", "--namespace", ns, "--subscription", sub_id) for ns in missing
    ]
    if sets is None:
        report.add(
            Result(
                rid,
                title,
                WARN,
                detail
                + " Could not tell whether this account may register them, because its rights were not read.",
                "Fix the rights result first, then run this check again. A Contributor or Owner can register "
                "them (Portal: Subscription > Resource providers, or the commands below), or the form or "
                "installer does it.",
                register,
            )
        )
        return
    can_register = all(action_allowed(sets, f"{ns}/register/action", "action") for ns in missing)
    if can_register:
        report.add(
            Result(
                rid,
                title,
                WARN,
                detail + " This account may register them.",
                "Register them yourself (the commands below, or Portal: Subscription > Resource providers), "
                "or let the form or installer do it.",
                register,
            )
        )
    else:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                detail + " This account may not register them.",
                "Ask a Contributor or Owner of the subscription to register these resource providers "
                "with the commands below.",
                register,
            )
        )


def region_skus(runner: Runner, sub_id: str, location: str) -> tuple[list, bool]:
    """The region's Compute SKU rows, and whether the page cap cut the list short."""
    # `az vm list-skus` filters client-side after fetching the whole region and
    # takes minutes; the REST list answers in seconds. It is one large page.
    first = (
        f"/subscriptions/{sub_id}/providers/Microsoft.Compute/skus?api-version=2021-07-01"
        f"&$filter=location%20eq%20%27{location_key(location)}%27"
    )

    def fetch(token: str | None) -> tuple[list, str | None]:
        data = az_rest(runner, "get", token or first)
        data = data if isinstance(data, dict) else {}
        link = data.get("nextLink")
        # `az rest` sends the user's token to the link, so it must stay on Azure Resource Manager.
        if link and not link.startswith(f"{ARM}/"):
            raise CliError("failed", "the SKU list continued to a host other than Azure Resource Manager")
        return data.get("value") or [], link

    return collect_pages(fetch, MAX_PAGES)


def check_vm_size(runner: Runner, sub_id: str, location: str, size: str, report: Report) -> dict | None:
    """Returns the size's facts when it is offered, for the quota checks."""
    rid, title = "azure.vm-size.offered", "VM size offered here and suitable for nodes"
    fix_read = (
        "Ask a Contributor to confirm the size under Subscription > Usage + quotas, or pick another size."
    )
    try:
        rows, capped = region_skus(runner, sub_id, location)
    except CliError as error:
        report.add(unknown_from(error, rid, title, f"Reading the VM sizes for {location}", fix_read))
        return None
    if capped:
        report.add(
            Result(rid, title, UNKNOWN, f"More than {MAX_PAGES} pages of SKUs; not all were read.", fix_read)
        )
        return None
    rows = [r for r in rows if r.get("resourceType") == "virtualMachines"]
    sku = next((r for r in rows or [] if r.get("name", "").lower() == size.lower()), None)
    if sku is None:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{size} is not offered in {location}.",
                "Choose another size or region; the user decides, no one else needs to act.",
            )
        )
        return None
    restrictions = sku.get("restrictions") or []
    if restrictions:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{size} is restricted for this subscription {describe_restrictions(restrictions, location)}.",
                "Choose another size or region, or ask Azure support to lift the restriction (a subscription owner opens it). "
                "The Cloud Installer and the Marketplace form do not offer a size with any restriction, even a zone-only one.",
            )
        )
        # The quota is still worth comparing: it is what a lifted restriction needs.
        return sku_facts(sku)
    facts = sku_facts(sku)
    problems = size_problems(size, facts)
    if problems:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{size} does not suit Vibedata nodes: " + "; ".join(problems) + ".",
                f"Choose an x64 size with at least {MIN_VCPUS} vCPU and {MIN_MEMORY_GIB} GiB, not burstable, GPU or HPC (for example {DEFAULT_VM_SIZE}).",
            )
        )
        return None
    report.add(
        Result(
            rid,
            title,
            PASS,
            f"{size} is offered in {location}: {facts['vcpus']:g} vCPU, {facts['memory_gib']:g} GiB, x64, not restricted.",
        )
    )
    return facts


def _usage_row(rows: list[dict], name: str) -> dict | None:
    wanted = name.lower()
    for row in rows:
        if str((row.get("name") or {}).get("value", "")).lower() == wanted:
            return row
    return None


def check_vcpu_quota(
    runner: Runner,
    sub_id: str,
    location: str,
    size: str,
    nodes: int,
    facts: dict | None,
    report: Report,
    route: str = "marketplace",
) -> None:
    rid, title = "azure.quota.regional-vcpus", "Regional vCPU quota for the nodes"
    fix_read = "Check Subscription > Usage + quotas in the portal for the region."
    if facts is None:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"{size}'s vCPU count is not known, so the quota was not compared.",
                "Fix the VM size result first, then run this check again.",
            )
        )
        return
    try:
        rows = az(
            runner, ["vm", "list-usage", "--subscription", sub_id, "--location", location_key(location)]
        )
    except CliError as error:
        report.add(unknown_from(error, rid, title, f"Reading the vCPU usage for {location}", fix_read))
        return
    rows = rows if isinstance(rows, list) else []
    needed = int(nodes * facts["vcpus"])
    problems, missing_rows = [], []
    raise_rows: list[tuple[str, int]] = []
    for label, key in ((f"the {facts['family']} family", facts["family"]), ("Total Regional vCPUs", "cores")):
        row = _usage_row(rows, key)
        if row is None:
            missing_rows.append(label)
            continue
        free = int(row.get("limit", 0)) - int(row.get("currentValue", 0))
        if free < needed:
            problems.append(f"{label} has {free} vCPU free")
            raise_rows.append((str(row["name"]["value"]), int(row.get("currentValue", 0)) + needed))
    if problems:
        fix = (
            f"Open an Azure support request for more vCPU quota in {location} (a subscription owner or "
            "Contributor), or request it with the commands below. "
        )
        if route == "installer":
            # preflight-engine.ts checkQuota: a shortfall is a blocking finding.
            fix += "The Cloud Installer stops on this."
            status = FAIL
        else:
            fix += "The Marketplace form warns about this but does not stop."
            status = WARN
        report.add(
            Result(
                rid,
                title,
                status,
                f"{nodes} nodes of {size} need {needed} vCPU, but " + "; ".join(problems) + ".",
                fix,
                quota_update(
                    sub_id, "Microsoft.Compute", location, raise_rows, ("--resource-type", "dedicated")
                ),
            )
        )
    elif missing_rows:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"The usage list has no row for {', '.join(missing_rows)}, so capacity is not proven.",
                f"Check that {size} is offered to this subscription in {location}, then run this check again.",
            )
        )
    else:
        report.add(
            Result(
                rid,
                title,
                PASS,
                f"Both the {facts['family']} family and Total Regional vCPUs have at least {needed} vCPU free.",
            )
        )


def check_public_ip_quota(runner: Runner, sub_id: str, location: str, report: Report) -> None:
    """The installer's edge address: one free PublicIPAddresses in the region."""
    rid, title = "azure.quota.public-ip", "Public IP address quota for the edge (installer)"
    fix_read = "Check Subscription > Usage + quotas in the portal, filter Network."
    first = (
        f"/subscriptions/{sub_id}/providers/Microsoft.Network/locations/{location_key(location)}"
        "/usages?api-version=2023-09-01"
    )

    def fetch(token: str | None) -> tuple[list, str | None]:
        data = az_rest(runner, "get", token or first)
        data = data if isinstance(data, dict) else {}
        link = data.get("nextLink")
        if link and not link.startswith(f"{ARM}/"):
            raise CliError("failed", "the usage list continued to a host other than Azure Resource Manager")
        return data.get("value") or [], link

    try:
        rows, capped = collect_pages(fetch, MAX_PAGES)
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Reading the network quota", fix_read))
        return
    row = _usage_row(rows, PUBLIC_IP_QUOTA)
    if row is None:
        # An absent row is never capacity; a capped read may have missed it.
        detail = (
            f"More than {MAX_PAGES} pages of network usage; not all were read."
            if capped
            else "The network usage list has no PublicIPAddresses row, so capacity is not proven."
        )
        report.add(Result(rid, title, UNKNOWN, detail, fix_read))
        return
    free = int(row.get("limit", 0)) - int(row.get("currentValue", 0))
    if free < PUBLIC_IPS_NEEDED:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{location} has no public IP address left ({row.get('currentValue')} of {row.get('limit')} in use); the edge needs {PUBLIC_IPS_NEEDED}.",
                # No command: the quota API takes no public IP request in the shape the
                # compute rows use, so the portal is the route.
                f"A subscription owner or Contributor raises the Public IP address quota for {location} under "
                "Subscription > Usage + quotas (filter Network), or chooses another region.",
            )
        )
    else:
        report.add(
            Result(
                rid,
                title,
                PASS,
                f"{free} public IP address(es) free in {location}; the edge needs {PUBLIC_IPS_NEEDED}.",
            )
        )


def check_aci_quota(runner: Runner, sub_id: str, location: str, report: Report) -> None:
    rid, title = "azure.quota.container-instances", "Container Instances Standard Cores (Marketplace)"
    fix_read = "Check the Container Instances quota in the portal (Subscription > Usage + quotas, filter Container Instances)."
    try:
        data = az_rest(
            runner,
            "get",
            f"/subscriptions/{sub_id}/providers/Microsoft.ContainerInstance/locations/{location_key(location)}"
            "/usages?api-version=2023-05-01",
        )
    except CliError as error:
        if "missingsubscriptionregistration" in f"{error} {error.stderr}".lower():
            report.add(
                Result(
                    rid,
                    title,
                    UNKNOWN,
                    "Microsoft.ContainerInstance is not registered in this subscription, so its quota cannot be read.",
                    "The Marketplace form registers it, so this quota can be read after that or by a Contributor. "
                    + fix_read,
                )
            )
            return
        report.add(unknown_from(error, rid, title, "Reading the Container Instances quota", fix_read))
        return
    rows = (data or {}).get("value") if isinstance(data, dict) else None
    row = _usage_row(rows or [], "StandardCores")
    if row is None:
        report.add(
            Result(
                rid,
                title,
                UNKNOWN,
                f"Azure returned no StandardCores row for {location}, so capacity is not proven.",
                fix_read,
            )
        )
        return
    free = int(row.get("limit", 0)) - int(row.get("currentValue", 0))
    if free < ACI_CORES_NEEDED:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{free} Standard Cores free in {location} ({row.get('currentValue')} of {row.get('limit')} in use); the install needs {ACI_CORES_NEEDED}.",
                f"A Container Instances quota increase needs an Azure support request in {location} (no command raises it); alternatively delete an old Vibedata application that holds 4 cores, or choose another region.",
            )
        )
    else:
        report.add(
            Result(
                rid,
                title,
                PASS,
                f"{free} Standard Cores free in {location}; the install needs {ACI_CORES_NEEDED}.",
            )
        )


def check_marketplace_policy_manual(report: Report) -> None:
    report.add(
        Result(
            "azure.policy.marketplace-purchase",
            "Marketplace purchases allowed by billing policy",
            MANUAL,
            "The CLI cannot read the billing-account Marketplace policy or a private Marketplace.",
            "Ask the billing admin: Enterprise Agreement, the Enterprise Administrator turns on Azure Marketplace "
            "purchases (Cost Management + Billing > Policies). Microsoft Customer Agreement, the billing profile owner "
            "turns on the Azure Marketplace policy. Private Azure Marketplace, a Marketplace Admin adds the Vibedata offer.",
        )
    )


def check_script_storage_policy(runner: Runner, sub_id: str, location: str, report: Report) -> None:
    """The form's `scriptStorageCheck`: would Azure Policy deny the script's storage account?"""
    rid, title = "azure.policy.script-storage", "Policy on storage shared-key access"
    fix_read = "Ask the Azure admin whether a policy denies storage accounts with shared key access."
    # deploy/marketplace/azure/createUiDefinition.json scriptStorageCheck: the
    # account Azure creates for the deployment script, with shared key on.
    body = {
        "resourceDetails": {
            "apiVersion": "2023-05-01",
            "resourceContent": {
                "type": "Microsoft.Storage/storageAccounts",
                "location": location_key(location),
                "kind": "StorageV2",
                "sku": {"name": "Standard_LRS"},
                "properties": {
                    "allowSharedKeyAccess": True,
                    "publicNetworkAccess": "Enabled",
                    "networkAcls": {"defaultAction": "Allow"},
                },
            },
        }
    }
    try:
        data = az_rest(
            runner,
            "post",
            f"/subscriptions/{sub_id}/providers/Microsoft.PolicyInsights/checkPolicyRestrictions?api-version=2023-03-01",
            body,
        )
    except CliError as error:
        report.add(unknown_from(error, rid, title, "Evaluating the policy", fix_read))
        return
    evaluations = (
        ((data or {}).get("contentEvaluationResult") or {}).get("policyEvaluations")
        if isinstance(data, dict)
        else None
    )
    if evaluations is None:
        report.add(
            Result(rid, title, UNKNOWN, "Azure answered the policy check without an evaluation.", fix_read)
        )
        return
    # createUiDefinition.json scriptStorageBlocked: any NonCompliant evaluation
    # shows the warning, whatever the effect, so the effect is only named here.
    names = []
    for item in evaluations:
        if str(item.get("evaluationResult", "")).lower() != "noncompliant":
            continue
        effect = (item.get("effectDetails") or {}).get("policyEffect") or "unknown effect"
        assignment = (item.get("policyInfo") or {}).get("policyAssignmentId", "")
        names.append(f"{assignment.rsplit('/', 1)[-1] or 'an unnamed assignment'} ({effect})")
    if not names:
        report.add(
            Result(
                rid,
                title,
                PASS,
                "No policy evaluates the script's storage account as non-compliant.",
            )
        )
        return
    report.add(
        Result(
            rid,
            title,
            WARN,
            f"Policy assignment(s) evaluate the install's script storage account as non-compliant: {', '.join(sorted(set(names)))}.",
            "Ask the Azure admin to turn on the policy's 'All managed resource groups' exclusion, which skips only "
            "storage inside groups an application owns. If it is already on, carry on.",
        )
    )


# ---------------------------------------------------------------------------


def run_checks(args: argparse.Namespace, runner: Runner, http: Http | None = None) -> Report:
    report = Report(
        "Azure",
        {
            "subscription": args.subscription,
            "location": args.location,
            "vm_size": args.vm_size,
            "nodes": args.nodes,
            "route": args.route,
            "resource_group": args.resource_group,
        },
    )
    signin = signed_in(runner, args.subscription, report)
    if signin is None:
        return report
    sub_id, user = signin
    assignee = assignee_resolver(runner, user)
    report.target["subscription"] = sub_id
    marketplace = args.route == "marketplace"
    # main() refuses --resource-group on the Marketplace route.
    resource_group = args.resource_group

    if marketplace:
        check_offer(runner, sub_id, report)

    location_ok = check_location(runner, sub_id, args.location, report)
    group_exists = True
    if resource_group:
        group_exists = check_resource_group(runner, sub_id, resource_group, args.location, report)

    sets, capped, perm_error = None, False, None
    if group_exists is False:
        report.add(
            Result(
                "azure.rights.subscription",
                f"Signed-in account's rights on resource group {resource_group}",
                UNKNOWN,
                "Not checked: the group does not exist.",
                "Create the group, then run this check again.",
            )
        )
    else:
        try:
            sets, capped = read_permissions(runner, sub_id, resource_group)
        except CliError as error:
            perm_error = error
        check_rights(sets, capped, perm_error, args.route, report, resource_group, sub_id, assignee)
    # A permission list that was cut short must not decide who may register.
    usable_sets = None if (capped or perm_error) else sets

    check_providers(runner, sub_id, usable_sets, report)
    if not location_ok:
        # Every remaining check reads something in the location.
        if marketplace:
            check_marketplace_policy_manual(report)
        return report
    facts = check_vm_size(runner, sub_id, args.location, args.vm_size, report)
    check_vcpu_quota(runner, sub_id, args.location, args.vm_size, args.nodes, facts, report, args.route)
    if not marketplace:
        check_public_ip_quota(runner, sub_id, args.location, report)
    if marketplace:
        check_aci_quota(runner, sub_id, args.location, report)
        check_marketplace_policy_manual(report)
        check_script_storage_policy(runner, sub_id, args.location, report)
        # The checks the Marketplace form runs on its other steps.
        options.check_terms_accepted(runner, sub_id, args, report)
        options.check_pods_fit(args, facts, args.nodes, report)
        options.check_network(runner, sub_id, args, report)
        options.check_customer_key(runner, sub_id, args, report)
        options.check_policy_restrictions(runner, sub_id, args, report)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only check that an Azure subscription is ready for a Vibedata install.",
    )
    parser.add_argument("--subscription", help="subscription id or name (default: the one `az` has selected)")
    parser.add_argument("--location", required=True, help="Azure region, for example southeastasia")
    parser.add_argument(
        "--vm-size", default=DEFAULT_VM_SIZE, help=f"node VM size (default {DEFAULT_VM_SIZE})"
    )
    parser.add_argument(
        "--nodes",
        type=positive_int(MAX_NODES),
        default=DEFAULT_NODES,
        help=f"node count, 1 to {MAX_NODES} (default {DEFAULT_NODES})",
    )
    parser.add_argument(
        "--route",
        choices=["marketplace", "installer"],
        default="marketplace",
        help="Marketplace form (default) or Cloud Installer",
    )
    parser.add_argument(
        "--resource-group",
        help="installer route: an existing resource group the install will use (checks rights there, "
        "not the right to create a group)",
    )
    add_option_flags(parser)
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    return parser


def add_option_flags(parser: argparse.ArgumentParser) -> None:
    """The Marketplace form's other choices, so the check covers them as the form does."""
    group = parser.add_argument_group("Marketplace choices (defaults are the form's)")
    group.add_argument("--plan", dest="plan_name", default=options.DEFAULT_PLAN, help="Marketplace plan")
    group.add_argument(
        "--access", choices=["public", "private"], default="public", help="public or private install"
    )
    group.add_argument(
        "--network-mode", choices=["new", "existing"], default="new", help="new network or your own subnet"
    )
    group.add_argument("--subnet", help="your own cluster subnet's full Azure id")
    group.add_argument(
        "--gateway-subnet", help="private install: the Application Gateway subnet's full Azure id"
    )
    group.add_argument("--network-identity", help="own subnet: the network identity's full Azure id")
    group.add_argument("--storage-connectivity", choices=["restricted", "private"], default="restricted")
    group.add_argument(
        "--studio-allowed-cidrs", default="", help="comma-separated address ranges allowed to reach Vibedata"
    )
    group.add_argument("--customer-key-vault", help="your own key: the Key Vault's full Azure id")
    group.add_argument("--customer-key-name", help="your own key: the RSA key's name")
    group.add_argument("--key-identity", help="your own key: the key identity's full Azure id")
    group.add_argument("--app-identity", help="your own key: the application identity's full Azure id")
    group.add_argument(
        "--tag", action="append", default=[], metavar="NAME=VALUE", help="a tag on every resource"
    )
    pods = options.sizing.DEFAULT_PODS
    group.add_argument("--backend-pods", type=int, default=pods.backend_pods)
    group.add_argument("--frontend-pods", type=int, default=pods.frontend_pods)
    for name, size in (("lgtm", pods.lgtm), ("postgres", pods.postgres), ("obot-mcp", pods.obot_mcp)):
        group.add_argument(f"--{name}-vcpu", type=float, default=size.vcpu)
        group.add_argument(f"--{name}-memory-gb", type=float, default=size.memory_gb)


def main(argv: list[str] | None = None, runner: Runner | None = None, http: Http | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.resource_group and args.route != "installer":
        parser.error(
            "--resource-group is only with --route installer; the Marketplace form creates its own resource group"
        )
    report = run_checks(args, runner or subprocess_runner, http or urllib_http)
    return emit(report, args.json)


if __name__ == "__main__":
    sys.exit(main())
