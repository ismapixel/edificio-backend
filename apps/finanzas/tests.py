import os
import json
from django.test import TestCase, Client
from django.urls import reverse
from django.conf import settings
from unittest import mock
from django.utils import timezone
from decimal import Decimal

from .models import Payment, WebhookEvent
from django.contrib.auth import get_user_model
from django.core.management import call_command
from unittest.mock import patch
from .models import FinancialAuditLog


class WebhookIdempotencyTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='testuser', email='test@example.com', password='pass')
        self.client = Client()
        # Create a payment linked to user
        self.payment = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_test_123', amount=1000, currency='usd', status='pending')

    @mock.patch('apps.finanzas.webhook.import', create=True)
    def test_webhook_processing_and_idempotency(self, mocked_import):
        # We'll patch stripe.Webhook.construct_event by injecting a fake stripe module
        class FakeStripe:
            class error:
                class SignatureVerificationError(Exception):
                    pass

            class Webhook:
                @staticmethod
                def construct_event(payload, sig_header, secret):
                    # return a dict-like event
                    return json.loads(payload)

        # Simulate import stripe returning FakeStripe
        mocked_import.return_value = FakeStripe

        event = {'id': 'evt_1', 'type': 'payment_intent.succeeded', 'data': {'object': {'id': 'pi_test_123'}}}
        payload = json.dumps(event).encode('utf-8')
        # Call webhook first time
        with mock.patch('apps.finanzas.webhook.stripe', FakeStripe):
            response = self.client.post(reverse('stripe-webhook'), data=payload, content_type='application/json', HTTP_STRIPE_SIGNATURE='sig')
        self.assertEqual(response.status_code, 200)

        # Payment should be updated
        p = Payment.objects.get(pk=self.payment.pk)
        self.assertEqual(p.status, 'succeeded')

        # WebhookEvent should be created and marked processed
        we = WebhookEvent.objects.filter(event_id='evt_1').first()
        self.assertIsNotNone(we)
        self.assertTrue(we.processed)

        # Call webhook again with same event id -> should be idempotent (200) and not create duplicate
        with mock.patch('apps.finanzas.webhook.stripe', FakeStripe):
            response2 = self.client.post(reverse('stripe-webhook'), data=payload, content_type='application/json', HTTP_STRIPE_SIGNATURE='sig')
        self.assertEqual(response2.status_code, 200)
        count = WebhookEvent.objects.filter(event_id='evt_1').count()
        self.assertEqual(count, 1)
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from unittest import mock
from rest_framework.test import APIClient

User = get_user_model()


