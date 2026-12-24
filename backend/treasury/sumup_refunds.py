import logging
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from events.models import Subscription
from events.views import get_sumup_api_base_url
from treasury.models import Account, SumUpRefund, Transaction
from utils.permissions import user_is_board

logger = logging.getLogger(__name__)

ITEMS = {
    'quota': ('Quota', Transaction.TransactionType.SUBSCRIPTION, Transaction.TransactionType.RIMBORSO_QUOTA),
    'deposit': ('Cauzione', Transaction.TransactionType.CAUZIONE, Transaction.TransactionType.RIMBORSO_CAUZIONE),
    'services': ('Servizi', Transaction.TransactionType.SERVICE, Transaction.TransactionType.RIMBORSO_SERVICE),
}
UNCERTAIN_REFUND_ERROR = 'Esito incerto: verificare su SumUp, non ripetere il rimborso.'
REJECTED_REFUND_STATUSES = {400, 401, 403, 404, 409, 422}


def _items(subscription):
    payments = list(Transaction.objects.filter(subscription=subscription).select_related('account'))
    result = []
    for key, (label, payment_type, refund_type) in ITEMS.items():
        sources = [payment for payment in payments if payment.type == payment_type]
        if not sources:
            continue
        already_refunded = any(payment.type == refund_type for payment in payments)
        eligible = (
            not already_refunded
            and bool(subscription.sumup_transaction_id)
            and all(
                payment.sumup_transaction_id == subscription.sumup_transaction_id
                and payment.sumup_original_type == payment.type
                and payment.sumup_original_amount == payment.amount
                and payment.amount > 0
                and payment.account.name == 'SumUp'
                for payment in sources
            )
        )
        reason = ''
        if already_refunded:
            reason = 'Già rimborsata'
        elif not eligible:
            reason = 'Pagamento SumUp non verificabile: rimborso manuale necessario'
        result.append({
            'key': key,
            'label': label,
            'amount': str(sum((payment.amount for payment in sources), Decimal('0'))),
            'eligible': eligible,
            'reason': reason,
        })
    return result


def _remote_refunded_amount(data):
    if data.get('status') not in ('SUCCESSFUL', 'REFUNDED'):
        raise ValueError('Stato del pagamento SumUp non rimborsabile.')
    events = data.get('transaction_events')
    if not isinstance(events, list):
        if data.get('status') == 'SUCCESSFUL':
            return Decimal('0')
        raise ValueError('Storico rimborsi SumUp non disponibile.')
    refunds = [event for event in events if event.get('event_type') == 'REFUND']
    if (data.get('status') == 'REFUNDED' and not refunds) or any(
        event.get('status') not in ('REFUNDED', 'SUCCESSFUL') for event in refunds
    ):
        raise ValueError('Storico rimborsi SumUp non confermato.')
    return sum((Decimal(str(event['amount'])) for event in refunds), Decimal('0'))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def sumup_refunds(request, subscription_id):
    if not user_is_board(request.user):
        return Response({'error': 'Solo il Board può effettuare rimborsi SumUp.'}, status=403)
    try:
        subscription = Subscription.objects.get(pk=subscription_id)
    except Subscription.DoesNotExist:
        return Response({'error': 'Iscrizione non trovata.'}, status=404)

    pending = SumUpRefund.objects.filter(subscription=subscription, status='pending').exists()
    blocked_reason = (
        'Un rimborso ha esito incerto: verificare su SumUp prima di procedere.'
        if pending else None
    )
    if request.method == 'GET':
        return Response({'items': _items(subscription), 'blocked_reason': blocked_reason})

    selected = request.data.get('items')
    notes = request.data.get('notes', '')
    if (
        not isinstance(selected, list) or not selected
        or any(not isinstance(key, str) or key not in ITEMS for key in selected)
        or len(selected) != len(set(selected))
        or not isinstance(notes, str) or len(notes) > 800
    ):
        return Response({'error': 'Selezione o note non valide.'}, status=400)
    if not settings.SUMUP_API_KEY or not settings.SUMUP_MERCHANT_CODE:
        return Response({'error': 'Credenziali SumUp per i rimborsi non configurate.'}, status=503)

    with transaction.atomic():
        subscription = Subscription.objects.select_for_update().get(pk=subscription_id)
        if SumUpRefund.objects.filter(subscription=subscription, status='pending').exists():
            return Response({'error': blocked_reason or 'Un rimborso ha esito incerto: verificare su SumUp.'}, status=409)
        available = {item['key']: item for item in _items(subscription)}
        if any(key not in available or not available[key]['eligible'] for key in selected):
            return Response({'error': 'Una o più voci non sono rimborsabili tramite SumUp.'}, status=400)
        account = Account.objects.select_for_update().filter(name='SumUp').first()
        amount = sum((Decimal(available[key]['amount']) for key in selected), Decimal('0'))
        if not account or account.status != 'open' or account.balance < amount:
            return Response({'error': 'Cassa SumUp chiusa, non disponibile o con saldo insufficiente.'}, status=409)
        refund = SumUpRefund.objects.create(
            subscription=subscription,
            sumup_transaction_id=subscription.sumup_transaction_id,
            executor=request.user,
            account=account,
            items=[available[key] for key in selected],
            amount=amount,
            notes=notes,
        )

    return _process_refund(refund)


