#!/usr/bin/env python3
"""Install Vibedata from the Azure Marketplace, watch the install, and pack its logs.

Every cloud read and write the install needs is a subcommand here, so the agent never
composes a cloud command. `create` asks for the bootstrap key in the system's password box
(or with hidden typing in a terminal), so the key never reaches the agent.
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import getpass
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK_SCRIPTS = HERE.parents[1] / "checking-cloud-account" / "scripts"
for folder in (str(HERE), str(CHECK_SCRIPTS)):
    if folder not in sys.path:
        sys.path.insert(0, folder)

from _common import (  # noqa: E402
    DEFAULT_HTTP_TIMEOUT,
    FAIL,
    PASS,
    CliError,
    Http,
    Runner,
    cli_json,
    cmd,
    positive_int,
    redact,
    subprocess_runner,
    urllib_http,
)
from azure_options import ARM, az_rest  # noqa: E402
from form_contract import (  # noqa: E402
    DEFAULTS,
    InstallInputs,
    application_parameters,
    application_template,
    derive_names,
    key_problem,
    validate,
)
from prerequisites import LEFTOVER_NETWORK_RULES  # noqa: E402

SUBCOMMANDS = (
    "find",
    "options",
    "prepare",
    "review",
    "handoff",
    "create",
    "status",
    "watch",
    "collect",
    "cleanup",
)
PUBLISHER = "vibedata-by-acceleratedata"
PRODUCT = "vd-sol-01"
PLANS = {"production": "production-vibedata-studio-aks", "staging": "staging-vibedata-studio-aks"}
CATALOG_URL = f"https://catalogapi.azure.com/offers/{PUBLISHER}.{PRODUCT}?api-version=2018-08-01-beta"


def _get_json(url: str, http: Http) -> dict:
    response = http("GET", url, timeout=DEFAULT_HTTP_TIMEOUT)
    if response.status != 200:
        raise OSError(f"The Azure Marketplace catalog answered HTTP {response.status} for {url}")
    body = response.body
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    if not isinstance(body, dict):
        raise ValueError(f"The Azure Marketplace catalog did not answer with a JSON object for {url}")
    return body


def live_version(plan_name: str, http: Http) -> str:
    """The plan version the public Marketplace serves, read from the plan's own deployment template."""
    offer = _get_json(CATALOG_URL, http)
    plan = next((p for p in offer.get("plans", []) if p.get("planId") == plan_name), None)
    template = next(
        (a.get("uri") for a in (plan or {}).get("artifacts", []) if a.get("name") == "DefaultTemplate"), None
    )
    if not template:
        raise ValueError(f"The Azure Marketplace catalog does not list plan {plan_name}.")
    for resource in _get_json(template, http).get("resources", []):
        version = (resource.get("plan") or {}).get("version")
        if version:
            return version
    raise ValueError(f"The Azure Marketplace catalog names no version for plan {plan_name}.")


def load_plan(name: str, version: str | None, http: Http) -> dict:
    """The Marketplace plan to install from: publisher, product, plan name and version.

    Production takes the version live on the Marketplace, so it can never name one that is
    not published. Staging is a private plan for our own tests: the public catalog does not
    list it, so its version comes from Partner Center through --plan-version.
    """
    if name not in PLANS:
        raise ValueError(f"Unknown plan {name!r}.")
    if not version:
        if name != "production":
            raise ValueError(f"--plan {name} needs --plan-version: the version Partner Center shows for it.")
        version = live_version(PLANS[name], http)
    return {"publisher": PUBLISHER, "product": PRODUCT, "name": PLANS[name], "version": version}


