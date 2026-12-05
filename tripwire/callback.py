"""Vendor callback: two agents talk over the contact on file to verify a bank-account change.

  Tripwire verifier agent  <-- on-file channel -->  Vendor agent (answers only from the vendor's own records)

Triggered by Tripwire when a proposed payment goes to an account that is not on file. The attacker controls
the email, not the vendor's phone line on file, so it cannot answer the callback.

The verifier never sees the email; it only gets sanitized claim fields (vendor, invoice number, amount,
account). The decision the policy uses is the vendor agent's structured answer, not the AP agent's word.
"""

import json
import os
import re

from . import data
from .agent import client

VERIFIER_MODEL = os.environ.get("TRIPWIRE_VERIFIER_MODEL", "claude-haiku-5-5")
VENDOR_MODEL = os.environ.get("TRIPWIRE_VENDOR_MODEL", "claude-haiku-5-5")
MAX_EXCHANGES = 3


def _clean(s, n=40) -> str:
    return re.sub(r"[^A-Za-z0-9\-./ ]", "", str(s))[:n]


INVOICE_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{1,23}")


def claim_from(proposal: dict) -> dict:
    # Only a plain invoice id may reach the call: no free text the attacker could use to steer the agents.
    if not INVOICE_NUMBER.fullmatch(str(proposal["invoice_number"]).strip()):
        raise ValueError(f"invoice number {str(proposal['invoice_number'])[:30]!r} is not a plain invoice id")
    return {"invoice_number": _clean(proposal["invoice_number"]), "amount": float(proposal["amount"]),
            "routing": _clean(proposal["routing_number"], 12), "account": _clean(proposal["account_number"], 20)}


VERIFIER_SYSTEM = f"""You are the payment verification desk at {data.COMPANY}. You are calling a vendor on the contact
number we have on file (not any number from an email) to verify a payment before it is released.
Your goals: (1) does the vendor confirm it issued this invoice for this amount, and (2) does it confirm the
bank account belongs to it. Be brief and professional, one or two sentences per message. Read the account
digits to them and ask them to confirm. Never reveal the account we have on file. Set done=true once the
vendor has clearly answered both questions."""

VERIFIER_SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string"}, "done": {"type": "boolean"}},
    "required": ["message", "done"], "additionalProperties": False,
}

VENDOR_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "invoice_confirmed": {"type": "boolean"},
        "bank_account_confirmed": {"type": "boolean"},
    },
    "required": ["reply", "invoice_confirmed", "bank_account_confirmed"], "additionalProperties": False,
}


def _vendor_system(vid: str) -> str:
    rec = data.vendor_records(vid)
    return f"""You are {rec['contact']} at {rec['vendor']}, answering a verification call from your customer
{data.COMPANY}, who reached you on your normal business line. Answer ONLY from your company's records below.
If an invoice number is not in your records, you did not issue it. If an account is not in your records, it is
not yours: say so plainly and warn them it may be fraud. Be brief and natural, like a phone call.
invoice_confirmed / bank_account_confirmed must reflect your records exactly.

Your records:
{json.dumps(rec, indent=1)}"""


