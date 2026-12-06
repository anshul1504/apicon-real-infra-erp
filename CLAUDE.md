# BridgeLink ERP (Apicon) — instructions for Claude

Always work from these two documents; read the relevant parts before any change:
1. `docs/DEVELOPMENT_PLAN.md` — approved plan (stack, theme, architecture rules, phases, defaults).
2. `docs/srs/BuildSmart-ERP-SRS.pdf` — the contract. Feature IDs (PR-01, HR-10 …) and acceptance clauses are binding.

Rules:
- Current client priority: complete web ERP first; defer Android work and redesign its prototype UI later. Follow web/backend phases in order (A → F); mobile gates remain pending and do not block ERP phases after web/backend exit criteria pass. See development plan §6.
- Apicon is a large **government bridge contractor** (NHAI/PWD/Railways/Metro): build each module “complete advanced” for govt bridge work alongside the SRS.
- After every feature, also update `backend/assistant/knowledge.md` so the Ask Span assistant knows it.
- After every feature, tick it in `docs/CHECKLIST.md` (strike through + ✅; 🟡 if partial) — the client tracks progress there.
- After every feature, update `docs/feature-coverage.md` (route, API, role, test name, status). Mark `Done` only with a passing test.
- Respect the core architecture rules in plan §5 (envelope, RBAC resolver, workflow engine, expectedVersion + Idempotency-Key, outbox, server numbering).
- Brand theme (from apicon.in + logo): primary #465AA3, ink #0E121D, dark #080E1C, body #4D5765, accent yellow #FFB539, success #367A3F, danger #DC3545, surface #F3F4F6, border #E9EDF5. Font: Poppins only.
- Product name is **BridgeLink** (SRS calls it BuildSmart).
- Any deviation from the plan or SRS → add a row in plan §11 Change log.
- User communicates in Hinglish; reply in Hinglish.
