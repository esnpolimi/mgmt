import concurrent.futures
import logging
import threading
import time
import uuid
from datetime import timedelta, datetime
from decimal import Decimal
from io import BytesIO

import requests
import sentry_sdk
from babel.dates import format_date
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError, PermissionDenied, ObjectDoesNotExist
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import close_old_connections, transaction
from django.db.models import Q, Count
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.dateparse import parse_datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, PageBreak
from rest_framework.decorators import api_view, permission_classes

from backend.project_identity import build_pdf_metadata

PERM_VIEW_EVENT = 'events.view_event'
PERM_CHANGE_EVENT = 'events.change_event'
PERM_CHANGE_SUBSCRIPTION = 'events.change_subscription'
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
import os
from googleapiclient.http import MediaIoBaseUpload
from utils.google_drive import get_drive_service, find_or_create_folder
import json
from xml.sax.saxutils import escape as xml_escape

from events.models import Event, Subscription, EventOrganizer, Section
from events.models import EventList, validate_field_data
from events.serializers import (
    event_sections,
    EventsListSerializer, EventCreationSerializer,
    SubscriptionCreateSerializer, SubscriptionUpdateSerializer,
    EventWithSubscriptionsSerializer, SubscriptionSerializer, PrintableLiberatoriaSerializer,
    LiberatoriaProfileSerializer
)
from profiles.models import Profile
from utils.permissions import profile_email_verified
from treasury.models import Transaction, Account, SumUpRefund

logger = logging.getLogger(__name__)

LISTA_UNICA_FULL_FORM_MESSAGE = "The event is full. No further subscriptions are possible."
LISTA_UNICA_FULL_ERROR = "Lista Unica piena: non è possibile aggiungere nuove iscrizioni alle liste principali"

PAYMENT_SOLD_OUT_MESSAGE = (
    "All spots are currently sold out unfortunately, so we cannot accept your subscription at the moment. "
    "Thank you for filling out the form. Please wait for any notifications from the ESN team."
)
PAYMENT_ESNCARD_REQUIRED_MESSAGE = (
    "A valid ESNcard is required for online payment. Please renew your ESNcard before paying."
)

WHATSAPP_TOKEN_SALT = 'events.subscription.whatsapp'

# --- Allowed file types for 'link' form fields (mirrors treasury) ---
FORM_UPLOAD_ALLOWED_MIMETYPES = [
    'application/pdf',
    'image/jpeg',
    'image/png',
    'image/bmp',
    'image/webp',
    'image/tiff',
    'image/heic',
    'image/heif'
]
FORM_UPLOAD_ALLOWED_EXTENSIONS = [
    '.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tiff', '.tif', '.heic', '.heif'
]


def _validate_form_upload(file_obj):
    ext = os.path.splitext(file_obj.name)[1].lower()
    if hasattr(file_obj, 'content_type') and file_obj.content_type not in FORM_UPLOAD_ALLOWED_MIMETYPES:
        raise ValidationError("File must be an image or a PDF.")
    if ext not in FORM_UPLOAD_ALLOWED_EXTENSIONS:
        raise ValidationError("File must be an image or a PDF.")
    return True


def _get_or_create_event_folder(service, parent_folder_id, event_name, event_id, event_date=None):
    current_year = datetime.now().year
    year_folder_id = find_or_create_folder(service, str(current_year), parent_folder_id)
    viaggi_folder_id = find_or_create_folder(service, "Viaggi", year_folder_id)
    safe_event_name = "".join(c for c in event_name if c.isalnum() or c in (' ', '-', '_'))[:100]
    if event_date:
        folder_name = f"{safe_event_name} ({event_date.strftime('%Y-%m-%d')})"
    else:
        folder_name = f"{safe_event_name} (ID_{event_id})"
    return find_or_create_folder(service, folder_name, viaggi_folder_id)


def _upload_form_file_to_drive(file_obj, event_id, _field_name, event_name=None, event_date=None):
    """
    Uploads file for form 'l' field to Drive and returns public link.
    Creates a dedicated folder for the event if event_name is provided.
    """
    GOOGLE_DRIVE_FOLDER_ID = settings.GOOGLE_DRIVE_FOLDER_ID
    service = get_drive_service()
    
    # Get or create event-specific folder
    if event_name:
        target_folder_id = _get_or_create_event_folder(service, GOOGLE_DRIVE_FOLDER_ID, event_name, event_id, event_date)
    else:
        target_folder_id = GOOGLE_DRIVE_FOLDER_ID
    
    file_obj.seek(0)
    mimetype = getattr(file_obj, 'content_type', 'application/octet-stream')
    # Use original filename
    filename = file_obj.name
    media = MediaIoBaseUpload(file_obj, mimetype=mimetype)
    metadata = {'name': filename, 'parents': [target_folder_id]}
    created = service.files().create(
        body=metadata,
        media_body=media,
        fields='id',
        supportsAllDrives=True
    ).execute()
    service.permissions().create(
        fileId=created['id'],
        body={'role': 'reader', 'type': 'anyone'},
        supportsAllDrives=True
    ).execute()
    return f"https://drive.google.com/file/d/{created['id']}/view?usp=sharing"


# Merge phone/whatsapp prefixes into numbers in any dict/list payload
def _combine_prefix_numbers(obj):
    def _merge_in_place(d, num_key, pref_key, also_keys=None):
        if not isinstance(d, dict):
            return
        n = (d.get(num_key) or "").strip()
        p = (d.get(pref_key) or "").strip()
        if n and p and not n.startswith(p):
            d[num_key] = f"{p} {n}"
        # Optional aliases like 'phone'/'whatsapp'
        for k in (also_keys or []):
            v = (d.get(k) or "").strip()
            if v and p and not v.startswith(p):
                d[k] = f"{p} {v}"

    if isinstance(obj, dict):
        _merge_in_place(obj, 'phone_number', 'phone_prefix', also_keys=['phone'])
        _merge_in_place(obj, 'whatsapp_number', 'whatsapp_prefix', also_keys=['whatsapp'])
        # Recurse
        for v in obj.values():
            _combine_prefix_numbers(v)
    elif isinstance(obj, list):
        for it in obj:
            _combine_prefix_numbers(it)


def _normalize_event_services(event):
    services = event.services or []
    normalized = []
    for s in services:
        if not isinstance(s, dict):
            continue
        sid = (s.get('id') or s.get('service_id') or '').strip()
        name = (s.get('name') or '').strip()
        if not name:
            continue
        try:
            price = Decimal(str(s.get('price') or 0))
        except Exception:
            price = Decimal('0')
        normalized.append({
            'id': sid,
            'name': name,
            'description': s.get('description', ''),
            'price': price
        })
    return normalized


def _build_selected_services(event, selected_services_raw):
    if not selected_services_raw:
        return [], []
    if not isinstance(selected_services_raw, list):
        return [], ["selected_services must be a list"]
    available = _normalize_event_services(event)
    by_id = {s['id']: s for s in available if s.get('id')}
    by_name = {s['name']: s for s in available if s.get('name')}
    errors = []
    normalized = []
    for idx, item in enumerate(selected_services_raw):
        if not isinstance(item, dict):
            errors.append(f"Invalid selected service at index {idx}")
            continue
        service_id = (item.get('service_id') or item.get('id') or '').strip()
        name = (item.get('name') or '').strip()
        try:
            quantity = int(item.get('quantity') or 1)
        except (TypeError, ValueError):
            quantity = 0
        if quantity <= 0:
            errors.append(f"Invalid quantity for service at index {idx}")
            continue
        svc = by_id.get(service_id) if service_id else None
        if not svc and name:
            svc = by_name.get(name)
        if not svc:
            errors.append(f"Unknown service selection at index {idx}")
            continue
        normalized.append({
            'service_id': svc.get('id') or service_id or svc.get('name'),
            'name': svc.get('name'),
            'price_at_purchase': str(svc.get('price') or 0),
            'quantity': quantity
        })
    return normalized, errors


def _parse_selected_services(raw_value):
    if raw_value is None:
        return []
    if isinstance(raw_value, list):
        return raw_value
    if isinstance(raw_value, str):
        try:
            parsed = json.loads(raw_value)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _services_total(selected_services):
    total = Decimal('0')
    for s in (selected_services or []):
        try:
            price = Decimal(str(s.get('price_at_purchase') or s.get('price') or 0))
        except Exception:
            price = Decimal('0')
        try:
            qty = int(s.get('quantity') or 1)
        except Exception:
            qty = 1
        if qty > 0:
            total += (price * qty)
    return total


def _list_has_space(target_list):
    if not target_list:
        return False
    if target_list.capacity == 0:
        return True
    return target_list.subscription_count < target_list.capacity


def _get_main_waiting_lists(event, lock=False, section=None):
    """
    Returns (main_list, waiting_list) for routing.
    Coordination events: main_list is the Main List of `section` (None when section is missing/unknown,
    or when the Lista Unica cap is reached: nobody else may enter a section Main List).
    """
    lists_qs = event.lists.all()
    if lock:
        # Evaluate to acquire row-level locks on all involved lists
        all_lists = list(lists_qs.select_for_update().order_by('id'))
    else:
        all_lists = list(lists_qs.order_by('display_order', 'id'))

    if event.is_coordination:
        main_list = next((lst for lst in all_lists if lst.is_main_list and section and lst.section == section), None)
        if main_list is not None and event.lista_unica_full:
            main_list = None
    else:
        main_list = next((lst for lst in all_lists if lst.is_main_list), None)
    waiting_list = next((lst for lst in all_lists if lst.is_waiting_list), None)
    return main_list, waiting_list


def _is_section_main_list(lst):
    return bool(lst and lst.is_main_list and lst.section)


def _subscription_section(subscription):
    """Section used to route a coordination subscription: the chosen one, else the current list's."""
    if subscription.section:
        return subscription.section
    lst = subscription.list
    return lst.section if lst else None


def _is_payment_blocked_by_full_lists(subscription):
    """
    True when subscription is outside Main/Waiting and there is no space in both Main and Waiting.
    Missing waiting list is treated as full. Coordination events check the subscriber's section Main List.
    """
    if not subscription or not subscription.event:
        return False

    current_list = subscription.list
    if current_list and (current_list.is_main_list or current_list.is_waiting_list):
        return False

    with transaction.atomic():
        main_list, waiting_list = _get_main_waiting_lists(
            subscription.event, lock=True, section=_subscription_section(subscription))
        # Coordination events: no section Main List available (Lista Unica cap reached) counts as full
        if not main_list and not subscription.event.is_coordination:
            return False
        main_full = not _list_has_space(main_list)
        waiting_full = not _list_has_space(waiting_list) if waiting_list else True
    return main_full and waiting_full


# --- Helper to auto-move from any non-ML/WL to ML/WL after payment ---
def attempt_move_from_form_list(subscription):
    """
    If the subscription is in a non-main/waiting list and a quota or deposit transaction exists
    (or event has no cost/deposit), move it to Main List (priority) else Waiting List.
    Coordination events: the Main List is the one of the subscriber's section; without a section
    the subscription stays (reason 'no_section').
    Returns outcome dict or None if not applicable.
    """
    try:
        lst = subscription.list
        # Only attempt if current list is neither Main nor Waiting
        if not lst or getattr(lst, 'is_main_list', False) or getattr(lst, 'is_waiting_list', False):
            return None

        event = subscription.event
        cost = Decimal(event.cost or 0)
        deposit = Decimal(event.deposit or 0)
        services_total = _services_total(subscription.selected_services or [])

        quota_tx_exists = Transaction.objects.filter(
            subscription=subscription,
            type=Transaction.TransactionType.SUBSCRIPTION
        ).exists()
        deposit_tx_exists = Transaction.objects.filter(
            subscription=subscription,
            type=Transaction.TransactionType.CAUZIONE
        ).exists()

        service_tx_exists = Transaction.objects.filter(
            subscription=subscription,
            type=Transaction.TransactionType.SERVICE
        ).exists()

        paid_flag = quota_tx_exists or deposit_tx_exists or service_tx_exists or (cost <= 0 and deposit <= 0 and services_total <= 0)
        if not paid_flag:
            return {'status': 'stayed', 'reason': 'not_paid'}

        section = _subscription_section(subscription)
        if event.is_coordination and not section:
            return {'status': 'stayed', 'reason': 'no_section'}

        with transaction.atomic():
            main_list, waiting_list = _get_main_waiting_lists(event, lock=True, section=section)

            for target in [main_list, waiting_list]:
                if _list_has_space(target):
                    subscription.list = target
                    update_fields = ['list']
                    if target.section:
                        subscription.section = target.section
                        update_fields.append('section')
                    subscription.save(update_fields=update_fields)
                    return {'status': 'moved', 'list': target.name}

        return {'status': 'stayed', 'reason': 'no_capacity'}
    except Exception as e:
        logger.exception(f"attempt_move_from_form_list error sub {subscription.pk}")
        return {'status': 'stayed', 'reason': 'error'}


# -- Helper functions -- #
def get_action_permissions(request, action, default_perm=None):
    """
    Returns True if the user has the required permission for the action.
    You can customize this mapping per view/action.
    All actions must be explicitly mapped - no permissive default.
    """
    # Define permissions per action
    perms_map = {
        'event_detail_GET': PERM_VIEW_EVENT,
        'event_detail_PATCH': PERM_CHANGE_EVENT,
        'event_detail_DELETE': 'events.delete_event',
        'subscription_detail_GET': 'events.view_subscription',
        'subscription_detail_PATCH': PERM_CHANGE_SUBSCRIPTION,
        'subscription_detail_DELETE': 'events.delete_subscription',
        'event_creation_POST': 'events.add_event',
        'subscription_create_POST': 'events.add_subscription',
        'move_subscriptions_POST': PERM_CHANGE_SUBSCRIPTION,
        'events_list_GET': PERM_VIEW_EVENT,
        'generate_liberatorie_pdf_POST': None,  # Special case: Board only (handled below)
        'printable_liberatorie_GET': None,  # Special case: Board only (handled below)
        'link_event_to_lists_POST': PERM_CHANGE_EVENT,
        'available_events_for_sharing_GET': PERM_VIEW_EVENT,
    }
    
    # Special case: allow Board group for liberatorie actions
    if action in ['generate_liberatorie_pdf_POST', 'printable_liberatorie_GET']:
        if request.user.groups.filter(name='Board').exists():
            return True
        return False
    
    # Get permission from map or use provided default
    perm = perms_map.get(action, default_perm)
    
    if perm:
        return request.user.has_perm(perm)
    
    # If action not in map and no default provided, deny access (secure default)
    if action not in perms_map:
        logger.warning(f"Unknown action '{action}' in get_action_permissions - access denied")
        return False
    
    # If action is in map but perm is None and not a special case, deny
    return False


def _subscription_recipient_email(subscription):
    if subscription.profile and getattr(subscription.profile, 'email', None):
        return subscription.profile.email
    ad = subscription.additional_data or {}
    return ad.get('form_email') or ad.get('external_email')


def _get_bool(data, key, default=True):
    v = data.get(key, None) if hasattr(data, 'get') else None
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ('true', '1', 'yes', 'y', 'on')
    return bool(v)


def _send_email(subject, html_content, to_email):
    if not to_email:
        return False
    try:
        send_mail(
            subject=subject,
            message='',
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[to_email],
            fail_silently=False,
            html_message=html_content
        )
        return True
    except Exception as e:
        logger.warning(f"Email send failed ({subject}) -> {to_email}: {e}")
        return False