def _verify_payment(refund, base_url, merchant, headers):
    remote = requests.get(
        f'{base_url}/v2.1/merchants/{merchant}/transactions',
        params={'id': refund.sumup_transaction_id}, headers=headers, timeout=15,
    )
    remote.raise_for_status()
    data = remote.json()
    remote_refunded = _remote_refunded_amount(data)
    recorded_refunds = SumUpRefund.objects.filter(
        subscription_id=refund.subscription_id, status='completed',
        sumup_transaction_id=refund.sumup_transaction_id,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    tagged_payments = Transaction.objects.filter(
        subscription_id=refund.subscription_id, sumup_transaction_id=refund.sumup_transaction_id,
    ).aggregate(total=Sum('sumup_original_amount'))['total'] or Decimal('0')
    if (
        data.get('id') != refund.sumup_transaction_id
        or data.get('merchant_code') != merchant
        or data.get('currency') != 'EUR'
        or data.get('simple_status', 'SUCCESSFUL') not in ('SUCCESSFUL', 'PAID_OUT', 'REFUNDED')
        or Decimal(str(data['amount'])) != tagged_payments
        or remote_refunded != recorded_refunds
        or refund.amount > tagged_payments - remote_refunded
    ):
        raise ValueError('I dati del pagamento o dei rimborsi non corrispondono a SumUp.')


def _submit_refund(refund, base_url, merchant, headers):
    with transaction.atomic():
        subscription = Subscription.objects.select_for_update().get(pk=refund.subscription_id)
        account = Account.objects.select_for_update().get(pk=refund.account_id)
        available = {item['key']: item for item in _items(subscription)}
        if (
            account.status != 'open' or account.balance < refund.amount
            or any(available.get(item['key']) != item for item in refund.items)
        ):
            refund.status = 'failed'
            refund.save(update_fields=['status'])
            return Response({'error': 'I dati del pagamento sono cambiati; nessun rimborso inviato.'}, status=409)

        response = requests.post(
            f'{base_url}/v1.0/merchants/{merchant}/payments/{refund.sumup_transaction_id}/refunds',
            json={'amount': int(refund.amount * 100)}, headers=headers, timeout=20,
        )
        if response.status_code in REJECTED_REFUND_STATUSES:
            refund.status = 'failed'
            refund.save(update_fields=['status'])
            return Response({'error': 'SumUp ha rifiutato il rimborso.'}, status=409)
        if response.status_code != 201:
            logger.warning('Esito SumUp incerto per rimborso %s: HTTP %s', refund.pk, response.status_code)
            return Response({'error': UNCERTAIN_REFUND_ERROR}, status=503)

        for item in refund.items:
            Transaction.objects.create(
                type=ITEMS[item['key']][2], subscription=subscription,
                executor_id=refund.executor_id, account=account, amount=-Decimal(item['amount']),
                sumup_transaction_id=refund.sumup_transaction_id,
                description=f"Rimborso SumUp {item['label']} - iscrizione #{subscription.pk}"
                            + (f' - {refund.notes}' if refund.notes else ''),
            )
        refund.status = 'completed'
        refund.save(update_fields=['status'])
    return Response({'status': 'completed', 'amount': str(refund.amount)}, status=201)


def _process_refund(refund):
    headers = {'Authorization': f'Bearer {settings.SUMUP_API_KEY}'}
    base_url = get_sumup_api_base_url()
    merchant = settings.SUMUP_MERCHANT_CODE
    try:
        _verify_payment(refund, base_url, merchant, headers)
    except (requests.RequestException, ValueError, KeyError, TypeError, InvalidOperation) as exc:
        logger.warning('Verifica SumUp fallita per rimborso %s: %s', refund.pk, exc)
        refund.status = 'failed'
        refund.save(update_fields=['status'])
        return Response({'error': 'Impossibile verificare il pagamento su SumUp; nessun rimborso inviato.'}, status=409)

    try:
        return _submit_refund(refund, base_url, merchant, headers)
    except requests.RequestException:
        logger.exception('Esito SumUp incerto per rimborso %s', refund.pk)
    except Exception:
        logger.exception('Errore di registrazione del rimborso SumUp %s', refund.pk)
    return Response({'error': UNCERTAIN_REFUND_ERROR}, status=503)
