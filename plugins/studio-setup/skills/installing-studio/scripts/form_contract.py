"""The install inputs, the Marketplace form's rules for them, and the application template.

The rules and the parameter mapping mirror `deploy/marketplace/azure/createUiDefinition.json`
(its `basics`, `steps` and `parameters.outputs`). A structural test holds the two together.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import dataclass, field

APPLICATIONS_API = "2021-07-01"
TEMPLATE_SCHEMA = "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#"

# Every key of the form's `parameters.outputs`. `application_template` produces each one.
FORM_OUTPUTS = (
    "location",
    "originMode",
    "domainMode",
    "domain",
    "capacityProfile",
    "nodeCount",
    "backendPods",
    "frontendPods",
    "lgtmVcpu",
    "lgtmMemoryGb",
    "postgresVcpu",
    "postgresMemoryGb",
    "obotMcpVcpu",
    "obotMcpMemoryGb",
    "jitAccessPolicy",
    "bootstrapKey",
    "studioAllowedCidrs",
    "tags",
    "subnetId",
    "networkIdentityId",
    "managedIdentity",
    "customerKey",
    "gatewaySubnetId",
    "gatewayCertificate",
    "caCertificate",
    "dnsAuthority",
    "storageConnectivity",
)

DEFAULTS: dict[str, object] = {
    "access": "public",
    "domain_mode": "providerManaged",
    "domain": "",
    "capacity_profile": "Standard_D4s_v6",
    "node_count": 3,
    "backend_pods": 2,
    "frontend_pods": 2,
    "lgtm_vcpu": "2",
    "lgtm_memory_gb": "4",
    "postgres_vcpu": "2",
    "postgres_memory_gb": "0.5",
    "obot_mcp_vcpu": "2",
    "obot_mcp_memory_gb": "1",
    "studio_allowed_cidrs": "",
    "network_mode": "new",
    "subnet_id": "",
    "network_identity_id": "",
    "gateway_subnet_id": "",
    "ca_certificate": "",
    "storage_connectivity": "restricted",
}


@dataclass
class InstallInputs:
    subscription: str
    location: str
    app_name: str
    resource_group: str = ""
    managed_group: str = ""
    access: str = "public"
    domain_mode: str = "providerManaged"
    domain: str = ""
    capacity_profile: str = "Standard_D4s_v6"
    node_count: int = 3
    backend_pods: int = 2
    frontend_pods: int = 2
    lgtm_vcpu: str = "2"
    lgtm_memory_gb: str = "4"
    postgres_vcpu: str = "2"
    postgres_memory_gb: str = "0.5"
    obot_mcp_vcpu: str = "2"
    obot_mcp_memory_gb: str = "1"
    studio_allowed_cidrs: str = ""
    tags: dict = field(default_factory=dict)
    network_mode: str = "new"
    subnet_id: str = ""
    network_identity_id: str = ""
    gateway_subnet_id: str = ""
    ca_certificate: str = ""
    storage_connectivity: str = "restricted"
    customer_key: dict = field(default_factory=dict)
    app_identity_id: str = ""
    # The Marketplace plan's full name; empty means the production plan.
    plan_name: str = ""

    @property
    def private(self) -> bool:
        return self.access == "private"

    @property
    def own_network(self) -> bool:
        return self.private or self.network_mode == "existing"

    @property
    def custom_domain(self) -> bool:
        return self.private or self.domain_mode == "custom"


# The form's rules, copied from createUiDefinition.json.
# deploy/marketplace/azure/createUiDefinition.json encryption.keyName
KEY_NAME_RULE = re.compile(r"^[0-9a-zA-Z-]{1,127}$")
KEY_RULE = re.compile(
    r"^(?!\[)(?=[\x21-\x7E]{16,128}$)"
    r"(?:(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])|(?=.*[a-z])(?=.*[A-Z])(?=.*[^A-Za-z0-9])"
    r"|(?=.*[a-z])(?=.*[0-9])(?=.*[^A-Za-z0-9])|(?=.*[A-Z])(?=.*[0-9])(?=.*[^A-Za-z0-9])).*$"
)
KEY_MESSAGE = (
    "Use 16 to 128 characters with no spaces, not starting with [, "
    "mixing at least three of: lower case, upper case, digits, symbols."
)
PODS_RULE = re.compile(r"^([2-9]|[1-9][0-9]{1,2})$")
VCPU_RULE = re.compile(r"^(?=.{1,4}$)(0\.5|([1-9]|1[0-5])(\.[05])?|16(\.0)?)$")
MEMORY_RULE = re.compile(r"^(?=.{1,4}$)(0\.5|([1-9]|[1-5][0-9]|6[0-3])(\.[05])?|64(\.0)?)$")
# Azure's managed application name: letters, digits and hyphens, 3 to 64 characters.
APP_NAME_RULE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,62}[A-Za-z0-9]$")
HOSTNAME_RULE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")


def key_problem(key: str) -> str | None:
    return None if KEY_RULE.match(key) else KEY_MESSAGE


CIDR_MESSAGE = "Use IPv4 or IPv6 CIDRs separated by commas, for example 203.0.113.0/24, 2001:db8::/32."


def _cidr_problem(text: str) -> str | None:
    """The form's rule: IPv4 or IPv6 ranges, each with a prefix length, comma-separated."""
    if not text.strip():
        return None
    for part in (p.strip() for p in text.split(",")):
        if "/" not in part:
            return CIDR_MESSAGE
        try:
            ipaddress.ip_network(part, strict=False)
        except ValueError:
            return CIDR_MESSAGE
    return None