def _send_form_subscription_email(subscription, assigned_label, online_payment_required, payment_required, capacity_blocked=False):
    # Only for form-created subscriptions; send once
    if not getattr(subscription, 'created_by_form', False):
        return
    ad = subscription.additional_data or {}
    if ad.get('subscription_confirmation_email_sent'):
        return
    recipient = _subscription_recipient_email(subscription)
    if not recipient:
        return

    event = subscription.event
    assigned_label_lower = (assigned_label or '').lower()
    waiting = 'wait' in assigned_label_lower
    main_available = 'main' in assigned_label_lower
    notify_lists = getattr(event, 'notify_list', True)
    subject = f"{event.name} - Subscription received"
    html_parts = [
        "<html><body style='font-family:Arial,Helvetica,sans-serif;'>",
        "<p>We received your subscription!</p>",
    ]

    if capacity_blocked:
        html_parts.append("<p style='color:#b00020'>All spots are currently sold out, so we cannot accept payment at the moment. Please wait for a notification from the ESN team in case new spots open up.</p>")
    elif payment_required:
        if online_payment_required:
            base = settings.SCHEME_HOST
            pay_link = f"{base}/event/{event.id}/pay?subscriptionId={subscription.id}&t={_whatsapp_token(subscription)}"
            html_parts.append("<p>Please complete your payment to be assigned a spot in a list.</p>")
            # Hide concrete list hints if notify_list is False
            if notify_lists:
                if waiting:
                    html_parts.append("<p style='color:#b06500'>Spots are only available in the Waiting List at the moment.</p>")
                elif main_available:
                    html_parts.append("<p style='color:#0a5db3'>Spots are available in the Main List at the moment.</p>")
            html_parts.append(
                "<p>Use the link below to complete your payment:<br/>"
                f"<a href='{pay_link}' style='font-weight:bold;color:#0a5db3;'>{pay_link}</a></p>"
            )
        else:
            html_parts.append(
                "<p>Payment is required. Please follow the instructions already sent on our channels.<br/>"
            )
    else:
        html_parts.append("<p>No payment is required for this event.</p>")
        # Free coordination events place the subscriber at submit time (see event_form_submit)
        if notify_lists and assigned_label:
            html_parts.append(f"<p>You have been assigned to the <b>{xml_escape(assigned_label)}</b>.</p>")
    include_whatsapp = not ad.get('whatsapp_link_email_sent') and _whatsapp_link_eligible(subscription)
    if include_whatsapp:
        html_parts.append(_whatsapp_email_html(subscription))
    html_parts.append("<p>Thank you!<br/><br/><i>ESN Politecnico Milano</i></p></body></html>")
    html_content = "".join(html_parts)

    if _send_email(subject, html_content, recipient):
        ad['subscription_confirmation_email_sent'] = True
        if include_whatsapp:
            ad['whatsapp_link_email_sent'] = True
        subscription.additional_data = ad
        subscription.save(update_fields=['additional_data'])


def _subscription_payment_already_registered(subscription):
    event = subscription.event
    cost = Decimal(event.cost or 0)
    deposit = Decimal(event.deposit or 0)
    services_total = _services_total(subscription.selected_services or [])

    quota_paid = cost <= 0 or Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.SUBSCRIPTION
    ).exists()
    deposit_paid = deposit <= 0 or Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.CAUZIONE
    ).exists()
    services_paid = services_total <= 0 or Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.SERVICE
    ).exists()

    return quota_paid and deposit_paid and services_paid


def _subscription_unpaid_total(subscription):
    event = subscription.event
    cost = Decimal(event.cost or 0)
    deposit = Decimal(event.deposit or 0)
    services_total = _services_total(subscription.selected_services or [])

    total = Decimal('0')
    if cost > 0 and not Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.SUBSCRIPTION
    ).exists():
        total += cost
    if deposit > 0 and not Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.CAUZIONE
    ).exists():
        total += deposit
    if services_total > 0 and not Transaction.objects.filter(
        subscription=subscription,
        type=Transaction.TransactionType.SERVICE
    ).exists():
        total += services_total
    return total


def _send_online_payment_link_email(subscription, force_resend=False):
    recipient = _subscription_recipient_email(subscription)
    if not recipient or not subscription.sumup_checkout_id:
        return False

    event = subscription.event
    total_cost = _subscription_unpaid_total(subscription)
    if total_cost <= 0:
        return False

    ad = dict(subscription.additional_data or {})
    if not force_resend and ad.get('online_payment_link_email_sent'):
        return False

    pay_link = (f"{settings.SCHEME_HOST}/event/{event.id}/pay"
                f"?subscriptionId={subscription.id}&t={_whatsapp_token(subscription)}")
    subject = f"{event.name} - Online payment link"

    list_sentence = ""
    if getattr(event, 'notify_list', True):
        list_name = subscription.list.name if subscription.list else "(no list)"
        list_sentence = f"<p>Your current list is: <b>{list_name}</b>.</p>"

    intro_sentence = (
        "<p>Here is your online payment link for your subscription.</p>"
        if force_resend
        else "<p>Online payment has been enabled for your subscription.</p>"
    )

    html_content = (
        "<html><body style='font-family:Arial,Helvetica,sans-serif;'>"
        f"{intro_sentence}"
        f"<p>Amount due: <b>{total_cost} EUR</b></p>"
        f"{list_sentence}"
        "<p>Use this link to complete your payment:<br/>"
        f"<a href='{pay_link}' style='font-weight:bold;color:#0a5db3;'>{pay_link}</a></p>"
        "<p>Thank you,<br/>ESN Politecnico Milano</p>"
        "</body></html>"
    )

    if _send_email(subject, html_content, recipient):
        ad['online_payment_link_email_sent'] = True
        subscription.additional_data = ad
        subscription.save(update_fields=['additional_data'])
        return True
    return False


def _subscription_total(subscription):
    event = subscription.event
    return (Decimal(event.cost or 0)
            + Decimal(event.deposit or 0)
            + _services_total(subscription.selected_services or []))


def _whatsapp_token(subscription):
    """Per-subscription secret so public endpoints keyed by sequential pk cannot leak the group link."""
    return signing.Signer(salt=WHATSAPP_TOKEN_SALT).signature(str(subscription.pk))


def _check_whatsapp_token(subscription, token):
    if not token or not isinstance(token, str):
        return False
    return constant_time_compare(token, _whatsapp_token(subscription))


def _whatsapp_link_eligible(subscription):
    """
    The group link is shared only with subscribers holding a spot:
      - free subscription (cost + deposit + selected services == 0) not in the Waiting List
        (coordination events: only in a Main List, since free subscribers are auto-placed and
        staying in the Form List means no spot was available), or
      - fully paid (quota, deposit and services) and currently in the Main List.
    """
    event = subscription.event
    if not event.enable_whatsapp_link or not (event.whatsapp_group_link or '').strip():
        return False
    lst = subscription.list
    if _subscription_total(subscription) <= 0:
        if event.is_coordination:
            return bool(lst and lst.is_main_list)
        return not (lst and lst.is_waiting_list)
    if not _subscription_payment_already_registered(subscription):
        return False
    return bool(lst and lst.is_main_list)


def _whatsapp_link_for(subscription):
    return subscription.event.whatsapp_group_link.strip() if _whatsapp_link_eligible(subscription) else None


def _whatsapp_access_url(subscription):
    """
    Stable URL sent by email / encoded in QR codes. It resolves to the event's *current* link at click time,
    so organizers can replace the group link without resending anything.
    """
    return (f"{settings.SCHEME_HOST}/event/{subscription.event_id}/whatsapp"
            f"?subscriptionId={subscription.pk}&t={_whatsapp_token(subscription)}")


def _whatsapp_email_html(subscription):
    url = _whatsapp_access_url(subscription)
    return (
        "<p>Join the event WhatsApp group to stay updated with last-minute info from the organizers:</p>"
        f"<p><a href='{url}' style='display:inline-block;padding:10px 18px;background:#25D366;color:#ffffff;"
        "font-weight:bold;text-decoration:none;border-radius:6px;'>Join the WhatsApp group</a></p>"
        f"<p style='font-size:12px;color:#666'>If the button does not work, open this link: "
        f"<a href='{url}'>{url}</a></p>"
    )


def _mark_whatsapp_link_sent(subscription):
    ad = subscription.additional_data or {}
    ad['whatsapp_link_email_sent'] = True
    subscription.additional_data = ad
    subscription.save(update_fields=['additional_data'])


def _reset_whatsapp_link_sent(subscription):
    """The sent flag refers to the current event's group: clear it when the subscription changes event."""
    ad = subscription.additional_data or {}
    ad.pop('whatsapp_link_email_sent', None)
    subscription.additional_data = ad


def _maybe_send_whatsapp_link_email(subscription):
    """Send the WhatsApp group invite once, as soon as the subscription becomes eligible."""
    try:
        if (subscription.additional_data or {}).get('whatsapp_link_email_sent'):
            return False
        if not _whatsapp_link_eligible(subscription):
            return False
        recipient = _subscription_recipient_email(subscription)
        if not recipient:
            return False

        event = subscription.event
        html_content = (
            "<html><body style='font-family:Arial,Helvetica,sans-serif;'>"
            f"<p>Your spot for <b>{event.name}</b> is confirmed.</p>"
            f"{_whatsapp_email_html(subscription)}"
            "<p>Thank you,<br/>ESN Politecnico Milano</p>"
            "</body></html>"
        )
        if _send_email(f"{event.name} - WhatsApp group", html_content, recipient):
            _mark_whatsapp_link_sent(subscription)
            return True
    except Exception:
        logger.exception(f"_maybe_send_whatsapp_link_email failed for sub {subscription.pk}")
    return False


def _send_whatsapp_links_for_event(event_id):
    """Used when sharing is switched on for an event that already has eligible subscribers."""
    sent = 0
    try:
        subs = Subscription.objects.filter(event_id=event_id).select_related('event', 'list', 'profile')
        for sub in subs:
            if _maybe_send_whatsapp_link_email(sub):
                sent += 1
        logger.info(f"WhatsApp link backfill for event {event_id}: sent={sent}")
    except Exception as e:
        logger.exception(f"WhatsApp link backfill failed for event {event_id}")
        sentry_sdk.capture_exception(e)
    finally:
        close_old_connections()
    return sent


def _whatsapp_sharing_active(event):
    return bool(event.enable_whatsapp_link and (event.whatsapp_group_link or '').strip())


def process_subscription_checkout(subscription_id, event_id):
    """Background task: create a SumUp checkout and send the payment-link email for one subscription."""
    subscription_for_email = None
    try:
        with transaction.atomic():
            # select_for_update() acquires a row-level lock so that concurrent
            # workers cannot both pass the sumup_checkout_id is None guard and
            # each create their own checkout for the same subscription.
            subscription = (
                Subscription.objects
                .select_for_update()
                .select_related('event', 'profile', 'list')
                .get(pk=subscription_id)
            )

            # Idempotency guard: another worker may have already created the
            # checkout while this one was waiting for the lock.
            if subscription.sumup_checkout_id is not None:
                logger.info(
                    f"process_subscription_checkout: checkout already exists for sub {subscription_id} "
                    f"in event {event_id}, skipping"
                )
                return

            # Already-paid guard: do not create a new checkout if the
            # subscription has already been paid (a successful SumUp
            # transaction was recorded).
            if subscription.sumup_transaction_id is not None:
                logger.info(
                    f"process_subscription_checkout: subscription {subscription_id} "
                    f"in event {event_id} is already paid, skipping"
                )
                return

            event = subscription.event
            total_cost = (
                Decimal(event.cost or 0)
                + Decimal(event.deposit or 0)
                + _services_total(subscription.selected_services or [])
            )
            checkout_id, _ = create_sumup_checkout(subscription, total_cost, currency="EUR")
            subscription.sumup_checkout_id = checkout_id

            additional_data = subscription.additional_data or {}
            if additional_data.get('payment_failed'):
                additional_data.pop('payment_failed', None)
                subscription.additional_data = additional_data
                subscription.save(update_fields=['sumup_checkout_id', 'additional_data'])
            else:
                subscription.save(update_fields=['sumup_checkout_id'])

            # Capture the object to use after the transaction commits; email is
            # sent outside the atomic block to avoid holding the DB lock during
            # network I/O.
            subscription_for_email = subscription

        # Transaction has committed – safe to do network I/O now.
        _send_online_payment_link_email(subscription_for_email)
        logger.info(
            f"process_subscription_checkout: checkout created for sub {subscription_id} "
            f"in event {event_id}"
        )
    except Exception as e:
        logger.exception(
            f"process_subscription_checkout: failed for sub {subscription_id} "
            f"in event {event_id}"
        )
        sentry_sdk.capture_exception(e)
    finally:
        # Manually spawned threads are not managed by Django's request/response
        # cycle, so DB connections must be explicitly released to avoid leaks.
        close_old_connections()


# Maximum number of worker threads used by _backfill_online_checkouts_for_event
# when CHECKOUT_BACKFILL_ASYNC is True.  Keep this small to avoid exhausting
# the DB connection pool or the OS thread limit.
MAX_CHECKOUT_BACKFILL_WORKERS = 4


def _backfill_online_checkouts_for_event(event):
    """Submit checkout creation for each eligible subscription.

    When ``settings.CHECKOUT_BACKFILL_ASYNC`` is ``True`` (the default) tasks
    are submitted to a bounded ``ThreadPoolExecutor`` and the function returns
    immediately without waiting for them to finish.  The executor is shut down
    with ``wait=False`` so that already-submitted tasks still run to completion but no
    new work is accepted after this call.

    When ``CHECKOUT_BACKFILL_ASYNC`` is ``False`` the function runs each task
    in-process (useful for tests and one-off admin operations) and blocks until
    all are finished.
    """
    queued = 0
    skipped = 0

    subscriptions = Subscription.objects.filter(event=event).select_related('event', 'profile', 'list')

    # Precompute event-level cost components once (avoids re-reading the same
    # Decimal values on every iteration).
    event_cost = Decimal(event.cost or 0)
    event_deposit = Decimal(event.deposit or 0)

    # Single query to discover which transaction types are already registered
    # for each subscription in this event.  This replaces up to 3 per-row
    # Transaction.exists() calls that _subscription_payment_already_registered
    # would otherwise issue inside the loop.
    paid_types_by_sub: dict[int, set] = {}
    for sub_id, txn_type in Transaction.objects.filter(
        subscription__event=event,
        type__in=[
            Transaction.TransactionType.SUBSCRIPTION,
            Transaction.TransactionType.CAUZIONE,
            Transaction.TransactionType.SERVICE,
        ],
    ).values_list('subscription_id', 'type'):
        paid_types_by_sub.setdefault(sub_id, set()).add(txn_type)

    # Collect eligible (subscription_pk, event_pk) pairs in a single pass so
    # that submission to the executor (or direct execution) is decoupled from
    # the filtering logic.
    eligible: list[tuple[int, int]] = []
    for subscription in subscriptions:
        services_total = _services_total(subscription.selected_services or [])
        total_cost = event_cost + event_deposit + services_total
        if total_cost <= 0:
            skipped += 1
            continue

        if subscription.sumup_checkout_id:
            skipped += 1
            continue

        # Inline equivalent of _subscription_payment_already_registered using
        # the precomputed paid_types_by_sub dict (no extra DB round-trips).
        paid_types = paid_types_by_sub.get(subscription.pk, set())
        quota_paid = event_cost <= 0 or Transaction.TransactionType.SUBSCRIPTION in paid_types
        deposit_paid = event_deposit <= 0 or Transaction.TransactionType.CAUZIONE in paid_types
        services_paid = services_total <= 0 or Transaction.TransactionType.SERVICE in paid_types
        if quota_paid and deposit_paid and services_paid:
            skipped += 1
            continue

        eligible.append((subscription.pk, event.pk))
        queued += 1

    if not eligible:
        return {'queued': queued, 'skipped': skipped}

    use_async = getattr(settings, 'CHECKOUT_BACKFILL_ASYNC', True)
    if use_async:
        # Create a *single* executor for this backfill run so the total number
        # of worker threads is bounded by MAX_CHECKOUT_BACKFILL_WORKERS,
        # regardless of how many eligible subscriptions were found.
        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=MAX_CHECKOUT_BACKFILL_WORKERS,
            thread_name_prefix='checkout_backfill',
        )
        try:
            for sub_pk, evt_pk in eligible:
                executor.submit(process_subscription_checkout, sub_pk, evt_pk)
        finally:
            # shutdown(wait=False): stop accepting new tasks but let already-
            # submitted futures run to completion without blocking the caller.
            executor.shutdown(wait=False)
    else:
        for sub_pk, evt_pk in eligible:
            process_subscription_checkout(sub_pk, evt_pk)

    return {
        'queued': queued,
        'skipped': skipped,
    }


