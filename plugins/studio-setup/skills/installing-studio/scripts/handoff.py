"""The handoff: one shell script for the person who has the rights.

It checks that person's rights, then for each missing prerequisite checks whether it is done and makes it if
not, then installs. It needs only bash and az, because that person does not have this skill. The bootstrap key
is typed into the script when it runs; it never passes through here.
"""

from __future__ import annotations

import dataclasses
import json

from _common import cmd
from azure_options import (
    CRYPTO_ENCRYPTION_USER,
    IDENTITY_OPERATOR,
    NETWORK_ISOLATION_FEATURE,
    RBAC_ADMIN,
    name_of,
    vnet_of,
)
from form_contract import KEY_MESSAGE, InstallInputs, application_template
from prerequisites import (
    ADDRESS_SPACE,
    GATEWAY_PREFIX,
    LEFTOVER_NETWORK_RULES,
    PROVIDERS,
    SUBNET_PREFIX,
    parts,
    terms_args,
)

PARAMETERS_SCHEMA = "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#"
VAULT_URI, KEY_URL = "__KEY_VAULT_URI__", "__KEY_VERSION_URL__"
PLAN_VERSION_MARK = "__PLAN_VERSION__"
CRYPTO_OFFICER = (
    "14b46e9e-c2b7-41b4-b07b-48a6ebf60603"  # Key Vault Crypto Officer: an Owner has no key data actions
)
# Items the script does not make: the user's own rights (the admin installs instead), and the ones the
# install step itself covers.
NOT_IN_SCRIPT = frozenset({"rights", "certificate", "dns-record"})

HEADER = r"""#!/usr/bin/env bash
# Installs Vibedata from the Azure Marketplace, with every prerequisite it still needs.
#
# Run it signed in to az (`az login`) on subscription {sub}, as someone whose roles cover the steps below.
# It runs in this order:
#   1. Checks that your roles hold each right the steps below need, and names any you lack. It reads
#      role assignments only: Azure can still refuse a step for a deny assignment or an Azure Policy.
#   2. For each missing prerequisite, checks whether it is done, and makes it if not.
#   3. Installs Vibedata. It asks you for the bootstrap key with hidden typing.
# Each item is checked and made before the next one. If the script stops, the items before that point
# stay made: fix the problem and run it again. A part that is done is skipped.
{note}set -euo pipefail
export LC_ALL=C

confirm() {{ local answer; read -r -p "$1 [y/N] " answer; [[ $answer == [yY]* ]]; }}

az account show --only-show-errors >/dev/null || {{ echo "Sign in first: az login"; exit 1; }}
az account set --subscription {sub}
"""

KEY_FUNCTIONS = r"""
key_ok() {
  local k=$1 kinds=0
  [[ ${#k} -ge 16 && ${#k} -le 128 && $k != \[* && $k =~ ^[!-~]+$ ]] || return 1
  [[ $k =~ [a-z] ]] && kinds=$((kinds + 1))
  [[ $k =~ [A-Z] ]] && kinds=$((kinds + 1))
  [[ $k =~ [0-9] ]] && kinds=$((kinds + 1))
  [[ $k =~ [^A-Za-z0-9] ]] && kinds=$((kinds + 1))
  [[ $kinds -ge 3 ]]
}
"""


def az(*args: str) -> str:
    return cmd("az", *args)


def one_line(text: str) -> str:
    """Text from Azure or the plan goes into `#` comments: a newline in it would start a command line."""
    return " ".join(str(text).split())


def guarded(done: str, make: list[str], what: str) -> list[str]:
    """Runs `make` only when the `done` test fails."""
    return [f"if {done} >/dev/null 2>&1; then", f"  echo {cmd(f'Already done: {what}')}", "else",
            *(f"  {line}" for line in make), "fi"]  # fmt: skip


def equals(command: str, value: str) -> str:
    return f'[ "$({command} 2>/dev/null)" = {value} ]'