def validate(inputs: InstallInputs) -> list[str]:
    """Every form rule the inputs break, one plain sentence each."""
    problems: list[str] = []
    if not APP_NAME_RULE.match(inputs.app_name or ""):
        problems.append("The application name must be 3 to 64 letters, digits or hyphens.")
    if not inputs.location:
        problems.append("Choose a region.")
    if not 3 <= int(inputs.node_count) <= 10:
        problems.append("The number of nodes must be 3 to 10.")
    for label, value in (("Backend pods", inputs.backend_pods), ("Frontend pods", inputs.frontend_pods)):
        if not PODS_RULE.match(str(value)):
            problems.append(f"{label} must be a whole number from 2 to 999.")
    for label, value, rule, top in (
        ("LGTM vCPU", inputs.lgtm_vcpu, VCPU_RULE, 16),
        ("LGTM memory (GB)", inputs.lgtm_memory_gb, MEMORY_RULE, 64),
        ("Postgres vCPU", inputs.postgres_vcpu, VCPU_RULE, 16),
        ("Postgres memory (GB)", inputs.postgres_memory_gb, MEMORY_RULE, 64),
        ("Obot MCP pod vCPU", inputs.obot_mcp_vcpu, VCPU_RULE, 16),
        ("Obot MCP pod memory (GB)", inputs.obot_mcp_memory_gb, MEMORY_RULE, 64),
    ):
        if not rule.match(str(value)):
            problems.append(f"{label} must be a number from 0.5 to {top}, in steps of 0.5.")
    if inputs.access not in ("public", "private"):
        problems.append("Access must be public or private.")
    if inputs.domain_mode not in ("providerManaged", "custom"):
        problems.append("The address must be the free Vibedata address or your own domain.")
    if inputs.network_mode not in ("new", "existing"):
        problems.append("The network must be new or an existing one.")
    if inputs.storage_connectivity not in ("restricted", "private"):
        problems.append("Storage access must be restricted or private.")
    if inputs.custom_domain and not HOSTNAME_RULE.match(inputs.domain or ""):
        problems.append("Give your own domain as a hostname, such as studio.example.com.")
    if inputs.own_network:
        if not inputs.subnet_id:
            problems.append("Choose the subnet for the cluster.")
        if not inputs.network_identity_id:
            problems.append("Choose the network identity.")
    if inputs.private:
        if not inputs.gateway_subnet_id:
            problems.append("Choose the Application Gateway subnet.")
        ca = inputs.ca_certificate or ""
        if not ca:
            problems.append("Give the root certificate (the CA that signed your certificate).")
        elif "-----BEGIN CERTIFICATE-----" not in ca or "PRIVATE KEY" in ca:
            problems.append(
                "Give the root certificate in PEM form, starting with -----BEGIN CERTIFICATE-----. "
                "Never give a private key."
            )
    if inputs.customer_key:
        key = inputs.customer_key
        if not key.get("keyVaultId"):
            problems.append("Choose the Key Vault for your own key.")
        if not key.get("keyName"):
            problems.append("Give the key name in the Key Vault.")
        elif not KEY_NAME_RULE.match(key["keyName"]):
            problems.append("Use the key's name: letters, digits and hyphens.")
        if not key.get("identityId"):
            problems.append("Choose the key identity.")
        if not inputs.app_identity_id:
            problems.append("Choose the application identity.")
        elif inputs.app_identity_id.lower() == (key.get("identityId") or "").lower():
            problems.append(
                "Pick a second identity. The application identity must not be the key identity, "
                "or Vibedata's application could use your key."
            )
    cidr = _cidr_problem(inputs.studio_allowed_cidrs or "")
    if cidr:
        problems.append(cidr)
    return problems


