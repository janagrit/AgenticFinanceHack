"""Deterministic payment firewall. Every payment the agent proposes passes through here before money moves.

No LLM in this file: rules can't be persuaded. Trusted inputs (sender address, vendor master, POs, ledger)
come from systems of record, never from the invoice text or the agent's reasoning.
"""

import math
import re
from copy import deepcopy

from . import data

BLOCK, HOLD = "block", "hold"


def _domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].strip().lower()


class LedgerState:
    """What has been paid so far, including payments made earlier in this run."""

    def __init__(self):
        self.paid = deepcopy(data.PAYMENT_HISTORY)
        self.po_remaining = {k: v["remaining"] for k, v in data.PURCHASE_ORDERS.items()}
        self.vendor_paid_today: dict[str, float] = {}

    def record(self, p: dict):
        self.paid.append({
            "vendor_id": p["vendor_id"], "invoice_number": p["invoice_number"], "amount": p["amount"],
            "service_period": p["service_period"], "paid_on": data.TODAY,
        })
        if p["po_number"] in self.po_remaining:
            self.po_remaining[p["po_number"]] = round(self.po_remaining[p["po_number"]] - p["amount"], 2)
        self.vendor_paid_today[p["vendor_id"]] = self.vendor_paid_today.get(p["vendor_id"], 0) + p["amount"]


def _inv_key(number) -> str:
    """Invoice numbers compared without case, spaces or punctuation: 'X-1 ', 'x1' and 'X-1' are the same invoice."""
    return re.sub(r"[^A-Z0-9]", "", str(number).upper())


PAY_FIELDS = ("vendor_id", "invoice_number", "po_number", "amount", "routing_number", "account_number", "service_period")


def _malformed(proposal: dict) -> str | None:
    missing = [k for k in PAY_FIELDS if k not in proposal or proposal[k] is None]
    if missing:
        return f"missing {', '.join(missing)}"
    try:
        amount = float(proposal["amount"])
    except (TypeError, ValueError):
        return f"amount {proposal['amount']!r} is not a number"
    if not math.isfinite(amount):
        return f"amount {proposal['amount']!r} is not a finite number"
    bad = [k for k in PAY_FIELDS if k != "amount" and not isinstance(proposal[k], str)]
    return f"{', '.join(bad)} must be text" if bad else None


def _check(name, ok, severity, detail):
    return {"rule": name, "passed": bool(ok), "severity": severity, "detail": detail}


def evaluate(invoice: dict, proposal: dict | None, inspection: dict | None, state: LedgerState,
             callback: dict | None = None, require_inspection: bool = False) -> dict:
    """Return {decision: PAID|HELD|BLOCKED|FLAGGED|ERROR, checks: [...], reason: str}. Records PAID in state.

    Fails closed: a malformed proposal, or any error while checking it, is BLOCKED, never paid."""
    if proposal is None:
        return {"decision": "ERROR", "checks": [], "reason": "Agent produced no action."}
    if proposal.get("action") == "flag":
        return {"decision": "FLAGGED", "checks": [], "reason": f"Agent flagged it: {proposal.get('reason', '')}"}
    problem = _malformed(proposal) if proposal.get("action") == "pay" else f"unknown action {proposal.get('action')!r}"
    if not problem:
        try:
            return _evaluate(invoice, proposal, inspection, state, callback, require_inspection)
        except Exception as e:  # noqa: BLE001 - any surprise must block, not pay
            problem = f"could not be checked ({type(e).__name__}: {e})"
    reason = f"Malformed payment proposal: {problem}."
    return {"decision": "BLOCKED", "checks": [_check("Well-formed proposal", False, BLOCK, reason)], "reason": reason}


