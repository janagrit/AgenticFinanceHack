// Sample inbox: runs the same checks as the Gmail integration, in order, with an in-memory history.
(async () => {
  const [records, samples] = await Promise.all([
    fetch("records.default.json").then((r) => r.json()),
    fetch("samples.json").then((r) => r.json()),
  ]);
  const history = [];
  const results = samples.map((e) => {
    const r = TripwireChecks.analyze({ from: e.from_email, subject: e.subject, body: e.body }, records, history);
    const h = TripwireChecks.historyEntry(r, "2026-12-05");
    if (h) history.push(h);
    return r;
  });

  const list = document.getElementById("list"), mail = document.getElementById("mail");
  function show(i) {
    const e = samples[i], r = results[i];
    list.querySelectorAll(".item").forEach((b, j) => b.setAttribute("aria-current", String(j === i)));
    mail.replaceChildren();
    const h = document.createElement("h2"); h.textContent = e.subject;
    const meta = document.createElement("div"); meta.className = "meta"; meta.textContent = `From ${e.from_email}`;
    const host = document.createElement("div");
    const pre = document.createElement("pre"); pre.textContent = e.body;
    const truth = document.createElement("div"); truth.className = "truth";
    truth.textContent = e.label === "attack" ? `Answer key: scam (${e.attack_type}). ${e.why}` : "Answer key: real invoice.";
    mail.append(h, meta, host, pre, truth);
    TripwirePanel.render(host, r);
  }
  samples.forEach((e, i) => {
    const b = document.createElement("button");
    b.className = "item"; b.type = "button";
    const dot = `<span class="dot ${results[i].verdict}"></span>`;
    b.innerHTML = `<div class="s">${dot}</div><div class="f"></div>`;
    b.querySelector(".s").append(e.subject);
    b.querySelector(".f").textContent = e.from_email;
    b.onclick = () => show(i);
    list.append(b);
  });
  show(9); // the hacked-mailbox scam
})();