def _send_payment_confirmation_email(subscription):
    ad = subscription.additional_data or {}
    recipient = _subscription_recipient_email(subscription)

    # Allow sending if:
    #  - subscription was created via public form (created_by_form)
    #  - OR a recipient is available (profile email / form email / external_email)
    if not (getattr(subscription, 'created_by_form', False) or recipient or (subscription.external_name and ad.get('external_email'))):
        logger.debug(f"_send_payment_confirmation_email: no recipient and not form-created -> skipping for sub {subscription.pk}")
        return

    if ad.get('payment_confirmation_email_sent'):
        logger.debug(f"_send_payment_confirmation_email: already sent flag present for sub {subscription.pk}")
        return

    event = subscription.event
    cost = Decimal(event.cost or 0)
    deposit = Decimal(event.deposit or 0)
    services_total = _services_total(subscription.selected_services or [])
    payment_required = (cost > 0) or (deposit > 0) or (services_total > 0)
    if not payment_required:
        logger.debug(f"_send_payment_confirmation_email: no payment required for event {event.id}, sub {subscription.pk}")
        return  # Nothing to confirm

    quota_tx = Transaction.objects.filter(subscription=subscription,
                                          type=Transaction.TransactionType.SUBSCRIPTION).exists()
    deposit_tx = Transaction.objects.filter(subscription=subscription,
                                            type=Transaction.TransactionType.CAUZIONE).exists()
    services_tx = Transaction.objects.filter(subscription=subscription,
                                             type=Transaction.TransactionType.SERVICE).exists()

    # Conditions:
    # - If cost > 0 -> require quota transaction
    # - Else if cost == 0 and deposit > 0 -> require deposit transaction
    if cost > 0 and not quota_tx:
        logger.debug(f"_send_payment_confirmation_email: quota tx missing for sub {subscription.pk}")
        return
    if cost == 0 and deposit > 0 and not deposit_tx:
        logger.debug(f"_send_payment_confirmation_email: deposit tx missing for sub {subscription.pk}")
        return
    if services_total > 0 and not services_tx:
        logger.debug(f"_send_payment_confirmation_email: services tx missing for sub {subscription.pk}")
        return

    if not recipient:
        logger.debug(f"_send_payment_confirmation_email: recipient resolution failed for sub {subscription.pk}")
        return

    paid_parts = []
    if quota_tx and cost > 0:
        paid_parts.append(f"fee ({cost} EUR)")
    if deposit_tx and deposit > 0:
        paid_parts.append(f"deposit ({deposit} EUR)")
    if services_tx and services_total > 0:
        paid_parts.append(f"services ({services_total} EUR)")
    paid_label = " and ".join(paid_parts) if paid_parts else "payment"

    subject = f"{event.name} - Payment confirmed"

    # Hide concrete list assignment if notify_list is False
    if getattr(event, 'notify_list', True):
        list_sentence = f"You have been assigned to the <b>{subscription.list.name if subscription.list else '(no list)'}</b>."
    else:
        list_sentence = "List of assignment to be determined, please wait for our confirmation."

    include_whatsapp = not ad.get('whatsapp_link_email_sent') and _whatsapp_link_eligible(subscription)
    whatsapp_html = _whatsapp_email_html(subscription) if include_whatsapp else ""

    html_content = (
        "<html><body style='font-family:Arial,Helvetica,sans-serif;'>"
        f"<p>We have registered your <b>{paid_label}</b>.</p>"
        f"<p>{list_sentence}</p>"
        f"{whatsapp_html}"
        "<p>Thank you,<br/>ESN Politecnico Milano</p>"
        "</body></html>"
    )

    sent = _send_email(subject, html_content, recipient)
    if sent:
        ad['payment_confirmation_email_sent'] = True
        if include_whatsapp:
            ad['whatsapp_link_email_sent'] = True
        subscription.additional_data = ad
        subscription.save(update_fields=['additional_data'])
        logger.debug(f"_send_payment_confirmation_email: sent to {recipient} for sub {subscription.pk}")
    else:
        logger.warning(f"_send_payment_confirmation_email: failed to send to {recipient} for sub {subscription.pk}")


def _upsert_transaction(*, subscription, tx_type, account_id, amount, description, executor):
    """
    Create a transaction of given type, or update the existing one in place
    (if account or amount changed) so its created_at keeps the original payment time.
    Idempotent if same account & amount.
    """
    if account_id:
        account_id = int(account_id)
    if amount is None or amount <= 0:
        return None
    existing = Transaction.objects.filter(subscription=subscription, type=tx_type).first()
    if existing:
        # If same account & amount keep it
        if (account_id and existing.account_id != account_id) or (amount and existing.amount != amount):
            # Transaction.save() rebalances both accounts on account change, or applies the amount difference
            if account_id:
                existing.account_id = account_id
            existing.amount = amount
            existing.description = description
            existing.save()
        return existing
    return Transaction.objects.create(
        type=tx_type,
        account_id=account_id,
        subscription=subscription,
        executor=executor,  # may be None (now nullable)
        amount=amount,
        description=description
    )


def _remove_transaction(subscription, tx_type):
    """
    Delete a transaction of given type if exists.
    """
    Transaction.objects.filter(subscription=subscription, type=tx_type).delete()


def _sync_service_transactions(*, subscription, account_id, executor, allow_delete=True):
    existing_qs = Transaction.objects.filter(subscription=subscription, type=Transaction.TransactionType.SERVICE)
    if existing_qs.exists():
        if allow_delete:
            existing_qs.delete()
        else:
            return
    if not account_id:
        return
    selected_services = subscription.selected_services or []
    payer_name = None
    if subscription.profile:
        payer_name = f"{subscription.profile.name} {subscription.profile.surname}"
    elif subscription.external_name:
        payer_name = subscription.external_name

    event_label = f"{subscription.event.name} (ID {subscription.event.id})"

    for svc in selected_services:
        try:
            price = Decimal(str(svc.get('price_at_purchase') or svc.get('price') or 0))
        except Exception:
            price = Decimal('0')
        try:
            qty = int(svc.get('quantity') or 1)
        except Exception:
            qty = 1
        if qty <= 0:
            continue
        amount = price * qty
        if amount <= 0:
            continue
        name = svc.get('name') or 'Servizio'
        person_label = payer_name or 'Partecipante'
        Transaction.objects.create(
            type=Transaction.TransactionType.SERVICE,
            account_id=account_id,
            subscription=subscription,
            executor=executor,
            amount=amount,
            description=f"Servizio {name} x{qty} - {person_label} - {event_label}"
        )


def _handle_payment_status(*, subscription, account_id, quota_status, deposit_status, services_status=None,
                           executor, allow_delete=True, auto_move_on_payment=True, send_email_on_payment=True,
                           send_whatsapp=True):
    """
    Apply payment statuses for quota & deposit using unified logic.
    quota_status / deposit_status: 'paid' | other (delete if allow_delete)
    Guaranteed: subscription is a saved instance (has .pk).
    The WhatsApp invite is sent whenever the subscription is eligible, independently of
    send_email_on_payment and of whether a payment was registered (free events).
    Returns move_info if auto-move executed, else None.
    """
    event_obj = subscription.event
    quota_amount = Decimal(event_obj.cost or 0)
    deposit_amount = Decimal(event_obj.deposit or 0)
    payer = subscription.profile.name + " " + subscription.profile.surname if subscription.profile else subscription.external_name
    payer_label = payer or "Partecipante"
    event_label = f"{event_obj.name} (ID {event_obj.id})"

    # Quota
    if quota_status == 'paid' and quota_amount > 0 and account_id:
        _upsert_transaction(
            subscription=subscription,
            tx_type=Transaction.TransactionType.SUBSCRIPTION,
            account_id=account_id,
            amount=quota_amount,
            description=f"Quota {payer_label} - {event_label}",
            executor=executor
        )
    elif allow_delete:
        _remove_transaction(subscription, Transaction.TransactionType.SUBSCRIPTION)

    # Deposit
    if deposit_status == 'paid' and deposit_amount > 0 and account_id:
        _upsert_transaction(
            subscription=subscription,
            tx_type=Transaction.TransactionType.CAUZIONE,
            account_id=account_id,
            amount=deposit_amount,
            description=f"Cauzione {payer_label} - {event_label}",
            executor=executor
        )
    elif allow_delete:
        _remove_transaction(subscription, Transaction.TransactionType.CAUZIONE)

    # Services
    services_total = _services_total(subscription.selected_services or [])
    if services_status == 'paid' and services_total > 0 and account_id:
        _sync_service_transactions(
            subscription=subscription,
            account_id=account_id,
            executor=executor,
            allow_delete=allow_delete
        )
    elif allow_delete:
        _remove_transaction(subscription, Transaction.TransactionType.SERVICE)

    # Determine if any payment is (now) registered
    did_pay = Transaction.objects.filter(subscription=subscription,
                                         type__in=[Transaction.TransactionType.SUBSCRIPTION,
                                                   Transaction.TransactionType.CAUZIONE,
                                                   Transaction.TransactionType.SERVICE]).exists()
    # print(f"DEBUG: did_pay={did_pay} for sub {subscription.pk}, auto_move={auto_move_on_payment}, send_email={send_email_on_payment}")
    move_info = None
    if auto_move_on_payment and did_pay:
        try:
            move_info = attempt_move_from_form_list(subscription)
        except Exception as move_err:
            logger.error(f"Auto-move after payment failed for sub {subscription.pk}: {move_err}")

    if send_email_on_payment and did_pay:
        _send_payment_confirmation_email(subscription)
    if send_whatsapp:
        _maybe_send_whatsapp_link_email(subscription)

    return move_info


# --------------------------------------------------------------------------------------


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def events_list(request):
    if not get_action_permissions(request, 'events_list_GET'):
        return Response({'error': 'Non hai i permessi per visualizzare gli eventi.'}, status=403)
    events = Event.objects.all().order_by('-created_at')
    # --- Filter out board-only events unless user is board member ---
    if not request.user.groups.filter(name__in=['Board']).exists():
        events = events.filter(visible_to_board_only=False)

    search = request.GET.get('search', '').strip()
    if search:
        events = events.filter(Q(name__icontains=search))

    status_param = request.GET.get('status', '').strip()
    if status_param:
        status_set = {s.strip() for s in status_param.split(',') if s.strip()}
        if status_set:
            matching_ids = [e.id for e in events if e.status in status_set]
            events = events.filter(id__in=matching_ids)

    date_from = request.GET.get('dateFrom')
    if date_from:
        events = events.filter(date__gte=date_from)
    date_to = request.GET.get('dateTo')
    if date_to:
        events = events.filter(date__lte=parse_datetime(date_to) + timedelta(days=1))

    paginator = PageNumberPagination()
    paginator.page_size_query_param = 'page_size'
    page = paginator.paginate_queryset(events, request=request)
    serializer = EventsListSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)
# Endpoint to create event
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def event_creation(request):
    if not get_action_permissions(request, 'event_creation_POST'):
        return Response({'error': 'Non hai i permessi per creare eventi.'}, status=403)
    event_serializer = EventCreationSerializer(data=request.data)

    if event_serializer.is_valid():
        event_serializer.save()
        return Response(event_serializer.data, status=200)
    else:
        return Response(event_serializer.errors, status=400)