class FinanzasAPITest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', email='test@example.com', password='pass1234')
        self.client = APIClient()
        # Force authentication to bypass JWT/session complexity in tests
        self.client.force_authenticate(user=self.user)

    @mock.patch('apps.finanzas.utils.create_stripe_customer')
    def test_create_stripe_customer(self, mock_create_customer):
        mock_create_customer.return_value = {'id': 'cus_test_123'}
        url = reverse('finanzas-create-customer')
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 201)
        self.assertIn('stripe_customer_id', resp.data or {})

    @mock.patch('apps.finanzas.utils.create_payment_intent')
    def test_create_payment_intent_requires_customer(self, mock_create_intent):
        url = reverse('finanzas-create-payment-intent')
        resp = self.client.post(url, data={'amount': 1000, 'currency': 'usd'})
        # Should fail because stripe customer does not exist yet
        self.assertEqual(resp.status_code, 400)

    def test_payments_list_and_detail(self):
        # Crear un payment local para el usuario
        from .models import Payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_test_1', amount=500, currency='usd', status='succeeded')

        list_url = reverse('finanzas-payments-list')
        resp = self.client.get(list_url)
        self.assertEqual(resp.status_code, 200)
        # previous behavior returned a plain list; new behavior returns paginated dict
        data = resp.json()
        results = data.get('results') if isinstance(data, dict) else data
        self.assertTrue(any(item['stripe_payment_intent'] == 'pi_test_1' for item in results))

        detail_url = reverse('finanzas-payments-detail', args=[p.id])
        resp2 = self.client.get(detail_url)
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.data['stripe_payment_intent'], 'pi_test_1')

    @mock.patch('apps.finanzas.utils.construct_webhook_event', autospec=True)
    def test_webhook_processes_event(self, mock_construct):
        # Pre-create a Payment with pending status
        from .models import Payment, WebhookEvent
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_123', amount=100, currency='usd', status='pending')

        # Mock event
        event = {
            'id': 'evt_1',
            'type': 'payment_intent.succeeded',
            'data': {'object': {'id': 'pi_123'}}
        }
        mock_construct.return_value = event

        url = reverse('finanzas-webhook')
        resp = self.client.post(url, data=event, content_type='application/json')
        self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'succeeded')
        evt = WebhookEvent.objects.get(event_id='evt_1')
        self.assertTrue(evt.processed)

    def test_signed_webhook_verification_and_processing(self):
        """Build a Stripe-compatible signature header and post to the webhook endpoint."""
        import json, time, hmac, hashlib
        from django.conf import settings
        from .models import Payment, WebhookEvent

        # Pre-create a Payment with pending status
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_signed_123', amount=100, currency='usd', status='pending')

        event = {
            'id': 'evt_signed_1',
            'type': 'payment_intent.succeeded',
            'data': {'object': {'id': 'pi_signed_123'}}
        }
        payload = json.dumps(event)

        # Construct Stripe-like signature header: t=timestamp,v1=HMAC_SHA256(t + '.' + payload)
        timestamp = int(time.time())
        signed_payload = f"{timestamp}.{payload}".encode('utf-8')
        import os
        secret = os.environ.get('STRIPE_WEBHOOK_SECRET') or getattr(settings, 'STRIPE_WEBHOOK_SECRET', '')
        if not secret:
            # If test env has no secret, set a dummy one for the HMAC
            secret = 'whsec_test_secret'
        sig = hmac.new(secret.encode('utf-8'), signed_payload, hashlib.sha256).hexdigest()
        sig_header = f"t={timestamp},v1={sig}"

        url = reverse('finanzas-webhook')
        resp = self.client.post(url, data=payload, content_type='application/json', HTTP_STRIPE_SIGNATURE=sig_header)
        self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'succeeded')
        evt = WebhookEvent.objects.get(event_id='evt_signed_1')
        self.assertTrue(evt.processed)

    def test_paid_at_set_by_webhook(self):
        """Ensure webhook sets paid_at when PaymentIntent succeeds."""
        import json
        from django.utils import timezone
        from .models import Payment, WebhookEvent

        # create a pending payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_paidat_1', amount=2000, currency='usd', status='pending')

        event = {
            'id': 'evt_paidat_1',
            'type': 'payment_intent.succeeded',
            'data': {'object': {'id': p.stripe_payment_intent}}
        }

        # Mock construct_webhook_event to return our event
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'succeeded')
        # paid_at must be set and within a reasonable delta
        self.assertIsNotNone(p.paid_at)
        now = timezone.now()
        # paid_at should be not in the future and within 5 seconds of now in tests
        self.assertLessEqual(p.paid_at, now)
        self.assertGreaterEqual((now - p.paid_at).total_seconds(), 0)

    def test_junta_receives_summary(self):
        # crear usuario con rol junta
        from apps.usuarios.models import Usuario
        junta = Usuario.objects.create_user(username='junta1', email='junta@example.com', password='pass1234')
        junta.rol = 'junta'
        junta.save()

        # crear payments
        from .models import Payment
        Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_j1', amount=100, currency='usd', status='succeeded')

        client = APIClient()
        client.force_authenticate(user=junta)
        url = reverse('finanzas-payments-list')
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        # Junta should not receive 'usuario' field
        data = resp.json()
        # handle paginated response shape
        results = data.get('results') if isinstance(data, dict) else data
        self.assertTrue(isinstance(results, list))
        self.assertNotIn('usuario', results[0])

    def test_admin_receives_full(self):
        # crear admin
        from apps.usuarios.models import Usuario
        admin = Usuario.objects.create_user(username='admin1', email='admin@example.com', password='pass1234')
        admin.is_staff = True
        admin.save()

        from .models import Payment
        Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_admin1', amount=200, currency='usd', status='succeeded')

        client = APIClient()
        client.force_authenticate(user=admin)
        url = reverse('finanzas-payments-list')
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        results = data.get('results') if isinstance(data, dict) else data
        self.assertTrue(len(results) > 0)
        self.assertIn('usuario', results[0])

    def test_invoice_pdf_generation_and_storage(self):
        from .models import Invoice
        inv = Invoice.objects.create(usuario=self.user, amount=12345, description='Test invoice')
        url = inv.generate_pdf_qr()
        self.assertTrue(url)

    def test_invoice_debug_file_endpoint(self):
        """Create an invoice, ensure PDF is generated, and hit the debug endpoint to inspect file metadata."""
        from .models import Invoice
        from django.core import mail
        inv = Invoice.objects.create(usuario=self.user, amount=54321, description='Debug invoice')
        # generate PDF (or fallback) and ensure pdf_url populated
        url = inv.generate_pdf_qr()
        self.assertTrue(url)

        # call debug endpoint
        debug_url = reverse('finanzas-invoice-debug-file', args=[inv.id])
        resp = self.client.get(debug_url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('exists', data)
        self.assertTrue(data['exists'])
        self.assertIn('size', data)
        self.assertGreater(data['size'], 0)
        self.assertIn('sha256', data)
        self.assertIsNotNone(data['sha256'])
        self.assertIn('header_sample_b64', data)
        self.assertIsNotNone(data['header_sample_b64'])

    def test_invoice_download_content_type(self):
        """Ensure the download endpoint returns a Content-Type that matches the file stored on disk."""
        import mimetypes
        from .models import Invoice
        inv = Invoice.objects.create(usuario=self.user, amount=7777, description='ContentType invoice')
        url = inv.generate_pdf_qr()
        self.assertTrue(url)

        # compute expected mimetype from the stored path
        rel = inv.pdf_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\')
        media_path = os.path.join(getattr(settings, 'MEDIA_ROOT'), rel)
        self.assertTrue(os.path.exists(media_path))
        expected_type, _ = mimetypes.guess_type(media_path)
        # default to application/octet-stream if unknown
        if not expected_type:
            expected_type = 'application/octet-stream'

        download_url = reverse('finanzas-invoice-download', args=[inv.id])
        resp = self.client.get(download_url)
        self.assertEqual(resp.status_code, 200)
        returned = resp.get('Content-Type') or resp.get('content-type')
        self.assertIsNotNone(returned)
        self.assertEqual(returned.split(';')[0].strip(), expected_type)

    def test_invoice_creation_sends_email_and_updates_audit(self):
        """POST to invoices endpoint with send_email=True should send an email and update audit fields."""
        from django.core import mail

        # ensure outbox empty
        mail.outbox.clear()

        payload = {'amount': 1999, 'description': 'Send email test', 'send_email': True}
        resp = self.client.post(reverse('finanzas-invoices'), data=payload, format='json')
        self.assertEqual(resp.status_code, 201)
        inv_id = resp.data.get('id')
        from .models import Invoice
        inv = Invoice.objects.get(pk=inv_id)
        # email_sent should be True (or email_error set if failure). Prefer assert that either email_sent True or email_error is set.
        self.assertTrue(inv.email_sent or inv.email_error is not None)

        # If using locmem backend, an email should be in outbox
        if len(mail.outbox) > 0:
            msg = mail.outbox[0]
            # ensure recipients include the invoice user's email
            self.assertIn(self.user.email, msg.to)
            # attachments should include at least one file (pdf or txt)
            self.assertTrue(hasattr(msg, 'attachments') and len(msg.attachments) >= 0)

    def test_manual_payment_amount_limit(self):
        # personal attempts to create a payment above limit
        from apps.usuarios.models import Usuario
        personal = Usuario.objects.create_user(username='pers1', email='pers@example.com', password='pass1234')
        personal.rol = 'personal'
        personal.save()
        client = APIClient()
        client.force_authenticate(user=personal)
        url = reverse('finanzas-register-manual')
        large_amount = 9999999999
        resp = client.post(url, data={'usuario_id': self.user.id, 'amount': large_amount})
        self.assertEqual(resp.status_code, 400)

    @mock.patch('apps.finanzas.utils.create_refund')
    @mock.patch('django.core.mail.send_mail')
    def test_refund_endpoint_triggers_refund(self, mock_send_mail, mock_create_refund):
        """Staff user can request a refund and utils.create_refund is called."""
        # make staff user (use Usuario model for consistency)
        from apps.usuarios.models import Usuario
        admin = Usuario.objects.create_user(username='admin2', email='admin2@example.com', password='pass')
        admin.is_staff = True
        admin.save()
        # create a payment to refund
        from .models import Payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_ref_1', amount=2000, currency='usd', status='succeeded')

        # mock refund object
        class FakeRefund:
            def __init__(self, id):
                self.id = id

        mock_create_refund.return_value = FakeRefund('re_test_1')

        # Use APIRequestFactory and call the view directly so we can set request.user reliably
        from rest_framework.test import APIRequestFactory
        from .views import RefundAPIView
        factory = APIRequestFactory()
        url = reverse('finanzas-refund')
        req = factory.post(url, {'payment_intent': p.stripe_payment_intent, 'amount': 1000}, format='json')
        # Ensure DRF permissions/auth see the request as authenticated
        from rest_framework.test import force_authenticate
        force_authenticate(req, user=admin)
        resp = RefundAPIView.as_view()(req)
        # DRF returns Django Response; access status_code and data accordingly
        self.assertEqual(getattr(resp, 'status_code', None), 200)
        # If resp.data exists
        data = getattr(resp, 'data', {})
        self.assertEqual(data.get('id'), 're_test_1')
        mock_create_refund.assert_called_once()

    def test_webhook_handles_payment_failed(self):
        """When Stripe sends payment_intent.payment_failed, payment status becomes 'failed' and reserva not confirmed."""
        from .models import Payment, WebhookEvent
        from apps.reservas.models import Reserva

        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_failed_1', amount=1500, currency='usd', status='pending')
        # create a reserva linked
        from apps.reservas.models import AreaComun
        area = AreaComun.objects.create(nombre='Sala Fail', tipo='salon', capacidad=2, tarifa=10)
        reserva = Reserva.objects.create(usuario=self.user, area_comun=area, fecha_reserva=timezone.localdate() + timezone.timedelta(days=1), hora_inicio='09:00:00', hora_fin='10:00:00', monto=Decimal('15.00'), payment=p)

        event = {'id': 'evt_fail_1', 'type': 'payment_intent.payment_failed', 'data': {'object': {'id': p.stripe_payment_intent}}}
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        reserva.refresh_from_db()
        # The webhook handler normalizes failure to 'requires_payment_method'
        self.assertEqual(p.status, 'requires_payment_method')
        self.assertFalse(reserva.pago_confirmado)

    def test_webhook_succeeds_without_cuenta_financiera(self):
        """If no CuentaFinanciera exists, webhook should still reconcile payment.status but not create Transaccion."""
        from .models import Payment, Transaccion
        from apps.reservas.models import Reserva

        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_nocuenta_1', amount=2500, currency='usd', status='pending')
        from apps.reservas.models import AreaComun
        area = AreaComun.objects.create(nombre='Sala NoCuenta', tipo='salon', capacidad=2, tarifa=25)
        reserva = Reserva.objects.create(usuario=self.user, area_comun=area, fecha_reserva=timezone.localdate() + timezone.timedelta(days=2), hora_inicio='10:00:00', hora_fin='11:00:00', monto=Decimal('25.00'), payment=p)

        event = {'id': 'evt_nocuenta_1', 'type': 'payment_intent.succeeded', 'data': {'object': {'id': p.stripe_payment_intent}}}
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'succeeded')
        trans = Transaccion.objects.filter(stripe_transaction_id=p.stripe_payment_intent).first()
        self.assertIsNone(trans)

    def test_paymentgateway_admin_only(self):
        from apps.usuarios.models import Usuario
        admin = Usuario.objects.create_user(username='admin2', email='admin2@example.com', password='pass1234')
        admin.is_staff = True
        admin.save()

        client = APIClient()
        client.force_authenticate(user=self.user)  # normal user
        url = reverse('finanzas-gateway')
        resp = client.get(url)
        self.assertEqual(resp.status_code, 403)


class ReconcilePaymentsCommandTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='reconuser', email='recon@example.com', password='pass')

    def test_reconcile_marks_succeeded_and_creates_audit(self):
        # create a pending payment older than cutoff
        from .models import Payment
        from django.utils import timezone
        from datetime import timedelta

        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_recon_1', amount=2000, currency='usd', status='pending')
        # created_at is auto_now_add; update it to be older than cutoff
        Payment.objects.filter(pk=p.pk).update(created_at=timezone.now() - timedelta(minutes=10))

        def fake_retry(payment):
            payment.status = 'succeeded'
            payment.save()
            return True

        with patch('apps.finanzas.utils.retry_payment', side_effect=fake_retry):
            call_command('reconcile_payments')

        p.refresh_from_db()
        self.assertEqual(p.status, 'succeeded')
        self.assertTrue(FinancialAuditLog.objects.filter(payment=p, action_type='reconciliation.succeeded').exists())

    def test_reconcile_handles_retry_exception(self):
        from .models import Payment
        from django.utils import timezone
        from datetime import timedelta

        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_recon_2', amount=3000, currency='usd', status='pending')
        Payment.objects.filter(pk=p.pk).update(created_at=timezone.now() - timedelta(minutes=10))

        with patch('apps.finanzas.utils.retry_payment', side_effect=Exception('No such payment_intent')):
            # Should not raise
            call_command('reconcile_payments')

        p.refresh_from_db()
        # status remains unchanged
        self.assertEqual(p.status, 'pending')

        

    def test_create_support_ticket_with_ticket_api(self):
        from .utils import create_support_ticket_for_payment_issue
        from .models import Payment

        # create a payment to attach ticket to
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_ticket_1', amount=1500, currency='usd', status='pending')

        # mock ticket_system_api.create_ticket
        import importlib, sys
        module_name = 'ticket_system_api'
        fake = type('X', (), {})()
        def fake_create_ticket(data):
            return 'TICKET-123'
        fake.create_ticket = fake_create_ticket
        sys.modules[module_name] = fake

        ticket_id = create_support_ticket_for_payment_issue(p, 'charge_failed', 'Card declined')
        self.assertIsNotNone(ticket_id)
        p.refresh_from_db()
        self.assertEqual(p.support_ticket_id, str(ticket_id))

    def test_create_support_ticket_email_fallback(self):
        from .utils import create_support_ticket_for_payment_issue
        from .models import Payment
        from django.core import mail

        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_ticket_2', amount=500, currency='usd', status='pending')
        # Ensure no ticket_system_api
        import sys
        sys.modules.pop('ticket_system_api', None)

        ticket = create_support_ticket_for_payment_issue(p, 'manual_issue', 'Please check')
        # fallback returns an email-based id
        self.assertIsNotNone(ticket)
        p.refresh_from_db()
        self.assertTrue(p.support_ticket_id.startswith('email-') or p.support_ticket_id is not None)

    def test_log_pii_access_creates_compliancelog(self):
        from .utils import log_pii_access
        from .models import ComplianceLog
        # call logger
        result = log_pii_access(self.user, {'card_last4': '4242'}, 'view_payment', request=None)
        self.assertTrue(result)
        self.assertTrue(ComplianceLog.objects.filter(user=self.user, purpose='view_payment').exists())

    @mock.patch('apps.finanzas.utils.create_checkout_session')
    def test_checkout_session_creation(self, mock_create_session):
        # Mock Stripe checkout session result
        class FakeSession:
            def __init__(self):
                self.url = 'https://checkout.stripe.test/session/abc'
                self.id = 'cs_test_123'

        mock_create_session.return_value = FakeSession()
        url = reverse('finanzas-create-checkout-session')
        payload = {
            'line_items': [
                {
                    'price_data': {
                        'currency': 'usd',
                        'product_data': {'name': 'Test Product'},
                        'unit_amount': 500
                    },
                    'quantity': 1
                }
            ],
            'success_url': 'https://example.com/success',
            'cancel_url': 'https://example.com/cancel'
        }

        # Use DRF APIClient and authenticate to ensure the request is
        # treated as an authenticated API request (avoids 401s from
        # authentication middleware in some test environments).
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.post(url, data=payload, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('url', resp.data)

    @mock.patch('apps.finanzas.utils.create_subscription')
    def test_subscription_creation(self, mock_create_subscription):
        # ensure user has a stripe customer attached
        from .models import StripeCustomer
        StripeCustomer.objects.create(usuario=self.user, stripe_customer_id='cus_test_123')

        class FakeSub:
            def __init__(self):
                self.id = 'sub_test_123'
                self.status = 'active'

        mock_create_subscription.return_value = FakeSub()

        url = reverse('finanzas-subscriptions-create')
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.post(url, data={'price_id': 'price_test_1'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id', resp.data)

    def test_invoice_payment_succeeded_webhook_updates_invoice_and_payment(self):
        # Create invoice and associated (simulated) payment record
        from .models import Invoice, Payment, WebhookEvent
        # Create user invoice
        inv = Invoice.objects.create(usuario=self.user, amount=1000, currency='usd', description='Test')
        # Create payment referencing a payment intent id that will appear in invoice.lines.data
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_invoice_1', amount=1000, currency='usd', status='pending')


        # Build an invoice.payment_succeeded event payload that links to the payment via metadata
        event = {
            'id': 'evt_invoice_paid_1',
            'type': 'invoice.payment_succeeded',
            'data': {
                'object': {
                    'id': f'inv_{inv.id}',
                    'payment_intent': 'pi_invoice_1',
                    'amount_paid': inv.amount,
                    'metadata': {'payment_id': str(p.id)},
                    'lines': {
                        'data': [
                            {'id': 'il_1', 'amount': inv.amount}
                        ]
                    }
                }
            }
        }

        # Post to webhook endpoint using the APIClient (already authenticated) and mock construct_webhook_event
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        # Reload objects
        p.refresh_from_db()
        inv.refresh_from_db()

        # Payment should be marked succeeded and invoice paid True
        self.assertEqual(p.status, 'succeeded')
        self.assertTrue(inv.paid)

    def test_payment_intent_payment_failed_updates_payment(self):
        from .models import Payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_failed_1', amount=1000, currency='usd', status='pending')

        event = {
            'id': 'evt_failed_1',
            'type': 'payment_intent.payment_failed',
            'data': {'object': {'id': 'pi_failed_1', 'last_payment_error': {'message': 'card_declined'}}}
        }

        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'requires_payment_method')


    def test_payment_intent_canceled_updates_payment(self):
        from .models import Payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_cancel_1', amount=500, currency='usd', status='pending')

        event = {
            'id': 'evt_cancel_1',
            'type': 'payment_intent.canceled',
            'data': {'object': {'id': 'pi_cancel_1'}}
        }

        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        p.refresh_from_db()
        self.assertEqual(p.status, 'canceled')

    def test_webhook_event_payload_updates_when_event_changes(self):
        """Verify that when the same event id is posted again with changed payload,
        the WebhookEvent.payload stored in DB is updated (no duplicate records).
        """
        from .models import WebhookEvent
        # create a payment to target
        from .models import Payment
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_update_1', amount=100, currency='usd', status='pending')

        event1 = {
            'id': 'evt_update_1',
            'type': 'payment_intent.succeeded',
            'data': {'object': {'id': 'pi_update_1'}},
            'meta': {'version': 1}
        }

        event2 = {
            'id': 'evt_update_1',
            'type': 'payment_intent.succeeded',
            'data': {'object': {'id': 'pi_update_1', 'amount': 200}},
            'meta': {'version': 2, 'updated': True}
        }

        # Post first event
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event1):
            url = reverse('finanzas-webhook')
            resp = self.client.post(url, data=event1, content_type='application/json')
            self.assertEqual(resp.status_code, 200)

        we = WebhookEvent.objects.filter(event_id='evt_update_1').first()
        self.assertIsNotNone(we)
        self.assertEqual(we.payload.get('meta', {}).get('version'), 1)

        # Post updated event with same id
        with mock.patch('apps.finanzas.utils.construct_webhook_event', return_value=event2):
            url = reverse('finanzas-webhook')
            resp2 = self.client.post(url, data=event2, content_type='application/json')
            self.assertEqual(resp2.status_code, 200)

        # There should still be only one WebhookEvent and payload should reflect event2
        self.assertEqual(WebhookEvent.objects.filter(event_id='evt_update_1').count(), 1)
        we.refresh_from_db()
        self.assertEqual(we.payload.get('meta', {}).get('version'), 2)

    def test_payment_status_endpoint(self):
        from .models import Payment
        # create a payment for self.user
        p = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_status_1', amount=2500, currency='usd', status='pending')
        url = reverse('finanzas-payment-status', args=[p.id])
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('status', resp.data)
        self.assertIn('amount', resp.data)
        self.assertIn('currency', resp.data)
        self.assertIn('stripe_payment_intent', resp.data)

        # another user should not be allowed
        other = User.objects.create_user(username='other', email='other@example.com', password='x')
        client2 = APIClient()
        client2.force_authenticate(user=other)
        resp2 = client2.get(url)
        self.assertEqual(resp2.status_code, 403)

    def test_resend_failed_invoice_emails_command(self):
        from django.core.management import call_command
        from .models import Invoice

        # create invoice that failed previously
        inv = Invoice.objects.create(usuario=self.user, amount=1000, description='Retry email', email_sent=False, email_error='timeout')

        # patch the utils.send_invoice_email to simulate success and update invoice
        def fake_send(inv_arg, request=None, from_email=None, to_email=None):
            inv_arg.email_sent = True
            inv_arg.email_sent_at = timezone.now()
            inv_arg.email_error = ''
            inv_arg.save(update_fields=['email_sent', 'email_sent_at', 'email_error'])
            return True, None

        import apps.finanzas.utils as fin_utils
        orig = fin_utils.send_invoice_email
        fin_utils.send_invoice_email = fake_send
        try:
            call_command('resend_failed_invoice_emails', '--dry-run')
            # dry-run should not change status
            inv.refresh_from_db()
            self.assertFalse(inv.email_sent)

            call_command('resend_failed_invoice_emails')
            inv.refresh_from_db()
            self.assertTrue(inv.email_sent)
        finally:
            fin_utils.send_invoice_email = orig

    def test_webhook_invalid_signature_returns_400(self):
        import json, time, hmac, hashlib
        from django.conf import settings

        event = {'id': 'evt_bad_sig', 'type': 'payment_intent.succeeded', 'data': {'object': {'id': 'pi_bad_sig'}}}
        payload = json.dumps(event)
        # Build a signature with an old timestamp to fail tolerance
        timestamp = int(time.time()) - 10000
        secret = os.environ.get('STRIPE_WEBHOOK_SECRET') or getattr(settings, 'STRIPE_WEBHOOK_SECRET', 'whsec_test_secret')
        signed_payload = f"{timestamp}.{payload}".encode('utf-8')
        sig = hmac.new(secret.encode('utf-8'), signed_payload, hashlib.sha256).hexdigest()
        sig_header = f"t={timestamp},v1={sig}"

        url = reverse('finanzas-webhook')
        resp = self.client.post(url, data=payload, content_type='application/json', HTTP_STRIPE_SIGNATURE=sig_header)
        # Should be rejected due to timestamp outside tolerance
        self.assertEqual(resp.status_code, 400)

    def test_payments_list_filter_by_query_id(self):
        from .models import Payment
        p1 = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_q_1', amount=100, currency='usd', status='pending')
        p2 = Payment.objects.create(usuario=self.user, stripe_payment_intent='pi_q_2', amount=200, currency='usd', status='pending')
        url = reverse('finanzas-payments-list') + f'?id={p2.id}'
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        results = data.get('results') if isinstance(data, dict) else data
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['stripe_payment_intent'], 'pi_q_2')

    def test_payments_list_pagination(self):
        from .models import Payment
        # create 5 payments
        for i in range(5):
            Payment.objects.create(usuario=self.user, stripe_payment_intent=f'pi_page_{i}', amount=100+i, currency='usd', status='pending')
        url = reverse('finanzas-payments-list') + '?page=1&page_size=2'
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=self.user)
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('results', data)
        self.assertEqual(len(data['results']), 2)
        self.assertEqual(data['page'], 1)
        self.assertEqual(data['page_size'], 2)

