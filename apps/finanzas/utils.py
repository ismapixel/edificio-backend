from django.conf import settings
from . import stripe_client
try:
    stripe = stripe_client.get_stripe_or_none()
except Exception:
    stripe = None
import uuid
import json


def get_stripe_api_key():
    return getattr(settings, 'STRIPE_SECRET_KEY', None)


def create_stripe_customer(email, name):
    if stripe is None:
        # In development, allow creating a fake customer so local flows can be tested
        if getattr(settings, 'DEBUG', False):
            return {'id': f'fake_cust_{uuid.uuid4().hex}', 'email': email, 'name': name}
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    return stripe.Customer.create(email=email, name=name)


def create_payment_intent(amount, currency, customer_id):
    if stripe is None:
        if getattr(settings, 'DEBUG', False):
            # return a fake payment intent for local development
            fake_id = f'pi_{uuid.uuid4().hex}'
            fake_secret = uuid.uuid4().hex
            fake = {
                'id': fake_id,
                # client_secret format expected by stripe.js: <intent_id>_secret_<secret>
                'client_secret': f'{fake_id}_secret_{fake_secret}',
                'amount': amount,
                'currency': currency,
                'customer': customer_id,
                'status': 'requires_payment_method',
            }
            return fake
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    try:
        return stripe.PaymentIntent.create(
            amount=amount,
            currency=currency,
            customer=customer_id,
            automatic_payment_methods={'enabled': True},
        )
    except Exception as e:
        # Handle Stripe minimum amount error gracefully
        try:
            from stripe.error import InvalidRequestError
            if isinstance(e, InvalidRequestError):
                msg = str(e)
                if 'convert to at least' in msg or 'Amount must convert to at least' in msg:
                    raise ValueError('El monto es demasiado pequeño para procesarse en Stripe; incrementa el monto mínimo (equivalente aprox. $0.50 USD).')
        except Exception:
            pass
        raise


def create_payment_intent_with_metadata(amount, currency, customer_id, metadata=None, payment_method_types=None, **extra):
    """Create a PaymentIntent and attach metadata (e.g., internal payment_id)."""
    if stripe is None:
        if getattr(settings, 'DEBUG', False):
            fake_id = f'pi_{uuid.uuid4().hex}'
            fake_secret = uuid.uuid4().hex
            fake = {
                'id': fake_id,
                'client_secret': f'{fake_id}_secret_{fake_secret}',
                'amount': amount,
                'currency': currency,
                'customer': customer_id,
                'metadata': metadata or {},
                'payment_method_types': list(payment_method_types) if payment_method_types is not None else ['card'],
                'status': 'requires_payment_method',
            }
            # Attach any extra keys to mimic Stripe response
            if extra:
                try:
                    fake.update({k: json.dumps(v) if not isinstance(v, (str, int, float, bool, list, dict)) else v for k, v in extra.items()})
                except Exception:
                    fake.update(extra)
            return fake
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    kwargs = dict(
        amount=amount,
        currency=currency,
        customer=customer_id,
        # By default allow automatic methods unless caller specifies explicit types
        automatic_payment_methods={'enabled': True} if payment_method_types is None else None,
    )
    if metadata:
        kwargs['metadata'] = metadata
    # If caller provided explicit payment_method_types, set them and remove automatic
    if payment_method_types is not None:
        # ensure it's a list
        kwargs.pop('automatic_payment_methods', None)
        kwargs['payment_method_types'] = list(payment_method_types)
    else:
        # leave automatic set
        pass
    # Remove None values
    kwargs = {k: v for k, v in kwargs.items() if v is not None}
    # Merge extra options (confirm, return_url, etc.)
    if extra:
        kwargs.update(extra)
    try:
        return stripe.PaymentIntent.create(**kwargs)
    except Exception as e:
        # Translate common Stripe invalid-request errors about minimum amount
        try:
            from stripe.error import InvalidRequestError
            if isinstance(e, InvalidRequestError):
                msg = str(e)
                if 'convert to at least' in msg or 'Amount must convert to at least' in msg:
                    # Raise a ValueError that views can catch and return a 400
                    raise ValueError('El monto es demasiado pequeño para procesarse en Stripe; aumenta el monto mínimo equivalente a $0.50 USD o usa otra moneda.')
        except Exception:
            # ignore import or check errors and re-raise original
            pass
        # re-raise original exception for other handlers
        raise