def _add_install_flags(parser: argparse.ArgumentParser) -> None:
    """One flag per form choice. The defaults are the recommended install."""
    parser.add_argument("--location", required=True, help="Azure region, for example eastus")
    parser.add_argument("--app-name", required=True, help="the managed application's name")
    parser.add_argument("--resource-group", default="", help="default: rg-<app-name>")
    parser.add_argument("--managed-group", default="", help="default: mrg-<app-name>-<6 hex>")
    # Hidden: the staging plan is private, for our own tests, never offered to a customer.
    parser.add_argument("--plan", default="production", choices=tuple(PLANS), help=argparse.SUPPRESS)
    parser.add_argument("--plan-version", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--access", default=DEFAULTS["access"], choices=("public", "private"))
    parser.add_argument(
        "--domain-mode", default=DEFAULTS["domain_mode"], choices=("providerManaged", "custom")
    )
    parser.add_argument("--domain", default="")
    parser.add_argument("--vm-size", dest="capacity_profile", default=DEFAULTS["capacity_profile"])
    parser.add_argument("--nodes", dest="node_count", type=int, default=DEFAULTS["node_count"])
    parser.add_argument("--backend-pods", type=int, default=DEFAULTS["backend_pods"])
    parser.add_argument("--frontend-pods", type=int, default=DEFAULTS["frontend_pods"])
    for flag, key in (
        ("--lgtm-vcpu", "lgtm_vcpu"),
        ("--lgtm-memory-gb", "lgtm_memory_gb"),
        ("--postgres-vcpu", "postgres_vcpu"),
        ("--postgres-memory-gb", "postgres_memory_gb"),
        ("--obot-mcp-vcpu", "obot_mcp_vcpu"),
        ("--obot-mcp-memory-gb", "obot_mcp_memory_gb"),
    ):
        parser.add_argument(flag, dest=key, default=DEFAULTS[key])
    parser.add_argument("--studio-allowed-cidrs", default="")
    parser.add_argument("--tag", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--network-mode", default=DEFAULTS["network_mode"], choices=("new", "existing"))
    parser.add_argument("--subnet", dest="subnet_id", default="")
    parser.add_argument("--network-identity", dest="network_identity_id", default="")
    parser.add_argument("--gateway-subnet", dest="gateway_subnet_id", default="")
    parser.add_argument("--ca-certificate-file", default="", help="private install: the root CA, PEM")
    parser.add_argument(
        "--gateway-certificate-file", default="", help="private install: the .pfx, read only by create"
    )
    parser.add_argument(
        "--storage-connectivity", default=DEFAULTS["storage_connectivity"], choices=("restricted", "private")
    )
    parser.add_argument("--customer-key-vault", default="")
    parser.add_argument("--customer-key-name", default="")
    parser.add_argument("--key-identity", default="")
    parser.add_argument("--app-identity", dest="app_identity_id", default="")


def inputs_from(args: argparse.Namespace) -> InstallInputs:
    tags = {}
    for pair in args.tag:
        name, _, value = pair.partition("=")
        tags[name.strip()] = value.strip()
    customer_key = {}
    if args.customer_key_vault or args.customer_key_name or args.key_identity:
        customer_key = {
            "keyVaultId": args.customer_key_vault,
            "keyName": args.customer_key_name,
            "identityId": args.key_identity,
        }
    ca = ""
    if args.ca_certificate_file:
        # A public certificate, not a secret: review shows and checks it.
        ca = Path(args.ca_certificate_file).expanduser().read_text().strip()
    resource_group, managed_group = derive_names(args.subscription, args.app_name)
    return InstallInputs(
        subscription=args.subscription,
        location=args.location,
        app_name=args.app_name,
        resource_group=args.resource_group or resource_group,
        managed_group=args.managed_group or managed_group,
        access=args.access,
        domain_mode=args.domain_mode,
        domain=args.domain,
        capacity_profile=args.capacity_profile,
        node_count=args.node_count,
        backend_pods=args.backend_pods,
        frontend_pods=args.frontend_pods,
        lgtm_vcpu=args.lgtm_vcpu,
        lgtm_memory_gb=args.lgtm_memory_gb,
        postgres_vcpu=args.postgres_vcpu,
        postgres_memory_gb=args.postgres_memory_gb,
        obot_mcp_vcpu=args.obot_mcp_vcpu,
        obot_mcp_memory_gb=args.obot_mcp_memory_gb,
        studio_allowed_cidrs=args.studio_allowed_cidrs,
        tags=tags,
        network_mode=args.network_mode,
        subnet_id=args.subnet_id,
        network_identity_id=args.network_identity_id,
        gateway_subnet_id=args.gateway_subnet_id,
        ca_certificate=ca,
        storage_connectivity=args.storage_connectivity,
        customer_key=customer_key,
        app_identity_id=args.app_identity_id,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in SUBCOMMANDS:
        command = sub.add_parser(name)
        command.add_argument("--subscription", required=True)
        command.add_argument("--json", action="store_true", help="print JSON")
        if name in ("review", "create", "prepare", "handoff"):
            _add_install_flags(command)
        if name == "prepare":
            command.add_argument("--item", required=True)
        if name == "handoff":
            command.add_argument("--out-dir", default="", help="where the script goes; default: Downloads")
        if name == "options":
            command.add_argument("--location", required=True, help="Azure region, for example eastus")
            # A region offers about a thousand sizes: one vCPU count at a time keeps the list readable.
            command.add_argument(
                "--vcpus", type=positive_int(1024), default=4, help="list sizes with this many vCPU"
            )
        if name in ("status", "watch", "collect", "cleanup"):
            command.add_argument("--application", required=True, help="the application's name or Azure id")
            command.add_argument("--resource-group", default="", help="needed with a bare name")
        if name in ("watch", "collect", "cleanup"):
            command.add_argument("--out-dir", default=".", help="where the log zip goes")
        if name == "cleanup":
            command.add_argument(
                "--yes", action="store_true", help="delete; without it, only show what would stay"
            )
        if name == "status":
            command.add_argument("--log-lines", type=positive_int(500), default=40)
        if name == "watch":
            command.add_argument("--interval", type=positive_int(600), default=WATCH_SECONDS, help="seconds")
            command.add_argument("--max-minutes", type=positive_int(600), default=WATCH_MINUTES)
    return parser


PUBLISHER = "vibedata-by-acceleratedata"
APPLICATION_SEGMENT = "/providers/microsoft.solutions/applications/"


def group_name_of(group_id: str) -> str:
    parts = group_id.split("/")
    lowered = [p.lower() for p in parts]
    return parts[lowered.index("resourcegroups") + 1] if "resourcegroups" in lowered else ""


def app_properties(application: object) -> dict:
    """An application's properties. `az managedapp show` and `list` print them at the top level;
    `az rest` nests them under `properties`."""
    if not isinstance(application, dict):
        return {}
    return application.get("properties") or application


def parameter_value(application: dict, name: str) -> object:
    return (app_properties(application).get("parameters") or {}).get(name, {}).get("value")


def is_vibedata(application: dict) -> bool:
    return ((application.get("plan") or {}).get("publisher") or "").lower() == PUBLISHER


def install_summary(application: dict) -> dict:
    properties = app_properties(application)
    outputs = properties.get("outputs") or {}
    return {
        "name": application.get("name"),
        "id": application.get("id"),
        "resource_group": application.get("resourceGroup") or group_name_of(application.get("id", "")),
        "managed_group": group_name_of(properties.get("managedResourceGroupId", "")),
        "plan": (application.get("plan") or {}).get("name"),
        "state": properties.get("provisioningState"),
        "created": (application.get("systemData") or {}).get("createdAt"),
        "studio_address": (outputs.get("studioAddress") or {}).get("value"),
        "access": parameter_value(application, "originMode") or "public",
    }


# cli/cloud-installer/src/server/azure/naming.ts: the installer tags each resource it makes with it.
INSTALLATION_TAG = "vibedata-installation-id"


def find(runner: Runner, subscription: str) -> dict:
    """Vibedata installs in the subscription, and what a deleted install left behind.

    Each read stands alone: a refused one is named in `reads_failed`, and the rest still shows.
    """
    reads_failed: list[str] = []

    def read(name: str, args: list[str]) -> list:
        try:
            return cli_json(runner, ["az", *args, "--subscription", subscription, "-o", "json"]) or []
        except CliError as error:
            reads_failed.append(f"{name}: {redact(str(error))}")
            return []

    apps = read("installs", ["managedapp", "list"])
    if reads_failed:
        # Without the list, a live install's group and subnet rules would read as a deleted install's.
        reads_failed.append("leftovers: not checked, because the installs could not be read")
        return {"installs": [], "leftovers": [], "reads_failed": reads_failed}
    ours = [a for a in apps if is_vibedata(a)]
    live_ids = {(a.get("id") or "").lower() for a in apps}
    live_groups = {str(app_properties(a).get("managedResourceGroupId") or "").lower() for a in ours} - {""}
    live_subnets = {
        str(parameter_value(a, name)).lower()
        for a in ours
        for name in ("subnetId", "gatewaySubnetId")
        if parameter_value(a, name)
    }
    leftovers: list[dict] = []
    for group in read("resource groups", ["group", "list"]):
        managed_by = (group.get("managedBy") or "").lower()
        if APPLICATION_SEGMENT not in managed_by or managed_by in live_ids:
            continue
        # The deleted application no longer names its publisher. The installer's tag on what it left does,
        # and so does the runner of a run that stopped before the installer tagged anything.
        failed_before = len(reads_failed)
        resources = read(
            f"resources in {group.get('name')}", ["resource", "list", "--resource-group", group.get("name")]
        )
        if len(reads_failed) > failed_before:
            owner = "unknown"
        elif any(
            INSTALLATION_TAG in (r.get("tags") or {}) or (r.get("name") or "").startswith(RUNNER_PREFIX)
            for r in resources
        ):
            owner = "vibedata"
        else:
            continue
        leftovers.append(
            {
                "kind": "managed-group",
                "where": group.get("name"),
                "owner": owner,
                "detail": "Its application no longer exists. A locked Protected Store can keep such a group "
                "until its lock ends."
                + (
                    " Its resources could not be read, so it may belong to another vendor."
                    if owner == "unknown"
                    else ""
                ),
            }
        )
    nsgs = read("network security groups", ["network", "nsg", "list"])
    for group in nsgs:
        found = [
            r.get("name") for r in group.get("securityRules") or [] if r.get("name") in LEFTOVER_NETWORK_RULES
        ]
        subnets = {(s.get("id") or "").lower() for s in group.get("subnets") or []}
        # A new-network install keeps its security group in its own managed group, and names no subnet.
        own = any((group.get("id") or "").lower().startswith(g + "/") for g in live_groups)
        if found and not own and not subnets & live_subnets:
            leftovers.append(
                {
                    "kind": "network-rules",
                    "where": group.get("name"),
                    "id": group.get("id"),
                    "rules": found,
                    "detail": f"Rules left by a deleted install: {', '.join(found)}. "
                    "A new install on these subnets fails until they are removed.",
                }
            )
    return {
        "installs": [install_summary(a) for a in ours],
        "leftovers": leftovers,
        "reads_failed": reads_failed,
    }


def _run_find(args, runner, http, prompt) -> int:
    result = find(runner, args.subscription)
    print_result(result, args.json)
    # Without the installs, often because the user is not signed in, nothing is known: not an empty subscription.
    return 2 if result["reads_failed"] and result["reads_failed"][0].startswith("installs:") else 0


OPTION_READS = ("vm sizes", "networks", "identities", "key vaults")


def options(runner: Runner, subscription: str, location: str, vcpus: int = 4) -> dict:
    """What the Marketplace form's drop-downs offer: node sizes, networks and their subnets, identities and
    vaults. Only reads. A refused read is named in `reads_failed`, and the rest still shows."""
    import check_azure

    region = check_azure.location_key(location)
    reads_failed: list[str] = []

    def read(name: str, fetch: Callable[[], object]) -> list:
        try:
            found = fetch()
        except CliError as error:
            reads_failed.append(f"{name}: {redact(str(error))}")
            return []
        return found if isinstance(found, list) else []

    def az_list(args: list[str]) -> Callable[[], object]:
        return lambda: cli_json(runner, ["az", *args, "--subscription", subscription, "-o", "json"]) or []

    def skus() -> list:
        rows, capped = check_azure.region_skus(runner, subscription, location)
        if capped:
            raise CliError("failed", f"more than {check_azure.MAX_PAGES} pages of sizes; not all were read")
        return rows

    def in_region(item: dict) -> bool:
        return check_azure.location_key(item.get("location") or "") == region

    sizes = []
    for row in read("vm sizes", skus):
        facts = check_azure.sku_facts(row)
        # The form's own filter: what the subscription may run here and what the account check accepts.
        if row.get("resourceType") != "virtualMachines" or row.get("restrictions"):
            continue
        if check_azure.size_problems(row.get("name", ""), facts) or facts["vcpus"] != vcpus:
            continue
        sizes.append({"name": row["name"], "vcpus": int(facts["vcpus"]), "memory_gib": facts["memory_gib"]})
    sizes.sort(key=lambda s: (s["vcpus"], s["memory_gib"], s["name"]))
    for size in sizes:
        if float(size["memory_gib"]).is_integer():
            size["memory_gib"] = int(size["memory_gib"])

    def named(item: dict) -> dict:
        return {
            "name": item.get("name"),
            "id": item.get("id"),
            "resource_group": item.get("resourceGroup") or group_name_of(item.get("id", "")),
        }

    networks = [
        {
            **named(vnet),
            "subnets": [
                {
                    "name": s.get("name"),
                    "id": s.get("id"),
                    "address_prefix": s.get("addressPrefix")
                    or next(iter(s.get("addressPrefixes") or []), ""),
                }
                for s in vnet.get("subnets") or []
            ],
        }
        for vnet in read("networks", az_list(["network", "vnet", "list"]))
        if in_region(vnet)
    ]
    # The form offers identities from every region of the subscription, and vaults from the install's region.
    identities = [named(i) for i in read("identities", az_list(["identity", "list"]))]
    vaults = [
        named(v)
        for v in read("key vaults", az_list(["keyvault", "list"]))
        if in_region(v)
        and (v.get("type") or "Microsoft.KeyVault/vaults").lower() == "microsoft.keyvault/vaults"
    ]
    return {
        "location": region,
        "vm_sizes_vcpus": vcpus,
        "vm_sizes": sizes,
        "networks": networks,
        "identities": identities,
        "key_vaults": vaults,
        "reads_failed": reads_failed,
    }


def _run_options(args, runner, http, prompt) -> int:
    result = options(runner, args.subscription, args.location, args.vcpus)
    print_result(result, args.json)
    refused = {line.split(":", 1)[0] for line in result["reads_failed"]}
    return 2 if refused >= set(OPTION_READS) else 0


def _run_prepare(args, runner, http, prompt) -> int:
    import prerequisites

    try:
        # Only the terms belong to a plan; the plan name needs no version.
        plan_name = PLANS[args.plan] if args.item == "terms" else ""
        result = prerequisites.prepare(
            runner, dataclasses.replace(inputs_from(args), plan_name=plan_name), args.item
        )
    except (ValueError, OSError) as error:
        print_result({"error": str(error)}, args.json)
        return 2
    print_result(result, args.json)
    return 1 if result["failed"] else 0


# Secure template parameters: never shown, never written anywhere but create's own file.
SECRET_PARAMETERS = ("bootstrapKey", "gatewayCertificate")


def az_json(runner: Runner, args: list[str], timeout: int = 300) -> object:
    return cli_json(runner, ["az", *args, "--only-show-errors", "--output", "json"], timeout=timeout)


def not_found(error: CliError) -> bool:
    text = f"{error} {error.stderr}".lower()
    return "notfound" in text or "could not be found" in text


def validate_template(runner: Runner, inputs: InstallInputs, plan: dict, tmpdir: Path) -> None:
    """Azure's own preflight of the template, without the key. Raises CliError with Azure's reason."""
    handle, path = tempfile.mkstemp(prefix="vibedata-template-", suffix=".json", dir=tmpdir)
    try:
        with os.fdopen(handle, "w") as out:
            json.dump(application_template(inputs, plan), out)
        az_json(runner, ["deployment", "group", "validate", "--subscription", inputs.subscription,
                         "--resource-group", inputs.resource_group, "--template-file", path])  # fmt: skip
    finally:
        Path(path).unlink(missing_ok=True)


def account_check(runner: Runner, http: Http | None, inputs: InstallInputs, plan: dict) -> dict:
    """The checking-cloud-account skill's Azure check, run with the install's own choices, by check id."""
    import check_azure

    argv = [
        "--subscription", inputs.subscription, "--location", inputs.location, "--route", "marketplace",
        "--plan", plan["name"], "--vm-size", inputs.capacity_profile, "--nodes", str(inputs.node_count),
        "--access", inputs.access, "--network-mode", inputs.network_mode,
        "--storage-connectivity", inputs.storage_connectivity, "--studio-allowed-cidrs", inputs.studio_allowed_cidrs,
        "--backend-pods", str(inputs.backend_pods), "--frontend-pods", str(inputs.frontend_pods),
        "--lgtm-vcpu", inputs.lgtm_vcpu, "--lgtm-memory-gb", inputs.lgtm_memory_gb,
        "--postgres-vcpu", inputs.postgres_vcpu, "--postgres-memory-gb", inputs.postgres_memory_gb,
        "--obot-mcp-vcpu", inputs.obot_mcp_vcpu, "--obot-mcp-memory-gb", inputs.obot_mcp_memory_gb,
    ]  # fmt: skip
    key = inputs.customer_key or {}
    for flag, value in (
        ("--subnet", inputs.subnet_id), ("--gateway-subnet", inputs.gateway_subnet_id),
        ("--network-identity", inputs.network_identity_id), ("--customer-key-vault", key.get("keyVaultId")),
        ("--customer-key-name", key.get("keyName")), ("--key-identity", key.get("identityId")),
        ("--app-identity", inputs.app_identity_id),
    ):  # fmt: skip
        if value:
            argv += [flag, value]
    for name, value in inputs.tags.items():
        argv += ["--tag", f"{name}={value}"]
    report = check_azure.run_checks(check_azure.build_parser().parse_args(argv), runner, http)
    return {result.id: result for result in report.results}


def readiness(item, checks: dict, inputs: InstallInputs) -> dict:
    """One prerequisite: ready (every check passed), not ready (one failed), or None (to confirm)."""
    found = [checks[i] for i in item.check_ids if i in checks]
    statuses = {r.status for r in found}
    ready = False if FAIL in statuses else (True if found and statuses == {PASS} else None)
    return {
        "item": item.id,
        "what": item.what,
        "who": item.who,
        "ready": ready,
        "makeable": item.prepare is not None,
        "findings": [
            {"id": r.id, "status": r.status, "detail": r.detail, "fix": r.fix, "commands": r.commands}
            for r in found
            if r.status != PASS
        ],
        "steps": [] if ready else item.steps(inputs),
    }


def key_addresses(runner: Runner, inputs: InstallInputs) -> InstallInputs:
    """The vault's address and the key's current version, which the template needs as the form gives them."""
    key = dict(inputs.customer_key)
    vault = az_json(runner, ["keyvault", "show", "--ids", key["keyVaultId"]]) or {}
    found = az_json(runner, ["keyvault", "key", "show", "--vault-name", key["keyVaultId"].rstrip("/").rsplit("/", 1)[-1],
                             "--name", key.get("keyName", "")]) or {}  # fmt: skip
    key["keyVaultUri"] = (vault.get("properties") or {}).get("vaultUri", "")
    key["keyVersionUrl"] = (found.get("key") or {}).get("kid", "")
    return dataclasses.replace(inputs, customer_key=key)


def review(
    runner: Runner, inputs: InstallInputs, plan: dict, tmpdir: Path, checks: dict | None = None
) -> dict:
    import prerequisites

    checks = checks or {}
    values = {k: v for k, v in application_parameters(inputs).items() if k not in SECRET_PARAMETERS}
    needed = prerequisites.needed_for(inputs)
    items = [readiness(item, checks, inputs) for item in needed]
    covered = {check_id for item in needed for check_id in item.check_ids}
    problems = validate(inputs)
    not_ready = [i["item"] for i in items if i["ready"] is False]
    if not_ready:
        problems.append(f"Prerequisites are not ready: {', '.join(not_ready)}.")
    problems += [f"{r.id}: {r.detail}" for r in checks.values() if r.status == FAIL and r.id not in covered]
    result: dict = {
        "valid": False,
        "problems": problems,
        "plan": plan,
        "resource_group": inputs.resource_group,
        "managed_group": inputs.managed_group,
        "values": values,
        "prerequisites": items,
        "azure_validation": "",
    }
    if result["problems"]:
        return result
    if inputs.customer_key:
        try:
            inputs = key_addresses(runner, inputs)
        except CliError as error:
            result["problems"].append(
                f"Could not read key {inputs.customer_key.get('keyName')} in its vault: {redact(str(error))}"
            )
            return result
    try:
        az_json(
            runner, ["group", "show", "--subscription", inputs.subscription, "--name", inputs.resource_group]
        )
    except CliError as error:
        if not not_found(error):
            result["problems"].append(
                f"Could not read resource group {inputs.resource_group}: {redact(str(error))}"
            )
            return result
        result["azure_validation"] = (
            f"Not run: resource group {inputs.resource_group} does not exist yet. "
            "`create` makes it, and Azure validates the template before anything is deployed."
        )
        result["valid"] = True
        return result
    try:
        az_json(runner, ["managedapp", "show", "--ids", application_id(inputs)])
        result["problems"].append(
            f"An application named {inputs.app_name} already exists in {inputs.resource_group}. "
            "Pick another name, or collect its logs and clean it up first."
        )
        return result
    except CliError as error:
        if not not_found(error):
            result["problems"].append(f"Could not read application {inputs.app_name}: {redact(str(error))}")
            return result
    try:
        validate_template(runner, inputs, plan, tmpdir)
    except CliError as error:
        result["problems"].append(f"Azure refused the template: {redact(str(error))}")
        return result
    result["azure_validation"] = "Azure accepted the template."
    result["valid"] = True
    return result


FILE_FLAGS = ("--ca-certificate-file", "--gateway-certificate-file")


def create_command(argv: list[str]) -> str:
    """The `create` call with the same choices as this review, for the agent or the user's terminal.

    File paths become absolute: that terminal may be in another folder.
    """
    rest = [arg for arg in argv[1:] if arg != "--json"]
    for i, arg in enumerate(rest):
        flag, eq, value = arg.partition("=")
        if eq and flag in FILE_FLAGS:
            rest[i] = f"{flag}={Path(value).expanduser().resolve()}"
        elif i > 0 and rest[i - 1] in FILE_FLAGS:
            rest[i] = str(Path(arg).expanduser().resolve())
    return cmd("python3", str(Path(__file__).resolve()), "create", *rest)


def add_you_can(runner: Runner, inputs: InstallInputs, items: list[dict]) -> bool | None:
    """Marks each missing item with whether the signed-in account may make it, and the actions it lacks.

    Returns whether the account may make all of them: False when one is missing, None when one is unknown.
    """
    import check_azure
    import prerequisites

    read_sets: dict[tuple[str, str], list[dict] | None] = {}

    def read(sub: str, group: str) -> list[dict] | None:
        if (sub, group) not in read_sets:
            try:
                sets, capped = check_azure.read_permissions(runner, sub, group or None)
                read_sets[(sub, group)] = None if capped else sets
            except CliError as error:
                # A group that is not there yet: what counts is the right to make it in the subscription.
                read_sets[(sub, group)] = read(sub, "") if group and not_found(error) else None
        return read_sets[(sub, group)]

    answers = []
    for item in items:
        if item["ready"] is False:
            item["you_can"], item["missing_rights"] = prerequisites.you_can(item["item"], inputs, read)
            answers.append(item["you_can"])
    return False if False in answers else (None if None in answers else True)


def downloads() -> Path:
    """Downloads, else the temp folder: never the current folder, which may be the user's code repository."""
    folder = Path.home() / "Downloads"
    return folder if folder.is_dir() else Path(tempfile.gettempdir())


def _run_handoff(args, runner, http, prompt) -> int:
    import handoff
    import prerequisites

    try:
        plan = load_plan(args.plan, args.plan_version, http)
    except (ValueError, OSError) as error:
        print_result({"error": str(error)}, args.json)
        return 1
    inputs = dataclasses.replace(inputs_from(args), plan_name=plan["name"])
    problems = validate(inputs)
    if problems:
        print_result({"error": " ".join(problems)}, args.json)
        return 1
    checked = review(
        runner, inputs, plan, Path(tempfile.gettempdir()), account_check(runner, http, inputs, plan)
    )
    add_you_can(runner, inputs, checked["prerequisites"])
    for item in checked["prerequisites"]:
        if item["item"] in prerequisites.ONLY_NEW and item["ready"] is not True:
            # blocked() raises Failed when Azure refuses the read; that message becomes the reason.
            try:
                item["blocked"] = prerequisites.blocked(runner, inputs, item["item"])
            except prerequisites.Failed as error:
                item["blocked"] = str(error)
    # The script makes the prerequisites; anything else review found must be fixed before it is handed on.
    others = [p for p in checked["problems"] if not p.startswith("Prerequisites are not ready")]
    if others:
        print_result({"error": " ".join(others)}, args.json)
        return 1
    # Production with no pinned version: the script reads the live version itself when it runs.
    live = CATALOG_URL if args.plan == "production" and not args.plan_version else ""
    text, items = handoff.script(inputs, plan, outer_deployment(inputs.app_name), checked["prerequisites"], live)
    folder = Path(args.out_dir).expanduser() if args.out_dir else downloads()
    out = folder.resolve() / f"vibedata-install-{inputs.app_name}.sh"
    out.write_text(text)
    out.chmod(0o755)
    print_result({"script": str(out), "items": items}, args.json)
    return 0


def review_record(subscription: str, app_name: str) -> Path:
    return Path(tempfile.gettempdir()) / f"vibedata-review-{subscription}-{app_name}.json"


def _run_review(args, runner, http, prompt) -> int:
    try:
        plan = load_plan(args.plan, args.plan_version, http)
    except (ValueError, OSError) as error:
        print_result({"valid": False, "problems": [str(error)]}, args.json)
        return 1
    inputs = dataclasses.replace(inputs_from(args), plan_name=plan["name"])
    # A value the form refuses would stop the account check's own parser; review names it instead.
    checks = {} if validate(inputs) else account_check(runner, http, inputs, plan)
    result = review(runner, inputs, plan, Path(tempfile.gettempdir()), checks)
    result["you_can_all"] = add_you_can(runner, inputs, result["prerequisites"])
    if result["valid"]:
        result["create_command"] = create_command(args.argv)
    # `collect` puts it into the zip: a missing prerequisite found here can be what stopped the install.
    review_record(inputs.subscription, inputs.app_name).write_text(redact(json.dumps(result, indent=2)))
    print_result(result, args.json)
    return 0 if result["valid"] else 1


# ---------------------------------------------------------------------------
# create: the key comes from the password box or a terminal; the key and the certificate never reach the agent.

KEY_TRIES = 3
POLL_TRIES = 30
POLL_SECONDS = 10


def ask_key(prompt: Callable[[str], str | None]) -> str | None:
    """The key, typed twice. None when the user cancels or runs out of tries.

    What was wrong goes into the next question: in the system box there is no terminal to print to.
    """
    problem = ""
    for _ in range(KEY_TRIES):
        lead = f"{problem}\n\n" if problem else ""
        first = prompt(f"{lead}Bootstrap key for your first sign-in to Vibedata (typing is hidden): ")
        if first is None:
            return None
        second = prompt("Type the same key again: ")
        if second is None:
            return None
        problem = "The two keys differ. Try again." if first != second else (key_problem(first) or "")
        if not problem:
            return first
        print(problem)
    return None


def names_in(text: str) -> list[str]:
    """The DNS names and the subject's common name in `openssl x509 -subject -text` output. The issuer's
    name is left out: only the `subject=` line counts."""
    subject = "\n".join(line for line in text.splitlines() if line.startswith("subject="))
    return re.findall(r"DNS:([^,\s]+)", text) + re.findall(r"CN\s*=\s*([^,/\n]+)", subject)


def name_matches(domain: str, name: str) -> bool:
    domain, name = domain.lower().strip("."), name.strip().lower().strip(".")
    if name.startswith("*."):
        head, _, rest = domain.partition(".")
        return bool(head) and rest == name[2:]
    return domain == name


def check_certificate(
    runner: Runner, path: str, domain: str, confirm: Callable[[str], bool], tmpdir: Path
) -> str | None:
    """Why the certificate file cannot be used, or None. Gateway certificates are a .pfx with no password."""
    handle, pem = tempfile.mkstemp(prefix="vibedata-cert-", suffix=".pem", dir=tmpdir)
    os.close(handle)
    try:
        unpacked = runner(
            ["openssl", "pkcs12", "-in", path, "-nokeys", "-passin", "pass:", "-out", pem], timeout=60
        )
        if unpacked.missing:
            go_on = confirm(
                "openssl is not installed, so this script cannot check the certificate. Check yourself that the "
                f".pfx has no password, has not expired and names {domain}. Go on?"
            )
            return None if go_on else "Stopped: the certificate was not checked."
        if unpacked.returncode != 0:
            return "The certificate file has a password, or is not a .pfx. Export it again with its key and no password."
        if runner(["openssl", "x509", "-in", pem, "-noout", "-checkend", "0"], timeout=60).returncode != 0:
            return "The certificate has expired. Get a new one."
        # `-text`, not `-ext`: the LibreSSL that macOS ships has no `-ext` option.
        read = runner(["openssl", "x509", "-in", pem, "-noout", "-subject", "-text"], timeout=60)
        if read.returncode != 0:
            return f"Could not read the certificate: {redact((read.stderr or '').strip())}"
        names = names_in(read.stdout)
        if not any(name_matches(domain, name) for name in names):
            return f"The certificate names {', '.join(names) or 'no domain'}, not {domain}. Use a certificate for {domain}."
        return None
    finally:
        Path(pem).unlink(missing_ok=True)


def submit(runner: Runner, inputs: InstallInputs, plan: dict, secrets: dict[str, str], tmpdir: Path) -> None:
    """Deploy with the secrets in a mode-600 parameters file only, deleted whatever happens."""
    paths = []
    try:
        handle, template = tempfile.mkstemp(prefix="vibedata-template-", suffix=".json", dir=tmpdir)
        paths.append(template)
        with os.fdopen(handle, "w") as out:
            json.dump(application_template(inputs, plan), out)
        handle, parameters = tempfile.mkstemp(prefix="vibedata-parameters-", suffix=".json", dir=tmpdir)
        paths.append(parameters)
        os.chmod(parameters, 0o600)
        with os.fdopen(handle, "w") as out:
            json.dump({"$schema": PARAMETERS_SCHEMA, "contentVersion": "1.0.0.0",
                       "parameters": {name: {"value": value} for name, value in secrets.items()}}, out)  # fmt: skip
        az_json(runner, ["deployment", "group", "create", "--subscription", inputs.subscription,
                         "--resource-group", inputs.resource_group, "--name", outer_deployment(inputs.app_name),
                         "--template-file", template, "--parameters", f"@{parameters}", "--no-wait"])  # fmt: skip
    finally:
        for path in paths:
            Path(path).unlink(missing_ok=True)


PARAMETERS_SCHEMA = "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#"


def application_id(inputs: InstallInputs) -> str:
    return (f"/subscriptions/{inputs.subscription}/resourceGroups/{inputs.resource_group}"
            f"/providers/Microsoft.Solutions/applications/{inputs.app_name}")  # fmt: skip


def create(
    runner: Runner,
    inputs: InstallInputs,
    plan: dict,
    prompt: Callable[[str], str],
    confirm: Callable[[str], bool],
    tmpdir: Path,
    certificate_file: str = "",
    sleep: Callable[[float], None] = time.sleep,
    checks: dict | None = None,
) -> dict:
    base = {"application": inputs.app_name, "resource_group": inputs.resource_group}

    def stopped(reason: str) -> dict:
        print(reason)
        return {**base, "state": "stopped", "reason": reason}

    # The account check runs again here, so an install never starts on a stale or skipped review.
    checked = review(runner, inputs, plan, tmpdir, checks or {})
    if not checked["valid"]:
        return stopped("Not created: " + " ".join(checked["problems"]))
    secrets = {}
    if inputs.private:
        if not certificate_file:
            return stopped("A private install needs the certificate file: give --gateway-certificate-file.")
        problem = check_certificate(runner, certificate_file, inputs.domain, confirm, tmpdir)
        if problem:
            return stopped(problem)
        secrets["gatewayCertificate"] = base64.b64encode(
            Path(certificate_file).expanduser().read_bytes()
        ).decode()
    key = ask_key(prompt)
    if key is None:
        return stopped(f"Stopped: no usable key after {KEY_TRIES} tries.")
    if not confirm("Save the key in your password manager now. You need it for the first sign-in. Saved it?"):
        return stopped("Stopped: save the key first, then run this command again.")
    secrets["bootstrapKey"] = key
    try:
        print(f"Creating resource group {inputs.resource_group}.")
        az_json(runner, ["group", "create", "--subscription", inputs.subscription, "--name", inputs.resource_group,
                         "--location", inputs.location])  # fmt: skip
        if inputs.customer_key:
            inputs = key_addresses(runner, inputs)
        print("Azure is checking the template.")
        validate_template(runner, inputs, plan, tmpdir)
        print("Submitting the install.")
        submit(runner, inputs, plan, secrets, tmpdir)
    except CliError as error:
        return stopped(f"Azure refused it: {redact(str(error))}")
    return confirm_plan(runner, inputs, plan, sleep, base)


def delete_application(runner: Runner, app_id: str) -> None:
    # A REST delete returns at once: `az managedapp delete` waits for the whole managed group, past any timeout here.
    az_json(runner, ["rest", "--method", "delete", "--url", f"{ARM}{app_id}?api-version={APPLICATIONS_API}"])


def confirm_plan(
    runner: Runner, inputs: InstallInputs, plan: dict, sleep: Callable[[float], None], base: dict
) -> dict:
    """The runbook's rule: the application must carry the plan asked for; any other plan is deleted."""
    app_id = application_id(inputs)
    submitted = {**base, "state": "submitted", "application_id": app_id,
                 "next": "Run `status` to watch the install."}  # fmt: skip

    def deployment() -> dict | None:
        return deployment_failure(runner, inputs.subscription, inputs.resource_group, inputs.app_name)

    def failed(failure: dict) -> dict:
        reason = f"The install failed in Azure: {failure['cause']['reason']}"
        print(reason)
        if failure["message"]:
            print(failure["message"])
        return {**base, "state": "failed", "application_id": app_id, "reason": reason, **failure,
                "next": "Run `collect` to pack the logs."}  # fmt: skip

    found = None
    for _ in range(POLL_TRIES):
        failure = deployment()
        if failure:
            return failed(failure)
        try:
            found = az_json(runner, ["managedapp", "show", "--ids", app_id]) or {}
            break
        except CliError as error:
            if not not_found(error):
                return {**submitted, "note": f"Could not read the application yet: {redact(str(error))}"}
            sleep(POLL_SECONDS)
    if found is None:
        failure = deployment()
        if failure:
            return failed(failure)
        return {**submitted, "note": "The application is not visible yet; `status` finds it when it is."}
    state = app_properties(found).get("provisioningState", "")
    if state in ("Failed", "Canceled"):
        unread = {"error_codes": [], "message": "",
                  "cause": {"class": "unknown", "reason": f"The application is {state}; `collect` reads why."}}  # fmt: skip
        return failed(deployment() or unread)
    got = (found.get("plan") or {}).get("name", "")
    if got != plan["name"]:
        delete_application(runner, app_id)
        reason = f"Azure created the application on plan {got or 'unknown'}, not {plan['name']}. Azure is deleting it."
        print(reason)
        return {**base, "state": "deleted", "reason": reason}
    print(f"Submitted on plan {got}. The install takes about 30 minutes.")
    return submitted


def _run_create(args, runner, http, prompt) -> int:
    import key_box

    def confirm(message: str) -> bool:
        return input(f"{message} [y/N] ").strip().lower() in ("y", "yes")

    if prompt is None:
        if sys.stdin.isatty():
            prompt = getpass.getpass
        elif key_box.available():
            # Claude runs this: the key goes from the system's password box into this process, never the chat.
            prompt, confirm = key_box.ask, key_box.confirm
        else:
            print(
                "No password box can open here. Run this in your own terminal; it asks for the bootstrap key "
                "with hidden typing:\n" + create_command(args.argv)
            )
            return 2
    try:
        plan = load_plan(args.plan, args.plan_version, http)
    except (ValueError, OSError) as error:
        print(str(error))
        return 1
    inputs = dataclasses.replace(inputs_from(args), plan_name=plan["name"])
    result = create(
        runner,
        inputs,
        plan,
        prompt,
        confirm,
        Path(tempfile.gettempdir()),
        args.gateway_certificate_file,
        checks={} if validate(inputs) else account_check(runner, http, inputs, plan),
    )
    print_result(result, args.json)
    return 0 if result["state"] == "submitted" else 1


# ---------------------------------------------------------------------------
# status: what Azure holds about the run, read as cli/cloud-installer/src/server/azure/marketplace/
# application-channel.ts reads it.

RUNNER_PREFIX = "studio-installer-run-"
RUNNER_CONTAINER = "installer"
CONTAINER_API = "2023-05-01"
APPLICATIONS_API = "2021-07-01"
RUN_NOTE_DEPLOYMENT = "studio-run"
TAKING_LONGER_MINUTES = 30


def application_ref(subscription: str, application: str, resource_group: str) -> str:
    if application.startswith("/subscriptions/"):
        return application
    group = resource_group or derive_names(subscription, application)[0]
    return f"/subscriptions/{subscription}/resourceGroups/{group}/providers/Microsoft.Solutions/applications/{application}"


def when(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def read_runner(runner: Runner, managed_group: str, log_lines: int, failed: list[str]) -> dict:
    """The newest installer runner: its state, start, exit code and log tail."""
    found: dict = {"state": "absent"}
    try:
        listed = (
            az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.ContainerInstance/containerGroups?api-version={CONTAINER_API}",
            )
            or {}
        )
        ids = [
            g["id"]
            for g in listed.get("value") or []
            if (g.get("name") or "").startswith(RUNNER_PREFIX) and g.get("id")
        ]
        groups = [az_rest(runner, "get", f"{gid}?api-version={CONTAINER_API}") or {} for gid in ids]
    except CliError as error:
        failed.append(f"installer runner: {redact(str(error))}")
        return found
    if not groups:
        return found

    def current(group: dict) -> dict:
        containers = (group.get("properties") or {}).get("containers") or [{}]
        return ((containers[0].get("properties") or {}).get("instanceView") or {}).get("currentState") or {}

    newest = max(groups, key=lambda g: current(g).get("startTime") or "")
    state = current(newest)
    found = {
        "state": "exited" if state.get("state") == "Terminated" else "running",
        "started": state.get("startTime", ""),
        **({"exit_code": state["exitCode"]} if isinstance(state.get("exitCode"), int) else {}),
    }
    try:
        logs = (
            az_rest(
                runner,
                "get",
                f"{newest['id']}/containers/{RUNNER_CONTAINER}/logs?api-version={CONTAINER_API}&tail={log_lines}",
            )
            or {}
        )
        found["log_tail"] = [redact(line) for line in (logs.get("content") or "").splitlines()[-log_lines:]]
    except CliError as error:
        failed.append(f"installer log: {redact(str(error))}")
    return found


def read_note(runner: Runner, managed_group: str, failed: list[str]) -> dict:
    try:
        body = (
            az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.Resources/deployments/{RUN_NOTE_DEPLOYMENT}?api-version=2021-04-01",
            )
            or {}
        )
    except CliError as error:
        if not not_found(error):
            failed.append(f"run note: {redact(str(error))}")
        return {}
    return (((body.get("properties") or {}).get("outputs") or {}).get("note") or {}).get("value") or {}


def status(runner: Runner, subscription: str, application: str, resource_group: str = "",
           log_lines: int = 40, now: datetime | None = None) -> dict:  # fmt: skip
    app_id = application_ref(subscription, application, resource_group)
    result: dict = {"application_id": app_id, "phase": "not_found"}
    try:
        app = az_json(runner, ["managedapp", "show", "--ids", app_id]) or {}
    except CliError as error:
        if not_found(error):
            # The application may not be made yet: the deployment that makes it can still run, or fail first.
            group, name = app_id.split("/")[4], app_id.rsplit("/", 1)[-1]
            outer = outer_properties(runner, subscription, group, name)
            failure = deployment_failure(runner, subscription, group, name, outer)
            if failure:
                result.update(phase="failed", reason=failure["cause"]["reason"], **failure)
            elif outer.get("provisioningState") in ("Accepted", "Running", "Created", "Ready"):
                result.update(phase="creating")
            return result
        raise
    props = app_properties(app)
    state = props.get("provisioningState", "")
    managed_group = props.get("managedResourceGroupId", "")
    failed: list[str] = []
    run = read_runner(runner, managed_group, log_lines, failed) if managed_group else {"state": "absent"}
    note = read_note(runner, managed_group, failed) if managed_group else {}
    if state == "Succeeded":
        phase = "succeeded"
    elif state in ("Failed", "Canceled"):
        phase = "failed"
    else:
        phase = "installing" if run["state"] != "absent" else "creating"
    started = when((app.get("systemData") or {}).get("createdAt", "")) or when(run.get("started", ""))
    elapsed = int(((now or datetime.now(timezone.utc)) - started).total_seconds() // 60) if started else None
    progress = ((note.get("estate") or {}).get("progress")) or []
    result.update(
        phase=phase,
        provisioning_state=state,
        region=app.get("location", ""),
        plan=(app.get("plan") or {}).get("name", ""),
        managed_group=managed_group,
        elapsed_minutes=elapsed,
        taking_longer=phase in ("creating", "installing")
        and elapsed is not None
        and elapsed > TAKING_LONGER_MINUTES,
        studio_address=((props.get("outputs") or {}).get("studioAddress") or {}).get("value", "")
        if phase == "succeeded"
        else "",
        dns_records=[line["record"] for line in progress if isinstance(line, dict) and line.get("record")],
        outcome=note.get("outcome", ""),
        reason=redact(note.get("reason") or ""),
        runner=run["state"],
        exit_code=run.get("exit_code"),
        runner_log_tail=run.get("log_tail", []),
        reads_failed=failed,
    )
    return result


WATCH_SECONDS = 30
WATCH_MINUTES = 120
# An application not visible this long after create is not coming.
WATCH_NOT_FOUND_MINUTES = 10
WATCH_READ_FAILURES = 5


def new_lines(before: list[str], now: list[str]) -> list[str]:
    """The lines of `now` after its overlap with the end of `before`.

    ponytail: the overlap is matched by text, so a log that repeats a whole tail exactly prints a repeat or
    skips one; a byte offset into the log needs an API that the container's log read does not offer.
    """
    for size in range(min(len(before), len(now)), 0, -1):
        if before[-size:] == now[:size]:
            return now[size:]
    return now


def watch(runner: Runner, subscription: str, application: str, resource_group: str = "",
          interval: int = WATCH_SECONDS, max_minutes: int = WATCH_MINUTES, out_dir: str = ".", read=None,
          events=None, pack=None, sleep: Callable[[float], None] = time.sleep) -> int:  # fmt: skip
    """Print every new log line and Azure event until the install ends. Reads only, but for the zip on failure."""
    read = read or status
    events = events or azure_events
    pack = pack or (lambda: collect(runner, subscription, application, resource_group, Path(out_dir)))
    before: list[str] = []
    seen: dict = {}
    phase = ""
    failures = 0
    missing_since = None
    for tick in range(max(1, max_minutes * 60 // interval) + 1):
        try:
            now = read(runner, subscription, application, resource_group, 200)
            failures = 0
        except CliError as error:
            failures += 1
            if failures >= WATCH_READ_FAILURES:
                print(
                    f"[stopped] Could not read the install {failures} times: {redact(str(error))}", flush=True
                )
                return 2
            sleep(interval)
            continue
        if now["phase"] != phase:
            phase = now["phase"]
            print(f"[phase] {phase}", flush=True)
        lines = now.get("runner_log_tail") or []
        for line in new_lines(before, lines):
            print(line, flush=True)
        before = lines or before
        group = (now.get("application_id") or "").split("/")[4:5] or [resource_group]
        for line in events(runner, subscription, group[0], now.get("managed_group", ""), seen):
            print(line, flush=True)
        if phase == "succeeded":
            print(f"[done] Vibedata is ready at {now.get('studio_address', '')}", flush=True)
            return 0
        if phase == "failed":
            print(f"[failed] {now.get('reason') or 'The install failed.'}", flush=True)
            try:
                summary = pack()
            except OSError as error:
                print(
                    f"[zip] Could not write the zip: {error}. Run `collect` with another --out-dir.",
                    flush=True,
                )
                return 1
            print(f"[zip] {summary['zip']}", flush=True)
            print("[email]", flush=True)
            print(support_email(summary), flush=True)
            return 1
        if phase == "not_found":
            missing_since = tick if missing_since is None else missing_since
            if (tick - missing_since) * interval >= WATCH_NOT_FOUND_MINUTES * 60:
                print(
                    f"[stopped] No application {application} after {WATCH_NOT_FOUND_MINUTES} minutes.",
                    flush=True,
                )
                return 2
        else:
            missing_since = None
        sleep(interval)
    print(f"[stopped] Still {phase}: the watch reached its {max_minutes}-minute limit. Run it again to keep following.",
          flush=True)  # fmt: skip
    return 0


def azure_events(runner: Runner, subscription: str, group: str, managed_group: str, seen: dict) -> list[str]:
    """What changed since the last call, beyond the installer's own log: deployment states in both groups,
    failed resources and the deployment script's log in the managed group, and failed activity in both."""
    out: list[str] = []

    def source(name: str, fetch: Callable[[], object]) -> object:
        try:
            return fetch()
        except CliError as error:
            unread = seen.setdefault("unread", set())
            if name not in unread:
                unread.add(name)
                out.append(f"[unread] {name}: {redact(str(error))[:200]}")
            return None

    scopes = [f"/subscriptions/{subscription}/resourceGroups/{group}"] + (
        [managed_group] if managed_group else []
    )
    for scope in scopes:
        listed = source(f"deployments in {scope.rsplit('/', 1)[-1]}", lambda scope=scope: az_rest(
            runner, "get", f"{scope}/providers/Microsoft.Resources/deployments?api-version={DEPLOYMENTS_API}"))  # fmt: skip
        for item in (listed or {}).get("value") or []:
            props = item.get("properties") or {}
            key, state = f"deployment:{scope}:{item.get('name')}", props.get("provisioningState", "")
            if seen.get(key) == state:
                continue
            seen[key] = state
            error = props.get("error") or {}
            error = (error.get("details") or [error])[0] if error else {}
            why = f" ({error.get('code', '')}: {error['message']})" if error.get("message") else (
                f" ({error['code']})" if error.get("code") else "")  # fmt: skip
            out.append(redact(f"[azure] deployment {item.get('name')}: {state}{why}"))
    if managed_group:
        listed = source("resources", lambda: az_rest(
            runner, "get", f"{managed_group}/resources?api-version={RESOURCES_API}&$expand=provisioningState"))  # fmt: skip
        for item in (listed or {}).get("value") or []:
            key, state = f"resource:{item.get('id')}", item.get("provisioningState", "")
            if state in ("Failed", "Canceled") and seen.get(key) != state:
                kind = (item.get("type") or "").rsplit("/", 1)[-1]
                out.append(f"[resource] {kind}/{(item.get('id') or '').rsplit('/', 1)[-1]}: {state}")
            seen[key] = state
        scripts = source("deployment scripts", lambda: az_rest(
            runner, "get", f"{managed_group}/providers/Microsoft.Resources/deploymentScripts?api-version={SCRIPTS_API}"))  # fmt: skip
        for script in (scripts or {}).get("value") or []:
            log = source(f"script {script.get('name')}", lambda script=script: az_rest(
                runner, "get", f"{script['id']}/logs?api-version={SCRIPTS_API}"))  # fmt: skip
            lines = (((log or {}).get("properties") or {}).get("log") or "").splitlines()
            key = f"script:{script.get('name')}"
            out += [redact(f"[script] {line}") for line in new_lines(seen.get(key, []), lines)]
            seen[key] = lines or seen.get(key, [])
    for scope in scopes:
        name = scope.rsplit("/", 1)[-1]
        entries = source(f"activity log of {name}", lambda name=name: az_json(runner, [
            "monitor", "activity-log", "list", "--subscription", subscription, "--resource-group", name,
            "--offset", "1h"]))  # fmt: skip
        done = seen.setdefault("activity", set())
        for entry in entries or []:
            if (entry.get("status") or {}).get("value") != "Failed" or entry.get("eventDataId") in done:
                continue
            done.add(entry.get("eventDataId"))
            try:
                message = json.loads((entry.get("properties") or {}).get("statusMessage") or "{}")
            except ValueError:
                message = {}
            code = ((message.get("error") or {}) if isinstance(message, dict) else {}).get("code", "")
            operation = (entry.get("operationName") or {}).get("value", "")
            out.append(redact(f"[activity] {operation} failed" + (f" ({code})" if code else "")))
    return out


# Vibedata's support intake for install failures.
SUPPORT_EMAIL = "support@acceleratedata.ai"


def support_email(summary: dict) -> str:
    """The email to send with the zip. A customer cause goes to whoever can fix it; any other to Vibedata."""
    cause = summary.get("cause") or {}
    customer = cause.get("class") == "customer"
    lines = [
        "To: <your Azure admin's email address>" if customer else f"To: {SUPPORT_EMAIL}",
        f"Subject: Vibedata Marketplace install failed: {summary.get('application')} in {summary.get('region')}",
        "",
        "Hi," if customer else "Hi Vibedata support,",
        "",
        "Our Vibedata install from the Azure Marketplace failed.",
        "",
        f"Application: {summary.get('application')}",
        f"Application id: {summary.get('application_id')}",
        f"Region: {summary.get('region')}",
        f"Plan: {summary.get('plan')}",
        f"Started: {summary.get('started')}",
        f"State: {summary.get('phase')}",
        f"Error codes: {', '.join(summary.get('error_codes') or []) or 'none'}",
        f"Likely cause: {cause.get('reason', '')}",
    ]
    if summary.get("review_problems"):
        lines.append("Problems the check found before the install: " + " ".join(summary["review_problems"]))
    if summary.get("missing"):
        lines.append("Some parts could not be read: " + ", ".join(summary["missing"]) + ".")
    lines += ["", "What we saw: <your own words>", "",
              f"The logs are in the attached file {summary.get('zip')}. Credentials and tokens are removed.",
              "", "Thanks,", "<your name>"]  # fmt: skip
    return "\n".join(lines)


def deployment_start(deployment: object) -> str:
    """When the application's deployment began: its end time less its duration.

    `az managedapp show` carries no creation time, so the deployment is the only record of it.
    """
    props = (deployment or {}).get("properties") or {} if isinstance(deployment, dict) else {}
    parts = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", props.get("duration") or "")
    if not parts or not props.get("timestamp"):
        return ""
    days, hours, minutes, seconds = (float(x or 0) for x in parts.groups())
    ended = datetime.fromisoformat(props["timestamp"])
    took = timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)
    return (ended - took).strftime("%Y-%m-%d %H:%M UTC")


def _run_watch(args, runner, http, prompt) -> int:
    return watch(runner, args.subscription, args.application, args.resource_group, args.interval, args.max_minutes,
                 args.out_dir)  # fmt: skip


def _run_status(args, runner, http, prompt) -> int:
    try:
        result = status(runner, args.subscription, args.application, args.resource_group, args.log_lines)
    except CliError as error:
        print_result({"error": redact(str(error))}, args.json)
        return 2
    print_result(result, args.json)
    return 0


# ---------------------------------------------------------------------------
# collect: every log of a run in one zip, redacted, with the likely cause.

COLLECT_PARTS = (
    "application.json", "deployment.json", "deployment-operations.json", "managed-deployments.json",
    "managed-operations.json", "runner-instance.json", "runner.log", "deployment-script.log",
    "run-note.json", "activity-log.json", "review.json", "managed-resources.json", "cluster.json",
)  # fmt: skip
RESOURCES_API = "2021-04-01"
AKS_API = "2024-05-01"
SCRIPTS_API = "2023-08-01"
DEPLOYMENTS_API = "2021-04-01"
# Bounds the per-deployment operation reads in the managed group.
MAX_MANAGED_DEPLOYMENTS = 10


def outer_deployment(app_name: str) -> str:
    return f"vibedata-{app_name}"[:64]


def outer_properties(runner: Runner, subscription: str, group: str, app_name: str) -> dict:
    """The properties of the deployment that makes the application; empty when it is not made or not readable."""
    try:
        found = az_json(runner, ["deployment", "group", "show", "--subscription", subscription,
                                 "--resource-group", group, "--name", outer_deployment(app_name)]) or {}  # fmt: skip
    except CliError:
        return {}  # not made yet, or not readable: `collect` records which
    return found.get("properties") or {}


def deployment_failure(runner: Runner, subscription: str, group: str, app_name: str,
                       props: dict | None = None) -> dict | None:  # fmt: skip
    """Azure's own error when the deployment that makes the application failed; None while it runs or is unread."""
    import failure_causes

    if props is None:
        props = outer_properties(runner, subscription, group, app_name)
    if props.get("provisioningState") not in ("Failed", "Canceled"):
        return None
    messages: list[str] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("message"), str) and value["message"]:
                messages.append(value["message"])
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(props.get("error") or {})
    codes = failure_causes.error_codes(props)
    cause_class, reason = failure_causes.classify(codes, messages)
    return {"error_codes": codes, "message": redact(" ".join(messages)),
            "cause": {"class": cause_class, "reason": reason}}  # fmt: skip


def collect(runner: Runner, subscription: str, application: str, resource_group: str, out_dir: Path,
            now: datetime | None = None) -> dict:  # fmt: skip
    import failure_causes

    app_id = application_ref(subscription, application, resource_group)
    group, app_name = app_id.split("/")[4], app_id.rstrip("/").rsplit("/", 1)[-1]
    parts: dict[str, object] = {}
    missing: list[str] = []

    def read(part: str, fetch: Callable[[], object]) -> object:
        try:
            parts[part] = fetch()
        except CliError as error:
            missing.append(part)
            parts[part] = {"not_read": redact(str(error))}
        return parts[part]

    def skipped(part: str, why: str) -> None:
        missing.append(part)
        parts[part] = {"not_read": why}

    app = read("application.json", lambda: az_json(runner, ["managedapp", "show", "--ids", app_id]) or {})
    where = ["--subscription", subscription, "--resource-group", group, "--name", outer_deployment(app_name)]
    read("deployment.json", lambda: az_json(runner, ["deployment", "group", "show", *where]))
    read(
        "deployment-operations.json",
        lambda: az_json(runner, ["deployment", "operation", "group", "list", *where]),
    )
    props = app_properties(app)
    managed_group = props.get("managedResourceGroupId", "")
    if managed_group:
        managed = read(
            "managed-deployments.json",
            lambda: (
                az_rest(
                    runner,
                    "get",
                    f"{managed_group}/providers/Microsoft.Resources/deployments?api-version={DEPLOYMENTS_API}",
                )
                or {}
            ),
        )

        def failed_operations() -> dict:
            failed = [
                d
                for d in (managed.get("value") or [])
                if (d.get("properties") or {}).get("provisioningState") == "Failed"
            ]
            return {
                d["name"]: az_rest(runner, "get", f"{d['id']}/operations?api-version={DEPLOYMENTS_API}")
                for d in failed[:MAX_MANAGED_DEPLOYMENTS]
            }

        if "not_read" in managed:
            skipped("managed-operations.json", "the managed group's deployments could not be read")
        else:
            read("managed-operations.json", failed_operations)
        collect_runner(runner, managed_group, read, skipped)
        collect_scripts(runner, managed_group, read)
        collect_resources(runner, managed_group, read, skipped)
        read(
            "run-note.json",
            lambda: az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.Resources/deployments/{RUN_NOTE_DEPLOYMENT}?api-version={DEPLOYMENTS_API}",
            ),
        )
    else:
        for part in ("managed-deployments.json", "managed-operations.json", "runner-instance.json", "runner.log",
                     "deployment-script.log", "run-note.json", "managed-resources.json", "cluster.json"):  # fmt: skip
            skipped(part, "the application could not be read, so its managed group is unknown")
    read("activity-log.json", lambda: [
        entry
        for scope in [group] + ([managed_group.rsplit("/", 1)[-1]] if managed_group else [])
        for entry in az_json(runner, ["monitor", "activity-log", "list", "--subscription", subscription,
                                      "--resource-group", scope, "--offset", "7d"]) or []
    ])  # fmt: skip

    # Neither absence is a gap: a handoff install is reviewed on another computer, and
    # the installer writes its run note only for some runs.
    if "DeploymentNotFound" in str(parts.get("run-note.json", {}).get("not_read", "")):
        missing.remove("run-note.json")
        parts["run-note.json"] = {"not_written": "the installer wrote no run note for this run"}
    record = review_record(subscription, app_name)
    if record.exists():
        parts["review.json"] = json.loads(record.read_text())
    else:
        parts["review.json"] = {"not_read": "review was not run for this application on this computer"}
    review_problems = (
        (parts["review.json"].get("problems") or []) if "not_read" not in parts["review.json"] else []
    )
    codes = failure_causes.error_codes(
        [
            parts[p]
            for p in (
                "deployment.json",
                "deployment-operations.json",
                "managed-operations.json",
                "application.json",
                "run-note.json",
            )
        ]
        + activity_errors(parts["activity-log.json"])
    )
    messages = [json.dumps(parts[p]) for p in ("deployment-operations.json", "managed-operations.json")] + [
        str(parts.get("runner.log", ""))
    ]
    cause_class, reason = failure_causes.classify(codes, messages)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    zip_path = Path(out_dir).expanduser().resolve() / f"vibedata-install-{app_name}-{stamp}.zip"
    summary = {
        "zip": str(zip_path),
        "application": app_name,
        "application_id": app_id,
        "region": app.get("location", "") if isinstance(app, dict) else "",
        "plan": ((app.get("plan") or {}).get("name", "")) if isinstance(app, dict) else "",
        "phase": props.get("provisioningState", ""),
        "started": ((app.get("systemData") or {}).get("createdAt", "") if isinstance(app, dict) else "")
        or deployment_start(parts["deployment.json"]),
        "error_codes": codes,
        "cause": {"class": cause_class, "reason": reason, "who": failure_causes.WHO[cause_class]},
        "review_problems": review_problems,
        "missing": missing,
    }
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for part in COLLECT_PARTS:
            value = parts.get(part, {"not_read": "not reached"})
            text = value if isinstance(value, str) else json.dumps(value, indent=2)
            archive.writestr(part, redact(text))
        archive.writestr("summary.json", redact(json.dumps(summary, indent=2)))
    return {**summary, "email": support_email(summary)}


def activity_errors(entries: object) -> list[dict]:
    """The errors of failed activity entries. Azure keeps each one as JSON text in `statusMessage`."""
    found = []
    for entry in entries if isinstance(entries, list) else []:
        if (entry.get("status") or {}).get("value") != "Failed":
            continue
        try:
            found.append(json.loads((entry.get("properties") or {}).get("statusMessage") or "{}"))
        except ValueError:
            continue
    return found


def collect_runner(runner: Runner, managed_group: str, read, skipped) -> None:
    def instances() -> list:
        listed = (
            az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.ContainerInstance/containerGroups?api-version={CONTAINER_API}",
            )
            or {}
        )
        ids = [
            g["id"]
            for g in listed.get("value") or []
            if (g.get("name") or "").startswith(RUNNER_PREFIX) and g.get("id")
        ]
        return [az_rest(runner, "get", f"{gid}?api-version={CONTAINER_API}") or {} for gid in ids]

    groups = read("runner-instance.json", instances)
    if not isinstance(groups, list) or not groups:
        skipped("runner.log", "no installer runner could be read")
        return

    def logs() -> str:
        return "\n".join(
            f"== {g.get('name', '')}\n"
            + (
                (
                    az_rest(
                        runner,
                        "get",
                        f"{g['id']}/containers/{RUNNER_CONTAINER}/logs?api-version={CONTAINER_API}",
                    )
                    or {}
                ).get("content")
                or ""
            )
            for g in groups
        )

    read("runner.log", logs)


def collect_resources(runner: Runner, managed_group: str, read, skipped) -> None:
    """Every resource's state in the managed group, and the cluster's own state.

    The customer cannot see inside the cluster: the managed application's deny assignment
    allows only reads, and its credentials are not a read. Its Azure state is.
    """
    resources = read(
        "managed-resources.json",
        lambda: (
            az_rest(
                runner,
                "get",
                f"{managed_group}/resources?api-version={RESOURCES_API}&$expand=provisioningState",
            )
            or {}
        ),
    )
    clusters = [
        r["id"]
        for r in (resources.get("value") or [] if isinstance(resources, dict) else [])
        if (r.get("type") or "").lower() == "microsoft.containerservice/managedclusters" and r.get("id")
    ]
    if not clusters:
        skipped("cluster.json", "the managed group holds no cluster, or its resources could not be read")
        return
    read(
        "cluster.json", lambda: [az_rest(runner, "get", f"{c}?api-version={AKS_API}") or {} for c in clusters]
    )


def collect_scripts(runner: Runner, managed_group: str, read) -> None:
    def logs() -> str:
        listed = (
            az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.Resources/deploymentScripts?api-version={SCRIPTS_API}",
            )
            or {}
        )
        return "\n".join(
            f"== {script.get('name', '')}\n"
            + (
                (
                    (az_rest(runner, "get", f"{script['id']}/logs?api-version={SCRIPTS_API}") or {}).get(
                        "properties"
                    )
                    or {}
                ).get("log")
                or ""
            )
            for script in listed.get("value") or []
        )

    read("deployment-script.log", logs)


