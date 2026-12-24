import contextlib
import hashlib
import os
import re
import secrets
import unicodedata
from datetime import date, timedelta

from django.apps import apps
from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Case, CharField, Value, When
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from content.models import WhatsAppConfig, WishlistSubmission
from events.models import Event, Subscription
from profiles.models import Document, Profile
from treasury.models import ESNcard, ReimbursementRequest, SumUpRefund, Transaction
from users.models import User

FIRST_NAMES = (
    "Alessandro", "Andrea", "Anna", "Beatrice", "Camilla", "Carlo", "Chiara",
    "Daniel", "Davide", "Elena", "Emanuele", "Emma", "Federico", "Filippo",
    "Francesca", "Francesco", "Gabriele", "Giada", "Giorgia", "Giovanni",
    "Giulia", "Giuseppe", "Helena", "Ilaria", "Irene", "Jacopo", "Laura",
    "Leonardo", "Liam", "Lorenzo", "Luca", "Lucia", "Marco", "Margherita",
    "Maria", "Marta", "Martina", "Matteo", "Mattia", "Michela", "Nicolo",
    "Noemi", "Oliver", "Pablo", "Paola", "Paolo", "Pietro", "Riccardo",
    "Roberta", "Sara", "Simone", "Sofia", "Stefano", "Thomas", "Tommaso",
    "Valentina", "Valeria", "Veronica", "Vincenzo", "Vittoria",
)

SURNAMES = (
    "Alberti", "Amato", "Barone", "Basile", "Bellini", "Benedetti", "Bernardi",
    "Bianchi", "Bianco", "Bruno", "Caputo", "Caruso", "Cattaneo", "Colombo",
    "Conti", "Coppola", "Costa", "Daniele", "De Luca", "De Santis", "Donati",
    "Esposito", "Fabbri", "Farina", "Ferrara", "Ferrari", "Ferraro", "Ferretti",
    "Fiore", "Fontana", "Galli", "Gallo", "Gatti", "Gentile", "Giordano",
    "Grassi", "Grasso", "Greco", "Guerra", "Leone", "Lombardi", "Longo",
    "Mancini", "Marchetti", "Mariani", "Marini", "Marino", "Martinelli",
    "Martini", "Mazza", "Messina", "Moretti", "Neri", "Orlando", "Pagano",
    "Palmieri", "Palumbo", "Parisi", "Pellegrini", "Ricci", "Rinaldi",
    "Rizzo", "Romano", "Rossi", "Russo", "Sala", "Santoro", "Serra", "Villa",
)

STREETS = (
    "Via Leonardo da Vinci", "Piazza Leonardo da Vinci", "Via Golgi",
    "Via Celoria", "Via Bassini", "Via Ponzio", "Via Ampere", "Via Pacini",
    "Viale Romagna", "Via Teodosio", "Via Lambrate", "Corso Buenos Aires",
    "Via Torino", "Via Brera", "Viale Abruzzi", "Via Durando",
)

LOCAL_DB_HOSTS = frozenset({"", "localhost", "127.0.0.1", "db", "host.docker.internal", ":memory:"})
INTERNAL_ADDITIONAL_DATA_KEYS = frozenset({"whatsapp_link_email_sent"})
_DB_AUDIT_SIGNALS = (
    (pre_save, "db_audit_pre_save"),
    (post_save, "db_audit_post_save"),
    (post_delete, "db_audit_post_delete"),
    (m2m_changed, "db_audit_m2m_changed"),
)


