# AP Agent: multi-entity accounts payable with Claude

An agent that works an accounts payable inbox for a group with entities in the Netherlands, Germany, Italy and Spain. It reads supplier invoices, matches them to vendors, purchase orders and goods receipts, catches duplicates, checks the VAT treatment, and produces an approval-ready payment proposal with a full audit trail.

It is built on one principle: **the model reasons, the rules decide.** Claude plans the work, investigates exceptions and writes the note to the approver. Deterministic code does every calculation and sets every decision. Nothing in this repo can post a journal or release a payment.

All data is synthetic. Company names, VAT numbers and amounts are invented.

## What it catches

The demo inbox has 14 invoices, each built to test a specific control:

| # | Scenario | Result | Control |
|---|---|---|---|
| 01 | Clean NL domestic, 3-way match | Ready | - |
| 02 | Clean DE domestic services | Ready | - |
| 03 | IT supplier to NL entity, reverse charge applied | Ready | VAT treatment |
| 04 | IT supplier charged 22% Italian VAT to DE entity | On hold | VAT treatment |
| 05 | Booked invoice resubmitted with number reformatted (`POS 2026/0950`) | On hold | Duplicate |
| 06 | 12 laptops invoiced, 10 received | On hold | 3-way match |
| 07 | Unit price 9% above PO | On hold | 2-way match |
| 08 | Supplier not in vendor master | On hold | Vendor match |
| 09 | VAT amount does not equal net x rate | On hold | VAT arithmetic |
| 10 | Known vendor name, VAT ID not matching master (fraud signal) | On hold | Vendor match, VAT ID |
| 11 | Cross-border, zero VAT, no reverse-charge wording | Review | VAT treatment |
| 12 | UK supplier charged 20% UK VAT to ES entity | On hold | VAT treatment |
| 13 | Clean but EUR 57k | Ready, routed to CFO | Approval matrix |
| 14 | Non-PO invoice at ES reduced rate | Review | PO policy, rate eligibility |

## Architecture

```
data/inbox/*.pdf
      |
      v
 extract  ── Claude (PDF -> validated JSON)  or offline text parser
      |
      v
 checks   ── entity + vendor match ── 2-way / 3-way PO match ── duplicates ── VAT (ID, arithmetic, treatment)
      |
      v
 routing  ── PASS / WARN / FAIL -> READY / NEEDS_REVIEW / ON_HOLD, approver from matrix
      |
      v
 output/  ── exceptions_report.md, payment_proposal.csv, audit_log.jsonl
```

The same tools are exposed three ways:

- **Batch agent** (`ap_agent/agent.py`): a Claude tool-use loop that works the whole inbox. Run it on a schedule.
- **MCP server** (`mcp_server.py`): the same tools for Claude Code or any MCP client, for interactive work on exceptions.
- **Offline pipeline** (`--offline`): rules only, no API key. This is what CI runs.
- **Web dashboard** (`ap_agent/web.py`): start a run (rules only or Claude agent) and watch it live; open each invoice's checks, the agent's note, extracted data, PDF and audit trail; approve, reject or request info (approve is only possible on invoices the rules marked ready, and every action is logged); and ask the agent questions in a chat that has read-only tools (`ap_agent/chat.py`), so it can explain but never change a decision. Standard library only.

## Controls

These are enforced in code, not in the prompt:

- **The agent cannot change a decision.** `finalize_invoice` recomputes every check from the stored extraction. The agent can escalate a clean invoice to review, but cannot clear a FAIL.
- **The agent never passes numbers into the checks.** Tools take a file name, so figures come from the extraction, not from model output.
- **Nothing is skipped.** Any invoice the agent did not finalize is decided by the rules and flagged for review.
- **No posting, no payment.** The output is a proposal with status `PENDING_APPROVAL`.
- **Audit trail.** Every extraction (with the PDF's SHA-256), tool call and decision is appended to `audit_log.jsonl` with run ID, timestamp and actor (`rules`, `mcp` or `agent:<model>`).
- **Inbox sandbox.** Tools only read files inside the inbox folder.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python scripts/generate_data.py

# Rules only, no API key
python -m ap_agent.cli run --offline

# Claude agent
cp .env.example .env   # add your key
source .env
python -m ap_agent.cli run
python -m ap_agent.cli run --claude-extract   # Claude also reads the PDFs

# Web dashboard at http://127.0.0.1:8770
python -m ap_agent.cli ui

pytest -q
```

Use with Claude Code:

```bash
claude mcp add ap-agent -- python /absolute/path/to/mcp_server.py
```

Then ask Claude Code to work the inbox or investigate a specific invoice.

Schedule: see `crontab.example` (weekdays 07:30 Zurich time). CI: `.github/workflows/ci.yml` runs data generation, tests and an offline run on every push.

## VAT logic

For a purchase invoice received by an EU entity:

- **Domestic:** rate must be valid for the country. Standard rate passes. A reduced or zero rate goes to review, because eligibility depends on what was supplied.
- **Intra-EU B2B:** no VAT should be charged. If the supplier charged VAT, the invoice goes on hold, with instructions to request a credit note and a corrected invoice. Zero VAT without reverse-charge or exemption wording goes to review. The buyer's VAT ID must be on the invoice.
- **Non-EU supplier:** foreign VAT charged to an EU entity goes on hold, because it is not deductible in the entity's return.
- **Always:** VAT ID format per country, and lines x qty = net, net x rate = VAT, net + VAT = gross, within EUR 0.02.

### Known limitations

- Rates are a config table (`ap_agent/checks/vat.py`), last reviewed 2026-11. They must be maintained.
- VAT IDs are format-checked only. Production needs a VIES lookup.
- One VAT rate per invoice. Mixed-rate invoices need line-level VAT.
- General B2B place-of-supply rule only. Special cases (immovable property, events, transport, distance sales) are out of scope.
- The 3-way match does not net off quantities already invoiced against the same PO line.
- Single currency (EUR). FX would need a rate source and a tolerance policy.
- The offline extractor only reads the demo PDF layout. Real invoices need `--claude-extract`.

## Project layout

```
ap_agent/
  agent.py         Claude tool-use loop + system prompt
  tools.py         tool specs and handlers shared by the agent and MCP
  pipeline.py      Session: extract -> check -> finalize, audit logging
  extract.py       Claude and offline extractors -> pydantic Invoice
  checks/          matching.py, duplicates.py, vat.py
  routing.py       decision + approval matrix
  report.py        exceptions report + payment proposal
  config.py        tolerances, thresholds, model
mcp_server.py      MCP server (stdio)
scripts/generate_data.py   synthetic entities, vendors, POs, receipts, invoice PDFs
tests/             scenario tests, VAT unit tests, agent-loop tests with a fake client
```