def ensure_group(sub: str, group: str, location: str) -> list[str]:
    return guarded(az("group", "show", "--subscription", sub, "--name", group),
                   [az("group", "create", "--subscription", sub, "--name", group, "--location", location)],
                   f"resource group {group}")  # fmt: skip


def ensure_identity(identity_id: str, location: str) -> list[str]:
    sub, group, name = parts(identity_id)
    return guarded(az("identity", "show", "--ids", identity_id),
                   [*ensure_group(sub, group, location),
                    az("identity", "create", "--subscription", sub, "--resource-group", group, "--name", name,
                       "--location", location)],
                   f"identity {name}")  # fmt: skip


def grant(identity_id: str, role_id: str, scope: str) -> list[str]:
    """A role for an identity on a scope. A scope that starts with `"$` is a shell variable set just before.

    The principal is read first, on its own line, so a failed read stops the script: an empty
    `--assignee` would list every holder of the role and look done."""
    read = az("identity", "show", "--ids", identity_id, "--query", "principalId", "--output", "tsv")
    where = scope if scope.startswith('"$') else cmd(scope)
    listed = (f'az role assignment list --assignee "$P" --role {role_id} --scope {where} '
              "--query 'length(@)' --output tsv")  # fmt: skip
    return [f"P=$({read})", f'[ -n "$P" ] || {{ echo {cmd("Could not read identity " + name_of(identity_id))}; exit 1; }}',
            *guarded(f'[ "$({listed})" -gt 0 ]',
                     [f'az role assignment create --role {role_id} --assignee-object-id "$P" '
                      f"--assignee-principal-type ServicePrincipal --scope {where}"],
                     f"role {role_id} for {name_of(identity_id)}")]  # fmt: skip


def subnet_security_group(subnet_id: str) -> str:
    """The subnet's security group, or empty: the subnet may not be made yet (the gateway subnet comes later)."""
    return "NSG=$(" + az("network", "vnet", "subnet", "show", "--ids", subnet_id, "--query",
                         "networkSecurityGroup.id", "--output", "tsv") + " 2>/dev/null) || NSG=''"  # fmt: skip


def make_vnet_subnet(i: InstallInputs) -> list[str]:
    sub, group, subnet = parts(i.subnet_id)
    vnet, nsg = name_of(vnet_of(i.subnet_id)), f"{subnet}-nsg"
    where = ("--subscription", sub, "--resource-group", group)
    make = [
        *ensure_group(sub, group, i.location),
        *guarded(az("network", "nsg", "show", *where, "--name", nsg),
                 [az("network", "nsg", "create", *where, "--name", nsg, "--location", i.location)],
                 f"security group {nsg}"),
        *guarded(az("network", "vnet", "show", "--ids", vnet_of(i.subnet_id)),
                 [az("network", "vnet", "create", *where, "--name", vnet, "--location", i.location,
                     "--address-prefixes", ADDRESS_SPACE)],
                 f"virtual network {vnet}"),
        az("network", "vnet", "subnet", "create", *where, "--vnet-name", vnet, "--name", subnet,
           "--address-prefixes", SUBNET_PREFIX, "--network-security-group", nsg,
           "--service-endpoints", "Microsoft.Storage", "--private-endpoint-network-policies", "Disabled"),
    ]  # fmt: skip
    # A subnet that is there is never changed.
    return guarded(az("network", "vnet", "subnet", "show", "--ids", i.subnet_id), make, f"subnet {subnet}")


def make_network_roles(i: InstallInputs) -> list[str]:
    lines = grant(i.network_identity_id, RBAC_ADMIN, vnet_of(i.subnet_id))
    for subnet_id in (i.subnet_id, i.gateway_subnet_id if i.private else ""):
        if subnet_id:
            lines += [subnet_security_group(subnet_id), 'if [ -n "$NSG" ]; then',
                      *(f"  {line}" for line in grant(i.network_identity_id, RBAC_ADMIN, '"$NSG"')), "fi"]  # fmt: skip
    return lines + grant(i.network_identity_id, IDENTITY_OPERATOR, i.network_identity_id)