def create_checkout_session(line_items, success_url, cancel_url, mode='payment', customer=None, customer_email=None, subscription_data=None, metadata=None, ui_mode=None, **extra):
    """Create a Stripe Checkout Session. line_items is a list of dicts as stripe expects.

    Accepts optional `ui_mode` (e.g., 'embedded') and any extra kwargs which will be
    forwarded to stripe.checkout.Session.create. This keeps compatibility and allows
    the view to request embedded Checkout or other new params without changing utils again.
    """
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    kwargs = dict(
        payment_method_types=['card'],
        line_items=line_items,
        mode=mode,
        success_url=success_url,
        cancel_url=cancel_url,
    )
    if customer:
        kwargs['customer'] = customer
    if customer_email:
        # allow creating a session for a not-yet-created customer by providing email
        kwargs['customer_email'] = customer_email
    if subscription_data:
        # passthrough subscription_data dict (e.g., {'trial_period_days': 7})
        kwargs['subscription_data'] = subscription_data
    if metadata:
        kwargs['metadata'] = metadata
    # allow ui_mode and other extra parameters to be passed through
    if ui_mode:
        kwargs['ui_mode'] = ui_mode
    if extra:
        kwargs.update(extra)
    return stripe.checkout.Session.create(**kwargs)


def get_user_display_name(user):
    """Return a human-friendly name for a user.

    Works for different user shapes used in this project: prefer `persona.nombre/apellido`
    when available, then try `get_full_name`, then username, then email.
    """
    if not user:
        return ''
    try:
        persona = getattr(user, 'persona', None)
        if persona is not None:
            nombre = getattr(persona, 'nombre', '') or ''
            apellido = getattr(persona, 'apellido', '') or ''
            full = f"{nombre} {apellido}".strip()
            if full:
                return full
    except Exception:
        pass
    try:
        # Django User may provide get_full_name()
        if hasattr(user, 'get_full_name'):
            full = user.get_full_name()
            if full:
                return full
    except Exception:
        pass
    try:
        if getattr(user, 'username', None):
            return user.username
    except Exception:
        pass
    try:
        return getattr(user, 'email', '') or ''
    except Exception:
        return ''


def get_user_email(user):
    try:
        return getattr(user, 'email', None) or (getattr(user, 'persona', None) and getattr(user.persona, 'email', None))
    except Exception:
        return None


def create_product(name, description=None):
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    return stripe.Product.create(name=name, description=description or '')


def create_price(product_id, unit_amount, currency='usd', recurring=None):
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    params = dict(product=product_id, unit_amount=unit_amount, currency=currency)
    if recurring:
        params['recurring'] = recurring
    return stripe.Price.create(**params)


def create_subscription(customer_id, price_id):
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    return stripe.Subscription.create(customer=customer_id, items=[{'price': price_id}])


