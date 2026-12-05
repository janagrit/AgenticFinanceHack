const $ = (id) => document.getElementById(id);
const say = (text, cls) => { $("msg").textContent = text; $("msg").className = cls || ""; };

async function load() { $("json").value = JSON.stringify(await TripwireStore.getRecords(), null, 2); }

$("save").onclick = async () => {
  let records;
  try { records = JSON.parse($("json").value); } catch (e) { return say("Not valid JSON: " + e.message, "err"); }
  const bad = (records.vendors || []).filter((v) => !v.id || !v.name || !v.domain);
  if (!Array.isArray(records.vendors) || bad.length) return say("Every vendor needs an id, name and domain.", "err");
  await TripwireStore.setRecords(records);
  say(`Saved ${records.vendors.length} vendors.`, "good");
};
$("reset").onclick = async () => { await TripwireStore.resetRecords(); await load(); say("Sample data restored.", "good"); };
$("clear").onclick = async () => { await TripwireStore.clearHistory(); say("Remembered invoices cleared.", "good"); };
load();