# Endpoint to edit/view/delete event in detail
@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def event_detail(request, pk):
    try:
        event = Event.objects.get(pk=pk)
        # --- Filter out board-only event unless user is board member ---
        if event.visible_to_board_only and not request.user.groups.filter(name__in=['Board']).exists():
            return Response({'error': 'Non hai i permessi per visualizzare questo evento.'}, status=403)

        if request.method == 'GET':
            if not get_action_permissions(request, 'event_detail_GET'):
                return Response({'error': 'Non hai i permessi per visualizzare questo evento.'}, status=403)
            serializer = EventWithSubscriptionsSerializer(event)
            data = serializer.data
            _combine_prefix_numbers(data)  # ensure phone/wa numbers include prefix
            return Response(data, status=200)

        elif request.method == 'PATCH':
            if not get_action_permissions(request, 'event_detail_PATCH'):
                return Response({'error': 'Non hai i permessi per modificare questo evento.'}, status=403)

            previously_online_payment = bool(event.allow_online_payment)

            # Validation logic is handled in the serializer
            serializer = EventCreationSerializer(
                instance=event,
                data=request.data,
                partial=True,
                context={'user': request.user}
            )

            if serializer.is_valid():
                updated_event = serializer.save()

                now_online_payment = bool(updated_event.allow_online_payment)
                if not previously_online_payment and now_online_payment:
                    stats = _backfill_online_checkouts_for_event(updated_event)
                    logger.info(
                        f"Online payment backfill for event {updated_event.pk}: "
                        f"queued={stats['queued']} skipped={stats['skipped']}"
                    )

                # Any edit can make subscribers eligible (sharing switched on, cost set to 0, ...).
                # Already-notified subscribers are skipped, so a changed link sends nothing:
                # the stored URLs resolve to the current link.
                if _whatsapp_sharing_active(updated_event):
                    if getattr(settings, 'CHECKOUT_BACKFILL_ASYNC', True):
                        threading.Thread(
                            target=_send_whatsapp_links_for_event,
                            args=(updated_event.pk,),
                            daemon=True,
                            name='whatsapp_backfill',
                        ).start()
                    else:
                        _send_whatsapp_links_for_event(updated_event.pk)

                return Response(serializer.data, status=200)
            else:
                return Response(serializer.errors, status=400)

        elif request.method == 'DELETE':
            if not get_action_permissions(request, 'event_detail_DELETE'):
                return Response({'error': 'Non hai i permessi per eliminare questo evento.'}, status=403)
            # Allow deletion only if there are no subscriptions
            if Subscription.objects.filter(event=event).exists():
                return Response({'error': 'Non è possibile eliminare un evento che ha delle iscrizioni.'}, status=400)
            event.delete()
            return Response(status=200)
        else:
            return Response({'error': "Metodo non consentito"}, status=405)
    except Event.DoesNotExist:
        return Response({'error': "L'evento non esiste"}, status=404)
    except PermissionDenied as e:
        return Response({'error': str(e)}, status=403)
    except DRFValidationError as e:
        return Response(getattr(e, 'detail', {'error': str(e)}), status=400)
    except ValidationError as e:
        return Response({'error': str(e)}, status=400)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def subscription_create(request):
    if not get_action_permissions(request, 'subscription_create_POST'):
        return Response({'error': 'Non hai i permessi per creare iscrizioni.'}, status=403)
    try:
        profile = request.data.get('profile')
        event_id = request.data.get('event')
        external_name = request.data.get('external_name', '').strip()
        event = Event.objects.get(id=event_id)
        if profile:
            target_profile = Profile.objects.filter(pk=profile).first()
            if not profile_email_verified(target_profile):
                return Response(
                    {'error': 'Il profilo deve avere una email verificata prima di iscriversi a un evento.'},
                    status=403
                )
        now = timezone.now()
        if not (event.subscription_start_date and event.subscription_end_date):
            return Response({'error': "Il periodo di iscrizione non è definito"}, status=400)
        if not (event.subscription_start_date <= now <= event.subscription_end_date):
            return Response({'error': "Il periodo di iscrizione non è attivo"}, status=400)

        # Check for duplicate subscription
        if profile and Subscription.objects.filter(profile=profile, event=event_id).exists():
            return Response({'error': "Il profilo è già iscritto all'evento"}, status=400)
        if external_name and Subscription.objects.filter(external_name=external_name, event=event_id).exists():
            return Response({'error': "Il nominativo esterno è già iscritto all'evento"}, status=400)
        if event.lista_unica_full:
            return Response({'error': LISTA_UNICA_FULL_ERROR}, status=400)
        if not profile and not external_name:
            if event.is_allow_external:
                return Response({'error': "Devi inserire un nominativo esterno se non selezioni un profilo."},
                                status=400)
            else:
                return Response({'error': "Seleziona un profilo per l'iscrizione."}, status=400)

        # Normalize selected services (if any)
        raw_selected = _parse_selected_services(request.data.get('selected_services'))
        normalized_selected, sel_errors = _build_selected_services(event, raw_selected)
        if sel_errors:
            return Response({'error': 'Invalid selected services', 'details': sel_errors}, status=400)

        mutable_data = request.data.copy()
        if normalized_selected:
            mutable_data['selected_services'] = normalized_selected

        serializer = SubscriptionCreateSerializer(data=mutable_data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            subscription = serializer.save()
            status_quota = request.data.get('status_quota', 'pending')
            status_cauzione = request.data.get('status_cauzione', 'pending')
            status_services = request.data.get('status_services', 'pending')
            account_id = (request.data.get('account_id')
                          or request.data.get('account')
                          or getattr(serializer, 'account', None)
                          or getattr(serializer, 'account_id', None))

            # Extract send_payment_email from the request
            auto_move = _get_bool(request.data, 'auto_move_after_payment', True)
            send_email = _get_bool(request.data, 'send_payment_email', True)
            # print(f"DEBUG: auto_move={auto_move}, send_email={send_email} for sub {subscription.pk}")
            move_info = _handle_payment_status(
                subscription=subscription,
                account_id=account_id,
                quota_status=status_quota,
                deposit_status=status_cauzione,
                services_status=status_services,
                executor=request.user,
                allow_delete=False,
                auto_move_on_payment=auto_move,
                send_email_on_payment=send_email
            )

            # Re-serialize to reflect possible list change
            data = SubscriptionSerializer(subscription).data
            if move_info:
                if move_info.get('status') == 'moved':
                    data.update({
                        'auto_move_status': 'moved',
                        'auto_move_list': move_info.get('list'),
                        'auto_move_reason': None
                    })
                elif move_info.get('status') == 'stayed':
                    data.update({
                        'auto_move_status': 'stayed',
                        'auto_move_list': None,
                        'auto_move_reason': move_info.get('reason')
                    })
            _combine_prefix_numbers(data)  # merge prefixes into numbers
            return Response(data, status=200)
    except ValidationError as e:
        return Response({'error': str(e)}, status=400)
    except ObjectDoesNotExist as e:
        return Response({'error': str(e)}, status=400)
    except PermissionDenied as e:
        return Response({'error': str(e)}, status=403)


def _subscription_reimbursement_flags(sub):
    quota_reimbursed = Transaction.objects.filter(
        subscription=sub,
        type=Transaction.TransactionType.RIMBORSO_QUOTA,
    ).exists()
    cauzione_reimbursed = Transaction.objects.filter(
        subscription=sub,
        type=Transaction.TransactionType.RIMBORSO_CAUZIONE,
    ).exists()
    services_reimbursed = Transaction.objects.filter(
        subscription=sub,
        type=Transaction.TransactionType.RIMBORSO_SERVICE,
    ).exists()
    return quota_reimbursed, cauzione_reimbursed, services_reimbursed


def _serialize_subscription_detail(sub):
    data = SubscriptionSerializer(sub).data
    _combine_prefix_numbers(data)
    return data


def _add_auto_move_info(data, move_info):
    if not move_info:
        return
    if move_info.get('status') == 'moved':
        data.update({
            'auto_move_status': 'moved',
            'auto_move_list': move_info.get('list'),
            'auto_move_reason': None,
        })
    elif move_info.get('status') == 'stayed':
        data.update({
            'auto_move_status': 'stayed',
            'auto_move_list': None,
            'auto_move_reason': move_info.get('reason'),
        })


def _normalize_subscription_patch_payload(sub, request_data):
    mutable_data = request_data.copy()
    if 'status_quota' not in mutable_data or mutable_data['status_quota'] is None:
        return None, Response({'error': 'status_quota is required.'}, status=400)
    if 'status_cauzione' not in mutable_data or mutable_data['status_cauzione'] is None:
        return None, Response({'error': 'status_cauzione is required.'}, status=400)
    if 'status_services' not in mutable_data or mutable_data['status_services'] is None:
        mutable_data['status_services'] = 'pending'

    raw_selected = _parse_selected_services(mutable_data.get('selected_services'))
    normalized_selected, sel_errors = _build_selected_services(sub.event, raw_selected)
    if sel_errors:
        return None, Response({'error': 'Invalid selected services', 'details': sel_errors}, status=400)
    if 'selected_services' in mutable_data:
        mutable_data['selected_services'] = normalized_selected
    return mutable_data, None


def _handle_subscription_detail_patch(request, sub, has_reimbursed):
    if has_reimbursed:
        return Response({'error': 'Non è possibile modificare una iscrizione con quota, cauzione o servizi rimborsati.'},
                        status=400)
    if not get_action_permissions(request, 'subscription_detail_PATCH'):
        return Response({'error': 'Non hai i permessi per modificare questa iscrizione.'}, status=403)

    mutable_data, payload_error = _normalize_subscription_patch_payload(sub, request.data)
    if payload_error:
        return payload_error

    serializer = SubscriptionUpdateSerializer(instance=sub, data=mutable_data, partial=True)
    serializer.is_valid(raise_exception=True)
    previous_event_id = sub.event_id
    with transaction.atomic():
        updated_sub = serializer.save()
        if updated_sub.event_id != previous_event_id:
            _reset_whatsapp_link_sent(updated_sub)
            updated_sub.save(update_fields=['additional_data'])
        account_id = (
            mutable_data.get('account_id')
            or mutable_data.get('account')
            or getattr(serializer, 'account_id', None)
        )
        move_info = _handle_payment_status(
            subscription=updated_sub,
            account_id=account_id,
            quota_status=mutable_data['status_quota'],
            deposit_status=mutable_data['status_cauzione'],
            services_status=mutable_data.get('status_services', 'pending'),
            executor=request.user,
            allow_delete=True,
            auto_move_on_payment=_get_bool(mutable_data, 'auto_move_after_payment', True),
            send_email_on_payment=_get_bool(mutable_data, 'send_payment_email', True),
        )

    resp_data = _serialize_subscription_detail(updated_sub)
    _add_auto_move_info(resp_data, move_info)
    return Response(resp_data, status=200)


def _handle_subscription_detail_delete(request, sub, has_reimbursed):
    if not get_action_permissions(request, 'subscription_detail_DELETE'):
        return Response({'error': 'Non hai i permessi per eliminare questa iscrizione.'}, status=403)
    if has_reimbursed:
        return Response({'error': 'Non è possibile eliminare una iscrizione con quota, cauzione o servizi rimborsati.'},
                        status=400)
    if not request.user.has_perm('events.delete_subscription'):
        return Response({'error': 'Non hai i permessi per eliminare questa iscrizione.'}, status=403)

    related_transactions = Transaction.objects.filter(
        subscription=sub,
        type__in=[
            Transaction.TransactionType.SUBSCRIPTION,
            Transaction.TransactionType.CAUZIONE,
            Transaction.TransactionType.SERVICE,
        ],
    )
    for transaction_item in related_transactions:
        transaction_item.delete()
    sub.delete()
    return Response(status=200)


# Endpoint to edit/view/delete subscription in detail
@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def subscription_detail(request, pk):
    try:
        sub = Subscription.objects.get(pk=pk)
        if request.method == 'GET':
            if not get_action_permissions(request, 'subscription_detail_GET'):
                return Response({'error': 'Non hai i permessi per visualizzare questa iscrizione.'}, status=403)
            return Response(_serialize_subscription_detail(sub), status=200)

        if request.method == "PATCH":
            with transaction.atomic():
                sub = Subscription.objects.select_for_update().get(pk=pk)
                if SumUpRefund.objects.filter(subscription=sub, status='pending').exists():
                    return Response({'error': 'Un rimborso SumUp è in corso o ha esito incerto.'}, status=409)
                return _handle_subscription_detail_patch(request, sub, any(_subscription_reimbursement_flags(sub)))

        elif request.method == "DELETE":
            with transaction.atomic():
                sub = Subscription.objects.select_for_update().get(pk=pk)
                if SumUpRefund.objects.filter(subscription=sub).exists():
                    return Response({'error': 'Non è possibile eliminare un’iscrizione con rimborsi SumUp.'}, status=409)
                return _handle_subscription_detail_delete(request, sub, any(_subscription_reimbursement_flags(sub)))
        else:
            return Response("Metodo non consentito", status=405)
    except Subscription.DoesNotExist:
        return Response({'error': "L'iscrizione non esiste"}, status=404)
    except ValidationError as e:
        return Response({'error': str(e)}, status=400)
    except ObjectDoesNotExist as e:
        return Response({'error': str(e)}, status=400)
    except PermissionDenied as e:
        return Response({'error': str(e)}, status=403)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def move_subscriptions(request):
    if not get_action_permissions(request, 'move_subscriptions_POST'):
        return Response({'error': 'Non hai i permessi per spostare iscrizioni.'}, status=403)
    try:
        # Extract data from the request
        subscription_ids = request.data.get('subscriptionIds', [])
        target_list_id = request.data.get('targetListId')
        target_event_id = request.data.get('targetEventId') or request.data.get('eventId')

        if not subscription_ids or not target_list_id:
            return Response({'error': "ID iscrizioni o ID lista di destinazione mancanti"}, status=400)

        # Fetch the target list and validate its existence
        try:
            target_list = EventList.objects.get(id=target_list_id)
        except EventList.DoesNotExist:
            return Response({'error': "Lista di destinazione inesistente"}, status=400)

        # Fetch the subscriptions to be moved
        subscriptions = (Subscription.objects
                                  .select_related('profile', 'event')
                                  .filter(id__in=subscription_ids))

        if subscriptions.count() != len(subscription_ids):
            return Response({'error': "Alcune iscrizioni selezionate non esistono più"}, status=400)

        # If target_event_id is missing (older clients), infer it from subscriptions when possible
        if not target_event_id:
            distinct_event_ids = list(subscriptions.values_list('event_id', flat=True).distinct())
            if len(distinct_event_ids) == 1:
                target_event_id = distinct_event_ids[0]
            else:
                return Response({'error': "ID evento di destinazione mancante"}, status=400)

        try:
            target_event = Event.objects.get(id=target_event_id)
        except Event.DoesNotExist:
            return Response({'error': "Evento di destinazione inesistente"}, status=400)

        # Ensure the target list belongs to the target event (Many-to-Many aware)
        if not target_list.events.filter(id=target_event.id).exists():
            return Response({'error': "La lista selezionata non appartiene all'evento indicato"}, status=400)

        # Sections only exist inside a coordination event: no moves across events into or out of one
        if any(sub.event_id != target_event.id and (target_event.is_coordination or sub.event.is_coordination)
               for sub in subscriptions):
            return Response({'error': "Non è possibile spostare iscrizioni da o verso un evento di coordinamento"},
                            status=400)

        # Lista Unica cap: count only subscriptions entering the section Main Lists from outside them
        if target_list.is_main_list and target_list.section and target_event.lista_unica_full_after(
                sum(1 for sub in subscriptions if not _is_section_main_list(sub.list))):
            return Response({'error': LISTA_UNICA_FULL_ERROR}, status=400)

        # Check if moving the subscriptions would exceed the target list's capacity
        current_count = Subscription.objects.filter(list=target_list, event=target_event).count()
        if target_list.capacity > 0 and current_count + len(subscription_ids) > target_list.capacity:
            return Response(
                {'error': "Numero di iscrizioni in eccesso per la capacità libera nella lista di destinazione"},
                status=400)

        # Update the list for each subscription
        with transaction.atomic():
            for subscription in subscriptions:
                # Ensure unique constraint won't be violated when switching event
                if subscription.profile_id and Subscription.objects.filter(
                        profile_id=subscription.profile_id,
                        event=target_event
                ).exclude(pk=subscription.pk).exists():
                    raise ValidationError(
                        f"{subscription.profile} è già iscritto all'evento {target_event.name}")

                if subscription.external_name and Subscription.objects.filter(
                        external_name=subscription.external_name,
                        event=target_event
                ).exclude(pk=subscription.pk).exists():
                    raise ValidationError(
                        f"{subscription.external_name} è già registrato all'evento {target_event.name}")

                if subscription.event_id != target_event.id:
                    _reset_whatsapp_link_sent(subscription)
                subscription.list = target_list
                subscription.event = target_event
                if target_list.section:
                    subscription.section = target_list.section
                subscription.save(update_fields=['list', 'event', 'additional_data', 'section'])

                # Re-sync payment transactions to reflect the new event economics
                quota_tx = Transaction.objects.filter(
                    subscription=subscription,
                    type=Transaction.TransactionType.SUBSCRIPTION
                ).order_by('-id').first()
                cauzione_tx = Transaction.objects.filter(
                    subscription=subscription,
                    type=Transaction.TransactionType.CAUZIONE
                ).order_by('-id').first()

                quota_status = 'paid' if quota_tx else 'pending'
                cauzione_status = 'paid' if cauzione_tx else 'pending'
                account_id = quota_tx.account_id if quota_tx else (cauzione_tx.account_id if cauzione_tx else None)

                _handle_payment_status(
                    subscription=subscription,
                    account_id=account_id,
                    quota_status=quota_status,
                    deposit_status=cauzione_status,
                    services_status='paid' if Transaction.objects.filter(subscription=subscription,
                                                                         type=Transaction.TransactionType.SERVICE).exists() else 'pending',
                    executor=request.user,
                    allow_delete=False,
                    auto_move_on_payment=False,
                    send_email_on_payment=False,
                    send_whatsapp=False,
                )

                # Sent after commit, so a failure later in the batch (rollback) sends nothing
                transaction.on_commit(lambda s=subscription: _maybe_send_whatsapp_link_email(s))

        return Response({'message': "Iscrizioni spostate con successo"}, status=200)
    except ValidationError as e:
        return Response({'error': str(e)}, status=400)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def generate_liberatorie_pdf(request):
    def english_date(dt):
        if not dt:
            return "N/A"
        return format_date(dt, format='d MMMM yyyy', locale='en')

    def display_na(value):
        # reportlab Paragraph parses markup: escape user-supplied values
        return xml_escape(str(value)) if value not in [None, '', [], {}] else 'N/A'

    event_id = request.data.get('event_id')
    subscription_ids = request.data.get('subscription_ids', [])

    if not event_id or not subscription_ids:
        return Response({'error': 'Event ID and Subscription IDs are required.'}, status=400)

    is_board = request.user.groups.filter(name='Board').exists()
    is_lead_organizer = (
        hasattr(request.user, 'profile') and
        EventOrganizer.objects.filter(event_id=event_id, profile=request.user.profile, is_lead=True).exists()
    )
    if not (is_board or is_lead_organizer):
        return Response({'error': 'Non hai i permessi per generare liberatorie.'}, status=403)
    try:
        event = Event.objects.get(pk=event_id)
        subscriptions = Subscription.objects.filter(id__in=subscription_ids, event=event)

        if subscriptions.count() != len(subscription_ids):
            return Response({'error': 'Alcune iscrizioni non appartengono a questo evento o non esistono.'}, status=400)

        # Build profile data list, handling external subscriptions (profile=None).
        profiles_data = []
        for sub in subscriptions:
            if sub.profile is not None:
                profiles_data.append(LiberatoriaProfileSerializer(sub.profile).data)
            else:
                # External subscription: build partial data from available external fields.
                first_name = sub.external_first_name or ''
                last_name = sub.external_last_name or ''
                if not first_name and not last_name and sub.external_name:
                    parts = sub.external_name.split(None, 1)
                    first_name = parts[0] if parts else ''
                    last_name = parts[1] if len(parts) > 1 else ''
                profiles_data.append({
                    'name': first_name,
                    'surname': last_name,
                    'address': '',
                    'esncard_number': '',
                    'document_number': '',
                    'document_expiry': '',
                    'date_of_birth': '',
                    'place_of_birth': '',
                    'phone': sub.external_whatsapp_number or '',
                    'email': '',
                    'matricola': '',
                    'codice_persona': '',
                })

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4,
                                rightMargin=1 * cm, leftMargin=1 * cm,
                                topMargin=1 * cm, bottomMargin=1 * cm,
                                **build_pdf_metadata(title=f"Liberatorie - {event.name}"))
        story = []
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name='Justify', alignment=0))  # 0 for Left alignment (1 for Center)

        # --- ESN Logo ---
        logo_path = 'static/esnpolimi-logo.png'
        try:
            scale = 0.2
            orig_width, orig_height = 600, 334
            width = orig_width * scale * 0.0352778  # convert px to cm (1 px ≈ 0.0352778 cm)
            height = orig_height * scale * 0.0352778

            logo = Image(logo_path, width=width * cm, height=height * cm)
            logo.hAlign = 'CENTER'
        except (OSError, IOError):
            logo = None

        # Calculate age limit date (18 years before event)
        age_limit_date = event.date - timedelta(days=18 * 365.25)

        for profile_data in profiles_data:
            if logo:
                story.append(logo)
                story.append(Spacer(1, 1 * cm))

            # Build phone with prefix if available
            phone_combined = (profile_data.get('phone') or '').strip()
            if not phone_combined:
                pn = (profile_data.get('phone_number') or profile_data.get('phone') or '').strip()
                pp = (profile_data.get('phone_prefix') or '').strip()
                if pn and pp and not pn.startswith(pp):
                    phone_combined = f"{pp} {pn}"
                else:
                    phone_combined = pn

            # --- Personal Details ---
            details = f"""
            <b>Nome/Name:</b> {display_na(profile_data.get('name'))}<br/>
            <b>Cognome/Surname:</b> {display_na(profile_data.get('surname'))}<br/>
            <b>Indirizzo/Address:</b> {display_na(profile_data.get('address'))}<br/>
            <b>ESNcard N°:</b> {display_na(profile_data.get('esncard_number'))}<br/>
            <b>ID/Passport N°:</b> {display_na(profile_data.get('document_number'))}<br/>
            <b>Data di scadenza/Expiration date:</b> {display_na(profile_data.get('document_expiry'))}<br/>
            <b>Data e Luogo di nascita/Date and Place of birth:</b> {display_na(profile_data.get('date_of_birth'))} - {display_na(profile_data.get('place_of_birth'))}<br/>
            <b>Telefono/Telephone:</b> {display_na(phone_combined)}<br/>
            <b>E-mail:</b> {display_na(profile_data.get('email'))}<br/>
            <b>Matricola/Enrollment Number:</b> {display_na(profile_data.get('matricola'))}<br/>
            <b>Codice Persona/Personal Code:</b> {display_na(profile_data.get('codice_persona'))}<br/>
            """
            story.append(Paragraph(details, styles['Normal']))
            story.append(Spacer(1, 1 * cm))

            # --- Waiver Text ---
            waiver_text_1 = f"""
            This release form must be read and signed at the bottom by the participant, on their own behalf and on behalf
            of the persons listed below, and by the legal representative if the participant is underage (born after
            <b>{english_date(age_limit_date)}</b>). By signing this release form, I confirm that I have fully and knowingly
            read and understood its contents and agree to comply with it. I acknowledge the risks connected with my
            participation in this travel package and its related activities.
            By signing this release form, I agree to release and hold harmless every person belonging to Erasmus Student
            Network Politecnico Milano and the organizers of the event <b>"{xml_escape(event.name)}" ({english_date(event.date)})</b>,
            collectively referred to as the event organizers, from any action, claim, legal or arbitration proceeding,
            including but not limited to those relating to the risk of injury during the activities and the risk of loss
            of personal belongings due to theft or any other reason. Before registering for this travel package, I will
            personally verify the rules and provisions that allow me to take part in the trip. By signing this release
            form, I also grant the event organizers my full authorization to use photographs, filmed material, television,
            radio, video recordings and any other known or unknown means of communication relating to the trip, regardless
            of who produced them, and to use them at their discretion for any form of advertising, promotion, announcement,
            exchange project or commercial purpose, without requesting any reimbursement or compensation.
            """
            story.append(Paragraph(waiver_text_1, styles['Justify']))
            story.append(Spacer(1, 1 * cm))
            story.append(Paragraph("Firma/Signature _______________________________", styles['Normal']))
            story.append(Spacer(1, 1 * cm))

            privacy_text = """
            <b>PRIVACY INFORMATION PURSUANT TO LAW 675/96</b><br/>
            ESN Politecnico Milano informs you that Law 675/96 protects individuals with regard to the processing of
            personal data. Under this law, the processing of your data may only be carried out with your written consent.
            The processing will be carried out mainly by computer systems and, in accordance with privacy legislation,
            will follow the principles of fairness, transparency and lawfulness in order to protect the confidentiality
            of your data and your related rights. Providing your data is not mandatory except for purposes connected with
            current bookings. In any case, you may exercise the rights recognized by Article 13 of the above-mentioned law,
            including the right at any time to verify the existence of your data in paper and electronic archives, the
            criteria and purposes of its processing, and to request its verification, deletion, update or objection to its use.
            The data controller is ESN Politecnico Milano, Via Bonardi 3, 20133, Milan. Having received the information
            required under Article 10 of Law 675/96, I consent to the processing of my personal data by ESN Politecnico Milano.<br/><br/>
            Consent: YES NO<br/><br/>
            Firma/Signature______________________
            """
            story.append(Paragraph(privacy_text, styles['Justify']))
            story.append(PageBreak())

        doc.build(story)
        buffer.seek(0)
        response = HttpResponse(buffer, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="ESNPolimi_Liberatoria_{event.name}.pdf"'
        return response

    except Event.DoesNotExist:
        return Response({'error': "Event not found"}, status=404)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def printable_liberatorie(request, event_id):
    """
    Returns all subscriptions for the event with a paid quota (status_quota == 'paid').
    Optional query param: list=<list_id> to filter by list.
    """
    is_board = request.user.groups.filter(name='Board').exists()
    is_lead_organizer = (
        hasattr(request.user, 'profile') and
        EventOrganizer.objects.filter(event_id=event_id, profile=request.user.profile, is_lead=True).exists()
    )
    if not (is_board or is_lead_organizer):
        return Response({'error': 'Non hai i permessi per visualizzare le liberatorie.'}, status=403)
    try:
        event = Event.objects.get(pk=event_id)
        list_id = request.GET.get('list')

        # Find subscriptions that have a 'SUBSCRIPTION' type transaction and no 'RIMBORSO_QUOTA' transaction
        subs_with_paid_quota = Subscription.objects.filter(
            event=event,
            transaction__type=Transaction.TransactionType.SUBSCRIPTION
        ).exclude(
            transaction__type=Transaction.TransactionType.RIMBORSO_QUOTA
        ).distinct()

        if list_id:
            subs_with_paid_quota = subs_with_paid_quota.filter(list_id=list_id)

        serializer = PrintableLiberatoriaSerializer(subs_with_paid_quota, many=True)
        data = serializer.data
        _combine_prefix_numbers(data)  # merge prefixes into numbers
        return Response(data, status=200)

    except Event.DoesNotExist:
        return Response({'error': "L'evento non esiste"}, status=404)
# --- SumUp helpers ---
_SUMUP_TOKEN_CACHE = {"token": None, "expires_at": 0}
SUPERSEDED_SUMUP_CHECKOUT_IDS_KEY = "superseded_sumup_checkout_ids"


def get_sumup_api_base_url():
    base_url = (getattr(settings, "SUMUP_API_BASE_URL", "") or "").strip().rstrip("/")
    return base_url or "https://api.sumup.com"


# NOTE (SumUp / Cloudflare debug):
# You may see in the browser devtools a POST like:
# https://api.sumup.com/cdn-cgi/challenge-platform/...  (status: (canceled) / NS_BINDING_ABORTED)
# This is a Cloudflare anti‑bot / challenge script injected by SumUp.
# The browser marks it aborted when the iframe/widget finishes or unloads early.
# It is NOT an application error and requires no backend handling.
# Safe to ignore; it does not affect payment confirmation logic (_process_sumup_checkout / webhook).
def get_sumup_access_token():
    """
    Return a configured API key or cache an OAuth access token.
    API keys avoid OAuth scope configuration for environments that support them.
    """
    api_key = getattr(settings, "SUMUP_API_KEY", "")
    if api_key:
        return api_key

    now = time.time()
    if _SUMUP_TOKEN_CACHE["token"] and _SUMUP_TOKEN_CACHE["expires_at"] > now + 30:
        return _SUMUP_TOKEN_CACHE["token"]

    r = requests.post(
        f"{get_sumup_api_base_url()}/token",
        data={
            "grant_type": "client_credentials",
            "client_id": settings.SUMUP_CLIENT_ID,
            "client_secret": settings.SUMUP_CLIENT_SECRET,
            "scope": "payments",
        },
        timeout=15,
    )
    r.raise_for_status()
    token_data = r.json()
    access_token = token_data["access_token"]
    expires_in = token_data.get("expires_in", 300)
    _SUMUP_TOKEN_CACHE["token"] = access_token
    _SUMUP_TOKEN_CACHE["expires_at"] = now + expires_in
    return access_token


def create_sumup_checkout(subscription, total_amount, currency="EUR"):
    """
    Create checkout (widget flow only). No return/cancel URLs, no hosted redirect.
    """

    def _sumup_destination_fields():
        """
        Prefer merchant_code if configured, else fallback to pay_to_email.
        Raises if neither is set to avoid INVALID pay_to_email or merchant_code errors.
        """
        merchant_code = settings.SUMUP_MERCHANT_CODE
        pay_to_email = settings.SUMUP_PAY_TO_EMAIL
        if merchant_code:
            return {"merchant_code": merchant_code}
        if pay_to_email:
            return {"pay_to_email": pay_to_email}
        raise RuntimeError("SumUp not configured: set SUMUP_MERCHANT_CODE or SUMUP_PAY_TO_EMAIL")

    def _sumup_headers():
        access_token = get_sumup_access_token()  # fetch dynamically
        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }

    if subscription.profile:
        payer_label = f"{subscription.profile.name} {subscription.profile.surname}"
    elif subscription.external_name:
        payer_label = subscription.external_name
    else:
        payer_label = "Partecipante"

    payload = {
        "checkout_reference": f"{subscription.pk}-{uuid.uuid4().hex[:8]}",
        "amount": float(total_amount),
        "currency": currency,
        "description": f"Subscription {subscription.event.name} (ID {subscription.event.id}) - {payer_label} - SUB#{subscription.pk}",
    }
    payload.update(_sumup_destination_fields())
    headers = _sumup_headers()
    r = requests.post(
        f"{get_sumup_api_base_url()}/v0.1/checkouts",
        json=payload,
        headers=headers,
        timeout=15,
    )
    if r.status_code >= 300:
        raise RuntimeError(f"SumUp error {r.status_code}: {r.text}")
    data = r.json()
    checkout_id = data.get("id") or data.get("checkout_reference")
    if not checkout_id:
        raise RuntimeError("SumUp response missing checkout id")
    return checkout_id, None  # second value retained for backward compatibility