def safe_stripe_call(fn, *args, **kwargs):
    """Wrapper to call stripe functions and handle common Stripe exceptions."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        # Optionally, you could parse stripe.error.* exceptions
        raise


def create_refund(payment_intent_id, amount=None):
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    params = {'payment_intent': payment_intent_id}
    if amount:
        params['amount'] = amount
    return stripe.Refund.create(**params)



def construct_webhook_event(payload, sig_header, webhook_secret):
    if stripe is None:
        raise RuntimeError('stripe library not installed')
    stripe.api_key = get_stripe_api_key()
    if webhook_secret:
        return stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    return stripe.Event.construct_from(payload, stripe.api_key)


# --- Additional helpers: risk, retries, metrics, caching ---
# Note: removed Celery import/decorator here; `check_expiring_cards` is a regular
# function that can be invoked from a management command, cron, systemd timer,
# django-crontab or any scheduler. See module bottom for instructions.

import logging
from django.core.cache import cache
import importlib
from django.core.mail import send_mail




def evaluate_payment_risk(payment_intent, user_data=None):
    """Lightweight risk heuristic. Returns an integer risk score."""
    score = 0
    try:
        amount = getattr(payment_intent, 'amount', None) or (payment_intent.get('amount') if isinstance(payment_intent, dict) else None)
        if amount and int(amount) > 1_000_00:  # > $1,000
            score += 2
        # IP vs billing country heuristic
        if user_data:
            ip_country = user_data.get('ip_country')
            billing_country = user_data.get('billing_country')
            if ip_country and billing_country and ip_country != billing_country:
                score += 1
    except Exception:
        logging.exception('evaluate_payment_risk failed')
    return score


def retry_payment(payment):
    """Attempt a simple retry: retrieve PaymentIntent and if status indicates success, update local payment.
    This is a best-effort helper and should be invoked from a task/command.
    """
    try:
        if stripe is None:
            logging.warning('stripe not installed, cannot retry payment')
            return False
        stripe.api_key = get_stripe_api_key()
        if not payment.stripe_payment_intent:
            return False
        intent = stripe.PaymentIntent.retrieve(payment.stripe_payment_intent)
        status = intent.get('status') if isinstance(intent, dict) else getattr(intent, 'status', None)
        if status in ('succeeded', 'requires_capture'):
            # Mark payment as succeeded and record timestamp so UI and reports
            # can reliably show when payment was actually collected. This is
            # used when webhooks are not available or reconciliation runs
            # after-the-fact.
            try:
                from django.utils import timezone
                payment.status = 'succeeded'
                payment.paid_at = timezone.now()
                payment.save()
            except Exception:
                # Fallback: still set status if timestamp assignment fails
                try:
                    payment.status = 'succeeded'
                    payment.save()
                except Exception:
                    logging.exception('Failed saving payment state in retry_payment for %s', getattr(payment, 'id', None))
            return True
    except Exception:
        logging.exception('retry_payment failed for %s', getattr(payment, 'id', None))
    return False


def track_payment_metrics(payment):
    """Very small metrics shim: logs counters for later integration with a metrics backend."""
    try:
        logging.info('metric:payments.total 1')
        logging.info(f"metric:payments.status.{payment.status} 1")
        logging.info(f"metric:payments.amount {getattr(payment, 'amount', 0)}")
    except Exception:
        logging.exception('track_payment_metrics failed')


def get_customer_payment_methods(customer_id, force_refresh=False):
    """Return cached payment methods for a Stripe customer, fallback to Stripe call if needed.
    Cache duration: 1 hour.
    """
    cache_key = f'customer_payment_methods:{customer_id}'
    try:
        if not force_refresh:
            cached = cache.get(cache_key)
            if cached is not None:
                return cached
    except Exception:
        # cache may not be configured; continue
        pass

    if stripe is None:
        return []
    try:
        stripe.api_key = get_stripe_api_key()
        pm_list = stripe.PaymentMethod.list(customer=customer_id, type='card')
        methods = pm_list.data if hasattr(pm_list, 'data') else (pm_list.get('data') if isinstance(pm_list, dict) else [])
        try:
            cache.set(cache_key, methods, 3600)
        except Exception:
            pass
        return methods
    except Exception:
        logging.exception('get_customer_payment_methods failed')
        return []


# --- Monitoring and compliance helpers ---
def create_alert_rule(name, condition, severity='warning'):
    """Create an alert rule in the configured monitoring system.
    This is a no-op stub unless a real monitoring client is configured.
    """
    try:
        # If you have a monitoring client configured in settings, call it
        client = getattr(settings, 'MONITORING_CLIENT', None)
        if client and hasattr(client, 'create_alert'):
            client.create_alert(name=name, condition=condition, severity=severity)
            return True
    except Exception:
        logging.exception('create_alert_rule failed')
    # Fallback: log the rule
    logging.info('Alert rule (stub): %s %s %s', name, condition, severity)
    return False


def setup_payment_monitoring():
    """Configure a few sensible alert rules for payments."""
    create_alert_rule('high_decline_rate', 'payment_decline_rate > 0.15', 'critical')
    create_alert_rule('large_transaction', 'payment_amount > 10000', 'warning')
    create_alert_rule('stripe_api_errors', 'error_count > 5 in 5m', 'critical')
    return True


def log_pii_access(user, payment_data, purpose, request=None):
    """Record access to PII for compliance reasons."""
    try:
        from .models import ComplianceLog
        ip = None
        if request:
            ip = request.META.get('REMOTE_ADDR')
        ComplianceLog.objects.create(
            user=(user if hasattr(user, 'pk') else None),
            data_accessed=str(payment_data)[:2000],
            purpose=purpose,
            ip_address=ip
        )
    except Exception:
        logging.exception('log_pii_access failed')
        return False
    return True


def create_support_ticket_for_payment_issue(payment, issue_type, description):
    """Create a support ticket in the external ticket system if configured.
    Fallback: send an email to support and write the ticket id into payment.support_ticket_id.
    """
    try:
        ticket_id = None
        # Try dynamic import of optional ticket system client
        try:
            _ticket_system_api = importlib.import_module('ticket_system_api')
        except Exception:
            _ticket_system_api = None

        if _ticket_system_api is not None and hasattr(_ticket_system_api, 'create_ticket'):
            ticket_data = {
                'subject': f"Payment Issue: {issue_type} - {payment.id}",
                'description': description,
                'payment_id': payment.id,
                'customer_email': getattr(payment, 'usuario').email if getattr(payment, 'usuario', None) else None,
                'amount': payment.amount,
                'priority': 'high' if payment.amount > 1000 else 'medium'
            }
            ticket_id = _ticket_system_api.create_ticket(ticket_data)
        else:
            # Email fallback to support address
            support_email = getattr(settings, 'SUPPORT_EMAIL', None) or getattr(settings, 'DEFAULT_FROM_EMAIL', None)
            if support_email:
                send_mail(f"[Support] Payment Issue {payment.id}", description, None, [support_email])
                ticket_id = f'email-{payment.id}'

        if ticket_id:
            payment.support_ticket_id = str(ticket_id)
            payment.save(update_fields=['support_ticket_id'])
            return ticket_id
    except Exception:
        logging.exception('create_support_ticket_for_payment_issue failed')
    return None


def format_api_error(exc, public_message=None):
    """Log the full exception and return a sanitized dict suitable for API responses.

    - exc: exception instance
    - public_message: optional string to expose to clients; if None, a generic message is returned.
    """
    try:
        import logging, traceback
        logger = logging.getLogger('apps.finanzas.api')
        logger.exception('API error: %s', exc)
        # optionally send to Sentry if configured (SENTRY_DSN via logging integration)
    except Exception:
        pass
    if public_message:
        return {'error': public_message}
    return {'error': 'Internal server error'}


def send_invoice_email(invoice, request=None, from_email=None, to_email=None):
    """Attempt to send an invoice email with attachment.

    Returns (success: bool, error_message: str|None).
    This centralizes the logic used in the view and in management commands.
    """
    try:
        from django.template.loader import render_to_string
        from django.template.exceptions import TemplateDoesNotExist
        import os
        import logging
        from django.conf import settings
        from django.core.mail import send_mail, EmailMultiAlternatives
        from django.utils import timezone

        # ensure PDF exists
        media_path = None
        if invoice.pdf_url:
            rel = invoice.pdf_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\')
            media_path = os.path.join(getattr(settings, 'MEDIA_ROOT', ''), rel)

        if not media_path or not os.path.exists(media_path):
            try:
                invoice.generate_pdf_qr()
                rel = invoice.pdf_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\')
                media_path = os.path.join(getattr(settings, 'MEDIA_ROOT', ''), rel)
            except Exception:
                media_path = None

        download_url = None
        if request:
            try:
                download_url = request.build_absolute_uri(f'/api/finanzas/invoices/{invoice.id}/download/')
            except Exception:
                download_url = None

        # build pay_url pointing to frontend pay page if configured, else to an internal checkout path
        front = getattr(settings, 'FRONTEND_URL', None)
        pay_url = None
        if front:
            pay_url = f"{front.rstrip('/')}/pay?invoice_id={invoice.id}"
        else:
            if request:
                try:
                    pay_url = request.build_absolute_uri(f'/payments/checkout/?invoice_id={invoice.id}')
                except Exception:
                    pay_url = None

        ctx = {
            'invoice': invoice,
            'download_url': download_url,
            'pay_url': pay_url,
            'site_name': getattr(settings, 'SITE_NAME', 'Edificio'),
            'company_logo_url': getattr(settings, 'COMPANY_LOGO_URL', None),
            'company_address': getattr(settings, 'COMPANY_ADDRESS', None),
        }

        subject = f"Factura #{invoice.id} - {invoice.amount/100:.2f} {invoice.currency.upper()}"
        try:
            text_body = render_to_string('finanzas/invoice_email.txt', ctx)
        except TemplateDoesNotExist:
            text_body = f"Factura #{invoice.id}\nMonto: {invoice.amount/100:.2f} {invoice.currency.upper()}\n\n{invoice.description}"
        try:
            html_body = render_to_string('finanzas/invoice_email.html', ctx)
        except TemplateDoesNotExist:
            html_body = f"<p>Factura <strong>#{invoice.id}</strong></p><p>Monto: {invoice.amount/100:.2f} {invoice.currency.upper()}</p><p>{invoice.description}</p>"

        if not from_email:
            from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)
        if not to_email:
            to_email = [getattr(invoice.usuario, 'email', None)] if getattr(invoice.usuario, 'email', None) else None

        if not to_email:
            # nothing to do
            return False, 'No recipient email configured for invoice user'

        email = None
        try:
            email = EmailMultiAlternatives(subject=subject, body=text_body, from_email=from_email, to=to_email)
            email.attach_alternative(html_body, 'text/html')
        except Exception:
            logging.exception('Failed to construct EmailMultiAlternatives for invoice %s', invoice.id)
            try:
                send_mail(subject, text_body, from_email, to_email)
                invoice.email_sent = True
                invoice.email_sent_at = timezone.now()
                invoice.email_error = ''
                invoice.save(update_fields=['email_sent', 'email_sent_at', 'email_error'])
                return True, None
            except Exception as exc:
                logging.exception('Fallback send_mail also failed for invoice %s', invoice.id)
                invoice.email_sent = False
                invoice.email_error = str(exc)
                invoice.save(update_fields=['email_sent', 'email_error'])
                return False, str(exc)

        # attach PDF if exists
        if email and media_path and os.path.exists(media_path):
            try:
                with open(media_path, 'rb') as pdf_f:
                    pdf_data = pdf_f.read()
                try:
                    email.attach(os.path.basename(media_path), pdf_data, 'application/pdf')
                except Exception:
                    try:
                        email.attach(os.path.basename(media_path), pdf_data)
                    except Exception:
                        logging.exception('Failed to attach invoice PDF for invoice %s', invoice.id)
            except Exception:
                logging.exception('Failed to read invoice PDF for invoice %s', invoice.id)

        try:
            email.send(fail_silently=False)
            invoice.email_sent = True
            invoice.email_sent_at = timezone.now()
            invoice.email_error = ''
            invoice.save(update_fields=['email_sent', 'email_sent_at', 'email_error'])
            return True, None
        except Exception as exc:
            logging.exception('Failed to send invoice email for invoice %s', invoice.id)
            invoice.email_sent = False
            invoice.email_error = str(exc)
            invoice.save(update_fields=['email_sent', 'email_error'])
            return False, str(exc)
    except Exception as exc:
        try:
            import logging
            logging.exception('Unhandled error in send_invoice_email for invoice %s: %s', getattr(invoice, 'id', None), exc)
        except Exception:
            pass
        return False, str(exc)


# --- Multi-currency helpers ---
import decimal
import requests
from django.utils import timezone


def get_current_exchange_rate(source_currency, target_currency='USD'):
    """Obtener tasa de cambio usando exchangerate.host como fallback.
    Retorna un Decimal.
    """
    source = (source_currency or 'USD').upper()
    target = (target_currency or 'USD').upper()
    # Allow overriding via settings for tests or fixed rates
    override = getattr(settings, 'EXCHANGE_RATES_OVERRIDE', None)
    if override and override.get(f"{source}_{target}"):
        return decimal.Decimal(str(override.get(f"{source}_{target}")))
    try:
        resp = requests.get(f'https://api.exchangerate.host/convert?from={source}&to={target}&amount=1')
        if resp.status_code == 200:
            data = resp.json()
            rate = decimal.Decimal(str(data.get('info', {}).get('rate', 1)))
            return rate
    except Exception:
        logging.exception('get_current_exchange_rate failed, falling back to 1')
    return decimal.Decimal('1')


def handle_multi_currency_payment(amount, source_currency, target_currency='USD', payment_instance=None):
    """Convert amount (in cents) from source_currency to target_currency and persist a CurrencyConversion record if payment_instance provided."""
    rate = get_current_exchange_rate(source_currency, target_currency)
    # amount is in cents (int). Convert using rate, keep integer cents
    converted = int(decimal.Decimal(int(amount)) * rate)
    # persist
    try:
        if payment_instance is not None:
            from .models import CurrencyConversion
            conv = CurrencyConversion.objects.create(
                payment=payment_instance,
                original_amount=int(amount),
                original_currency=source_currency,
                converted_amount=int(converted),
                target_currency=target_currency,
                exchange_rate=rate,
            )
            return {
                'original_amount': int(amount),
                'original_currency': source_currency,
                'converted_amount': int(converted),
                'target_currency': target_currency,
                'exchange_rate': rate,
                'conversion_timestamp': conv.conversion_timestamp,
            }
    except Exception:
        logging.exception('handle_multi_currency_payment persistence failed')
    return {
        'original_amount': int(amount),
        'original_currency': source_currency,
        'converted_amount': int(converted),
        'target_currency': target_currency,
        'exchange_rate': rate,
        'conversion_timestamp': timezone.now(),
    }


# --- Payment processor routing helpers ---
def get_processor_success_rates(last_hours=24):
    """Return a dict of processor->success_rate (0..1). This is a stub backed by cache.
    Real implementation would query metrics backend.
    """
    try:
        rates = cache.get('processor_success_rates')
        if rates:
            return rates
    except Exception:
        pass
    # default stub
    default = {
        'processor_a': 0.98,
        'processor_b': 0.95,
        'processor_c': 0.90,
    }
    try:
        cache.set('processor_success_rates', default, 300)
    except Exception:
        pass
    return default


def select_optimal_payment_processor(payment_data):
    HIGH_VALUE_THRESHOLD = getattr(settings, 'HIGH_VALUE_THRESHOLD', 1000 * 100)  # cents
    HIGH_RISK_COUNTRIES = getattr(settings, 'HIGH_RISK_COUNTRIES', [])
    amount = payment_data.get('amount', 0)
    country = payment_data.get('country')
    if amount and int(amount) > HIGH_VALUE_THRESHOLD:
        return 'processor_a'
    if country and country in HIGH_RISK_COUNTRIES:
        return 'processor_c'
    rates = get_processor_success_rates()
    return max(rates, key=rates.get)


# --- Address validation (optional external service) ---
def validate_billing_address(address_data):
    """Validate billing address using optional configured service in settings.
    If no service configured, assume valid and return normalized data.
    """
    service = getattr(settings, 'ADDRESS_VALIDATION_SERVICE', None)
    if service and hasattr(service, 'verify'):
        res = service.verify(address_data)
        if res.get('is_valid'):
            return res.get('normalized_address')
        raise ValueError(res.get('error_message', 'Invalid address'))
    # fallback: basic normalization
    normalized = {
        'line1': address_data.get('line1', '').strip(),
        'line2': address_data.get('line2', '').strip(),
        'city': address_data.get('city', '').strip(),
        'state': address_data.get('state', '').strip(),
        'postal_code': address_data.get('postal_code', '').strip(),
        'country': address_data.get('country', '').upper().strip() if address_data.get('country') else '',
    }
    return normalized


# --- Card lifecycle check ---
def check_expiring_cards():
    """Find cards expiring in the next 30 days and notify owners/administrators.
    This uses Tarjeta.expiry_month/year fields.
    """
    try:
        from django.utils import timezone as _tz
        from datetime import timedelta
        from .models import Tarjeta
        now = _tz.now()
        threshold = now + timedelta(days=30)
        # naive check: loop all cards and compare expiry
        for card in Tarjeta.objects.all():
            if card.expiry_year and card.expiry_month:
                # build a date on the last day of expiry month
                exp_date = _tz.datetime(card.expiry_year, card.expiry_month, 1)
                if exp_date <= threshold:
                    # notify user by email; best-effort
                    try:
                        user = card.cuenta_financiera.usuario
                        send_mail('Tarjeta por expirar', f'Tu tarjeta ****{card.ultimos_digitos} expira pronto.', None, [user.email])
                    except Exception:
                        logging.exception('Failed notifying about expiring card %s', card.id)
    except Exception:
        logging.exception('check_expiring_cards failed')


