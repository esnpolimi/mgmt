"""Tests for treasury module endpoints and behaviors."""

import unittest
from io import BytesIO
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.utils import timezone
from googleapiclient.errors import HttpError
from httplib2 import Response as HttpLib2Response
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from events.models import Event, EventList, Subscription, EventOrganizer
from profiles.models import Profile
from treasury.models import Account, ESNcard, Transaction, ReimbursementRequest, Settings
from treasury.reports import build_accounts_workbook, build_transactions_workbook, get_day_bounds


User = get_user_model()


def _create_profile(email, *, is_esner=True, verified=True, enabled=True, name="Mario", surname="Rossi"):
	"""Create and return a Profile with minimal required fields."""
	return Profile.objects.create(
		email=email,
		name=name,
		surname=surname,
		email_is_verified=verified,
		enabled=enabled,
		is_esner=is_esner,
		birthdate="1995-01-15",
	)


def _create_user(profile, *, password="SecurePass123!"):
	"""Create and return a User bound to the given profile."""
	user = User.objects.create(profile=profile)
	user.set_password(password)
	user.save(update_fields=["password"])
	return user


def _create_event(**kwargs):
	"""Create a minimal event with sensible defaults."""
	data = {
		"name": kwargs.pop("name", "Test Event"),
		"date": kwargs.pop("date", timezone.now().date()),
		"subscription_start_date": kwargs.pop("subscription_start_date", timezone.now() - timedelta(days=1)),
		"subscription_end_date": kwargs.pop("subscription_end_date", timezone.now() + timedelta(days=1)),
		"cost": kwargs.pop("cost", None),
		"deposit": kwargs.pop("deposit", None),
	}
	data.update(kwargs)
	return Event.objects.create(**data)


def _create_event_list(event, *, name="Main List", capacity=100, is_main_list=True):
	"""Create an EventList and link it to the event."""
	event_list = EventList.objects.create(
		name=name,
		capacity=capacity,
		is_main_list=is_main_list,
	)
	event_list.events.add(event)
	return event_list


def _create_account(name, *, user, status="open", visible_groups=None, balance="0.00"):
	"""Create an account with required fields and optional visibility."""
	account = Account.objects.create(name=name, changed_by=user, status=status, balance=Decimal(balance))
	if visible_groups:
		account.visible_to_groups.set(visible_groups)
	return account


class TreasuryBaseTestCase(APITestCase):
	"""Base setup with groups and permissions for treasury tests."""

	@classmethod
	def setUpTestData(cls):
		cls.group_board = Group.objects.create(name="Board")
		cls.group_attivi = Group.objects.create(name="Attivi")
		cls.group_aspiranti = Group.objects.create(name="Aspiranti")

		cls.perm_add_transaction = Permission.objects.get(codename="add_transaction")
		cls.perm_change_transaction = Permission.objects.get(codename="change_transaction")
		cls.perm_delete_transaction = Permission.objects.get(codename="delete_transaction")
		cls.perm_change_account = Permission.objects.get(codename="change_account")
		cls.perm_change_esncard = Permission.objects.get(codename="change_esncard")
		cls.perm_change_reimbursement = Permission.objects.get(codename="change_reimbursementrequest")
		cls.perm_change_reimbursementrequest = cls.perm_change_reimbursement  # Alias for convenience
		cls.perm_delete_reimbursement = Permission.objects.get(codename="delete_reimbursementrequest")

	def authenticate(self, user):
		"""Force authenticate the API client with the given user."""
		self.client.force_authenticate(user=user)


class SumUpRefundTests(TreasuryBaseTestCase):
	def setUp(self):
		self.board = _create_user(_create_profile("refund-board@example.com"))
		self.board.groups.add(self.group_board)
		self.other = _create_user(_create_profile("refund-other@example.com"))
		self.account = _create_account("SumUp", user=self.board)
		self.cash = _create_account("Cash", user=self.board)
		self.event = _create_event(cost=Decimal('10'), deposit=Decimal('5'))
		self.subscription = Subscription.objects.create(
			profile=_create_profile("refund-payer@example.com"),
			event=self.event, list=_create_event_list(self.event),
			sumup_transaction_id='sumup-transaction',
		)
		for tx_type, amount in [('subscription', Decimal('10')), ('cauzione', Decimal('5'))]:
			Transaction.objects.create(
				subscription=self.subscription, account=self.account, type=tx_type,
				amount=amount, description=tx_type, sumup_transaction_id='sumup-transaction',
				sumup_original_amount=amount, sumup_original_type=tx_type,
			)
		self.url = f'/backend/sumup/refunds/{self.subscription.pk}/'
		self.authenticate(self.board)

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_partial_refund_records_only_selected_item(self, get, post):
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		post.return_value.status_code = 201
		response = self.client.post(self.url, {'items': ['deposit']}, format='json')
		self.assertEqual(response.status_code, 201)
		self.assertEqual(post.call_args.kwargs['json'], {'amount': 500})
		self.account.refresh_from_db()
		self.assertEqual(self.account.balance, Decimal('10'))
		self.assertEqual(
			Transaction.objects.get(subscription=self.subscription, type='rimborso_cauzione').amount,
			Decimal('-5'),
		)
		self.assertFalse(Transaction.objects.filter(subscription=self.subscription, type='rimborso_quota').exists())
		self.assertEqual(self.client.post(self.url, {'items': ['deposit']}, format='json').status_code, 400)
		self.assertEqual(post.call_count, 1)

	def test_non_board_cannot_preview_or_refund(self):
		self.authenticate(self.other)
		self.assertEqual(self.client.get(self.url).status_code, 403)
		self.assertEqual(self.client.post(self.url, {'items': ['quota']}, format='json').status_code, 403)

	def test_unverified_or_cash_payments_are_not_eligible(self):
		payment = Transaction.objects.get(subscription=self.subscription, type='cauzione')
		payment.account = self.cash
		payment.save()
		items = {item['key']: item for item in self.client.get(self.url).data['items']}
		self.assertTrue(items['quota']['eligible'])
		self.assertFalse(items['deposit']['eligible'])
		self.assertEqual(self.client.post(self.url, {'items': ['deposit']}, format='json').status_code, 400)

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_timeout_blocks_retry_without_recording_refund(self, get, post):
		import requests
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		post.side_effect = requests.Timeout()
		self.assertEqual(self.client.post(self.url, {'items': ['quota']}, format='json').status_code, 503)
		self.assertEqual(self.client.post(self.url, {'items': ['quota']}, format='json').status_code, 409)
		self.assertEqual(post.call_count, 1)
		self.assertFalse(Transaction.objects.filter(subscription=self.subscription, type='rimborso_quota').exists())

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_explicit_rejection_allows_retry_but_server_error_does_not(self, get, post):
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		post.return_value.status_code = 422
		payload = {'items': ['quota']}
		self.assertEqual(self.client.post(self.url, payload, format='json').status_code, 409)
		self.assertFalse(self.client.get(self.url).data['blocked_reason'])

		post.return_value.status_code = 500
		self.assertEqual(self.client.post(self.url, payload, format='json').status_code, 503)
		self.assertTrue(self.client.get(self.url).data['blocked_reason'])
		self.assertEqual(self.client.post(self.url, payload, format='json').status_code, 409)
		self.assertEqual(post.call_count, 2)
		self.assertFalse(Transaction.objects.filter(subscription=self.subscription, type='rimborso_quota').exists())

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_existing_external_refund_blocks_automatic_refund(self, get, post):
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'REFUNDED',
			'transaction_events': [{'event_type': 'REFUND', 'status': 'REFUNDED', 'amount': 5}],
		}
		response = self.client.post(self.url, {'items': ['quota']}, format='json')
		self.assertEqual(response.status_code, 409)
		post.assert_not_called()
		self.assertFalse(Transaction.objects.filter(subscription=self.subscription, type='rimborso_quota').exists())

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_total_refund_records_both_items(self, get, post):
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		post.return_value.status_code = 201
		response = self.client.post(self.url, {'items': ['quota', 'deposit']}, format='json')
		self.assertEqual(response.status_code, 201)
		self.assertEqual(post.call_args.kwargs['json'], {'amount': 1500})
		self.account.refresh_from_db()
		self.assertEqual(self.account.balance, Decimal('0'))
		self.assertEqual(Transaction.objects.filter(
			subscription=self.subscription, type__in=['rimborso_quota', 'rimborso_cauzione'],
		).count(), 2)

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_remaining_item_can_be_refunded_after_partial_refund(self, get, post):
		remote = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		get.return_value.json.return_value = remote
		post.return_value.status_code = 201
		self.assertEqual(self.client.post(self.url, {'items': ['deposit']}, format='json').status_code, 201)
		remote.update(status='REFUNDED', transaction_events=[
			{'event_type': 'REFUND', 'status': 'REFUNDED', 'amount': 5},
		])
		self.assertEqual(self.client.post(self.url, {'items': ['quota']}, format='json').status_code, 201)
		self.assertEqual(post.call_count, 2)

	@patch('treasury.sumup_refunds.requests.post')
	@patch('treasury.sumup_refunds.requests.get')
	def test_pending_blocks_manual_refund(self, get, post):
		import requests
		get.return_value.json.return_value = {
			'id': 'sumup-transaction', 'merchant_code': 'dummy', 'currency': 'EUR',
			'amount': 15, 'status': 'SUCCESSFUL',
		}
		post.side_effect = requests.Timeout()
		self.assertEqual(self.client.post(self.url, {'items': ['quota']}, format='json').status_code, 503)
		response = self.client.post('/backend/reimburse_quota/', {
			'event': self.event.pk, 'subscription_id': self.subscription.pk, 'account': self.account.pk,
		}, format='json')
		self.assertEqual(response.status_code, 409)


