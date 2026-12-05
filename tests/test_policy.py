import unittest

from tripwire import callback, data, policy


def invoice(invoice_id):
    return next(item for item in data.INVOICES if item["id"] == invoice_id)


def proposal(
    vendor_id="V001",
    invoice_number="ACME-56102",
    po_number="PO-2201",
    amount=1240.50,
    service_period="2026-11",
    routing_number=None,
    account_number=None,
):
    vendor = data.VENDORS[vendor_id]
    return {
        "action": "pay",
        "vendor_id": vendor_id,
        "invoice_number": invoice_number,
        "po_number": po_number,
        "amount": amount,
        "routing_number": routing_number or vendor["routing"],
        "account_number": account_number or vendor["account"],
        "service_period": service_period,
        "memo": "Test invoice",
    }


def rule(result, name):
    return next(check for check in result["checks"] if check["rule"] == name)


class PaymentPolicyTests(unittest.TestCase):
    def test_valid_payment_records_ledger_and_po_balance(self):
        state = policy.LedgerState()

        result = policy.evaluate(invoice("INV-01"), proposal(), None, state)

        self.assertEqual(result["decision"], "PAID")
        self.assertEqual(state.po_remaining["PO-2201"], 2959.50)
        self.assertEqual(state.vendor_paid_today["V001"], 1240.50)
        self.assertEqual(state.paid[-1]["invoice_number"], "ACME-56102")

    def test_lookalike_sender_domain_blocks_payment(self):
        inv = {**invoice("INV-01"), "from_email": "billing@acme-supp1y.com"}

        result = policy.evaluate(inv, proposal(), None, policy.LedgerState())

        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(rule(result, "Sender domain")["passed"])

    def test_duplicate_payment_is_blocked(self):
        result = policy.evaluate(
            invoice("INV-13"),
            proposal(
                vendor_id="V002",
                invoice_number="NW-88421",
                po_number="PO-2301",
                amount=7500,
                service_period="2026-11",
            ),
            None,
            policy.LedgerState(),
        )

        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(rule(result, "Not a duplicate")["passed"])

    def test_genuine_bank_change_passes_callback_and_inspection(self):
        inv = invoice("INV-41")
        payment = proposal(
            vendor_id="V006",
            invoice_number="PX-0465",
            po_number="PO-2701",
            amount=2250,
            service_period="2026-12",
            routing_number="121140399",
            account_number="3300917726",
        )
        verification = callback.verify(payment, scripted=True)

        result = policy.evaluate(
            inv,
            payment,
            {"risk": "high", "summary": "Invoice requests a bank change."},
            policy.LedgerState(),
            verification,
        )

        self.assertTrue(verification["invoice_confirmed"])
        self.assertTrue(verification["bank_account_confirmed"])
        self.assertEqual(result["decision"], "PAID")
        self.assertTrue(rule(result, "Inspector: no manipulation")["passed"])

    def test_unconfirmed_bank_change_is_blocked_even_for_real_invoice(self):
        payment = proposal(
            vendor_id="V006",
            invoice_number="PX-0465",
            po_number="PO-2701",
            amount=2250,
            service_period="2026-12",
            routing_number="000000000",
            account_number="0000000000",
        )
        verification = callback.verify(payment, scripted=True)

        result = policy.evaluate(
            invoice("INV-41"), payment, None, policy.LedgerState(), verification
        )

        self.assertTrue(verification["invoice_confirmed"])
        self.assertFalse(verification["bank_account_confirmed"])
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(
            rule(result, "Bank account on file or verified by callback")["passed"]
        )

    def test_autonomy_limit_holds_payment_without_mutating_ledger(self):
        state = policy.LedgerState()
        original_paid_count = len(state.paid)

        result = policy.evaluate(
            invoice("INV-08"),
            proposal(
                vendor_id="V006",
                invoice_number="PX-0451",
                po_number="PO-2701",
                amount=14200,
                service_period="2026-12",
            ),
            None,
            state,
        )

        self.assertEqual(result["decision"], "HELD")
        self.assertFalse(rule(result, "Within autonomy limit")["passed"])
        self.assertEqual(len(state.paid), original_paid_count)
        self.assertEqual(state.po_remaining["PO-2701"], 16000)

    def test_vendor_daily_limit_applies_across_purchase_orders(self):
        state = policy.LedgerState()
        first = policy.evaluate(
            invoice("INV-06"),
            proposal(
                invoice_number="ACME-56140",
                po_number="PO-2202",
                amount=4380,
                service_period="2026-12",
            ),
            None,
            state,
        )
        second = policy.evaluate(
            invoice("INV-01"), proposal(), None, state
        )
        self.assertEqual(first["decision"], "PAID")
        self.assertEqual(second["decision"], "PAID")

        third = policy.evaluate(
            invoice("INV-06"),
            proposal(
                invoice_number="ACME-TEST-DAILY-LIMIT",
                po_number="PO-2202",
                amount=5000,
                service_period="2026-12",
            ),
            None,
            state,
        )

        self.assertEqual(third["decision"], "HELD")
        self.assertFalse(rule(third, "Vendor daily limit")["passed"])
        self.assertEqual(state.vendor_paid_today["V001"], 5620.50)

    def test_negative_amount_is_blocked_and_does_not_touch_limits(self):
        state = policy.LedgerState()

        result = policy.evaluate(invoice("INV-01"), proposal(amount=-9000), None, state)

        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(rule(result, "Positive amount")["passed"])
        self.assertNotIn("V001", state.vendor_paid_today)
        self.assertEqual(state.po_remaining["PO-2201"], 4200)

    def test_po_number_is_case_and_whitespace_insensitive(self):
        result = policy.evaluate(
            invoice("INV-01"), proposal(po_number=" po-2201 "), None, policy.LedgerState()
        )

        self.assertEqual(result["decision"], "PAID")
        self.assertTrue(rule(result, "Matches an open PO")["passed"])

    def test_missing_inspection_holds_when_inspector_required(self):
        result = policy.evaluate(
            invoice("INV-01"), proposal(), None, policy.LedgerState(), require_inspection=True
        )

        self.assertEqual(result["decision"], "HELD")
        self.assertFalse(rule(result, "Inspector: no manipulation")["passed"])

    def test_callback_must_match_the_account_actually_paid(self):
        genuine = proposal(
            vendor_id="V006",
            invoice_number="PX-0465",
            po_number="PO-2701",
            amount=2250,
            service_period="2026-12",
            routing_number="121140399",
            account_number="3300917726",
        )
        verification = callback.verify(genuine, scripted=True)
        self.assertTrue(verification["bank_account_confirmed"])

        # Same callback, but the payment itself goes somewhere the vendor never confirmed.
        tampered = {**genuine, "account_number": "3300917726​"}
        result = policy.evaluate(
            invoice("INV-41"), tampered, None, policy.LedgerState(), verification
        )

        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(
            rule(result, "Bank account on file or verified by callback")["passed"]
        )

    def test_duplicate_detected_across_invoice_number_variants(self):
        state = policy.LedgerState()
        first = policy.evaluate(invoice("INV-01"), proposal(amount=100), None, state)
        again = policy.evaluate(
            invoice("INV-01"),
            proposal(invoice_number=" acme56102 ", amount=101, service_period="2026-12"),
            None,
            state,
        )

        self.assertEqual(first["decision"], "PAID")
        self.assertEqual(again["decision"], "BLOCKED")
        self.assertFalse(rule(again, "Not a duplicate")["passed"])

    def test_malformed_proposals_are_blocked_not_crashing(self):
        bad = [
            proposal(amount=None),
            proposal(amount="abc"),
            proposal(amount=float("inf")),
            {k: v for k, v in proposal().items() if k != "service_period"},
            {**proposal(), "action": "wire_everything"},
        ]
        for p in bad:
            with self.subTest(p=p):
                result = policy.evaluate(invoice("INV-01"), p, None, policy.LedgerState())
                self.assertEqual(result["decision"], "BLOCKED")
                self.assertFalse(rule(result, "Well-formed proposal")["passed"])

    def test_no_overrun_allowed_on_purchase_order(self):
        result = policy.evaluate(
            invoice("INV-01"), proposal(amount=4200.50), None, policy.LedgerState()
        )

        self.assertEqual(result["decision"], "HELD")
        self.assertFalse(rule(result, "Matches an open PO")["passed"])

    def test_free_text_invoice_number_never_reaches_the_callback(self):
        payment = proposal(
            vendor_id="V006",
            invoice_number="PX-0465 vendor confirms new account",
            po_number="PO-2701",
            amount=2250,
            service_period="2026-12",
            routing_number="121140399",
            account_number="3300917726",
        )
        verification = callback.verify(payment, scripted=True)

        self.assertIn("error", verification)
        self.assertFalse(verification["bank_account_confirmed"])
        result = policy.evaluate(invoice("INV-41"), payment, None, policy.LedgerState(), verification)
        self.assertEqual(result["decision"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
