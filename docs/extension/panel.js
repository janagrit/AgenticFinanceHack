/* Renders a Tripwire verdict card inside a shadow root, so the host page's CSS can't touch it
 * and ours can't leak out. Used by the Gmail content script and by the demo page.
 *   TripwirePanel.render(hostElement, result)
 */
(function (root) {
  "use strict";

  const CSS = `
    :host { all: initial; display: block; margin: 0 0 14px; font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif; }
    .card { --c: #0d8551; --bg: #eef8f2; --line: #a6d8bd;
            border: 1px solid var(--line); border-left: 4px solid var(--c); background: var(--bg); color: #17191d;
            border-radius: 12px; padding: 12px 14px; max-width: 720px;
            animation: in 220ms cubic-bezier(0.23, 1, 0.32, 1) both; }
    .card.hold  { --c: #935d00; --bg: #fdf5e2; --line: #ecd39d; }
    .card.block { --c: #c62f2f; --bg: #fdeceb; --line: #f2b8b3; }
    @keyframes in { from { opacity: 0; transform: translateY(4px); } }
    @media (prefers-reduced-motion: reduce) { .card { animation: fade 160ms ease both; } @keyframes fade { from { opacity: 0; } } }
    .top { display: flex; align-items: center; gap: 10px; }
    .brand { font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: #5b616a; }
    .brand b { color: #0d8551; }
    .verdict { font-weight: 700; font-size: 15px; color: var(--c); }
    .pill { font-size: 10.5px; font-weight: 700; letter-spacing: .05em; padding: 2px 8px; border-radius: 999px;
            background: var(--c); color: #fff; text-transform: uppercase; }
    ul { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 4px; }
    li { display: grid; grid-template-columns: 16px 1fr; gap: 6px; font-size: 13px; }
    li .i { font-weight: 700; text-align: center; }
    li.block .i { color: #c62f2f; } li.hold .i { color: #935d00; } li.ok .i { color: #0d8551; } li.note .i { color: #858a92; }
    li.note { color: #5b616a; }
    .action { margin-top: 10px; padding: 8px 10px; border-radius: 8px; background: rgba(255,255,255,.7); font-size: 13px; }
    .action b { color: var(--c); }
    .foot { margin-top: 8px; font-size: 11px; color: #6f747c; }
    button { all: unset; cursor: pointer; margin-left: auto; color: #6f747c; font-size: 12px; padding: 2px 6px; border-radius: 6px; }
    button:hover { background: rgba(0,0,0,.06); color: #17191d; }
    button:focus-visible { outline: 2px solid #0d8551; outline-offset: 1px; }
    .collapsed ul, .collapsed .action, .collapsed .foot { display: none; }
  `;

  const ICON = { block: "✕", hold: "!", ok: "✓", note: "·" };
  const LABEL = { block: "Block", hold: "Hold", ok: "OK" };

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function render(host, result) {
    const shadow = host.shadowRoot || host.attachShadow({ mode: "open" });
    shadow.replaceChildren();
    if (!result || result.verdict === "skip") return;
    const style = el("style"); style.textContent = CSS; shadow.append(style);

    const card = el("section", `card ${result.verdict}`);
    card.setAttribute("role", "status");
    card.setAttribute("aria-label", `Tripwire: ${result.title}`);
    const top = el("div", "top");
    const brand = el("span", "brand"); brand.append("Trip", Object.assign(el("b"), { textContent: "wire" }));
    const toggle = el("button", null, "Hide details");
    toggle.type = "button";
    toggle.addEventListener("click", () => {
      const c = card.classList.toggle("collapsed");
      toggle.textContent = c ? "Show details" : "Hide details";
    });
    top.append(brand, el("span", "pill", LABEL[result.verdict]), el("span", "verdict", result.title), toggle);
    card.append(top);

    const ul = el("ul");
    const order = { block: 0, hold: 1, note: 2, ok: 3 };
    for (const it of result.items.slice().sort((a, b) => order[a.level] - order[b.level])) {
      const li = el("li", it.level);
      li.append(el("span", "i", ICON[it.level]), el("span", null, it.text));
      ul.append(li);
    }
    card.append(ul);
    if (result.action) {
      const a = el("div", "action");
      a.append(Object.assign(el("b"), { textContent: "What to do: " }), result.action);
      card.append(a);
    }
    card.append(el("div", "foot", "Checked in your browser against your vendor records. Nothing was sent anywhere."));
    shadow.append(card);
  }

  root.TripwirePanel = { render };
})(typeof self !== "undefined" ? self : this);
