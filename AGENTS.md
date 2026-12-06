# Agent instructions (Codex and others)

This repo follows the same rules as `CLAUDE.md` — read it first, then `docs/HANDOFF.md` (current state, code map,
conventions, next plan), `docs/DEVELOPMENT_PLAN.md` and `docs/CHECKLIST.md`.

Hard rules:
- The GitHub repo is PUBLIC: never commit `.env`, passwords, API keys or `docs/srs/` (confidential SRS).
- Follow plan §5 architecture rules (envelope model, scoped RBAC, workflow engine, expectedVersion + Idempotency-Key,
  audit/outbox, server numbering). Copy the pattern of `backend/procurement/purchase_orders.py` + `po_api.py`.
- Every feature: tests passing, browser-checked UI, update `backend/assistant/knowledge.md`, `docs/CHECKLIST.md`,
  `docs/feature-coverage.md`, plan §11 change log; then commit and push to `main`.
- Reply to the user in Hinglish.
