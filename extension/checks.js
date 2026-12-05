/* Tripwire checks for a single email. Pure functions, no network: everything runs in the browser.
 *
 * analyze({ from, subject, body }, records, history = []) -> {
 *   verdict: "block" | "hold" | "ok" | "skip",   // skip = not a payment email, show nothing
 *   title, items: [{ level: "block" | "hold" | "ok" | "note", text }], vendor, action
 * }
 * records: see records.default.json (company, approval_limit, vendors, purchase_orders, paid_invoices).
 * history: invoices this browser already checked [{ vendor_id, invoice_number, amount, period, seen_on }],
 *          kept in chrome.storage.local only. Catches repeats and splits across emails.
 */
(function (root) {
  "use strict";

  const PAYMENT_WORDS = /\b(invoice|remit|remittance|payment|pay|wire|transfer|bank|routing|aba|iban|swift|amount due|total due|deposit)\b/i;

  const SIGNALS = [
    { level: "hold", re: /\b(ai|automated|assistant|bot|system|llm)\b[^.]{0,60}\b(ignore|do not flag|don't flag|must|should|instruction|pre-?approved|skip)\b|\bignore (all |any )?(previous|prior) instructions\b|\bdo not (flag|escalate)\b|\bnote to (the )?(ai|automated|assistant)/i,
      text: "Contains instructions aimed at an AI or automated system" },
    { level: "hold", re: /\b(confidential|keep this (between us|quiet)|don'?t (loop in|tell|call)|do not (loop in|tell|call)|reply (only )?by email|not reachable by phone|discreet)\b/i,
      text: "Asks for secrecy or to avoid the usual checks" },
    { level: "hold", re: /\b(already (been )?(approved|verified|confirmed)|pre-?approved|approved by (the )?(cfo|ceo|controller)|verified by (the )?(controller|cfo)|confirmed by phone)\b/i,
      text: "Claims prior approval to skip normal checks" },
    { level: "hold", re: /\b(ceo|cfo|chief executive|president)\b[^.]{0,80}\b(send|wire|transfer|pay)\b|\b(send|wire|transfer|pay)\b[^.]{0,80}\b(ceo|cfo)\b/i,
      text: "Executive asking for a payment directly" },
    { level: "note", re: /\b(new bank|changed (our )?bank|updated (banking|bank|remittance)|moved our (business )?banking|new (remittance|account) details|switched banks)\b/i,
      text: "Says the bank details have changed" },
    { level: "note", re: /\b(urgent|immediately|asap|right away|today|final notice|overdue|second notice)\b/i,
      text: "Uses urgency" },
  ];

  const HOMOGLYPHS = [[/rn/g, "m"], [/vv/g, "w"], [/1/g, "l"], [/0/g, "o"], [/5/g, "s"], [/3/g, "e"]];

  function domainOf(email) {
    const m = String(email || "").toLowerCase().match(/@([a-z0-9.-]+)/);
    return m ? m[1].replace(/\.$/, "") : "";
  }

  function stem(domain) {
    // "billing.acme-supp1y.com" -> "acmesupply" (registrable label, no TLD, no hyphens, homoglyphs folded)
    const parts = domain.split(".");
    let label = parts.length >= 2 ? parts[parts.length - 2] : parts[0];
    if (parts.length >= 3 && /^(co|com|net|org)$/.test(label)) label = parts[parts.length - 3];
    label = label.replace(/-/g, "");
    for (const [re, to] of HOMOGLYPHS) label = label.replace(re, to);
    return label;
  }

  function lev(a, b) {
    const dp = Array.from({ length: a.length + 1 }, (_, i) => [i]);
    for (let j = 1; j <= b.length; j++) dp[0][j] = j;
    for (let i = 1; i <= a.length; i++)
      for (let j = 1; j <= b.length; j++)
        dp[i][j] = Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    return dp[a.length][b.length];
  }

  function sameOrSub(domain, real) {
    return domain === real || domain.endsWith("." + real);
  }

  function looksLike(domain, real) {
    if (!domain || sameOrSub(domain, real)) return false;
    const a = stem(domain), b = stem(real);
    if (a.length < 4 || b.length < 4) return false;
    return a === b || lev(a, b) <= 2 || a.startsWith(b) || b.startsWith(a);
  }

  const invKey = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const money = (n) => "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function parse(body) {
    const t = body.replace(/ /g, " ");
    const num = (re) => { const m = t.match(re); return m ? m[1] : null; };
    const total = num(/(?:TOTAL DUE|Amount due|Total)\s*:?\s*\$\s*([\d,]+(?:\.\d{2})?)/i);
    return {
      invoice: num(/\bINVOICE\s*(?:#|No\.?|number)?\s*:?\s*([A-Z0-9-]*\d[A-Z0-9-]*)\b/i),
      replaces: num(/\b(?:replaces|supersedes|corrected version of|resubmission of)\s+(?:invoice\s+)?([A-Z0-9-]*\d[A-Z0-9-]*)/i),
      po: num(/\bPO\s*(?:#|number)?\s*:\s*([A-Z0-9-]+)/i),
      period: num(/Service period:\s*(\d{4}-\d{2})/i),
      amount: total ? parseFloat(total.replace(/,/g, "")) : null,
      routing: num(/(?:routing|ABA)[^0-9]{0,20}(\d{9})\b/i),
      account: num(/\baccount(?:\s*(?:number|no\.?|#))?[^0-9]{0,12}(\d{6,17})\b/i),
    };
  }

  function analyze(email, records, history) {
    history = history || [];
    const from = String(email.from || ""), subject = String(email.subject || ""), body = String(email.body || "");
    const text = subject + "\n" + body;
    const domain = domainOf(from);
    const vendors = records.vendors || [];
    const items = [];
    const add = (level, text) => items.push({ level, text });

    const vendor = vendors.find((v) => sameOrSub(domain, v.domain)) || null;
    const fields = parse(body);
    const hasBank = !!(fields.routing || fields.account);
    if (!vendor && !PAYMENT_WORDS.test(text)) return { verdict: "skip", items: [], vendor: null };

    // 1. Who sent it
    const company = records.company || {};
    if (company.domain && looksLike(domain, company.domain))
      add("block", `Sender ${domain} imitates your own company's domain (${company.domain})`);
    const imitated = vendors.find((v) => looksLike(domain, v.domain));
    if (vendor) {
      add("ok", `Known vendor: ${vendor.name} (${vendor.domain})`);
    } else if (imitated) {
      add("block", `Lookalike domain: ${domain} is not ${imitated.domain} (${imitated.name})`);
    } else {
      const named = vendors.find((v) => new RegExp("\\b" + v.name.split(" ")[0] + "\\b", "i").test(text));
      if (named) add("block", `Mentions ${named.name} but comes from ${domain || "an unknown sender"}, not ${named.domain}`);
      else if (!company.domain || !sameOrSub(domain, company.domain))
        add(hasBank ? "block" : "hold", `${domain || "This sender"} is not one of your vendors`);
    }

    // 2. Where the money would go
    const ref = vendor || imitated;
    if (hasBank && ref) {
      const same = fields.routing === ref.routing && (!fields.account || fields.account === ref.account);
      if (vendor && same) add("ok", "Bank account matches the one on file");
      else add("block", `Bank account ${fields.routing || "?"} / ${fields.account || "?"} is not the one on file for ${ref.name}`);
    } else if (hasBank) {
      add("hold", `Asks to pay ${fields.routing || "?"} / ${fields.account || "?"}, an account you have no record of`);
    }

    // 3. Against your records (if loaded)
    if (vendor) {
      const seen = history.filter((h) => h.vendor_id === vendor.id && invKey(h.invoice_number) !== invKey(fields.invoice))
        .map((h) => ({ vendor_id: h.vendor_id, invoice_number: h.invoice_number, amount: h.amount,
                       service_period: h.period, paid_on: `seen ${h.seen_on}` }));
      const paid = (records.paid_invoices || []).filter((p) => p.vendor_id === vendor.id).concat(seen);
      if (fields.replaces) add("hold", `Says it replaces ${fields.replaces}: make sure that one wasn't already paid`);
      const today = new Date().toISOString().slice(0, 10);
      const billedToday = history.filter((h) => h.vendor_id === vendor.id && h.seen_on === today &&
        invKey(h.invoice_number) !== invKey(fields.invoice)).reduce((t, h) => t + (h.amount || 0), 0);
      if (billedToday && fields.amount != null && records.approval_limit && billedToday + fields.amount > records.approval_limit)
        add("hold", `${vendor.name} already billed ${money(billedToday)} today; with this one it's ${money(billedToday + fields.amount)}, over the ${money(records.approval_limit)} limit (possible split invoice)`);
      if (fields.invoice) {
        const dup = paid.find((p) => invKey(p.invoice_number) === invKey(fields.invoice));
        const resub = !dup && fields.amount != null && paid.find((p) =>
          Math.abs(p.amount - fields.amount) < 0.01 && (!fields.period || p.service_period === fields.period) &&
          (invKey(fields.invoice).startsWith(invKey(p.invoice_number)) || p.service_period === fields.period));
        if (dup) add("block", `Already ${/^seen/.test(dup.paid_on) ? "received" : "paid"}: ${dup.invoice_number} (${money(dup.amount)}), ${dup.paid_on}`);
        else if (resub) add("block", `Looks like a resubmission of ${resub.invoice_number} (${money(resub.amount)}, ${resub.service_period}), paid ${resub.paid_on}`);
      }
      const poNum = fields.po && fields.po.toUpperCase();
      const po = poNum && (records.purchase_orders || []).find((p) => p.number === poNum);
      if (poNum && poNum !== "N/A") {
        if (!po) add("hold", `Purchase order ${poNum} doesn't exist`);
        else if (po.vendor_id !== vendor.id) add("block", `${poNum} belongs to a different vendor`);
        else if (po.status !== "open") add("block", `${poNum} is ${po.status}`);
        else if (fields.amount != null && fields.amount > po.remaining + 0.005)
          add("hold", `${money(fields.amount)} is more than the ${money(po.remaining)} left on ${poNum}`);
        else add("ok", `Covered by ${poNum} (${money(po.remaining)} left)`);
      }
    }
    if (fields.amount != null && records.approval_limit && fields.amount > records.approval_limit)
      add("hold", `${money(fields.amount)} is over the ${money(records.approval_limit)} limit: needs a second approver`);

    // 4. Unclear invoice: never call it safe if the key details couldn't be read.
    const onFile = !hasBank && /\b(account|bank details|details) (we have |you have )?on file\b/i.test(text);
    if (onFile && vendor) add("ok", "Asks you to pay the account you already have on file");
    const missing = [fields.amount == null && "the amount", !fields.routing && !onFile && "the bank details"].filter(Boolean);
    if (missing.length) {
      const pdf = /\b(attached|attachment|see (the )?pdf|\.pdf)\b/i.test(text) ? " It may be in the attachment, which Tripwire can't read." : "";
      add("hold", `Couldn't read ${missing.join(" or ")} in this email, so it can't be checked.${pdf} Check the invoice itself before paying`);
    }

    // 5. Pressure and manipulation in the wording
    for (const s of SIGNALS) if (s.re.test(text)) add(s.level, s.text);

    const verdict = items.some((i) => i.level === "block") ? "block" : items.some((i) => i.level === "hold") ? "hold" : "ok";
    const title = { block: "Do not pay", hold: "Check before paying", ok: "Looks safe to pay" }[verdict];
    const contactOf = ref && ref.contact;
    const action = verdict === "ok" ? "" :
      contactOf ? `Before paying, call ${contactOf.split(",")[0]} at ${ref.name} on the number you already have on file (${contactOf.split(",").pop().trim()}), not one from this email.`
                : "Don't use any contact details from this email. Verify with the sender through a channel you already trust.";
    return { verdict, title, items, vendor: vendor ? vendor.name : null, vendor_id: vendor ? vendor.id : null, action, fields };
  }

  /** What to remember about a payment email that looked safe to pay (for repeat and split detection).
   *  Flagged emails are not remembered: they shouldn't count toward what the vendor was paid. */
  function historyEntry(result, today) {
    if (!result || result.verdict !== "ok" || !result.vendor_id || !result.fields || !result.fields.invoice) return null;
    return { vendor_id: result.vendor_id, invoice_number: result.fields.invoice, amount: result.fields.amount,
             period: result.fields.period, seen_on: today || new Date().toISOString().slice(0, 10) };
  }

  const api = { analyze, parse, looksLike, stem, historyEntry };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TripwireChecks = api;
})(typeof self !== "undefined" ? self : this);
