from django.db import models
from django.conf import settings
import logging
import traceback

class CuentaFinanciera(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    stripe_account_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_financial_account_id = models.CharField(max_length=255, blank=True, null=True)
    activa = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"Cuenta financiera de {self.usuario.email}"
    
class Tarjeta(models.Model):
    TIPOS_TARJETA = (
        ('virtual', 'Virtual'),
        ('physical', 'Física'),
    )
    
    ESTADOS_TARJETA = (
        ('active', 'Activa'),
        ('inactive', 'Inactiva'),
        ('canceled', 'Cancelada'),
        ('lost', 'Perdida'),
        ('stolen', 'Robada'),
    )
    
    cuenta_financiera = models.ForeignKey(CuentaFinanciera, on_delete=models.CASCADE, related_name='tarjetas')
    stripe_card_id = models.CharField(max_length=255)
    stripe_cardholder_id = models.CharField(max_length=255)
    tipo = models.CharField(max_length=20, choices=TIPOS_TARJETA, default='virtual')
    ultimos_digitos = models.CharField(max_length=4, blank=True, null=True)
    expiry_month = models.PositiveSmallIntegerField(null=True, blank=True)
    expiry_year = models.PositiveSmallIntegerField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=ESTADOS_TARJETA, default='active')
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"Tarjeta **** {self.ultimos_digitos} - {self.get_tipo_display()}"


class CurrencyConversion(models.Model):
    """Registro de conversiones de moneda para reconciliación."""
    payment = models.ForeignKey('Payment', on_delete=models.SET_NULL, null=True, blank=True, related_name='conversions')
    original_amount = models.BigIntegerField()
    original_currency = models.CharField(max_length=8)
    converted_amount = models.BigIntegerField()
    target_currency = models.CharField(max_length=8)
    exchange_rate = models.DecimalField(max_digits=20, decimal_places=8)
    conversion_timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Conversion({self.original_amount} {self.original_currency} -> {self.converted_amount} {self.target_currency})"

class Transaccion(models.Model):
    TIPOS_TRANSACCION = (
        ('deposit', 'Depósito'),
        ('withdrawal', 'Retiro'),
        ('transfer_in', 'Transferencia entrante'),
        ('transfer_out', 'Transferencia saliente'),
        ('card_payment', 'Pago con tarjeta'),
    )
    
    ESTADOS_TRANSACCION = (
        ('pending', 'Pendiente'),
        ('succeeded', 'Completada'),
        ('failed', 'Fallida'),
        ('canceled', 'Cancelada'),
    )
    
    cuenta_financiera = models.ForeignKey(CuentaFinanciera, on_delete=models.CASCADE, related_name='transacciones')
    stripe_transaction_id = models.CharField(max_length=255)
    tipo = models.CharField(max_length=20, choices=TIPOS_TRANSACCION)
    monto = models.IntegerField()  # En centavos
    moneda = models.CharField(max_length=3, default='usd')
    estado = models.CharField(max_length=20, choices=ESTADOS_TRANSACCION, default='pending')
    descripcion = models.CharField(max_length=255, blank=True, null=True)
    tarjeta = models.ForeignKey(Tarjeta, on_delete=models.SET_NULL, null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.get_tipo_display()} de {self.monto/100} {self.moneda.upper()}"


class StripeCustomer(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='stripe_customer')
    stripe_customer_id = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"StripeCustomer({self.usuario}, {self.stripe_customer_id})"


class Payment(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('succeeded', 'Succeeded'),
        ('failed', 'Failed'),
        ('requires_action', 'Requires action'),
    ]

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payments')
    stripe_payment_intent = models.CharField(max_length=128, unique=True)
    support_ticket_id = models.CharField(max_length=128, blank=True, null=True)
    amount = models.PositiveIntegerField(help_text='Amount in cents')
    currency = models.CharField(max_length=8, default='usd')
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Timestamp when payment was confirmed/reconciled
    paid_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Payment({self.usuario}, {self.amount} {self.currency}, {self.status})"

    class Meta:
        indexes = [
            models.Index(fields=['stripe_payment_intent'], name='payment_intent_idx'),
            models.Index(fields=['status', 'created_at'], name='payment_status_date_idx'),
        ]


class WebhookEvent(models.Model):
    """Registro de eventos recibidos desde Stripe para idempotencia y auditoría."""
    event_id = models.CharField(max_length=128, unique=True)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    processed = models.BooleanField(default=False)
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, null=True, help_text='Último error ocurrido al procesar este webhook (si aplica)')

    def __str__(self):
        return f"WebhookEvent({self.event_id}, processed={self.processed})"


class Payroll(models.Model):
    """Representa una nómina periódica que puede ser aprobada y ejecutada."""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('pending_approval', 'Pending approval'),
        ('approved', 'Approved'),
        ('executed', 'Executed'),
    ]

    name = models.CharField(max_length=128)
    period_start = models.DateField()
    period_end = models.DateField()
    total_amount = models.PositiveIntegerField(default=0, help_text='En centavos')
    cargo = models.CharField(max_length=128, blank=True, null=True, help_text='Cargo o puesto asociado al ciclo')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_payrolls')
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default='draft')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payroll({self.name}, {self.period_start} - {self.period_end}, {self.status})"


