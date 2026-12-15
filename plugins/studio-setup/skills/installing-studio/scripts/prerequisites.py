"""What an install needs before `create`, for the default and for every option, and how each is made.

One record per prerequisite. The skill checks each one with check_azure.py, and for a missing one
either runs `install_azure.py prepare --item <id>` after the user approves it, or gives the steps
to the person who has the rights. Source: docs/user-guide/install/azure.md.
"""

from __future__ import annotations

import ipaddress
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

CHECK_SCRIPTS = str(Path(__file__).resolve().parents[2] / "checking-cloud-account" / "scripts")
if CHECK_SCRIPTS not in sys.path:
    sys.path.insert(0, CHECK_SCRIPTS)

from _common import CliError, Runner, cmd, refused  # noqa: E402
from azure_options import (  # noqa: E402
    CRYPTO_ENCRYPTION_USER,
    DEFAULT_PLAN,
    IDENTITY_OPERATOR,
    NETWORK_ISOLATION_FEATURE,
    PRODUCT,
    PUBLISHER,
    RBAC_ADMIN,
    az,
    name_of,
    vnet_of,
)
from form_contract import InstallInputs  # noqa: E402

PROVIDERS = (
    "Microsoft.Compute", "Microsoft.ContainerService", "Microsoft.Network", "Microsoft.Storage",
    "Microsoft.KeyVault", "Microsoft.ManagedIdentity", "Microsoft.Cdn", "Microsoft.ContainerInstance",
)  # fmt: skip
# The rules an install writes into your own security groups (docs/user-guide/install/azure.md
# "Using a subnet you already have" and "After you delete the Marketplace application").
# Deleting the application leaves them, and the next install on those subnets fails on them.
LEFTOVER_NETWORK_RULES = (
    "allow-frontdoor-origin",
    "deny-internet-origin",
    "allow-gateway-to-entrance",
    "deny-network-to-entrance",
    "allow-studio-addresses",
    "deny-other-network",
)
# The size and pod checks: the user changes a choice, nothing is made.
INPUT_CHECKS = frozenset({"azure.vm-size.offered", "azure.size.pods-fit"})
# Checked by form_contract.validate or by `create`, not by check_azure.py.
CHECKED_ELSEWHERE = frozenset({"certificate", "dns-record", "leftover-network-rules"})
# Address ranges for a network the script makes. In a network the user has, the subnet must fit its space.
ADDRESS_SPACE = "10.20.0.0/16"
SUBNET_PREFIX = "10.20.0.0/24"
GATEWAY_PREFIX = "10.20.1.0/24"

ROLE_GIVERS = "an Owner, User Access Administrator or Role Based Access Control Administrator on the scope"


@dataclass(frozen=True)
class Prerequisite:
    id: str
    needed_by: tuple[str, ...]
    what: str
    who: str
    check_ids: tuple[str, ...]
    steps: Callable[[InstallInputs], list[str]]
    prepare: Callable[[Runner, InstallInputs], list[str]] | None = None


class Failed(Exception):
    """A prepare step that did not go through; the message says which, and `done` what it made first."""

    def __init__(self, message: str, done: list[str] | None = None):
        super().__init__(message)
        self.done = done or []


def parts(resource_id: str) -> tuple[str, str, str]:
    """(subscription, resource group, name) of an Azure resource id."""
    bits = resource_id.strip("/").split("/")
    return bits[1], bits[3], bits[-1]


def exists(runner: Runner, args: list[str]) -> dict | None:
    """The resource, or None only when Azure says it is not there: a failed read is not an absence."""
    try:
        return az(runner, args) or {}
    except CliError as error:
        if refused(error):
            raise Failed(f"may not read it: {error}") from error
        text = f"{error} {error.stderr}".lower()
        if "notfound" in text or "could not be found" in text:
            return None
        raise Failed(f"could not read it: {error}") from error


def write(runner: Runner, args: list[str], done: list[str], what: str) -> object:
    try:
        answer = az(runner, args, timeout=600)
    except CliError as error:
        raise Failed(f"{what}: {error}", done) from error
    done.append(what)
    return answer


def grant(role_id: str, principal: str, scope: str) -> list[str]:
    return ["role", "assignment", "create", "--role", role_id, "--assignee-object-id", principal,
            "--assignee-principal-type", "ServicePrincipal", "--scope", scope]  # fmt: skip


def principal_of(runner: Runner, identity_id: str) -> str:
    identity = exists(runner, ["identity", "show", "--ids", identity_id])
    if not identity:
        raise Failed(f"identity {name_of(identity_id)} does not exist; prepare it first")
    return identity.get("principalId", "")