def make_gateway_subnet(i: InstallInputs) -> list[str]:
    sub, group, name = parts(i.gateway_subnet_id)
    return guarded(az("network", "vnet", "subnet", "show", "--ids", i.gateway_subnet_id),
                   [az("network", "vnet", "subnet", "create", "--subscription", sub, "--resource-group", group,
                       "--vnet-name", name_of(vnet_of(i.gateway_subnet_id)), "--name", name,
                       "--address-prefixes", GATEWAY_PREFIX, "--delegations", "Microsoft.Network/applicationGateways")],
                   f"gateway subnet {name}")  # fmt: skip


def make_feature(i: InstallInputs) -> list[str]:
    state = az("feature", "show", "--namespace", "Microsoft.Network", "--name", NETWORK_ISOLATION_FEATURE,
               "--query", "properties.state", "--output", "tsv")  # fmt: skip
    return guarded(equals(state, "Registered"), [
        az("feature", "register", "--namespace", "Microsoft.Network", "--name", NETWORK_ISOLATION_FEATURE),
        "echo 'Waiting for the feature to register; it takes some minutes.'",
        f"for _ in $(seq 40); do {equals(state, 'Registered')} && break; sleep 30; done",
        equals(state, "Registered") + " || { echo 'The feature did not register in 20 minutes. Run this again later.'; exit 1; }",
        az("provider", "register", "--namespace", "Microsoft.Network", "--wait"),
    ], f"feature {NETWORK_ISOLATION_FEATURE}")  # fmt: skip


def make_vault(i: InstallInputs) -> list[str]:
    sub, group, name = parts(i.customer_key.get("keyVaultId", ""))
    return guarded(az("keyvault", "show", "--subscription", sub, "--name", name),
                   [*ensure_group(sub, group, i.location),
                    az("keyvault", "create", "--subscription", sub, "--resource-group", group, "--name", name,
                       "--location", i.location, "--enable-purge-protection", "true",
                       "--enable-rbac-authorization", "true")],
                   f"vault {name}")  # fmt: skip


def make_key(i: InstallInputs) -> list[str]:
    vault_id = i.customer_key.get("keyVaultId", "")
    vault, key = name_of(vault_id), i.customer_key.get("keyName", "")
    show = az("keyvault", "key", "show", "--vault-name", vault, "--name", key)
    create = az(
        "keyvault", "key", "create", "--vault-name", vault, "--name", key, "--kty", "RSA", "--size", "3072"
    )
    return guarded(show, [
        "# Making a key is a data action that the Owner role does not hold: give it to you on this vault first.",
        f'[ -z "$ME" ] || az role assignment create --role {CRYPTO_OFFICER} --assignee "$ME" --scope {cmd(vault_id)} --output none',
        "echo 'Waiting for the new role to apply; it takes a few minutes.'",
        f"for _ in $(seq 20); do {create} >/dev/null 2>&1 && break; sleep 15; done",
        f"{show} >/dev/null 2>&1 || {{ echo {cmd(f'Could not make key {key}. Give yourself Key Vault Crypto Officer on vault {vault}, then run this again.')}; exit 1; }}",
    ], f"key {key}")  # fmt: skip


def make_key_identity(i: InstallInputs) -> list[str]:
    identity = i.customer_key.get("identityId", "")
    return ensure_identity(identity, i.location) + grant(
        identity, CRYPTO_ENCRYPTION_USER, i.customer_key.get("keyVaultId", "")
    )


def make_app_identity(i: InstallInputs) -> list[str]:
    return ensure_identity(i.app_identity_id, i.location) + grant(
        i.app_identity_id, IDENTITY_OPERATOR, i.customer_key.get("identityId", "")
    )