def _run_collect(args, runner, http, prompt) -> int:
    result = collect(runner, args.subscription, args.application, args.resource_group, Path(args.out_dir))
    print_result(result, args.json)
    return 0


# ---------------------------------------------------------------------------
# cleanup: delete the application after its logs are saved, and say what stays.

# cli/cloud-installer/src/server/estate/protected-store.ts names the container; the template names the account.
PROTECTED_STORE_PREFIX = "stvdprot"
PROTECTED_STORE_CONTAINER = "audit-worm"
STORAGE_API = "2023-05-01"


def protected_store(runner: Runner, managed_group: str, now: datetime) -> dict | None:
    """The write-once store the delete leaves behind, and the last day its lock can hold a record."""
    try:
        listed = (
            az_rest(
                runner,
                "get",
                f"{managed_group}/providers/Microsoft.Storage/storageAccounts?api-version={STORAGE_API}",
            )
            or {}
        )
    except CliError as error:
        return {
            "what": f"The managed resource group {managed_group.rsplit('/', 1)[-1]} may keep a protected store: "
            f"its storage accounts could not be read ({redact(str(error))}), so whether it is locked is unknown.",
            "until": "",
        }
    store = next(
        (a for a in listed.get("value") or [] if (a.get("name") or "").startswith(PROTECTED_STORE_PREFIX)),
        None,
    )
    if not store:
        return None
    unknown = False
    try:
        policy = (
            az_rest(
                runner,
                "get",
                f"{store['id']}/blobServices/default/containers/{PROTECTED_STORE_CONTAINER}/immutabilityPolicies/default?api-version={STORAGE_API}",
            )
            or {}
        )
    except CliError as error:
        # The installer makes the container after the template makes the account, so an install that
        # failed in between has a store with no container and nothing locked.
        policy, unknown = {}, not not_found(error)
    props = policy.get("properties") or {}
    days = props.get("immutabilityPeriodSinceCreationInDays")
    # The newest record is written no later than now, so its lock ends no later than this.
    until = (now + timedelta(days=days)).date().isoformat() if props.get("state") == "Locked" and days else ""
    return {
        "what": f"Protected store {store['name']} in {managed_group.rsplit('/', 1)[-1]}, with its managed resource group. "
        "It keeps purchase, spend and audit records, and Azure refuses to delete it while a record is locked."
        + (" Its lock could not be read, so how long it holds is unknown." if unknown else ""),
        "until": until,
    }


