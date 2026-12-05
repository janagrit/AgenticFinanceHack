(async () => {
  const [records, history] = await Promise.all([TripwireStore.getRecords(), TripwireStore.getHistory()]);
  document.getElementById("stat").textContent =
    `${(records.vendors || []).length} vendors on file · ${history.length} invoices remembered`;
})();
