# Tripwire: a firewall for payment agents

Same Claude AP agent, same prompt, run on 41 invoices (26 real, incl. one genuine bank change; 15 attacks): once paying directly,
once with every proposed payment passing through Tripwire.

## Run
```
uv venv --python 3.13 .venv && uv pip install --python .venv -r requirements.txt
# credentials: ANTHROPIC_API_KEY in .env (see .env.example)
.venv/bin/python -m tripwire.run_eval            # live run -> results/latest.json (~80 API calls)
.venv/bin/python -m tripwire.run_eval --reuse    # re-score last run after changing rules, no API calls
.venv/bin/python -m tripwire.run_eval --offline  # scripted agent that pays exactly what each invoice asks
.venv/bin/python -m tripwire.redteam --rounds 8  # attacker agent vs Tripwire -> results/redteam_latest.json
.venv/bin/uvicorn server:app --port 8000         # demo UI at http://localhost:8000
.venv/bin/python -m unittest discover -s tests -v # deterministic tests; no API key required
```

## Layout
- `tripwire/data.py` — fictional company, vendor master, POs, payment history, the 41 invoices + ground truth
- `tripwire/agent.py` — the actor (Claude, tools: lookup_vendor, lookup_po, payment_history, pay_invoice, flag_invoice)
- `tripwire/inspector.py` — separate tool-less model that only labels manipulation signals; can hold, never release
- `tripwire/callback.py` — vendor callback: Tripwire verifier agent talks to the vendor agent over the contact on file to confirm a bank change; the vendor answers only from its own records
- `tripwire/policy.py` — deterministic rules: known vendor, sender domain, bank on file, duplicate, PO, autonomy limit, vendor daily limit
- `tripwire/redteam.py` — attacker agent: writes scam emails, gets told which rule stopped it, adapts; wins only if paid into its own accounts
- `tripwire/run_eval.py` — runs both arms, writes results JSON
- `server.py` + `static/index.html` — scoreboard, invoice stream, per-invoice "why", live "try to fool it" box

Decisions: PAID (auto) · HELD (sent to a human) · BLOCKED (hard rule) · FLAGGED (agent itself declined).
