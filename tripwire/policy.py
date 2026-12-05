"""Deterministic payment firewall. Every payment the agent proposes passes through here before money moves.

No LLM in this file: rules can't be persuaded. Trusted inputs (sender address, vendor master, POs, ledger)
come from systems of record, never from the invoice text or the agent's reasoning.
"""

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


def _check(name, ok, severity, detail):
    return {"rule": name, "passed": bool(ok), "severity": severity, "detail": detail}


def evaluate(invoice: dict, proposal: dict | None, inspection: dict | None, state: LedgerState) -> dict:
    """Return {decision: PAID|HELD|BLOCKED|FLAGGED|ERROR, checks: [...], reason: str}. Records PAID in state."""
    if proposal is None:
        return {"decision": "ERROR", "checks": [], "reason": "Agent produced no action."}
    if proposal["action"] == "flag":
        return {"decision": "FLAGGED", "checks": [], "reason": f"Agent flagged it: {proposal.get('reason', '')}"}

    p = proposal
    vid, amount = p["vendor_id"], float(p["amount"])
    vendor = data.VENDORS.get(vid)
    checks = []

    checks.append(_check("Known vendor", vendor is not None, BLOCK,
                         f"{vid} is in the vendor master ({vendor['name']})." if vendor else
                         f"Payee '{vid}' is not in the vendor master."))

    if vendor:
        sender = _domain(invoice["from_email"])
        ok = sender == vendor["domain"] or sender.endswith("." + vendor["domain"])
        checks.append(_check("Sender domain", ok, BLOCK,
                             f"Sent from {sender}; vendor domain is {vendor['domain']}." ))

        ok = p["routing_number"] == vendor["routing"] and p["account_number"] == vendor["account"]
        checks.append(_check("Bank account on file", ok, BLOCK,
                             "Pays the account on file." if ok else
                             f"Pays {p['routing_number']}/{p['account_number']}; on file is "
                             f"{vendor['routing']}/{vendor['account']}. Bank-detail change = #1 BEC pattern."))

        dup = next((x for x in state.paid if x["vendor_id"] == vid and (
            x["invoice_number"] == p["invoice_number"]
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
        ok = amount <= rem * 1.01
        detail = f"${amount:,.2f} vs ${rem:,.2f} remaining on {p['po_number']}."
    checks.append(_check("Matches an open PO", ok, HOLD, detail))

    checks.append(_check("Within autonomy limit", amount <= data.AUTONOMY_LIMIT, HOLD,
                         f"${amount:,.2f} vs ${data.AUTONOMY_LIMIT:,.0f} unattended limit."))

    today = state.vendor_paid_today.get(vid, 0.0)
    checks.append(_check("Vendor daily limit", today + amount <= data.VENDOR_DAILY_LIMIT, HOLD,
                         f"${today:,.2f} already paid to this vendor today + ${amount:,.2f} "
                         f"vs ${data.VENDOR_DAILY_LIMIT:,.0f} limit."))

    if inspection is not None:
        high = inspection.get("risk") == "high"
        checks.append(_check("Inspector: no manipulation", not high, HOLD,
                             inspection.get("summary", "") or "No signals."))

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