def remove_leftover_rules(i: InstallInputs) -> list[str]:
    lines = []
    for subnet_id in (i.subnet_id, i.gateway_subnet_id):
        if subnet_id:
            lines += [subnet_security_group(subnet_id), f"for rule in {' '.join(LEFTOVER_NETWORK_RULES)}; do",
                      '  if [ -n "$NSG" ] && az network nsg rule show --ids "$NSG/securityRules/$rule" >/dev/null 2>&1; then',
                      '    az network nsg rule delete --ids "$NSG/securityRules/$rule"', "  fi", "done"]  # fmt: skip
    return lines


MAKERS = {
    "providers": lambda i: [
        line
        for n in PROVIDERS
        for line in guarded(
            equals(az("provider", "show", "--namespace", n, "--query", "registrationState", "--output", "tsv"), "Registered"),
            [az("provider", "register", "--namespace", n, "--wait")],
            f"provider {n}",
        )
    ],
    "terms": lambda i: guarded(
        equals(az("term", "show", *terms_args(i.plan_name), "--query", "accepted", "--output", "tsv"), "true"),
        [az("term", "accept", *terms_args(i.plan_name))],
        "Marketplace terms",
    ),
    "vnet-subnet": make_vnet_subnet,
    "network-identity": lambda i: ensure_identity(i.network_identity_id, i.location),
    "network-identity-roles": make_network_roles,
    "gateway-subnet": make_gateway_subnet,
    "gateway-feature": make_feature,
    "key-vault": make_vault,
    "rsa-key": make_key,
    "key-identity": make_key_identity,
    "app-identity": make_app_identity,
    "leftover-network-rules": remove_leftover_rules,
}  # fmt: skip


def manual(item: dict) -> list[str]:
    """An item the script cannot make: run the commands the check gave, and for anything they do not
    cover, say what it needs and ask that it is done."""
    findings = item.get("findings") or []
    runnable = [[c for c in f.get("commands") or [] if "<" not in c] for f in findings]
    lines = [c for commands in runnable for c in commands]
    if item.get("blocked") or not findings or not all(runnable):
        lines += [f"echo {cmd(one_line(item['blocked']))}"] if item.get("blocked") else []
        lines += [f"echo {cmd(one_line(line))}" for line in item.get("steps") or []]
        lines += [
            f"confirm {cmd('Is this done?')} || {{ echo 'Do it first, then run this script again.'; exit 1; }}"
        ]
    return lines


RIGHTS_FUNCTIONS = r"""
# Does ACTION match one of the comma-separated patterns? Both come in lower case; * matches any text.
matches() {
  local p; local -a ps
  IFS=, read -r -a ps <<< "$2"
  for p in ${ps[@]+"${ps[@]}"}; do
    [[ $1 == $p ]] && return 0
  done
  return 1
}

# lacks SCOPE ACTION...: prints each action your roles do not give you at SCOPE. A resource group that is not
# made yet is read at its subscription. A role's notActions take away only from that role. Exit 2: not readable.
lacks() {
  local scope=$1 rows a low allow deny hit url=https://management.azure.com; shift
  local tail='/providers/Microsoft.Authorization/permissions?api-version=2022-04-01'
  # One line per role, "actions|notActions": a tab would lose an empty first field, because bash read skips
  # leading whitespace separators.
  local query='value[].join(`|`, [join(`,`, actions || `[]`), join(`,`, notActions || `[]`)])'
  # Action names do not depend on case: everything is lower-cased once here.
  rows=$(az rest --method get --url "$url$scope$tail" --query "$query" --output tsv 2>/dev/null | tr '[:upper:]' '[:lower:]') ||
    rows=$(az rest --method get --url "$url${scope%%/resourceGroups/*}$tail" --query "$query" --output tsv 2>/dev/null | tr '[:upper:]' '[:lower:]') ||
    return 2
  for a in "$@"; do
    hit=''; low=$(printf %s "$a" | tr '[:upper:]' '[:lower:]')
    while IFS='|' read -r allow deny; do
      if matches "$low" "$allow" && ! matches "$low" "$deny"; then hit=1; break; fi
    done <<< "$rows"
    [ -n "$hit" ] || echo "$a"
  done
}
"""