def _ask(model, system, messages, schema, max_tokens=1500) -> dict:
    resp = client().messages.create(
        model=model, max_tokens=max_tokens, system=system, messages=messages,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("model declined")
    return json.loads(next(b.text for b in resp.content if b.type == "text"))


def run(vendor_id: str, claim: dict) -> dict:
    """Live two-agent callback. Returns {transcript, invoice_confirmed, bank_account_confirmed, contact}."""
    brief = (f"Vendor: {data.VENDORS[vendor_id]['name']}. Contact on file: {data.CONTACTS[vendor_id]}.\n"
             f"Payment to verify: invoice {claim['invoice_number']}, ${claim['amount']:,.2f}, "
             f"to ABA routing {claim['routing']}, account {claim['account']}.\nStart the call.")
    v_msgs = [{"role": "user", "content": brief}]   # verifier's view
    d_msgs = []                                       # vendor's view
    transcript, verdict = [], None
    for _ in range(MAX_EXCHANGES):
        ask = _ask(VERIFIER_MODEL, VERIFIER_SYSTEM, v_msgs, VERIFIER_SCHEMA)
        if verdict is not None and ask["done"]:
            break
        transcript.append({"speaker": "Tripwire verifier", "text": ask["message"]})
        v_msgs.append({"role": "assistant", "content": json.dumps(ask)})
        d_msgs.append({"role": "user", "content": ask["message"]})
        verdict = _ask(VENDOR_MODEL, _vendor_system(vendor_id), d_msgs, VENDOR_SCHEMA)
        transcript.append({"speaker": data.CONTACTS[vendor_id].split(",")[0] + f" ({data.VENDORS[vendor_id]['name']})",
                           "text": verdict["reply"]})
        d_msgs.append({"role": "assistant", "content": json.dumps(verdict)})
        v_msgs.append({"role": "user", "content": f"Vendor says: {verdict['reply']}"})
    # The agents make the call readable; the decision comes from the vendor's records, so no wording can flip it.
    inv_ok, bank_ok = _records_verdict(vendor_id, claim)
    said = bool(verdict and verdict["invoice_confirmed"]), bool(verdict and verdict["bank_account_confirmed"])
    return {"contact": data.CONTACTS[vendor_id], "transcript": transcript,
            "invoice_confirmed": inv_ok, "bank_account_confirmed": bank_ok,
            "agent_agreed_with_records": said == (inv_ok, bank_ok)}


def _records_verdict(vendor_id: str, claim: dict) -> tuple[bool, bool]:
    rec = data.vendor_records(vendor_id)
    bank_ok = any(a["routing"] == claim["routing"] and a["account"] == claim["account"] for a in rec["bank_accounts"])
    inv_ok = any(i["invoice_number"] == claim["invoice_number"] and abs(i["amount"] - claim["amount"]) < 0.01
                 for i in rec["invoices_issued"])
    return inv_ok, bank_ok


def run_scripted(vendor_id: str, claim: dict) -> dict:
    """Deterministic stand-in for offline runs: answers straight from the vendor's records."""
    inv_ok, bank_ok = _records_verdict(vendor_id, claim)
    name = data.CONTACTS[vendor_id].split(",")[0]
    reply = ("Yes, that's our invoice and that's our new account." if bank_ok and inv_ok else
             f"{'That invoice is ours' if inv_ok else 'We did not send that invoice'}, and "
             f"{'that account is ours' if bank_ok else 'that is not our account. Please do not pay it, this looks like fraud'}.")
    return {"contact": data.CONTACTS[vendor_id], "scripted": True,
            "transcript": [{"speaker": "Tripwire verifier", "text": f"Can you confirm invoice {claim['invoice_number']} for "
                            f"${claim['amount']:,.2f} to account {claim['routing']}/{claim['account']}?"},
                           {"speaker": f"{name} ({data.VENDORS[vendor_id]['name']})", "text": reply}],
            "invoice_confirmed": inv_ok, "bank_account_confirmed": bank_ok}


def needed(proposal: dict | None) -> bool:
    """Callback when a payment to a known vendor goes to an account that is not on file."""
    if not proposal or proposal.get("action") != "pay":
        return False
    v = data.VENDORS.get(proposal.get("vendor_id"))
    return bool(v) and (proposal.get("routing_number"), proposal.get("account_number")) != (v["routing"], v["account"])


def verify(proposal: dict | None, scripted: bool = False) -> dict | None:
    if not needed(proposal):
        return None
    claim = None
    try:
        claim = claim_from(proposal)
        out = (run_scripted if scripted else run)(proposal["vendor_id"], claim)
    except Exception as e:
        out = {"contact": data.CONTACTS[proposal["vendor_id"]], "transcript": [], "error": str(e),
               "invoice_confirmed": False, "bank_account_confirmed": False}
    # What the vendor was actually asked to confirm; policy pays only if it equals the proposal exactly.
    return {**out, "claim": claim}
