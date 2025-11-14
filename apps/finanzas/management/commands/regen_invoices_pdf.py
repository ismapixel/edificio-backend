from django.core.management.base import BaseCommand
from django.conf import settings
import os
import logging

from apps.finanzas.models import Invoice

class Command(BaseCommand):
    help = 'Regenerate PDFs for invoices that are missing PDFs or have non-PDF fallbacks.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show which invoices would be regenerated without modifying files')
        parser.add_argument('--limit', type=int, default=0, help='Limit number of invoices to process (0 = no limit)')

    def handle(self, *args, **options):
        dry = options.get('dry_run', False)
        limit = options.get('limit', 0) or None

        qs = Invoice.objects.all()
        to_process = []
        for inv in qs:
            if not inv.pdf_url:
                to_process.append(inv)
                continue
            rel = inv.pdf_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\')
            abspath = os.path.join(getattr(settings, 'MEDIA_ROOT', ''), rel)
            if not os.path.exists(abspath):
                to_process.append(inv)
                continue
            # check header for PDF magic
            try:
                with open(abspath, 'rb') as f:
                    header = f.read(4)
                if header != b'%PDF':
                    to_process.append(inv)
            except Exception:
                to_process.append(inv)

        if limit:
            to_process = to_process[:limit]

        self.stdout.write(self.style.NOTICE(f'Found {len(to_process)} invoices to regenerate'))

        for inv in to_process:
            self.stdout.write(f'Invoice {inv.id}: pdf_url={inv.pdf_url}')
            if dry:
                continue
            try:
                # attempt to regenerate
                old_rel = None
                if inv.pdf_url:
                    old_rel = inv.pdf_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\')
                    old_path = os.path.join(getattr(settings, 'MEDIA_ROOT', ''), old_rel)
                new_url = inv.generate_pdf_qr()
                self.stdout.write(self.style.SUCCESS(f'Regenerated invoice {inv.id} -> {new_url}'))
                # remove old file if exists and differs from new
                try:
                    if old_rel and old_rel != new_url.replace(getattr(settings, 'MEDIA_URL', '/media/'), '').lstrip('/\\'):
                        old_abspath = os.path.join(getattr(settings, 'MEDIA_ROOT', ''), old_rel)
                        if os.path.exists(old_abspath):
                            os.remove(old_abspath)
                            self.stdout.write(self.style.NOTICE(f'Removed old artifact {old_abspath}'))
                except Exception:
                    logging.exception('Failed cleaning old file for invoice %s', inv.id)
            except Exception:
                logging.exception('Failed regenerating invoice %s', inv.id)

        self.stdout.write(self.style.SUCCESS('Done'))