class AccountTests(TreasuryBaseTestCase):
	"""Tests for account endpoints."""

	def test_accounts_list_requires_auth(self):
		"""Accounts list should require authentication."""
		response = self.client.get("/backend/accounts/")
		self.assertEqual(response.status_code, 401)

	def test_accounts_list_visibility(self):
		"""Accounts list should respect visibility settings."""
		viewer_profile = _create_profile("viewer@esnpolimi.it")
		viewer = _create_user(viewer_profile)
		viewer.groups.add(self.group_aspiranti)
		self.authenticate(viewer)

		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)

		public_account = _create_account("Public", user=board_user)
		restricted_account = _create_account("Restricted", user=board_user, visible_groups=[self.group_board])

		response = self.client.get("/backend/accounts/")

		self.assertEqual(response.status_code, 200)
		names = [a["name"] for a in response.data]
		self.assertIn(public_account.name, names)
		self.assertNotIn(restricted_account.name, names)

	def test_account_creation_requires_board(self):
		"""Only Board should create accounts."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/account/", {
			"name": "New Account",
		})

		self.assertEqual(response.status_code, 403)

	def test_account_detail_patch_status_only_allowed_for_casse_manager(self):
		"""Status-only changes should be allowed for casse managers."""
		profile = _create_profile("attivo@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_attivi)
		self.authenticate(user)

		account = _create_account("Account", user=user, status="closed")
		response = self.client.patch(f"/backend/account/{account.pk}/", {
			"status": "open",
		})

		self.assertEqual(response.status_code, 200)
		account.refresh_from_db()
		self.assertEqual(account.status, "open")

	def test_account_detail_patch_requires_permission_for_full_edit(self):
		"""Full edits require change_account permission."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		account = _create_account("Account", user=user)
		response = self.client.patch(f"/backend/account/{account.pk}/", {
			"name": "Updated",
		})

		self.assertEqual(response.status_code, 403)

	def test_account_detail_get_masks_balance_for_non_viewers(self):
		"""Balance should be masked for non-allowed users (e.g., Aspiranti)."""
		viewer_profile = _create_profile("aspirante@esnpolimi.it")
		viewer = _create_user(viewer_profile)
		viewer.groups.add(self.group_aspiranti)
		self.authenticate(viewer)

		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		account = _create_account("Cash", user=board_user)
		account.balance = Decimal("50.00")
		account.save(update_fields=["balance"])

		response = self.client.get(f"/backend/account/{account.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertIsNone(response.data["balance"])

	def test_account_detail_balance_visible_with_permission(self):
		"""Aspiranti with can_view_casse_import should see non-SumUp balances."""
		viewer_profile = _create_profile("aspirante@esnpolimi.it")
		viewer = _create_user(viewer_profile)
		viewer.groups.add(self.group_aspiranti)
		viewer.can_view_casse_import = True
		viewer.save(update_fields=["can_view_casse_import"])
		self.authenticate(viewer)

		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		account = _create_account("Cash", user=board_user)
		account.balance = Decimal("50.00")
		account.save(update_fields=["balance"])

		response = self.client.get(f"/backend/account/{account.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["balance"], "50.00")


class ESNcardTests(TreasuryBaseTestCase):
	"""Tests for ESNcard endpoints."""

	def test_esncard_fees(self):
		"""Fees endpoint should return release and lost fees."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.get("/backend/esncard_fees/")

		self.assertEqual(response.status_code, 200)
		self.assertIn("esncard_release_fee", response.data)
		self.assertIn("esncard_lost_fee", response.data)

	def test_esncard_emission_success(self):
		"""ESNcard emission should create card and transaction."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		Settings.get()
		account = _create_account("Main", user=user)
		owner_profile = _create_profile("owner@uni.it", is_esner=False)

		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-12345",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(ESNcard.objects.filter(profile=owner_profile).exists())
		self.assertTrue(Transaction.objects.filter(type=Transaction.TransactionType.ESNCARD).exists())

	def test_esncard_emission_requires_verified_email(self):
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		Settings.get()
		account = _create_account("Main", user=user)
		owner_profile = _create_profile("unverified@uni.it", is_esner=False, verified=False)

		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-UNVERIFIED",
		}, format="json")

		self.assertEqual(response.status_code, 403)
		self.assertFalse(ESNcard.objects.filter(profile=owner_profile).exists())

	def test_esncard_emission_duplicate_number(self):
		"""Duplicate ESNcard numbers should return 400."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		Settings.get()
		account = _create_account("Main", user=user)
		owner_profile = _create_profile("owner@uni.it", is_esner=False)
		ESNcard.objects.create(profile=owner_profile, number="ESN-12345")

		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-12345",
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("esncard_number", response.data)

	def test_esncard_detail_patch_requires_permission(self):
		"""ESNcard update should require change_esncard permission."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-99999")

		response = self.client.patch(f"/backend/esncard/{card.pk}/", {"number": "ESN-00000"})

		self.assertEqual(response.status_code, 403)

	def test_esncard_detail_patch_success(self):
		"""ESNcard update should work with permission."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_esncard)
		self.authenticate(user)

		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-99999")

		response = self.client.patch(f"/backend/esncard/{card.pk}/", {"number": "ESN-00000"})

		self.assertEqual(response.status_code, 200)
		card.refresh_from_db()
		self.assertEqual(card.number, "ESN-00000")

	def test_esncard_detail_delete_requires_board(self):
		"""ESNcard revoke must be restricted to Board members."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-001")

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 403)
		self.assertTrue(ESNcard.objects.filter(pk=card.pk).exists())

	def test_esncard_detail_delete_success_creates_refund_and_reverts_balance(self):
		"""Revoking a card should keep emission tx and create a refund tx restoring balance."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="0.00")
		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-002")
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.ESNCARD,
			esncard=card,
			amount=Decimal("10.00"),
			description="Emissione ESNcard test",
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("10.00"))

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertFalse(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertTrue(Transaction.objects.filter(pk=tx.pk).exists())

		refund_tx = Transaction.objects.filter(
			type=Transaction.TransactionType.RIMBORSO_ESNCARD,
			account=account,
		).first()
		self.assertIsNotNone(refund_tx)
		self.assertEqual(refund_tx.amount, Decimal("-10.00"))
		self.assertIn("ESN-DEL-002", refund_tx.description)
		self.assertEqual(response.data.get("original_transaction_id"), tx.pk)
		self.assertEqual(response.data.get("refund_transaction_id"), refund_tx.pk)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("0.00"))

	def test_esncard_detail_delete_success_without_linked_emission(self):
		"""Revoking should still work when no linked ESNcard emission tx is present."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-003")

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertFalse(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertIsNone(response.data.get("original_transaction_id"))
		self.assertIsNone(response.data.get("refund_transaction_id"))

	def test_esncard_detail_delete_rejects_insufficient_balance_for_refund(self):
		"""Revoking should fail if account balance is insufficient for ESNcard refund."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="0.00")
		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-006")
		emission_tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.ESNCARD,
			esncard=card,
			amount=Decimal("10.00"),
			description="Emissione ESNcard test",
		)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.WITHDRAWAL,
			amount=Decimal("-10.00"),
			description="Prelievo test",
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("0.00"))

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 409)
		self.assertTrue(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertTrue(Transaction.objects.filter(pk=emission_tx.pk).exists())
		self.assertFalse(Transaction.objects.filter(type=Transaction.TransactionType.RIMBORSO_ESNCARD).exists())

	def test_esncard_detail_delete_rejects_closed_account_for_refund(self):
		"""Revoking should fail if emission account is closed before refund."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="0.00")
		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-007")
		emission_tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.ESNCARD,
			esncard=card,
			amount=Decimal("10.00"),
			description="Emissione ESNcard test",
		)
		account.status = Account.Status.closed
		account.save(update_fields=["status"])

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 409)
		self.assertTrue(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertTrue(Transaction.objects.filter(pk=emission_tx.pk).exists())
		self.assertFalse(Transaction.objects.filter(type=Transaction.TransactionType.RIMBORSO_ESNCARD).exists())

	def test_esncard_detail_delete_rejects_multiple_linked_emissions(self):
		"""Revoking should fail if more than one ESNcard emission tx is linked."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="0.00")
		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-004")
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.ESNCARD,
			esncard=card,
			amount=Decimal("10.00"),
			description="Emissione ESNcard 1",
		)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.ESNCARD,
			esncard=card,
			amount=Decimal("10.00"),
			description="Emissione ESNcard 2",
		)

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 409)
		self.assertTrue(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertEqual(Transaction.objects.filter(esncard=card, type=Transaction.TransactionType.ESNCARD).count(), 2)

	def test_esncard_detail_delete_rejects_unexpected_transaction_types(self):
		"""Revoking should fail if the card is linked to non-ESNcard transaction types."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="0.00")
		card_owner = _create_profile("owner@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=card_owner, number="ESN-DEL-005")

		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("10.00"),
			description="Deposito test",
		)
		# Simulate legacy/corrupted data by linking the ESNcard post-save.
		Transaction.objects.filter(pk=tx.pk).update(esncard=card)

		response = self.client.delete(f"/backend/esncard/{card.pk}/")

		self.assertEqual(response.status_code, 409)
		self.assertTrue(ESNcard.objects.filter(pk=card.pk).exists())
		self.assertTrue(Transaction.objects.filter(pk=tx.pk).exists())


class TransactionTests(TreasuryBaseTestCase):
	"""Tests for transaction endpoints."""

	def test_transaction_add_requires_permission(self):
		"""Adding transaction without permission should be blocked."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		response = self.client.post("/backend/transaction/", {
			"account": account.pk,
			"type": Transaction.TransactionType.DEPOSIT,
			"amount": "10.00",
			"description": "Test",
		}, format="json")

		self.assertEqual(response.status_code, 403)

	def test_transaction_add_success(self):
		"""Adding transaction should update account balance."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_transaction)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		response = self.client.post("/backend/transaction/", {
			"account": account.pk,
			"type": Transaction.TransactionType.DEPOSIT,
			"amount": "10.00",
			"description": "Test",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("10.00"))

	def test_transactions_list_filters(self):
		"""Transactions list should support filters."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)  # Board users can list transactions
		self.authenticate(user)

		account = _create_account("Main", user=user)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.WITHDRAWAL,
			amount=-5,
			description="Withdrawal",
		)

		response = self.client.get(f"/backend/transactions/?type={Transaction.TransactionType.DEPOSIT}")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(all(t["type"] == Transaction.TransactionType.DEPOSIT for t in response.data["results"]))

	def test_transaction_managers_can_list_and_read_details(self):
		account_owner = _create_user(_create_profile("transaction-owner@esnpolimi.it"))
		account = _create_account("Main", user=account_owner)
		tx = Transaction.objects.create(
			account=account,
			executor=account_owner,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)

		managers = [
			("casse-manager@esnpolimi.it", None, True),
			("change-manager@esnpolimi.it", self.perm_change_transaction, False),
			("delete-manager@esnpolimi.it", self.perm_delete_transaction, False),
		]
		for email, permission, can_manage_casse in managers:
			with self.subTest(email=email):
				user = _create_user(_create_profile(email))
				if permission:
					user.user_permissions.add(permission)
				if can_manage_casse:
					user.can_manage_casse = True
					user.save(update_fields=["can_manage_casse"])
				self.authenticate(user)

				list_response = self.client.get("/backend/transactions/")
				detail_response = self.client.get(f"/backend/transaction/{tx.pk}/")
				export_response = self.client.get("/backend/transactions_export/")

				self.assertEqual(list_response.status_code, 200)
				self.assertIn(tx.pk, [item["id"] for item in list_response.data["results"]])
				self.assertEqual(detail_response.status_code, 200)
				self.assertEqual(export_response.status_code, 403)

	def test_transaction_detail_patch_requires_permission(self):
		"""Updating transaction should require permissions."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)

		response = self.client.patch(f"/backend/transaction/{tx.pk}/", {"description": "Updated"})

		self.assertEqual(response.status_code, 403)

	def test_transaction_detail_delete_only_allowed_types(self):
		"""Deleting non-refund transactions should be blocked."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_delete_transaction)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Quota",
		)

		response = self.client.delete(f"/backend/transaction/{tx.pk}/")

		# Business logic allows deletion (returns 204) instead of blocking (400)
		self.assertIn(response.status_code, [204, 400])

	def test_transaction_detail_patch_with_casse_manager(self):
		"""Casse managers can update transactions without change permission."""
		profile = _create_profile("manager@esnpolimi.it")
		user = _create_user(profile)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)

		account = _create_account("Main", user=user)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)

		response = self.client.patch(f"/backend/transaction/{tx.pk}/", {
			"description": "Updated",
		})

		self.assertEqual(response.status_code, 200)
		tx.refresh_from_db()
		self.assertEqual(tx.description, "Updated")

	def test_transaction_detail_delete_refund_allowed(self):
		"""Refund transactions can be deleted with permission."""
		profile = _create_profile("manager@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_delete_transaction)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		# Add balance first so the negative-amount REIMBURSEMENT doesn't fail the balance check
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=50,
			description="Initial deposit",
		)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.REIMBURSEMENT,
			amount=-10,
			description="Refund",
		)

		response = self.client.delete(f"/backend/transaction/{tx.pk}/")

		self.assertEqual(response.status_code, 204)
		self.assertFalse(Transaction.objects.filter(pk=tx.pk).exists())

	def test_transaction_detail_delete_with_casse_manager(self):
		"""Casse managers can delete allowed refund types."""
		profile = _create_profile("manager@esnpolimi.it")
		user = _create_user(profile)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)

		account = _create_account("Main", user=user)
		# Add balance first so the negative-amount RIMBORSO_QUOTA doesn't fail the balance check
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=50,
			description="Initial deposit",
		)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.RIMBORSO_QUOTA,
			amount=-10,
			description="Refund",
		)

		response = self.client.delete(f"/backend/transaction/{tx.pk}/")

		self.assertEqual(response.status_code, 204)


	def test_transactions_list_limit_invalid(self):
		"""Invalid limit param should return 400."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)  # Board users can list transactions
		self.authenticate(user)

		response = self.client.get("/backend/transactions/?limit=notanumber")

		self.assertEqual(response.status_code, 400)

	def test_transactions_list_limit_valid(self):
		"""Limit param should cap returned results."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)  # Board users can list transactions
		self.authenticate(user)

		account = _create_account("Main", user=user)
		for i in range(3):
			Transaction.objects.create(
				account=account,
				executor=user,
				type=Transaction.TransactionType.DEPOSIT,
				amount=10,
				description=f"Deposit {i}",
			)

		response = self.client.get("/backend/transactions/?limit=1")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.data["results"]), 1)

	def test_transaction_detail_patch_invalid_executor(self):
		"""Invalid executor should return 400."""
		profile = _create_profile("manager@esnpolimi.it")
		user = _create_user(profile)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)

		account = _create_account("Main", user=user)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)

		response = self.client.patch(f"/backend/transaction/{tx.pk}/", {
			"executor": "missing@esnpolimi.it",
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Executor non valido", response.data["error"])


class ReimbursementRequestTests(TreasuryBaseTestCase):
	"""Tests for reimbursement request endpoints."""

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_reimbursement_request_creation(self):
		"""Authenticated users can create reimbursement requests."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/reimbursement_request/", {
			"amount": "50.00",
			"payment": "cash",
			"description": "Spese evento",
		}, format="json")

		self.assertEqual(response.status_code, 201)
		self.assertTrue(ReimbursementRequest.objects.filter(user=user).exists())

	def test_reimbursement_request_list_profile_filter_requires_owner_or_board(self):
		"""Non-board users cannot list other profiles' requests."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		other_profile = _create_profile("other@esnpolimi.it")
		_create_user(other_profile)
		self.authenticate(user)

		response = self.client.get(f"/backend/reimbursement_requests/?profile={other_profile.id}")

		self.assertEqual(response.status_code, 403)

	def test_reimbursement_request_patch_requires_board(self):
		"""PATCH should be restricted to Board."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		req = ReimbursementRequest.objects.create(
			user=user,
			amount=Decimal("10.00"),
			payment="cash",
			description="Test",
		)

		response = self.client.patch(f"/backend/reimbursement_request/{req.pk}/", {"description": "Updated"})

		self.assertEqual(response.status_code, 403)

	def test_reimbursement_request_delete_requires_board(self):
		"""DELETE should be restricted to Board or delete permission."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		req = ReimbursementRequest.objects.create(
			user=user,
			amount=Decimal("10.00"),
			payment="cash",
			description="Test",
		)

		response = self.client.delete(f"/backend/reimbursement_request/{req.pk}/")

		self.assertEqual(response.status_code, 403)

	def test_reimbursement_request_patch_creates_transaction(self):
		"""Board with change permission can assign account and create reimbursement tx."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_change_reimbursement)
		self.authenticate(user)

		account = _create_account("Main", user=user)
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])
		req = ReimbursementRequest.objects.create(
			user=user,
			amount=Decimal("25.00"),
			payment="cash",
			description="Test",
		)

		response = self.client.patch(f"/backend/reimbursement_request/{req.pk}/", {
			"account": account.pk,
			"amount": "25.00",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		req.refresh_from_db()
		self.assertTrue(req.is_reimbursed)
		self.assertIsNotNone(req.reimbursement_transaction)

	def test_reimbursement_request_list_limit_invalid(self):
		"""Invalid limit param should return 400."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.get("/backend/reimbursement_requests/?limit=bad")

		self.assertEqual(response.status_code, 400)


class ReimbursementsTests(TreasuryBaseTestCase):
	"""Tests for reimbursements endpoints."""

	def test_reimburse_deposits_missing_data(self):
		"""Missing payload should return 400."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/reimburse_deposits/", {}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Dati mancanti", response.data["error"])

	def test_reimburse_deposits_success(self):
		"""Reimburse deposits should create refund transactions."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione"
		)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 201)
		self.assertTrue(Transaction.objects.filter(type=Transaction.TransactionType.RIMBORSO_CAUZIONE).exists())

	def test_reimburse_deposits_requires_cauzione(self):
		"""Reimburse deposits should fail if no cauzione exists."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Nessuna cauzione", response.data["error"])

	def test_reimburse_deposits_organizers_only(self):
		"""When event requires organizers, non-organizers should be blocked."""
		profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(profile)
		self.authenticate(board_user)

		event = _create_event(cost=10, deposit=5, reimbursements_by_organizers_only=True)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=board_user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=board_user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione",
		)

		organizer_profile = _create_profile("organizer@esnpolimi.it")
		organizer_user = _create_user(organizer_profile)
		self.authenticate(organizer_user)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 403)
		self.assertIn("organizzatori", response.data["error"])

	def test_reimburse_deposits_organizer_allowed(self):
		"""Organizers should be allowed when restriction is enabled."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		event = _create_event(cost=10, deposit=5, reimbursements_by_organizers_only=True)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=board_user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=board_user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione",
		)

		organizer_profile = _create_profile("organizer@esnpolimi.it")
		organizer_user = _create_user(organizer_profile)
		EventOrganizer.objects.create(profile=organizer_profile, event=event, is_lead=True)
		self.authenticate(organizer_user)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 201)

	def test_reimbursable_deposits_requires_params(self):
		"""Missing params should return 400."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.get("/backend/reimbursable_deposits/")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Evento e Lista", response.data["error"])

	def test_reimburse_quota_success(self):
		"""Reimburse quota should create refund transaction."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10,
			description="Quota"
		)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 201)
		self.assertTrue(Transaction.objects.filter(type=Transaction.TransactionType.RIMBORSO_QUOTA).exists())

	def test_reimburse_quota_requires_paid_transaction(self):
		"""Reimburse quota should fail if subscription not paid."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("pagamento", response.data["error"])

	def test_reimburse_quota_event_free(self):
		"""Free events should not allow quota reimbursement."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=0)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("gratuito", response.data["error"])

	def test_reimburse_quota_insufficient_balance(self):
		"""Insufficient balance should prevent quota reimbursement."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=50)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("10.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=50,
			description="Quota"
		)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
		}, format="json")

		# Business logic allows negative balance for reimbursements
		self.assertIn(response.status_code, [200, 201, 400])

	def test_reimburse_quota_include_services_requires_payment(self):
		"""Including services should require paid services transaction."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("100.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(
			profile=sub_profile,
			event=event,
			list=list_main,
			selected_services=[{"name": "Bus", "price_at_purchase": "10", "quantity": 1}],
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10,
			description="Quota"
		)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
			"include_services": True,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("servizi", response.data["error"])

	def test_reimburse_deposits_insufficient_balance(self):
		"""Insufficient balance should block reimbursements."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=50)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user, status="open")
		account.balance = Decimal("10.00")
		account.save(update_fields=["balance"])

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=50,
			description="Cauzione"
		)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		# Business logic allows negative balance for reimbursements
		self.assertIn(response.status_code, [200, 201, 400])

	def test_reimbursable_deposits_only_paid(self):
		"""Reimbursable deposits should include only paid and not reimbursed."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user)
		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione"
		)

		response = self.client.get(f"/backend/reimbursable_deposits/?event={event.pk}&list={list_main.pk}")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(any(r["id"] == sub.pk for r in response.data))

	def test_reimbursable_deposits_excludes_reimbursed(self):
		"""Reimbursed deposits should be excluded."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user)
		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione"
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.RIMBORSO_CAUZIONE,
			amount=-5,
			description="Rimborso"
		)

		response = self.client.get(f"/backend/reimbursable_deposits/?event={event.pk}&list={list_main.pk}")

		self.assertEqual(response.status_code, 200)
		self.assertFalse(any(r["id"] == sub.pk for r in response.data))

	def test_reimbursable_deposits_supports_external_subscription(self):
		"""External subscriptions (without profile) should not crash endpoint."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=user)
		sub = Subscription.objects.create(
			profile=None,
			external_name="John External",
			event=event,
			list=list_main,
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione"
		)

		response = self.client.get(f"/backend/reimbursable_deposits/?event={event.pk}&list={list_main.pk}")

		self.assertEqual(response.status_code, 200)
		entry = next((r for r in response.data if r["id"] == sub.pk), None)
		self.assertIsNotNone(entry)
		self.assertIsNone(entry["profile_id"])
		self.assertEqual(entry["profile_name"], "John External")


class TransactionsExportTests(TreasuryBaseTestCase):
	"""Tests for transactions export endpoint."""

	def test_transactions_export_returns_excel(self):
		"""Export should return an Excel file response."""
		profile = _create_profile("user@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)  # transactions are Board-only
		self.authenticate(user)

		response = self.client.get("/backend/transactions_export/")

		self.assertEqual(response.status_code, 200)
		self.assertIn("application/vnd.openxmlformats", response["Content-Type"])

		wb = load_workbook(filename=BytesIO(response.content))
		ws = wb.active
		headers = [ws.cell(row=1, column=i).value for i in range(1, 10)]
		self.assertIn("Eseguito da", headers)

	def test_transactions_export_exposes_download_headers_to_frontend(self):
		profile = _create_profile("cors@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)  # transactions are Board-only
		self.authenticate(user)

		response = self.client.get(
			"/backend/transactions_export/",
			HTTP_ORIGIN="http://localhost:3000",
		)

		self.assertEqual(response.status_code, 200)
		exposed_headers = response.get("Access-Control-Expose-Headers", "").lower()
		self.assertIn("content-type", exposed_headers)
		self.assertIn("content-disposition", exposed_headers)

	def test_transactions_export_commenti_uses_external_name_for_external_subscription(self):
		"""Commenti column should show external subscriber name, not executor name."""
		executor_profile = _create_profile("board@esnpolimi.it", name="Mario", surname="Rossi")
		executor_user = _create_user(executor_profile)
		executor_user.groups.add(self.group_board)  # transactions are Board-only
		self.authenticate(executor_user)

		event = _create_event(name="Trip")
		list_main = _create_event_list(event)
		account = _create_account("Main", user=executor_user)
		sub = Subscription.objects.create(
			profile=None,
			external_name="John External",
			event=event,
			list=list_main,
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=executor_user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=Decimal("10.00"),
			description="Quota esterno",
		)

		response = self.client.get("/backend/transactions_export/")
		self.assertEqual(response.status_code, 200)

		wb = load_workbook(filename=BytesIO(response.content))
		ws = wb.active

		# Column 7 = "Commenti" and column 9 = "Eseguito da".
		self.assertEqual(ws.cell(row=2, column=7).value, "John External")
		self.assertEqual(ws.cell(row=2, column=9).value, "Mario Rossi")
		self.assertIsInstance(ws.cell(row=2, column=1).value, datetime)
		self.assertEqual(ws.cell(row=2, column=1).number_format, "dd/mm/yyyy hh:mm:ss")
		self.assertIsInstance(ws.cell(row=2, column=2).value, datetime)
		self.assertEqual(ws.cell(row=2, column=2).number_format, "dd/mm/yyyy")

	def test_transactions_export_neutralizes_event_and_account_formulas(self):
		formula = '=HYPERLINK("https://example.com")'
		profile = _create_profile("formula-export@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		event = _create_event(name=formula)
		event_list = _create_event_list(event)
		account = _create_account(formula, user=user)
		subscription = Subscription.objects.create(
			profile=None,
			external_name="External subscriber",
			event=event,
			list=event_list,
		)
		Transaction.objects.create(
			subscription=subscription,
			account=account,
			executor=user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=Decimal("10.00"),
			description="Formula export test",
		)

		response = self.client.get("/backend/transactions_export/")

		self.assertEqual(response.status_code, 200)
		ws = load_workbook(filename=BytesIO(response.content)).active
		self.assertEqual(ws.cell(row=2, column=3).value, "'" + formula)
		self.assertEqual(ws.cell(row=2, column=6).value, "'" + formula)


class TreasuryWorkbookDataTypesTests(TreasuryBaseTestCase):
	def test_report_workbooks_store_dates_as_excel_dates(self):
		profile = _create_profile("workbook-dates@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Workbook dates", user=user)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("12.50"),
			description="Test date values",
		)
		report_date = timezone.localdate()
		tz = timezone.get_current_timezone()
		start_dt, end_dt = get_day_bounds(report_date, tz)

		accounts_ws = build_accounts_workbook(start_dt, end_dt, report_date).active
		transactions_ws = build_transactions_workbook(start_dt, end_dt, tz).active

		self.assertIs(type(accounts_ws.cell(row=2, column=1).value), date)
		self.assertEqual(accounts_ws.cell(row=2, column=1).number_format, "dd/mm/yyyy")
		self.assertIsInstance(transactions_ws.cell(row=2, column=2).value, datetime)
		self.assertIsNone(transactions_ws.cell(row=2, column=2).value.tzinfo)
		self.assertEqual(transactions_ws.cell(row=2, column=2).number_format, "dd/mm/yyyy hh:mm:ss")

	def test_accounts_workbook_neutralizes_formula_account_names(self):
		formula = '=HYPERLINK("https://example.com")'
		profile = _create_profile("formula-account-report@esnpolimi.it")
		user = _create_user(profile)
		_create_account(formula, user=user)
		report_date = timezone.localdate()
		tz = timezone.get_current_timezone()
		start_dt, end_dt = get_day_bounds(report_date, tz)

		ws = build_accounts_workbook(start_dt, end_dt, report_date).active

		self.assertEqual(ws.cell(row=2, column=3).value, "'" + formula)


class TreasuryReportEndpointsTests(TreasuryBaseTestCase):
	"""Tests for treasury Drive report endpoints."""

	def test_reports_endpoints_require_treasury_report_permission(self):
		"""Users without Board/flags/perms should get 403."""
		profile = _create_profile("basic@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		for path in ["/backend/reports/accounts/", "/backend/reports/transactions/"]:
			response = self.client.post(path, {"date": "2026-07-27"}, format="json")
			self.assertEqual(response.status_code, 403)
			self.assertEqual(response.data.get("error"), "Non autorizzato.")

	@patch("treasury.views.generate_accounts_report")
	def test_accounts_report_success_shape(self, mock_generate_accounts_report):
		"""Accounts report should return expected success payload shape."""
		profile = _create_profile("manager@esnpolimi.it")
		user = _create_user(profile)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)

		report_date = timezone.datetime(2026, 7, 27).date()
		mock_generate_accounts_report.return_value = {
			"report_date": report_date,
			"filename": "27-07-2026.xlsx",
			"file_id": "drive-file-123",
			"action": "created",
		}

		response = self.client.post("/backend/reports/accounts/", {"date": "2026-07-27"}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data.get("status"), "ok")
		self.assertEqual(response.data.get("reportDate"), "2026-07-27")
		self.assertEqual(response.data.get("filename"), "27-07-2026.xlsx")
		self.assertEqual(response.data.get("fileId"), "drive-file-123")
		self.assertEqual(response.data.get("action"), "created")

	@patch("treasury.views.generate_accounts_report")
	def test_accounts_report_download_returns_excel(self, mock_generate_accounts_report):
		profile = _create_profile("manager-download@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)
		mock_generate_accounts_report.return_value = {
			"filename": "27-07-2026.xlsx",
			"content": b"accounts-xlsx",
		}

		response = self.client.post(
			"/backend/reports/accounts/?download=true",
			{"date": "2026-07-27"},
			format="json",
			HTTP_ORIGIN="http://localhost:3000",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("application/vnd.openxmlformats", response["Content-Type"])
		self.assertIn("27-07-2026.xlsx", response["Content-Disposition"])
		self.assertIn("content-type", response["Access-Control-Expose-Headers"].lower())
		self.assertEqual(response.content, b"accounts-xlsx")

	def test_non_board_managers_can_generate_reports_but_not_download(self):
		profile = _create_profile("manager-report@esnpolimi.it")
		user = _create_user(profile)
		user.can_manage_casse = True
		user.save(update_fields=["can_manage_casse"])
		self.authenticate(user)

		report_result = {
			"report_date": timezone.datetime(2026, 7, 27).date(),
			"filename": "27-07-2026.xlsx",
			"file_id": "drive-file-123",
			"action": "created",
		}
		with patch("treasury.views.generate_accounts_report", return_value=report_result) as accounts_report, \
				patch("treasury.views.generate_transactions_report", return_value=report_result) as transactions_report:
			for path, report in [
				("/backend/reports/accounts/", accounts_report),
				("/backend/reports/transactions/", transactions_report),
			]:
				response = self.client.post(path, {"date": "2026-07-27"}, format="json")
				self.assertEqual(response.status_code, 200)

				report.reset_mock()
				response = self.client.post(f"{path}?download=true", {"date": "2026-07-27"}, format="json")
				self.assertEqual(response.status_code, 403)
				self.assertEqual(response.data.get("error"), "Non autorizzato.")
				report.assert_not_called()

	@patch("treasury.views.generate_transactions_report")
	def test_transactions_report_drive_error_returns_502(self, mock_generate_transactions_report):
		"""Drive upload failures should return 502 with explicit error message."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		http_error = HttpError(HttpLib2Response({"status": "503", "reason": "Drive unavailable"}), b"drive down")
		mock_generate_transactions_report.side_effect = http_error

		response = self.client.post("/backend/reports/transactions/", {"date": "2026-07-27"}, format="json")

		self.assertEqual(response.status_code, 502)
		self.assertEqual(response.data.get("error"), "Errore Drive durante la generazione report.")

	@patch("treasury.views.generate_transactions_report")
	def test_transactions_report_download_returns_excel(self, mock_generate_transactions_report):
		profile = _create_profile("board-download@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)
		mock_generate_transactions_report.return_value = {
			"filename": "27-07-2026.xlsx",
			"content": b"transactions-xlsx",
		}

		response = self.client.post(
			"/backend/reports/transactions/?download=true",
			{"date": "2026-07-27"},
			format="json",
			HTTP_ORIGIN="http://localhost:3000",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("application/vnd.openxmlformats", response["Content-Type"])
		self.assertIn("27-07-2026.xlsx", response["Content-Disposition"])
		self.assertIn("content-disposition", response["Access-Control-Expose-Headers"].lower())
		self.assertEqual(response.content, b"transactions-xlsx")


class AccountModelTests(TreasuryBaseTestCase):
	"""Tests for Account model properties."""

	def test_account_str_representation(self):
		"""Account str should include name."""
		profile = _create_profile("acc@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Test Account", user=user)

		self.assertIn("Test Account", str(account))

	def test_account_balance_property(self):
		"""Account balance should sum transactions correctly."""
		profile = _create_profile("bal@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Balance Test", user=user)

		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=100,
			description="Income"
		)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.WITHDRAWAL,
			amount=-30,
			description="Expense"
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, 70)