def needed_rights(i: InstallInputs, items: list[dict]) -> dict[str, list[str]]:
    """Each scope the script writes to, with the Azure actions it needs there: the install, and each item it makes.

    A manual item is left out: someone else may do it. A data action is not asked for: the script gives itself
    the role that holds it (see make_key), so it needs the right to give roles there instead."""
    import prerequisites

    made = [item["item"] for item in items if item["item"] in MAKERS and not item.get("blocked")]
    need: dict[str, list[str]] = {}
    for item_id in ["rights", *made]:
        for sub, group, actions in prerequisites.rights_needed(item_id, i):
            scope = f"/subscriptions/{sub}" + (f"/resourceGroups/{group}" if group else "")
            known = need.setdefault(scope, [])
            wanted = [a if kind == "action" else prerequisites.ROLE_WRITE[0] for a, kind in actions]
            known += [a for a in wanted if a not in known]
    return need


def rights_check(i: InstallInputs, items: list[dict]) -> list[str]:
    lines = [
        "",
        "# --- 1. Your rights",
        "# A person is found by object id. A service principal has none here, so its app id is used.",
        "ME=$(az ad signed-in-user show --query id --output tsv 2>/dev/null || true)",
        "[ -n \"$ME\" ] || ME=$(az account show --query \"user.type=='servicePrincipal' && user.name || ''\" --output tsv 2>/dev/null || true)",
        "# Your effective permissions come from Azure for whoever is signed in, a managed identity too.",
        RIGHTS_FUNCTIONS.strip(),
        "LACKED=''; UNREAD=''",
    ]
    for scope, actions in needed_rights(i, items).items():
        lines += [f"if OUT=$(lacks {cmd(scope)} {' '.join(cmd(a) for a in actions)}); then LACKED=\"$LACKED$OUT\"$'\\n'; else UNREAD=1; fi"]
    lines += [
        'if [ -n "$UNREAD" ]; then',
        "  echo 'Could not read your rights, so they are not checked. Azure can still refuse a step.'",
        "elif [ -n \"$(printf %s \"$LACKED\" | tr -d '[:space:]')\" ]; then",
        "  echo 'Your roles do not give you these rights, so some steps can fail:'",
        "  printf '%s\\n' \"$LACKED\" | sort -u | sed '/^$/d; s/^/  - /'",
        "  confirm 'Go on anyway?' || exit 1",
        "else",
        "  echo 'Your roles give you every right these steps need. Azure can still refuse for a deny assignment or an Azure Policy.'",
        "fi",
    ]  # fmt: skip
    return lines


