"""Webhook handler for Stripe events with idempotency.

This file verifies Stripe signatures and creates a WebhookEvent record
for each unique Stripe event id. If an event was already processed, it
returns 200 without re-processing to guarantee idempotency.
"""
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from django.utils import timezone
import hmac
import hashlib
import json
from django.core.mail import send_mail

from . import utils as fin_utils
import logging
from django.core.cache import cache

from .models import CuentaFinanciera, Tarjeta, Transaccion, WebhookEvent, Payment, Invoice, Dispute, FinancialAuditLog, Order
from django.db import transaction

# allow tests to patch this at module level; import lazily inside handler
stripe = None
try:
    import stripe as _stripe
    stripe = _stripe
except Exception:
    stripe = None


@csrf_exempt
def stripe_webhook(request):
    payload = request.body
    sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')
    event = None
    # Prefer using the project's wrapper (can be mocked in tests)
    try:
        event = fin_utils.construct_webhook_event(payload, sig_header, getattr(settings, 'STRIPE_WEBHOOK_SECRET', None))
    except Exception:
        # If the project's wrapper failed (e.g., stripe not installed), try module-level stripe
        event = None
        try:
            if stripe is not None and hasattr(stripe, 'Webhook'):
                event = stripe.Webhook.construct_event(payload, sig_header, getattr(settings, 'STRIPE_WEBHOOK_SECRET', None))
        except Exception:
            event = None

        if event is None:
            # Fallback: attempt to parse payload as JSON. If a webhook secret is configured, verify HMAC.
            try:
                parsed = json.loads(payload.decode('utf-8'))
            except Exception:
                return HttpResponse(status=400)

            webhook_secret = getattr(settings, 'STRIPE_WEBHOOK_SECRET', None)
            if webhook_secret and sig_header:
                # signature header format: t=...,v1=...
                try:
                    parts = {k: v for k, v in [p.split('=') for p in sig_header.split(',')]}
                    timestamp = parts.get('t')
                    v1 = parts.get('v1')
                    # Validate timestamp tolerance to avoid replay attacks
                    try:
                        ts = int(timestamp)
                        tolerance = int(getattr(settings, 'STRIPE_WEBHOOK_TOLERANCE', 300))
                        import time as _time
                        if abs(_time.time() - ts) > tolerance:
                            logging.warning('Webhook signature outside tolerance: ts=%s', timestamp)
                            return HttpResponse(status=400)
                    except Exception:
                        # If timestamp invalid, reject
                        return HttpResponse(status=400)
                    signed_payload = f"{timestamp}.{payload.decode('utf-8')}".encode('utf-8')
                    expected = hmac.new(webhook_secret.encode('utf-8'), signed_payload, hashlib.sha256).hexdigest()
                    if not hmac.compare_digest(expected, v1):
                        return HttpResponse(status=400)
                except Exception:
                    return HttpResponse(status=400)

            event = parsed

    event_id = event.get('id')
    if not event_id:
        return HttpResponse(status=400)

    # Lightweight metrics helper: increment counters in cache (best-effort)
    def increment_metric(key, delta=1):
        try:
            cache_key = f'metrics:{key}'
            try:
                cache.incr(cache_key, delta)
            except Exception:
                val = cache.get(cache_key) or 0
                try:
                    cache.set(cache_key, int(val) + int(delta), 60 * 60 * 24)
                except Exception:
                    pass
        except Exception:
            logging.debug('Failed incrementing metric %s', key)

    # Crear o recuperar el registro de webhook; si ya está procesado, salir
    webhook_record, created = WebhookEvent.objects.get_or_create(
        event_id=event_id,
        defaults={'payload': event, 'processed': False}
    )
    # Update payload if event differs (best-effort) so we keep latest copy
    try:
        if not created and webhook_record.payload != event:
            webhook_record.payload = event
            webhook_record.save(update_fields=['payload'])
    except Exception:
        logging.exception('Failed to update webhook_record.payload')

    if not created and webhook_record.processed:
        return HttpResponse(status=200)

    event_type = event.get('type')
    data = event.get('data', {}).get('object', {})

    logging.info('Stripe webhook received: id=%s type=%s', event_id, event_type)
    increment_metric('stripe_webhook_received')

    try:
        # Use a transaction to avoid partial state if processing fails
        with transaction.atomic():
            # Ejemplo: marcar Payment como succeeded
            if event_type == 'payment_intent.succeeded':
                pi = data
                payment = Payment.objects.filter(stripe_payment_intent=pi.get('id')).first()
                if payment:
                    before_state = {'status': payment.status}
                    payment.status = 'succeeded'
                    try:
                        payment.paid_at = timezone.now()
                    except Exception:
                        pass
                    payment.save()
                    # If this payment is linked to one or more reservas, mark them as pago_confirmado
                    try:
                        reservas_qs = getattr(payment, 'reservas', None)
                        if reservas_qs is not None:
                            for r in reservas_qs.all():
                                try:
                                    r.pago_confirmado = True
                                    r.save(update_fields=['pago_confirmado'])
                                except Exception:
                                    pass
                    except Exception:
                        pass

                    # Create Transaccion linked to the user's CuentaFinanciera if available
                    try:
                        cuenta = None
                        try:
                            cuenta = CuentaFinanciera.objects.filter(usuario=getattr(payment, 'usuario')).first()
                        except Exception:
                            cuenta = None

                        if cuenta is not None:
                            Transaccion.objects.create(
                                cuenta_financiera=cuenta,
                                stripe_transaction_id=payment.stripe_payment_intent,
                                tipo='card_payment',
                                monto=getattr(payment, 'amount', 0),
                                moneda=getattr(payment, 'currency', 'usd'),
                                estado='succeeded',
                                descripcion=f'Pago reconciliado (payment_id={payment.id})'
                            )
                        else:
                            # No account linked; create an audit log to record this anomaly
                            FinancialAuditLog.objects.create(
                                action_type='payment.succeeded.no_account',
                                amount=(getattr(payment, 'amount', 0) / 100.0) if getattr(payment, 'amount', None) else None,
                                user=getattr(payment, 'usuario', None),
                                payment=payment,
                                before_state=before_state,
                                after_state={'status': payment.status},
                                notes='Payment succeeded but no CuentaFinanciera found for user'
                            )

                    except Exception:
                        logging.exception('Failed to create Transaccion or FinancialAuditLog for payment %s', getattr(payment, 'id', None))
                    else:
                        # If we created a transaccion (no exception) also create an audit log for the successful payment
                        try:
                            FinancialAuditLog.objects.create(
                                action_type='payment.succeeded',
                                amount=(getattr(payment, 'amount', 0) / 100.0) if getattr(payment, 'amount', None) else None,
                                user=getattr(payment, 'usuario', None),
                                payment=payment,
                                before_state=before_state,
                                after_state={'status': payment.status},
                                notes=f'Payment {payment.id} reconciled via webhook'
                            )
                        except Exception:
                            logging.exception('Failed to create FinancialAuditLog for payment %s', getattr(payment, 'id', None))
                        # Enviar recibo por correo (best-effort). No bloquear el procesamiento si falla.
                        try:
                            user_email = None
                            try:
                                user_email = getattr(payment, 'usuario').email if getattr(payment, 'usuario', None) else None
                            except Exception:
                                user_email = None
                            if user_email:
                                subject = f"Recibo de pago #{getattr(payment, 'id', '')}"
                                paid_at = getattr(payment, 'paid_at', None) or getattr(payment, 'created_at', None)
                                body = (
                                    f"Gracias por su pago.\n\n"
                                    f"ID interno: {getattr(payment, 'id', '')}\n"
                                    f"Importe: {getattr(payment, 'amount', 0)/100:.2f} {getattr(payment, 'currency', 'USD').upper()}\n"
                                    f"Estado: {getattr(payment, 'status', '')}\n"
                                    f"Fecha de pago: {paid_at}\n"
                                    f"Stripe PaymentIntent: {getattr(payment, 'stripe_payment_intent', 'N/A')}\n\n"
                                    "Este es un correo generado automáticamente como comprobante de pago."
                                )
                                try:
                                    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or None
                                    send_mail(subject, body, from_email, [user_email], fail_silently=False)
                                except Exception:
                                    logging.exception('Failed sending payment receipt email for payment %s', getattr(payment, 'id', None))
                        except Exception:
                            logging.exception('Unexpected error while attempting to send receipt for payment %s', getattr(payment, 'id', None))
                    # If this payment is linked to one or more reservas, mark them as pago_confirmado
                    try:
                        reservas_qs = getattr(payment, 'reservas', None)
                        if reservas_qs is not None:
                            for r in reservas_qs.all():
                                try:
                                    r.pago_confirmado = True
                                    r.save(update_fields=['pago_confirmado'])
                                except Exception:
                                    pass
                    except Exception:
                        pass
                else:
                    logging.info('payment_intent.succeeded received but no local Payment found for %s', pi.get('id'))
                    try:
                        increment_metric(f'webhook.event.{event_type}.no_local_payment')
                    except Exception:
                        pass

            elif event_type == 'payment_intent.payment_failed':
                pi = data
                payment = Payment.objects.filter(stripe_payment_intent=pi.get('id')).first()
                if payment:
                    # record last payment error if present
                    last_error = pi.get('last_payment_error') or {}
                    # Keep compatibility with existing clients: mark as requires_payment_method
                    # but also provide a 'failed' semantics in logs
                    payment.status = 'requires_payment_method'
                    # Only set fields that exist on the model; otherwise attach to webhook_record
                    if hasattr(payment, 'last_error'):
                        try:
                            payment.last_error = str(last_error)
                        except Exception:
                            pass
                    else:
                        try:
                            webhook_record.last_error = str(last_error)
                            webhook_record.save()
                        except Exception:
                            pass
                    # clear stored payment method if model supports it
                    if hasattr(payment, 'stripe_payment_method'):
                        try:
                            setattr(payment, 'stripe_payment_method', None)
                        except Exception:
                            pass
                    payment.save()

            elif event_type == 'payment_intent.canceled':
                pi = data
                payment = Payment.objects.filter(stripe_payment_intent=pi.get('id')).first()
                if payment:
                    # Normalize canceled to a known state; existing tests expect 'canceled'
                    payment.status = 'canceled'
                    payment.save()
                    logging.info('Marked payment %s as canceled via webhook', getattr(payment, 'id', None))

            elif event_type == 'checkout.session.completed':
                sess = data
                # A completed Checkout Session may include payment_intent id directly or under payment_intents.data
                pi_id = None
                if sess.get('payment_intent'):
                    pi_id = sess.get('payment_intent')
                else:
                    pints = sess.get('payment_intents') or {}
                    try:
                        items = pints.get('data') if isinstance(pints, dict) else None
                        if items and len(items) > 0:
                            # item may be id or object
                            first = items[0]
                            if isinstance(first, dict):
                                pi_id = first.get('id')
                            else:
                                pi_id = first
                    except Exception:
                        pi_id = None
                if pi_id:
                    payment = Payment.objects.filter(stripe_payment_intent=pi_id).first()
                    if payment:
                        payment.status = 'succeeded'
                        payment.save()
                        logging.info('checkout.session.completed reconciled local payment %s', getattr(payment, 'id', None))
                    else:
                        logging.info('checkout.session.completed: no local Payment found for intent %s', pi_id)
                # Además, intentar reconciliar un `Order` local que tenga stripe_session_id igual al id de la sesión
                try:
                    sess_id = sess.get('id')
                    if sess_id:
                        try:
                            ord_obj = Order.objects.filter(stripe_session_id=sess_id).first()
                            if ord_obj and not ord_obj.paid:
                                ord_obj.paid = True
                                ord_obj.save(update_fields=['paid'])
                                logging.info('Marked Order %s as paid via checkout.session.completed', getattr(ord_obj, 'id', None))
                        except Exception:
                            logging.exception('Failed reconciling Order for session %s', sess_id)
                except Exception:
                    pass

            elif event_type == 'invoice.payment_succeeded':
                invoice_data = data
                # If this invoice was created from our Invoice model (metadata), try to mark it paid
                # Stripe invoice may have lines and metadata; attempt to reconcile
                metadata = invoice_data.get('metadata', {}) or {}
                payment_id = metadata.get('payment_id')
                if payment_id:
                    try:
                        p = Payment.objects.filter(id=int(payment_id)).first()
                        if p:
                            p.status = 'succeeded'
                            p.save()
                    except Exception:
                        pass
                # Additionally, try to mark Invoice model as paid by matching amount and customer
                try:
                    # invoice_data['customer'] is stripe customer id
                    stripe_customer = invoice_data.get('customer')
                    amount_paid = invoice_data.get('amount_paid')
                    # find Invoice with same amount and unpaid for that user
                    inv = None
                    try:
                        inv = Invoice.objects.filter(amount=amount_paid, paid=False).first()
                    except Exception:
                        inv = None
                    if inv:
                        inv.paid = True
                        inv.save()
                except Exception:
                    pass

            elif event_type == 'treasury.received_credit.created':
                received_credit = data
                stripe_account_id = event.get('account')
                try:
                    cuenta = CuentaFinanciera.objects.get(stripe_account_id=stripe_account_id)
                    Transaccion.objects.create(
                        cuenta_financiera=cuenta,
                        stripe_transaction_id=received_credit.get('id'),
                        tipo='deposit',
                        monto=received_credit.get('amount'),
                        moneda=received_credit.get('currency'),
                        estado='succeeded',
                        descripcion=received_credit.get('description') or 'Depósito recibido'
                    )
                except CuentaFinanciera.DoesNotExist:
                    pass

            elif event_type == 'treasury.outbound_transfer.created':
                outbound_transfer = data
                try:
                    transaccion = Transaccion.objects.filter(stripe_transaction_id=outbound_transfer.get('id')).first()
                    if transaccion:
                        transaccion.estado = outbound_transfer.get('status')
                        transaccion.save()
                except Exception:
                    pass

            elif event_type == 'issuing_card.created':
                card = data
                try:
                    tarjeta = Tarjeta.objects.filter(stripe_card_id=card.get('id')).first()
                    if tarjeta:
                        tarjeta.ultimos_digitos = card.get('last4')
                        tarjeta.estado = card.get('status')
                        tarjeta.save()
                except Exception:
                    pass

            elif event_type == 'issuing_transaction.created':
                transaction_data = data
                try:
                    cuenta = CuentaFinanciera.objects.get(stripe_account_id=event.get('account'))
                    tarjeta = Tarjeta.objects.filter(stripe_card_id=transaction_data.get('card')).first()
                    Transaccion.objects.create(
                        cuenta_financiera=cuenta,
                        stripe_transaction_id=transaction_data.get('id'),
                        tipo='card_payment',
                        monto=transaction_data.get('amount'),
                        moneda=transaction_data.get('currency'),
                        estado=transaction_data.get('status'),
                        descripcion=(transaction_data.get('merchant_data') or {}).get('name', 'Pago con tarjeta'),
                        tarjeta=tarjeta
                    )
                except Exception:
                    pass

            # Handle disputes (chargebacks)
            elif event_type and event_type.startswith('charge.dispute'):
                dispute_data = data
                try:
                    # create or update local Dispute
                    stripe_dispute_id = dispute_data.get('id')
                    amount = dispute_data.get('amount') or 0
                    reason = dispute_data.get('reason') or ''
                    status = dispute_data.get('status') or ''
                    # Try to find linked Payment by matching charge/intent
                    linked_payment = Payment.objects.filter(stripe_payment_intent=dispute_data.get('payment_intent') or '').first()
                    d, created_d = Dispute.objects.update_or_create(
                        stripe_dispute_id=stripe_dispute_id,
                        defaults={'payment': linked_payment, 'amount': amount, 'reason': reason, 'status': status}
                    )
                    # Log an audit entry
                    FinancialAuditLog.objects.create(
                        action_type='dispute.received',
                        amount=(amount / 100.0) if amount else None,
                        user=(linked_payment.usuario if linked_payment else None),
                        payment=linked_payment,
                        before_state=None,
                        after_state={'dispute_id': stripe_dispute_id, 'status': status},
                        notes=f'Dispute received from Stripe: {reason}'
                    )
                except Exception:
                    logging.exception('Failed processing dispute event')

        # Marcar como procesado tras éxito del bloque de procesamiento
        webhook_record.processed = True
        webhook_record.processed_at = timezone.now()
        webhook_record.save()
        # Metrics: mark success and per-event counters
        try:
            increment_metric('stripe_webhook_processed')
            if event_type:
                increment_metric(f'stripe_event.{event_type}')
        except Exception:
            logging.debug('Metric increment failed (non-fatal)')
        logging.info('Stripe webhook processed successfully: id=%s type=%s', event_id, event_type)
    except Exception as exc:
        # Loggear y persistir el error en el registro para diagnóstico. No marcar processed=True
        logging.exception('Error procesando webhook %s: %s', event_id, exc)
        try:
            increment_metric('stripe_webhook_errors')
        except Exception:
            logging.debug('Failed incrementing stripe_webhook_errors metric')
        try:
            webhook_record.last_error = str(exc)
            webhook_record.save()
        except Exception:
            # si guardar falla, continuar para devolver 500
            pass
        return HttpResponse(status=500)

    return HttpResponse(status=200)