def _ensure_sumup_transactions(subscription):
    """
    Idempotently create quota/deposit/services if paid remotely. Uses unified helpers.
    Also moves subscription out of non-ML/WL if payment succeeds and space exists.
    """
    try:
        with transaction.atomic():
            subscription = Subscription.objects.select_for_update().select_related('event').get(pk=subscription.pk)
            event_obj = subscription.event
            cost = Decimal(event_obj.cost or 0)
            deposit = Decimal(event_obj.deposit or 0)
            services_total = _services_total(subscription.selected_services or [])
            if cost <= 0 and deposit <= 0 and services_total <= 0:
                return

            quota_paid = cost <= 0 or Transaction.objects.filter(
                subscription=subscription, type=Transaction.TransactionType.SUBSCRIPTION,
            ).exists()
            deposit_paid = deposit <= 0 or Transaction.objects.filter(
                subscription=subscription, type=Transaction.TransactionType.CAUZIONE,
            ).exists()
            services_paid = services_total <= 0 or Transaction.objects.filter(
                subscription=subscription, type=Transaction.TransactionType.SERVICE,
            ).exists()

            account = Account.objects.select_for_update().filter(name="SumUp").first()
            existing_ids = set(Transaction.objects.filter(subscription=subscription).values_list('id', flat=True))
            _handle_payment_status(
                subscription=subscription,
                account_id=account.id if account else None,
                quota_status='paid' if (cost > 0 and not quota_paid) else 'pending',
                deposit_status='paid' if (deposit > 0 and not deposit_paid) else 'pending',
                services_status='paid' if (services_total > 0 and not services_paid) else 'pending',
                executor=None,
                allow_delete=False,
                auto_move_on_payment=True,
                send_email_on_payment=True,
            )
            if subscription.sumup_transaction_id and account:
                for payment in Transaction.objects.filter(
                    subscription=subscription,
                    account=account,
                    type__in=[
                        Transaction.TransactionType.SUBSCRIPTION,
                        Transaction.TransactionType.CAUZIONE,
                        Transaction.TransactionType.SERVICE,
                    ],
                ).exclude(id__in=existing_ids):
                    Transaction.objects.filter(pk=payment.pk).update(
                        sumup_transaction_id=subscription.sumup_transaction_id,
                        sumup_original_amount=payment.amount,
                        sumup_original_type=payment.type,
                    )

    except Exception as e:
        logger.exception(f"Failed _ensure_sumup_transactions for sub {subscription.pk}")


