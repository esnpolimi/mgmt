import logging
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from profiles.models import Profile, BaseEntity

logger = logging.getLogger(__name__)


class Settings(models.Model):
    esncard_release_fee = models.DecimalField(max_digits=9, decimal_places=2, default=15.0)
    esncard_lost_fee = models.DecimalField(max_digits=9, decimal_places=2, default=4.0)

    class Meta:
        verbose_name = 'Settings'
        verbose_name_plural = 'Settings'

    @classmethod
    def get(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        if created:
            obj.esncard_release_fee = 15.0
            obj.esncard_lost_fee = 4.0
            obj.save(update_fields=['esncard_release_fee', 'esncard_lost_fee'])
        return obj


class ESNcard(BaseEntity):
    id = models.AutoField(primary_key=True)
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE)
    number = models.CharField(max_length=15, unique=True)

    class Meta:
        verbose_name = "ESNcard"
        verbose_name_plural = "ESNcards"

    @property
    def expiration(self):
        return date(self.created_at.year + 1 if self.created_at.month >= 9 else self.created_at.year, 9, 1)

    @property
    def is_valid(self):
        return date.today() < self.expiration

    @property
    def membership_year(self):
        return str(self.expiration.year - 1) + '/' + str(self.expiration.year)

    def __str__(self):
        return f"{self.number} - {self.profile.name} {self.profile.surname}"


class Account(BaseEntity):
    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=64, unique=True)
    changed_by = models.ForeignKey('users.User', on_delete=models.CASCADE)

    class Status(models.TextChoices):
        open = "open", _("open")
        closed = "closed", _("closed")

    status = models.CharField(choices=Status.choices, max_length=8, default="closed")
    balance = models.DecimalField(max_digits=9, decimal_places=2, default=0.0)
    visible_to_groups = models.ManyToManyField(Group)

    def is_visible_to_user(self, user):
        return self.visible_to_groups.filter(user=user).exists() or not self.visible_to_groups.exists()

    def __str__(self):
        return f"Account {self.name}"


