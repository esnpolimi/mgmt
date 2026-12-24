# ESN Polimi Management - Technical System Overview

This document is the reference architectural view of the project.
Purpose: provide a clear technical baseline for development, maintenance, onboarding, and AI automation.

For the recommended technology onboarding sequence, see the root
[Newcomer learning path](../../NEWCOMER_LEARNING_PATH.md). The Docker-first local
setup is documented in the root [README](../../README.md); use
[Run backend and frontend without Docker](../../RUN_WITHOUT_DOCKER.md) only when
running the services directly on the host.

## 0. Development Workflow

All development work starts from a GitHub issue and follows this sequence:

1. Select an issue from the repository's [GitHub Issues](https://github.com/esnpolimi/mgmt/issues).
2. Assign the issue to yourself before beginning development.
3. Create a branch from the latest `development` branch using the format
   `<issue-number>-<short-name>`, with a lowercase abbreviated description.
   For example, issue `42` titled "Fix event subscription validation" uses
   `42-fix-event-subscription`.
4. Implement and test the change on that issue branch, then push it to GitHub.
5. Open a pull request from the issue branch to `development`, linking the issue.
6. Address review feedback and wait for the required checks to pass before merging.
7. After the PR is merged into `development`, delete the remote branch and its
   local copy when it is no longer needed.

The `staging` branch is used for manual testing after automatic checks pass.
Validated changes are promoted from `development` to `staging`, and then to
`main` for production.

### 0.1 AI-assisted development

The repository enables Ponytail for all GitHub Copilot Chat users through
[`.github/copilot-instructions.md`](../../.github/copilot-instructions.md).
The same rules are available as the local
[Ponytail skill](../../.github/skills/ponytail/SKILL.md), so supported
skill-capable agents can load the shared workflow from the repository.
Changes to these files apply to future sessions after the repository is pulled.

#### Graphify local code graph

