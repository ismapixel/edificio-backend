from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
import logging
from django.conf import settings

try:
    import stripe
except Exception:
    stripe = None

from apps.finanzas.models import Payment, FinancialAuditLog
from apps.finanzas import utils as fin_utils


class Command(BaseCommand):
    help = 'Reconcile pending Stripe payments by querying Stripe for PaymentIntent status.'

    def add_arguments(self, parser):
        parser.add_argument('--age-minutes', '--age_minutes', dest='age_minutes', type=int, default=5,
                            help='Only consider payments older than this many minutes')
        parser.add_argument('--limit', '-n', dest='limit', type=int, default=100,
                            help='Maximum number of payments to process')

    def handle(self, *args, **options):
        age_minutes = options.get('age_minutes') or 5
        limit = options.get('limit') or 100

        cutoff = timezone.now() - timedelta(minutes=age_minutes)
        qs = Payment.objects.exclude(status='succeeded').filter(created_at__lte=cutoff).select_related('usuario').order_by('created_at')[:limit]

        total = qs.count()
        self.stdout.write(self.style.NOTICE(f'Found {total} payments to reconcile (older than {age_minutes} minutes)'))

        processed = 0
        succeeded = 0
        for p in qs:
            processed += 1
            try:
                logging.info('Reconciling payment id=%s intent=%s status=%s', getattr(p, 'id', None), getattr(p, 'stripe_payment_intent', None), p.status)
                try:
                    ok = fin_utils.retry_payment(p)
                except Exception as e:
                    # Ensure that stripe exceptions (or others) don't break the loop
                    # Log a concise error message without printing a full traceback to stdout
                    logging.error('retry_payment raised an exception for payment %s: %s', getattr(p, 'id', None), str(e))
                    ok = False

                if ok:
                    succeeded += 1
                    # Create an audit log for reconciliation
                    try:
                        FinancialAuditLog.objects.create(
                            action_type='reconciliation.succeeded',
                            amount=(getattr(p, 'amount', None) / 100.0) if getattr(p, 'amount', None) else None,
                            user=getattr(p, 'usuario', None),
                            payment=p,
                            before_state={'status': 'pending'},
                            after_state={'status': 'succeeded'},
                            notes='Auto-reconciled by management command'
                        )
                    except Exception:
                        logging.exception('Failed creating FinancialAuditLog for payment %s', getattr(p, 'id', None))
                else:
                    logging.info('Payment %s not reconciled via Stripe API (still pending or not found)', getattr(p, 'id', None))
            except Exception:
                logging.exception('Error reconciling payment %s', getattr(p, 'id', None))
                # If many failures occur, optionally create a support ticket
                try:
                    fin_utils.create_support_ticket_for_payment_issue(p, 'reconciliation_error', 'Automatic reconciliation failed; manual review required')
                except Exception:
                    logging.debug('Failed creating support ticket for payment %s', getattr(p, 'id', None))

        self.stdout.write(self.style.SUCCESS(f'Reconciled {succeeded}/{processed} payments'))