class Transaction(BaseEntity):
    class TransactionType(models.TextChoices):
        SUBSCRIPTION = "subscription", _("Subscription")
        ESNCARD = "esncard", _("ESNcard")
        RIMBORSO_ESNCARD = "rimborso_esncard", _("Rimborso ESNcard")
        DEPOSIT = "deposit", _("Deposit")  # Manual deposit (not cauzione)
        WITHDRAWAL = "withdrawal", _("Withdrawal")
        REIMBURSEMENT = "reimbursement", _("Reimbursement"),
        CAUZIONE = "cauzione", _("Cauzione")  # Subscription deposit (cauzione)
        RIMBORSO_CAUZIONE = "rimborso_cauzione", _("Rimborso Cauzione"),
        RIMBORSO_QUOTA = "rimborso_quota", _("Rimborso Quota")
        SERVICE = "service", _("Service")
        RIMBORSO_SERVICE = "rimborso_service", _("Rimborso Service")

    id = models.AutoField(primary_key=True)
    type = models.CharField(max_length=30, choices=TransactionType.choices, default=TransactionType.DEPOSIT)
    subscription = models.ForeignKey('events.Subscription', null=True, blank=True, on_delete=models.SET_NULL)
    esncard = models.ForeignKey(ESNcard, null=True, blank=True, on_delete=models.SET_NULL)
    executor = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)
    account = models.ForeignKey('Account', on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    description = models.TextField(max_length=1024)

    # Reference to an Event for manual deposit/withdrawal operations
    event_reference_manual = models.ForeignKey('events.Event', null=True, blank=True, on_delete=models.SET_NULL)

    # Optional receipt link (uploaded file stored on Drive)
    receipt_link = models.URLField(max_length=512, blank=True)
    sumup_transaction_id = models.CharField(max_length=255, blank=True, null=True)
    sumup_original_amount = models.DecimalField(max_digits=9, decimal_places=2, blank=True, null=True)
    sumup_original_type = models.CharField(max_length=30, blank=True, null=True)

    def clean(self):
        # Validate fields based on transaction type
        if self.type == self.TransactionType.SUBSCRIPTION and not self.subscription:
            raise ValidationError("Le transazioni di Iscrizione devono avere un'Iscrizione.")
        if self.type == self.TransactionType.SERVICE and not self.subscription:
            raise ValidationError("Le transazioni di Servizi devono avere un'Iscrizione.")
        if self.type == self.TransactionType.RIMBORSO_SERVICE and not self.subscription:
            raise ValidationError("Le transazioni di Rimborso Servizi devono avere un'Iscrizione.")
        if self.type == self.TransactionType.ESNCARD and not self.esncard:
            raise ValidationError("Le transazioni di Emissione ESNcard devono avere una ESNcard.")
        if self.type == self.TransactionType.RIMBORSO_ESNCARD:
            if self.subscription:
                raise ValidationError("Le transazioni di Rimborso ESNcard non devono avere un'Iscrizione.")
            if self.esncard:
                raise ValidationError("Le transazioni di Rimborso ESNcard non devono avere una ESNcard associata.")
            if self.amount is not None and Decimal(str(self.amount)) >= 0:
                raise ValidationError("Le transazioni di Rimborso ESNcard devono avere un importo negativo.")
        if self.type == self.TransactionType.CAUZIONE:
            if not self.subscription:
                raise ValidationError("Le transazioni di Cauzione devono avere un'Iscrizione.")
            if self.esncard:
                raise ValidationError("Le transazioni di Cauzione non devono avere una ESNcard.")
        if self.type == self.TransactionType.DEPOSIT:
            if self.subscription or self.esncard:
                raise ValidationError("Le transazioni di Deposito manuale non devono avere un'Iscrizione o una ESNcard.")
        if self.type == self.TransactionType.WITHDRAWAL:
            if self.subscription or self.esncard:
                raise ValidationError("Le transazioni di Prelievo non devono avere un'Iscrizione o una ESNcard.")
        if self.account.status == "closed":
            raise PermissionDenied("La cassa è chiusa.")
        if self.event_reference_manual:
            # Only allowed for manual deposit / withdrawal
            if self.type not in (self.TransactionType.DEPOSIT, self.TransactionType.WITHDRAWAL):
                raise ValidationError("event_reference_manual consentito solo per deposit o withdrawal.")
            # Must remain a pure manual transaction (no subscription / esncard)
            if self.subscription or self.esncard:
                raise ValidationError("Le transazioni manuali legate a un evento non devono avere iscrizioni o ESNcards associate.")
        # Prevent negative balance for all transaction types except manual withdrawals
        if self.type != self.TransactionType.WITHDRAWAL:
            amount = Decimal(str(self.amount))
            balance = Decimal(str(self.account.balance))
            if amount < 0 and abs(amount) > balance:
                raise ValidationError("Il saldo non può andare in negativo.")
            if amount + balance < 0:
                raise ValidationError("Il saldo non può andare in negativo.")
        super(Transaction, self).clean()

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.subscription_id:
                from events.models import Subscription
                Subscription.objects.select_for_update().get(pk=self.subscription_id)
                pending = SumUpRefund.objects.filter(subscription_id=self.subscription_id, status='pending')
                is_sumup_refund = (
                    not self.pk
                    and self.type in (
                        self.TransactionType.RIMBORSO_QUOTA,
                        self.TransactionType.RIMBORSO_CAUZIONE,
                        self.TransactionType.RIMBORSO_SERVICE,
                    )
                    and pending.filter(sumup_transaction_id=self.sumup_transaction_id).exists()
                )
                if pending.exists() and not is_sumup_refund:
                    raise ValidationError('Un rimborso SumUp è in corso o ha esito incerto.')
            self.clean()
            if self.pk:
                # Lock current stored version
                original_transaction = Transaction.objects.select_for_update().get(pk=self.pk)
                if original_transaction.account_id != self.account_id:
                    # Move transaction from old to new account:
                    # 1. Revert effect on old account
                    old_acc = original_transaction.account
                    old_acc.balance = Decimal(str(old_acc.balance)) - Decimal(str(original_transaction.amount))
                    old_acc.save(update_fields=['balance'])
                    # 2. Apply full effect on new account
                    self.account.balance = Decimal(str(self.account.balance)) + Decimal(str(self.amount))
                    logger.info(f"Log: moved transaction of €{self.amount} from account {old_acc.name} to {self.account.name}, new balance: €{self.account.balance}")
                else:
                    # Same account: only apply difference
                    amount_difference = Decimal(str(self.amount)) - Decimal(str(original_transaction.amount))
                    self.account.balance = Decimal(str(self.account.balance)) + amount_difference
                    logger.info(f"Log: updated transaction of €{self.amount} on account {self.account.name}, new balance: €{self.account.balance}")
            else:
                # New transaction
                self.account.balance = Decimal(str(self.account.balance)) + Decimal(str(self.amount))
                logger.info(f"Log: new transaction of €{self.amount} on account {self.account.name}, new balance: €{self.account.balance}")
            self.account.save(update_fields=['balance'])
            super(Transaction, self).save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            if self.subscription_id:
                from events.models import Subscription
                Subscription.objects.select_for_update().get(pk=self.subscription_id)
                if SumUpRefund.objects.filter(subscription_id=self.subscription_id, status='pending').exists():
                    raise ValidationError('Un rimborso SumUp è in corso o ha esito incerto.')
            self.account.balance = Decimal(str(self.account.balance)) - Decimal(str(self.amount))
            self.account.save()
            super(Transaction, self).delete(*args, **kwargs)


class ReimbursementRequest(models.Model):
    PAYMENT_CHOICES = [
        ("cash", "Contanti"),
        ("paypal", "PayPal"),
        ("bonifico", "Bonifico"),
    ]
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    payment = models.CharField(max_length=16, choices=PAYMENT_CHOICES)
    description = models.TextField(max_length=1024)
    receipt_link = models.URLField(max_length=512, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    account = models.ForeignKey('Account', null=True, blank=True, on_delete=models.SET_NULL)
    reimbursement_transaction = models.OneToOneField(
        'Transaction', null=True, blank=True, on_delete=models.SET_NULL, related_name='reimbursement_request'
    )

    def __str__(self):
        return f"Reimbursement {self.id} by {self.user} - {self.amount} EUR"

    @property
    def is_reimbursed(self):
        return self.reimbursement_transaction is not None


class SumUpRefund(models.Model):
    subscription = models.ForeignKey('events.Subscription', on_delete=models.PROTECT)
    sumup_transaction_id = models.CharField(max_length=255)
    executor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    items = models.JSONField()
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    status = models.CharField(max_length=16, default='pending')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