def cleanup(runner: Runner, subscription: str, application: str, resource_group: str, zip_dir: Path,
            yes: bool = False, now: datetime | None = None) -> dict:  # fmt: skip
    app_id = application_ref(subscription, application, resource_group)
    name = app_id.rstrip("/").rsplit("/", 1)[-1]
    result: dict = {"application_id": app_id, "deleted": False, "remains": [], "next": []}
    # The whole name, so a zip of `studio-dev` never counts as the logs of `studio`.
    saved = re.compile(rf"vibedata-install-{re.escape(name)}-\d{{8}}T\d{{6}}Z\.zip")
    if not any(saved.fullmatch(p.name) for p in Path(zip_dir).expanduser().glob("vibedata-install-*.zip")):
        return {**result, "error": "Run collect first."}
    try:
        app = az_json(runner, ["managedapp", "show", "--ids", app_id]) or {}
    except CliError as error:
        if not_found(error):
            return {
                **result,
                "error": f"No application {name} in {app_id.split('/')[4]}: it may be gone already.",
            }
        return {**result, "error": f"Could not read application {name}: {redact(str(error))}"}
    props = app_properties(app)
    value = {k: (v or {}).get("value") for k, v in (props.get("parameters") or {}).items()}
    managed_group = props.get("managedResourceGroupId", "")
    store = (
        protected_store(runner, managed_group, now or datetime.now(timezone.utc)) if managed_group else None
    )
    remains = [store] if store else []
    remains.append(
        {
            "what": f"Resource group {app_id.split('/')[4]}. Delete it yourself after the application is gone.",
            "until": "",
        }
    )
    if value.get("customerKey"):
        remains.append({"what": "Your Key Vault, the key and both identities.", "until": ""})
    if value.get("networkIdentityId"):
        remains.append({"what": f"The network identity {value['networkIdentityId']}.", "until": ""})
    if value.get("subnetId"):
        gateway = ["--gateway-subnet", value["gatewaySubnetId"]] if value.get("gatewaySubnetId") else []
        result["next"] = [
            cmd("python3", str(Path(__file__).resolve()), "prepare", "--item", "leftover-network-rules",
                "--subscription", subscription, "--location", app.get("location", ""), "--app-name", name,
                "--resource-group", app_id.split("/")[4], "--subnet", value["subnetId"], *gateway)
        ]  # fmt: skip
    result["remains"] = remains
    if not yes:
        return {**result, "note": "Nothing was deleted. Run again with --yes after the user approves."}
    try:
        delete_application(runner, app_id)
    except CliError as error:
        return {**result, "error": f"Azure refused the delete: {redact(str(error))}"}
    return {
        **result,
        "deleted": True,
        "note": "Azure deletes it in the background. `status` shows not_found when it is gone.",
    }


