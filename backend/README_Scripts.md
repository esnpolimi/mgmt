##### Script to change one user's password
```python manage.py shell```
``` python
from users.models import User
from django.contrib.auth.hashers import check_password
u = User.objects.get(profile="matteo.pompilio@esnpolimi.it")
u.set_password('Pollo')
u.save()
print(check_password('Pollo', u.password))
```

##### Script to check all available permissions
```python manage.py shell```
``` python
from django.contrib.auth.models import Permission
permissions = Permission.objects.all()
def a():
    for perm in permissions:
        print(f"App: {perm.content_type.app_label}, Model: {perm.content_type.model}, Permission: {perm.codename}")

a()
```
How to use: `if request.user.has_perm('profiles.change_profile')`

##### Monthly log archive

Archive all `.log` files to `GOOGLE_DRIVE_FOLDER_ID/Logs/YYYY/MM`:

```bash
python manage.py archive_logs_to_drive
```

On the production server, add this crontab entry to run at 23:30 Europe/Rome
on the last day of every month:

```cron
CRON_TZ=Europe/Rome
30 23 * * * [ "$(date -d tomorrow +\%d)" = 01 ] && cd /path/to/backend && DJANGO_ENV=prod DJANGO_SETTINGS_MODULE=backend.settings.prod /path/to/venv/bin/python manage.py archive_logs_to_drive >> "$HOME/esn-log-archive.log" 2>&1
```

This Linux/cPanel example requires GNU `date`; keep `\%` escaped for cron.
Ensure the cron user can create or append to `$HOME/esn-log-archive.log`.
Both Django environment variables explicitly select production settings.

The command copies logs without deleting them. Each execution creates a
timestamped Drive file, so reruns preserve every archive attempt.

##### Anonymize imported local database (GDPR compliance for local testing)
After importing a production dump into your local MariaDB/MySQL server, run:

```bash
python manage.py anonymize_db
```

Or inside Docker:

```bash
docker compose -f local.yml exec backend python manage.py anonymize_db
```

Useful options:
- `--dry-run`: executes inside a transaction and rolls back all changes.
- `--password <pwd>`: sets the password for all `User` accounts (default: `TestPassword123!`).
- `--yes` / `--no-input`: skips the interactive confirmation prompt.
- `--seed <int>`: sets the deterministic random seed (default: `42`).

What it does:
- Replaces names, surnames, emails (`@esnpolimi.it` kept for ESNers/Users so login still works, `@example.test` for Erasmus), birthdates, phone/WhatsApp numbers, domiciles, person codes, matricola numbers, document numbers, and ESNcard numbers.
- Scrubs free-text PII in subscriptions (`notes`, `form_notes`, `form_data`, `additional_data`, `external_*`, SumUp IDs), transactions (`description`, `receipt_link`), reimbursements (`description`, `receipt_link`), wishlist submissions, and WhatsApp group invite links while keeping schemas, choices, permissions, groups, and account balances usable for testing.
- Clears active sessions, admin log entries, JWT outstanding/blacklisted tokens, and OIDC tokens/consents.
- Resets all `User` passwords to the configured dev password and prints sample login emails per role.

##### Secret bundle export

The exporter is tracked at the repository root and is available in a normal
clone. From the project root, create the private folder needed by local
deployments:

```powershell
.\create-mgmt-secret.ps1
```

The script creates `mgmt-secret/` with the environment files, Google service
account key, and private Django settings while preserving their backend paths.
It excludes generated files such as `__pycache__`. Use
`.\create-mgmt-secret.ps1 -Force` only when replacing an existing output folder.
Do not commit or publish the generated folder.