def _process_sumup_checkout(subscription, card_token):
    """
    Lightweight, idempotent confirmation.
      - Always GET first.
      - If already PAID/FAILED/CANCELED -> act & return.
      - If still open/pending and a card_token is supplied (rare race) -> single PUT then confirm.
      - If no token and still pending -> return PENDING (webhook / later retry can finalize).
    """
    if not subscription.sumup_checkout_id:
        return 'ERROR', {'error': 'Missing checkout id'}
    checkout_id = subscription.sumup_checkout_id
    try:
        access_token = get_sumup_access_token()

        def fetch():
            r = requests.get(
                f"{get_sumup_api_base_url()}/v0.1/checkouts/{checkout_id}",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=12
            )
            if r.status_code != 200:
                print(f"[SUMUP] Fetch {checkout_id} status={r.status_code}")
                logger.debug(f"[SUMUP] Fetch {checkout_id} status={r.status_code}")
                return None, r.status_code
            return r.json(), 200

        def interpret(data):
            rs = (data.get("status") or "").upper()
            txs = data.get("transactions") or []
            success = rs == 'PAID' or any((t.get('status') or '').upper() == 'SUCCESSFUL' for t in txs)
            failed = rs in ('FAILED', 'CANCELED', 'EXPIRED')
            return rs, success, failed, txs

        # First fetch
        data, code = fetch()
        if data:
            rs, success, failed, txs = interpret(data)
            if success:
                successful_tx = next((t for t in txs if (t.get("status") or "").upper() == "SUCCESSFUL"), None)
                if successful_tx and not subscription.sumup_transaction_id:
                    subscription.sumup_transaction_id = successful_tx.get("id")
                    subscription.save(update_fields=["sumup_transaction_id"])
                _ensure_sumup_transactions(subscription)
                return 'PAID', {'status': rs, 'transaction_id': subscription.sumup_transaction_id}
            if failed:
                ad = subscription.additional_data or {}
                if not ad.get('payment_failed'):
                    ad['payment_failed'] = True
                    subscription.additional_data = ad
                    subscription.save(update_fields=['additional_data'])
                return rs, {'status': rs}
            # Still open -> maybe proceed to PUT if token present
        else:
            rs = None

        if card_token:
            put_payload = {"payment_type": "card", "card": {"token": card_token}}
            r_put = requests.put(
                f"{get_sumup_api_base_url()}/v0.1/checkouts/{checkout_id}",
                json=put_payload,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                timeout=25
            )
            if r_put.status_code not in (200, 202, 409):
                return 'ERROR', {"error": f"Process response {r_put.status_code}"}
            # 409 means already processed by widget; continue

            time.sleep(0.4)  # short settle
            data2, _ = fetch()
            if data2:
                rs2, success2, failed2, txs2 = interpret(data2)
                if success2:
                    successful_tx = next((t for t in txs2 if (t.get("status") or "").upper() == "SUCCESSFUL"), None)
                    if successful_tx and not subscription.sumup_transaction_id:
                        subscription.sumup_transaction_id = successful_tx.get("id")
                        subscription.save(update_fields=["sumup_transaction_id"])
                    _ensure_sumup_transactions(subscription)
                    return 'PAID', {'status': rs2, 'transaction_id': subscription.sumup_transaction_id}
                if failed2:
                    ad = subscription.additional_data or {}
                    if not ad.get('payment_failed'):
                        ad['payment_failed'] = True
                        subscription.additional_data = ad
                        subscription.save(update_fields=['additional_data'])
                    return rs2, {'status': rs2}
                return 'PENDING', {'status': rs2}
            return 'PENDING', {'status': 'UNKNOWN_AFTER_PUT'}

        # No token supplied & still pending
        return 'PENDING', {'status': rs or 'PENDING'}

    except Exception as e:
        print(f"[SUMUP] Exception in _process_sumup_checkout: {e}")
        logger.exception("[SUMUP] Exception in _process_sumup_checkout")
        return 'ERROR', {"error": str(e)}


def _inspect_sumup_checkout(checkout_id, expected_amount=None):
    """
    Inspect remote SumUp checkout state.
    Returns (state, payload_or_none) where state is one of:
      'PAID', 'PENDING', 'FAILED', 'CANCELED', 'EXPIRED', 'STALE', 'NOT_FOUND', 'ERROR'
    """
    try:
        access_token = get_sumup_access_token()
        r = requests.get(
            f"{get_sumup_api_base_url()}/v0.1/checkouts/{checkout_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=12,
        )
    except Exception as e:
        logger.warning(f"[SUMUP] Inspect checkout {checkout_id} request failed: {e}")
        return 'ERROR', {'error': str(e)}

    if r.status_code in (404, 410):
        return 'NOT_FOUND', None
    if r.status_code != 200:
        logger.warning(f"[SUMUP] Inspect checkout {checkout_id} returned status={r.status_code}")
        return 'ERROR', {'status_code': r.status_code}

    data = r.json() or {}
    rs = (data.get("status") or "").upper()
    txs = data.get("transactions") or []
    if rs == 'PAID' or any((t.get('status') or '').upper() == 'SUCCESSFUL' for t in txs):
        return 'PAID', data
    if rs in ('FAILED', 'CANCELED', 'EXPIRED'):
        return rs, data

    valid_until = data.get("valid_until")
    if valid_until:
        parsed_valid_until = parse_datetime(str(valid_until))
        if parsed_valid_until is not None:
            if timezone.is_naive(parsed_valid_until):
                parsed_valid_until = timezone.make_aware(parsed_valid_until, timezone.utc)
            if parsed_valid_until <= timezone.now():
                return 'EXPIRED', data

    if expected_amount is not None and data.get("amount") is not None:
        try:
            if Decimal(str(data.get("amount"))) != Decimal(str(expected_amount)):
                return 'STALE', data
        except Exception:
            pass

    return 'PENDING', data