def ensure_group(runner: Runner, sub: str, group: str, location: str, done: list[str]) -> None:
    if exists(runner, ["group", "show", "--subscription", sub, "--name", group]) is None:
        write(runner, ["group", "create", "--subscription", sub, "--name", group, "--location", location],
              done, f"created resource group {group}")  # fmt: skip


def ensure_identity(runner: Runner, identity_id: str, location: str, done: list[str]) -> str:
    if not identity_id:
        raise Failed("no identity id was given")
    found = exists(runner, ["identity", "show", "--ids", identity_id])
    if found:
        return found.get("principalId", "")
    sub, group, name = parts(identity_id)
    ensure_group(runner, sub, group, location, done)
    made = write(runner, ["identity", "create", "--subscription", sub, "--resource-group", group, "--name", name,
                          "--location", location], done, f"created identity {name}")  # fmt: skip
    return (made or {}).get("principalId", "")


def grant_all(runner: Runner, principal: str, needs: list[tuple[str, str]], done: list[str]) -> None:
    problems = []
    for role_id, scope in needs:
        try:
            write(
                runner, grant(role_id, principal, scope), done, f"granted role {role_id} on {name_of(scope)}"
            )
        except Failed as error:
            problems.append(str(error))
    if problems:
        raise Failed("; ".join(problems), done)


def grant_steps(principal: str, needs: list[tuple[str, str]]) -> list[str]:
    return [cmd("az", *grant(role_id, principal or "<principal id>", scope)) for role_id, scope in needs]


# ---------------------------------------------------------------------------
# What each option needs


def network_role_needs(runner: Runner | None, inputs: InstallInputs) -> list[tuple[str, str]]:
    needs = [(RBAC_ADMIN, vnet_of(inputs.subnet_id))] if inputs.subnet_id else []
    for subnet_id in (inputs.subnet_id, inputs.gateway_subnet_id if inputs.private else ""):
        if subnet_id and runner:
            subnet = exists(runner, ["network", "vnet", "subnet", "show", "--ids", subnet_id]) or {}
            nsg = (subnet.get("networkSecurityGroup") or {}).get("id")
            if nsg:
                needs.append((RBAC_ADMIN, nsg))
    needs.append((IDENTITY_OPERATOR, inputs.network_identity_id))
    return needs


