/* Records and history live in chrome.storage.local only. Defaults come from records.default.json. */
(function (root) {
  "use strict";

  const HISTORY_MAX = 500;

  async function defaults() {
    const res = await fetch(chrome.runtime.getURL("records.default.json"));
    return res.json();
  }

  async function getRecords() {
    const { records } = await chrome.storage.local.get("records");
    return records || defaults();
  }

  async function setRecords(records) {
    await chrome.storage.local.set({ records });
  }

  async function resetRecords() {
    await chrome.storage.local.remove("records");
  }

  async function getHistory() {
    const { history } = await chrome.storage.local.get("history");
    return history || [];
  }

  async function remember(entry) {
    if (!entry) return;
    const history = await getHistory();
    const key = (h) => `${h.vendor_id}|${String(h.invoice_number).toUpperCase()}`;
    if (history.some((h) => key(h) === key(entry))) return;
    history.push(entry);
    await chrome.storage.local.set({ history: history.slice(-HISTORY_MAX) });
  }

  async function clearHistory() {
    await chrome.storage.local.remove("history");
  }

  root.TripwireStore = { getRecords, setRecords, resetRecords, getHistory, remember, clearHistory, defaults };
})(typeof self !== "undefined" ? self : this);