def _deactivate_sumup_checkout(checkout_id):
    """Deactivate a superseded SumUp checkout, returning whether SumUp confirmed it."""
    if not checkout_id:
        return False
    try:
        access_token = get_sumup_access_token()
        response = requests.delete(
            f"{get_sumup_api_base_url()}/v0.1/checkouts/{checkout_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
    except Exception:
        logger.exception(f"[SUMUP] Failed to deactivate checkout {checkout_id}")
        return False
    if not 200 <= response.status_code < 300:
        logger.warning(
            f"[SUMUP] Deactivate checkout {checkout_id} returned status={response.status_code}"
        )
        return False
    return True


# --- End SumUp helpers ---

# --- Form and Payment views ---
@api_view(['GET'])
def event_form_view(_, event_id):
    """
    Public endpoint to retrieve event form configuration for the event form page.
    (Profile columns removed: profile data no longer handled client-side.)
    """
    try:
        event = Event.objects.get(pk=event_id)
        if not event.enable_form:
            return Response({'error': 'Form not enabled for this event.'}, status=404)
        return Response({
            'id': event.id,
            'status': event.status,
            'name': event.name,
            'date': event.date,
            'cost': event.cost,
            'deposit': event.deposit,
            'services': event.services,
            'form_fields': event.form_fields,
            'is_form_open': event.is_form_open,
            'form_programmed_open_time': event.form_programmed_open_time,
            'allow_online_payment': event.allow_online_payment,
            'is_allow_external': event.is_allow_external,
            'form_note': event.form_note,
            'is_coordination': event.is_coordination,
            'sections': [{'code': code, 'label': Section(code).label} for code in event_sections(event)],
        }, status=200)
    except Event.DoesNotExist:
        return Response({'error': "Event not found"}, status=404)


@api_view(['GET'])
def event_form_status(_, event_id):
    """
    Public endpoint to check if the event is full.
    Also checks for the status of the SumUp account.
    NOW: primary gate is the Form List capacity (Form List).
    Legacy fields (main_list_full / waiting_list_full) still returned for backward compatibility.
    """
    try:
        sumup_account = Account.objects.filter(name="SumUp").first()
        event = Event.objects.get(pk=event_id)
        event_lists = EventList.objects.filter(events=event)
        main_list = event_lists.filter(is_main_list=True).first()
        waiting_list = event_lists.filter(is_waiting_list=True).first()
        form_list = event_lists.filter(name='Form List').first()

        def is_full(lst):
            if not lst:
                return True
            if lst.capacity == 0:
                return False  # unlimited
            return lst.subscriptions.count() >= lst.capacity

        sections_full = {}
        if event.is_coordination:
            section_lists = event_lists.filter(is_main_list=True, section__isnull=False)
            sections_full = {lst.section: is_full(lst) for lst in section_lists}
            main_list_full = all(sections_full.values()) if sections_full else True
        else:
            main_list_full = is_full(main_list)
        waiting_list_full = is_full(waiting_list)
        form_list_full = is_full(form_list)

        message = ""
        if main_list_full and waiting_list and waiting_list_full:
            message = "Main List and Waiting List are both full."
        elif main_list_full and waiting_list:
            message = "Main List is full. You may be assigned to the Waiting List if places will be available."

        form_message = ""
        if form_list_full:
            form_message = "The Form List is full. No further online subscriptions are possible."
        # Lista Unica cap reached: the whole coordination event is full, so the form closes
        lista_unica_full = event.lista_unica_full
        if lista_unica_full:
            form_list_full = True
            form_message = LISTA_UNICA_FULL_FORM_MESSAGE

        return Response({
            "account_status": sumup_account.status,
            "main_list_full": main_list_full,
            "waiting_list_full": waiting_list_full,
            "message": message,
            "form_list_full": form_list_full,
            "form_list_capacity": getattr(form_list, 'capacity', None),
            "form_list_subscriptions": form_list.subscriptions.count() if form_list else 0,
            "form_message": form_message,
            "sections_full": sections_full,
            "lista_unica_full": lista_unica_full,
        }, status=200)
    except Event.DoesNotExist:
        return Response({"error": "Event not found"}, status=404)


def _resolve_form_submitter(event, email, request_data):
    """Returns (profile, external_fields, error_response). external_fields is {} when a profile is found."""
    try:
        profile = Profile.objects.get(email=email)
        if not profile_email_verified(profile):
            return None, {}, Response(
                {'error': 'Il profilo deve avere una email verificata prima di iscriversi a un evento.'},
                status=403
            )
        return profile, {}, None
    except Profile.DoesNotExist:
        if not event.is_allow_external:
            return None, {}, Response({"error": "Profilo non trovato"}, status=404)

        external_first_name = request_data.get('external_first_name', '').strip()
        external_last_name = request_data.get('external_last_name', '').strip()
        external_has_esncard = _get_bool(request_data, 'external_has_esncard', False)
        external_esncard_number = request_data.get('external_esncard_number', '').strip() if external_has_esncard else None
        external_whatsapp_number = request_data.get('external_whatsapp_number', '').strip()

        if not external_first_name or not external_last_name:
            return None, {}, Response({"error": "Nome e cognome sono obbligatori per utenti esterni"}, status=400)

        return None, {
            'external_name': f"{external_first_name} {external_last_name}",
            'external_first_name': external_first_name,
            'external_last_name': external_last_name,
            'external_has_esncard': external_has_esncard,
            'external_esncard_number': external_esncard_number,
            'external_whatsapp_number': external_whatsapp_number,
        }, None


def _get_esncard_status(profile):
    card = profile.latest_esncard
    if not card:
        return 'absent'
    return 'valid' if card.is_valid else 'expired'


def _check_duplicate_form_subscription(event, profile, external_name):
    if profile and Subscription.objects.filter(profile=profile, event=event).exists():
        return Response({"error": "Already subscribed to this event"}, status=400)
    if external_name and Subscription.objects.filter(external_name=external_name, event=event).exists():
        return Response({"error": "Already subscribed to this event as external"}, status=400)
    return None


def _apply_form_link_uploads(event, form_data, files):
    """Uploads any provided 'l' type form fields to Drive, returns (form_data, error_response)."""
    link_fields = [f['name'] for f in event.form_fields if f.get('type') == 'l']
    for fname in link_fields:
        uploaded = files.get(fname)
        if not uploaded:
            continue
        _validate_form_upload(uploaded)
        try:
            form_data[fname] = _upload_form_file_to_drive(uploaded, event.id, fname, event.name, event.date)
        except Exception as up_err:
            logger.error(f"Upload failed for field {fname}: {up_err}")
            return form_data, Response({"error": f"Upload failed for field {fname}"}, status=500)
    return form_data, None


def _assign_form_capacity_label(event, total_cost, section=None):
    """Subscriptions always land in the Form List; this only decides the online-payment checkout eligibility."""
    if not (event.allow_online_payment and total_cost > 0):
        return '', False
    main_list, waiting_list = _get_main_waiting_lists(event, section=section)
    if _list_has_space(main_list):
        return (main_list.name if event.is_coordination else "Main List"), False
    if _list_has_space(waiting_list):
        return "Waiting List", False
    return "Form List", True


def _create_form_payment_checkout(event, sub, total_cost, capacity_blocked):
    """Creates the SumUp checkout when eligible; returns a payment_error code or None."""
    if not (event.allow_online_payment and total_cost > 0 and not capacity_blocked):
        return None
    try:
        checkout_id, _ = create_sumup_checkout(sub, total_cost, currency="EUR")
        sub.sumup_checkout_id = checkout_id
        sub.save(update_fields=['sumup_checkout_id'])
        return None
    except Exception as e:
        print(f"[ERROR] Failed SumUp checkout for subscription {sub.pk}: {e}")
        logger.exception(f"Failed SumUp checkout for subscription {sub.pk}")
        return "online_payment_unavailable"


def _form_payment_blocked_by_esncard(event, profile, total_cost):
    return bool(
        event.allow_online_payment
        and total_cost > 0
        and profile
        and not event.is_allow_external
        and _get_esncard_status(profile) != 'valid'
    )


@api_view(['POST'])
def event_form_submit(request, event_id):
    """
    Public endpoint to submit event form.
    Expects JSON:
      {
        "email": "...",
        "form_data": {...},
        "form_notes": "..."
      }
    Behavior:
      - If email matches a Profile, subscription is tied to that profile.
      - Otherwise, if externals allowed, creates an external subscription (external_name = name + surname).
      - Validates only event form fields (no profile data anymore).
    """
    try:
        event = Event.objects.get(pk=event_id)
        form_data = _parse_json_dict_or_empty(request.data.get("form_data", {}) or {})
        form_notes = request.data.get("form_notes", "") or ""
        email = (request.data.get("email") or "").strip()
        raw_selected_services = _parse_selected_services(request.data.get("selected_services"))

        if not email:
            return Response({"error": "Missing email"}, status=400)
        try:
            validate_email(email)
        except Exception:
            return Response({"error": "Invalid email format"}, status=400)

        profile, external_fields, resolve_error = _resolve_form_submitter(event, email, request.data)
        if resolve_error:
            return resolve_error
        external_name = external_fields.get('external_name')
        external_first_name = external_fields.get('external_first_name')
        external_last_name = external_fields.get('external_last_name')
        external_has_esncard = external_fields.get('external_has_esncard', False)
        external_esncard_number = external_fields.get('external_esncard_number')
        external_whatsapp_number = external_fields.get('external_whatsapp_number')

        duplicate_error = _check_duplicate_form_subscription(event, profile, external_name)
        if duplicate_error:
            return duplicate_error

        if event.lista_unica_full:
            return Response({"error": "Event is full", "message": LISTA_UNICA_FULL_FORM_MESSAGE}, status=400)

        section = None
        if event.is_coordination:
            section = (request.data.get("section") or "").strip() or None
            if not section:
                return Response({"error": "Section is required"}, status=400)
            if section not in event_sections(event):
                return Response({"error": "Invalid section"}, status=400)

        # --- Handle file uploads for 'l' type fields BEFORE validation ---
        form_data, upload_error = _apply_form_link_uploads(event, form_data, request.FILES)
        if upload_error:
            return upload_error

        # Validate only form field data (now includes generated links)
        errors = validate_field_data(event.fields, form_data, 'form')
        if errors:
            return Response({"error": "Validation error", "fields": errors}, status=400)

        # Validate selected services
        normalized_selected, sel_errors = _build_selected_services(event, raw_selected_services)
        if sel_errors:
            return Response({"error": "Invalid selected services", "details": sel_errors}, status=400)

        # Determine form list (always use form list; capacity not enforced here)
        form_list = event.lists.filter(name='Form List').first()
        if not form_list:
            return Response({"error": "Form list not configured for this event"}, status=400)

        sub = Subscription.objects.create(
            profile=profile,
            external_name=external_name,
            event=event,
            list=form_list,  # assigned_list
            form_data=form_data,
            form_notes=form_notes,
            additional_data={'form_email': email},
            selected_services=normalized_selected,
            created_by_form=True,
            external_first_name=external_first_name,
            external_last_name=external_last_name,
            external_has_esncard=external_has_esncard,
            external_esncard_number=external_esncard_number,
            external_whatsapp_number=external_whatsapp_number,
            section=section,
        )

        total_cost = (event.cost or Decimal('0')) + (event.deposit or Decimal('0')) + _services_total(normalized_selected)

        # --- Capacity check (must happen before SumUp checkout creation) ---
        assigned_label, capacity_blocked = _assign_form_capacity_label(event, total_cost, section)

        # Free coordination events: nothing to pay, so place the subscriber right away
        # (section Main List, else Waiting List, else stays in the Form List)
        if event.is_coordination and total_cost <= 0:
            move_info = attempt_move_from_form_list(sub)
            if move_info and move_info.get('status') == 'moved' and event.notify_list:
                assigned_label = move_info.get('list') or ''

        # Do not create a remote checkout until ESNcard eligibility is known.
        payment_blocked = _form_payment_blocked_by_esncard(event, profile, total_cost)
        payment_error = None if payment_blocked else _create_form_payment_checkout(
            event, sub, total_cost, capacity_blocked
        )

        online_payment_required = bool(event.allow_online_payment and total_cost > 0 and not payment_error and not capacity_blocked)
        payment_required = online_payment_required or total_cost > 0

        _send_form_subscription_email(
            sub, 
            assigned_label, 
            online_payment_required, 
            payment_required, 
            capacity_blocked=capacity_blocked
        )

        return Response({
            "success": True,
            "subscription_id": sub.pk,
            "assigned_list": assigned_label,
            "payment_required": bool(event.allow_online_payment and total_cost > 0 and not payment_error),
            "checkout_id": sub.sumup_checkout_id,
            "payment_error": payment_error,
            "payment_blocked": payment_blocked,
            "payment_blocked_reason": "esncard_expired" if payment_blocked else None,
            "payment_blocked_message": (
                PAYMENT_ESNCARD_REQUIRED_MESSAGE
                if payment_blocked else ""
            ),
            "capacity_blocked": capacity_blocked,
            "access_token": _whatsapp_token(sub),
            "whatsapp_link_url": _whatsapp_access_url(sub) if _whatsapp_link_eligible(sub) else None,
        }, status=200)
    except Event.DoesNotExist:
        return Response({"error": "Event not found"}, status=404)
    except Exception as e:
        print(f"[ERROR] Event form submit error: {str(e)}")
        logger.exception("Event form submit error")
        return Response({"error": str(e)}, status=500)


@api_view(['GET'])
def subscription_payment_status(_, pk):
    """
    Simplified: derive status from local transactions / flags only (no remote sync each call).
    """
    try:
        sub = Subscription.objects.select_related('event').get(pk=pk)
    except Subscription.DoesNotExist:
        return Response({"error": "Subscription not found"}, status=404)

    from treasury.models import Transaction as T
    cost_needed = bool(sub.event.cost and Decimal(sub.event.cost) > 0)
    dep_needed = bool(sub.event.deposit and Decimal(sub.event.deposit) > 0)
    services_needed = _services_total(sub.selected_services or []) > 0

    quota_paid = cost_needed and T.objects.filter(subscription=sub, type=T.TransactionType.SUBSCRIPTION).exists()
    dep_paid = dep_needed and T.objects.filter(subscription=sub, type=T.TransactionType.CAUZIONE).exists()
    services_paid = services_needed and T.objects.filter(subscription=sub, type=T.TransactionType.SERVICE).exists()

    quota_status = 'paid' if quota_paid else ('pending' if cost_needed else 'n/a')
    deposit_status = 'paid' if dep_paid else ('pending' if dep_needed else 'n/a')
    services_status = 'paid' if services_paid else ('pending' if services_needed else 'n/a')

    if sub.additional_data.get('payment_failed'):
        overall = 'failed'
    elif not cost_needed and not dep_needed and not services_needed:
        overall = 'none'
    elif (not cost_needed or quota_paid) and (not dep_needed or dep_paid) and (not services_needed or services_paid):
        overall = 'paid'
    elif sub.sumup_checkout_id:
        overall = 'pending'
    else:
        overall = 'none'

    payment_required = cost_needed or dep_needed or services_needed
    esncard_payment_blocked = bool(
        sub.event.allow_online_payment
        and payment_required
        and not _subscription_payment_already_registered(sub)
        and sub.profile
        and not sub.event.is_allow_external
        and _get_esncard_status(sub.profile) != 'valid'
    )
    payment_blocked = bool(
        sub.event.allow_online_payment
        and payment_required
        and not _subscription_payment_already_registered(sub)
        and _is_payment_blocked_by_full_lists(sub)
    )
    blocked_reason = None
    blocked_message = ""
    if esncard_payment_blocked:
        blocked_reason = "esncard_expired"
        blocked_message = PAYMENT_ESNCARD_REQUIRED_MESSAGE
    elif payment_blocked:
        blocked_reason = "sold_out"
        blocked_message = PAYMENT_SOLD_OUT_MESSAGE

    return Response({
        "subscription_id": sub.pk,
        "overall_status": overall,
        "quota_status": quota_status,
        "deposit_status": deposit_status,
        "services_status": services_status,
        "sumup_checkout_id": sub.sumup_checkout_id,
        "sumup_transaction_id": sub.sumup_transaction_id,
        "payment_blocked": esncard_payment_blocked or payment_blocked,
        "payment_blocked_reason": blocked_reason,
        "payment_blocked_message": blocked_message,
    }, status=200)


def _paid_result_extras(sub, access_token):
    """Extra fields for the payment result page; the WhatsApp URL only goes to the token holder."""
    sub.refresh_from_db(fields=['list', 'additional_data'])
    extras = {"assigned_list": sub.list.name if sub.list and sub.event.notify_list else None,
              "is_main_list": bool(sub.list and sub.list.is_main_list)}
    if _check_whatsapp_token(sub, access_token) and _whatsapp_link_eligible(sub):
        extras["whatsapp_link_url"] = _whatsapp_access_url(sub)
    extras["whatsapp_enabled"] = _whatsapp_sharing_active(sub.event)
    return extras


@api_view(['GET'])
def subscription_whatsapp_link(request, pk):
    """
    Public endpoint behind the stable URL sent by email / QR: resolves to the event's *current* group link,
    so organizers can replace it at any time. Requires the per-subscription signed token.
    """
    try:
        sub = Subscription.objects.select_related('event', 'list').get(pk=pk)
    except (Subscription.DoesNotExist, ValueError):
        return Response({"error": "not_available"}, status=404)
    if not _check_whatsapp_token(sub, request.query_params.get('t')):
        return Response({"error": "not_available"}, status=404)
    link = _whatsapp_link_for(sub)
    if not link:
        return Response({"error": "not_available", "event_name": sub.event.name}, status=404)
    return Response({"whatsapp_group_link": link, "event_name": sub.event.name}, status=200)


@api_view(['POST'])
def subscription_process_payment(request, pk):
    """
    Finalize/confirm SumUp payment.
    Token is OPTIONAL (widget usually already charged). If omitted we just confirm & create transactions.
    """
    try:
        sub = Subscription.objects.select_related('event').get(pk=pk)
    except Subscription.DoesNotExist:
        return Response({"error": "Subscription not found"}, status=404)

    event = sub.event
    has_payable_amount = bool(
        Decimal(event.cost or 0) > 0
        or Decimal(event.deposit or 0) > 0
        or _services_total(sub.selected_services or []) > 0
    )

    # Parse token from request before entering the DB transaction (no DB access here).
    payload = request.data or {}
    widget_payload = payload.get('widget_payload') or {}

    candidates = [
        payload.get('token'),
        widget_payload.get('token'),
        widget_payload.get('id'),
        widget_payload.get('payment_token'),
    ]
    pi = widget_payload.get('paymentInstrument') or widget_payload.get('payment_instrument')
    if isinstance(pi, dict):
        candidates.append(pi.get('token') or pi.get('id'))
    card_obj = widget_payload.get('card')
    if isinstance(card_obj, dict):
        candidates.append(card_obj.get('token') or card_obj.get('id'))
    token = next((c for c in candidates if isinstance(c, str) and c.strip()), None)
    access_token = payload.get('t')

    with transaction.atomic():
        # Re-fetch the subscription under a row-level lock so concurrent requests
        # serialize here and the capacity re-check below is race-free.
        sub = Subscription.objects.select_related('event').select_for_update().get(pk=pk)
        event = sub.event

        if (
            event.allow_online_payment
            and has_payable_amount
            and sub.profile
            and not event.is_allow_external
            and not _subscription_payment_already_registered(sub)
            and _get_esncard_status(sub.profile) != 'valid'
        ):
            return Response({
                "status": "BLOCKED",
                "error": "esncard_expired",
                "message": PAYMENT_ESNCARD_REQUIRED_MESSAGE,
            }, status=403)

        should_block_payment = bool(
            event.allow_online_payment
            and has_payable_amount
            and not _subscription_payment_already_registered(sub)
            and _is_payment_blocked_by_full_lists(sub)
        )
        if should_block_payment:
            # Double check if the sumup checkout is actually already completed before blocking
            status_flag, remote = _process_sumup_checkout(sub, None)
            if status_flag == 'PAID':
                _ensure_sumup_transactions(sub)
                return Response(
                    {"status": status_flag, **remote, **_paid_result_extras(sub, access_token)},
                    status=200
                )

            return Response(
                {
                    "status": "BLOCKED",
                    "error": "sold_out",
                    "message": PAYMENT_SOLD_OUT_MESSAGE,
                },
                status=409,
            )

        # Proceed even if token is None
        status_flag, remote = _process_sumup_checkout(sub, token)

        if status_flag == 'PAID':
            _ensure_sumup_transactions(sub)
            remote = {**remote, **_paid_result_extras(sub, access_token)}

        return Response(
            {"status": status_flag, **remote},
            status=200 if status_flag not in ['ERROR'] else 500
        )


@api_view(["POST"])
def sumup_webhook(request):
    """
    Public webhook endpoint called by SumUp.
    Expected JSON may include: { "id": "...", "event_type": "...", "checkout_id": "...", ... }
    We fetch the checkout status once to confirm payment and then create local transactions.
    Always return 200 to acknowledge.
    """
    data = request.data or {}
    checkout_id = data.get("checkout_id") or data.get("id") or data.get("checkout")
    if not checkout_id:
        return Response({"status": "ignored", "reason": "missing_checkout_id"}, status=200)

    sub = Subscription.objects.filter(sumup_checkout_id=checkout_id).first()
    if not sub:
        for subscription_id, additional_data in Subscription.objects.values_list(
            "id", "additional_data"
        ).iterator(chunk_size=500):
            superseded_ids = (
                additional_data.get(SUPERSEDED_SUMUP_CHECKOUT_IDS_KEY, [])
                if isinstance(additional_data, dict) else []
            )
            if isinstance(superseded_ids, list) and checkout_id in superseded_ids:
                sub = Subscription.objects.filter(pk=subscription_id).first()
                break
    if not sub:
        return Response({"status": "ignored", "reason": "unknown_subscription"}, status=200)

    current_checkout = sub.sumup_checkout_id == checkout_id
    already_paid = _subscription_payment_already_registered(sub)

    try:
        access_token = get_sumup_access_token()
        r = requests.get(
            f"{get_sumup_api_base_url()}/v0.1/checkouts/{checkout_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=12
        )
        if r.status_code != 200:
            logger.warning(f"Webhook fetch failed {r.status_code} for checkout {checkout_id}")
            return Response({"status": "pending", "reason": "fetch_failed"}, status=200)
        payload = r.json()
        remote_status = (payload.get("status") or "").upper()
        txs = payload.get("transactions") or []
        success = remote_status == "PAID" or any((t.get("status") or "").upper() == "SUCCESSFUL" for t in txs)
        failed = remote_status in ("FAILED", "CANCELED", "EXPIRED")

        if success:
            # capture transaction id (first successful)
            successful_tx = next((t for t in txs if (t.get("status") or "").upper() == "SUCCESSFUL"), None)
            if successful_tx and not sub.sumup_transaction_id:
                sub.sumup_transaction_id = successful_tx.get("id")
                sub.save(update_fields=["sumup_transaction_id"])
            if not already_paid:
                _ensure_sumup_transactions(sub)
            return Response({"status": "paid"}, status=200)
        if failed:
            if current_checkout:
                ad = sub.additional_data or {}
                if not ad.get("payment_failed"):
                    ad["payment_failed"] = True
                    sub.additional_data = ad
                    sub.save(update_fields=["additional_data"])
            return Response({"status": "failed", "remote_status": remote_status}, status=200)
        return Response({"status": "pending", "remote_status": remote_status}, status=200)
    except Exception:
        logger.exception(f"Webhook exception for checkout {checkout_id}")
        return Response({"status": "error", "detail": "Webhook processing error."}, status=200)


def _user_can_manage_event_payment_links(user, event):
    """Allow superusers, Board members, event organizers, or users with event/subscription change perms."""
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if user.groups.filter(name__in=['Board', 'Board Members', 'BoardMember']).exists():
        return True
    profile = getattr(user, 'profile', None)
    if profile and EventOrganizer.objects.filter(event=event, profile=profile).exists():
        return True
    return user.has_perm(PERM_CHANGE_SUBSCRIPTION) or user.has_perm(PERM_CHANGE_EVENT)


def _reconcile_paid_remote_checkout(subscription_id, remote_data):
    """Persist remote SumUp completion locally when discovered during checkout inspection."""
    txs = (remote_data or {}).get('transactions') or []
    successful_tx = next((t for t in txs if (t.get('status') or '').upper() == 'SUCCESSFUL'), None)
    with transaction.atomic():
        locked_sub = (
            Subscription.objects
            .select_related('event', 'list', 'profile')
            .select_for_update()
            .get(pk=subscription_id)
        )
        if successful_tx and not locked_sub.sumup_transaction_id:
            locked_sub.sumup_transaction_id = successful_tx.get('id')
            locked_sub.save(update_fields=['sumup_transaction_id'])
        _ensure_sumup_transactions(locked_sub)


def _ensure_active_checkout_for_resend(sub, amount_due, force_new=False):
    """
    Verify existing checkout (if any) and create a new SumUp checkout if missing,
    expired/failed/stale, or when force_new=True.
    Returns (ok, updated_sub_or_None, created_new_bool, error_payload_or_None, error_status).
    """
    ad = sub.additional_data or {}
    payment_failed_locally = bool(ad.get('payment_failed'))
    need_new_checkout = not bool(sub.sumup_checkout_id)
    deactivate_old_id = None

    if sub.sumup_checkout_id:
        remote_state, remote_data = _inspect_sumup_checkout(sub.sumup_checkout_id, expected_amount=amount_due)
        if remote_state == 'PAID':
            _reconcile_paid_remote_checkout(sub.pk, remote_data)
            return False, None, False, {
                'error': "Il pagamento online risulta già completato su SumUp. Lo stato è stato aggiornato.",
                'code': 'already_paid',
                'already_paid': True,
            }, 400
        if remote_state == 'ERROR':
            return False, None, False, {
                'error': "Impossibile verificare lo stato del pagamento su SumUp. Riprova più tardi.",
                'code': 'sumup_error',
            }, 502
        if remote_state in ('FAILED', 'CANCELED', 'EXPIRED', 'STALE', 'NOT_FOUND') or payment_failed_locally:
            need_new_checkout = True
        elif force_new:
            need_new_checkout = True
        if need_new_checkout and remote_state in ('PENDING', 'STALE'):
            deactivate_old_id = sub.sumup_checkout_id

    if not need_new_checkout and sub.sumup_checkout_id:
        with transaction.atomic():
            locked_sub = (
                Subscription.objects
                .select_related('event', 'list', 'profile')
                .select_for_update()
                .get(pk=sub.pk)
            )
            if _subscription_payment_already_registered(locked_sub) or locked_sub.sumup_transaction_id is not None:
                return False, None, False, {
                    'error': "L'iscrizione risulta già pagata.",
                    'code': 'already_paid',
                    'already_paid': True,
                }, 400
            locked_amount_due = _subscription_unpaid_total(locked_sub)
            if locked_amount_due == amount_due:
                return True, locked_sub, False, None, 200
            sub = locked_sub
            amount_due = locked_amount_due
            need_new_checkout = True
            deactivate_old_id = locked_sub.sumup_checkout_id

    if deactivate_old_id and not _deactivate_sumup_checkout(deactivate_old_id):
        return False, None, False, {
            'error': "Impossibile disattivare il link SumUp precedente. Nessun nuovo link è stato creato.",
            'code': 'sumup_deactivate_error',
        }, 502

    with transaction.atomic():
        locked_sub = (
            Subscription.objects
            .select_related('event', 'list', 'profile')
            .select_for_update()
            .get(pk=sub.pk)
        )
        if locked_sub.sumup_checkout_id != sub.sumup_checkout_id:
            return False, None, False, {
                'error': "Il link di pagamento è cambiato durante l'operazione. Riprova.",
                'code': 'checkout_changed',
            }, 409
        if _subscription_payment_already_registered(locked_sub) or locked_sub.sumup_transaction_id is not None:
            return False, None, False, {
                'error': "L'iscrizione risulta già pagata.",
                'code': 'already_paid',
                'already_paid': True,
            }, 400
        locked_amount_due = _subscription_unpaid_total(locked_sub)
        if locked_amount_due <= 0:
            return False, None, False, {
                'error': "Nessun importo da pagare per questa iscrizione.",
                'code': 'no_amount_due',
            }, 400
        # Hold the subscription lock while creating so payment edits cannot stale the checkout amount.
        try:
            new_checkout_id, _ = create_sumup_checkout(
                locked_sub, locked_amount_due, currency="EUR"
            )
        except Exception as e:
            logger.exception(f"Failed creating new SumUp checkout for subscription {locked_sub.pk}: {e}")
            return False, None, False, {
                'error': "Errore durante la creazione del nuovo link di pagamento SumUp.",
                'code': 'sumup_create_error',
            }, 502
        locked_sub.sumup_checkout_id = new_checkout_id
        locked_ad = dict(locked_sub.additional_data or {})
        if sub.sumup_checkout_id:
            superseded_ids = locked_ad.get(SUPERSEDED_SUMUP_CHECKOUT_IDS_KEY, [])
            if not isinstance(superseded_ids, list):
                superseded_ids = []
            if sub.sumup_checkout_id not in superseded_ids:
                superseded_ids.append(sub.sumup_checkout_id)
            locked_ad[SUPERSEDED_SUMUP_CHECKOUT_IDS_KEY] = superseded_ids
        locked_ad.pop('payment_failed', None)
        locked_sub.additional_data = locked_ad
        locked_sub.save(update_fields=['sumup_checkout_id', 'additional_data'])
        return True, locked_sub, True, None, 200


def _send_payment_link_for_subscription(sub, *, force_new=False):
    """
    Validate eligibility, ensure an active SumUp checkout (reusing valid pending ones
    or creating a new checkout when missing/expired/failed), and send the payment email.
    """
    event = sub.event
    if not event.allow_online_payment:
        return False, {
            'error': "I pagamenti online non sono abilitati per questo evento.",
            'code': 'online_payment_disabled',
        }, 400

    if _subscription_payment_already_registered(sub) or sub.sumup_transaction_id is not None:
        return False, {
            'error': "L'iscrizione risulta già pagata.",
            'code': 'already_paid',
            'already_paid': True,
        }, 400

    amount_due = _subscription_unpaid_total(sub)
    if amount_due <= 0:
        return False, {
            'error': "Nessun importo da pagare per questa iscrizione.",
            'code': 'no_amount_due',
        }, 400

    recipient = _subscription_recipient_email(sub)
    if not recipient:
        return False, {
            'error': "Nessun indirizzo email disponibile per questa iscrizione.",
            'code': 'missing_email',
        }, 400

    if _form_payment_blocked_by_esncard(event, sub.profile, amount_due):
        return False, {
            'error': "ESNcard scaduta o mancante: il partecipante deve rinnovare la ESNcard prima di pagare online.",
            'code': 'esncard_expired',
        }, 400

    if _is_payment_blocked_by_full_lists(sub):
        return False, {
            'error': "Le liste (Main List e Waiting List) sono piene: impossibile inviare il link di pagamento.",
            'code': 'sold_out',
        }, 400

    ok, sub_after_checkout, created_new, err_payload, err_status = _ensure_active_checkout_for_resend(
        sub, amount_due, force_new=force_new
    )
    if not ok:
        return False, err_payload, err_status

    if not _send_online_payment_link_email(sub_after_checkout, force_resend=True):
        return False, {
            'error': "Invio dell'email con il link di pagamento non riuscito.",
            'code': 'email_send_failed',
        }, 500

    return True, {
        'message': "Nuovo link di pagamento generato e inviato." if created_new else "Link di pagamento inviato nuovamente.",
        'subscription_id': sub_after_checkout.pk,
        'sumup_checkout_id': sub_after_checkout.sumup_checkout_id,
        'new_checkout_created': created_new,
        'recipient': recipient,
    }, 200


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def subscription_send_payment_link(request, pk):
    """
    Organizer/Board endpoint to send or resend the online payment link for one unpaid subscription.
    If the previous SumUp checkout expired or failed (or force_new=true), creates a new checkout.
    """
    try:
        sub = Subscription.objects.select_related('event', 'list', 'profile').get(pk=pk)
    except Subscription.DoesNotExist:
        return Response({'error': "L'iscrizione non esiste"}, status=404)

    if not _user_can_manage_event_payment_links(request.user, sub.event):
        return Response({'error': 'Non hai i permessi per inviare il link di pagamento per questo evento.'}, status=403)

    force_new = _get_bool(request.data or {}, 'force_new', False)
    ok, payload, http_status = _send_payment_link_for_subscription(sub, force_new=force_new)
    return Response(payload, status=http_status if not ok else 200)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def send_payment_links(request):
    """
    Batch endpoint for event organizers/Board to send or resend payment links
    for a list of selected subscriptions. Skips already-paid entries cleanly.
    """
    payload = request.data or {}
    raw_ids = payload.get('subscriptionIds')
    if not isinstance(raw_ids, list) or not raw_ids:
        return Response({'error': "Seleziona almeno un'iscrizione."}, status=400)

    # Preserve order while deduplicating IDs
    try:
        subscription_ids = list(dict.fromkeys(int(x) for x in raw_ids))
    except (TypeError, ValueError):
        return Response({'error': "ID iscrizioni non validi."}, status=400)
    force_new = _get_bool(payload, 'force_new', False)

    subs_by_id = {
        s.pk: s
        for s in Subscription.objects.select_related('event', 'list', 'profile').filter(pk__in=subscription_ids)
    }
    if len(subs_by_id) != len(subscription_ids):
        return Response({'error': "Alcune iscrizioni selezionate non esistono più."}, status=400)

    for sub in subs_by_id.values():
        if not _user_can_manage_event_payment_links(request.user, sub.event):
            return Response(
                {'error': 'Non hai i permessi per inviare il link di pagamento per uno o più eventi selezionati.'},
                status=403,
            )

    sent = []
    skipped = []
    failed = []
    for sub_id in subscription_ids:
        sub = subs_by_id[sub_id]
        ok, res, _ = _send_payment_link_for_subscription(sub, force_new=force_new)
        if ok:
            sent.append({
                'subscription_id': sub.pk,
                'recipient': res.get('recipient'),
                'sumup_checkout_id': res.get('sumup_checkout_id'),
                'new_checkout_created': bool(res.get('new_checkout_created')),
            })
        elif res.get('code') == 'already_paid':
            skipped.append({
                'subscription_id': sub.pk,
                'code': 'already_paid',
                'reason': res.get('error'),
                'reconciled_remote': bool(res.get('already_paid')),
            })
        else:
            failed.append({
                'subscription_id': sub.pk,
                'code': res.get('code') or 'error',
                'reason': res.get('error'),
            })

    return Response({
        'sent_count': len(sent),
        'new_checkout_count': sum(1 for item in sent if item['new_checkout_created']),
        'skipped_count': len(skipped),
        'failed_count': len(failed),
        'sent': sent,
        'skipped': skipped,
        'failed': failed,
    }, status=200)


def _parse_json_dict_or_empty(raw_value):
    if isinstance(raw_value, dict):
        return raw_value
    if isinstance(raw_value, str):
        try:
            parsed = json.loads(raw_value) or {}
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _coerce_dynamic_field_value(field_type, value):
    if field_type == 'b':
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ('true', '1', 'yes', 'y', 'on'):
                return True
            if normalized in ('false', '0', 'no', 'n', 'off', ''):
                return False
        return bool(value)
    if field_type == 'm':
        if isinstance(value, list):
            return value
        return [] if value in (None, '', False) else [value]
    return value if value is not None else ''


def _merge_dynamic_payload(existing_data, incoming_data, field_defs):
    merged = dict(existing_data)
    for key, value in incoming_data.items():
        field_def = field_defs.get(key) or {}
        merged[key] = _coerce_dynamic_field_value(field_def.get('type'), value)
    return merged


def _flatten_validation_errors(*errors):
    combined = []
    for err in errors:
        if not err:
            continue
        if isinstance(err, list):
            combined.extend(err)
            continue
        if isinstance(err, dict):
            for value in err.values():
                if isinstance(value, list):
                    combined.extend(value)
                else:
                    combined.append(str(value))
            continue
        combined.append(str(err))
    return combined


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def subscription_edit_formfields(request, pk):
    """
    Edit form fields or additional data of a subscription.
    Expects JSON:
      {
        "form_data": {...},          # optional, partial update of form fields
        "additional_data": {...}     # optional, partial update of additional data
      }
    """
    if not get_action_permissions(request, 'subscription_detail_PATCH'):
        return Response({'error': 'Non hai i permessi per modificare questa iscrizione.'}, status=403)
    try:
        sub = Subscription.objects.select_related('event').get(pk=pk)
    except Subscription.DoesNotExist:
        return Response({"error": "Subscription not found"}, status=404)

    payload = request.data or {}
    raw_form = _parse_json_dict_or_empty(payload.get("form_data", {}) or {})
    raw_add = _parse_json_dict_or_empty(payload.get("additional_data", {}) or {})

    if not raw_form and not raw_add:
        return Response({"error": "No changes provided"}, status=400)

    event = sub.event
    existing_form = sub.form_data or {}
    existing_add = sub.additional_data or {}

    # Index fields by name per field_type
    fields = event.fields or []
    form_fields = {f.get('name'): f for f in fields if f.get('field_type') == 'form'}
    add_fields = {f.get('name'): f for f in fields if f.get('field_type') == 'additional'}

    merged_form = _merge_dynamic_payload(existing_form, raw_form, form_fields)
    merged_add = _merge_dynamic_payload(existing_add, raw_add, add_fields)

    # Validate only event-declared fields (exclude backend-only flags from validation)
    validatable_form = {k: merged_form[k] for k in merged_form.keys() if k in form_fields}
    validatable_add = {k: merged_add[k] for k in merged_add.keys() if k in add_fields}

    form_errors = validate_field_data(fields, validatable_form, 'form') or {}
    add_errors = validate_field_data(fields, validatable_add, 'additional') or {}

    if form_errors or add_errors:
        combined = _flatten_validation_errors(form_errors, add_errors)
        return Response({"error": "Validation error", "fields": combined}, status=400)

    # Persist only the parts that were provided (keep backend-only keys intact)
    to_update = []
    if raw_form:
        sub.form_data = merged_form
        to_update.append('form_data')
    if raw_add:
        sub.additional_data = merged_add
        to_update.append('additional_data')

    if not to_update:
        return Response({"error": "No changes provided"}, status=400)

    sub.save(update_fields=to_update)

    return Response({
        "form_data": sub.form_data if 'form_data' in to_update else existing_form,
        "additional_data": sub.additional_data if 'additional_data' in to_update else existing_add
    }, status=200)


# ============================================================================
# Many-to-Many Shared Lists Endpoints
# ============================================================================

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def link_event_to_lists(request):
    """
    Link an event to all lists from another event (Many-to-Many).

    POST /api/events/link-lists/

    Body:
    {
        "source_event_id": 5,  # Event to copy lists from
        "target_event_id": 8   # Event to add lists to
    }

    Returns:
    {
        "message": "Successfully linked 3 lists from Event A to Event B",
        "linked_lists": [
            {"id": 18, "name": "Main List", "capacity": 100},
            {"id": 19, "name": "Waiting List", "capacity": 20}
        ]
    }
    """
    if not get_action_permissions(request, 'link_event_to_lists_POST'):
        return Response({'error': 'Non hai i permessi per linkare liste agli eventi.'}, status=403)
    
    source_id = request.data.get('source_event_id')
    target_id = request.data.get('target_event_id')

    if not source_id or not target_id:
        return Response({
            'error': 'Both source_event_id and target_event_id are required'
        }, status=400)

    try:
        source_event = Event.objects.get(id=source_id)
        target_event = Event.objects.get(id=target_id)
    except Event.DoesNotExist:
        return Response({
            'error': 'One or both events not found'
        }, status=404)

    if source_event.is_coordination or target_event.is_coordination:
        return Response({
            'error': 'Coordination events cannot share lists with other events'
        }, status=400)

    # Get all lists from source event
    source_lists = source_event.lists.all()

    if not source_lists.exists():
        return Response({
            'error': f'Source event "{source_event.name}" has no lists to share'
        }, status=400)

    # Link all source lists to target event
    linked_lists = []
    for event_list in source_lists:
        # Add target event to the list's events (Many-to-Many)
        event_list.events.add(target_event)
        linked_lists.append({
            'id': event_list.id,
            'name': event_list.name,
            'capacity': event_list.capacity,
            'available_capacity': event_list.available_capacity
        })

    return Response({
        'message': f'Successfully linked {len(linked_lists)} lists from "{source_event.name}" to "{target_event.name}"',
        'linked_lists': linked_lists
    }, status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def available_events_for_sharing(request):
    """
    Get list of events that have lists available for sharing.

    GET /api/events/available-for-sharing/

    Returns:
    [
        {
            "id": 5,
            "name": "Event A",
            "lists_count": 3,
            "lists": [
                {"id": 18, "name": "Main List", "capacity": 100}
            ]
        }
    ]
    """
    if not get_action_permissions(request, 'available_events_for_sharing_GET'):
        return Response({'error': 'Non hai i permessi per visualizzare gli eventi disponibili per la condivisione.'}, status=403)
    
    # Get all events that have at least one list
    # Coordination events never share their (section) lists
    events_with_lists = Event.objects.filter(is_coordination=False).prefetch_related('lists').annotate(
        lists_count=Count('lists')
    ).filter(lists_count__gt=0).order_by('-date')

    result = []
    for event in events_with_lists:
        lists_data = []
        for event_list in event.lists.all():
            lists_data.append({
                'id': event_list.id,
                'name': event_list.name,
                'capacity': event_list.capacity,
                'subscription_count': event_list.subscription_count,
                'available_capacity': event_list.available_capacity,
                'is_main_list': event_list.is_main_list,
                'is_waiting_list': event_list.is_waiting_list
            })

        result.append({
            'id': event.id,
            'name': event.name,
            'date': event.date,
            'lists_count': len(lists_data),
            'lists': lists_data
        })

    return Response(result, status=200)