def make_providers(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    for namespace in PROVIDERS:
        write(runner, ["provider", "register", "--subscription", inputs.subscription, "--namespace", namespace],
              done, f"registering {namespace}")  # fmt: skip
    return done


def make_terms(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    write(
        runner,
        ["term", "accept", "--subscription", inputs.subscription, *terms_args(inputs.plan_name)],
        done,
        "accepted the terms",
    )
    return done


def terms_args(plan: str = "") -> list[str]:
    return ["--publisher", PUBLISHER, "--product", PRODUCT, "--plan", plan or DEFAULT_PLAN]


def make_vnet_subnet(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    sub, group, subnet_name = parts(inputs.subnet_id)
    vnet_name = name_of(vnet_of(inputs.subnet_id))
    if exists(runner, ["network", "vnet", "subnet", "show", "--ids", inputs.subnet_id]) is not None:
        raise Failed(f"subnet {subnet_name} already exists; the script never changes a network you have")
    where = ["--subscription", sub, "--resource-group", group]
    nsg = f"{subnet_name}-nsg"
    if exists(runner, ["network", "nsg", "show", *where, "--name", nsg]) is not None:
        raise Failed(f"security group {nsg} already exists; the script never changes one you have")
    vnet = exists(runner, ["network", "vnet", "show", "--ids", vnet_of(inputs.subnet_id)])
    if vnet is not None:
        spaces = (vnet.get("addressSpace") or {}).get("addressPrefixes") or []
        if not fits(SUBNET_PREFIX, spaces):
            raise Failed(f"network {vnet_name} has {', '.join(spaces) or 'no address space'}, with no room for "
                         f"{SUBNET_PREFIX}; make the subnet in it yourself, then name it with --subnet")  # fmt: skip
    ensure_group(runner, sub, group, inputs.location, done)
    write(runner, ["network", "nsg", "create", *where, "--name", nsg, "--location", inputs.location],
          done, f"created security group {nsg}")  # fmt: skip
    if vnet is None:
        write(runner, ["network", "vnet", "create", *where, "--name", vnet_name, "--location", inputs.location,
                       "--address-prefixes", ADDRESS_SPACE], done, f"created virtual network {vnet_name}")  # fmt: skip
    write(runner, ["network", "vnet", "subnet", "create", *where, "--vnet-name", vnet_name, "--name", subnet_name,
                   "--address-prefixes", SUBNET_PREFIX, "--network-security-group", nsg,
                   "--service-endpoints", "Microsoft.Storage", "--private-endpoint-network-policies", "Disabled"],
          done, f"created subnet {subnet_name}")  # fmt: skip
    return done


def fits(prefix: str, spaces: list[str]) -> bool:
    net = ipaddress.ip_network(prefix)
    return any(
        net.version == space.version and net.subnet_of(space)  # type: ignore[arg-type]
        for space in (ipaddress.ip_network(s, strict=False) for s in spaces)
    )


def make_gateway_subnet(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    sub, group, name = parts(inputs.gateway_subnet_id)
    if exists(runner, ["network", "vnet", "subnet", "show", "--ids", inputs.gateway_subnet_id]) is not None:
        raise Failed(f"subnet {name} already exists; the script never changes a network you have")
    write(runner, ["network", "vnet", "subnet", "create", "--subscription", sub, "--resource-group", group,
                   "--vnet-name", name_of(vnet_of(inputs.gateway_subnet_id)), "--name", name,
                   "--address-prefixes", GATEWAY_PREFIX, "--delegations", "Microsoft.Network/applicationGateways"],
          done, f"created gateway subnet {name}")  # fmt: skip
    return done


def make_feature(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    write(runner, ["feature", "register", "--subscription", inputs.subscription, "--namespace", "Microsoft.Network",
                   "--name", NETWORK_ISOLATION_FEATURE], done, "registering the feature; it takes some minutes")  # fmt: skip
    write(runner, ["provider", "register", "--subscription", inputs.subscription, "--namespace", "Microsoft.Network"],
          done, "registering Microsoft.Network again")  # fmt: skip
    return done


def make_network_identity(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    ensure_identity(runner, inputs.network_identity_id, inputs.location, done)
    return done


def make_network_roles(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    grant_all(
        runner, principal_of(runner, inputs.network_identity_id), network_role_needs(runner, inputs), done
    )
    return done


def make_vault(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    vault_id = inputs.customer_key.get("keyVaultId", "")
    sub, group, name = parts(vault_id)
    if exists(runner, ["keyvault", "show", "--subscription", sub, "--name", name]) is not None:
        raise Failed(f"vault {name} already exists; the script only makes a new vault")
    ensure_group(runner, sub, group, inputs.location, done)
    write(runner, ["keyvault", "create", "--subscription", sub, "--resource-group", group, "--name", name,
                   "--location", inputs.location, "--enable-purge-protection", "true",
                   "--enable-rbac-authorization", "true"], done, f"created vault {name}")  # fmt: skip
    return done


def make_key(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    key = inputs.customer_key
    where = ["--vault-name", name_of(key.get("keyVaultId", "")), "--name", key.get("keyName", "")]
    if exists(runner, ["keyvault", "key", "show", *where]) is not None:
        raise Failed(
            f"key {key.get('keyName')} already exists; the script never adds a version to a key you have"
        )
    write(runner, ["keyvault", "key", "create", "--vault-name", name_of(key.get("keyVaultId", "")),
                   "--name", key.get("keyName", ""), "--kty", "RSA", "--size", "3072"],
          done, f"created RSA key {key.get('keyName')}")  # fmt: skip
    return done


def make_key_identity(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    key = inputs.customer_key
    principal = ensure_identity(runner, key.get("identityId", ""), inputs.location, done)
    grant_all(runner, principal, [(CRYPTO_ENCRYPTION_USER, key.get("keyVaultId", ""))], done)
    return done


def make_app_identity(runner: Runner, inputs: InstallInputs) -> list[str]:
    done: list[str] = []
    principal = ensure_identity(runner, inputs.app_identity_id, inputs.location, done)
    grant_all(runner, principal, [(IDENTITY_OPERATOR, inputs.customer_key.get("identityId", ""))], done)
    return done


def remove_leftover_rules(runner: Runner, inputs: InstallInputs) -> list[str]:
    """Removes only the install's own rules, from the security group of each subnet it used."""
    done: list[str] = []
    for subnet_id in (inputs.subnet_id, inputs.gateway_subnet_id):
        subnet = (
            exists(runner, ["network", "vnet", "subnet", "show", "--ids", subnet_id]) if subnet_id else None
        )
        nsg = ((subnet or {}).get("networkSecurityGroup") or {}).get("id")
        if not nsg:
            continue
        group = exists(runner, ["network", "nsg", "show", "--ids", nsg]) or {}
        sub, resource_group, name = parts(nsg)
        for rule in group.get("securityRules") or []:
            if rule.get("name") in LEFTOVER_NETWORK_RULES:
                write(runner, ["network", "nsg", "rule", "delete", "--subscription", sub, "--resource-group",
                               resource_group, "--nsg-name", name, "--name", rule["name"]],
                      done, f"removed rule {rule['name']} from {name}")  # fmt: skip
    return done


# ---------------------------------------------------------------------------
# The registry. A new option adds its rows here.


def _quota_steps(inputs: InstallInputs) -> list[str]:
    return [
        f"Request more vCPU quota for {inputs.capacity_profile} in {inputs.location}: Azure portal > Quotas > Compute.",
        "Request at least 5 Container Instances Standard Cores in the region: Azure portal > Quotas.",
        "Or pick another size or region, then run the check again.",
    ]


def _identity_steps(inputs: InstallInputs) -> list[str]:
    if not inputs.network_identity_id:
        return ["az identity create --subscription <subscription> --resource-group <resource group> --name <name> "
                f"--location {inputs.location}, then pass its id with --network-identity."]  # fmt: skip
    sub, group, name = parts(inputs.network_identity_id)
    return [cmd("az", "identity", "create", "--subscription", sub, "--resource-group", group, "--name", name,
                "--location", inputs.location)]  # fmt: skip


PREREQUISITES: tuple[Prerequisite, ...] = (
    Prerequisite("providers", ("default",), "The resource providers are registered.",
                 "a subscription Contributor or Owner", ("azure.providers.registered",),
                 lambda i: [cmd("az", "provider", "register", "--namespace", n) for n in PROVIDERS], make_providers),
    Prerequisite("terms", ("default",), "The plan's Marketplace terms are accepted.",
                 "the person who buys the plan", ("azure.terms.accepted",),
                 lambda i: [cmd("az", "term", "accept", *terms_args(i.plan_name))], make_terms),
    Prerequisite("rights", ("default",), "Your account may create the application and its resource groups.",
                 "a subscription Owner", ("azure.rights.subscription",),
                 lambda i: ["A subscription Owner gives you Contributor on the subscription."]),
    Prerequisite("purchase-policy", ("default",), "The billing account allows buying this Marketplace offer.",
                 "the billing admin", ("azure.policy.marketplace-purchase",),
                 lambda i: ["The billing admin allows Azure Marketplace purchases, or adds the offer to the private store."]),
    Prerequisite("quota", ("default",), "Enough vCPU and Container Instances quota in the region.",
                 "a person with Quota Request Operator or Contributor", ("azure.quota.regional-vcpus", "azure.quota.container-instances"),
                 _quota_steps),
    Prerequisite("azure-policy", ("default",), "No Azure Policy refuses a resource the install makes.",
                 "the Azure Policy owner", ("azure.policy.restrictions", "azure.policy.required-tags"),
                 lambda i: ["The policy owner adds an exemption for the install's resource groups, or you change "
                            "the choice the policy refuses. Required tags go in with --tag NAME=VALUE."]),
    Prerequisite("script-storage", ("default",), "Policy does not block the deployment script's storage account.",
                 "the Azure Policy owner", ("azure.policy.script-storage",),
                 lambda i: ["The policy owner exempts the install's resource group from the storage policy the check names."]),
    Prerequisite("vnet-subnet", ("own-network", "private"),
                 "A virtual network and subnet in the region: /24 or larger, a security group, a Microsoft.Storage "
                 "service endpoint, no delegation.",
                 "a Network Contributor on the resource group", ("azure.network.subnet",),
                 lambda i: ["A network admin creates the subnet or changes it to meet the rules the check names."],
                 make_vnet_subnet),
    Prerequisite("network-identity", ("own-network", "private"), "A user-assigned identity the install uses on your network.",
                 "a Managed Identity Contributor on the resource group", ("azure.network.identity",),
                 _identity_steps,
                 make_network_identity),
    Prerequisite("network-identity-roles", ("own-network", "private"),
                 "The network identity holds Role Based Access Control Administrator on the virtual network and its "
                 "security groups, and Managed Identity Operator on itself.",
                 ROLE_GIVERS, ("azure.network.identity-roles",),
                 lambda i: grant_steps("", network_role_needs(None, i)), make_network_roles),
    Prerequisite("gateway-subnet", ("private",), "A second subnet, delegated to Microsoft.Network/applicationGateways.",
                 "a Network Contributor on the virtual network", ("azure.network.gateway-subnet",),
                 lambda i: ["A network admin creates the subnet with that delegation."], make_gateway_subnet),
    Prerequisite("gateway-feature", ("private",), f"The subscription feature Microsoft.Network/{NETWORK_ISOLATION_FEATURE}.",
                 "a subscription Contributor or Owner", ("azure.network.gateway-feature",),
                 lambda i: [cmd("az", "feature", "register", "--namespace", "Microsoft.Network", "--name", NETWORK_ISOLATION_FEATURE)],
                 make_feature),
    Prerequisite("certificate", ("private",), "The gateway certificate (.pfx) for the domain and its root CA in PEM.",
                 "the certificate owner", (),
                 lambda i: [f"Get a certificate for {i.domain or 'the domain'} as a .pfx with its private key and no "
                            "password, and the root CA in PEM. Give the root CA with --ca-certificate-file. Only `create` reads the .pfx."]),
    Prerequisite("dns-record", ("own-domain", "private"), "You can add DNS records for the domain.",
                 "the DNS owner of the domain", (),
                 lambda i: [f"After the install starts, `status` shows the records for {i.domain or 'the domain'}. "
                            "Add them in its DNS zone within 30 minutes."]),
    Prerequisite("key-vault", ("own-key",), "A Key Vault in the region with purge protection on and trusted services allowed.",
                 "a Key Vault Contributor on the resource group", ("azure.encryption.vault",),
                 lambda i: ["Turn purge protection on under the vault's Properties (it cannot be turned off again), and "
                            "allow trusted Microsoft services under Networking. Or name a new vault for the script to make."],
                 make_vault),
    Prerequisite("rsa-key", ("own-key",), "An RSA key in the vault.", "a Key Vault Crypto Officer on the vault",
                 ("azure.encryption.key",),
                 lambda i: [cmd("az", "keyvault", "key", "create", "--vault-name", name_of(i.customer_key.get("keyVaultId", "")) or "<vault>",
                                "--name", i.customer_key.get("keyName") or "<key>", "--kty", "RSA", "--size", "3072")],
                 make_key),
    Prerequisite("key-identity", ("own-key",), "A key identity with Key Vault Crypto Service Encryption User on the vault.",
                 ROLE_GIVERS, ("azure.encryption.key-identity-role",),
                 lambda i: grant_steps("", [(CRYPTO_ENCRYPTION_USER, i.customer_key.get("keyVaultId", ""))]),
                 make_key_identity),
    Prerequisite("app-identity", ("own-key",),
                 "A second identity with Managed Identity Operator on the key identity, and no role on the vault.",
                 ROLE_GIVERS,
                 ("azure.encryption.app-identity", "azure.encryption.app-identity-role", "azure.encryption.app-identity-no-vault-role"),
                 lambda i: grant_steps("", [(IDENTITY_OPERATOR, i.customer_key.get("identityId", ""))]),
                 make_app_identity),
    Prerequisite("leftover-network-rules", (), "Remove the rules a deleted install left on your security groups.",
                 "a Network Contributor on the security group", (),
                 lambda i: [f"Remove the rules {', '.join(LEFTOVER_NETWORK_RULES)} from the security groups of the subnets the install used."],
                 remove_leftover_rules),
)  # fmt: skip

BY_ID = {item.id: item for item in PREREQUISITES}


def needed_for(inputs: InstallInputs) -> list[Prerequisite]:
    options = {"default"}
    if inputs.own_network:
        options.add("own-network")
    if inputs.private:
        options.add("private")
    if inputs.custom_domain:
        options.add("own-domain")
    if inputs.customer_key:
        options.add("own-key")
    return [item for item in PREREQUISITES if options & set(item.needed_by)]


def for_check(check_id: str) -> Prerequisite | None:
    return next((item for item in PREREQUISITES if check_id in item.check_ids), None)


def prepare(runner: Runner, inputs: InstallInputs, item_id: str) -> dict:
    item = BY_ID.get(item_id)
    if item is None:
        raise ValueError(f"no prerequisite {item_id}; known: {', '.join(BY_ID)}")
    result: dict = {
        "item": item.id,
        "what": item.what,
        "who": item.who,
        "done": [],
        "failed": [],
        "steps": [],
    }
    if item.prepare is None:
        result["steps"] = item.steps(inputs)
        return result
    try:
        result["done"] = item.prepare(runner, inputs)
    except Failed as error:
        result["done"] = error.done
        result["failed"] = [str(error)]
        result["steps"] = item.steps(inputs)
    return result