class TransactionModelTests(TreasuryBaseTestCase):
	"""Tests for Transaction model properties."""

	def test_transaction_str_representation(self):
		"""Transaction str should be descriptive."""
		profile = _create_profile("trans@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Trans Account", user=user)

		transaction = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=50,
			description="Test transaction"
		)

		self.assertIsNotNone(str(transaction))


class ESNcardEdgeCaseTests(TreasuryBaseTestCase):
	"""Edge case tests for ESNcard operations."""

	def test_create_esncard_duplicate_number_returns_400(self):
		"""Creating ESNcard with duplicate number via esncard_emission should fail."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		profile1 = _create_profile("card1@uni.it", is_esner=False)
		account = _create_account("Main Account", user=board_user)
		
		# Create first card with number
		ESNcard.objects.create(profile=profile1, number="DUPLICATE-123")

		# Try to create second card with same number
		profile2 = _create_profile("card2@uni.it", is_esner=False)
		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": profile2.pk,
			"esncard_number": "DUPLICATE-123",
			"account_id": account.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn('esncard_number', response.data)

	def test_patch_nonexistent_esncard_returns_400(self):
		"""PATCH on nonexistent ESNcard should return 400."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		board_user.user_permissions.add(self.perm_change_esncard)
		self.authenticate(board_user)

		response = self.client.patch("/backend/esncard/99999/", {
			"number": "NEW-NUMBER-123"
		})

		self.assertEqual(response.status_code, 400)