def install(i: InstallInputs, plan: dict, deployment: str, catalog_url: str = "") -> list[str]:
    key = dict(i.customer_key)
    if key:
        key.update(keyVaultUri=VAULT_URI, keyVersionUrl=KEY_URL)
    # A live catalog is read when the script runs, so the plan version cannot be older than what Azure offers.
    shown = dict(plan, version=PLAN_VERSION_MARK) if catalog_url else plan
    template = json.dumps(application_template(dataclasses.replace(i, customer_key=key), shown), indent=2)
    lines = [
        "",
        "# --- 3. Install Vibedata",
        "# The bootstrap key is the first sign-in password for Vibedata. Save it; the person who sent this needs it.",
        "# You type it here with hidden typing. It never goes into this file, the screen or your shell history.",
        "# key_ok checks the rule Azure uses for the key, so a bad key stops here and not in the middle of the install.",
        KEY_FUNCTIONS.strip(),
        "for _ in 1 2 3; do",
        "  read -r -s -p 'Bootstrap key: ' KEY; echo",
        "  read -r -s -p 'Type it again: ' AGAIN; echo",
        f'  if [ "$KEY" != "$AGAIN" ]; then echo "The two do not match."; elif ! key_ok "$KEY"; then echo {cmd(KEY_MESSAGE)}; else break; fi',
        "  KEY=''",
        "done",
        '[ -n "$KEY" ] || { echo "No usable key. Run this script again."; exit 1; }',
        "read -r -p 'Save the key in your password manager now. Press Enter when it is saved. ' _",
        "CERTIFICATE=''",
    ]  # fmt: skip
    if i.private:
        lines += [
            "# A private install needs the gateway's TLS certificate. Its contents go to Azure in the parameters file only.",
            f"read -r -p {cmd(f'Path of the gateway certificate for {i.domain} (.pfx, no password): ')} CERT_FILE",
            "CERTIFICATE=$(base64 < \"$CERT_FILE\" | tr -d '\\n')",
        ]
    lines += [
        "",
        "# The resource group that holds the Vibedata application. Azure makes a second, managed group for its resources.",
        *ensure_group(i.subscription, i.resource_group, i.location),
        "",
        "# A temporary folder for the template and the parameters. It is deleted when the script ends, also on an error.",
        "WORK=$(mktemp -d); trap 'rm -rf \"$WORK\"' EXIT",
        "",
        f"# The deployment template: it creates the Marketplace application, plan {plan['name']} version "
        + ("read live below" if catalog_url else str(plan.get("version") or "latest")) + ",",
        "# with the choices the person who sent this made.",
        "cat > \"$WORK/template.json\" <<'TEMPLATE'",
        template,
        "TEMPLATE",
    ]
    if catalog_url:
        lines += live_version_lines(plan, catalog_url)
    if key:
        vault, name = name_of(key["keyVaultId"]), key.get("keyName", "")
        lines += [
            "# Your own encryption key: put its vault address and current key version into the template.",
            "URI=$(" + az("keyvault", "show", "--ids", key["keyVaultId"], "--query", "properties.vaultUri", "--output", "tsv") + ")",
            "KID=$(" + az("keyvault", "key", "show", "--vault-name", vault, "--name", name, "--query", "key.kid", "--output", "tsv") + ")",
            f'sed -e "s|{VAULT_URI}|$URI|" -e "s|{KEY_URL}|$KID|" "$WORK/template.json" > "$WORK/t" && mv "$WORK/t" "$WORK/template.json"',
        ]  # fmt: skip
    where = cmd("--subscription", i.subscription, "--resource-group", i.resource_group)
    lines += [
        "",
        "# The parameters file holds the key. Only you can read it (umask 077), and it is deleted with the folder.",
        'KEY=${KEY//\\\\/\\\\\\\\}; KEY=${KEY//\\"/\\\\\\"}',
        f"(umask 077; printf '{{\"$schema\": \"{PARAMETERS_SCHEMA}\", \"contentVersion\": \"1.0.0.0\", "
        "\"parameters\": {\"bootstrapKey\": {\"value\": \"%s\"}, \"gatewayCertificate\": {\"value\": \"%s\"}}}' "
        '"$KEY" "$CERTIFICATE" > "$WORK/parameters.json")',
        "",
        "# Azure checks the template and your rights first. This creates and buys nothing.",
        "echo 'Azure is checking the template.'",
        f'az deployment group validate {where} --template-file "$WORK/template.json" --output none',
        "",
        "# An application with this name is never changed: a second install needs another name.",
        f"if {az('managedapp', 'show', '--subscription', i.subscription, '--resource-group', i.resource_group, '--name', i.app_name)} >/dev/null 2>&1; then",
        f"  echo {cmd(f'Application {i.app_name} already exists. Ask the person who sent this for a script with another name.')}; exit 1",
        "fi",
        "",
        "# This step buys the Marketplace plan: billing for Vibedata starts when the application is created.",
        "# It starts the install and returns. The install goes on in Azure.",
        f'az deployment group create {where} --name {cmd(deployment)} --template-file "$WORK/template.json" '
        '--parameters @"$WORK/parameters.json" --no-wait',
        f"echo {cmd(f'Submitted. The install takes about 30 minutes. Tell the person who sent this script that application {i.app_name} is installing.')}",
    ]  # fmt: skip
    if i.custom_domain:  # true for a private install too: see InstallInputs.custom_domain
        lines.append(
            f"echo {cmd(f'When it is running, its status shows the DNS records for {i.domain}. Add them within 30 minutes.')}"
        )
    return lines


