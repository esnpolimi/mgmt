import logging
import os
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from oidc_provider.models import Client, Code, Token, UserConsent
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from content.models import ContentLink, ContentSection, WhatsAppConfig, WishlistSubmission
from events.models import Event, EventList, EventOrganizer, Subscription, validate_field_data
from profiles.models import Document, Profile
from treasury.models import Account, ESNcard, ReimbursementRequest, SumUpRefund, Transaction
from users.models import User


_AUDIT_TEMP_DIR = tempfile.mkdtemp(prefix="esn_test_audit_")


@override_settings(DB_AUDIT_LOG_FILE=os.path.join(_AUDIT_TEMP_DIR, "db_audit.log"))
class AnonymizeDbCommandTests(TransactionTestCase):
    @staticmethod
    def _reset_audit_logger():
        audit_logger = logging.getLogger("db_audit")
        for handler in list(audit_logger.handlers):
            handler.close()
            audit_logger.removeHandler(handler)
        audit_logger._db_audit_configured = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._reset_audit_logger()

    @classmethod
    def tearDownClass(cls):
        cls._reset_audit_logger()
        shutil.rmtree(_AUDIT_TEMP_DIR, ignore_errors=True)
        super().tearDownClass()
    def setUp(self):
        self.board_group, _ = Group.objects.get_or_create(name="Board")
        self.attivi_group, _ = Group.objects.get_or_create(name="Attivi")

        self.esner_profile = Profile.objects.create(
            email="mario.rossi@esnpolimi.it",
            email_is_verified=True,
            name="Mario",
            surname="Rossi",
            birthdate=date(1999, 5, 14),
            country="IT",
            course=Profile.Course.ENGINEERING,
            phone_prefix="+39",
            phone_number="3331234567",
            whatsapp_prefix="+39",
            whatsapp_number="3331234567",
            person_code="10123456",
            domicile="Via Roma 10, Milano",
            is_esner=True,
            matricola_number="987654",
            matricola_expiration=date(2027, 8, 31),
        )
        self.esner_user = User.objects.create_user(
            profile=self.esner_profile,
            password="RealProdPassword99!",
            is_active=True,
            is_staff=True,
            is_superuser=True,
        )
        self.esner_user.save()
        self.esner_user.groups.add(self.board_group)

        self.erasmus_profile = Profile.objects.create(
            email="anna.garcia@real-uni.es",
            email_is_verified=True,
            name="Anna",
            surname="Garcia",
            birthdate=date(2001, 11, 2),
            country="ES",
            course=Profile.Course.ARCHITECTURE,
            phone_prefix="+34",
            phone_number="611223344",
            whatsapp_prefix="+34",
            whatsapp_number="699887766",
            person_code="10999888",
            domicile="Via Pacini 5, Milano",
            is_esner=False,
            matricola_number="654321",
            matricola_expiration=date(2026, 7, 31),
        )

        self.document = Document.objects.create(
            profile=self.erasmus_profile,
            type=Document.Type.PASSPORT,
            number="AB1234567",
            expiration=date(2029, 1, 1),
        )
        self.esncard = ESNcard.objects.create(
            profile=self.erasmus_profile,
            number="IT-POLI-99999",
        )

        self.account = Account.objects.create(
            name="Cassa Principale",
            changed_by=self.esner_user,
            status=Account.Status.open,
            balance=Decimal("100.00"),
        )

        self.event = Event.objects.create(
            name="Gita a Torino",
            date=date(2026, 12, 10),
            cost=Decimal("25.00"),
            deposit=Decimal("10.00"),
            enable_whatsapp_link=True,
            whatsapp_group_link="https://chat.whatsapp.com/SecretRealInvite123",
            fields=[
                {"name": "Allergies", "type": "t", "field_type": "form", "required": False},
                {"name": "Size", "type": "s", "field_type": "form", "choices": ["S", "M", "L"]},
                {"name": "BirthdateDoc", "type": "d", "field_type": "form"},
                {"name": "CardNum", "type": "e", "field_type": "form"},
                {"name": "EmergencyPhone", "type": "p", "field_type": "form"},
                {"name": "PassportScan", "type": "l", "field_type": "form"},
                {"name": "ExtraNotes", "type": "t", "field_type": "additional"},
                {"name": "BusNumber", "type": "n", "field_type": "additional"},
            ],
        )
        EventOrganizer.objects.create(event=self.event, profile=self.esner_profile, is_lead=True)
        self.event_list = EventList.objects.create(name="Main List", is_main_list=True)
        self.event_list.events.add(self.event)

        self.subscription = Subscription.objects.create(
            profile=self.erasmus_profile,
            event=self.event,
            list=self.event_list,
            notes="Anna ha pagato in contanti, tel 333999888",
            form_notes="Dormo con Lucia Verdi",
            sumup_checkout_id="chk_live_secret_123",
            sumup_transaction_id="tx_live_secret_456",
            form_data={
                "Allergies": "Noci e lattosio - chiama mamma 340111222",
                "Size": "M",
                "BirthdateDoc": "02-11-2001",
                "CardNum": "IT-POLI-99999",
                "EmergencyPhone": "+34 611223344",
                "PassportScan": "https://drive.google.com/file/d/real-passport-id/view",
            },
            additional_data={
                "ExtraNotes": "Stanza con Elena Bianchi",
                "BusNumber": 2,
                "whatsapp_link_email_sent": True,
            },
        )
        self.external_sub = Subscription.objects.create(
            profile=None,
            event=self.event,
            list=self.event_list,
            external_name="Luca Verdi",
            external_first_name="Luca",
            external_last_name="Verdi",
            external_has_esncard=True,
            external_esncard_number="EXT-REAL-777",
            external_whatsapp_number="+39 3471234567",
        )

        self.tx_quota = Transaction.objects.create(
            type=Transaction.TransactionType.SUBSCRIPTION,
            subscription=self.subscription,
            executor=self.esner_user,
            account=self.account,
            amount=Decimal("25.00"),
            description="Quota Anna Garcia - Gita a Torino (ID 1)",
            receipt_link="https://drive.google.com/file/d/real-receipt-1/view",
            sumup_transaction_id="tx_live_secret_456",
        )
        self.sumup_refund = SumUpRefund.objects.create(
            subscription=self.subscription,
            sumup_transaction_id="tx_live_secret_456",
            executor=self.esner_user,
            account=self.account,
            items=[{"key": "quota", "label": "Quota", "amount": "10.00"}],
            amount=Decimal("10.00"),
            status="completed",
            notes="Rimborso per Anna Garcia, tel 333999888",
        )
        self.tx_esncard = Transaction.objects.create(
            type=Transaction.TransactionType.ESNCARD,
            esncard=self.esncard,
            executor=self.esner_user,
            account=self.account,
            amount=Decimal("4.00"),
            description="Emissione ESNcard smarrita: Anna Garcia",
        )
        self.tx_deposit = Transaction.objects.create(
            type=Transaction.TransactionType.DEPOSIT,
            executor=self.esner_user,
            account=self.account,
            amount=Decimal("50.00"),
            description="Bonifico da Marco Neri IT60X0542811101000000123456",
            receipt_link="https://drive.google.com/file/d/real-receipt-2/view",
        )
        self.reimbursement = ReimbursementRequest.objects.create(
            user=self.esner_user,
            amount=Decimal("15.00"),
            payment="paypal",
            description="Rimborso PayPal mario.rossi@gmail.com",
            receipt_link="https://drive.google.com/file/d/real-reimb-1/view",
            account=self.account,
        )

        section = ContentSection.objects.create(title="LINK_UTILI", created_by=self.esner_user)
        ContentLink.objects.create(
            section=section,
            name="Drive",
            url="https://esnpolimi.it",
            created_by=self.esner_user,
        )
        WhatsAppConfig.objects.create(
            whatsapp_link="https://chat.whatsapp.com/RealGlobalGroup999",
            updated_by=self.esner_user,
        )
        self.wishlist = WishlistSubmission.objects.create(
            profile=self.erasmus_profile,
            email="anna.garcia@real-uni.es",
            first_name="Anna",
            last_name="Garcia",
            phone="+34 611223344",
            country="ES",
            message="Vorrei una gita a Venezia, chiamatemi!",
        )

        # Sensitive session, admin log, JWT token, and OIDC rows
        Session.objects.create(
            session_key="real-session-key",
            session_data="secret-session-data",
            expire_date=timezone.now() + timedelta(days=1),
        )
        LogEntry.objects.create(
            user=self.esner_user,
            content_type=ContentType.objects.get_for_model(Profile),
            object_id=str(self.erasmus_profile.id),
            object_repr="anna.garcia@real-uni.es",
            action_flag=ADDITION,
            change_message="Created Anna Garcia",
        )
        refresh = RefreshToken.for_user(self.esner_user)
        outstanding = OutstandingToken.objects.filter(jti=refresh["jti"]).first()
        if outstanding:
            BlacklistedToken.objects.create(token=outstanding)

        oidc_client = Client.objects.create(
            name="Wiki",
            client_id="wiki-client",
            client_secret="secret",
            owner=self.esner_user,
            contact_email="admin@esnpolimi.it",
            _redirect_uris="https://wiki.example.test/callback",
        )
        Code.objects.create(
            user=self.esner_user,
            client=oidc_client,
            code="secret-oidc-code",
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        Token.objects.create(
            user=self.esner_user,
            client=oidc_client,
            access_token="secret-oidc-access",
            refresh_token="secret-oidc-refresh",
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        UserConsent.objects.create(
            user=self.esner_user,
            client=oidc_client,
            date_given=timezone.now(),
            expires_at=timezone.now() + timedelta(days=1),
        )

    def test_refuses_prod_or_non_debug_without_force(self):
        with patch.dict(os.environ, {"DJANGO_ENV": "prod"}):
            with self.assertRaises(CommandError):
                call_command("anonymize_db", yes=True)

        with override_settings(DEBUG=False):
            with patch.dict(os.environ, {"DJANGO_ENV": "dev"}):
                with self.assertRaises(CommandError):
                    call_command("anonymize_db", yes=True)

    def test_dry_run_rolls_back_all_changes(self):
        out = StringIO()
        with override_settings(DEBUG=True):
            with patch.dict(os.environ, {"DJANGO_ENV": "test"}):
                call_command("anonymize_db", dry_run=True, stdout=out)

        self.assertIn("DRY RUN", out.getvalue())
        self.esner_profile.refresh_from_db()
        self.erasmus_profile.refresh_from_db()
        self.assertEqual(self.esner_profile.email, "mario.rossi@esnpolimi.it")
        self.assertEqual(self.erasmus_profile.name, "Anna")
        self.assertEqual(Session.objects.count(), 1)
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertEqual(OutstandingToken.objects.count(), 1)

    def test_anonymize_db_scrubs_pii_and_keeps_db_usable_for_testing(self):
        with override_settings(DEBUG=True):
            with patch("backend.db_audit._write_event") as mock_write_event:
                with patch.dict(os.environ, {"DJANGO_ENV": "test"}):
                    out = StringIO()
                    call_command("anonymize_db", yes=True, password="DevPass2026!", stdout=out)

                    # Re-run to ensure idempotency
                    call_command("anonymize_db", yes=True, password="DevPass2026!", stdout=StringIO())

                # Real PII must never be sent to db_audit during anonymization
                mock_write_event.assert_not_called()

            # Verify db_audit signals were reconnected after command finished
            Profile.objects.filter(pk=self.erasmus_profile.pk).first().save()
            audit_log = os.path.join(_AUDIT_TEMP_DIR, "db_audit.log")
            self.assertTrue(os.path.exists(audit_log))

        self.esner_profile.refresh_from_db()
        self.erasmus_profile.refresh_from_db()
        self.document.refresh_from_db()
        self.esncard.refresh_from_db()
        self.account.refresh_from_db()
        self.event.refresh_from_db()
        self.subscription.refresh_from_db()
        self.external_sub.refresh_from_db()
        self.tx_quota.refresh_from_db()
        self.tx_esncard.refresh_from_db()
        self.tx_deposit.refresh_from_db()
        self.sumup_refund.refresh_from_db()
        self.reimbursement.refresh_from_db()
        self.wishlist.refresh_from_db()

        # Profiles anonymized while preserving usability flags
        self.assertTrue(self.esner_profile.email.endswith("@esnpolimi.it"))
        self.assertNotEqual(self.esner_profile.email, "mario.rossi@esnpolimi.it")
        self.assertNotEqual(self.esner_profile.name, "Mario")
        self.assertNotEqual(self.esner_profile.surname, "Rossi")
        self.assertNotEqual(self.esner_profile.person_code, "10123456")
        self.assertNotEqual(self.esner_profile.matricola_number, "987654")
        self.assertNotEqual(self.esner_profile.domicile, "Via Roma 10, Milano")
        self.assertTrue(self.esner_profile.is_esner)
        self.assertTrue(self.esner_profile.email_is_verified)
        self.assertEqual(self.esner_profile.country, "IT")

        self.assertTrue(self.erasmus_profile.email.endswith("@example.test"))
        self.assertNotEqual(self.erasmus_profile.name, "Anna")
        self.assertNotEqual(self.erasmus_profile.surname, "Garcia")
        self.assertNotEqual(self.erasmus_profile.phone_number, "611223344")
        self.assertNotEqual(self.erasmus_profile.whatsapp_number, "699887766")

        # User PK/FK relations intact and login works with new email + dev password
        user = User.objects.get(profile=self.esner_profile)
        self.assertEqual(user.profile_id, self.esner_profile.email)
        self.assertTrue(user.groups.filter(name="Board").exists())
        self.assertTrue(user.check_password("DevPass2026!"))
        self.assertFalse(user.check_password("RealProdPassword99!"))
        self.assertEqual(self.account.changed_by_id, user.pk)
        self.assertEqual(self.tx_quota.executor_id, user.pk)
        self.assertEqual(self.reimbursement.user_id, user.pk)
        self.assertEqual(ContentSection.objects.first().created_by_id, user.pk)
        self.assertEqual(ContentLink.objects.first().created_by_id, user.pk)
        self.assertEqual(WhatsAppConfig.objects.first().updated_by_id, user.pk)
        oidc_client = Client.objects.get(client_id="wiki-client")
        self.assertEqual(oidc_client.owner_id, user.pk)
        self.assertEqual(oidc_client.contact_email, "oidc-contact@example.test")

        # Transient auth/admin/session/OIDC tables cleared before new login
        self.assertEqual(Session.objects.count(), 0)
        self.assertEqual(LogEntry.objects.count(), 0)
        self.assertEqual(BlacklistedToken.objects.count(), 0)
        self.assertEqual(OutstandingToken.objects.count(), 0)
        self.assertEqual(Code.objects.count(), 0)
        self.assertEqual(Token.objects.count(), 0)
        self.assertEqual(UserConsent.objects.count(), 0)

        client = APIClient()
        login_res = client.post(
            "/backend/login/",
            {"email": self.esner_profile.email, "password": "DevPass2026!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertIn("access", login_res.data)

        # Document & ESNcard
        self.assertNotEqual(self.document.number, "AB1234567")
        self.assertNotEqual(self.esncard.number, "IT-POLI-99999")
        self.assertGreaterEqual(len(self.esncard.number), 8)
        self.assertLessEqual(len(self.esncard.number), 14)

        # Event & WhatsAppConfig
        self.assertTrue(self.event.whatsapp_group_link.startswith("https://chat.whatsapp.com/"))
        self.assertNotIn("SecretRealInvite123", self.event.whatsapp_group_link)
        self.assertNotIn("RealGlobalGroup999", WhatsAppConfig.objects.first().whatsapp_link)

        # Subscriptions
        self.assertNotIn("Lucia", self.subscription.form_notes)
        self.assertNotIn("333999888", self.subscription.notes)
        self.assertNotEqual(self.subscription.sumup_checkout_id, "chk_live_secret_123")
        self.assertEqual(self.subscription.form_data["Size"], "M")
        self.assertNotIn("Noci", self.subscription.form_data["Allergies"])
        self.assertNotIn("real-passport-id", self.subscription.form_data["PassportScan"])
        self.assertEqual(self.subscription.form_data["CardNum"], self.esncard.number)
        self.assertEqual(self.subscription.additional_data["BusNumber"], 2)
        self.assertTrue(self.subscription.additional_data["whatsapp_link_email_sent"])
        self.assertNotIn("Elena", self.subscription.additional_data["ExtraNotes"])
        self.assertEqual(validate_field_data(self.event.fields, self.subscription.form_data, "form"), [])
        self.assertEqual(
            validate_field_data(
                self.event.fields,
                {k: v for k, v in self.subscription.additional_data.items() if k != "whatsapp_link_email_sent"},
                "additional",
            ),
            [],
        )

        self.assertNotEqual(self.external_sub.external_first_name, "Luca")
        self.assertNotEqual(self.external_sub.external_last_name, "Verdi")
        self.assertNotEqual(self.external_sub.external_esncard_number, "EXT-REAL-777")
        self.assertNotEqual(self.external_sub.external_whatsapp_number, "+39 3471234567")

        # Transactions & Reimbursements & Balances preserved
        self.assertEqual(self.account.balance, Decimal("179.00"))
        self.assertNotIn("Anna", self.tx_quota.description)
        self.assertNotIn("Garcia", self.tx_quota.description)
        self.assertEqual(self.tx_quota.receipt_link, "")
        self.assertNotEqual(self.subscription.sumup_transaction_id, "tx_live_secret_456")
        self.assertEqual(self.tx_quota.sumup_transaction_id, self.subscription.sumup_transaction_id)
        self.assertEqual(self.sumup_refund.sumup_transaction_id, self.subscription.sumup_transaction_id)
        self.assertNotIn("Anna", self.sumup_refund.notes)
        self.assertNotIn("333999888", self.sumup_refund.notes)
        self.assertIn("smarrita", self.tx_esncard.description.lower())
        self.assertNotIn("Anna", self.tx_esncard.description)
        self.assertNotIn("IT60X", self.tx_deposit.description)
        self.assertNotIn("mario.rossi@gmail.com", self.reimbursement.description)
        self.assertEqual(self.reimbursement.receipt_link, "")

        # Wishlist
        self.assertEqual(self.wishlist.email, self.erasmus_profile.email)
        self.assertNotEqual(self.wishlist.first_name, "Anna")
        self.assertNotIn("Venezia", self.wishlist.message)