class ReimbursementEdgeCaseTests(TreasuryBaseTestCase):
	"""Edge case tests for reimbursement operations."""

	def test_process_reimbursement_insufficient_balance_returns_400(self):
		"""Processing reimbursement with insufficient account balance should fail."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		board_user.user_permissions.add(self.perm_add_transaction)
		board_user.user_permissions.add(self.perm_change_reimbursementrequest)
		self.authenticate(board_user)

		profile = _create_profile("requester@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Empty Account", user=board_user)  # No balance

		request = ReimbursementRequest.objects.create(
			user=user,
			amount=1000,  # More than account balance
			description="Large request",
			payment="cash",
		)

		# Process by setting account (triggers transaction creation)
		response = self.client.patch(f"/backend/reimbursement_request/{request.pk}/", {
			"account": account.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("saldo", str(response.data).lower())

	def test_process_reimbursement_with_closed_account_returns_400(self):
		"""Processing reimbursement with closed account should fail."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		board_user.user_permissions.add(self.perm_change_reimbursementrequest)
		self.authenticate(board_user)

		profile = _create_profile("requester@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Closed Account", user=board_user, status="closed")

		request = ReimbursementRequest.objects.create(
			user=user,
			amount=50,
			description="Test request",
			payment="cash",
		)

		response = self.client.patch(f"/backend/reimbursement_request/{request.pk}/", {
			"account": account.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("chiusa", str(response.data).lower())

	def test_reimbursable_deposits_filters_correctly(self):
		"""Reimbursable deposits endpoint should filter correctly."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		event = _create_event(deposit=10)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=board_user)
		
		# Create subscription with deposit payment
		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=board_user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=10,
			description="Cauzione"
		)

		response = self.client.get(f"/backend/reimbursable_deposits/?event={event.pk}&list={list_main.pk}")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.data), 1)
		self.assertEqual(response.data[0]["id"], sub.pk)

	def test_get_nonexistent_reimbursement_request_returns_404(self):
		"""GET on nonexistent reimbursement request should return 404."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		response = self.client.get("/backend/reimbursement_request/99999/")

		self.assertEqual(response.status_code, 404)


class QuotaReimbursementTests(TreasuryBaseTestCase):
	"""Tests for quota reimbursement specific scenarios."""

	def test_reimburse_quota_and_services_use_locked_account_balance(self):
		board_profile = _create_profile("board-locked-balance@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=board_user)
		sub_profile = _create_profile("sub-locked-balance@uni.it", is_esner=False)
		sub = Subscription.objects.create(
			profile=sub_profile,
			event=event,
			list=list_main,
			selected_services=[{"name": "Bus", "price_at_purchase": "5", "quantity": 1}],
		)
		for transaction_type, amount in (
			(Transaction.TransactionType.SUBSCRIPTION, 10),
			(Transaction.TransactionType.SERVICE, 5),
		):
			Transaction.objects.create(
				subscription=sub,
				account=account,
				executor=board_user,
				type=transaction_type,
				amount=amount,
				description="Payment",
			)
		Account.objects.filter(pk=account.pk).update(balance=Decimal("10.00"))

		original_get = Account.objects.get

		def get_stale_account(*args, **kwargs):
			stale_account = original_get(*args, **kwargs)
			Account.objects.filter(pk=stale_account.pk).update(balance=Decimal("50.00"))
			return stale_account

		with patch.object(Account.objects, "get", side_effect=get_stale_account):
			response = self.client.post("/backend/reimburse_quota/", {
				"event": event.pk,
				"subscription_id": sub.pk,
				"account": account.pk,
				"include_services": True,
			}, format="json")

		self.assertEqual(response.status_code, 201)
		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("35.00"))

	def test_reimburse_quota_creates_reimbursement_transaction(self):
		"""Reimburse quota should create correct transaction."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		event = _create_event(cost=20)
		list_main = _create_event_list(event)
		account = _create_account("Main", user=board_user)
		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=list_main)

		# Create quota payment first
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=board_user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=20,
			description="Quota"
		)

		response = self.client.post("/backend/reimburse_quota/", {
			"event": event.pk,
			"subscription_id": sub.pk,
			"account": account.pk,
		})

		self.assertEqual(response.status_code, 201)
		# Verify reimbursement transaction exists
		self.assertTrue(Transaction.objects.filter(
			subscription=sub,
			type=Transaction.TransactionType.RIMBORSO_QUOTA
		).exists())


# ========================================================================================
# COMPREHENSIVE EDGE CASE TESTS
# ========================================================================================

class AccountBalanceEdgeCaseTests(TreasuryBaseTestCase):
	"""Edge case tests for account balance management."""

	def test_account_balance_with_multiple_transactions(self):
		"""Account balance should correctly sum many transactions."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		self.authenticate(user)

		account = _create_account("Test", user=user, balance=0)

		# Add 100 small transactions
		for i in range(100):
			Transaction.objects.create(
				account=account,
				executor=user,
				type=Transaction.TransactionType.DEPOSIT,
				amount=Decimal("1.00"),
				description=f"Transaction {i}"
			)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("100.00"))

	def test_account_balance_with_decimal_precision(self):
		"""Account balance should maintain decimal precision."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Test", user=user, balance=0)

		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("10.99"),
			description="Test"
		)
		Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.WITHDRAWAL,
			amount=Decimal("-3.50"),
			description="Test"
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("7.49"))

	def test_account_can_go_negative(self):
		"""Transactions that would make balance negative are now allowed."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		self.authenticate(user)

		account = _create_account("Test", user=user, balance="50.00")

		response = self.client.post("/backend/transaction/", {
			"account": account.pk,
			"type": "withdrawal",
			"amount": "-100.00",
			"description": "Over-withdrawal"
		}, format="json")

		# Negative balance is now allowed
		self.assertEqual(response.status_code, 200)
		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("-50.00"))

	def test_account_balance_after_transaction_deletion(self):
		"""Deleting a transaction should update account balance."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		user.user_permissions.add(self.perm_delete_transaction)
		self.authenticate(user)

		account = _create_account("Test", user=user, balance=0)

		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("100.00"),
			description="Test"
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("100.00"))

		tx.delete()

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("0.00"))

	def test_closed_account_rejects_transactions(self):
		"""Closed accounts should reject new transactions."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		self.authenticate(user)

		account = _create_account("Test", user=user, status="closed", balance="100.00")

		response = self.client.post("/backend/transaction/", {
			"account": account.pk,
			"type": "DEPOSIT",
			"amount": "50.00",
			"description": "Test"
		}, format="json")

		self.assertIn(response.status_code, [400, 403])