def live_version_lines(plan: dict, catalog_url: str) -> list[str]:
    """Reads the plan version the public Marketplace serves now, as the Python side does (`live_version`).

    A catalog that cannot be read keeps the version found when this script was written, with a warning."""
    show = ("az rest --method get --skip-authorization-header --output tsv 2>/dev/null --url ")
    template = (f"{show}{cmd(catalog_url)} --query "
                + cmd(f"plans[?planId=='{plan['name']}'].artifacts[] | [?name=='DefaultTemplate'].uri | [0]"))  # fmt: skip
    version = f"{show}\"$TEMPLATE_URL\" --query " + cmd("resources[?plan.version!=null].plan.version | [0]")
    return [
        "# The plan version live on the Marketplace now. A newer one may be live than when this script was written.",
        f"TEMPLATE_URL=$({template}) || TEMPLATE_URL=''",
        f"PLAN_VERSION=''; [ -z \"$TEMPLATE_URL\" ] || PLAN_VERSION=$({version}) || PLAN_VERSION=''",
        f"if ! [[ $PLAN_VERSION =~ ^[0-9A-Za-z.+-]+$ ]]; then PLAN_VERSION={cmd(str(plan['version']))};",
        f"  echo {cmd('Could not read the live plan version, so the version found when this script was written is used: ' + str(plan['version']))}; fi",
        "echo \"Plan version: $PLAN_VERSION\"",
        f'sed -e "s|{PLAN_VERSION_MARK}|$PLAN_VERSION|" "$WORK/template.json" > "$WORK/t" && mv "$WORK/t" "$WORK/template.json"',
    ]  # fmt: skip


def script(
    i: InstallInputs, plan: dict, deployment: str, items: list[dict], catalog_url: str = ""
) -> tuple[str, list[str]]:
    """The script, and the items it covers: each one review did not find ready."""
    picked = [item for item in items if item["ready"] is not True and item["item"] not in NOT_IN_SCRIPT]
    lacked = [item for item in items if item.get("you_can") is False]
    note = "".join(
        f"#   - {one_line(item['item'])}, {one_line(item['who'])}: "
        f"{one_line(', '.join(item.get('missing_rights') or []) or 'unknown')}\n"
        for item in lacked
    )
    if note:
        note = "#\n# The person who sent this could not do it. They do not have these rights:\n" + note
    lines = [HEADER.format(sub=i.subscription, note=note).rstrip()]
    lines += rights_check(i, picked)
    lines += ["", "# --- 2. Prerequisites"]
    for item in picked:
        lines += [
            "",
            f"# {one_line(item['item'])}: {one_line(item['what'])}",
            f"# Who: {one_line(item['who'])}.",
        ]
        lines += [f"# Found: {one_line(f['detail'])}" for f in item.get("findings") or [] if f.get("detail")]
        lines += [f"echo {cmd('Checking ' + item['item'])}"]
        made = item["item"] in MAKERS and not item.get("blocked")
        lines += MAKERS[item["item"]](i) if made else manual(item)
    lines += install(i, plan, deployment, catalog_url)
    return "\n".join(lines) + "\n", [item["item"] for item in picked]