class PayrollEntry(models.Model):
    """Linea de nómina: un concepto asociado a una nómina.

    type: 'earning' o 'deduction'
    beneficiary: usuario que recibe o sobre el que aplica la línea (opcional si la nómina es global)
    description: texto del concepto
    days: número de días asociados (opcional)
    amount_cents: importe en centavos (positivo)
    """
    TYPE_CHOICES = [
        ('earning', 'Earning'),
        ('deduction', 'Deduction'),
    ]

    payroll = models.ForeignKey(Payroll, on_delete=models.CASCADE, related_name='entries')
    beneficiary = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='payroll_entries')
    type = models.CharField(max_length=16, choices=TYPE_CHOICES)
    description = models.CharField(max_length=256)
    days = models.PositiveIntegerField(null=True, blank=True)
    amount_cents = models.IntegerField(default=0, help_text='Importe en centavos (positivo)')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PayrollEntry({self.payroll_id}, {self.type}, {self.description}, {self.amount_cents})"


class Invoice(models.Model):
    """Factura simple asociada a un residente."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='invoices')
    amount = models.PositiveIntegerField(help_text='En centavos')
    currency = models.CharField(max_length=8, default='usd')
    # Campos adicionales configurables por el administrador para facturas de mantenimiento
    invoice_number = models.CharField(max_length=64, blank=True, null=True, help_text='Número de factura/recibo visible en la boleta')
    billing_address = models.TextField(blank=True, null=True, help_text='Dirección de facturación')
    tax_id = models.CharField(max_length=64, blank=True, null=True, help_text='NIF/CUIT/RUC u otro identificador fiscal')
    reference = models.CharField(max_length=128, blank=True, null=True, help_text='Referencia o código interno de la boleta')
    # Soportar múltiples líneas en la factura como JSON: [{"description": "...", "quantity":1, "unit_amount": 1000}, ...]
    line_items = models.JSONField(null=True, blank=True)
    description = models.CharField(max_length=256, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    due_date = models.DateField(null=True, blank=True)
    paid = models.BooleanField(default=False)
    pdf_url = models.CharField(max_length=512, blank=True, help_text='URL temporal del PDF/QR (placeholder)')
    # Email notification audit
    email_sent = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    email_error = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"Invoice({self.usuario}, {self.amount}, paid={self.paid})"

    def generate_pdf_qr(self):
        """Genera un PDF con un QR y lo guarda en MEDIA_ROOT usando reportlab, qrcode y Pillow.
        Guarda la ruta pública en pdf_url (MEDIA_URL + path).
        """
        try:
            # Prefer centralized PDF builder in apps.finanzas.pdf so design is consistent
            from django.core.files.storage import default_storage
            from django.core.files.base import ContentFile
            from .pdf import build_invoice_pdf_bytes

            pdf_bytes = build_invoice_pdf_bytes(self)
            filename = f"invoices/invoice_{self.id}.pdf"
            path = default_storage.save(filename, ContentFile(pdf_bytes))
            self.pdf_url = getattr(settings, 'MEDIA_URL', '/media/') + path
            self._generated_pdf = True
            self.save()
            return self.pdf_url
        except Exception as e:
            # Capture full traceback and persist a truncated version to the invoice for debugging
            tb = traceback.format_exc()
            logger = logging.getLogger(__name__)
            try:
                # store truncated trace so it's readable in admin or API
                self.email_error = tb[:3000]
                self.save(update_fields=['email_error'])
            except Exception:
                # never raise while handling an exception
                logger.exception('Failed to save email_error on Invoice %s', getattr(self, 'id', None))

            logger.error('Error generating invoice PDF for id %s: %s', getattr(self, 'id', None), tb)
            # Fallback lightweight implementation (no reportlab/qrcode installed)
            try:
                from django.core.files.storage import default_storage
                from django.core.files.base import ContentFile
                # Try to create a minimal valid PDF even when reportlab/qrcode are not available.
                def _escape_pdf_text(s: str) -> str:
                    return s.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')

                text = f"Factura #{self.id}\\nUsuario: {getattr(self.usuario, 'email', '')}\\nMonto: {self.amount/100:.2f} {self.currency.upper()}\\nDescripcion: {self.description}"
                esc_text = _escape_pdf_text(text)

                # Build a minimal PDF with a single text drawing operator. Compute offsets for xref.
                objs = []
                obj1 = b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
                obj2 = b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
                obj3 = (b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n")
                obj4 = b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
                stream_content = (f"BT\n/F1 12 Tf\n50 700 Td\n({esc_text}) Tj\nET\n").encode('utf-8')
                obj5 = b"5 0 obj\n<< /Length %d >>\nstream\n" % (len(stream_content))
                obj5 = obj5 + stream_content + b"\nendstream\nendobj\n"

                parts = [b"%PDF-1.1\n%\xff\xff\xff\xff\n", obj1, obj2, obj3, obj4, obj5]
                full = b"".join(parts)

                # Build xref
                offsets = []
                cur = 0
                for part in parts:
                    offsets.append(cur)
                    cur += len(part)

                xref_start = cur
                xref_lines = [b"xref\n0 %d\n" % (len(parts) + 1)]
                xref_lines.append(b"%010d %05d f \n" % (0, 65535))
                for off in offsets:
                    xref_lines.append(b"%010d %05d n \n" % (off, 0))

                trailer = b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, xref_start)
                pdf_bytes = full + b"".join(xref_lines) + trailer

                filename = f"invoices/invoice_{self.id}.pdf"
                path = default_storage.save(filename, ContentFile(pdf_bytes))
                self.pdf_url = getattr(settings, 'MEDIA_URL', '/media/') + path
                # mark that a PDF was generated (even in fallback)
                self._generated_pdf = True
                self.save()
                return self.pdf_url
            except Exception:
                # Last-resort: write a text file if even the PDF byte build fails.
                try:
                    content = f"Factura para {self.usuario.email}\nMonto: {self.amount/100} {self.currency}\nDescripcion: {self.description}".encode('utf-8')
                    filename = f"invoices/invoice_{self.id}.txt"
                    path = default_storage.save(filename, ContentFile(content))
                    self.pdf_url = getattr(settings, 'MEDIA_URL', '/media/') + path
                    self._generated_pdf = False
                    self.save()
                    return self.pdf_url
                except Exception:
                    return ''


class InvoiceTemplate(models.Model):
    """Plantilla reutilizable para crear facturas de mantenimiento rápidamente."""
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    default_amount = models.PositiveIntegerField(null=True, blank=True, help_text='Amount in cents (optional)')
    currency = models.CharField(max_length=8, default='usd')
    default_line_items = models.JSONField(null=True, blank=True, help_text='Lista de líneas por defecto')
    default_invoice_number = models.CharField(max_length=64, blank=True, null=True)
    default_billing_address = models.TextField(blank=True, null=True)
    default_tax_id = models.CharField(max_length=64, blank=True, null=True)
    default_reference = models.CharField(max_length=128, blank=True, null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_invoice_templates')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"InvoiceTemplate({self.name}, amount={self.default_amount})"


class PaymentGateway(models.Model):
    """Configuración de una pasarela de pago (p. ej. Stripe)"""
    name = models.CharField(max_length=64)
    enabled = models.BooleanField(default=False)
    config = models.JSONField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PaymentGateway({self.name}, enabled={self.enabled})"


class OverdueCharge(models.Model):
    """Cargos/multas aplicados por morosidad."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, null=True, blank=True)
    amount = models.PositiveIntegerField(help_text='En centavos')
    reason = models.CharField(max_length=256, blank=True)
    applied_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='applied_charges')
    applied_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"OverdueCharge({self.usuario}, {self.amount})"