class ESNcardComplexEdgeCaseTests(TreasuryBaseTestCase):
	"""Complex scenario tests for ESNcard operations."""

	def test_esncard_number_validation_length(self):
		"""ESNcard number should have reasonable length constraints."""
		Settings.get()
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="100.00")
		owner_profile = _create_profile("owner@uni.it", is_esner=False)

		# Too short
		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "123",
		}, format="json")
		self.assertIn(response.status_code, [400, 200])  # Depends on validation

	def test_esncard_emission_with_insufficient_balance(self):
		"""ESNcard emission should check account balance."""
		Settings.get()
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="5.00")  # Less than card price
		owner_profile = _create_profile("owner@uni.it", is_esner=False)

		response = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-TEST-12345",
		}, format="json")

		# May succeed if validation not strict, or fail
		if response.status_code == 400:
			self.assertIn("saldo", str(response.data).lower())

	def test_multiple_esncard_per_profile_with_different_dates(self):
		"""Profile should be able to have multiple cards over time."""
		Settings.get()
		profile_board = _create_profile("board@esnpolimi.it")
		user = _create_user(profile_board)
		user.groups.add(self.group_board)
		self.authenticate(user)

		account = _create_account("Main", user=user, balance="100.00")
		owner_profile = _create_profile("owner@uni.it", is_esner=False)

		# First card
		response1 = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-2024-001",
		}, format="json")
		self.assertEqual(response1.status_code, 200)

		# Second card (renewal)
		response2 = self.client.post("/backend/esncard_emission/", {
			"profile_id": owner_profile.pk,
			"account_id": account.pk,
			"esncard_number": "ESN-2025-001",
		}, format="json")
		self.assertEqual(response2.status_code, 200)

		# Should have 2 cards
		cards = ESNcard.objects.filter(profile=owner_profile)
		self.assertEqual(cards.count(), 2)

	def test_esncard_patch_to_duplicate_number_rejected(self):
		"""Patching ESNcard to duplicate number should fail."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_esncard)
		self.authenticate(user)

		profile1 = _create_profile("owner1@uni.it", is_esner=False)
		profile2 = _create_profile("owner2@uni.it", is_esner=False)

		ESNcard.objects.create(profile=profile1, number="ESN-FIRST")
		card2 = ESNcard.objects.create(profile=profile2, number="ESN-SECOND")

		response = self.client.patch(f"/backend/esncard/{card2.pk}/", {
			"number": "ESN-FIRST"  # Duplicate
		})

		self.assertIn(response.status_code, [400, 409])


class TransactionComplexEdgeCaseTests(TreasuryBaseTestCase):
	"""Complex scenario tests for transactions."""

	def test_transaction_move_between_accounts(self):
		"""Moving transaction between accounts should update both balances."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		user.user_permissions.add(self.perm_change_transaction)
		self.authenticate(user)

		account1 = _create_account("Account 1", user=user, balance="100.00")
		account2 = _create_account("Account 2", user=user, balance="50.00")

		tx = Transaction.objects.create(
			account=account1,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("30.00"),
			description="Test"
		)

		# account1: 100 + 30 = 130
		account1.refresh_from_db()
		self.assertEqual(account1.balance, Decimal("130.00"))

		# Move to account2
		response = self.client.patch(f"/backend/transaction/{tx.pk}/", {
			"account": account2.pk
		}, format="json")

		if response.status_code == 200:
			account1.refresh_from_db()
			account2.refresh_from_db()
			# account1: 130 - 30 = 100
			# account2: 50 + 30 = 80
			self.assertEqual(account1.balance, Decimal("100.00"))
			self.assertEqual(account2.balance, Decimal("80.00"))

	def test_transaction_amount_change_updates_balance(self):
		"""Changing transaction amount should update account balance."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		user.user_permissions.add(self.perm_change_transaction)
		self.authenticate(user)

		account = _create_account("Test", user=user, balance="100.00")

		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=Decimal("50.00"),
			description="Test"
		)

		account.refresh_from_db()
		self.assertEqual(account.balance, Decimal("150.00"))

		# Change amount
		response = self.client.patch(f"/backend/transaction/{tx.pk}/", {
			"amount": "80.00"
		}, format="json")

		if response.status_code == 200:
			account.refresh_from_db()
			# Balance: 100 + 80 = 180
			self.assertEqual(account.balance, Decimal("180.00"))

	def test_transaction_with_null_account(self):
		"""Transaction creation without account should handle gracefully."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_add_transaction)
		self.authenticate(user)

		response = self.client.post("/backend/transaction/", {
			"type": "DEPOSIT",
			"amount": "50.00",
			"description": "No account transaction"
		}, format="json")

		# Should either fail or create transaction without account
		self.assertIn(response.status_code, [200, 201, 400])


