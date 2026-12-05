/* Gmail integration: when an email is open, check it and show the Tripwire card above its body.
 *
 * Gmail's markup isn't a public API, so these selectors are best-effort and may need updating:
 *   message container  .adn          sender  span.gD[email]
 *   message body       .a3s          subject h2.hP
 */
(function () {
  "use strict";
  const MARK = "data-tripwire";

  async function checkMessage(msg) {
    const bodyEl = msg.querySelector(".a3s");
    const senderEl = msg.querySelector("span.gD[email], span[email].gD, [email]");
    if (!bodyEl || !senderEl) return;
    const body = bodyEl.innerText || "";
    const sig = (senderEl.getAttribute("email") || "") + "|" + body.length;
    if (msg.getAttribute(MARK) === sig) return; // already checked this exact content
    msg.setAttribute(MARK, sig);

    const subject = (document.querySelector("h2.hP") || {}).innerText || "";
    const [records, history] = await Promise.all([TripwireStore.getRecords(), TripwireStore.getHistory()]);
    const result = TripwireChecks.analyze({ from: senderEl.getAttribute("email"), subject, body }, records, history);

    let host = msg.querySelector(":scope .tripwire-host");
    if (result.verdict === "skip") { if (host) host.remove(); return; }
    if (!host) {
      host = document.createElement("div");
      host.className = "tripwire-host";
      bodyEl.parentElement.insertBefore(host, bodyEl);
    }
    TripwirePanel.render(host, result);
    TripwireStore.remember(TripwireChecks.historyEntry(result));
  }

  let timer = null;
  function scan() {
    clearTimeout(timer);
    timer = setTimeout(() => document.querySelectorAll(".adn").forEach((m) => checkMessage(m).catch(() => {})), 250);
  }

  new MutationObserver(scan).observe(document.body, { childList: true, subtree: true });
  scan();
})();