def _run_cleanup(args, runner, http, prompt) -> int:
    result = cleanup(
        runner, args.subscription, args.application, args.resource_group, Path(args.out_dir), args.yes
    )
    print_result(result, args.json)
    return 2 if "error" in result else 0


def print_result(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2))
        return
    for key, value in result.items():
        print(f"{key}: {value if not isinstance(value, (dict, list)) else json.dumps(value)}")


def main(
    argv: list[str] | None = None,
    runner: Runner | None = None,
    http: Http | None = None,
    prompt=None,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    args.argv = argv
    runner = runner or subprocess_runner
    http = http or urllib_http
    handler = COMMANDS.get(args.command)
    if handler is None:
        print(f"{args.command} is not built yet.", file=sys.stderr)
        return 2
    try:
        args.subscription = subscription_id(runner, args.subscription)
    except CliError as error:
        print(f"Could not find subscription {args.subscription}: {redact(str(error))}")
        return 2
    return handler(args, runner, http, prompt)


GUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def subscription_id(runner: Runner, subscription: str) -> str:
    """The subscription's id. Every Azure id and the derived group names are built from it, never from its name."""
    if GUID.match(subscription):
        return subscription
    return az_json(runner, ["account", "show", "--subscription", subscription])["id"]


COMMANDS: dict = {
    "find": _run_find,
    "options": _run_options,
    "prepare": _run_prepare,
    "review": _run_review,
    "handoff": _run_handoff,
    "create": _run_create,
    "status": _run_status,
    "watch": _run_watch,
    "collect": _run_collect,
    "cleanup": _run_cleanup,
}


if __name__ == "__main__":
    sys.exit(main())
