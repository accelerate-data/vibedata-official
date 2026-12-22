"""Whose move a failed install is: the customer's, nobody's (try again), or Vibedata support's.

Repair helps only when the cause is fixed or was temporary, so the class decides what the skill offers.
"""

from __future__ import annotations

import re

# Azure error codes a customer or their Azure admin fixes.
CUSTOMER = {
    "QuotaExceeded": "A quota in the region is too small.",
    "RequestDisallowedByPolicy": "An Azure Policy refused a resource.",
    "AuthorizationFailed": "An identity is missing a role.",
    "MissingSubscriptionRegistration": "A resource provider is not registered.",
    "MarketplacePurchaseEligibilityFailed": "The subscription may not buy this Marketplace offer.",
    "ResourcePurchaseValidationFailed": "The subscription may not buy this Marketplace offer.",
}
# Azure error codes that pass on their own.
TEMPORARY = {
    "TooManyRequests",
    "InternalServerError",
    "ServiceUnavailable",
    "GatewayTimeout",
    "RetryableError",
}
QUOTA_TEXT = re.compile(r"quota", re.IGNORECASE)
# Azure can send a full Container Instances quota as ServiceUnavailable, which reads as temporary. The
# message is what tells it apart (deploy/marketplace/azure/FINDINGS.md: each failed run holds 4 cores).
CONTAINER_QUOTA_TEXT = re.compile(r"container group quota", re.IGNORECASE)
CONTAINER_QUOTA_REASON = (
    "The Container Instances quota (StandardCores) in the region is full. Each failed run holds 4 cores "
    "until its application is deleted."
)
# The Cloud Installer's own failure lines, as its runner log prints them.
OUTBOUND_TEXT = re.compile(r"outbound rules block ([^;\n]+)")
FENCE_TEXT = re.compile(
    r"(allow-frontdoor-origin|deny-internet-origin): cannot create already existing resource"
)

WHO = {
    "customer": "You or your Azure admin. Fix the cause, then run Repair.",
    "temporary": "Nobody. Azure had a passing problem: run Repair.",
    "unknown": "Vibedata support. Send them the zip.",
}


def error_codes(data: object) -> list[str]:
    """Every error `code` in an Azure answer, at any depth, in order, without repeats."""
    found: list[str] = []

    def walk(value: object, in_error: bool) -> None:
        if isinstance(value, dict):
            code = value.get("code")
            if in_error and isinstance(code, str) and code not in found:
                found.append(code)
            for key, child in value.items():
                walk(child, in_error or key in ("error", "details"))
        elif isinstance(value, list):
            for child in value:
                walk(child, in_error)

    walk(data, False)
    return found


def classify(codes: list[str], messages: list[str]) -> tuple[str, str]:
    for code in codes:
        if code in CUSTOMER:
            return "customer", f"{CUSTOMER[code]} ({code})"
    if any(CONTAINER_QUOTA_TEXT.search(m) for m in messages):
        return "customer", CONTAINER_QUOTA_REASON
    if blocked := next((m for m in map(OUTBOUND_TEXT.search, messages) if m), None):
        return "customer", (
            f"The subnet's outbound rules block {blocked.group(1).strip()}. "
            "A network admin allows outbound HTTPS to them."
        )
    if any(FENCE_TEXT.search(m) for m in messages):
        return "unknown", (
            "The subnet's security group still holds the Vibedata fence rules of an earlier installation, "
            "and this installer could not take them over."
        )
    if "OperationNotAllowed" in codes and any(QUOTA_TEXT.search(m) for m in messages):
        return "customer", "A quota in the region is too small. (OperationNotAllowed)"
    for code in codes:
        if code in TEMPORARY:
            return "temporary", f"Azure answered {code}, which passes on its own."
    named = ", ".join(codes) if codes else "no error code"
    return "unknown", f"The logs show {named}; the cause needs Vibedata support."