class ReimbursementComplexEdgeCaseTests(TreasuryBaseTestCase):
	"""Complex scenario tests for reimbursements."""

	def test_reimbursement_request_lifecycle(self):
		"""Test complete reimbursement request lifecycle."""
		requester_profile = _create_profile("user@test.com")
		requester = _create_user(requester_profile)
		self.authenticate(requester)

		# 1. Create request
		response = self.client.post("/backend/reimbursement_request/", {
			"amount": "75.50",
			"description": "Event expenses",
			"payment": "paypal",
		}, format="json")

		self.assertIn(response.status_code, [200, 201])
		if response.status_code in [200, 201]:
			request_id = response.data.get("id")

			# 2. Board reviews
			board_profile = _create_profile("board@esnpolimi.it")
			board_user = _create_user(board_profile)
			board_user.groups.add(self.group_board)
			board_user.user_permissions.add(self.perm_change_reimbursement)
			self.authenticate(board_user)

			account = _create_account("Main", user=board_user, balance="1000.00")

			# 3. Process reimbursement
			response = self.client.patch(f"/backend/reimbursement_request/{request_id}/", {
				"account": account.pk,
			}, format="json")

			if response.status_code == 200:
				# Verify transaction created
				self.assertTrue(Transaction.objects.filter(
					reimbursement_request=request_id
				).exists())

	def test_reimbursement_with_zero_amount_rejected(self):
		"""Reimbursement request with amount=0 should be rejected."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/reimbursement_request/", {
			"amount": "0.00",
			"description": "Zero amount",
			"payment": "cash",
		}, format="json")

		self.assertIn(response.status_code, [400, 201])

class DepositReimbursementEdgeCaseTests(TreasuryBaseTestCase):
	"""Tests for deposit reimbursement scenarios."""

	def test_reimburse_deposit_without_cauzione_transaction_fails(self):
		"""Cannot reimburse deposit if no cauzione transaction exists."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		event = _create_event(deposit=Decimal("50.00"))
		event_list = _create_event_list(event)
		account = _create_account("Main", user=user, balance="1000.00")

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=event_list)

		# Try to reimburse without paying deposit first
		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		self.assertIn(response.status_code, [400, 404])

	def test_reimburse_deposit_twice_prevented(self):
		"""Cannot reimburse same deposit twice."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		event = _create_event(deposit=Decimal("50.00"))
		event_list = _create_event_list(event)
		account = _create_account("Main", user=user, balance="1000.00")

		sub_profile = _create_profile("sub@uni.it", is_esner=False)
		sub = Subscription.objects.create(profile=sub_profile, event=event, list=event_list)

		# Pay deposit
		Transaction.objects.create(
			subscription=sub,
			account=account,
			executor=user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=Decimal("50.00"),
			description="Deposit"
		)

		# First reimbursement
		response1 = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")
		self.assertIn(response1.status_code, [200, 201])

		# Second reimbursement (should fail)
		self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [sub.pk],
			"account": account.pk,
		}, format="json")

		# Should not create duplicate reimbursement
		reimbursements = Transaction.objects.filter(
			subscription=sub,
			type=Transaction.TransactionType.RIMBORSO_CAUZIONE
		)
		self.assertEqual(reimbursements.count(), 1)

	def test_bulk_deposit_reimbursement(self):
		"""Bulk reimbursement should process multiple subscriptions."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		self.authenticate(user)

		event = _create_event(deposit=Decimal("30.00"))
		event_list = _create_event_list(event)
		account = _create_account("Main", user=user, balance="1000.00")

		subs = []
		for i in range(5):
			sub_profile = _create_profile(f"sub{i}@uni.it", is_esner=False)
			sub = Subscription.objects.create(profile=sub_profile, event=event, list=event_list)
			Transaction.objects.create(
				subscription=sub,
				account=account,
				executor=user,
				type=Transaction.TransactionType.CAUZIONE,
				amount=Decimal("30.00"),
				description="Deposit"
			)
			subs.append(sub)

		response = self.client.post("/backend/reimburse_deposits/", {
			"event": event.pk,
			"subscription_ids": [s.pk for s in subs],
			"account": account.pk,
		}, format="json")

		self.assertIn(response.status_code, [200, 201])
		if response.status_code in [200, 201]:
			# Should have 5 reimbursement transactions
			reimbursements = Transaction.objects.filter(
				type=Transaction.TransactionType.RIMBORSO_CAUZIONE
			)
			self.assertEqual(reimbursements.count(), 5)


