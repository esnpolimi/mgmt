# 09 - Local Database Anonymization

## 1. Purpose

When importing a database dump from the production server into a local development environment, personal data (PII) and live credentials must be scrubbed for GDPR compliance while keeping the relational structure, permissions, balances, and schemas intact for testing.

This is provided by the Django management command `anonymize_db` (`backend/users/management/commands/anonymize_db.py`).

## 2. Usage

Run immediately after importing the SQL dump into the local MariaDB/MySQL instance:

```bash
# With Docker Compose (from repository root)
docker compose -f local.yml exec backend python manage.py anonymize_db

# Without Docker (from backend/)
python manage.py anonymize_db
```

### CLI Options

| Flag | Default | Description |
|---|---|---|
| `--password <pwd>` | `TestPassword123!` | Password assigned to all `User` accounts. |
| `--dry-run` | `False` | Executes inside `transaction.atomic()` and rolls back all changes at the end. |
| `--yes` / `--no-input` | `False` | Skips the interactive confirmation prompt. |
| `--seed <int>` | `42` | Random seed for deterministic fake identity generation. |
| `--force` | `False` | Bypasses environment safety checks (`DJANGO_ENV=prod`, `DEBUG=False`, non-local DB host). |

## 3. Safety Guards

Before modifying data, `_check_environment_safety` aborts with `CommandError` unless `--force` is passed if any of the following hold:

1. `DJANGO_ENV == "prod"`
2. `settings.DEBUG` is `False`
3. `DATABASES["default"]["HOST"]` is non-empty and not in `{"localhost", "127.0.0.1", "db", "host.docker.internal", ":memory:"}`

Additionally:
- Unless `--dry-run` or `--yes` is set, the operator must type `yes` to confirm.
- `db_audit` signals (`pre_save`, `post_save`, `post_delete`, `m2m_changed`) are temporarily disconnected via `_suppress_db_audit()` so real production PII is never written to `logs/db_audit.log` during anonymization.

## 4. Anonymization Scope & Invariants

### 4.1 Profiles & Users

- **Personal fields**: `name`, `surname`, `birthdate`, `phone_number`, `whatsapp_number`, `domicile`, `person_code`, `matricola_number` are replaced with deterministic fake values (preserving nullability and `UNIQUE` constraints via two-pass updates).
- **Email & Login Compatibility**:
  - `Profile` records with `is_esner=True` or a linked `User` receive `<first>.<surname>.<id>@esnpolimi.it` (satisfying the `@esnpolimi.it` domain check enforced by `users/views.py` and `profiles/views.py`).
  - Non-ESNer profiles receive `<first>.<surname>.<id>@example.test`.
- **Cascading PK/FK Email Update**:
  - `User.profile` is a `OneToOneField(Profile, to_field='email', primary_key=True)`.
  - `_get_user_fk_targets()` inspects all concrete models (including auto-created M2M through tables) for relations to `User` or `Profile.email` and updates `profiles_profile.email`, `users_user.profile_id`, and every referencing FK/M2M column (e.g. `treasury_account.changed_by_id`, `treasury_transaction.executor_id`, `treasury_reimbursementrequest.user_id`, `content_*`, `oidc_provider_client.owner_id`, `users_user_groups`, `users_user_user_permissions`) in two collision-free passes with foreign key checks relaxed (`SET FOREIGN_KEY_CHECKS = 0` on MySQL/MariaDB, `PRAGMA defer_foreign_keys = ON` / `PRAGMA foreign_keys = OFF` on SQLite).
- **Preserved test metadata**: `country`, `course`, `phone_prefix`, `whatsapp_prefix`, `is_esner`, `email_is_verified`, `matricola_expiration`, `is_staff`, `is_superuser`, `can_manage_casse`, `can_view_casse_import`, `can_manage_content`, groups, and permissions are preserved.
- **Passwords**: all `User.password` hashes are replaced with `make_password(dev_password)`, and the command prints sample active/verified login emails per role (`Superuser`, `Board`, `Attivi`, `Aspiranti`).

### 4.2 Documents & ESNcards

- `Document.number` is replaced with `DOC<id:08d>` (two-pass update for `UNIQUE` safety).
- `ESNcard.number` is replaced with `TEST<id:08d>` (12 characters, matching the 8–14 character validation in `ESNcardSerializer.validate_number`).

### 4.3 Events & Subscriptions

- `Event.whatsapp_group_link` (when set or `enable_whatsapp_link=True`) is replaced with `https://chat.whatsapp.com/TESTGROUP<id:06d>`, keeping the required `https://chat.whatsapp.com/` prefix.
- `Subscription` external fields (`external_name`, `external_first_name`, `external_last_name`, `external_esncard_number`, `external_whatsapp_number`), `notes`, `form_notes`, `sumup_checkout_id`, and `sumup_transaction_id` are scrubbed.
- `Subscription.form_data` and `Subscription.additional_data` are anonymized per `Event.fields` schema:
  - Choice/select/multiple-choice/boolean/number (`c`, `s`, `m`, `b`, `n`) and the internal flag `whatsapp_link_email_sent` are preserved.
  - Text (`t`), dates (`d` -> `01-01-2000`), ESNcard (`e`), phone (`p`), and file links (`l`) are replaced with schema-valid placeholder values.

### 4.4 Treasury, Content, Sessions & Tokens

- `Transaction.description` is regenerated from anonymized profile/subscription/event labels (preserving `"smarrita"`/`"Rinnovo"` keywords for ESNcard transactions used by `transactions_export`), and `Transaction.receipt_link` is cleared. Updates use `bulk_update` so `Account.balance` and closed-account states are untouched.
- `Transaction.sumup_transaction_id` and `SumUpRefund.sumup_transaction_id` are anonymized consistently with the related `Subscription.sumup_transaction_id`. Non-empty `SumUpRefund.notes` are replaced with row-specific placeholders.
- `ReimbursementRequest.description` is replaced with `Richiesta rimborso #<id>` and `receipt_link` is cleared.
- `WhatsAppConfig.whatsapp_link` (when non-empty) is replaced with a dummy `https://chat.whatsapp.com/` URL.
- `WishlistSubmission` `email`, `first_name`, `last_name`, `phone`, and `message` are anonymized.
- `oidc_provider.Client.contact_email` (when non-empty) is replaced with `oidc-contact@example.test`.
- Transient auth/audit tables are cleared: `Session`, `LogEntry`, `BlacklistedToken`, `OutstandingToken`, and OIDC `Code`, `Token`, `UserConsent`.

## 5. Verification

Tests live in `backend/users/test_anonymize_db.py`:

```bash
cd backend
DJANGO_ENV=test DJANGO_SETTINGS_MODULE=backend.settings.test python manage.py test users.test_anonymize_db --verbosity=2
```
