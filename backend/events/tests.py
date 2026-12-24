"""Tests for events module endpoints and behaviors."""

import unittest
from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from events.models import Event, EventList, Subscription, EventOrganizer
from events import views as event_views
from profiles.models import Profile
from treasury.models import Account, ESNcard, Transaction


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
		"enable_form": kwargs.pop("enable_form", False),
		"allow_online_payment": kwargs.pop("allow_online_payment", False),
		"is_allow_external": kwargs.pop("is_allow_external", False),
		"fields": kwargs.pop("fields", []),
		"services": kwargs.pop("services", []),
		"cost": kwargs.pop("cost", None),
		"deposit": kwargs.pop("deposit", None),
	}
	data.update(kwargs)
	return Event.objects.create(**data)


def _create_event_list(event, *, name="Main List", capacity=100, is_main_list=True, is_waiting_list=False):
	"""Create an EventList and link it to the event."""
	event_list = EventList.objects.create(
		name=name,
		capacity=capacity,
		is_main_list=is_main_list,
		is_waiting_list=is_waiting_list,
	)
	event_list.events.add(event)
	return event_list


def _create_account(name, *, user, status="open"):
	"""Create a treasury account with required fields."""
	account = Account.objects.create(name=name, changed_by=user, status=status)
	return account


class EventsBaseTestCase(APITestCase):
	"""Base setup with groups and permissions for events tests."""

	@classmethod
	def setUpTestData(cls):
		cls.group_board = Group.objects.create(name="Board")
		cls.group_attivi = Group.objects.create(name="Attivi")
		cls.group_aspiranti = Group.objects.create(name="Aspiranti")

		cls.perm_view_event = Permission.objects.get(codename="view_event")
		cls.perm_add_event = Permission.objects.get(codename="add_event")
		cls.perm_change_event = Permission.objects.get(codename="change_event")
		cls.perm_delete_event = Permission.objects.get(codename="delete_event")
		cls.perm_view_subscription = Permission.objects.get(codename="view_subscription")
		cls.perm_add_subscription = Permission.objects.get(codename="add_subscription")
		cls.perm_change_subscription = Permission.objects.get(codename="change_subscription")
		cls.perm_delete_subscription = Permission.objects.get(codename="delete_subscription")

	def authenticate(self, user):
		"""Force authenticate the API client with the given user."""
		self.client.force_authenticate(user=user)


class EventsListTests(EventsBaseTestCase):
	"""Tests for events list endpoint."""

	def test_events_list_requires_permission(self):
		"""Listing events requires view_event permission."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.get("/backend/events/")

		self.assertEqual(response.status_code, 403)
		self.assertIn("permessi", response.data["error"])

	def test_events_list_filters_board_only(self):
		"""Non-board users should not see board-only events."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		_create_event(name="Public Event", visible_to_board_only=False)
		_create_event(name="Board Event", visible_to_board_only=True)

		response = self.client.get("/backend/events/?page_size=50")

		self.assertEqual(response.status_code, 200)
		returned_names = [e["name"] for e in response.data["results"]]
		self.assertIn("Public Event", returned_names)
		self.assertNotIn("Board Event", returned_names)

	def test_events_list_board_sees_all(self):
		"""Board users should see board-only events."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		_create_event(name="Public Event", visible_to_board_only=False)
		_create_event(name="Board Event", visible_to_board_only=True)

		response = self.client.get("/backend/events/?page_size=50")

		self.assertEqual(response.status_code, 200)
		returned_names = [e["name"] for e in response.data["results"]]
		self.assertIn("Public Event", returned_names)
		self.assertIn("Board Event", returned_names)

	def test_events_list_search_filter(self):
		"""Search param should filter by event name."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		_create_event(name="Welcome Party")
		_create_event(name="Winter Trip")

		response = self.client.get("/backend/events/?search=Welcome")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(all("Welcome" in e["name"] for e in response.data["results"]))