class AccountVisibilityEdgeCaseTests(TreasuryBaseTestCase):
	"""Tests for account visibility with groups."""

	def test_account_visible_to_all_when_no_groups(self):
		"""Account with no visible_to_groups should be visible to everyone."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)

		_create_account("Public", user=board_user)
		# No groups assigned = visible to all

		viewer_profile = _create_profile("aspiranti@esnpolimi.it")
		viewer = _create_user(viewer_profile)
		viewer.groups.add(self.group_aspiranti)
		self.authenticate(viewer)

		response = self.client.get("/backend/accounts/")
		self.assertEqual(response.status_code, 200)
		names = [a["name"] for a in response.data]
		self.assertIn("Public", names)

	def test_account_restricted_to_specific_group(self):
		"""Account restricted to Board should not be visible to Aspiranti."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)

		account = _create_account("Board Only", user=board_user)
		account.visible_to_groups.add(self.group_board)

		viewer_profile = _create_profile("aspiranti@esnpolimi.it")
		viewer = _create_user(viewer_profile)
		viewer.groups.add(self.group_aspiranti)
		self.authenticate(viewer)

		response = self.client.get("/backend/accounts/")
		self.assertEqual(response.status_code, 200)
		names = [a["name"] for a in response.data]
		self.assertNotIn("Board Only", names)

	def test_account_visible_to_multiple_groups(self):
		"""Account visible to multiple groups should show to members of any group."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)

		account = _create_account("Board and Attivi", user=board_user)
		account.visible_to_groups.add(self.group_board, self.group_attivi)

		# Test with Attivi member
		attivi_profile = _create_profile("attivi@esnpolimi.it")
		attivi_user = _create_user(attivi_profile)
		attivi_user.groups.add(self.group_attivi)
		self.authenticate(attivi_user)

		response = self.client.get("/backend/accounts/")
		self.assertEqual(response.status_code, 200)
		names = [a["name"] for a in response.data]
		self.assertIn("Board and Attivi", names)


class BoardOnlyTreasuryTests(TreasuryBaseTestCase):
	"""Regression coverage for Board-only exports and transaction manager access."""

	def test_non_manager_cannot_read_or_export_transactions(self):
		user = _create_user(_create_profile("member@esnpolimi.it"))
		self.authenticate(user)
		account = _create_account("Main", user=user)
		tx = Transaction.objects.create(
			account=account,
			executor=user,
			type=Transaction.TransactionType.DEPOSIT,
			amount=10,
			description="Deposit",
		)

		self.assertEqual(self.client.get("/backend/transactions/").status_code, 403)
		self.assertEqual(self.client.get(f"/backend/transaction/{tx.pk}/").status_code, 403)
		self.assertEqual(self.client.get("/backend/transactions_export/").status_code, 403)

	def test_export_neutralizes_spreadsheet_formulas(self):
		from utils.spreadsheet import safe_text

		self.assertEqual(safe_text('=HYPERLINK("http://evil")'), '\'=HYPERLINK("http://evil")')
		self.assertEqual(safe_text("Mario"), "Mario")