class Product(models.Model):
    """Local record of a Stripe Product."""
    stripe_product_id = models.CharField(max_length=128, unique=True)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Product({self.name}, {self.stripe_product_id})"


class Price(models.Model):
    """Local record of a Stripe Price tied to a Product."""
    stripe_price_id = models.CharField(max_length=128, unique=True)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='prices')
    unit_amount = models.IntegerField()
    currency = models.CharField(max_length=8, default='usd')
    recurring = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Price({self.unit_amount} {self.currency}, {self.stripe_price_id})"


class Dispute(models.Model):
    """Registro de disputas/chargebacks provenientes de Stripe."""
    stripe_dispute_id = models.CharField(max_length=128, unique=True)
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, related_name='disputes')
    amount = models.PositiveIntegerField()
    reason = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Dispute({self.stripe_dispute_id}, status={self.status})"


class FinancialAuditLog(models.Model):
    timestamp = models.DateTimeField(auto_now_add=True)
    action_type = models.CharField(max_length=50)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True)
    before_state = models.JSONField(null=True, blank=True)
    after_state = models.JSONField(null=True, blank=True)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"Audit({self.action_type}, {self.timestamp})"


class ComplianceLog(models.Model):
    timestamp = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    data_accessed = models.TextField()
    purpose = models.CharField(max_length=255)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    def __str__(self):
        return f"ComplianceLog({self.user}, {self.timestamp})"


class Order(models.Model):
    """Modelo simple para demostraciones de Checkout/PaymentLink.

    - product_name: nombre mostrado en Stripe Checkout
    - amount: entero en centavos
    - currency: moneda (ej: 'usd')
    - stripe_session_id: id de la Checkout Session cuando se crea
    - paid: si la orden fue pagada (se setea desde el webhook)
    """
    product_name = models.CharField(max_length=200)
    amount = models.IntegerField()  # en centavos
    currency = models.CharField(max_length=10, default='usd')
    stripe_session_id = models.CharField(max_length=255, blank=True, null=True)
    paid = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.product_name} - {'PAID' if self.paid else 'PENDING'}"