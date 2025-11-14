from django.core.management.base import BaseCommand
from django.conf import settings
from django.utils import timezone
from django.core.mail import send_mail
from django.db.models import Sum
import logging

from apps.finanzas.models import Payment

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Busca pagos pendientes que exceden el límite configurable y notifica al equipo. "
        "Útil para detectar cobros que Stripe rechazará por ser demasiado grandes."
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='No enviar emails; imprimir resultados')
        parser.add_argument('--days', type=int, default=7, help='Sólo considerar pagos creados hace más de N días (default 7)')
        parser.add_argument('--min-amount-cents', type=int, default=getattr(settings, 'STRIPE_MAX_AMOUNT_CENTS', 99_999_999), help='Umbral en céntimos para considerar un pago grande (por defecto STRIPE_MAX_AMOUNT_CENTS)')
        parser.add_argument('--limit', type=int, default=200, help='Máximo de pagos a incluir en la notificación')

    def handle(self, *args, **options):
        dry_run = options.get('dry_run')
        days = options.get('days')
        min_amount = options.get('min_amount_cents')
        limit = options.get('limit')

        pending_states = getattr(settings, 'FINANZAS_PENDING_STATES', ['pending', 'requires_action', 'requires_payment_method', 'requires_confirmation'])

        cutoff = timezone.now() - timezone.timedelta(days=days) if days else None

        qs = Payment.objects.filter(status__in=pending_states)
        if cutoff:
            qs = qs.filter(created_at__lt=cutoff)

        qs = qs.filter(amount__gte=min_amount).order_by('-created_at')[:limit]

        count = qs.count()
        total = int(qs.aggregate(total_amount=Sum('amount'))['total_amount'] or 0)

        if count == 0:
            self.stdout.write(self.style.SUCCESS('No se encontraron pagos pendientes por encima del umbral.'))
            return

        subject = f'[Finanzas] {count} pagos pendientes >= ${min_amount/100:.2f}'
        lines = [
            f'Encontrados {count} pagos pendientes creados hace más de {days} días (umbral ${min_amount/100:.2f}).',
            f'Total combinado: ${total/100:.2f}',
            '',
            'Listado (id, usuario, amount, currency, status, created_at, stripe_intent):',
        ]

        for p in qs:
            user_repr = getattr(p.usuario, 'email', str(getattr(p.usuario, 'pk', 'unknown')))
            lines.append(f'- {p.id} | {user_repr} | ${p.amount/100:.2f} {p.currency} | {p.status} | {p.created_at.isoformat()} | {p.stripe_payment_intent}')

        body = '\n'.join(lines)

        if dry_run:
            self.stdout.write('--- DRY RUN - NO se enviarán emails ---')
            self.stdout.write(body)
            self.stdout.write(self.style.SUCCESS('Dry-run complete.'))
            return

        # Determine recipients
        recipients = getattr(settings, 'FINANZAS_ALERT_RECIPIENTS', None) or getattr(settings, 'FINANZAS_ALERT_EMAILS', None)
        if not recipients:
            default_admin = getattr(settings, 'DEFAULT_FROM_EMAIL', None)
            if default_admin:
                recipients = [default_admin]
            else:
                self.stdout.write(self.style.ERROR('No hay destinatarios configurados (FINANZAS_ALERT_RECIPIENTS o FINANZAS_ALERT_EMAILS). Abortando.'))
                return

        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)

        try:
            send_mail(subject, body, from_email, recipients, fail_silently=False)
            self.stdout.write(self.style.SUCCESS(f'Email enviado a {recipients} con {count} pagos listados.'))
        except Exception as e:
            logger.exception('Failed to send notification email for large pending payments')
            self.stdout.write(self.style.ERROR(f'Error al enviar email: {e}'))