from django.core.management.base import BaseCommand
from django.conf import settings
from django.utils import timezone
import logging

from apps.finanzas.models import Invoice
from apps.finanzas import utils as fin_utils

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Reenviar facturas cuyo envío por email falló (email_sent=False y email_error no vacío)."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='No enviar emails; mostrar resumen')
        parser.add_argument('--limit', type=int, default=100, help='Máximo de facturas a procesar')

    def handle(self, *args, **options):
        dry_run = options.get('dry_run')
        limit = options.get('limit') or 100

        qs = Invoice.objects.filter(email_sent=False).exclude(email_error__isnull=True).order_by('issued_at')[:limit]
        count = qs.count()
        if count == 0:
            self.stdout.write(self.style.SUCCESS('No se encontraron facturas fallidas para reenviar.'))
            return

        self.stdout.write(f'Found {count} failed invoice(s) to retry')

        for inv in qs:
            self.stdout.write(f'- Invoice {inv.id} user={getattr(inv.usuario, "email", None)} error={inv.email_error}')
            if dry_run:
                continue
            try:
                success, err = fin_utils.send_invoice_email(inv)
                if success:
                    self.stdout.write(self.style.SUCCESS(f'Email re-sent for invoice {inv.id}'))
                else:
                    self.stdout.write(self.style.ERROR(f'Failed to resend invoice {inv.id}: {err}'))
            except Exception as exc:
                logger.exception('Unexpected error resending invoice %s', inv.id)
                self.stderr.write(f'Unexpected error for invoice {inv.id}: {exc}')