def derive_names(subscription: str, app_name: str) -> tuple[str, str]:
    """(resource group, managed resource group). Stable for one subscription and name,
    so a second run proposes the same groups."""
    digest = hashlib.sha256(f"{subscription.lower()}/{app_name.lower()}".encode()).hexdigest()[:6]
    return f"rg-{app_name}", f"mrg-{app_name}-{digest}"


def _identity(inputs: InstallInputs) -> dict:
    """The form's `managedIdentity` output."""
    ids: list[str] = []
    if inputs.customer_key and inputs.app_identity_id:
        ids.append(inputs.app_identity_id)
    if inputs.own_network and inputs.network_identity_id:
        if inputs.network_identity_id.lower() not in (i.lower() for i in ids):
            ids.append(inputs.network_identity_id)
    if not ids:
        return {"type": "None"}
    return {"type": "UserAssigned", "userAssignedIdentities": {i: {} for i in ids}}


def application_parameters(inputs: InstallInputs) -> dict[str, object]:
    """The form's outputs that become the application's parameters."""
    custom = inputs.custom_domain
    return {
        "location": inputs.location,
        "originMode": "private" if inputs.private else "public",
        "domainMode": "custom" if custom else "providerManaged",
        "domain": inputs.domain if custom else "",
        "capacityProfile": inputs.capacity_profile,
        "nodeCount": int(inputs.node_count),
        "backendPods": int(inputs.backend_pods),
        "frontendPods": int(inputs.frontend_pods),
        "lgtmVcpu": str(inputs.lgtm_vcpu),
        "lgtmMemoryGb": str(inputs.lgtm_memory_gb),
        "postgresVcpu": str(inputs.postgres_vcpu),
        "postgresMemoryGb": str(inputs.postgres_memory_gb),
        "obotMcpVcpu": str(inputs.obot_mcp_vcpu),
        "obotMcpMemoryGb": str(inputs.obot_mcp_memory_gb),
        "bootstrapKey": "[parameters('bootstrapKey')]",
        "studioAllowedCidrs": inputs.studio_allowed_cidrs or "",
        "tags": dict(inputs.tags),
        "subnetId": inputs.subnet_id if inputs.own_network else "",
        "networkIdentityId": inputs.network_identity_id if inputs.own_network else "",
        "customerKey": dict(inputs.customer_key),
        "gatewaySubnetId": inputs.gateway_subnet_id if inputs.private else "",
        "gatewayCertificate": "[parameters('gatewayCertificate')]",
        "caCertificate": inputs.ca_certificate if inputs.private else "",
        # The form: private → providerDns; own domain → external; else providerDns.
        "dnsAuthority": "providerDns" if inputs.private else ("external" if custom else "providerDns"),
        "storageConnectivity": "private" if inputs.private else inputs.storage_connectivity,
    }


def application_template(inputs: InstallInputs, plan: dict) -> dict:
    """An ARM template with one Marketplace managed application, as the runbook's
    tested CLI recipe builds it. The secrets arrive as secure template parameters."""
    resource_group, managed_group = (
        (inputs.resource_group, inputs.managed_group)
        if inputs.resource_group and inputs.managed_group
        else derive_names(inputs.subscription, inputs.app_name)
    )
    del resource_group  # the deployment runs in it; the template does not name it
    resource: dict[str, object] = {
        "type": "Microsoft.Solutions/applications",
        "apiVersion": APPLICATIONS_API,
        "name": inputs.app_name,
        "location": inputs.location,
        "kind": "MarketPlace",
        "plan": {
            "name": plan["name"],
            "product": plan["product"],
            "publisher": plan["publisher"],
            "version": plan["version"],
        },
        "identity": _identity(inputs),
        "properties": {
            "managedResourceGroupId": f"/subscriptions/{inputs.subscription}/resourceGroups/{managed_group}",
            "jitAccessPolicy": {"jitAccessEnabled": False},
            "parameters": {name: {"value": value} for name, value in application_parameters(inputs).items()},
        },
    }
    if inputs.tags:
        resource["tags"] = dict(inputs.tags)
    return {
        "$schema": TEMPLATE_SCHEMA,
        "contentVersion": "1.0.0.0",
        "parameters": {
            "bootstrapKey": {"type": "securestring", "defaultValue": ""},
            "gatewayCertificate": {"type": "securestring", "defaultValue": ""},
        },
        "resources": [resource],
        "outputs": {
            "applicationId": {
                "type": "string",
                "value": f"[resourceId('Microsoft.Solutions/applications', '{inputs.app_name}')]",
            }
        },
    }