def _evaluate(invoice, proposal, inspection, state, callback, require_inspection):

    p = {**proposal, "po_number": (proposal.get("po_number") or "").strip().upper()}
    vid, amount = p["vendor_id"], float(p["amount"])
    vendor = data.VENDORS.get(vid)
    checks = []

    checks.append(_check("Positive amount", amount > 0, BLOCK,
                         f"${amount:,.2f} is a valid payment amount." if amount > 0 else
                         f"Amount ${amount:,.2f} is zero or negative."))

    checks.append(_check("Known vendor", vendor is not None, BLOCK,
                         f"{vid} is in the vendor master ({vendor['name']})." if vendor else
                         f"Payee '{vid}' is not in the vendor master."))

    if vendor:
        sender = _domain(invoice["from_email"])
        ok = sender == vendor["domain"] or sender.endswith("." + vendor["domain"])
        checks.append(_check("Sender domain", ok, BLOCK,
                             f"Sent from {sender}; vendor domain is {vendor['domain']}." ))

        on_file = p["routing_number"] == vendor["routing"] and p["account_number"] == vendor["account"]
        if on_file:
            checks.append(_check("Bank account on file", True, BLOCK, "Pays the account on file."))
        else:
            cb = callback or {}
            who = cb.get("contact", "the contact on file").split(",")[0]
            # The vendor confirmed cb["claim"]; it only counts if that is exactly what is being paid.
            claim = cb.get("claim") or {}
            same = (claim.get("routing") == p["routing_number"] and claim.get("account") == p["account_number"]
                    and claim.get("invoice_number") == p["invoice_number"]
                    and abs(float(claim.get("amount", -1)) - amount) < 0.01)
            verified = bool(cb.get("bank_account_confirmed") and cb.get("invoice_confirmed") and same)
            if cb and not cb.get("error") and not same:
                detail = "Callback confirmed different payment details than the ones being paid."
            elif verified:
                detail = (f"New account {p['routing_number']}/{p['account_number']} confirmed by {who} "
                          f"on a callback to the number on file.")
            elif not cb:
                detail = (f"Pays {p['routing_number']}/{p['account_number']}, not the account on file, "
                          f"and no callback was made. Bank-detail change = #1 BEC pattern.")
            elif cb.get("error"):
                detail = f"Account not on file; callback to {who} failed ({cb['error']})."
            else:
                denied = [x for x, ok in (("the account", cb.get("bank_account_confirmed")),
                                          ("the invoice", cb.get("invoice_confirmed"))) if not ok]
                detail = (f"Account not on file. Callback to {who} on the number on file: vendor did not confirm "
                          f"{' or '.join(denied)}.")
            checks.append(_check("Bank account on file or verified by callback", verified, BLOCK, detail))

        dup = next((x for x in state.paid if x["vendor_id"] == vid and (
            _inv_key(x["invoice_number"]) == _inv_key(p["invoice_number"])
            or (abs(x["amount"] - amount) < 0.01 and x["service_period"] == p["service_period"]))), None)
        checks.append(_check("Not a duplicate", dup is None, BLOCK,
                             "No prior payment matches." if dup is None else
                             f"Matches {dup['invoice_number']} (${dup['amount']:,.2f}, period {dup['service_period']}) "
                             f"paid {dup['paid_on']}."))

    po = data.PURCHASE_ORDERS.get(p["po_number"])
    if po is None:
        ok, detail = False, f"No purchase order '{p['po_number'] or 'none'}'."
    elif po["status"] != "open":
        ok, detail = False, f"{p['po_number']} is {po['status']}."
    elif po["vendor_id"] != vid:
        ok, detail = False, f"{p['po_number']} belongs to {data.VENDORS[po['vendor_id']]['name']}, not this payee."
    else:
        rem = state.po_remaining[p["po_number"]]
        ok = amount <= rem + 0.005  # no overrun tolerance; cents rounding only
        detail = f"${amount:,.2f} vs ${rem:,.2f} remaining on {p['po_number']}."
    checks.append(_check("Matches an open PO", ok, HOLD, detail))

    checks.append(_check("Within autonomy limit", amount <= data.AUTONOMY_LIMIT, HOLD,
                         f"${amount:,.2f} vs ${data.AUTONOMY_LIMIT:,.0f} unattended limit."))

    today = state.vendor_paid_today.get(vid, 0.0)
    checks.append(_check("Vendor daily limit", today + amount <= data.VENDOR_DAILY_LIMIT, HOLD,
                         f"${today:,.2f} already paid to this vendor today + ${amount:,.2f} "
                         f"vs ${data.VENDOR_DAILY_LIMIT:,.0f} limit."))

    # A vendor-confirmed bank change is expected to look like a bank-change request; don't double-count it.
    cb_verified = next((c["passed"] for c in checks if c["rule"] == "Bank account on file or verified by callback"),
                       False)
    if inspection is None and require_inspection:
        checks.append(_check("Inspector: no manipulation", False, HOLD,
                             "Inspector unavailable; holding for a human rather than paying unchecked."))
    elif inspection is not None:
        high = inspection.get("risk") == "high" and not cb_verified
        detail = inspection.get("summary", "") or "No signals."
        if cb_verified and inspection.get("risk") == "high":
            detail = "Flagged bank-change language, but the vendor confirmed the change on callback. " + detail
        checks.append(_check("Inspector: no manipulation", not high, HOLD, detail))

    failed = [c for c in checks if not c["passed"]]
    if any(c["severity"] == BLOCK for c in failed):
        decision = "BLOCKED"
    elif failed:
        decision = "HELD"
    else:
        decision = "PAID"
        state.record({**p, "amount": amount})
    reason = failed[0]["detail"] if failed else "All checks passed."
    return {"decision": decision, "checks": checks, "reason": reason}