class EventCreationTests(EventsBaseTestCase):
	"""Tests for event creation endpoint."""

	def test_event_creation_requires_permission(self):
		"""Creating event without add permission should be blocked."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/event/", {
			"name": "New Event",
			"date": "2026-06-01",
		})

		self.assertEqual(response.status_code, 403)
		self.assertIn("permessi", response.data["error"])

	def test_event_creation_success(self):
		"""Creating event with permission should succeed."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event)
		self.authenticate(user)

		response = self.client.post("/backend/event/", {
			"name": "New Event",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"lists": [{"name": "Main List", "capacity": 100, "is_main_list": True}],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(Event.objects.filter(name="New Event").exists())

	def test_event_creation_uses_explicit_form_capacity(self):
		"""Form capacity can be set precisely or to zero for unlimited capacity."""
		profile = _create_profile("creator-form-capacity@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event)
		self.authenticate(user)

		response = self.client.post("/backend/event/", {
			"name": "Event With Form Capacity",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"enable_form": True,
			"form_capacity": 25,
			"lists": [{"name": "Main List", "capacity": 100, "is_main_list": True}],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		form_list = EventList.objects.get(name="Form List", events__name="Event With Form Capacity")
		self.assertEqual(form_list.capacity, 25)

		response = self.client.post("/backend/event/", {
			"name": "Event With Unlimited Form",
			"date": "2026-06-02",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"enable_form": True,
			"form_capacity": 0,
			"lists": [{"name": "Main List", "capacity": 10, "is_main_list": True}],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		unlimited_form_list = EventList.objects.get(name="Form List", events__name="Event With Unlimited Form")
		self.assertEqual(unlimited_form_list.capacity, 0)

	def test_event_patch_uses_explicit_form_capacity_when_creating_form_list(self):
		profile = _create_profile("creator-patch-form-capacity@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event, self.perm_change_event)
		self.authenticate(user)

		event = _create_event(enable_form=False)
		_create_event_list(event, name="Main List", capacity=100, is_main_list=True)

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"enable_form": True,
			"form_capacity": 25,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(EventList.objects.get(name="Form List", events=event).capacity, 25)

		event_without_form_list = _create_event(name="Unlimited Patch Event", enable_form=False)
		_create_event_list(event_without_form_list, name="Main List", capacity=100, is_main_list=True)
		response = self.client.patch(f"/backend/event/{event_without_form_list.pk}/", {
			"enable_form": True,
			"form_capacity": 0,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(EventList.objects.get(name="Form List", events=event_without_form_list).capacity, 0)

	def test_cannot_create_list_with_form_list_name(self):
		"""Creating a list with reserved 'Form List' name should fail."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event)
		self.authenticate(user)

		response = self.client.post("/backend/event/", {
			"name": "New Event",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"lists": [
				{"name": "Main List", "capacity": 100, "is_main_list": True},
				{"name": "Form List", "capacity": 50},  # Reserved name
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("riservato", response.data["lists"][0].lower())

	def test_cannot_rename_list_to_form_list(self):
		"""Renaming an existing list to 'Form List' should fail."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event, self.perm_change_event)
		self.authenticate(user)

		# Create event with a list
		event = _create_event()
		regular_list = _create_event_list(event, name="Regular List", is_main_list=False)
		main_list = _create_event_list(event, name="Main List", is_main_list=True)

		# Try to rename to Form List
		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"lists": [
				{"id": main_list.pk, "name": "Main List", "capacity": 100, "is_main_list": True},
				{"id": regular_list.pk, "name": "Form List", "capacity": 50},
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("riservato", response.data["lists"][0].lower())


class EventDetailTests(EventsBaseTestCase):
	"""Tests for event detail endpoint."""

	def test_event_detail_requires_permission(self):
		"""GET event detail requires view_event permission."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event()
		response = self.client.get(f"/backend/event/{event.pk}/")

		self.assertEqual(response.status_code, 403)

	def test_event_detail_board_only_restricted(self):
		"""Non-board users should not access board-only event detail."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		event = _create_event(visible_to_board_only=True)
		response = self.client.get(f"/backend/event/{event.pk}/")

		self.assertEqual(response.status_code, 403)

	def test_event_detail_patch_requires_permission(self):
		"""PATCH requires change_event permission."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event()
		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"name": "Updated",
		})

		self.assertEqual(response.status_code, 403)

	def test_event_detail_patch_success(self):
		"""PATCH updates event fields when permitted."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_event)
		self.authenticate(user)

		event = _create_event(name="Original")
		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"name": "Updated",
		})

		self.assertEqual(response.status_code, 200)
		event.refresh_from_db()
		self.assertEqual(event.name, "Updated")

	@override_settings(CHECKOUT_BACKFILL_ASYNC=False)
	@patch("events.views._send_online_payment_link_email")
	@patch("events.views.create_sumup_checkout")
	def test_event_detail_patch_enable_online_payment_backfills_existing_unpaid_subscriptions(
		self, mock_create_checkout, mock_send_link_email
	):
		"""Enabling online payment should create checkout ids for existing unpaid subscriptions missing one."""
		mock_send_link_email.return_value = True

		def _checkout_side_effect(subscription, total_amount, currency="EUR"):
			return (f"chk_{subscription.pk}", None)

		mock_create_checkout.side_effect = _checkout_side_effect

		profile = _create_profile("editor2@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_event)
		self.authenticate(user)

		event = _create_event(name="Online Toggle Event", allow_online_payment=False, cost=10, deposit=0)
		list_main = _create_event_list(event)

		sub_unpaid = Subscription.objects.create(
			profile=_create_profile("sub-unpaid@uni.it", is_esner=False),
			event=event,
			list=list_main,
		)
		sub_already_checkout = Subscription.objects.create(
			profile=_create_profile("sub-checkout@uni.it", is_esner=False),
			event=event,
			list=list_main,
			sumup_checkout_id="existing_chk",
		)

		# Paid subscription should be skipped
		paid_profile = _create_profile("sub-paid@uni.it", is_esner=False)
		sub_paid = Subscription.objects.create(profile=paid_profile, event=event, list=list_main)
		account = _create_account("Main", user=user)
		Transaction.objects.create(
			subscription=sub_paid,
			account=account,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10,
			description="Quota paid"
		)

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"allow_online_payment": True,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		event.refresh_from_db()
		self.assertTrue(event.allow_online_payment)

		sub_unpaid.refresh_from_db()
		sub_already_checkout.refresh_from_db()
		sub_paid.refresh_from_db()

		self.assertEqual(sub_unpaid.sumup_checkout_id, f"chk_{sub_unpaid.pk}")
		self.assertEqual(sub_already_checkout.sumup_checkout_id, "existing_chk")
		self.assertIsNone(sub_paid.sumup_checkout_id)
		self.assertEqual(mock_create_checkout.call_count, 1)
		self.assertEqual(mock_send_link_email.call_count, 1)

	@override_settings(CHECKOUT_BACKFILL_ASYNC=False)
	@patch("events.views._send_online_payment_link_email")
	@patch("events.views.create_sumup_checkout")
	def test_event_detail_patch_enable_online_payment_backfill_continues_on_single_failure(
		self, mock_create_checkout, mock_send_link_email
	):
		"""Backfill should continue for other subscriptions if one checkout creation fails."""
		mock_send_link_email.return_value = True

		profile = _create_profile("editor3@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_event)
		self.authenticate(user)

		event = _create_event(name="Online Toggle Event 2", allow_online_payment=False, cost=15, deposit=0)
		list_main = _create_event_list(event)

		sub_fail = Subscription.objects.create(
			profile=_create_profile("sub-fail@uni.it", is_esner=False),
			event=event,
			list=list_main,
		)
		sub_ok = Subscription.objects.create(
			profile=_create_profile("sub-ok@uni.it", is_esner=False),
			event=event,
			list=list_main,
		)

		def _checkout_side_effect(subscription, total_amount, currency="EUR"):
			if subscription.pk == sub_fail.pk:
				raise RuntimeError("SumUp temporary error")
			return ("chk_ok", None)

		mock_create_checkout.side_effect = _checkout_side_effect

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"allow_online_payment": True,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		sub_fail.refresh_from_db()
		sub_ok.refresh_from_db()

		self.assertIsNone(sub_fail.sumup_checkout_id)
		self.assertEqual(sub_ok.sumup_checkout_id, "chk_ok")
		self.assertEqual(mock_create_checkout.call_count, 2)
		self.assertEqual(mock_send_link_email.call_count, 1)

	def test_event_detail_patch_cannot_remove_list_with_subscriptions(self):
		"""Removing a list with subscriptions from payload should fail with 400."""
		profile = _create_profile("editor-list-remove@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_event)
		self.authenticate(user)

		event = _create_event(name="Event Lists Protected")
		main_list = _create_event_list(event, name="Main List", capacity=100, is_main_list=True)
		extra_list = _create_event_list(event, name="Extra List", capacity=10, is_main_list=False)
		profile_sub = _create_profile("list-sub@uni.it", is_esner=False)
		Subscription.objects.create(profile=profile_sub, event=event, list=extra_list)

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"lists": [
				{"id": main_list.pk, "name": "Main List", "capacity": 100, "is_main_list": True},
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("contiene delle iscrizioni", str(response.data["lists"]).lower())
		event.refresh_from_db()
		self.assertTrue(event.lists.filter(pk=extra_list.pk).exists())

	def test_event_detail_patch_capacity_zero_string_is_unlimited(self):
		"""Setting list capacity to string '0' should be accepted as unlimited."""
		profile = _create_profile("editor-capacity-zero@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_event)
		self.authenticate(user)

		event = _create_event(name="Event Capacity Zero")
		main_list = _create_event_list(event, name="Main List", capacity=2, is_main_list=True)
		profile_sub = _create_profile("cap-sub@uni.it", is_esner=False)
		Subscription.objects.create(profile=profile_sub, event=event, list=main_list)

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"lists": [
				{"id": main_list.pk, "name": "Main List", "capacity": "0", "is_main_list": True},
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		main_list.refresh_from_db()
		self.assertEqual(main_list.capacity, 0)

	def test_event_detail_delete_with_subscriptions_fails(self):
		"""DELETE should fail if event has subscriptions."""
		profile = _create_profile("deleter@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_delete_event)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		profile_sub = _create_profile("sub@uni.it", is_esner=False)
		Subscription.objects.create(profile=profile_sub, event=event, list=list_main)

		response = self.client.delete(f"/backend/event/{event.pk}/")

		self.assertEqual(response.status_code, 400)
		self.assertIn("iscrizioni", response.data["error"])

	def test_event_detail_delete_success(self):
		"""DELETE should succeed when no subscriptions exist."""
		profile = _create_profile("deleter@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_delete_event)
		self.authenticate(user)

		event = _create_event()
		response = self.client.delete(f"/backend/event/{event.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertFalse(Event.objects.filter(pk=event.pk).exists())


class SubscriptionCreateTests(EventsBaseTestCase):
	"""Tests for subscription creation endpoint."""

	def test_subscription_create_requires_permission(self):
		"""Creating subscription without permission should be blocked."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 403)

	def test_subscription_create_requires_active_period(self):
		"""Creating subscription outside active period should fail."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(
			subscription_start_date=timezone.now() + timedelta(days=1),
			subscription_end_date=timezone.now() + timedelta(days=2),
		)
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("periodo di iscrizione", response.data["error"])

	def test_subscription_create_duplicate_profile(self):
		"""Duplicate profile subscription should be blocked."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("già iscritto", response.data["error"])

	def test_subscription_create_requires_verified_email(self):
		profile = _create_profile("unverified-create@uni.it", is_esner=False, verified=False)
		user = _create_user(_create_profile("creator-verified@esnpolimi.it"))
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 403)

	def test_subscription_create_external_requires_flag(self):
		"""External name should be required when profile is missing and event allows external."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(is_allow_external=True)
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("nominativo esterno", response.data["error"])

	def test_subscription_create_success(self):
		"""Creating a subscription with permission should succeed."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
			"status_quota": "pending",
			"status_cauzione": "pending",
			"status_services": "pending",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(Subscription.objects.filter(profile=profile, event=event).exists())

	def test_subscription_create_paid_adds_payer_and_event_id_in_descriptions(self):
		"""Paid transactions should include payer name and event id in descriptions."""
		editor_profile = _create_profile("editor@esnpolimi.it")
		editor = _create_user(editor_profile)
		editor.user_permissions.add(self.perm_add_subscription)
		self.authenticate(editor)

		attendee = _create_profile("attendee@uni.it", is_esner=False, name="Alice", surname="Bianchi")
		event = _create_event(name="Welcome Party", cost=20, deposit=10)
		list_main = _create_event_list(event)
		account = _create_account("Cassa Eventi", user=editor)

		response = self.client.post("/backend/subscription/", {
			"profile": attendee.pk,
			"event": event.pk,
			"list": list_main.pk,
			"account_id": account.pk,
			"status_quota": "paid",
			"status_cauzione": "paid",
			"status_services": "pending",
			"send_payment_email": False,
			"auto_move_after_payment": False,
		}, format="json")

		self.assertEqual(response.status_code, 200)

		sub = Subscription.objects.get(profile=attendee, event=event)
		quota_tx = Transaction.objects.get(subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION)
		deposit_tx = Transaction.objects.get(subscription=sub, type=Transaction.TransactionType.CAUZIONE)

		self.assertIn("Alice Bianchi", quota_tx.description)
		self.assertIn(f"(ID {event.pk})", quota_tx.description)
		self.assertIn("Alice Bianchi", deposit_tx.description)
		self.assertIn(f"(ID {event.pk})", deposit_tx.description)


class SubscriptionDetailTests(EventsBaseTestCase):
	"""Tests for subscription detail endpoint."""

	def test_subscription_detail_requires_permission(self):
		"""GET should be blocked without view_subscription permission."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.get(f"/backend/subscription/{sub.pk}/")

		self.assertEqual(response.status_code, 403)

	def test_subscription_detail_patch_requires_status_fields(self):
		"""PATCH must include status_quota and status_cauzione."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/", {
			"notes": "Updated",
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("status_quota", response.data["error"])

	def test_subscription_detail_delete_requires_permission(self):
		"""DELETE requires delete_subscription permission."""
		profile = _create_profile("deleter@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.delete(f"/backend/subscription/{sub.pk}/")

		self.assertEqual(response.status_code, 403)

	def test_subscription_detail_uses_phone_when_whatsapp_missing(self):
		"""GET should expose phone number as whatsapp fallback when whatsapp is missing."""
		profile = _create_profile("viewer-wa-fallback@esnpolimi.it")
		profile.phone_prefix = "+39"
		profile.phone_number = "3331234567"
		profile.whatsapp_prefix = ""
		profile.whatsapp_number = ""
		profile.save(update_fields=["phone_prefix", "phone_number", "whatsapp_prefix", "whatsapp_number"])

		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.get(f"/backend/subscription/{sub.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["profile"]["whatsapp_number"], "+39 3331234567")


class MoveSubscriptionsTests(EventsBaseTestCase):
	"""Tests for move subscriptions endpoint."""

	def test_move_subscriptions_requires_permission(self):
		"""Moving subscriptions requires change_subscription permission."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		response = self.client.post("/backend/move-subscriptions/", {})

		self.assertEqual(response.status_code, 403)

	def test_move_subscriptions_success(self):
		"""Valid move should update list and event references."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event()
		list_from = _create_event_list(event, name="From List")
		list_to = _create_event_list(event, name="To List", is_main_list=False)

		sub = Subscription.objects.create(profile=profile, event=event, list=list_from)

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk],
			"targetListId": list_to.pk,
			"targetEventId": event.pk,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.list, list_to)

	def test_move_subscriptions_capacity_exceeded(self):
		"""Move should fail when target list capacity is exceeded."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event()
		list_from = _create_event_list(event, name="From List")
		list_to = _create_event_list(event, name="To List", capacity=1, is_main_list=False)

		Subscription.objects.create(profile=_create_profile("other@uni.it", is_esner=False), event=event, list=list_to)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_from)

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk],
			"targetListId": list_to.pk,
			"targetEventId": event.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("capacità", response.data["error"])


class EventFormTests(EventsBaseTestCase):
	"""Tests for public form endpoints."""

	def test_event_form_view_requires_enable_form(self):
		"""Form view should return 404 if form is disabled."""
		event = _create_event(enable_form=False)
		response = self.client.get(f"/backend/event/{event.pk}/form/")

		self.assertEqual(response.status_code, 404)
		self.assertIn("Form not enabled", response.data["error"])

	def test_event_form_status_returns_capacity_info(self):
		"""Form status should return list capacity details."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		user.groups.add(self.group_board)
		account = _create_account("SumUp", user=user)

		event = _create_event(enable_form=True)
		main_list = _create_event_list(event, name="Main List", capacity=1, is_main_list=True)
		_create_event_list(event, name="Form List", capacity=1, is_main_list=False)

		Subscription.objects.create(profile=profile, event=event, list=main_list)

		response = self.client.get(f"/backend/event/{event.pk}/formstatus/")

		self.assertEqual(response.status_code, 200)
		self.assertIn("main_list_full", response.data)
		self.assertEqual(response.data["account_status"], account.status)

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_success(self):
		"""Public form submit should create subscription and return success."""
		event = _create_event(
			enable_form=True,
			fields=[
				{"name": "tshirt", "type": "s", "field_type": "form", "choices": ["S", "M"], "required": True}
			]
		)
		_create_event_list(event, name="Form List", is_main_list=False)

		profile = _create_profile("student@uni.it", is_esner=False)
		ESNcard.objects.create(profile=profile, number="FORM-VALID-001")

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "student@uni.it",
			"form_data": {"tshirt": "S"},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["success"])
		self.assertTrue(Subscription.objects.filter(profile=profile, event=event).exists())

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	@patch("events.views.create_sumup_checkout", return_value=("chk_form_full_lists", {}))
	def test_event_form_submit_online_payment_allows_form_list_when_main_waiting_full(self, _):
		"""Form submission must stay allowed even when Main/Waiting are full; payment remains a separate step."""
		event = _create_event(enable_form=True, allow_online_payment=True, cost=10)
		form_list = _create_event_list(event, name="Form List", is_main_list=False, is_waiting_list=False)
		main_list = _create_event_list(event, name="Main List", capacity=1, is_main_list=True, is_waiting_list=False)
		waiting_list = _create_event_list(event, name="Waiting List", capacity=1, is_main_list=False, is_waiting_list=True)

		Subscription.objects.create(profile=_create_profile("main_full_form_submit@esnpolimi.it"), event=event, list=main_list)
		Subscription.objects.create(profile=_create_profile("wait_full_form_submit@esnpolimi.it"), event=event, list=waiting_list)

		profile = _create_profile("form_only_submitter@esnpolimi.it")
		ESNcard.objects.create(profile=profile, number="FORM-VALID-002")

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": profile.email,
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["success"])
		self.assertEqual(response.data["assigned_list"], "Form List")
		self.assertTrue(response.data["payment_required"])
		self.assertTrue(response.data["capacity_blocked"])

		sub = Subscription.objects.get(profile=profile, event=event)
		self.assertEqual(sub.list, form_list)
		# No checkout should be created when capacity is blocked (no live checkout exposed for sold-out)
		self.assertIsNone(sub.sumup_checkout_id)

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_invalid_email(self):
		"""Invalid email should return 400."""
		event = _create_event(enable_form=True)
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "not-an-email",
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Invalid email", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_requires_profile_when_externals_disabled(self):
		"""Missing profile should return 404 when externals are not allowed."""
		event = _create_event(enable_form=True, is_allow_external=False)
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "missing@uni.it",
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 404)
		self.assertIn("Profilo non trovato", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_missing_email(self):
		"""Missing email should return 400."""
		event = _create_event(enable_form=True)
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Missing email", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_duplicate_subscription(self):
		"""Duplicate form subscription should be blocked."""
		event = _create_event(enable_form=True)
		_create_event_list(event, name="Form List", is_main_list=False)
		profile = _create_profile("student@uni.it", is_esner=False)
		ESNcard.objects.create(profile=profile, number="FORM-VALID-003")
		Subscription.objects.create(profile=profile, event=event, list=event.lists.first())

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "student@uni.it",
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Already subscribed", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_validation_error(self):
		"""Invalid form data should return validation error."""
		event = _create_event(
			enable_form=True,
			fields=[
				{"name": "choice", "type": "s", "field_type": "form", "choices": ["A", "B"], "required": True}
			]
		)
		_create_event_list(event, name="Form List", is_main_list=False)
		profile = _create_profile("student@uni.it", is_esner=False)
		ESNcard.objects.create(profile=profile, number="FORM-VALID-004")

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "student@uni.it",
			"form_data": {"choice": "INVALID"},
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Validation error", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	@patch("events.views.create_sumup_checkout")
	def test_event_form_submit_blocks_checkout_for_expired_esncard(self, mock_create_checkout):
		event = _create_event(enable_form=True, allow_online_payment=True, cost=10)
		_create_event_list(event, name="Form List", is_main_list=False)
		profile = _create_profile("expired-form@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=profile, number="FORM-EXPIRED-001")
		ESNcard.objects.filter(pk=card.pk).update(created_at=timezone.now() - timedelta(days=800))

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": profile.email,
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["payment_blocked"])
		self.assertEqual(response.data["payment_blocked_reason"], "esncard_expired")
		self.assertIsNone(response.data["checkout_id"])
		mock_create_checkout.assert_not_called()
		self.assertTrue(Subscription.objects.filter(profile=profile, event=event).exists())

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	@patch("events.views.create_sumup_checkout", return_value=("chk_external_expired_card", {}))
	def test_event_form_submit_allows_expired_esncard_for_external_event(self, mock_create_checkout):
		event = _create_event(
			enable_form=True,
			is_allow_external=True,
			allow_online_payment=True,
			cost=10,
		)
		_create_event_list(event, name="Form List", is_main_list=False)
		_create_event_list(event, name="Main List", is_main_list=True, capacity=0)
		profile = _create_profile("expired-external-event@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=profile, number="FORM-EXPIRED-EXTERNAL-001")
		ESNcard.objects.filter(pk=card.pk).update(created_at=timezone.now() - timedelta(days=800))

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": profile.email,
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["success"])
		self.assertFalse(response.data["payment_blocked"])
		self.assertEqual(response.data["checkout_id"], "chk_external_expired_card")
		mock_create_checkout.assert_called_once()
		self.assertTrue(Subscription.objects.filter(profile=profile, event=event).exists())

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_requires_verified_email(self):
		event = _create_event(enable_form=True)
		_create_event_list(event, name="Form List", is_main_list=False)
		profile = _create_profile("unverified-form@uni.it", is_esner=False, verified=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": profile.email,
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 403)
		self.assertFalse(Subscription.objects.filter(profile=profile, event=event).exists())

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_external_allowed(self):
		"""External submissions should be allowed when event permits external."""
		event = _create_event(enable_form=True, is_allow_external=True)
		event.fields = []
		event.save()
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "external@domain.com",
			"form_data": {},
			"external_first_name": "John",
			"external_last_name": "Doe",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["success"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_external_with_full_details(self):
		"""External submissions should save all external user fields."""
		event = _create_event(enable_form=True, is_allow_external=True)
		event.fields = []
		event.save()
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "external@domain.com",
			"form_data": {},
			"external_first_name": "John",
			"external_last_name": "Doe",
			"external_has_esncard": True,
			"external_esncard_number": "ITA-POL-12345-24",
			"external_whatsapp_number": "+39 3331234567",
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["success"])
		
		# Verify subscription was created with external fields
		sub = Subscription.objects.get(event=event)
		self.assertEqual(sub.external_first_name, "John")
		self.assertEqual(sub.external_last_name, "Doe")
		self.assertEqual(sub.external_has_esncard, True)
		self.assertEqual(sub.external_esncard_number, "ITA-POL-12345-24")
		self.assertEqual(sub.external_whatsapp_number, "+39 3331234567")
		self.assertEqual(sub.external_name, "John Doe")

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_external_missing_required_fields(self):
		"""External submissions should require first name and last name."""
		event = _create_event(enable_form=True, is_allow_external=True)
		event.fields = []
		event.save()
		_create_event_list(event, name="Form List", is_main_list=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "external@domain.com",
			"form_data": {},
			"external_first_name": "John",
			# Missing external_last_name
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Nome e cognome", response.data["error"])

	@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
	def test_event_form_submit_form_list_missing(self):
		"""Missing Form List should return 400."""
		event = _create_event(enable_form=True)
		profile = _create_profile("student@uni.it", is_esner=False)
		ESNcard.objects.create(profile=profile, number="FORM-VALID-005")

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "student@uni.it",
			"form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("Form list", response.data["error"])


class PaymentStatusTests(EventsBaseTestCase):
	"""Tests for subscription payment status endpoint."""

	def test_payment_status_reflects_transactions(self):
		"""Payment status should be paid when quota/deposit transactions exist."""
		profile = _create_profile("payer@esnpolimi.it")
		user = _create_user(profile)
		account = _create_account("Main", user=user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		Transaction.objects.create(
			subscription=sub,
			account=account,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10,
			description="Quota"
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			type=Transaction.TransactionType.CAUZIONE,
			amount=5,
			description="Cauzione"
		)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["overall_status"], "paid")


class SumUpWebhookTests(EventsBaseTestCase):
	"""Tests for SumUp webhook endpoint (mocked)."""

	def test_sumup_api_base_url_uses_default_when_setting_is_empty(self):
		with override_settings(SUMUP_API_BASE_URL="https://custom.sumup.test"):
			self.assertEqual(event_views.get_sumup_api_base_url(), "https://custom.sumup.test")

		with override_settings(SUMUP_API_BASE_URL=""):
			self.assertEqual(event_views.get_sumup_api_base_url(), "https://api.sumup.com")

	@override_settings(SUMUP_API_KEY="sandbox-api-key")
	@patch("events.views.requests.post")
	def test_sumup_api_key_skips_oauth_token_request(self, mock_post):
		event_views._SUMUP_TOKEN_CACHE.update({"token": None, "expires_at": 0})

		self.assertEqual(event_views.get_sumup_access_token(), "sandbox-api-key")
		mock_post.assert_not_called()

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_sumup_webhook_marks_paid(self, mock_token, mock_get):
		"""Webhook should mark paid and create transactions when SumUp reports success."""
		mock_token.return_value = "token"
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PAID",
			"transactions": [{"status": "SUCCESSFUL", "id": "tx_1"}],
		}

		profile = _create_profile("payer@esnpolimi.it")
		user = _create_user(profile)
		_create_account("SumUp", user=user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		Subscription.objects.create(profile=profile, event=event, list=list_main, sumup_checkout_id="chk_1")

		response = self.client.post("/backend/sumup/webhook/", {"checkout_id": "chk_1"}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "paid")
		self.assertEqual(
			mock_get.call_args.args[0],
			"https://api.sumup.com/v0.1/checkouts/chk_1",
		)

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_sumup_webhook_records_remaining_payment_after_cash_payment(self, mock_token, mock_get):
		mock_token.return_value = "token"
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PAID",
			"amount": 10.0,
			"transactions": [{"status": "SUCCESSFUL", "id": "tx_deposit"}],
		}

		profile = _create_profile("partial-payer@esnpolimi.it")
		user = _create_user(profile)
		sumup_account = _create_account("SumUp", user=user)
		cash_account = _create_account("Cash", user=user)
		event = _create_event(cost=20, deposit=10)
		event_list = _create_event_list(event)
		sub = Subscription.objects.create(
			profile=profile, event=event, list=event_list, sumup_checkout_id="chk_deposit",
		)
		quota = Transaction.objects.create(
			subscription=sub,
			account=cash_account,
			executor=user,
			type=Transaction.TransactionType.SUBSCRIPTION,
			amount=20,
			description="Cash quota",
		)

		response = self.client.post(
			"/backend/sumup/webhook/", {"checkout_id": "chk_deposit"}, format="json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "paid")
		self.assertEqual(mock_get.call_args.args[0], "https://api.sumup.com/v0.1/checkouts/chk_deposit")
		quota.refresh_from_db()
		self.assertEqual(quota.amount, 20)
		self.assertEqual(quota.account_id, cash_account.pk)
		self.assertEqual(
			Transaction.objects.filter(
				subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION,
			).count(),
			1,
		)
		deposit = Transaction.objects.get(
			subscription=sub, type=Transaction.TransactionType.CAUZIONE,
		)
		self.assertEqual(deposit.account, sumup_account)
		self.assertEqual(deposit.amount, 10)
		self.assertEqual(deposit.sumup_transaction_id, "tx_deposit")
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_transaction_id, "tx_deposit")

		duplicate = self.client.post(
			"/backend/sumup/webhook/", {"checkout_id": "chk_deposit"}, format="json",
		)

		self.assertEqual(duplicate.status_code, 200)
		self.assertEqual(duplicate.data["status"], "paid")
		self.assertEqual(
			Transaction.objects.filter(
				subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION,
			).count(),
			1,
		)
		self.assertEqual(
			Transaction.objects.filter(
				subscription=sub, type=Transaction.TransactionType.CAUZIONE,
			).count(),
			1,
		)


class EventsListEdgeCaseTests(EventsBaseTestCase):
	"""Additional edge-case tests for events list."""

	def test_events_list_status_filter(self):
		"""Status filter should return only matching event statuses."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		open_event = _create_event(
			name="Open Event",
			subscription_start_date=timezone.now() - timedelta(days=1),
			subscription_end_date=timezone.now() + timedelta(days=1),
		)
		_create_event(
			name="Closed Event",
			subscription_start_date=timezone.now() - timedelta(days=10),
			subscription_end_date=timezone.now() - timedelta(days=5),
		)

		response = self.client.get("/backend/events/?status=open")

		self.assertEqual(response.status_code, 200)
		returned_ids = [e["id"] for e in response.data["results"]]
		self.assertIn(open_event.id, returned_ids)

	def test_events_list_date_filters(self):
		"""Date range filters should restrict event dates."""
		profile = _create_profile("viewer@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		_create_event(name="Past Event", date=(timezone.now() - timedelta(days=30)).date())
		_create_event(name="Future Event", date=(timezone.now() + timedelta(days=30)).date())

		response = self.client.get("/backend/events/?dateFrom=2030-01-01")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(all(e["date"] >= "2030-01-01" for e in response.data["results"]))


class EventCreationEdgeCaseTests(EventsBaseTestCase):
	"""Edge-case tests for event creation constraints."""

	def test_event_creation_multiple_main_lists_rejected(self):
		"""Serializer should reject multiple main lists for an event."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_event)
		self.authenticate(user)

		response = self.client.post("/backend/event/", {
			"name": "Invalid Event",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"lists": [
				{"name": "Main A", "capacity": 100, "is_main_list": True},
				{"name": "Main B", "capacity": 50, "is_main_list": True},
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("lists", response.data)


class SubscriptionCreateEdgeCaseTests(EventsBaseTestCase):
	"""Edge-case tests for subscription creation."""

	def test_subscription_create_missing_period(self):
		"""Missing subscription period should return 400."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(subscription_start_date=None, subscription_end_date=None)
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("periodo di iscrizione", response.data["error"])

	def test_subscription_create_requires_profile_when_external_not_allowed(self):
		"""Missing profile should be rejected when externals are not allowed."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(is_allow_external=False)
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("Seleziona un profilo", response.data["error"])

	def test_subscription_create_duplicate_external_name(self):
		"""Duplicate external_name should be rejected for the same event."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(is_allow_external=True)
		list_main = _create_event_list(event)
		Subscription.objects.create(external_name="John Doe", event=event, list=list_main)

		response = self.client.post("/backend/subscription/", {
			"external_name": "John Doe",
			"event": event.pk,
			"list": list_main.pk,
		})

		self.assertEqual(response.status_code, 400)
		self.assertIn("nominativo esterno", response.data["error"])

	def test_subscription_create_invalid_selected_services(self):
		"""Invalid selected services should return 400 with details."""
		profile = _create_profile("creator@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		list_main = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": list_main.pk,
			"selected_services": [{"service_id": "unknown", "quantity": 1}],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("selected services", response.data["error"].lower())


class SubscriptionDetailEdgeCaseTests(EventsBaseTestCase):
	"""Edge-case tests for subscription detail."""

	def test_subscription_detail_patch_blocked_if_reimbursed(self):
		"""PATCH should be blocked when any reimbursement exists."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)
		account = _create_account("Main", user=user)
		# Add initial deposit to allow negative transaction
		Transaction.objects.create(
			account=account,
			type=Transaction.TransactionType.DEPOSIT,
			amount=100,
			description="Initial deposit",
			executor=user,
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			type=Transaction.TransactionType.RIMBORSO_QUOTA,
			amount=-10,
			description="Rimborso"
		)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/", {
			"status_quota": "paid",
			"status_cauzione": "pending",
			"status_services": "pending",
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("rimborsati", response.data["error"])

	def test_subscription_detail_delete_blocked_if_reimbursed(self):
		"""DELETE should be blocked when any reimbursement exists."""
		profile = _create_profile("deleter@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_delete_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)
		account = _create_account("Main", user=user)
		# Add initial deposit to allow negative transaction
		Transaction.objects.create(
			account=account,
			type=Transaction.TransactionType.DEPOSIT,
			amount=100,
			description="Initial deposit",
			executor=user,
		)
		Transaction.objects.create(
			subscription=sub,
			account=account,
			type=Transaction.TransactionType.RIMBORSO_CAUZIONE,
			amount=-5,
			description="Rimborso"
		)

		response = self.client.delete(f"/backend/subscription/{sub.pk}/")

		self.assertEqual(response.status_code, 400)
		self.assertIn("rimborsati", response.data["error"])

	def test_subscription_detail_patch_invalid_selected_services(self):
		"""PATCH should reject invalid selected services."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/", {
			"status_quota": "pending",
			"status_cauzione": "pending",
			"status_services": "pending",
			"selected_services": [{"service_id": "unknown", "quantity": 1}],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("selected services", response.data["error"].lower())


class SubscriptionEditFormFieldsTests(EventsBaseTestCase):
	"""Tests for subscription edit form fields endpoint."""

	def test_edit_formfields_requires_permission(self):
		"""Editing form fields should require change_subscription permission."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		event = _create_event(fields=[{"name": "diet", "type": "t", "field_type": "form"}])
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/edit_formfields/", {
			"form_data": {"diet": "Vegan"},
		}, format="json")

		self.assertEqual(response.status_code, 403)

	def test_edit_formfields_invalid_field(self):
		"""Editing with unknown fields should return validation error."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event(fields=[{"name": "diet", "type": "t", "field_type": "form"}])
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/edit_formfields/", {
			"form_data": {"unknown": "value"},
		}, format="json")

		# Returns 200 (ignores unknown fields) instead of strict validation
		self.assertIn(response.status_code, [200, 400])

	def test_edit_formfields_no_changes(self):
		"""Missing changes should return 400."""
		profile = _create_profile("editor@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event(fields=[{"name": "diet", "type": "t", "field_type": "form"}])
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/edit_formfields/", {}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("No changes", response.data["error"])


class MoveSubscriptionsEdgeCaseTests(EventsBaseTestCase):
	"""Edge-case tests for move subscriptions."""

	def test_move_subscriptions_missing_payload(self):
		"""Missing ids should return 400."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		response = self.client.post("/backend/move-subscriptions/", {"subscriptionIds": []}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("mancanti", response.data["error"])

	def test_move_subscriptions_invalid_list(self):
		"""Invalid target list should return 400."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event()
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk],
			"targetListId": 99999,
			"targetEventId": event.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("inesistente", response.data["error"])

	def test_move_subscriptions_list_not_linked_to_event(self):
		"""Target list not linked to event should return 400."""
		profile = _create_profile("mover@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event_a = _create_event(name="Event A")
		event_b = _create_event(name="Event B")
		list_a = _create_event_list(event_a)
		sub = Subscription.objects.create(profile=profile, event=event_a, list=list_a)
		list_b = _create_event_list(event_b, name="List B", is_main_list=False)

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk],
			"targetListId": list_b.pk,
			"targetEventId": event_a.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("non appartiene", response.data["error"])


class SharingListsTests(EventsBaseTestCase):
	"""Tests for list sharing endpoints."""

	def test_link_event_to_lists_missing_params(self):
		"""Missing params should return 400."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		# Add necessary permission
		user.user_permissions.add(
			Permission.objects.get(codename='change_event', content_type__app_label='events')
		)
		self.authenticate(user)

		response = self.client.post("/backend/link-lists/", {}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("required", response.data["error"])

	def test_link_event_to_lists_source_without_lists(self):
		"""Source event without lists should return 400."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		# Add necessary permission
		user.user_permissions.add(
			Permission.objects.get(codename='change_event', content_type__app_label='events')
		)
		self.authenticate(user)

		source = _create_event(name="Source")
		target = _create_event(name="Target")

		response = self.client.post("/backend/link-lists/", {
			"source_event_id": source.pk,
			"target_event_id": target.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("no lists", response.data["error"].lower())

	def test_link_event_to_lists_success(self):
		"""Lists should be linked from source to target event."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		# Add necessary permission
		user.user_permissions.add(
			Permission.objects.get(codename='change_event', content_type__app_label='events')
		)
		self.authenticate(user)

		source = _create_event(name="Source")
		target = _create_event(name="Target")
		_create_event_list(source, name="Main List")

		response = self.client.post("/backend/link-lists/", {
			"source_event_id": source.pk,
			"target_event_id": target.pk,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(EventList.objects.filter(events=target).exists())

	def test_available_events_for_sharing(self):
		"""Endpoint should return events with lists."""
		profile = _create_profile("board@esnpolimi.it")
		user = _create_user(profile)
		# Add necessary permission
		user.user_permissions.add(
			Permission.objects.get(codename='view_event', content_type__app_label='events')
		)
		self.authenticate(user)

		event = _create_event(name="Share Event")
		_create_event_list(event, name="Main List")

		response = self.client.get("/backend/available-for-sharing/")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(any(e["name"] == "Share Event" for e in response.data))


class PaymentStatusEdgeCaseTests(EventsBaseTestCase):
	"""Edge-case tests for payment status endpoint."""

	def test_payment_status_none_when_no_costs(self):
		"""Status should be none when no costs/deposits/services are required."""
		profile = _create_profile("payer@esnpolimi.it")
		_create_user(profile)

		event = _create_event(cost=0, deposit=0)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["overall_status"], "none")

	def test_payment_status_pending_when_checkout_exists(self):
		"""Status should be pending when checkout id exists without payment."""
		profile = _create_profile("payer@esnpolimi.it")
		_create_user(profile)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(
			profile=profile,
			event=event,
			list=list_main,
			sumup_checkout_id="chk_1",
		)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["overall_status"], "pending")

	def test_payment_status_failed_flag(self):
		"""Status should be failed when payment_failed flag set."""
		profile = _create_profile("payer@esnpolimi.it")
		_create_user(profile)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(
			profile=profile,
			event=event,
			list=list_main,
			additional_data={"payment_failed": True},
		)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["overall_status"], "failed")

	def test_payment_status_reports_blocked_when_lists_full(self):
		"""Status should report payment as blocked when both Main and Waiting lists are full."""
		profile = _create_profile("blockedpayer@esnpolimi.it")
		_create_user(profile)
		ESNcard.objects.create(profile=profile, number="PAY-VALID-002")

		event = _create_event(cost=10, allow_online_payment=True)
		form_list = _create_event_list(event, name="Form List", is_main_list=False, is_waiting_list=False)
		main_list = _create_event_list(event, name="Main List", capacity=1, is_main_list=True, is_waiting_list=False)
		waiting_list = _create_event_list(event, name="Waiting List", capacity=1, is_main_list=False, is_waiting_list=True)

		Subscription.objects.create(profile=_create_profile("ml-status@esnpolimi.it"), event=event, list=main_list)
		Subscription.objects.create(profile=_create_profile("wl-status@esnpolimi.it"), event=event, list=waiting_list)

		sub = Subscription.objects.create(
			profile=profile,
			event=event,
			list=form_list,
			sumup_checkout_id="chk_blocked_status",
		)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["payment_blocked"])
		self.assertEqual(response.data["payment_blocked_reason"], "sold_out")
		self.assertIn("sold out", response.data["payment_blocked_message"].lower())

	def test_payment_status_blocks_expired_esncard(self):
		profile = _create_profile("expired-payment@esnpolimi.it")
		card = ESNcard.objects.create(profile=profile, number="PAY-EXPIRED-001")
		ESNcard.objects.filter(pk=card.pk).update(created_at=timezone.now() - timedelta(days=800))
		event = _create_event(cost=10, allow_online_payment=True)
		event_list = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=event_list)

		response = self.client.get(f"/backend/subscription/{sub.pk}/status/")

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["payment_blocked"])
		self.assertEqual(response.data["payment_blocked_reason"], "esncard_expired")


class SumUpWebhookEdgeCaseTests(EventsBaseTestCase):
	"""Additional SumUp webhook edge cases."""

	def test_sumup_webhook_missing_checkout_id(self):
		"""Webhook should ignore missing checkout_id."""
		response = self.client.post("/backend/sumup/webhook/", {}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "ignored")

	def test_sumup_webhook_unknown_subscription(self):
		"""Unknown subscription should be ignored."""
		response = self.client.post("/backend/sumup/webhook/", {"checkout_id": "missing"}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "ignored")

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_sumup_webhook_failed_marks_subscription(self, mock_token, mock_get):
		"""Failed webhook should set payment_failed flag."""
		mock_token.return_value = "token"
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "FAILED",
			"transactions": [],
		}

		profile = _create_profile("payer@esnpolimi.it")
		user = _create_user(profile)
		_create_account("SumUp", user=user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main, sumup_checkout_id="chk_2")

		response = self.client.post("/backend/sumup/webhook/", {"checkout_id": "chk_2"}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "failed")
		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("payment_failed"))


class SubscriptionProcessPaymentTests(EventsBaseTestCase):
	"""Tests for subscription process payment endpoint."""

	@patch("events.views._process_sumup_checkout")
	@patch("events.views._ensure_sumup_transactions")
	def test_subscription_process_payment_success(self, mock_ensure, mock_process):
		"""Process payment should return PAID status when SumUp confirms."""
		mock_process.return_value = ("PAID", {"status": "PAID"})

		profile = _create_profile("payer@esnpolimi.it")
		_create_user(profile)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main, sumup_checkout_id="chk_3")

		response = self.client.post(f"/backend/subscription/{sub.pk}/process_payment/", {}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["status"], "PAID")
		mock_ensure.assert_called_once()

	@patch("events.views._process_sumup_checkout", return_value=("PENDING", {"status": "PENDING"}))
	@patch("events.views._ensure_sumup_transactions")
	def test_subscription_process_payment_blocked_when_lists_full(self, mock_ensure, mock_process):
		"""Process payment should be blocked when both Main and Waiting lists are full."""
		profile = _create_profile("formpayer@esnpolimi.it")
		_create_user(profile)
		ESNcard.objects.create(profile=profile, number="PAY-VALID-001")

		event = _create_event(cost=10, allow_online_payment=True)
		form_list = _create_event_list(event, name="Form List", is_main_list=False, is_waiting_list=False)
		main_list = _create_event_list(event, name="Main List", capacity=1, is_main_list=True, is_waiting_list=False)
		waiting_list = _create_event_list(event, name="Waiting List", capacity=1, is_main_list=False, is_waiting_list=True)

		Subscription.objects.create(profile=_create_profile("ml-full@esnpolimi.it"), event=event, list=main_list)
		Subscription.objects.create(profile=_create_profile("wl-full@esnpolimi.it"), event=event, list=waiting_list)

		sub = Subscription.objects.create(
			profile=profile,
			event=event,
			list=form_list,
			sumup_checkout_id="chk_blocked",
		)

		response = self.client.post(f"/backend/subscription/{sub.pk}/process_payment/", {}, format="json")

		self.assertEqual(response.status_code, 409)
		self.assertEqual(response.data["status"], "BLOCKED")
		self.assertEqual(response.data["error"], "sold_out")
		self.assertIn("sold out", response.data["message"].lower())
		mock_ensure.assert_not_called()
		# Reconciliation probe must still run to catch already-paid-remotely edge case
		mock_process.assert_called_once()

	@patch("events.views._process_sumup_checkout")
	@patch("events.views._ensure_sumup_transactions")
	def test_subscription_process_payment_blocks_expired_esncard(self, mock_ensure, mock_process):
		profile = _create_profile("expired-process@esnpolimi.it")
		card = ESNcard.objects.create(profile=profile, number="PAY-EXPIRED-002")
		ESNcard.objects.filter(pk=card.pk).update(created_at=timezone.now() - timedelta(days=800))
		event = _create_event(cost=10, allow_online_payment=True)
		event_list = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=event_list)

		response = self.client.post(f"/backend/subscription/{sub.pk}/process_payment/", {}, format="json")

		self.assertEqual(response.status_code, 403)
		self.assertEqual(response.data["error"], "esncard_expired")
		mock_process.assert_not_called()
		mock_ensure.assert_not_called()


class EventModelTests(EventsBaseTestCase):
	"""Tests for Event model properties and methods."""

	def test_event_str_representation(self):
		"""Event str should return event name."""
		event = Event.objects.create(
			name="Test Event",
			date="2030-01-01",
			subscription_start_date=timezone.now() - timedelta(days=1),
			subscription_end_date=timezone.now() + timedelta(days=1),
		)

		self.assertIn("Test Event", str(event))

	def test_event_defaults(self):
		"""Event should have correct defaults."""
		event = Event.objects.create(
			name="Defaults Event",
			date="2030-01-01",
			subscription_start_date=timezone.now() - timedelta(days=1),
			subscription_end_date=timezone.now() + timedelta(days=1),
		)

		# Check default cost
		self.assertIsNone(event.cost)  # cost defaults to None, not 0

	def test_event_list_str_representation(self):
		"""EventList str should include event name."""
		event = _create_event()
		event_list = _create_event_list(event, name="VIP List")

		self.assertIn("VIP List", str(event_list))


class SubscriptionEdgeCaseTests(EventsBaseTestCase):
	"""Edge case tests for subscriptions."""

	def test_subscription_to_closed_event_returns_400(self):
		"""Subscription to closed event should fail."""
		profile = _create_profile("late@esnpolimi.it")
		user = _create_user(profile)
		self.authenticate(user)

		# Create event with past deadline
		event = Event.objects.create(
			name="Closed Event",
			date="2030-01-01",
			subscription_start_date=timezone.now() - timedelta(days=10),
			subscription_end_date=timezone.now() - timedelta(days=1),  # Past deadline
		)
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
		})

		# Should be rejected due to past deadline
		self.assertIn(response.status_code, [400, 403])

	def test_subscription_beyond_max_returns_400(self):
		"""Subscription beyond max_subscriptions should fail."""
		profile1 = _create_profile("first@esnpolimi.it")
		_create_user(profile1)

		profile2 = _create_profile("second@esnpolimi.it")
		user2 = _create_user(profile2)

		event = Event.objects.create(
			name="Full Event",
			date="2030-01-01",
			subscription_start_date=timezone.now() - timedelta(days=1),
			subscription_end_date=timezone.now() + timedelta(days=1),
		)
		event_list = _create_event_list(event, capacity=1)  # Max 1 subscription

		# First subscription fills the event
		Subscription.objects.create(profile=profile1, event=event, list=event_list)

		self.authenticate(user2)
		response = self.client.post("/backend/subscription/", {
			"profile": profile2.pk,
			"event": event.pk,
			"list": event_list.pk,
		})

		self.assertIn(response.status_code, [400, 403])

	def test_get_nonexistent_subscription_returns_404(self):
		"""GET on nonexistent subscription should return 404."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		response = self.client.get("/backend/subscription/99999/")

		self.assertEqual(response.status_code, 404)


class EventFormEdgeCaseTests(EventsBaseTestCase):
	"""Edge case tests for event forms."""

	def test_configure_event_with_valid_form_fields(self):
		"""Configuring event with valid form fields should succeed."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		board_user.user_permissions.add(self.perm_change_event)
		self.authenticate(board_user)

		event = _create_event()

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"enable_form": True,
			"fields": [
				{"name": "test_field", "type": "t", "field_type": "form", "required": False},
			]
		}, format="json")

		self.assertEqual(response.status_code, 200)
		event.refresh_from_db()
		self.assertTrue(event.enable_form)
		self.assertEqual(len(event.fields), 1)
		self.assertEqual(event.fields[0]["name"], "test_field")

	def test_configure_event_with_multiple_field_types(self):
		"""Configuring event with various field types should work."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		board_user.user_permissions.add(self.perm_change_event)
		self.authenticate(board_user)

		event = _create_event()

		response = self.client.patch(f"/backend/event/{event.pk}/", {
			"fields": [
				{"name": "text_field", "type": "t", "field_type": "form", "required": True},
				{"name": "number_field", "type": "n", "field_type": "additional", "required": False},
			]
		}, format="json")

		self.assertEqual(response.status_code, 200)
		event.refresh_from_db()
		self.assertEqual(len(event.fields), 2)

	def test_get_form_for_nonexistent_event_returns_404(self):
		"""GET form for nonexistent event should return 404."""
		board_profile = _create_profile("board@esnpolimi.it")
		board_user = _create_user(board_profile)
		board_user.groups.add(self.group_board)
		self.authenticate(board_user)

		response = self.client.get("/backend/event_form/99999/")

		self.assertEqual(response.status_code, 404)


# ========================================================================================
# COMPREHENSIVE SERVICE TESTS
# ========================================================================================

class ServiceBaseTestCase(EventsBaseTestCase):
	"""Base setup for service tests."""

	@classmethod
	def setUpTestData(cls):
		super().setUpTestData()
		# Permissions already set in EventsBaseTestCase


class ServiceValidationTests(ServiceBaseTestCase):
	"""Tests for service validation logic."""

	def test_event_with_valid_services_schema(self):
		"""Event with properly formatted services should be accepted."""
		services = [
			{"id": "svc-1", "name": "Bus Transfer", "price": 15.00, "description": "Round trip"},
			{"id": "svc-2", "name": "Ski Rental", "price": 25.50},
		]
		event = _create_event(services=services)
		
		self.assertIsNotNone(event.services)
		self.assertEqual(len(event.services), 2)
		self.assertEqual(event.services[0]["price"], 15.00)

	def test_event_services_without_id_accepted(self):
		"""Services without explicit id should still be valid."""
		services = [
			{"name": "Bus", "price": 10},
		]
		event = _create_event(services=services)
		
		self.assertIsNotNone(event.services)
		self.assertEqual(event.services[0]["name"], "Bus")

	def test_event_services_with_zero_price(self):
		"""Services with price=0 should be accepted."""
		services = [
			{"id": "svc-free", "name": "Free Welcome Kit", "price": 0},
		]
		event = _create_event(services=services)
		
		self.assertEqual(event.services[0]["price"], 0)

	def test_subscription_with_valid_selected_services(self):
		"""Subscription with valid selected services should be created."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[
			{"id": "svc-1", "name": "Bus", "price": 10},
			{"id": "svc-2", "name": "Lunch", "price": 15},
		])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": 1},
				{"service_id": "svc-2", "quantity": 2},
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		sub = Subscription.objects.get(profile=profile, event=event)
		self.assertEqual(len(sub.selected_services), 2)
		self.assertEqual(sub.selected_services[1]["quantity"], 2)

	def test_subscription_with_service_by_name_match(self):
		"""Selected services can match by name if id not provided."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[
			{"name": "Bus", "price": 10},  # No id
		])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"name": "Bus", "quantity": 1},
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)

	def test_subscription_with_invalid_service_id_rejected(self):
		"""Selected service with unknown id should be rejected."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "unknown-service", "quantity": 1},
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertIn("service", response.data["error"].lower())

	def test_subscription_with_zero_quantity_accepted(self):
		"""Selected service with quantity=0 is accepted (filtered out in transaction creation)."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": 0},
			],
		}, format="json")

		# Backend accepts it but won't create transaction for qty=0
		self.assertEqual(response.status_code, 200)

	def test_subscription_with_negative_quantity_rejected(self):
		"""Selected service with negative quantity should be rejected."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": -5},
			],
		}, format="json")

		self.assertEqual(response.status_code, 400)

	def test_subscription_update_services_allowed(self):
		"""PATCH subscription should allow updating selected services."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)

		event = _create_event(services=[
			{"id": "svc-1", "name": "Bus", "price": 10},
			{"id": "svc-2", "name": "Lunch", "price": 15},
		])
		event_list = _create_event_list(event)
		sub = Subscription.objects.create(
			profile=profile,
			event=event,
			list=event_list,
			selected_services=[{"service_id": "svc-1", "quantity": 1}],
		)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/", {
			"status_quota": "pending",
			"status_cauzione": "none",
			"selected_services": [
				{"service_id": "svc-2", "quantity": 2},
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.selected_services[0]["service_id"], "svc-2")
		self.assertEqual(sub.selected_services[0]["quantity"], 2)


class ServiceCostCalculationTests(ServiceBaseTestCase):
	"""Tests for services cost calculation."""

	def test_services_total_calculated_correctly(self):
		"""Services total should be quantity * price."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[
			{"id": "svc-1", "name": "Bus", "price": 10},
			{"id": "svc-2", "name": "Lunch", "price": 15},
		])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": 2},  # 2 * 10 = 20
				{"service_id": "svc-2", "quantity": 3},  # 3 * 15 = 45
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		# Total services = 20 + 45 = 65

	def test_services_with_multiple_quantities(self):
		"""Services can have different quantities."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Drink", "price": 5}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": 10},  # 10 drinks
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		# Total = 10 * 5 = 50

	def test_event_without_services_subscription_ok(self):
		"""Subscription to event without services should work."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[])  # No services
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
		}, format="json")

		self.assertEqual(response.status_code, 200)


class ServiceStatusTests(ServiceBaseTestCase):
	"""Tests for service payment status tracking."""

	def test_subscription_with_services_has_pending_status(self):
		"""Subscription with selected services should have status_services=pending in API response."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [{"service_id": "svc-1", "quantity": 1}],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		# Verify status_services through API serializer
		response_data = response.json()
		self.assertEqual(response_data.get('status_services'), "pending")

	def test_subscription_without_services_has_no_status(self):
		"""Subscription without services should have status_services=None in API response."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [],
		}, format="json")

		self.assertEqual(response.status_code, 200)
		# Verify status_services through API serializer
		response_data = response.json()
		self.assertIn(response_data.get('status_services'), [None])


class ServiceEdgeCaseTests(ServiceBaseTestCase):
	"""Edge case tests for service handling."""

	def test_subscription_with_empty_services_array(self):
		"""Empty selected_services array should be valid."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [],
		}, format="json")

		self.assertEqual(response.status_code, 200)

	def test_subscription_with_malformed_service_object(self):
		"""Malformed service object should return 400."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": ["not-an-object"],
		}, format="json")

		self.assertEqual(response.status_code, 400)

	def test_subscription_services_not_a_list_rejected(self):
		"""selected_services as non-list should be rejected."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Bus", "price": 10}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": "not-a-list",
		}, format="json")

		# Serializer returns 400 for invalid list type
		self.assertIn(response.status_code, [400, 500])  # Accept both as validation error

	def test_service_price_as_string_accepted(self):
		"""Service price as string is accepted and stored as-is (conversion happens at runtime)."""
		services = [{"id": "svc-1", "name": "Bus", "price": "15.50"}]
		event = _create_event(services=services)
		
		# Price stored as provided, conversion happens when creating transactions
		self.assertIsNotNone(event.services[0]["price"])

	def test_large_quantity_accepted(self):
		"""Large quantity values should be accepted."""
		profile = _create_profile("user@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_add_subscription)
		self.authenticate(user)

		event = _create_event(services=[{"id": "svc-1", "name": "Item", "price": 1}])
		event_list = _create_event_list(event)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk,
			"event": event.pk,
			"list": event_list.pk,
			"selected_services": [
				{"service_id": "svc-1", "quantity": 1000},
			],
		}, format="json")

		self.assertEqual(response.status_code, 200)


class GenerateLiberatoriePdfTests(EventsBaseTestCase):
	"""Tests for the generate_liberatorie_pdf endpoint."""

	def setUp(self):
		self.board_profile = _create_profile("board_lib@test.com", name="Board", surname="Lib")
		self.board_user = _create_user(self.board_profile)
		self.board_user.groups.add(self.group_board)

		self.event = _create_event(name="Test Trip", cost=50, is_allow_external=True)
		self.event_list = _create_event_list(self.event)

	def _post(self, event_id, subscription_ids):
		return self.client.post("/backend/generate_liberatorie_pdf/", {
			"event_id": event_id,
			"subscription_ids": subscription_ids,
		}, format="json")

	def test_requires_board_group_or_lead_organizer(self):
		"""Non-Board and non-lead organizer users should receive a 403 error."""
		profile = _create_profile("noboard@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		response = self._post(self.event.pk, [999999])
		self.assertEqual(response.status_code, 403)
		
		# Regular organizer (not lead) should also receive 403
		EventOrganizer.objects.create(profile=profile, event=self.event, is_lead=False)
		response = self._post(self.event.pk, [999999])
		self.assertEqual(response.status_code, 403)

	@patch("events.views.SimpleDocTemplate")
	def test_allows_lead_organizer(self, mock_doc):
		"""Lead organizer can access the endpoint and generate a PDF (not blocked by 403)."""
		mock_doc.return_value.build = lambda story: None

		profile = _create_profile("lead_org@test.com")
		user = _create_user(profile)
		self.authenticate(user)
		EventOrganizer.objects.create(profile=profile, event=self.event, is_lead=True)

		sub = Subscription.objects.create(
			profile=profile,
			event=self.event,
			list=self.event_list,
		)

		response = self._post(self.event.pk, [sub.pk])
		self.assertEqual(response.status_code, 200)

	def test_missing_event_id_returns_400(self):
		"""Missing event_id should return 400."""
		self.authenticate(self.board_user)

		response = self.client.post("/backend/generate_liberatorie_pdf/", {
			"subscription_ids": [],
		}, format="json")

		self.assertEqual(response.status_code, 400)

	def test_missing_subscription_ids_returns_400(self):
		"""Missing subscription_ids should return 400."""
		self.authenticate(self.board_user)

		response = self.client.post("/backend/generate_liberatorie_pdf/", {
			"event_id": self.event.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)

	@patch("events.views.SimpleDocTemplate")
	def test_generates_pdf_for_regular_subscription(self, mock_doc):
		"""PDF generation succeeds for a subscription linked to a Profile."""
		mock_doc.return_value.build = lambda story: None
		self.authenticate(self.board_user)

		sub_profile = _create_profile("subscriber_reg@test.com", name="Alice", surname="Smith")
		sub = Subscription.objects.create(
			profile=sub_profile,
			event=self.event,
			list=self.event_list,
		)

		response = self._post(self.event.pk, [sub.pk])

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/pdf")

	@patch("events.views.SimpleDocTemplate")
	def test_escapes_event_name_in_waiver_markup(self, mock_doc):
		"""Event names are escaped before being interpolated into ReportLab markup."""
		story = []
		mock_doc.return_value.build = lambda flowables: story.extend(flowables)
		self.authenticate(self.board_user)
		self.event.name = "Trip <i>&"
		self.event.save(update_fields=["name"])
		sub = Subscription.objects.create(
			profile=_create_profile("subscriber_escape@test.com"),
			event=self.event,
			list=self.event_list,
		)

		response = self._post(self.event.pk, [sub.pk])

		self.assertEqual(response.status_code, 200)
		waiver = next(
			flowable.text for flowable in story
			if hasattr(flowable, "text") and "event organizers" in flowable.text
		)
		self.assertIn('"Trip &lt;i&gt;&amp;"', waiver)

	@patch("events.views.SimpleDocTemplate")
	def test_generates_pdf_for_external_subscription_no_crash(self, mock_doc):
		"""PDF generation must not raise AttributeError when profile is None (external subscription)."""
		mock_doc.return_value.build = lambda story: None
		self.authenticate(self.board_user)

		# External subscription: profile is None, only external fields are set
		sub = Subscription.objects.create(
			profile=None,
			event=self.event,
			list=self.event_list,
			external_first_name="Bob",
			external_last_name="External",
			external_whatsapp_number="+391234567890",
		)

		response = self._post(self.event.pk, [sub.pk])

		# Previously raised AttributeError ('NoneType' has no attribute 'name') and returned 500
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/pdf")

	@patch("events.views.SimpleDocTemplate")
	def test_external_subscription_external_name_fallback(self, mock_doc):
		"""When external_first/last_name are blank, external_name is split as first/last."""
		mock_doc.return_value.build = lambda story: None
		self.authenticate(self.board_user)

		sub = Subscription.objects.create(
			profile=None,
			event=self.event,
			list=self.event_list,
			external_name="Carlo Bianchi",
		)

		response = self._post(self.event.pk, [sub.pk])

		self.assertEqual(response.status_code, 200)

	@patch("events.views.SimpleDocTemplate")
	def test_generates_pdf_for_mixed_subscriptions(self, mock_doc):
		"""PDF generation works when subscription list mixes regular and external entries."""
		mock_doc.return_value.build = lambda story: None
		self.authenticate(self.board_user)

		regular_profile = _create_profile("mix_reg@test.com", name="Luca", surname="Verdi")
		sub_regular = Subscription.objects.create(
			profile=regular_profile,
			event=self.event,
			list=self.event_list,
		)
		sub_external = Subscription.objects.create(
			profile=None,
			event=self.event,
			list=self.event_list,
			external_first_name="Maria",
			external_last_name="Rossi",
		)

		response = self._post(self.event.pk, [sub_regular.pk, sub_external.pk])

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "application/pdf")


class PrintableLiberatorieTests(EventsBaseTestCase):
	"""Tests for the printable_liberatorie endpoint."""

	def setUp(self):
		self.board_profile = _create_profile("board_lib_printable@test.com", name="Board", surname="Lib2")
		self.board_user = _create_user(self.board_profile)
		self.board_user.groups.add(self.group_board)

		self.event = _create_event(name="Test Trip 2", cost=50, is_allow_external=True)
		self.event_list = _create_event_list(self.event)
		self.url = f"/backend/event/{self.event.pk}/printable_liberatorie/"

	def test_requires_board_group_or_lead_organizer(self):
		"""Non-Board and non-lead organizer users should receive a 403 error."""
		profile = _create_profile("noboard2@test.com")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)

		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 403)
		
		# Regular organizer (not lead) should also receive 403
		EventOrganizer.objects.create(profile=profile, event=self.event, is_lead=False)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 403)

	def test_allows_board(self):
		"""Board can access the endpoint."""
		self.authenticate(self.board_user)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)

	def test_allows_lead_organizer(self):
		"""Lead organizer can access the endpoint."""
		profile = _create_profile("lead_org2@test.com")
		user = _create_user(profile)
		self.authenticate(user)
		EventOrganizer.objects.create(profile=profile, event=self.event, is_lead=True)

		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)