[Graphify](https://github.com/Graphify-Labs/graphify) is an optional local
code-navigation tool. It adds no dependency to Django, React, Docker, or
production deployment.

Install the CLI in its isolated `uv` environment and register it with VS Code
Copilot Chat:

```powershell
uv tool install graphifyy
graphify vscode install
```

From the repository root, build or refresh the graph using code-only extraction:

```powershell
graphify extract . --code-only
```

Query it with `graphify query "<question>"`, `graphify path "<A>" "<B>"`, or
`graphify explain "<concept>"`. Code-only extraction parses source locally and
does not send documentation to a model. Do not use the full `/graphify` pipeline
unless documentation and other non-code files are intentionally in scope.

Share `graphify-out/graph.json`, `graphify-out/GRAPH_REPORT.md`, and
`graphify-out/graph.html` in Git so the team can query and browse the same graph.
After structural code changes, rebuild with `graphify extract . --code-only` and
`graphify cluster-only . --no-label`, then include updated outputs in the PR.
Only the regenerable cache, manifest, and machine-specific Graphify metadata are ignored.
`graphify-out/**` is generated, so it is excluded from SonarCloud in both
`.sonarcloud.properties` (automatic analysis) and `sonar-project.properties`.
The root [`.graphifyignore`](../../.graphifyignore) excludes local deployment
configuration, credentials, and logs from scans; review it before adding paths.

The GitHub Actions backend test workflow runs on every pull request targeting
the project's integration branches (`development`, `staging`, or `main`),
independently of the source branch. It also runs on every push to `development`.
The `backend-test` status check must be marked as required in the protection
rules for the relevant target branches to prevent merging a pull request while
the tests are failing.

## 1. Product Scope

The system covers ESN Polimi core processes:

- Erasmus and ESNer profile management
- onboarding with email verification
- event, list, subscription, and public-form management
- payments and reimbursements (fee, deposit, services)
- treasury operations (accounts, transactions, export)
- dynamic homepage content
- public WhatsApp registration with audit trail
- public wishlist collection with Board-only review and status tracking
- wishlist form sharing link and English public form interface
- per-event WhatsApp group link sharing with eligible subscribers (events module)
- coordination events (Evento di coordinamento): one Main List per ESN Milano Unità section, section chosen on the public form (events module)
- maintenance state management

Security maintenance:

- authentication and password-recovery endpoints are throttled using
  the client address forwarded through one trusted proxy (`NUM_PROXIES = 1`)
- server-provided HTML is never rendered by the frontend
- external WhatsApp links accept only HTTP(S) URLs
- treasury reads and exports are restricted to Board users
- spreadsheet exports neutralize formula-like cell values
- frontend dependency installation disables npm lifecycle scripts
- the backend container and test workflow install hash-verified Python packages
  from `requirements.lock.txt`. Only `docopt` and `mysqlclient` may build from
  source because Linux wheels are unavailable. After editing `requirements.txt`,
  regenerate the lock from `backend/` with
  `uv pip compile --universal --generate-hashes --no-annotate --python-version 3.11 requirements.txt -o requirements.lock.txt`.
  The source packages use the hash-pinned `setuptools` wheel in
  `requirements-build.lock.txt`, not a separately resolved build environment.
- frontend containers grant the unprivileged `node` user ownership of `/app` before installing dependencies
- frontend container builds copy only the application files required at runtime
- generated frontend bundles and Graphify outputs are excluded from SonarQube
  source analysis; the shared Graphify artifacts remain tracked in Git
- backend containers run as a non-root `app` user
- external Bootstrap stylesheets use Subresource Integrity
- the maintenance SSE endpoint accepts only `GET` requests

Reliability maintenance:

- URL path normalization ignores malformed percent-encoded paths instead of
  interrupting navigation
- web-vitals loading failures are handled without creating an unhandled promise

## 2. Architecture Snapshot

### 2.1 Backend

- framework: Django + Django REST Framework
- authentication: JWT (SimpleJWT access/refresh)
- database: MySQL (dev/prod), SQLite (test)
- pattern: modular monolith by application domain

### 2.2 Frontend

- stack: React 19 + Vite + MUI
- dependency installation: Node.js 22 with `npm ci` from the committed `frontend/package-lock.json`
- routing: SPA with protected routes
- API base URL:
  - local: http://localhost:8000/backend
  - prod: https://mgmt.esnpolimi.it/backend

### 2.3 External Integrations

- Google Drive API: form file upload + CSV audit append
- SumUp API: checkout, payment confirmation, webhook reconciliation
- SMTP: operational/transactional email delivery
- Sentry: error tracking in production
- OIDC provider: Dokuwiki integration

## 3. Domain Boundaries

| Module | Responsibilities | Logical Dependencies |
|---|---|---|
| users | auth, user/group management, special permissions | profiles |
| profiles | profiles, documents, email verification, search | users, events |
| events | events, lists, subscriptions, forms, payments | profiles, treasury |
| treasury | accounts, transactions, ESNcard, reimbursements | profiles, events, users |
| content | homepage content, WhatsApp config/register | users |
| maintenance | maintenance state and notifications | - |

## 4. Authorization Model

### 4.1 Groups

- Board
- Attivi
- Aspiranti

### 4.2 Custom User Flags

- can_manage_casse
- can_view_casse_import
- can_manage_content

### 4.3 Global Rules

1. Board has broad implicit privileges across most modules.
2. Attivi can operate in treasury areas based on endpoint permissions.
3. Aspiranti require explicit flags for extra capabilities.
4. A content manager is either Board or has `can_manage_content=true`.
5. Some endpoints enforce object-level permissions (owner/staff/Board).

## 5. API Surface Map

Common backend prefix: /backend/

Routing note:

- API prefixes are centralized in `backend/backend/urls.py` (`BACKEND_API_PREFIX`, `BACKEND_CONTENT_PREFIX`) to keep route declarations consistent and reduce duplication-driven regressions.

- users: /login/, /logout/, /api/token/*, /users/*, /groups/
- profiles: /erasmus_profiles/, /esner_profiles/, /profile/*, /document/*
- events: /events/, /event/*, /subscription/*, /event/*/form*, /sumup/webhook/
- treasury: /accounts/, /account/*, /transactions/, /transaction/*, /esncard_*
- content: /content/sections/*, /content/links/*, /content/whatsapp-*
- maintenance: /maintenance/status/, /maintenance/stream/

## 6. Critical Cross-Module Flows

1. onboarding ESNer: profiles + users
2. onboarding Erasmus: profiles
3. office subscription flow: events + treasury
4. public form subscription flow: events + profiles + treasury
5. SumUp online payment reconciliation: events + treasury
6. reimbursement flow (fee/deposit/services): treasury + events
7. ESNcard issuance/revocation flow: treasury + profiles
8. WhatsApp public registration flow: content + email + drive

Operational details are available in module documents 01-06.

## 7. Configuration and Environments

Primary settings files:

- backend/settings/base.py
- backend/settings/dev.py
- backend/settings/prod.py
- backend/settings/test.py

REST framework exception handling:

- custom handler `utils.exceptions.api_exception_handler` is configured in base and test settings to keep unknown-exception behavior aligned across runtime and CI tests

Primary sensitive variables:

- SECRET_KEY
- SIMPLE_JWT_SIGNING_KEY
- CORS_ALLOWED_ORIGINS
- EMAIL_HOST_PASSWORD
- DEV_EMAIL_RECIPIENT (development only; all outgoing emails are redirected here)
- GOOGLE_DRIVE_FOLDER_ID
- SUMUP_CLIENT_ID
- SUMUP_CLIENT_SECRET
- SUMUP_WEBHOOK_SECRET
- SUMUP_PAY_TO_EMAIL
- SUMUP_MERCHANT_CODE
- SUMUP_SANDBOX_CLIENT_ID
- SUMUP_SANDBOX_CLIENT_SECRET
- SUMUP_SANDBOX_API_KEY
- SUMUP_SANDBOX_WEBHOOK_SECRET
- SUMUP_SANDBOX_PAY_TO_EMAIL
- SUMUP_SANDBOX_MERCHANT_CODE
- SUMUP_API_BASE_URL (optional; defaults to `https://api.sumup.com`)
- SENTRY_DSN

The private deployment bundle can be recreated from the project root with
`.\create-mgmt-secret.ps1`, which is tracked at the repository root and included
in a normal clone. It copies only the two environment files, the Google
service-account key, and the private `base.py`, `dev.py`, and `prod.py` settings
into the matching `backend/` paths. Generated Python cache files are
intentionally excluded, and the generated `mgmt-secret/` folder is ignored by
Git.

SumUp is environment-isolated by `DJANGO_ENV`: development and test settings use
the sandbox credential prefix (`SUMUP_SANDBOX_*`), while production uses the live
prefix (`SUMUP_*`). The API host is shared by SumUp; the merchant account and
credentials select the environment. All backend token, checkout, and status
requests use `SUMUP_API_BASE_URL`, so development cannot accidentally fall back
to a live merchant configuration. Configure the SumUp webhook against the
environment-specific checkout account. Sandbox payments do not move real funds;
use SumUp's documented sandbox test cards, including the failure case where an
amount of `11` is intentionally declined.

In development, `backend/settings/dev.py` uses `utils.email_backend.DevelopmentEmailBackend`.
Set `DEV_EMAIL_RECIPIENT` in `.env.development` to the developer's address. Every email keeps
its original recipients in the `X-Original-Recipients` header and is delivered only to this
safe address. Production uses the normal SMTP backend and ignores this variable.

## 8. Observability and Audit

- backend file logging in production
- audit middleware for DB/action context
- Sentry with configurable tracing
- maintenance notification persisted in `maintenance_notification.json` by
  default; Docker Compose uses the `maintenance_state` volume

## 9. Technical Constraints and Invariants

1. Account balance consistency must be preserved on transaction create/update/delete.
2. Online payments and webhooks must be handled idempotently.
3. Permission constraints must not be bypassed at API level.
4. Dynamic event fields must respect the expected JSON schema.
5. External flows without profile (external subscribers) must always be handled in reimbursements.
6. ESNcard revocation must preserve the original emission transaction and register a dedicated refund transaction.
7. Subscription payment transactions are updated in place, never deleted and recreated, so `paid_at` keeps the original payment time.
8. An event WhatsApp group link is only revealed through the signed per-subscription token to eligible subscribers (see 03_EVENTS_MODULE.md 5.7).
9. Coordination events (`Event.is_coordination`, immutable after creation) have one Main List per `EventList.section`; capacity checks and auto-move route by `Subscription.section` through `_get_main_waiting_lists(..., section=...)`, never "the first Main List" (see 03_EVENTS_MODULE.md 5.9). The optional Lista Unica cap (`Event.lista_unica_full`) counts only section Main List subscribers; once reached, no new subscriptions and no entry into section Main Lists (5.10).

## 10. AI/Automation Notes

1. Always check `urls.py` for actual endpoints and avoid assuming legacy naming.
2. For payments, evaluate `events` and `treasury` logic together.
3. Do not assume `Subscription.profile` is always set.
4. In content, only Board and `can_manage_content` enable management actions.
5. Two distinct WhatsApp features exist: content `whatsapp-config`/`whatsapp-register` (association group registration) and events `enable_whatsapp_link` (per-event group invite). Do not conflate them.

## 11. Documentation Index

- 01_USERS_MODULE.md
- 02_PROFILES_MODULE.md
- 03_EVENTS_MODULE.md
- 04_TREASURY_MODULE.md
- 05_CONTENT_MODULE.md
- 06_INTEGRATION_E2E.md
- 07_MAINTENANCE_MODULE.md
- 08_LOG_ARCHIVE.md
- 09_DATABASE_ANONYMIZATION.md
- TEST_COVERAGE_REPORT.md

## 12. Canonical Code Pointers

This section lists the files to treat as source of truth when an agent must validate real behavior.

- backend routing root: backend/backend/urls.py
- users: backend/users/urls.py, backend/users/views.py, backend/users/serializers.py
- profiles: backend/profiles/urls.py, backend/profiles/views.py, backend/profiles/serializers.py
- events: backend/events/urls.py, backend/events/views.py, backend/events/serializers.py
- treasury: backend/treasury/urls.py, backend/treasury/views.py, backend/treasury/serializers.py
- content: backend/content/urls.py, backend/content/views.py, backend/content/serializers.py
- maintenance: backend/maintenance/urls.py, backend/maintenance/views.py

## 13. AI Reference Usage Rules

Operational rules for AI agents:

1. Use these documents as functional baseline, not as a replacement for code inspection.
2. If documentation and code differ, observed behavior in canonical files is authoritative.
3. Before payment/reimbursement changes, always verify both `events` and `treasury`.
4. Before authorization changes, verify both Django permissions and custom user flags.
5. Do not assume invariants that are not explicitly documented or verifiable in code.

## 14. Documentation Completeness Notes

Current coverage:

- core modules users, profiles, events, treasury, content: detailed
- maintenance module: detailed
- E2E integration baseline: present
- qualitative coverage: present

## 15. CI/CD and Production Deployment

Production release automation is managed by `.github/workflows/deploy-production.yml`.

Current flow:

1. trigger on push to `main`
2. semantic tag creation (`vMAJOR.MINOR.PATCH` with current project policy)
3. backend deploy branch update (`deploy-backend` from `backend/` subtree)
4. frontend build + deploy branch update (`deploy-frontend` from `frontend/build` subtree)
5. GitHub release generation with changelog
6. remote cPanel deploy via SSH (if secrets are configured)

Frontend CI runtime requirement:

- GitHub Actions frontend build uses Node.js 22 (required by Vite 7 / Rollup compatibility).

Guard behavior:

- the `deploy-cpanel` job confirms that both deploy branches are available.
- the cPanel server applies updates through its local pull deployment script, scheduled independently of GitHub Actions or run manually by an operator.

The cPanel pull deployment script runs from `/home/fazucrdl/mgmt.esnpolimi.it/deploy_local.sh` and updates the backend and frontend from their respective deploy branches before applying Django migrations, static files, checks, and the Passenger restart marker.

No GitHub Actions SSH secrets are required for cPanel deployment.

- `CPANEL_SSH_HOST` (origin server hostname or IP; not the Cloudflare-proxied public domain)
- `CPANEL_USERNAME`
- `CPANEL_SSH_KEY`
- `CPANEL_SSH_PORT` (optional)

Remote cPanel execution expects:

- `/home/fazucrdl/mgmt.esnpolimi.it/gitpull_backend.sh`
- `/home/fazucrdl/mgmt.esnpolimi.it/gitpull_frontend.sh`

Then backend post-deploy commands run automatically:

- `pip install -r requirements.txt`
- `python manage.py makemigrations --noinput`
- `python manage.py migrate --noinput`
- `python manage.py collectstatic --noinput`
- `python manage.py check`

Python app restart is performed at the end of the deploy via Passenger/cPanel convention:

- `touch $CPANEL_PYTHON_APP_ROOT/tmp/restart.txt`

If `CPANEL_PYTHON_APP_ROOT` is not configured, the workflow defaults to:

- `/home/fazucrdl/mgmt.esnpolimi.it/backend`

## 16. Recent Quality Hardening (2026-09-01)

- Sonar-driven low-risk fixes applied on events/treasury/frontend modules.
- Repeated literals reduced via shared constants in serializers and report generation.
- Exception logging improved in treasury report endpoints using `logger.exception(...)`.
- Frontend call-site mismatch fixed in event modal profile-fields ordering call.
- Added `frontend/.dockerignore` entries to prevent Docker build-context failures caused by local `node_modules` artifacts on Windows.
- Extended `logger.exception(...)` adoption in users/profiles/events exception paths for better diagnostics.
- Applied step-1 complexity refactor on events flows: extraction helpers in backend form-fields patch endpoint and frontend list accordion copy/render logic.
- Applied step-2 complexity refactor: `event_form_submit` decomposed into 5 focused helpers (submitter resolution, duplicate check, link uploads, capacity assignment, SumUp checkout), full backend test suite (373 tests) verified green.
- Applied step-3 complexity refactor: `subscription_detail` decomposed into focused helpers for reimbursement checks, PATCH payload normalization, auto-move response mapping, and DELETE transaction cleanup; events tests and full backend suite remain green.

## 17. Frontend Responsive Layout Maintenance (2026-11-25)

- Enabled MUI `responsiveFontSizes` in `frontend/src/index.jsx` and added global overflow/wrapping guards in `frontend/src/index.css` (`overflow-x: hidden` on `body`, `overflow-wrap: anywhere` on `.ql-editor`).
- Made shared modal containers (`frontend/src/utils/sharedStyles.jsx`), toast notifications (`Popup.jsx`), `Sidebar.jsx`, `CrudTable.jsx`, `ProfileSearch.jsx`, and `ReceiptFileUpload.jsx` responsive across mobile/tablet/desktop viewports.
- Added responsive grid/flex wrapping, horizontal table scroll containers (`MRT_Table` / `TableContainer`), `fullWidth` `DatePicker`s, and mobile-safe breakpoints across Home, Login/Auth, Forms (`ErasmusForm`, `ESNerForm`, `WhatsAppForm`, `Wishlist`, `EventForm`, `EventFormLogin`), Content (`ContentManager`, `WishlistSubmissions`), Profiles (`ErasmusProfiles`, `ESNersProfiles`, `ProfilesList`, `Profile`), Events (`EventsList`, `Event`, `EventListAccordions`, `EventModal`, `EditAnswersModal`, `SubscriptionModal`, `Reimburse*`, `PrintableLiberatorieModal`, `SharedListsSelector`), and Treasury (`TreasuryDashboard`, `AccountsList`, `TransactionsList`, `ReimbursementRequestsList`, `*Dash`, `TransactionAdd`, `TransactionModal`, `RecentAccountTransactionsModal`, `ReimburseRequestModal`).

## 18. Frontend Accessibility Compliance (WCAG 2.1/2.2 AA, 2026-11-25)

- Adopted native code-level WCAG 2.1/2.2 AA remediation (aligned with EN 301 549) instead of third-party overlay widgets, prioritizing Erasmus-facing public flows (`/erasmus_form`, `/whatsapp`, `/wishlist`, `/verify-email/*`, `/event/:id/form*`, `/event/:id/pay`, `/event/:id/whatsapp`).
- `frontend/src/App.jsx` & `frontend/src/index.css`: added per-route `document.title`, dynamic `document.documentElement.lang` (`en` for public Erasmus routes, `it` for Italian internal routes), polite route-change live announcements, skip-to-main-content link (`#main-content`), `:focus-visible` outlines, and `@media (prefers-reduced-motion: reduce)` handling.
- Shared components: added `role="status"` / `aria-live="polite"` in `Loader.jsx` and `StatusBanner.jsx` (including loading state), WCAG AA color contrast in `Popup.jsx` and `WhatsAppGroupCard.jsx` / `EventWhatsApp.jsx` (`#0e7a3d`), keyboard `Enter`/`Space` activation for hidden file inputs in `ReceiptFileUpload.jsx`, and `<nav>` / `aria-expanded` / `aria-label` semantics in `Sidebar.jsx` and `LogoutButton.jsx`.
- Forms and pages: added `<main>` landmarks, `<h1>`/`<h2>` heading hierarchy, `autoComplete` attributes, `type="tel"` phone inputs, explicit `<FormControl error>` + `<FormHelperText>` on `<Select>`s and required declarations, mismatched `labelId` fixes (`document-type-label`), focus-on-error summary banners (`ErasmusForm`, `ESNerForm`, `WhatsAppForm`, `EventForm`), and `aria-label` on icon-only controls.
# Operational jobs

Monthly log archiving is provided by the `archive_logs_to_drive` Django
management command. See [08_LOG_ARCHIVE.md](./08_LOG_ARCHIVE.md) for the Drive
folder structure and production crontab configuration.

Local database anonymization after importing a production dump is provided by
the `anonymize_db` Django management command. See
[09_DATABASE_ANONYMIZATION.md](./09_DATABASE_ANONYMIZATION.md) for usage,
safety guards, and anonymized fields.
