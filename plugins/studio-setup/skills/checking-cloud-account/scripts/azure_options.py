"""Checks for the install choices the Marketplace form also checks: pods, own network, own key,
Azure Policy and the plan's terms. Each mirrors a form step or the installer code named beside it.

All reads. A missing prerequisite is reported with the command or the role that fixes it.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
from pathlib import Path

import azure_sizing as sizing
from _common import FAIL, PASS, UNKNOWN, WARN, CliError, Report, Result, Runner, cli_json, cmd, unknown_from

ARM = "https://management.azure.com"
HERE = Path(__file__).resolve().parent
# Written by cli/cloud-installer/src/server/azure/__tests__/studio-setup-policy-probes.test.ts.
PROBES_FILE = HERE / "azure_policy_probes.json"

PUBLISHER = "vibedata-by-acceleratedata"
PRODUCT = "vd-sol-01"
DEFAULT_PLAN = "production-vibedata-studio-aks"

# Built-in role ids. A role counts when it is held at the scope or above it.
OWNER = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
CONTRIBUTOR = "b24988ac-6180-42a0-ab88-20f7382dd24c"
USER_ACCESS_ADMIN = "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9"
RBAC_ADMIN = "f58310d9-a9f6-439a-9e8d-f62e7b41a168"
IDENTITY_OPERATOR = "f1a07417-d97a-45cb-824c-7a7467783830"
CRYPTO_ENCRYPTION_USER = "e147488a-f6f5-4113-8e2d-b22465e65bf6"
# The roles that include each right.
GIVES_ROLES = {OWNER, USER_ACCESS_ADMIN, RBAC_ADMIN}
OPERATES_IDENTITY = {OWNER, CONTRIBUTOR, IDENTITY_OPERATOR}

# cli/cloud-installer/src/server/azure/subnet-facts.ts
MIN_SUBNET_PREFIX = 24
GATEWAY_DELEGATION = "microsoft.network/applicationgateways"
NETWORK_ISOLATION_FEATURE = "EnableApplicationGatewayNetworkIsolation"


def az(runner: Runner, args: list[str], timeout: int = 120) -> object:
    return cli_json(runner, ["az", *args, "--only-show-errors", "--output", "json"], timeout=timeout)


def az_rest(runner: Runner, method: str, path: str, body: dict | None = None) -> object:
    """`az rest`, refusing anything but a read.

    Mirrors cli/cloud-installer/src/server/azure/read-only-policy.ts: GET, plus
    the one POST that only evaluates Azure Policy and creates nothing.
    """
    method = method.lower()
    policy_check = re.search(r"/providers/Microsoft\.PolicyInsights/checkPolicyRestrictions\?", path)
    if method != "get" and not (method == "post" and policy_check):
        raise ValueError(f"refusing a non-read call: {method.upper()} {path}")
    args = ["rest", "--method", method, "--url", f"{ARM}{path}" if path.startswith("/") else path]
    if body is not None:
        args += ["--body", json.dumps(body)]
    return az(runner, args)


def name_of(resource_id: str) -> str:
    return resource_id.rstrip("/").rsplit("/", 1)[-1]


def held_roles(runner: Runner, scope: str, principal_id: str) -> set[str]:
    """The role ids the principal holds at the scope or above it, groups included, as the form reads them."""
    data = az_rest(
        runner,
        "get",
        f"{scope}/providers/Microsoft.Authorization/roleAssignments"
        f"?api-version=2022-04-01&$filter=assignedTo('{principal_id}')",
    )
    rows = (data or {}).get("value", []) if isinstance(data, dict) else []
    return {
        name_of((row.get("properties") or {}).get("roleDefinitionId", "")).lower()
        for row in rows
        if isinstance(row, dict)
    }


def grant_command(role: str, principal_id: str, scope: str) -> str:
    return cmd(
        "az", "role", "assignment", "create", "--role", role, "--assignee-object-id", principal_id,
        "--assignee-principal-type", "ServicePrincipal", "--scope", scope,
    )  # fmt: skip


def install_tags(args: argparse.Namespace) -> dict[str, str]:
    return dict(tag.split("=", 1) for tag in (getattr(args, "tag", None) or []))


# ---------------------------------------------------------------------------
# Size: do the pods fit the nodes?


def pods_of(args: argparse.Namespace) -> sizing.Pods:
    return sizing.Pods(
        backend_pods=args.backend_pods,
        frontend_pods=args.frontend_pods,
        lgtm=sizing.PodSize(args.lgtm_vcpu, args.lgtm_memory_gb),
        postgres=sizing.PodSize(args.postgres_vcpu, args.postgres_memory_gb),
        obot_mcp=sizing.PodSize(args.obot_mcp_vcpu, args.obot_mcp_memory_gb),
    )


def check_pods_fit(args: argparse.Namespace, facts: dict | None, nodes: int, report: Report) -> None:
    rid, title = "azure.size.pods-fit", "Vibedata's pods fit the nodes and leave room for agent sessions"
    if not facts:
        report.add(Result(rid, title, UNKNOWN, "The VM size could not be read, so the fit is not proven."))
        return
    cluster = sizing.Cluster(nodes, facts["vcpus"], facts["memory_gib"])
    pods = pods_of(args)
    problem = sizing.pods_do_not_fit(cluster, pods)
    if problem:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                f"{problem.message}.",
                f"Change the choice the message names: {', '.join(problem.keys)}.",
            )
        )
        return
    sessions = sizing.session_room(cluster, pods)
    report.add(Result(rid, title, PASS, f"Room for about {sessions} agent sessions at the same time."))


# ---------------------------------------------------------------------------
# Own network: subnet, gateway subnet, feature, network identity


def subnet_problems(
    subnet: dict, vnet_location: str, region: str, private_storage: bool, nodes: int
) -> list[str]:
    """cli/cloud-installer/src/server/azure/subnet-facts.ts subnetProblems, without the operator's own rights:
    a Marketplace install writes as its own identity."""
    problems = []
    if vnet_location.replace(" ", "").lower() != region.replace(" ", "").lower():
        problems.append(f"it is in {vnet_location}, and the install is in {region}")
    cidr = subnet.get("addressPrefix") or (subnet.get("addressPrefixes") or ["/"])[0]
    prefix = cidr.split("/")[-1]
    if not prefix.isdigit() or int(prefix) > MIN_SUBNET_PREFIX:
        problems.append(f"it is {cidr}; the cluster needs at least 256 addresses (/24 or larger)")
    elif (free := 2 ** (32 - int(prefix)) - 5 - len(subnet.get("ipConfigurations") or [])) < nodes + 2:
        # The cluster runs Azure CNI Overlay: pods take no subnet address, nodes do.
        # Two more: the node an upgrade adds, and one private endpoint or entrance.
        problems.append(f"it has {free} free addresses; {nodes} nodes need {nodes + 2}")
    delegated = [d.get("serviceName", "") for d in subnet.get("delegations") or []]
    if delegated:
        problems.append(f"it is delegated to {', '.join(delegated)}, so it cannot hold nodes")
    if not (subnet.get("networkSecurityGroup") or {}).get("id"):
        problems.append("it has no network security group; the install writes its origin fence into one")
    endpoints = [e.get("service", "").lower() for e in subnet.get("serviceEndpoints") or []]
    if "microsoft.storage" not in endpoints:
        problems.append("it has no Microsoft.Storage service endpoint, which the storage firewall needs")
    if private_storage and (subnet.get("privateEndpointNetworkPolicies") or "").lower() == "enabled":
        problems.append(
            "its private endpoint network policies are enabled; disable them for the storage private endpoint"
        )
    return problems


def vnet_of(subnet_id: str) -> str:
    return subnet_id.split("/subnets/")[0]


def check_network(runner: Runner, sub_id: str, args: argparse.Namespace, report: Report) -> None:
    private = args.access == "private"
    if not private and args.network_mode != "existing":
        return
    private_storage = private or args.storage_connectivity == "private"
    subnet_nsg = check_subnet(runner, args, private_storage, report)
    if subnet_nsg:
        check_security_group(runner, subnet_nsg, report)
    gateway_nsg = None
    if private:
        gateway_nsg = check_gateway_subnet(runner, args, report)
        check_gateway_feature(runner, report)
    check_network_identity(runner, args, [s for s in (subnet_nsg, gateway_nsg) if s], report)


def check_subnet(
    runner: Runner, args: argparse.Namespace, private_storage: bool, report: Report
) -> str | None:
    rid, title = "azure.network.subnet", "The cluster subnet meets the install's rules"
    if not args.subnet:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                "No subnet was given.",
                "Give the cluster subnet's full Azure id with --subnet.",
            )
        )
        return None
    try:
        subnet = az(runner, ["network", "vnet", "subnet", "show", "--ids", args.subnet])
        vnet = az(runner, ["network", "vnet", "show", "--ids", vnet_of(args.subnet)])
    except CliError as error:
        report.add(
            unknown_from(
                error, rid, title, "Reading the subnet", "Check the subnet id and that you may read it."
            )
        )
        return None
    problems = subnet_problems(
        subnet or {}, (vnet or {}).get("location", ""), args.location, private_storage, args.nodes
    )
    if problems:
        report.add(
            Result(rid, title, FAIL, f"Subnet {name_of(args.subnet)}: " + "; ".join(problems) + ".",
                   "A network admin changes the subnet, or pick another subnet.")
        )  # fmt: skip
    else:
        report.add(Result(rid, title, PASS, f"Subnet {name_of(args.subnet)} meets every rule."))
    return ((subnet or {}).get("networkSecurityGroup") or {}).get("id")


# The origin fence the install writes into the subnet's security group
# (cli/cloud-installer/src/server/azure/estate-program.ts, connect:edge-origin).
FENCE_RULES = {"allow-frontdoor-origin": 200, "deny-internet-origin": 300}


def check_security_group(runner: Runner, nsg_id: str, report: Report) -> None:
    rid, title = "azure.network.security-group", "The subnet's security group has room for the origin fence"
    try:
        rules = (az(runner, ["network", "nsg", "show", "--ids", nsg_id]) or {}).get("securityRules") or []
    except CliError as error:
        # The installer's own check passes when it cannot read the group, then
        # fails at the cutover. Stop here instead.
        report.add(Result(rid, title, FAIL, f"Security group {name_of(nsg_id)} could not be read: {error}",
                          "Give the signed-in account read access to the security group, then run the check again."))  # fmt: skip
        return
    problems = [
        f"rule '{r['name']}' already holds priority {r['priority']}, which the install writes"
        for r in rules
        if r.get("direction") == "Inbound"
        and r.get("priority") in FENCE_RULES.values()
        and r.get("name") not in FENCE_RULES
    ]
    left = {
        ip
        for r in rules
        if r.get("name") in FENCE_RULES
        for ip in [r.get("destinationAddressPrefix"), *(r.get("destinationAddressPrefixes") or [])]
        if ip
    }
    for ip in sorted(left):
        # Reads this subscription only: an entrance in another subscription is not seen.
        try:
            users = az(runner, ["network", "public-ip", "list", "--query", f"[?ipAddress=='{ip}'].id"]) or []
        except CliError as error:
            problems.append(
                f"the Vibedata fence rules point at {ip}, and whether it is still in use could not be read: {error}"
            )
            continue
        if users:
            problems.append(
                f"the Vibedata fence rules point at {ip}, which {name_of(users[0])} still uses; "
                "an install here takes those rules and cuts that installation off"
            )
    if problems:
        report.add(Result(rid, title, FAIL, f"Security group {name_of(nsg_id)}: " + "; ".join(problems) + ".",
                          "Move the other rule to a free priority, or install into a subnet no live installation uses."))  # fmt: skip
    elif left:
        report.add(Result(rid, title, PASS, f"Security group {name_of(nsg_id)} holds fence rules from a deleted installation; the install takes them over."))  # fmt: skip
    else:
        report.add(
            Result(rid, title, PASS, f"Security group {name_of(nsg_id)} has priorities 200 and 300 free.")
        )


def check_gateway_subnet(runner: Runner, args: argparse.Namespace, report: Report) -> str | None:
    rid, title = "azure.network.gateway-subnet", "The Application Gateway subnet meets the install's rules"
    if not args.gateway_subnet:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                "A private install needs a gateway subnet.",
                "Give it with --gateway-subnet.",
            )
        )
        return None
    if args.gateway_subnet == args.subnet:
        report.add(
            Result(
                rid,
                title,
                FAIL,
                "The gateway subnet is the cluster subnet.",
                "Use a second subnet in the same network.",
            )
        )
        return None
    try:
        gateway = az(runner, ["network", "vnet", "subnet", "show", "--ids", args.gateway_subnet]) or {}
    except CliError as error:
        report.add(
            unknown_from(
                error,
                rid,
                title,
                "Reading the gateway subnet",
                "Check the subnet id and that you may read it.",
            )
        )
        return None
    delegated = [d.get("serviceName", "").lower() for d in gateway.get("delegations") or []]
    if GATEWAY_DELEGATION not in delegated:
        report.add(
            Result(rid, title, FAIL,
                   f"Subnet {name_of(args.gateway_subnet)} is not delegated to Microsoft.Network/applicationGateways.",
                   "A network admin adds that delegation to the subnet.",
                   [cmd("az", "network", "vnet", "subnet", "update", "--ids", args.gateway_subnet,
                        "--delegations", "Microsoft.Network/applicationGateways")])
        )  # fmt: skip
    else:
        report.add(
            Result(
                rid,
                title,
                PASS,
                f"Subnet {name_of(args.gateway_subnet)} is delegated to Application Gateway.",
            )
        )
    return (gateway.get("networkSecurityGroup") or {}).get("id")


def check_gateway_feature(runner: Runner, report: Report) -> None:
    rid, title = "azure.network.gateway-feature", "Subscription feature for a private Application Gateway"
    try:
        data = az(
            runner,
            ["feature", "show", "--namespace", "Microsoft.Network", "--name", NETWORK_ISOLATION_FEATURE],
        )
    except CliError as error:
        report.add(
            unknown_from(error, rid, title, "Reading the feature", "Ask a subscription Owner to read it.")
        )
        return
    state = ((data or {}).get("properties") or {}).get("state")
    if state == "Registered":
        report.add(Result(rid, title, PASS, f"Microsoft.Network/{NETWORK_ISOLATION_FEATURE} is Registered."))
        return
    report.add(
        Result(rid, title, FAIL,
               f"Microsoft.Network/{NETWORK_ISOLATION_FEATURE} is {state or 'not registered'}; a private Application Gateway needs it.",
               "A subscription Contributor or Owner registers it, waits until it shows Registered, then registers the provider again.",
               [cmd("az", "feature", "register", "--namespace", "Microsoft.Network", "--name", NETWORK_ISOLATION_FEATURE),
                cmd("az", "provider", "register", "--namespace", "Microsoft.Network")])
    )  # fmt: skip


def check_network_identity(runner: Runner, args: argparse.Namespace, nsgs: list[str], report: Report) -> None:
    rid, title = "azure.network.identity", "The network identity exists"
    if not args.network_identity:
        report.add(Result(rid, title, FAIL, "An install into your own subnet needs a network identity.",
                          "Give a user-assigned managed identity with --network-identity."))  # fmt: skip
        return
    try:
        identity = az(runner, ["identity", "show", "--ids", args.network_identity]) or {}
    except CliError as error:
        report.add(
            unknown_from(
                error,
                rid,
                title,
                "Reading the network identity",
                "Check the identity id and that you may read it.",
            )
        )
        return
    principal = identity.get("principalId", "")
    report.add(Result(rid, title, PASS, f"Identity {name_of(args.network_identity)} exists."))
    needs = (
        [(GIVES_ROLES, "Role Based Access Control Administrator", vnet_of(args.subnet))]
        if args.subnet
        else []
    )
    needs += [(GIVES_ROLES, "Role Based Access Control Administrator", nsg) for nsg in nsgs]
    needs.append((OPERATES_IDENTITY, "Managed Identity Operator", args.network_identity))
    check_roles(
        runner,
        "azure.network.identity-roles",
        "The network identity holds its roles",
        principal,
        needs,
        report,
    )


def check_roles(runner: Runner, rid: str, title: str, principal: str, needs: list, report: Report) -> None:
    missing, commands = [], []
    try:
        for accepted, role, scope in needs:
            if not accepted & held_roles(runner, scope, principal):
                missing.append(f"{role} on {name_of(scope)}")
                commands.append(grant_command(role, principal, scope))
    except CliError as error:
        report.add(
            unknown_from(
                error, rid, title, "Reading role assignments", "Ask an Owner of the scope to read them."
            )
        )
        return
    if missing:
        report.add(Result(rid, title, FAIL, "Missing: " + "; ".join(missing) + ".",
                          "An Owner, User Access Administrator or Role Based Access Control Administrator on each scope gives the role.",
                          commands))  # fmt: skip
    else:
        report.add(Result(rid, title, PASS, "Every role is held."))


# ---------------------------------------------------------------------------
# Own key: vault, key, key identity, application identity


def check_customer_key(runner: Runner, sub_id: str, args: argparse.Namespace, report: Report) -> None:
    if not args.customer_key_vault:
        return
    vault_id, key_name = args.customer_key_vault, args.customer_key_name or ""
    check_vault(runner, vault_id, args.location, report)
    rid, title = "azure.encryption.key", "The key is an RSA key in the vault"
    try:
        key = az_rest(runner, "get", f"{vault_id}/keys/{key_name}?api-version=2023-07-01") or {}
        kty = (key.get("properties") or {}).get("kty", "")
        if kty.upper().startswith("RSA"):
            report.add(Result(rid, title, PASS, f"Key {key_name} is {kty}."))
        else:
            report.add(
                Result(
                    rid,
                    title,
                    FAIL,
                    f"Key {key_name} is {kty or 'of no known type'}, not RSA.",
                    "Create an RSA key in the vault.",
                )
            )
    except CliError as error:
        report.add(
            unknown_from(
                error,
                rid,
                title,
                f"Reading key {key_name}",
                "Check the key name and that you may read the vault.",
            )
        )

    rid, title = "azure.encryption.app-identity", "The application identity is a second identity"
    if not args.key_identity or not args.app_identity:
        report.add(Result(rid, title, FAIL, "Your own key needs a key identity and an application identity.",
                          "Give them with --key-identity and --app-identity."))  # fmt: skip
        return
    if args.key_identity.lower() == args.app_identity.lower():
        report.add(Result(rid, title, FAIL, "The application identity is the key identity, so Vibedata's application could use your key.",
                          "Pick a second user-assigned identity for --app-identity."))  # fmt: skip
        return
    report.add(Result(rid, title, PASS, "The two identities differ."))
    try:
        key_principal = (az(runner, ["identity", "show", "--ids", args.key_identity]) or {}).get(
            "principalId", ""
        )
        app_principal = (az(runner, ["identity", "show", "--ids", args.app_identity]) or {}).get(
            "principalId", ""
        )
    except CliError as error:
        report.add(unknown_from(error, "azure.encryption.key-identity-role", "The identities hold their roles",
                                "Reading the identities", "Check the identity ids and that you may read them."))  # fmt: skip
        return
    check_roles(runner, "azure.encryption.key-identity-role", "The key identity may use the key", key_principal,
                [({CRYPTO_ENCRYPTION_USER}, "Key Vault Crypto Service Encryption User", vault_id)], report)  # fmt: skip
    check_roles(runner, "azure.encryption.app-identity-role", "The application identity may attach the key identity",
                app_principal, [(OPERATES_IDENTITY, "Managed Identity Operator", args.key_identity)], report)  # fmt: skip
    rid, title = "azure.encryption.app-identity-no-vault-role", "The application identity cannot use the key"
    try:
        if CRYPTO_ENCRYPTION_USER in held_roles(runner, vault_id, app_principal):
            report.add(Result(rid, title, WARN, "The application identity holds Key Vault Crypto Service Encryption User on the vault.",
                              "Remove that role. Only the key identity needs it."))  # fmt: skip
        else:
            report.add(Result(rid, title, PASS, "The application identity holds no key role on the vault."))
    except CliError as error:
        report.add(
            unknown_from(
                error, rid, title, "Reading role assignments", "Ask an Owner of the vault to read them."
            )
        )


def check_vault(runner: Runner, vault_id: str, region: str, report: Report) -> None:
    rid, title = "azure.encryption.vault", "The Key Vault can hold the install's key"
    try:
        vault = az_rest(runner, "get", f"{vault_id}?api-version=2023-07-01") or {}
    except CliError as error:
        report.add(
            unknown_from(
                error, rid, title, "Reading the vault", "Check the vault id and that you may read it."
            )
        )
        return
    props = vault.get("properties") or {}
    problems = []
    if (vault.get("location") or "").replace(" ", "").lower() != region.replace(" ", "").lower():
        problems.append(f"it is in {vault.get('location')}, and the install is in {region}")
    if props.get("enablePurgeProtection") is not True:
        problems.append("purge protection is off; Azure refuses a customer key from such a vault")
    acls = props.get("networkAcls") or {}
    if (acls.get("defaultAction") or "").lower() == "deny" and "azureservices" not in (
        acls.get("bypass") or ""
    ).lower():
        problems.append(
            "its firewall blocks trusted Microsoft services, so Vibedata's storage and disks cannot reach the key"
        )
    if problems:
        report.add(Result(rid, title, FAIL, f"Vault {name_of(vault_id)}: " + "; ".join(problems) + ".",
                          "A vault admin changes the vault, or pick another vault."))  # fmt: skip
    else:
        report.add(Result(rid, title, PASS, f"Vault {name_of(vault_id)} meets every rule."))


# ---------------------------------------------------------------------------
# Azure Policy: would a policy refuse a resource the install creates?


def load_probes() -> dict:
    return json.loads(PROBES_FILE.read_text())


def conditions(args: argparse.Namespace) -> set[str]:
    """cli/cloud-installer/src/server/azure/policy-probes.ts conditionsFor."""
    private = args.access == "private"
    found = {"always", "customerKey" if args.customer_key_vault else "noCustomerKey"}
    if not private and args.network_mode != "existing":
        found.add("buildsNetwork")
    if private or args.storage_connectivity == "private":
        found.add("privateStorage")
    if private:
        found.add("privateInstall")
    else:
        found.add("publicEntrance")
        if (args.studio_allowed_cidrs or "").strip():
            found.add("restrictsEdge")
    return found


def token_values(args: argparse.Namespace) -> dict[str, object]:
    private_storage = args.access == "private" or args.storage_connectivity == "private"
    return {
        "@@region@@": args.location,
        "@@tags@@": install_tags(args),
        "@@storagePublicNetworkAccess@@": "Disabled" if private_storage else "Enabled",
        "@@vmSize@@": args.vm_size,
        "@@nodeCount@@": args.nodes,
        "@@diskEncryptionType@@": "EncryptionAtRestWithCustomerKey"
        if args.customer_key_vault
        else "EncryptionAtRestWithPlatformKey",
    }


def filled(value: object, values: dict[str, object]) -> object:
    if isinstance(value, str) and value in values:
        return copy.deepcopy(values[value])
    if isinstance(value, dict):
        return {k: filled(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [filled(v, values) for v in value]
    return value


def policy_assignments(runner: Runner, sub_id: str) -> dict[str, dict]:
    """The assignments at the subscription and above, by lower-case id. Empty when unread:
    an unknown assignment then counts as enforced and excluding nothing, so a refusal stays."""
    try:
        data = az_rest(
            runner, "get",
            f"/subscriptions/{sub_id}/providers/Microsoft.Authorization/policyAssignments?api-version=2023-04-01&$filter=atScope()",
        )  # fmt: skip
    except CliError:
        return {}
    rows = (data or {}).get("value", []) if isinstance(data, dict) else []
    return {row.get("id", "").lower(): row.get("properties") or {} for row in rows if isinstance(row, dict)}


def check_policy_restrictions(
    runner: Runner, sub_id: str, args: argparse.Namespace, report: Report, probes: dict | None = None
) -> None:
    rid, title = "azure.policy.restrictions", "No Azure Policy refuses a resource the install creates"
    tags_rid, tags_title = "azure.policy.required-tags", "The install carries every tag a policy requires"
    probes = probes or load_probes()
    when = conditions(args)
    values = token_values(args)
    sent_tags = install_tags(args)
    assignments = policy_assignments(runner, sub_id)

    def enforced(assignment_id: str) -> bool:
        props = assignments.get(assignment_id.lower(), {})
        return (props.get("enforcementMode") or "Default").lower() != "donotenforce"

    def certain(assignment_id: str) -> bool:
        return not (assignments.get(assignment_id.lower(), {}).get("notScopes") or [])

    def named(assignment_id: str) -> str:
        return assignments.get(assignment_id.lower(), {}).get("displayName") or name_of(assignment_id)

    denied, maybe, unread, tags_denied, tags_maybe = [], [], [], set(), set()
    for probe in probes["probes"]:
        if probe["when"] not in when:
            continue
        content = filled(probe["content"], values)
        body = {
            "resourceDetails": {
                "apiVersion": probe["apiVersion"],
                "resourceContent": {"type": probe["type"], **content},
            },
            "pendingFields": [{"field": "tags"}],
        }
        try:
            answer = az_rest(
                runner, "post",
                f"/subscriptions/{sub_id}/providers/Microsoft.PolicyInsights/checkPolicyRestrictions?api-version=2024-10-01",
                body,
            ) or {}  # fmt: skip
        except CliError as error:
            unread.append(f"{probe['resource']} ({error})")
            continue
        if "contentEvaluationResult" not in answer:
            unread.append(f"{probe['resource']} (Azure answered without an evaluation)")
            continue
        for evaluation in answer["contentEvaluationResult"].get("policyEvaluations") or []:
            effect = ((evaluation.get("effectDetails") or {}).get("policyEffect") or "").lower()
            assignment_id = (evaluation.get("policyInfo") or {}).get("policyAssignmentId", "")
            if (
                evaluation.get("evaluationResult") != "NonCompliant"
                or effect != "deny"
                or not enforced(assignment_id)
            ):
                continue
            reason = (evaluation.get("evaluationDetails") or {}).get(
                "reason"
            ) or "a policy denies it as it would be created"
            line = f"{probe['resource']}: policy '{named(assignment_id)}' ({reason})"
            (denied if certain(assignment_id) else maybe).append(line)
        for entry in answer.get("fieldRestrictions") or []:
            tag_field = entry.get("field") or ""
            if not tag_field.startswith("tags."):
                continue
            tag = tag_field[5:]
            if sent_tags.get(tag):
                continue
            for restriction in entry.get("restrictions") or []:
                assignment_id = (restriction.get("policy") or {}).get("policyAssignmentId", "")
                if enforced(assignment_id):
                    (tags_denied if certain(assignment_id) else tags_maybe).add(tag)

    fix = ("Change the choice the policy refuses, or ask your Azure Policy admin for an exemption "
           "on the install's resource groups. Then run this check again.")  # fmt: skip
    if denied:
        extra = f" Not checked: {'; '.join(unread)}." if unread else ""
        report.add(Result(rid, title, FAIL, "Refused: " + "; ".join(denied) + "." + extra, fix))
    elif unread:
        report.add(Result(rid, title, UNKNOWN, "Could not check: " + "; ".join(unread) + ".",
                          "Ask for Reader on the subscription (Microsoft.PolicyInsights must be registered), then run this check again."))  # fmt: skip
    elif maybe:
        report.add(
            Result(
                rid,
                title,
                WARN,
                "Refused unless the install's group is excluded: " + "; ".join(maybe) + ".",
                fix,
            )
        )
    else:
        report.add(Result(rid, title, PASS, "Azure Policy refuses none of the install's resources."))
    tag_cmd = "Add each with --tag NAME=VALUE."
    if tags_denied:
        report.add(
            Result(
                tags_rid,
                tags_title,
                FAIL,
                "A policy requires the tags: " + ", ".join(sorted(tags_denied)) + ".",
                tag_cmd,
            )
        )
    elif tags_maybe:
        report.add(
            Result(
                tags_rid,
                tags_title,
                WARN,
                "A policy may require the tags: " + ", ".join(sorted(tags_maybe)) + ".",
                tag_cmd,
            )
        )
    elif not unread:
        report.add(Result(tags_rid, tags_title, PASS, "No policy requires a tag the install lacks."))


# ---------------------------------------------------------------------------
# The plan's terms


def check_terms_accepted(runner: Runner, sub_id: str, args: argparse.Namespace, report: Report) -> None:
    rid, title = "azure.terms.accepted", "The plan's Marketplace terms are accepted"
    plan = getattr(args, "plan_name", None) or DEFAULT_PLAN
    accept = cmd("az", "term", "accept", "--publisher", PUBLISHER, "--product", PRODUCT, "--plan", plan)
    try:
        data = az(runner, ["term", "show", "--publisher", PUBLISHER, "--product", PRODUCT, "--plan", plan])
    except CliError as error:
        report.add(
            unknown_from(
                error, rid, title, "Reading the terms", "Run the accept command; it is safe to repeat."
            )
        )
        return
    if (data or {}).get("accepted") is True:
        report.add(Result(rid, title, PASS, f"Terms for plan {plan} are accepted."))
    else:
        report.add(Result(rid, title, FAIL, f"Terms for plan {plan} are not accepted in this subscription.",
                          "The person who buys the plan accepts its terms once per subscription.", [accept]))  # fmt: skip
