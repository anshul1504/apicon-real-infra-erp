# BridgeLink ERP — Apicon

Plan: [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md) · Checklist: [docs/CHECKLIST.md](docs/CHECKLIST.md) · Coverage: [docs/feature-coverage.md](docs/feature-coverage.md)

The client SRS (`docs/srs/`) is confidential and is not committed to this public repository.

## Run locally
```bash
# 1. Backend + Postgres + Redis (Docker Desktop must be running)
docker compose up -d db redis backend
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py seed_demo

# 2. Web ERP
cd web && npm install && npm run dev
```

| What | URL |
|---|---|
| Web ERP | http://localhost:5173 |
| Company QR landing | http://localhost:5173/q/APICON-MAIN |
| API docs (Swagger) | http://localhost:8000/api/docs |
| Django admin | http://localhost:8000/admin |

Demo users are created by `seed_demo` (local only): `eng.sky` (site engineer, SKY cable-stayed bridge), `pm.sky` (PM, SKY), `pm.met` (PM, MET viaduct), `store.sky`, `buyer`, `proc.approver`, `vendor.admin`, `accounts`, `mgmt`, `auditor`, `admin`, `superadmin`.
Passwords come from `DEMO_PASSWORD` / `SUPERADMIN_PASSWORD` in `backend/.env` (never commit `.env`); if `SUPERADMIN_PASSWORD` is unset a random one is printed once. Non-debug environments refuse to seed without `DEMO_PASSWORD`.

## Tests
```bash
docker compose exec backend pytest
```

## Android (Phase A shell)

Native app source and setup: [android/README.md](android/README.md).
Use Android Studio with JDK 17, or:

```sh
cd android
JAVA_HOME=/opt/homebrew/opt/openjdk@17 ANDROID_HOME="$HOME/Library/Android/sdk" ./gradlew assembleDebug testDebugUnitTest
```

Debug APK: `android/app/build/outputs/apk/debug/app-debug.apk`. Emulator connects to this Mac through `10.0.2.2`; start the backend and web servers above first. APK supports email/password + OTP, password recovery, authorised site selection, QR scan/manual code and an approval summary. Transaction actions currently open web ERP and require its own browser sign-in/site confirmation.

Current client priority: web ERP first. Android is deferred; this shell is a prototype whose UI will be redesigned later. Mobile offline drafts/sync, durable QR resume and production App Links verification remain pending; web/backend phases proceed after their own foundation gates pass.

## Web Phase A administration

- Organisation and company-profile download: `/settings/company`
- Users with dedicated create/read/edit/delete pages: `/settings/users`
- Role cards and permission matrix: `/settings/roles`, `/settings/permissions`
- Scoped assignments (also supports the existing roles tab): `/settings/assignments`
- Delegations, projects and sites: `/settings/delegations`, `/settings/projects`

Sign in with the correct email/password directly; email-code sign-in is optional and recovery uses OTP. Settings APIs enforce admin scope independently of navigation. Audited records are deactivated, closed or revoked by Delete; history is retained. Phase A's remaining work is tracked in the coverage document.

Web validation scripts (backend and web dev server running, local Chrome installed): `node scripts/check-settings.mjs`, `node scripts/check-auth-layout.mjs`, `node scripts/check-password-login.mjs` from `web/`.

Completed web Settings surfaces also include `/settings/items` (categories, UOM and conversions), `/settings/warehouses` (bins), `/settings/wbs`, `/settings/accounts` (foundation only), `/settings/approvals`, `/settings/numbering`, and `/settings/qr`. Each provides dedicated create/detail/edit/deactivate pages and scoped, versioned APIs. Approval edits publish a new route revision; existing requests retain their route. Numbers are never reset. QR revocation requires printing a replacement code. Personal profile/photo is available to all signed-in users at `/profile`.

Company documents are under Organisation → Documents. Request evidence is under Material Request → Attachments; upload/removal checks the owning record, current permissions and file version. PDF/images are supported in this increment; production malware scanning and other release hardening remain tracked separately.

After updating code, apply migrations (`docker compose exec backend python manage.py migrate`) and rebuild/restart the worker (`docker compose up -d --build worker`) for the overdue-approval reminder schedule. Overdue tasks create idempotent reminder events and remain pending until an authorised person decides them.

Additional browser checks from `web/`: `node scripts/check-foundation.mjs`, `node scripts/check-foundation-writes.mjs`, `node scripts/check-organisation.mjs`, `node scripts/check-qr-resume.mjs`, `node scripts/check-attachments.mjs`, `node scripts/check-profile.mjs`, `node scripts/check-form-audit.mjs`. Browser write tests mock responses; backend tests use the isolated test database. CI definition is `.github/workflows/erp-checks.yml`.