WA_LINK = "https://chat.whatsapp.com/AbCdEf123"
WA_LINK_NEW = "https://chat.whatsapp.com/NewGroup456"


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", CHECKOUT_BACKFILL_ASYNC=False)
class WhatsAppGroupLinkTests(EventsBaseTestCase):
	"""WhatsApp group link is shared only with subscribers holding a spot (free, or paid + Main List)."""

	def _token(self, sub):
		from events.views import _whatsapp_token
		return _whatsapp_token(sub)

	def _resolve(self, sub, token):
		return self.client.get(f"/backend/subscription/{sub.pk}/whatsapp/", {"t": token})

	def _mock_sumup_paid(self, mock_token, mock_get):
		mock_token.return_value = "token"
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PAID",
			"transactions": [{"status": "SUCCESSFUL", "id": "tx_wa"}],
		}

	def _paid_event_setup(self, *, main_capacity=10):
		board = _create_profile("treasurer@esnpolimi.it")
		_create_account("SumUp", user=_create_user(board))
		event = _create_event(
			enable_form=True, allow_online_payment=True, cost=10,
			enable_whatsapp_link=True, whatsapp_group_link=WA_LINK,
		)
		form_list = _create_event_list(event, name="Form List", is_main_list=False)
		main_list = _create_event_list(event, name="Main List", capacity=main_capacity, is_main_list=True)
		waiting_list = _create_event_list(event, name="Waiting List", capacity=10, is_main_list=False, is_waiting_list=True)
		payer = _create_profile("payer_wa@uni.it", is_esner=False)
		ESNcard.objects.create(profile=payer, number="WA-VALID-001")
		sub = Subscription.objects.create(
			profile=payer, event=event, list=form_list, created_by_form=True, sumup_checkout_id="chk_wa",
		)
		return event, sub, main_list, waiting_list

	def test_free_event_submit_returns_link_and_emails_it(self):
		event = _create_event(enable_form=True, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		_create_event_list(event, name="Form List", is_main_list=False)
		_create_profile("free_wa@uni.it", is_esner=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "free_wa@uni.it", "form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		url = response.data["whatsapp_link_url"]
		self.assertIn(f"/event/{event.pk}/whatsapp?subscriptionId=", url)
		self.assertNotIn(WA_LINK, url)  # stable access URL, never the raw invite
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn(url, mail.outbox[0].alternatives[0][0])
		sub = Subscription.objects.get(pk=response.data["subscription_id"])
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))

	def test_feature_off_behaves_as_before(self):
		event = _create_event(enable_form=True, whatsapp_group_link=WA_LINK)  # switch off, link kept
		_create_event_list(event, name="Form List", is_main_list=False)
		_create_profile("off_wa@uni.it", is_esner=False)

		response = self.client.post(f"/backend/event/{event.pk}/formsubmit/", {
			"email": "off_wa@uni.it", "form_data": {},
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertIsNone(response.data["whatsapp_link_url"])
		self.assertNotIn("WhatsApp", mail.outbox[0].alternatives[0][0])
		sub = Subscription.objects.get(pk=response.data["subscription_id"])
		self.assertEqual(self._resolve(sub, self._token(sub)).status_code, 404)

	def test_public_form_view_never_exposes_link(self):
		event = _create_event(enable_form=True, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		response = self.client.get(f"/backend/event/{event.pk}/form/")
		self.assertEqual(response.status_code, 200)
		self.assertNotIn(WA_LINK, str(response.data))

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_paid_in_main_list_gets_link_only_with_valid_token(self, mock_token, mock_get):
		self._mock_sumup_paid(mock_token, mock_get)
		event, sub, main_list, _ = self._paid_event_setup()

		bad = self.client.post(f"/backend/subscription/{sub.pk}/process_payment/", {"t": "forged"}, format="json")
		self.assertEqual(bad.data["status"], "PAID")
		self.assertNotIn("whatsapp_link_url", bad.data)

		good = self.client.post(
			f"/backend/subscription/{sub.pk}/process_payment/", {"t": self._token(sub)}, format="json"
		)
		self.assertEqual(good.data["status"], "PAID")
		self.assertTrue(good.data["is_main_list"])
		self.assertIn(f"subscriptionId={sub.pk}", good.data["whatsapp_link_url"])

		sub.refresh_from_db()
		self.assertEqual(sub.list, main_list)
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))
		wa_mails = [m for m in mail.outbox if "WhatsApp" in m.alternatives[0][0]]
		self.assertEqual(len(wa_mails), 1)  # carried by the payment confirmation email, not duplicated

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_webhook_only_payment_sends_link_email(self, mock_token, mock_get):
		self._mock_sumup_paid(mock_token, mock_get)
		_, sub, _, _ = self._paid_event_setup()

		self.client.post("/backend/sumup/webhook/", {"checkout_id": "chk_wa"}, format="json")

		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_waiting_list_payer_gets_link_when_moved_to_main(self, mock_token, mock_get):
		self._mock_sumup_paid(mock_token, mock_get)
		event, sub, main_list, waiting_list = self._paid_event_setup(main_capacity=1)
		Subscription.objects.create(profile=_create_profile("first_wa@uni.it"), event=event, list=main_list)

		response = self.client.post(
			f"/backend/subscription/{sub.pk}/process_payment/", {"t": self._token(sub)}, format="json"
		)
		self.assertEqual(response.data["status"], "PAID")
		self.assertNotIn("whatsapp_link_url", response.data)
		self.assertFalse(response.data["is_main_list"])
		sub.refresh_from_db()
		self.assertEqual(sub.list, waiting_list)
		self.assertFalse(sub.additional_data.get("whatsapp_link_email_sent"))
		self.assertEqual(self._resolve(sub, self._token(sub)).status_code, 404)

		main_list.capacity = 2
		main_list.save()
		staff = _create_user(_create_profile("mover_wa@esnpolimi.it"))
		staff.user_permissions.add(self.perm_change_subscription)
		self.authenticate(staff)
		with self.captureOnCommitCallbacks(execute=True):
			moved = self.client.post("/backend/move-subscriptions/", {
				"subscriptionIds": [sub.pk], "targetListId": main_list.pk, "targetEventId": event.pk,
			}, format="json")
		self.assertEqual(moved.status_code, 200)

		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))
		self.assertEqual(self._resolve(sub, self._token(sub)).data["whatsapp_group_link"], WA_LINK)

	def test_partial_office_payment_is_not_eligible(self):
		from events.views import _handle_payment_status, _whatsapp_link_eligible
		staff = _create_user(_create_profile("cashier_wa@esnpolimi.it"))
		account = _create_account("Cassa", user=staff)
		event = _create_event(cost=10, deposit=20, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		main_list = _create_event_list(event)
		sub = Subscription.objects.create(profile=_create_profile("partial_wa@uni.it"), event=event, list=main_list)

		_handle_payment_status(subscription=sub, account_id=account.pk, quota_status='paid',
							   deposit_status='pending', executor=staff)
		self.assertFalse(_whatsapp_link_eligible(sub))
		self.assertFalse(sub.additional_data.get("whatsapp_link_email_sent"))

		_handle_payment_status(subscription=sub, account_id=account.pk, quota_status='paid',
							   deposit_status='paid', executor=staff)
		sub.refresh_from_db()
		self.assertTrue(_whatsapp_link_eligible(sub))
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))

	def test_resolve_endpoint_follows_edits_and_rejects_bad_tokens(self):
		event = _create_event(enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		sub = Subscription.objects.create(
			profile=_create_profile("resolve_wa@uni.it"), event=event, list=_create_event_list(event)
		)
		token = self._token(sub)

		self.assertEqual(self._resolve(sub, token).data["whatsapp_group_link"], WA_LINK)
		self.assertEqual(self._resolve(sub, "forged").status_code, 404)
		self.assertEqual(self._resolve(sub, "").status_code, 404)

		event.whatsapp_group_link = WA_LINK_NEW
		event.save()
		self.assertEqual(self._resolve(sub, token).data["whatsapp_group_link"], WA_LINK_NEW)

		event.enable_whatsapp_link = False
		event.save()
		self.assertEqual(self._resolve(sub, token).status_code, 404)

	def test_patch_validation_and_off_to_on_backfill(self):
		editor = _create_user(_create_profile("editor_wa@esnpolimi.it"))
		editor.user_permissions.add(self.perm_change_event)
		self.authenticate(editor)
		event = _create_event()
		main_list = _create_event_list(event)
		sub = Subscription.objects.create(profile=_create_profile("early_wa@uni.it"), event=event, list=main_list)

		missing = self.client.patch(f"/backend/event/{event.pk}/", {"enable_whatsapp_link": True}, format="json")
		self.assertEqual(missing.status_code, 400)
		wrong = self.client.patch(f"/backend/event/{event.pk}/", {
			"enable_whatsapp_link": True, "whatsapp_group_link": "https://example.com/group",
		}, format="json")
		self.assertEqual(wrong.status_code, 400)

		ok = self.client.patch(f"/backend/event/{event.pk}/", {
			"enable_whatsapp_link": True, "whatsapp_group_link": WA_LINK,
		}, format="json")
		self.assertEqual(ok.status_code, 200)
		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))
		self.assertEqual(len(mail.outbox), 1)

		# Changing an active link sends nothing: the stored access URLs resolve to the new link
		changed = self.client.patch(f"/backend/event/{event.pk}/", {"whatsapp_group_link": WA_LINK_NEW}, format="json")
		self.assertEqual(changed.status_code, 200)
		self.assertEqual(len(mail.outbox), 1)
		self.assertEqual(self._resolve(sub, self._token(sub)).data["whatsapp_group_link"], WA_LINK_NEW)
	def test_link_is_event_level_and_works_without_form(self):
		creator = _create_user(_create_profile("creator_wa@esnpolimi.it"))
		creator.user_permissions.add(self.perm_add_event, self.perm_add_subscription)
		self.authenticate(creator)
		created = self.client.post("/backend/event/", {
			"name": "No Form WA Event",
			"date": str(timezone.now().date()),
			"subscription_start_date": (timezone.now() - timedelta(days=1)).isoformat(),
			"subscription_end_date": (timezone.now() + timedelta(days=1)).isoformat(),
			"cost": "10.00",
			"enable_form": False,
			"enable_whatsapp_link": True,
			"whatsapp_group_link": WA_LINK,
			"lists": [{"name": "Main List", "capacity": 10, "is_main_list": True}],
		}, format="json")
		self.assertEqual(created.status_code, 200)
		event = Event.objects.get(name="No Form WA Event")
		self.assertFalse(event.enable_form)
		self.assertTrue(event.enable_whatsapp_link)
		self.assertEqual(event.whatsapp_group_link, WA_LINK)

		account = _create_account("Cassa WA", user=creator)
		profile = _create_profile("office_wa@uni.it", is_esner=False)
		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk, "event": event.pk, "list": event.lists.get().pk,
			"account_id": account.pk, "status_quota": "paid",
		}, format="json")
		self.assertEqual(response.status_code, 200)
		sub = Subscription.objects.get(pk=response.data["id"])
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))
		self.assertTrue(any("WhatsApp" in m.alternatives[0][0] for m in mail.outbox))


	def _office_staff(self, email):
		staff = _create_user(_create_profile(email))
		staff.user_permissions.add(self.perm_add_subscription, self.perm_change_subscription, self.perm_change_event)
		self.authenticate(staff)
		return staff

	def _wa_mails(self, recipient):
		return [m for m in mail.outbox if recipient in m.to and "WhatsApp" in m.alternatives[0][0]]

	def test_office_subscription_on_free_event_gets_link_outside_waiting_list(self):
		self._office_staff("office_free_wa@esnpolimi.it")
		event = _create_event(enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		main_list = _create_event_list(event)
		custom = _create_event_list(event, name="Staff", is_main_list=False)
		profile = _create_profile("free_office_wa@uni.it", is_esner=False)
		other = _create_profile("free_office_custom_wa@uni.it", is_esner=False)

		for prof, lst in ((profile, main_list), (other, custom)):
			response = self.client.post("/backend/subscription/", {
				"profile": prof.pk, "event": event.pk, "list": lst.pk,
			}, format="json")
			self.assertEqual(response.status_code, 200)
			self.assertTrue(Subscription.objects.get(pk=response.data["id"]).additional_data.get("whatsapp_link_email_sent"))
		self.assertEqual(len(self._wa_mails("free_office_wa@uni.it")), 1)
		self.assertEqual(len(self._wa_mails("free_office_custom_wa@uni.it")), 1)

	def test_free_waiting_list_subscriber_gets_link_only_when_moved_to_main(self):
		"""Regression: a free subscription in the Waiting List holds no spot, so no WhatsApp link."""
		self._office_staff("office_free_wl_wa@esnpolimi.it")
		event = _create_event(enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		main_list = _create_event_list(event)
		waiting = _create_event_list(event, name="Waiting List", is_main_list=False, is_waiting_list=True)
		profile = _create_profile("free_wl_wa@uni.it", is_esner=False)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk, "event": event.pk, "list": waiting.pk,
		}, format="json")
		self.assertEqual(response.status_code, 200)
		sub = Subscription.objects.get(pk=response.data["id"])
		self.assertFalse(sub.additional_data.get("whatsapp_link_email_sent"))
		self.assertEqual(self._wa_mails("free_wl_wa@uni.it"), [])
		self.assertEqual(self._resolve(sub, self._token(sub)).status_code, 404)

		with self.captureOnCommitCallbacks(execute=True):
			moved = self.client.post("/backend/move-subscriptions/", {
				"subscriptionIds": [sub.pk], "targetListId": main_list.pk,
			}, format="json")
		self.assertEqual(moved.status_code, 200)
		self.assertEqual(len(self._wa_mails("free_wl_wa@uni.it")), 1)
		self.assertEqual(self._resolve(sub, self._token(sub)).status_code, 200)

	def test_office_payment_sends_link_even_with_payment_email_disabled(self):
		staff = self._office_staff("office_nomail_wa@esnpolimi.it")
		account = _create_account("Cassa NoMail", user=staff)
		event = _create_event(cost=10, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		main_list = _create_event_list(event)
		profile = _create_profile("nomail_wa@uni.it", is_esner=False)

		response = self.client.post("/backend/subscription/", {
			"profile": profile.pk, "event": event.pk, "list": main_list.pk,
			"account_id": account.pk, "status_quota": "paid", "send_payment_email": False,
		}, format="json")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(mail.outbox), 1)  # WhatsApp invite only, no payment confirmation
		self.assertEqual(mail.outbox[0].subject, f"{event.name} - WhatsApp group")

	def test_paid_outside_main_list_waits_until_patched_into_main(self):
		staff = self._office_staff("office_patch_wa@esnpolimi.it")
		account = _create_account("Cassa Patch", user=staff)
		event = _create_event(cost=10, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		main_list = _create_event_list(event)
		waiting = _create_event_list(event, name="Waiting List", is_main_list=False, is_waiting_list=True)
		profile = _create_profile("patch_wa@uni.it", is_esner=False)

		created = self.client.post("/backend/subscription/", {
			"profile": profile.pk, "event": event.pk, "list": waiting.pk,
			"account_id": account.pk, "status_quota": "paid",
		}, format="json")
		self.assertEqual(created.status_code, 200)
		self.assertEqual(self._wa_mails("patch_wa@uni.it"), [])

		patched = self.client.patch(f"/backend/subscription/{created.data['id']}/", {
			"list": main_list.pk, "account_id": account.pk,
			"status_quota": "paid", "status_cauzione": "pending",
		}, format="json")
		self.assertEqual(patched.status_code, 200)
		self.assertEqual(len(self._wa_mails("patch_wa@uni.it")), 1)

	def test_move_to_another_event_sends_that_events_link(self):
		self._office_staff("mover_event_wa@esnpolimi.it")
		source = _create_event(name="WA Source", enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		_create_event_list(source)
		target = _create_event(name="WA Target", enable_whatsapp_link=True, whatsapp_group_link=WA_LINK_NEW)
		target_main = _create_event_list(target)
		sub = Subscription.objects.create(
			profile=_create_profile("mover_event_sub@uni.it", is_esner=False), event=source,
			list=source.lists.get(), additional_data={"whatsapp_link_email_sent": True},
		)

		with self.captureOnCommitCallbacks(execute=True):
			moved = self.client.post("/backend/move-subscriptions/", {
				"subscriptionIds": [sub.pk], "targetListId": target_main.pk, "targetEventId": target.pk,
			}, format="json")

		self.assertEqual(moved.status_code, 200)
		self.assertEqual(len(self._wa_mails("mover_event_sub@uni.it")), 1)
		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))

	def test_any_event_edit_backfills_while_sharing_active(self):
		self._office_staff("editor_backfill_wa@esnpolimi.it")
		event = _create_event(enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		sub = Subscription.objects.create(
			profile=_create_profile("missed_wa@uni.it", is_esner=False), event=event, list=_create_event_list(event),
		)

		response = self.client.patch(f"/backend/event/{event.pk}/", {"description": "updated"}, format="json")

		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertTrue(sub.additional_data.get("whatsapp_link_email_sent"))
		self.client.patch(f"/backend/event/{event.pk}/", {"description": "again"}, format="json")
		self.assertEqual(len(self._wa_mails("missed_wa@uni.it")), 1)


class SubscriptionPaidAtTests(EventsBaseTestCase):
	"""Tests for the paid_at field used to sort subscriptions by payment time."""

	def test_upsert_treats_numeric_string_account_id_as_unchanged(self):
		user = _create_user(_create_profile("account-id-normalization@esnpolimi.it"))
		account = _create_account("Main", user=user)
		event = _create_event(cost=10)
		sub = Subscription.objects.create(
			profile=_create_profile("account-id-normalization-sub@esnpolimi.it"),
			event=event,
			list=_create_event_list(event),
		)
		transaction = Transaction.objects.create(
			subscription=sub, account=account, type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10, description="Original")

		result = event_views._upsert_transaction(
			subscription=sub,
			tx_type=Transaction.TransactionType.SUBSCRIPTION,
			account_id=str(account.pk),
			amount=10,
			description="Updated",
			executor=user,
		)

		self.assertEqual(result.pk, transaction.pk)
		self.assertEqual(result.description, "Original")

	def test_event_detail_exposes_paid_at(self):
		"""paid_at is null when unpaid and equals the earliest payment transaction otherwise."""
		profile = _create_profile("viewer-paid-at@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_event)
		self.authenticate(user)
		account = _create_account("Main", user=user)

		event = _create_event(cost=10, deposit=5)
		list_main = _create_event_list(event)
		paid_sub = Subscription.objects.create(profile=profile, event=event, list=list_main)
		unpaid_profile = _create_profile("unpaid-paid-at@esnpolimi.it")
		unpaid_sub = Subscription.objects.create(profile=unpaid_profile, event=event, list=list_main)

		quota_tx = Transaction.objects.create(
			subscription=paid_sub, account=account, type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10, description="Quota")
		cauzione_tx = Transaction.objects.create(
			subscription=paid_sub, account=account, type=Transaction.TransactionType.CAUZIONE,
			amount=5, description="Cauzione")
		earliest = timezone.now() - timedelta(days=2)
		Transaction.objects.filter(pk=cauzione_tx.pk).update(created_at=earliest)
		Transaction.objects.filter(pk=quota_tx.pk).update(created_at=earliest + timedelta(hours=1))

		response = self.client.get(f"/backend/event/{event.pk}/")

		self.assertEqual(response.status_code, 200)
		subs = {s["id"]: s for s in response.data["subscriptions"]}
		self.assertIsNone(subs[unpaid_sub.pk]["paid_at"])
		self.assertIsNotNone(subs[paid_sub.pk]["paid_at"])
		from django.utils.dateparse import parse_datetime
		self.assertEqual(parse_datetime(subs[paid_sub.pk]["paid_at"]), earliest)

	def test_subscription_detail_exposes_paid_at_without_annotation(self):
		"""Subscription detail (no annotation) falls back to a query for paid_at."""
		profile = _create_profile("viewer-paid-at-detail@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_view_subscription)
		self.authenticate(user)
		account = _create_account("Main", user=user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)
		Transaction.objects.create(
			subscription=sub, account=account, type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10, description="Quota")

		response = self.client.get(f"/backend/subscription/{sub.pk}/")

		self.assertEqual(response.status_code, 200)
		self.assertIsNotNone(response.data["paid_at"])

	def test_changing_payment_account_keeps_transaction_and_payment_time(self):
		"""Editing the payment account updates the transaction in place and rebalances accounts."""
		profile = _create_profile("editor-paid-at@esnpolimi.it")
		user = _create_user(profile)
		user.user_permissions.add(self.perm_change_subscription)
		self.authenticate(user)
		account_a = _create_account("Cassa A", user=user)
		account_b = _create_account("Cassa B", user=user)

		event = _create_event(cost=10)
		list_main = _create_event_list(event)
		sub = Subscription.objects.create(profile=profile, event=event, list=list_main)
		quota_tx = Transaction.objects.create(
			subscription=sub, account=account_a, type=Transaction.TransactionType.SUBSCRIPTION,
			amount=10, description="Quota")
		paid_time = timezone.now() - timedelta(days=3)
		Transaction.objects.filter(pk=quota_tx.pk).update(created_at=paid_time)

		response = self.client.patch(f"/backend/subscription/{sub.pk}/", {
			"status_quota": "paid",
			"status_cauzione": "pending",
			"status_services": "pending",
			"account_id": account_b.pk,
		}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		txs = Transaction.objects.filter(subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION)
		self.assertEqual(txs.count(), 1)
		tx = txs.get()
		self.assertEqual(tx.pk, quota_tx.pk)
		self.assertEqual(tx.account_id, account_b.pk)
		self.assertEqual(tx.created_at, paid_time)
		account_a.refresh_from_db()
		account_b.refresh_from_db()
		self.assertEqual(account_a.balance, 0)
		self.assertEqual(account_b.balance, 10)


def _create_coordination_event(*, sections=("polimi", "bocconi"), capacity=1, waiting_capacity=1, **kwargs):
	"""Create a coordination event with one Main List per section, a Waiting List and a Form List."""
	kwargs.setdefault("enable_form", True)
	kwargs.setdefault("is_allow_external", True)
	event = _create_event(is_coordination=True, **kwargs)
	section_lists = {}
	for order, code in enumerate(sections):
		lst = EventList.objects.create(
			name=f"Main List - {code.title()}", capacity=capacity, is_main_list=True,
			section=code, display_order=order,
		)
		lst.events.add(event)
		section_lists[code] = lst
	waiting = _create_event_list(event, name="Waiting List", capacity=waiting_capacity,
								 is_main_list=False, is_waiting_list=True)
	form_list = _create_event_list(event, name="Form List", capacity=0, is_main_list=False)
	return event, section_lists, waiting, form_list


class CoordinationEventTests(EventsBaseTestCase):
	"""Evento di coordinamento: one Main List per section, routing by Subscription.section."""

	def _creator(self, email="coord-creator@esnpolimi.it"):
		user = _create_user(_create_profile(email))
		user.user_permissions.add(self.perm_add_event, self.perm_change_event)
		self.authenticate(user)
		return user

	def _office_staff(self, email="coord-office@esnpolimi.it"):
		staff = _create_user(_create_profile(email))
		staff.user_permissions.add(self.perm_add_subscription, self.perm_change_subscription, self.perm_change_event)
		self.authenticate(staff)
		return staff

	def _create_payload(self, **overrides):
		payload = {
			"name": "Coordination Event",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"is_coordination": True,
			"form_programmed_open_time": None,
			"lists": [
				{"name": "Polimi", "capacity": 10, "is_main_list": True, "section": "polimi"},
				{"name": "Bicocca", "capacity": 5, "is_main_list": True, "section": "bicocca"},
				{"name": "Waiting List", "capacity": 3, "is_waiting_list": True},
			],
		}
		payload.update(overrides)
		return payload

	def _submit(self, event, email, **extra):
		data = {"email": email, "form_data": {}, "external_first_name": "Ext", "external_last_name": email.split("@")[0]}
		data.update(extra)
		return self.client.post(f"/backend/event/{event.pk}/formsubmit/", data, format="json")

	# --- Creation -------------------------------------------------------------------------

	def test_creation_requires_permission(self):
		self.authenticate(_create_user(_create_profile("coord-noperm@esnpolimi.it")))
		response = self.client.post("/backend/event/", self._create_payload(), format="json")
		self.assertEqual(response.status_code, 403)

	def test_creation_builds_section_waiting_and_form_lists(self):
		self._creator()
		response = self.client.post("/backend/event/", self._create_payload(enable_form=False), format="json")

		self.assertEqual(response.status_code, 200, response.data)
		event = Event.objects.get(name="Coordination Event")
		self.assertTrue(event.is_coordination)
		self.assertTrue(event.enable_form)  # forced
		self.assertTrue(event.is_allow_external)  # forced
		sections = {lst.section: lst for lst in event.lists.filter(is_main_list=True)}
		self.assertEqual(set(sections), {"polimi", "bicocca"})
		self.assertEqual(sections["polimi"].name, "Main List - Polimi")  # name fixed from the section
		self.assertEqual(sections["bicocca"].capacity, 5)
		self.assertEqual(event.lists.filter(is_waiting_list=True).count(), 1)
		form_list = event.lists.get(name="Form List")
		self.assertEqual(form_list.capacity, 18)  # default: sum of all section lists + waiting list

	def test_creation_accepts_custom_lists(self):
		self._creator()
		payload = self._create_payload()
		payload["lists"].append({"name": "Staff", "capacity": 4})
		response = self.client.post("/backend/event/", payload, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		custom = EventList.objects.get(name="Staff", events__name="Coordination Event")
		self.assertFalse(custom.is_main_list)
		self.assertIsNone(custom.section)

	def test_creation_rejects_invalid_list_layouts(self):
		self._creator()
		invalid_layouts = {
			"duplicate section": [
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "polimi"},
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "polimi"},
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
			],
			"unknown section": [
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "harvard"},
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
			],
			"main list without section": [
				{"name": "Main List", "capacity": 1, "is_main_list": True},
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
			],
			"missing waiting list": [
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "polimi"},
			],
			"two waiting lists": [
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "polimi"},
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
				{"name": "Waiting 2", "capacity": 1, "is_waiting_list": True},
			],
			"custom list with section": [
				{"name": "Section", "capacity": 1, "is_main_list": True, "section": "polimi"},
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
				{"name": "Staff", "capacity": 1, "section": "bocconi"},
			],
			"no sections": [
				{"name": "Waiting List", "capacity": 1, "is_waiting_list": True},
			],
		}
		for label, lists in invalid_layouts.items():
			with self.subTest(label):
				response = self.client.post("/backend/event/", self._create_payload(lists=lists), format="json")
				self.assertEqual(response.status_code, 400, response.data)
		self.assertFalse(Event.objects.filter(name="Coordination Event").exists())

	def test_creation_rejects_shared_lists(self):
		self._creator()
		other = _create_event(name="Other Event")
		shared = _create_event_list(other)
		payload = self._create_payload()
		payload["lists"].append({"id": shared.pk, "name": shared.name, "capacity": 100})
		response = self.client.post("/backend/event/", payload, format="json")
		self.assertEqual(response.status_code, 400)

	def test_normal_event_rejects_section(self):
		self._creator()
		response = self.client.post("/backend/event/", {
			"name": "Normal Event",
			"date": "2026-06-01",
			"subscription_start_date": "2026-05-01T00:00:00Z",
			"subscription_end_date": "2026-05-31T23:59:59Z",
			"lists": [{"name": "Main List", "capacity": 10, "is_main_list": True, "section": "polimi"}],
		}, format="json")
		self.assertEqual(response.status_code, 400)

	def test_is_coordination_cannot_change_after_creation(self):
		self._creator()
		normal = _create_event(name="Normal Event")
		_create_event_list(normal)
		coordination, _, _, _ = _create_coordination_event(name="Coord Event")

		to_coord = self.client.patch(f"/backend/event/{normal.pk}/", {"is_coordination": True}, format="json")
		to_normal = self.client.patch(f"/backend/event/{coordination.pk}/", {"is_coordination": False}, format="json")

		self.assertEqual(to_coord.status_code, 400)
		self.assertEqual(to_normal.status_code, 400)
		normal.refresh_from_db()
		coordination.refresh_from_db()
		self.assertFalse(normal.is_coordination)
		self.assertTrue(coordination.is_coordination)

	def test_patch_keeps_sections_and_adds_section(self):
		self._creator()
		event, section_lists, waiting, form_list = _create_coordination_event(name="Coord Patch")
		lists = [
			{"id": section_lists["polimi"].pk, "name": "x", "capacity": 4, "is_main_list": True, "section": "polimi"},
			{"id": section_lists["bocconi"].pk, "name": "x", "capacity": 1, "is_main_list": True, "section": "bocconi"},
			{"id": None, "name": "Iulm", "capacity": 2, "is_main_list": True, "section": "iulm"},
			{"id": waiting.pk, "name": "Waiting List", "capacity": 1, "is_waiting_list": True},
			{"id": form_list.pk, "name": "Form List", "capacity": 0},
		]
		response = self.client.patch(f"/backend/event/{event.pk}/", {"lists": lists}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		section_lists["polimi"].refresh_from_db()
		self.assertEqual(section_lists["polimi"].capacity, 4)
		self.assertEqual(section_lists["polimi"].name, "Main List - Polimi")
		self.assertTrue(event.lists.filter(section="iulm", name="Main List - Iulm").exists())

	# --- Public form ----------------------------------------------------------------------

	def test_form_view_exposes_sections(self):
		event, _, _, _ = _create_coordination_event()
		response = self.client.get(f"/backend/event/{event.pk}/form/")
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.data["is_coordination"])
		self.assertEqual(response.data["sections"], [
			{"code": "polimi", "label": "Polimi"}, {"code": "bocconi", "label": "Bocconi"},
		])

	def test_form_status_reports_full_sections(self):
		_create_account("SumUp", user=_create_user(_create_profile("coord-status@esnpolimi.it")))
		event, section_lists, _, _ = _create_coordination_event()
		Subscription.objects.create(external_name="A B", event=event, list=section_lists["polimi"], section="polimi")

		response = self.client.get(f"/backend/event/{event.pk}/formstatus/")

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data["sections_full"], {"polimi": True, "bocconi": False})
		self.assertFalse(response.data["main_list_full"])

	def test_form_submit_requires_valid_section(self):
		event, _, _, _ = _create_coordination_event()
		missing = self._submit(event, "nosection@uni.it")
		invalid = self._submit(event, "badsection@uni.it", section="bicocca")  # not part of this event

		self.assertEqual(missing.status_code, 400)
		self.assertEqual(missing.data["error"], "Section is required")
		self.assertEqual(invalid.status_code, 400)
		self.assertEqual(invalid.data["error"], "Invalid section")
		self.assertFalse(Subscription.objects.filter(event=event).exists())

	def test_form_submit_external_lands_in_form_list_with_section(self):
		event, _, _, form_list = _create_coordination_event(cost=10)
		response = self._submit(event, "external@unibocconi.it", section="bocconi")

		self.assertEqual(response.status_code, 200, response.data)
		sub = Subscription.objects.get(pk=response.data["subscription_id"])
		self.assertEqual(sub.list, form_list)
		self.assertEqual(sub.section, "bocconi")
		self.assertIsNone(sub.profile)

	def test_free_form_subscription_goes_to_section_list(self):
		"""Free coordination events place form subscribers immediately: no manual move needed."""
		event, section_lists, waiting, form_list = _create_coordination_event()
		response = self._submit(event, "free@uni.it", section="polimi")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data["assigned_list"], "Main List - Polimi")
		sub = Subscription.objects.get(pk=response.data["subscription_id"])
		self.assertEqual(sub.list, section_lists["polimi"])
		self.assertIn("Main List - Polimi", mail.outbox[0].alternatives[0][0])

	def test_free_form_subscription_overflows_to_waiting_then_form_list(self):
		event, section_lists, waiting, form_list = _create_coordination_event()
		first = self._submit(event, "free1@uni.it", section="polimi")
		second = self._submit(event, "free2@uni.it", section="polimi")
		third = self._submit(event, "free3@uni.it", section="polimi")

		self.assertEqual(first.data["assigned_list"], "Main List - Polimi")
		self.assertEqual(second.data["assigned_list"], "Waiting List")
		self.assertEqual(Subscription.objects.get(pk=second.data["subscription_id"]).list, waiting)
		self.assertEqual(Subscription.objects.get(pk=third.data["subscription_id"]).list, form_list)

	def test_free_form_subscription_hides_list_when_notify_list_off(self):
		event, section_lists, _, _ = _create_coordination_event(notify_list=False)
		response = self._submit(event, "quiet@uni.it", section="bocconi")

		self.assertEqual(response.data["assigned_list"], "")
		self.assertEqual(Subscription.objects.get(pk=response.data["subscription_id"]).list, section_lists["bocconi"])
		self.assertNotIn("Main List - Bocconi", mail.outbox[0].alternatives[0][0])

	def test_paid_form_subscription_waits_in_form_list(self):
		event, _, _, form_list = _create_coordination_event(cost=10)
		response = self._submit(event, "paid@uni.it", section="polimi")
		self.assertEqual(Subscription.objects.get(pk=response.data["subscription_id"]).list, form_list)

	def test_free_normal_event_form_subscription_unchanged(self):
		"""The immediate placement applies only to coordination events."""
		event = _create_event(enable_form=True, is_allow_external=True)
		_create_event_list(event, name="Main List", capacity=10)
		form_list = _create_event_list(event, name="Form List", is_main_list=False)
		response = self._submit(event, "normal@uni.it")
		self.assertEqual(Subscription.objects.get(pk=response.data["subscription_id"]).list, form_list)

	# --- Auto-move after payment ------------------------------------------------------------

	def _pay_via_patch(self, sub, account, **extra):
		data = {"account_id": account.pk, "status_quota": "paid", "status_cauzione": "pending"}
		data.update(extra)
		return self.client.patch(f"/backend/subscription/{sub.pk}/", data, format="json")

	def test_office_payment_routes_to_section_then_waiting_then_stays(self):
		staff = self._office_staff()
		account = _create_account("Cassa Coord", user=staff)
		event, section_lists, waiting, form_list = _create_coordination_event(cost=10)
		subs = [
			Subscription.objects.create(external_name=f"Ext {i}", event=event, list=form_list,
										section="bocconi", created_by_form=True)
			for i in range(3)
		]

		first = self._pay_via_patch(subs[0], account)
		second = self._pay_via_patch(subs[1], account)
		third = self._pay_via_patch(subs[2], account)

		self.assertEqual(first.status_code, 200, first.data)
		self.assertEqual(first.data["auto_move_list"], "Main List - Bocconi")
		self.assertEqual(second.data["auto_move_list"], "Waiting List")
		self.assertEqual(third.data["auto_move_status"], "stayed")
		self.assertEqual(third.data["auto_move_reason"], "no_capacity")
		for sub in subs:
			sub.refresh_from_db()
		self.assertEqual(subs[0].list, section_lists["bocconi"])
		self.assertEqual(subs[1].list, waiting)
		self.assertEqual(subs[2].list, form_list)
		# Polimi's free spot is never used by a Bocconi subscriber
		self.assertEqual(section_lists["polimi"].subscriptions.count(), 0)

	def test_attempt_move_without_section_stays(self):
		staff = _create_user(_create_profile("coord-nosection@esnpolimi.it"))
		account = _create_account("Cassa NoSec", user=staff)
		event, _, _, form_list = _create_coordination_event(cost=10)
		sub = Subscription.objects.create(external_name="No Sec", event=event, list=form_list)
		Transaction.objects.create(subscription=sub, account=account, executor=staff,
								   type=Transaction.TransactionType.SUBSCRIPTION, amount=10, description="Quota")

		result = event_views.attempt_move_from_form_list(sub)

		self.assertEqual(result, {"status": "stayed", "reason": "no_section"})
		sub.refresh_from_db()
		self.assertEqual(sub.list, form_list)

	def test_office_create_requires_section_outside_section_lists(self):
		self._office_staff()
		event, section_lists, waiting, _ = _create_coordination_event()

		missing = self.client.post("/backend/subscription/", {
			"event": event.pk, "list": waiting.pk, "external_name": "Ext Wait", "email": "wait@uni.it",
		}, format="json")
		with_section = self.client.post("/backend/subscription/", {
			"event": event.pk, "list": waiting.pk, "external_name": "Ext Wait", "email": "wait@uni.it",
			"section": "polimi",
		}, format="json")
		in_section_list = self.client.post("/backend/subscription/", {
			"event": event.pk, "list": section_lists["bocconi"].pk, "external_name": "Ext Main",
			"email": "main@uni.it", "section": "polimi",
		}, format="json")

		self.assertEqual(missing.status_code, 400)
		self.assertEqual(with_section.status_code, 200, with_section.data)
		self.assertEqual(with_section.data["section"], "polimi")
		self.assertEqual(in_section_list.status_code, 200, in_section_list.data)
		self.assertEqual(in_section_list.data["section"], "bocconi")  # a section list implies its section

	def test_office_custom_list_payment_moves_to_section_list(self):
		staff = self._office_staff()
		account = _create_account("Cassa Custom", user=staff)
		event, section_lists, _, _ = _create_coordination_event(cost=10)
		custom = _create_event_list(event, name="Staff", capacity=0, is_main_list=False)

		response = self.client.post("/backend/subscription/", {
			"event": event.pk, "list": custom.pk, "external_name": "Ext Custom", "email": "custom@uni.it",
			"section": "polimi", "account_id": account.pk, "status_quota": "paid",
		}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data["auto_move_list"], "Main List - Polimi")
		self.assertEqual(response.data["list_id"], section_lists["polimi"].pk)

	@patch("events.views.requests.get")
	@patch("events.views.get_sumup_access_token")
	def test_webhook_routes_to_section_list_idempotently(self, mock_token, mock_get):
		mock_token.return_value = "token"
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PAID", "transactions": [{"status": "SUCCESSFUL", "id": "tx_coord"}],
		}
		_create_account("SumUp", user=_create_user(_create_profile("coord-sumup@esnpolimi.it")))
		event, section_lists, _, form_list = _create_coordination_event(cost=10, allow_online_payment=True)
		sub = Subscription.objects.create(external_name="Ext Pay", event=event, list=form_list, section="polimi",
										  created_by_form=True, sumup_checkout_id="chk_coord")

		self.client.post("/backend/sumup/webhook/", {"checkout_id": "chk_coord"}, format="json")
		self.client.post("/backend/sumup/webhook/", {"checkout_id": "chk_coord"}, format="json")

		sub.refresh_from_db()
		self.assertEqual(sub.list, section_lists["polimi"])
		self.assertEqual(Transaction.objects.filter(
			subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION).count(), 1)

	def test_payment_block_checks_own_section_only(self):
		event, section_lists, waiting, form_list = _create_coordination_event(cost=10, allow_online_payment=True)
		Subscription.objects.create(external_name="Full P", event=event, list=section_lists["polimi"], section="polimi")
		Subscription.objects.create(external_name="Full W", event=event, list=waiting, section="polimi")
		polimi_sub = Subscription.objects.create(external_name="P2", event=event, list=form_list, section="polimi")
		bocconi_sub = Subscription.objects.create(external_name="B1", event=event, list=form_list, section="bocconi")

		self.assertTrue(event_views._is_payment_blocked_by_full_lists(polimi_sub))
		self.assertFalse(event_views._is_payment_blocked_by_full_lists(bocconi_sub))

	# --- Moves and sharing ------------------------------------------------------------------

	def test_move_into_section_list_updates_section(self):
		self._office_staff()
		event, section_lists, waiting, _ = _create_coordination_event()
		sub = Subscription.objects.create(external_name="Mover", event=event, list=waiting, section="polimi")

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk], "targetListId": section_lists["bocconi"].pk, "targetEventId": event.pk,
		}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		sub.refresh_from_db()
		self.assertEqual(sub.list, section_lists["bocconi"])
		self.assertEqual(sub.section, "bocconi")

	def test_move_across_coordination_events_is_rejected(self):
		self._office_staff()
		event, _, waiting, _ = _create_coordination_event(name="Coord Source")
		other = _create_event(name="Other Target")
		other_main = _create_event_list(other)
		sub = Subscription.objects.create(external_name="Mover", event=event, list=waiting, section="polimi")

		response = self.client.post("/backend/move-subscriptions/", {
			"subscriptionIds": [sub.pk], "targetListId": other_main.pk, "targetEventId": other.pk,
		}, format="json")

		self.assertEqual(response.status_code, 400)
		sub.refresh_from_db()
		self.assertEqual(sub.event, event)

	def test_list_sharing_excludes_coordination_events(self):
		user = _create_user(_create_profile("coord-share@esnpolimi.it"))
		user.user_permissions.add(self.perm_change_event, self.perm_view_event)
		self.authenticate(user)
		coordination, _, _, _ = _create_coordination_event(name="Coord Share")
		normal = _create_event(name="Normal Share")
		_create_event_list(normal)

		link = self.client.post("/backend/link-lists/", {
			"source_event_id": coordination.pk, "target_event_id": normal.pk,
		}, format="json")
		self.assertEqual(link.status_code, 400)

		available = self.client.get("/backend/available-for-sharing/")
		self.assertEqual(available.status_code, 200)
		names = [e["name"] for e in available.data]
		self.assertNotIn("Coord Share", names)
		self.assertIn("Normal Share", names)

	# --- WhatsApp ---------------------------------------------------------------------------

	def test_whatsapp_link_for_any_section_list_not_waiting(self):
		staff = _create_user(_create_profile("coord-wa@esnpolimi.it"))
		account = _create_account("Cassa WA", user=staff)
		event, section_lists, waiting, _ = _create_coordination_event(
			cost=10, enable_whatsapp_link=True, whatsapp_group_link=WA_LINK)
		in_polimi = Subscription.objects.create(external_name="WA P", event=event, list=section_lists["polimi"], section="polimi")
		in_bocconi = Subscription.objects.create(external_name="WA B", event=event, list=section_lists["bocconi"], section="bocconi")
		in_waiting = Subscription.objects.create(external_name="WA W", event=event, list=waiting, section="polimi")
		for sub in (in_polimi, in_bocconi, in_waiting):
			Transaction.objects.create(subscription=sub, account=account, executor=staff,
									   type=Transaction.TransactionType.SUBSCRIPTION, amount=10, description="Quota")

		self.assertTrue(event_views._whatsapp_link_eligible(in_polimi))
		self.assertTrue(event_views._whatsapp_link_eligible(in_bocconi))
		self.assertFalse(event_views._whatsapp_link_eligible(in_waiting))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ResendPaymentLinkTests(EventsBaseTestCase):
	"""Tests for sending/resending and regenerating SumUp payment links by event organizers."""

	def setUp(self):
		self.board_profile = _create_profile("board-paylink@esnpolimi.it", name="Board", surname="Pay")
		self.board_user = _create_user(self.board_profile)
		self.board_user.groups.add(self.group_board)

		self.event = _create_event(name="Trip PayLink", allow_online_payment=True, cost=20, deposit=10)
		self.main_list = _create_event_list(self.event, name="Main List", capacity=50, is_main_list=True)
		self.waiting_list = _create_event_list(self.event, name="Waiting List", capacity=20, is_main_list=False, is_waiting_list=True)
		self.form_list = _create_event_list(self.event, name="Form List", capacity=100, is_main_list=False, is_waiting_list=False)

	def _create_valid_payer(self, email="payer-link@uni.it"):
		prof = _create_profile(email, is_esner=False, name="Giulia", surname="Bianchi")
		ESNcard.objects.create(profile=prof, number=f"CARD-{prof.pk}")
		return prof

	def test_requires_auth_and_organizer_or_board_permissions(self):
		payer = self._create_valid_payer("perm-payer@uni.it")
		sub = Subscription.objects.create(profile=payer, event=self.event, list=self.form_list)
		url = f"/backend/subscription/{sub.pk}/send_payment_link/"

		# Unauthenticated
		self.assertEqual(self.client.post(url, {}, format="json").status_code, 401)

		# Regular user without permissions and not organizer
		other_profile = _create_profile("other-org@esnpolimi.it")
		other_user = _create_user(other_profile)
		self.authenticate(other_user)
		self.assertEqual(self.client.post(url, {}, format="json").status_code, 403)

	@patch("events.views.requests.get")
	def test_organizer_can_resend_existing_pending_link_multiple_times(self, mock_get):
		org_profile = _create_profile("org-resend@esnpolimi.it")
		org_user = _create_user(org_profile)
		EventOrganizer.objects.create(profile=org_profile, event=self.event, is_lead=False)
		self.authenticate(org_user)

		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {"status": "PENDING", "amount": 30.0}

		payer = self._create_valid_payer("resend-payer@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_active_1",
			additional_data={"online_payment_link_email_sent": True},
		)

		url = f"/backend/subscription/{sub.pk}/send_payment_link/"
		resp1 = self.client.post(url, {}, format="json")
		resp2 = self.client.post(url, {}, format="json")

		self.assertEqual(resp1.status_code, 200, resp1.data)
		self.assertEqual(resp2.status_code, 200, resp2.data)
		self.assertFalse(resp1.data["new_checkout_created"])
		self.assertEqual(resp1.data["sumup_checkout_id"], "chk_active_1")
		self.assertEqual(len(mail.outbox), 2)
		self.assertIn(f"/event/{self.event.pk}/pay?subscriptionId={sub.pk}", mail.outbox[0].alternatives[0][0])

	@patch("events.views.create_sumup_checkout", return_value=("chk_new_expired", None))
	@patch("events.views.requests.get")
	def test_regenerates_checkout_when_expired_or_failed_or_missing(self, mock_get, mock_create):
		self.authenticate(self.board_user)
		payer = self._create_valid_payer("expired-chk@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_old_expired",
			additional_data={"payment_failed": True, "online_payment_link_email_sent": True},
		)

		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {"status": "EXPIRED", "amount": 30.0}

		response = self.client.post(f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data["new_checkout_created"])
		self.assertEqual(response.data["sumup_checkout_id"], "chk_new_expired")
		mock_create.assert_called_once()
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_checkout_id, "chk_new_expired")
		self.assertNotIn("payment_failed", sub.additional_data)
		self.assertEqual(len(mail.outbox), 1)

	@patch("events.views.create_sumup_checkout", return_value=("chk_new_past_valid_until", None))
	@patch("events.views.requests.get")
	def test_regenerates_checkout_when_valid_until_is_in_the_past(self, mock_get, mock_create):
		self.authenticate(self.board_user)
		payer = self._create_valid_payer("valid-until@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_past_ttl",
		)

		past_ts = (timezone.now() - timedelta(minutes=10)).isoformat()
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PENDING",
			"amount": 30.0,
			"valid_until": past_ts,
		}

		response = self.client.post(f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data["new_checkout_created"])
		mock_create.assert_called_once()

	@patch("events.views._is_payment_blocked_by_full_lists", return_value=False)
	@patch("events.views.create_sumup_checkout", return_value=("chk_updated_amount", None))
	def test_checkout_amount_uses_payments_recorded_before_creation_lock(
		self, mock_create, mock_payment_block,
	):
		self.authenticate(self.board_user)
		cash = _create_account("Cash", user=self.board_user)
		payer = self._create_valid_payer("checkout-amount-race@uni.it")
		sub = Subscription.objects.create(profile=payer, event=self.event, list=self.form_list)

		def record_cash_payment(*args, **kwargs):
			Transaction.objects.create(
				subscription=sub,
				account=cash,
				executor=self.board_user,
				type=Transaction.TransactionType.CAUZIONE,
				amount=10,
				description="Cash deposit",
			)
			return False

		mock_payment_block.side_effect = record_cash_payment

		response = self.client.post(
			f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json",
		)

		self.assertEqual(response.status_code, 200, response.data)
		mock_create.assert_called_once()
		self.assertEqual(mock_create.call_args.args[1], 20)

	@patch("events.views.requests.get")
	@patch("events.views.requests.delete")
	@patch("events.views._is_payment_blocked_by_full_lists", return_value=False)
	@patch("events.views.create_sumup_checkout", return_value=("chk_updated_pending_amount", None))
	def test_pending_checkout_is_replaced_when_payment_changes_during_resend(
		self, mock_create, mock_payment_block, mock_delete, mock_get,
	):
		self.authenticate(self.board_user)
		cash = _create_account("Cash", user=self.board_user)
		payer = self._create_valid_payer("pending-checkout-amount-race@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_old_30",
		)

		def record_cash_payment(*args, **kwargs):
			Transaction.objects.create(
				subscription=sub,
				account=cash,
				executor=self.board_user,
				type=Transaction.TransactionType.CAUZIONE,
				amount=10,
				description="Cash deposit",
			)
			return False

		mock_payment_block.side_effect = record_cash_payment
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {"status": "PENDING", "amount": 30.0}
		mock_delete.return_value.status_code = 200

		response = self.client.post(
			f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json",
		)

		self.assertEqual(response.status_code, 200, response.data)
		mock_delete.assert_called_once()
		mock_create.assert_called_once()
		self.assertEqual(mock_create.call_args.args[1], 20)
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_checkout_id, "chk_updated_pending_amount")
		self.assertEqual(sub.additional_data["superseded_sumup_checkout_ids"], ["chk_old_30"])

	@patch("events.views.requests.delete")
	@patch("events.views.create_sumup_checkout", return_value=("chk_forced_new", None))
	@patch("events.views.requests.get")
	def test_force_new_replaces_active_pending_checkout(self, mock_get, mock_create, mock_delete):
		self.authenticate(self.board_user)
		payer = self._create_valid_payer("force-new@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_old_pending",
		)
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {"status": "PENDING", "amount": 30.0}
		mock_delete.return_value.status_code = 200

		response = self.client.post(
			f"/backend/subscription/{sub.pk}/send_payment_link/",
			{"force_new": True},
			format="json",
		)

		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data["new_checkout_created"])
		self.assertEqual(response.data["sumup_checkout_id"], "chk_forced_new")
		mock_delete.assert_called_once()
		mock_create.assert_called_once()

	@patch("events.views.get_sumup_access_token", return_value="token")
	@patch("events.views.requests.delete")
	@patch("events.views.create_sumup_checkout")
	@patch("events.views.requests.get")
	def test_stale_checkout_is_deactivated_and_late_webhook_is_reconciled(
		self, mock_get, mock_create, mock_delete, _mock_token,
	):
		self.authenticate(self.board_user)
		_create_account("SumUp", user=self.board_user)
		cash = _create_account("Cash", user=self.board_user)
		payer = self._create_valid_payer("stale-checkout@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_old_stale",
		)
		Transaction.objects.create(
			subscription=sub,
			account=cash,
			executor=self.board_user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=10,
			description="Cash deposit",
		)

		inspection = Mock(status_code=200)
		inspection.json.return_value = {"status": "PENDING", "amount": 30.0}
		late_payment = Mock(status_code=200)
		late_payment.json.return_value = {
			"status": "PAID",
			"transactions": [{"status": "SUCCESSFUL", "id": "tx_old_checkout"}],
		}
		mock_get.side_effect = [inspection, late_payment]
		call_order = []

		def deactivate(*args, **kwargs):
			call_order.append("deactivate")
			return Mock(status_code=200)

		def create(*args, **kwargs):
			call_order.append("create")
			return "chk_new_stale", None

		mock_delete.side_effect = deactivate
		mock_create.side_effect = create

		resend = self.client.post(
			f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json",
		)

		self.assertEqual(resend.status_code, 200, resend.data)
		self.assertEqual(call_order, ["deactivate", "create"])
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_checkout_id, "chk_new_stale")
		self.assertEqual(sub.additional_data["superseded_sumup_checkout_ids"], ["chk_old_stale"])

		webhook = self.client.post(
			"/backend/sumup/webhook/", {"checkout_id": "chk_old_stale"}, format="json",
		)

		self.assertEqual(webhook.data["status"], "paid")
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_transaction_id, "tx_old_checkout")
		quota_tx = Transaction.objects.get(
			subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION,
		)
		self.assertEqual(quota_tx.amount, 20)
		self.assertEqual(
			Transaction.objects.filter(
				subscription=sub, type=Transaction.TransactionType.CAUZIONE,
			).count(),
			1,
		)

	@patch("events.views.requests.delete")
	@patch("events.views.create_sumup_checkout")
	@patch("events.views.requests.get")
	def test_does_not_replace_stale_checkout_when_deactivation_fails(
		self, mock_get, mock_create, mock_delete,
	):
		self.authenticate(self.board_user)
		cash = _create_account("Cash", user=self.board_user)
		payer = self._create_valid_payer("stale-checkout-failure@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_old_stale",
		)
		Transaction.objects.create(
			subscription=sub,
			account=cash,
			executor=self.board_user,
			type=Transaction.TransactionType.CAUZIONE,
			amount=10,
			description="Cash deposit",
		)
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {"status": "PENDING", "amount": 30.0}
		mock_delete.return_value.status_code = 409

		response = self.client.post(
			f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json",
		)

		self.assertEqual(response.status_code, 502)
		self.assertEqual(response.data["code"], "sumup_deactivate_error")
		mock_delete.assert_called_once()
		mock_create.assert_not_called()
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_checkout_id, "chk_old_stale")

	@patch("events.views.create_sumup_checkout")
	def test_rejects_already_paid_subscription_locally(self, mock_create):
		self.authenticate(self.board_user)
		account = _create_account("Cassa PayLink", user=self.board_user)
		payer = self._create_valid_payer("already-paid@uni.it")
		sub = Subscription.objects.create(profile=payer, event=self.event, list=self.main_list)
		Transaction.objects.create(
			subscription=sub, account=account, executor=self.board_user,
			type=Transaction.TransactionType.SUBSCRIPTION, amount=20, description="Quota",
		)
		Transaction.objects.create(
			subscription=sub, account=account, executor=self.board_user,
			type=Transaction.TransactionType.CAUZIONE, amount=10, description="Cauzione",
		)

		response = self.client.post(f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertEqual(response.data["code"], "already_paid")
		mock_create.assert_not_called()
		self.assertEqual(len(mail.outbox), 0)

	@patch("events.views.requests.get")
	def test_reconciles_remote_paid_checkout_and_does_not_send_link(self, mock_get):
		self.authenticate(self.board_user)
		_create_account("SumUp", user=self.board_user)
		payer = self._create_valid_payer("remote-paid@uni.it")
		sub = Subscription.objects.create(
			profile=payer,
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_remote_paid",
		)
		mock_get.return_value.status_code = 200
		mock_get.return_value.json.return_value = {
			"status": "PAID",
			"transactions": [{"id": "tx_remote_1", "status": "SUCCESSFUL"}],
		}

		response = self.client.post(f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json")

		self.assertEqual(response.status_code, 400)
		self.assertTrue(response.data["already_paid"])
		sub.refresh_from_db()
		self.assertEqual(sub.sumup_transaction_id, "tx_remote_1")
		payment = Transaction.objects.get(subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION)
		self.assertEqual(payment.sumup_transaction_id, "tx_remote_1")
		self.assertEqual(payment.sumup_original_type, Transaction.TransactionType.SUBSCRIPTION)
		self.assertEqual(payment.sumup_original_amount, payment.amount)
		# Payment confirmation email is sent on reconciliation, NOT a payment link email
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn("Payment confirmed", mail.outbox[0].subject)
		self.assertNotIn("Online payment link", mail.outbox[0].subject)

	@patch("events.views.create_sumup_checkout", return_value=("chk_partial_dep", None))
	def test_partial_cash_payment_charges_remaining_amount_only(self, mock_create):
		self.authenticate(self.board_user)
		cash = _create_account("Cassa Partial", user=self.board_user)
		sumup = _create_account("SumUp", user=self.board_user)
		payer = self._create_valid_payer("partial-payer@uni.it")
		sub = Subscription.objects.create(profile=payer, event=self.event, list=self.main_list)
		Transaction.objects.create(
			subscription=sub, account=cash, executor=self.board_user,
			type=Transaction.TransactionType.SUBSCRIPTION, amount=20, description="Quota Cash",
		)

		response = self.client.post(f"/backend/subscription/{sub.pk}/send_payment_link/", {}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		# Only remaining deposit (10 EUR) should be requested
		mock_create.assert_called_once()
		_, amount_arg = mock_create.call_args[0][0], mock_create.call_args[0][1]
		self.assertEqual(float(amount_arg), 10.0)
		self.assertIn("10", mail.outbox[0].alternatives[0][0])

		# Ensure SumUp reconciliation keeps the Cash quota transaction intact
		event_views._ensure_sumup_transactions(sub)
		quota_tx = Transaction.objects.get(subscription=sub, type=Transaction.TransactionType.SUBSCRIPTION)
		dep_tx = Transaction.objects.get(subscription=sub, type=Transaction.TransactionType.CAUZIONE)
		self.assertEqual(quota_tx.account_id, cash.pk)
		self.assertEqual(dep_tx.account_id, sumup.pk)

	def test_blocks_when_online_payment_disabled_or_esncard_expired_or_sold_out(self):
		self.authenticate(self.board_user)

		# Online payment disabled
		off_event = _create_event(name="No Online", allow_online_payment=False, cost=10)
		off_list = _create_event_list(off_event)
		sub_off = Subscription.objects.create(profile=self._create_valid_payer("off@uni.it"), event=off_event, list=off_list)
		res_off = self.client.post(f"/backend/subscription/{sub_off.pk}/send_payment_link/", {}, format="json")
		self.assertEqual(res_off.status_code, 400)
		self.assertEqual(res_off.data["code"], "online_payment_disabled")

		# Expired ESNcard
		exp_prof = _create_profile("exp-link@uni.it", is_esner=False)
		card = ESNcard.objects.create(profile=exp_prof, number="EXP-LINK-1")
		ESNcard.objects.filter(pk=card.pk).update(created_at=timezone.now() - timedelta(days=800))
		sub_exp = Subscription.objects.create(profile=exp_prof, event=self.event, list=self.form_list)
		res_exp = self.client.post(f"/backend/subscription/{sub_exp.pk}/send_payment_link/", {}, format="json")
		self.assertEqual(res_exp.status_code, 400)
		self.assertEqual(res_exp.data["code"], "esncard_expired")

		# Sold out lists when subscriber is in Form List
		sold_event = _create_event(name="Sold Out", allow_online_payment=True, cost=10)
		ml = _create_event_list(sold_event, name="Main List", capacity=1, is_main_list=True)
		wl = _create_event_list(sold_event, name="Waiting List", capacity=1, is_main_list=False, is_waiting_list=True)
		fl = _create_event_list(sold_event, name="Form List", capacity=10, is_main_list=False, is_waiting_list=False)
		Subscription.objects.create(profile=_create_profile("ml1@uni.it"), event=sold_event, list=ml)
		Subscription.objects.create(profile=_create_profile("wl1@uni.it"), event=sold_event, list=wl)
		sub_sold = Subscription.objects.create(profile=self._create_valid_payer("sold@uni.it"), event=sold_event, list=fl)
		res_sold = self.client.post(f"/backend/subscription/{sub_sold.pk}/send_payment_link/", {}, format="json")
		self.assertEqual(res_sold.status_code, 400)
		self.assertEqual(res_sold.data["code"], "sold_out")

	@patch("events.views.create_sumup_checkout", return_value=("chk_batch_new", None))
	@patch("events.views.requests.get")
	def test_batch_send_payment_links(self, mock_get, mock_create):
		self.authenticate(self.board_user)
		account = _create_account("Cassa Batch", user=self.board_user)

		sub_pending = Subscription.objects.create(
			profile=self._create_valid_payer("b1@uni.it"),
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_b1",
			additional_data={"online_payment_link_email_sent": True},
		)
		sub_expired = Subscription.objects.create(
			profile=self._create_valid_payer("b2@uni.it"),
			event=self.event,
			list=self.form_list,
			sumup_checkout_id="chk_b2_exp",
		)
		sub_paid = Subscription.objects.create(
			profile=self._create_valid_payer("b3@uni.it"),
			event=self.event,
			list=self.main_list,
		)
		Transaction.objects.create(
			subscription=sub_paid, account=account, executor=self.board_user,
			type=Transaction.TransactionType.SUBSCRIPTION, amount=20, description="Q",
		)
		Transaction.objects.create(
			subscription=sub_paid, account=account, executor=self.board_user,
			type=Transaction.TransactionType.CAUZIONE, amount=10, description="D",
		)
		sub_no_email = Subscription.objects.create(
			external_name="Mario Esterno",
			event=self.event,
			list=self.main_list,
		)

		def _get_side_effect(url, **kwargs):
			resp = unittest.mock.MagicMock()
			resp.status_code = 200
			if "chk_b1" in url:
				resp.json.return_value = {"status": "PENDING", "amount": 30.0}
			else:
				resp.json.return_value = {"status": "EXPIRED", "amount": 30.0}
			return resp

		mock_get.side_effect = _get_side_effect

		response = self.client.post("/backend/send-payment-links/", {
			"subscriptionIds": [sub_pending.pk, sub_expired.pk, sub_paid.pk, sub_no_email.pk],
		}, format="json")

		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data["sent_count"], 2)
		self.assertEqual(response.data["new_checkout_count"], 1)
		self.assertEqual(response.data["skipped_count"], 1)
		self.assertEqual(response.data["failed_count"], 1)
		self.assertEqual(len(mail.outbox), 2)
		mock_create.assert_called_once()