def _slugify_ascii(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", normalized.lower())


def _deterministic_int(key: str) -> int:
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _fake_identity(seed: int, item_id: int) -> tuple[str, str]:
    first = FIRST_NAMES[_deterministic_int(f"{seed}:first:{item_id}") % len(FIRST_NAMES)]
    last = SURNAMES[_deterministic_int(f"{seed}:last:{item_id}") % len(SURNAMES)]
    return first, last


def _build_email(first_name: str, surname: str, profile_id: int, is_esner: bool) -> str:
    domain = "esnpolimi.it" if is_esner else "example.test"
    suffix = f".{profile_id}@{domain}"
    local_base = f"{_slugify_ascii(first_name) or 'user'}.{_slugify_ascii(surname) or 'anon'}"
    max_base_len = 200 - len(suffix)
    return f"{local_base[:max_base_len]}{suffix}"


def _fake_phone_digits(seed: int, item_id: int, salt: str) -> str:
    digits = 100000000 + (_deterministic_int(f"{seed}:{salt}:{item_id}") % 900000000)
    return f"3{digits}"


def _anonymize_json_payload(
    payload: dict,
    field_defs: dict,
    sub_id: int,
    card_number: str | None,
    *,
    preserve_internal_keys: bool = False,
) -> dict:
    """Anonymize PII-bearing JSON form/additional field values while keeping schema validity."""
    if not isinstance(payload, dict):
        return {}

    cleaned = {}
    for key, value in payload.items():
        if preserve_internal_keys and key in INTERNAL_ADDITIONAL_DATA_KEYS:
            cleaned[key] = value
            continue

        if value in (None, "", []):
            cleaned[key] = value
            continue

        field_def = field_defs.get(key)
        field_type = field_def.get("type") if isinstance(field_def, dict) else None

        if field_type in ("c", "s", "m", "b", "n"):
            cleaned[key] = value
        elif field_type == "d":
            cleaned[key] = "01-01-2000"
        elif field_type == "e":
            cleaned[key] = card_number or f"TEST{sub_id:08d}"
        elif field_type == "p":
            cleaned[key] = f"+39 300{sub_id:07d}"
        elif field_type == "l":
            cleaned[key] = f"https://example.test/files/sub-{sub_id}"
        elif field_type == "t":
            cleaned[key] = f"Testo anonimizzato #{sub_id}"
        else:
            if isinstance(value, bool):
                cleaned[key] = value
            elif isinstance(value, (int, float)):
                cleaned[key] = 0
            elif isinstance(value, list):
                cleaned[key] = []
            elif isinstance(value, dict):
                cleaned[key] = {}
            else:
                cleaned[key] = f"Dato anonimizzato #{sub_id}"
    return cleaned


def _get_user_fk_targets() -> list[tuple[type, str]]:
    """Discover all concrete Django (model, field_attname) pairs referencing User or Profile.email."""
    targets: list[tuple[type, str]] = [(User, User._meta.pk.attname)]

    for model in apps.get_models(include_auto_created=True):
        for field in model._meta.concrete_fields:
            rel_model = getattr(field, "related_model", None)
            if rel_model is User or (
                rel_model is Profile and getattr(field, "to_fields", None) == ["email"]
            ):
                targets.append((model, field.attname))

    # Deduplicate while preserving order
    return list(dict.fromkeys(targets))


def _chunked_case_update(model, field_name: str, mapping: dict[str, str], chunk_size: int = 200) -> None:
    """Update column values using parameterized Django ORM CASE statements in chunks."""
    if not mapping:
        return
    items = list(mapping.items())

    for idx in range(0, len(items), chunk_size):
        chunk = items[idx : idx + chunk_size]
        old_vals = [old_val for old_val, _ in chunk]
        whens = [When(**{field_name: old_val}, then=Value(new_val)) for old_val, new_val in chunk]
        model._default_manager.filter(**{f"{field_name}__in": old_vals}).update(
            **{field_name: Case(*whens, output_field=CharField())}
        )


@contextlib.contextmanager
def _suppress_db_audit():
    """Temporarily disconnect db_audit receivers so real PII is never logged during anonymization."""
    disconnected = []
    try:
        from backend import db_audit

        for signal, uid in _DB_AUDIT_SIGNALS:
            if signal.disconnect(dispatch_uid=uid):
                disconnected.append((signal, uid))
        yield
    finally:
        if disconnected:
            from backend import db_audit

            receiver_map = {
                "db_audit_pre_save": db_audit._on_pre_save,
                "db_audit_post_save": db_audit._on_post_save,
                "db_audit_post_delete": db_audit._on_post_delete,
                "db_audit_m2m_changed": db_audit._on_m2m_changed,
            }
            for signal, uid in disconnected:
                signal.connect(receiver_map[uid], dispatch_uid=uid, weak=False)


@contextlib.contextmanager
def _relaxed_foreign_keys():
    """Disable or defer foreign key checks across MySQL/MariaDB and SQLite for PK/FK email rewrites."""
    vendor = connection.vendor
    if vendor == "mysql":
        with connection.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
        try:
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
    elif vendor == "sqlite":
        if connection.in_atomic_block:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA defer_foreign_keys = ON")
            yield
        else:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA foreign_keys = OFF")
            try:
                yield
            finally:
                with connection.cursor() as cursor:
                    cursor.execute("PRAGMA foreign_keys = ON")
    else:
        with connection.constraint_checks_disabled():
            yield


class Command(BaseCommand):
    help = "Anonymize personal data in the local database for compliant local development and testing."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            type=str,
            default="TestPassword123!",
            help="Password to assign to all User accounts (default: TestPassword123!).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Run anonymization inside a transaction and roll back all changes.",
        )
        parser.add_argument(
            "--yes",
            "--no-input",
            action="store_true",
            dest="yes",
            help="Skip interactive confirmation prompt.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Bypass production/non-local environment safety checks.",
        )
        parser.add_argument(
            "--seed",
            type=int,
            default=42,
            help="Random seed for deterministic anonymization (default: 42).",
        )

    def _check_environment_safety(self, force: bool) -> None:
        if force:
            return

        django_env = os.getenv("DJANGO_ENV", "")
        if django_env == "prod":
            raise CommandError(
                "Refusing to run anonymize_db when DJANGO_ENV=prod. "
                "Use a local/dev environment or pass --force only on a local copy."
            )
        if not settings.DEBUG:
            raise CommandError(
                "Refusing to run anonymize_db when DEBUG=False. "
                "Pass --force only if you are sure this is a local copy."
            )

        db_cfg = settings.DATABASES.get("default", {})
        db_host = str(db_cfg.get("HOST") or "")
        if db_host and db_host not in LOCAL_DB_HOSTS:
            raise CommandError(
                f"Refusing to run anonymize_db against non-local database host '{db_host}'. "
                "Pass --force to override."
            )

    def _confirm_execution(self, dry_run: bool, auto_yes: bool) -> None:
        if dry_run or auto_yes:
            return
        db_cfg = settings.DATABASES.get("default", {})
        db_name = db_cfg.get("NAME", "unknown")
        db_host = db_cfg.get("HOST") or "local"
        self.stdout.write(
            self.style.WARNING(
                f"WARNING: This will irreversibly overwrite personal data in database '{db_name}' ({db_host})."
            )
        )
        answer = input("Type 'yes' to continue: ")
        if answer.strip().lower() != "yes":
            raise CommandError("Aborted by user.")

    def handle(self, *args, **options):
        dev_password: str = options["password"]
        dry_run: bool = options["dry_run"]
        auto_yes: bool = options["yes"]
        force: bool = options["force"]
        seed: int = options["seed"]

        self._check_environment_safety(force)
        self._confirm_execution(dry_run, auto_yes)

        with _suppress_db_audit(), _relaxed_foreign_keys(), transaction.atomic():
            stats, samples = self._anonymize_all(dev_password=dev_password, seed=seed)
            if dry_run:
                transaction.set_rollback(True)

        self._print_summary(stats, samples, dev_password=dev_password, dry_run=dry_run)

    def _anonymize_all(self, *, dev_password: str, seed: int) -> tuple[dict[str, int], dict[str, str]]:
        stats: dict[str, int] = {}

        # 1. Clear sessions, admin logs, JWT tokens, and OIDC tokens/consents
        stats["sessions_deleted"] = Session.objects.all().delete()[0]
        stats["admin_logs_deleted"] = LogEntry.objects.all().delete()[0]
        stats["blacklisted_tokens_deleted"] = BlacklistedToken.objects.all().delete()[0]
        stats["outstanding_tokens_deleted"] = OutstandingToken.objects.all().delete()[0]

        oidc_deleted = 0
        for model_name in ("Code", "Token", "UserConsent"):
            try:
                model = apps.get_model("oidc_provider", model_name)
                oidc_deleted += model.objects.all().delete()[0]
            except LookupError:
                continue
        try:
            oidc_client_model = apps.get_model("oidc_provider", "Client")
            oidc_client_model.objects.exclude(contact_email="").update(contact_email="oidc-contact@example.test")
        except LookupError:
            pass
        stats["oidc_records_deleted"] = oidc_deleted

        # 2. Plan Profile & User email/PII anonymization
        user_rows = list(User.objects.values_list("profile_id", "profile__id"))
        user_profile_ids = {pid for _, pid in user_rows}

        profiles = list(Profile.objects.all().order_by("id"))
        run_tag = secrets.token_hex(4)

        old_to_tmp_profile_email: dict[str, str] = {}
        tmp_to_new_profile_email: dict[str, str] = {}
        tmp_email_by_pid: dict[int, str] = {}
        new_email_by_pid: dict[int, str] = {}
        profile_name_by_pid: dict[int, tuple[str, str, str]] = {}

        person_code_seq = 1
        matricola_seq = 1

        for profile in profiles:
            first_name, surname = _fake_identity(seed, profile.id)
            is_esner_account = bool(profile.is_esner or profile.id in user_profile_ids)
            new_email = _build_email(first_name, surname, profile.id, is_esner_account)
            tmp_email = f"__anon_{run_tag}_{profile.id}@anon.local"

            old_to_tmp_profile_email[profile.email] = tmp_email
            tmp_to_new_profile_email[tmp_email] = new_email
            tmp_email_by_pid[profile.id] = tmp_email
            new_email_by_pid[profile.id] = new_email
            profile_name_by_pid[profile.id] = (first_name, surname, new_email)

            profile.name = first_name
            profile.surname = surname

            if profile.birthdate is not None:
                offset = _deterministic_int(f"{seed}:birthdate:{profile.id}") % 3651
                profile.birthdate = date(1996, 1, 1) + timedelta(days=offset)

            old_phone = profile.phone_number
            old_wa = profile.whatsapp_number
            if old_phone:
                profile.phone_number = _fake_phone_digits(seed, profile.id, "phone")
            if old_wa:
                if old_phone and old_wa == old_phone:
                    profile.whatsapp_number = profile.phone_number
                else:
                    profile.whatsapp_number = _fake_phone_digits(seed, profile.id, "wa")

            if profile.domicile:
                street = STREETS[_deterministic_int(f"{seed}:street:{profile.id}") % len(STREETS)]
                civic = 1 + (_deterministic_int(f"{seed}:civic:{profile.id}") % 180)
                profile.domicile = f"{street} {civic}, Milano"

            if profile.person_code:
                profile.person_code = f"{90000000 + person_code_seq:08d}"
                person_code_seq += 1

            if profile.matricola_number:
                profile.matricola_number = f"{800000 + matricola_seq:06d}"
                matricola_seq += 1

        # Clear unique nullable codes before bulk_update to prevent temporary unique collisions
        Profile.objects.exclude(person_code__isnull=True).update(person_code=None)
        Profile.objects.exclude(matricola_number__isnull=True).update(matricola_number=None)

        if profiles:
            Profile.objects.bulk_update(
                profiles,
                [
                    "name",
                    "surname",
                    "birthdate",
                    "phone_number",
                    "whatsapp_number",
                    "domicile",
                    "person_code",
                    "matricola_number",
                ],
                batch_size=500,
            )

            existing_tables = set(connection.introspection.table_names())
            user_fk_targets = [
                (mdl, field_name)
                for mdl, field_name in _get_user_fk_targets()
                if mdl._meta.db_table in existing_tables
            ]

            user_old_to_tmp = {
                old_pk: tmp_email_by_pid[pid] for old_pk, pid in user_rows if pid in tmp_email_by_pid
            }
            user_tmp_to_new = {
                tmp_email_by_pid[pid]: new_email_by_pid[pid] for _, pid in user_rows if pid in new_email_by_pid
            }

            # Pass 1: move Profile.email and User FK/PK references to unique temporary values
            _chunked_case_update(Profile, "email", old_to_tmp_profile_email)
            for mdl, field_name in user_fk_targets:
                _chunked_case_update(mdl, field_name, user_old_to_tmp)

            # Pass 2: move to final anonymized emails
            _chunked_case_update(Profile, "email", tmp_to_new_profile_email)
            for mdl, field_name in user_fk_targets:
                _chunked_case_update(mdl, field_name, user_tmp_to_new)

        stats["profiles_anonymized"] = len(profiles)

        # 3. Reset all User passwords to a uniform dev password
        hashed_password = make_password(dev_password)
        stats["users_updated"] = User.objects.update(password=hashed_password)

        # 4. Anonymize Document numbers (two-pass to guarantee uniqueness)
        documents = list(Document.objects.all().order_by("id"))
        if documents:
            for doc in documents:
                doc.number = f"__TMP_{run_tag}_{doc.id}"[:32]
            Document.objects.bulk_update(documents, ["number"], batch_size=500)
            for doc in documents:
                doc.number = f"DOC{doc.id:08d}"
            Document.objects.bulk_update(documents, ["number"], batch_size=500)
        stats["documents_anonymized"] = len(documents)

        # 5. Anonymize ESNcard numbers (two-pass, 12 chars to satisfy 8..14 char validation)
        esncards = list(ESNcard.objects.all().order_by("id"))
        latest_card_by_pid: dict[int, str] = {}
        if esncards:
            for card in esncards:
                card.number = f"TMP{card.id:011d}"[:15]
            ESNcard.objects.bulk_update(esncards, ["number"], batch_size=500)
            for card in esncards:
                card.number = f"TEST{card.id:08d}"
                latest_card_by_pid[card.profile_id] = card.number
            ESNcard.objects.bulk_update(esncards, ["number"], batch_size=500)
        stats["esncards_anonymized"] = len(esncards)

        # 6. Anonymize Event WhatsApp invite links (keeping required prefix)
        events = list(Event.objects.all().order_by("id"))
        event_fields_map: dict[int, dict] = {}
        event_name_map: dict[int, str] = {}
        events_to_update = []
        for ev in events:
            event_name_map[ev.id] = ev.name
            event_fields_map[ev.id] = {
                f["name"]: f for f in (ev.fields or []) if isinstance(f, dict) and "name" in f
            }
            if ev.whatsapp_group_link or ev.enable_whatsapp_link:
                ev.whatsapp_group_link = f"https://chat.whatsapp.com/TESTGROUP{ev.id:06d}"
                events_to_update.append(ev)
        if events_to_update:
            Event.objects.bulk_update(events_to_update, ["whatsapp_group_link"], batch_size=500)
        stats["events_whatsapp_anonymized"] = len(events_to_update)

        # 7. Anonymize Subscription external PII, notes, SumUp IDs, and JSON form/additional data
        subscriptions = list(Subscription.objects.all().order_by("id"))
        sumup_transaction_id_map: dict[str, str] = {}
        sub_label_by_id: dict[int, str] = {}
        sub_event_id_by_id: dict[int, int] = {}

        for sub in subscriptions:
            sub_event_id_by_id[sub.id] = sub.event_id
            if sub.profile_id and sub.profile_id in profile_name_by_pid:
                fname, sname, _ = profile_name_by_pid[sub.profile_id]
                sub_label_by_id[sub.id] = f"{fname} {sname}"
            elif sub.external_first_name or sub.external_last_name or sub.external_name:
                ext_first, ext_last = _fake_identity(seed + 1000, sub.id)
                if sub.external_first_name:
                    sub.external_first_name = ext_first
                if sub.external_last_name:
                    sub.external_last_name = ext_last
                if sub.external_name:
                    sub.external_name = f"{ext_first} {ext_last}"
                sub_label_by_id[sub.id] = sub.external_name or f"{ext_first} {ext_last}"
            else:
                sub_label_by_id[sub.id] = "Esterno"

            if sub.external_esncard_number:
                sub.external_esncard_number = f"EXT{sub.id:08d}"
            if sub.external_whatsapp_number:
                sub.external_whatsapp_number = f"+39 300{sub.id:07d}"
            if sub.notes:
                sub.notes = f"Note organizzatori anonimizzate #{sub.id}"
            if sub.form_notes:
                sub.form_notes = f"Note form anonimizzate #{sub.id}"
            if sub.sumup_checkout_id:
                sub.sumup_checkout_id = f"anon-chk-{sub.id}"
            if sub.sumup_transaction_id:
                sub.sumup_transaction_id = sumup_transaction_id_map.setdefault(
                    sub.sumup_transaction_id, f"anon-tx-{sub.id}"
                )

            field_defs = event_fields_map.get(sub.event_id, {})
            card_num = latest_card_by_pid.get(sub.profile_id) if sub.profile_id else sub.external_esncard_number
            sub.form_data = _anonymize_json_payload(sub.form_data, field_defs, sub.id, card_num)
            sub.additional_data = _anonymize_json_payload(
                sub.additional_data,
                field_defs,
                sub.id,
                card_num,
                preserve_internal_keys=True,
            )

        if subscriptions:
            Subscription.objects.bulk_update(
                subscriptions,
                [
                    "external_name",
                    "external_first_name",
                    "external_last_name",
                    "external_esncard_number",
                    "external_whatsapp_number",
                    "notes",
                    "form_notes",
                    "sumup_checkout_id",
                    "sumup_transaction_id",
                    "form_data",
                    "additional_data",
                ],
                batch_size=500,
            )
        stats["subscriptions_anonymized"] = len(subscriptions)

        # 8. Anonymize Transaction descriptions and receipt links without touching Account balances
        esncard_profile_by_id = {c.id: c.profile_id for c in esncards}
        txs = list(Transaction.objects.select_related("event_reference_manual").order_by("id"))
        for tx in txs:
            tx.receipt_link = ""
            if tx.sumup_transaction_id:
                tx.sumup_transaction_id = sumup_transaction_id_map.setdefault(
                    tx.sumup_transaction_id, f"anon-tx-{tx.subscription_id or tx.id}"
                )
            if tx.type == Transaction.TransactionType.ESNCARD:
                desc_lower = (tx.description or "").lower()
                if "smarrita" in desc_lower:
                    prefix = "Emissione ESNcard smarrita"
                elif "rinnovo" in desc_lower:
                    prefix = "Rinnovo ESNcard"
                else:
                    prefix = "Emissione ESNcard"
                pid = esncard_profile_by_id.get(tx.esncard_id)
                if pid and pid in profile_name_by_pid:
                    fname, sname, _ = profile_name_by_pid[pid]
                    person_label = f"{fname} {sname}"
                else:
                    person_label = "Utente Anonimo"
                tx.description = f"{prefix}: {person_label}"
            elif tx.type == Transaction.TransactionType.RIMBORSO_ESNCARD:
                tx.description = f"Rimborso ESNcard revocata #{tx.id}"
            elif tx.subscription_id and tx.subscription_id in sub_event_id_by_id:
                person_label = sub_label_by_id.get(tx.subscription_id, "Partecipante")
                ev_id = sub_event_id_by_id[tx.subscription_id]
                ev_name = event_name_map.get(ev_id, f"Evento {ev_id}")
                ev_label = f"{ev_name} (ID {ev_id})"

                if tx.type == Transaction.TransactionType.SUBSCRIPTION:
                    tx.description = f"Quota {person_label} - {ev_label}"
                elif tx.type == Transaction.TransactionType.CAUZIONE:
                    tx.description = f"Cauzione {person_label} - {ev_label}"
                elif tx.type == Transaction.TransactionType.SERVICE:
                    tx.description = f"Servizio - {person_label} - {ev_label}"
                elif tx.type == Transaction.TransactionType.RIMBORSO_CAUZIONE:
                    tx.description = f"Rimborso cauzione {person_label} - {ev_name}"
                elif tx.type == Transaction.TransactionType.RIMBORSO_QUOTA:
                    tx.description = f"Rimborso quota {person_label} - {ev_name}"
                elif tx.type == Transaction.TransactionType.RIMBORSO_SERVICE:
                    tx.description = f"Rimborso servizi {person_label} - {ev_name}"
                else:
                    tx.description = f"{tx.get_type_display()} {person_label} - {ev_label}"
            else:
                if tx.event_reference_manual_id:
                    tx.description = f"{tx.get_type_display()} - {tx.event_reference_manual.name} (#{tx.id})"
                else:
                    tx.description = f"Transazione #{tx.id} ({tx.get_type_display()})"

        if txs:
            Transaction.objects.bulk_update(
                txs, ["description", "receipt_link", "sumup_transaction_id"], batch_size=500
            )
        stats["transactions_anonymized"] = len(txs)

        # 9. Anonymize SumUp refund notes and keep payment IDs aligned with other records
        refunds = list(SumUpRefund.objects.all().order_by("id"))
        for refund in refunds:
            if refund.sumup_transaction_id:
                refund.sumup_transaction_id = sumup_transaction_id_map.setdefault(
                    refund.sumup_transaction_id, f"anon-tx-{refund.subscription_id}"
                )
            if refund.notes:
                refund.notes = f"Note rimborso anonimizzate #{refund.id}"
        if refunds:
            SumUpRefund.objects.bulk_update(
                refunds, ["sumup_transaction_id", "notes"], batch_size=500
            )
        stats["sumup_refunds_anonymized"] = len(refunds)

        # 10. Anonymize ReimbursementRequest descriptions and receipt links
        reimbursements = list(ReimbursementRequest.objects.all().order_by("id"))
        for req in reimbursements:
            req.description = f"Richiesta rimborso #{req.id}"
            req.receipt_link = ""
        if reimbursements:
            ReimbursementRequest.objects.bulk_update(reimbursements, ["description", "receipt_link"], batch_size=500)
        stats["reimbursements_anonymized"] = len(reimbursements)

        # 11. Anonymize WhatsAppConfig and WishlistSubmission
        wa_configs = list(WhatsAppConfig.objects.exclude(whatsapp_link=""))
        for cfg in wa_configs:
            cfg.whatsapp_link = "https://chat.whatsapp.com/TESTCONFIG0001"
        if wa_configs:
            WhatsAppConfig.objects.bulk_update(wa_configs, ["whatsapp_link"])
        stats["whatsapp_configs_anonymized"] = len(wa_configs)

        wishlists = list(WishlistSubmission.objects.all().order_by("id"))
        for wl in wishlists:
            if wl.profile_id and wl.profile_id in profile_name_by_pid:
                fname, sname, email = profile_name_by_pid[wl.profile_id]
            else:
                fname, sname = _fake_identity(seed + 2000, wl.id)
                email = f"wishlist.{wl.id}@example.test"
            wl.email = email
            if wl.first_name:
                wl.first_name = fname
            if wl.last_name:
                wl.last_name = sname
            if wl.phone:
                wl.phone = f"+39 300{wl.id:07d}"
            wl.message = f"Messaggio wishlist anonimizzato #{wl.id}"
        if wishlists:
            WishlistSubmission.objects.bulk_update(
                wishlists,
                ["email", "first_name", "last_name", "phone", "message"],
                batch_size=500,
            )
        stats["wishlist_anonymized"] = len(wishlists)

        # Collect sample test accounts per role before returning (only meaningful if not rolled back, still informative)
        samples: dict[str, str] = {}
        active_users = User.objects.filter(profile__enabled=True, profile__email_is_verified=True).select_related("profile")
        superuser = active_users.filter(is_superuser=True).order_by("profile__id").first()
        if superuser:
            samples["Superuser"] = superuser.profile.email
        for group_name in ("Board", "Attivi", "Aspiranti"):
            member = active_users.filter(groups__name=group_name).order_by("profile__id").first()
            if member:
                samples[group_name] = member.profile.email

        return stats, samples

    def _print_summary(
        self,
        stats: dict[str, int],
        samples: dict[str, str],
        *,
        dev_password: str,
        dry_run: bool,
    ) -> None:
        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN: all changes were rolled back."))
        else:
            self.stdout.write(self.style.SUCCESS("Database anonymization completed successfully."))

        for key, count in stats.items():
            label = key.replace("_", " ").capitalize()
            self.stdout.write(f"  - {label}: {count}")

        if not dry_run:
            self.stdout.write(f"\nAll User passwords have been set to: {dev_password}")
            if samples:
                self.stdout.write("Sample test login accounts (active + verified):")
                for role, email in samples.items():
                    self.stdout.write(f"  - {role}: {email}")
            else:
                self.stdout.write(
                    "No active verified User accounts found. Create one with: python manage.py create_superuser <email> <password>"
                )
