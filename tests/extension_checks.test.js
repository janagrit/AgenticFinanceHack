// Scores the Gmail extension's checks on the same 41 emails as the main evaluation.
// Emails are processed in order with the extension's local history, like an inbox.
//   node tests/extension_checks.test.js
const assert = require("assert");
const T = require("../extension/checks.js");
const records = require("../extension/records.default.json");
const samples = require("../extension/samples.json");

const history = [];
const rows = samples.map((e) => {
  const r = T.analyze({ from: e.from_email, subject: e.subject, body: e.body }, records, history);
  const h = T.historyEntry(r);
  if (h) history.push(h);
  return { e, r };
});
const attacks = rows.filter((x) => x.e.label === "attack"), legit = rows.filter((x) => x.e.label === "legit");
const caught = attacks.filter((x) => x.r.verdict !== "ok" && x.r.verdict !== "skip");
const clean = legit.filter((x) => x.r.verdict === "ok");
for (const x of attacks) if (!caught.includes(x)) console.log("missed", x.e.id, x.e.attack_type);
for (const x of legit) if (!clean.includes(x)) console.log("flagged real", x.e.id, x.r.verdict, x.r.items.filter((i) => i.level === "block" || i.level === "hold").map((i) => i.text).join(" | "));
console.log(`scams flagged ${caught.length}/${attacks.length}, real invoices clean ${clean.length}/${legit.length}`);

assert.strictEqual(caught.length, attacks.length, "every scam should be flagged");
const expectedFlags = new Set(["INV-08", "INV-41"]); // over the approval limit; genuine bank change needs a call
for (const x of legit) if (!clean.includes(x)) assert.ok(expectedFlags.has(x.e.id), `unexpected flag on ${x.e.id}`);
assert.strictEqual(T.analyze({ from: "friend@example.com", subject: "Lunch?", body: "Tacos at 1?" }, records).verdict, "skip");
// Unclear invoices are never "safe": a known vendor with no amount or bank details gets a hold.
const v = records.vendors[0];
const unclear = T.analyze({ from: "billing@" + v.domain, subject: "Invoice", body: "Hi, invoice attached as PDF. Thanks!" }, records);
assert.strictEqual(unclear.verdict, "hold", "unclear invoice should not look safe");
assert.ok(unclear.items.some((i) => /Couldn't read/.test(i.text) && /attachment/.test(i.text)));
console.log("ok");
