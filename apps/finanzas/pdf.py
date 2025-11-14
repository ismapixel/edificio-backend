from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, PageBreak, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.units import mm, inch
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT, TA_JUSTIFY
from reportlab.pdfgen import canvas
from io import BytesIO
import qrcode
import json
import hmac
import hashlib
import base64
from django.conf import settings
from datetime import datetime
import os


# Conceptos de gastos predeterminados para condominio
DEFAULT_LINE_ITEMS = [
    {
        'description': 'Mantenimiento de Ascensor',
        'amount': 15000,
        'category': 'Mantenimiento'
    },
    {
        'description': 'Servicios de Limpieza Común',
        'amount': 25000,
        'category': 'Servicios'
    },
    {
        'description': 'Energía Eléctrica - Áreas Comunes',
        'amount': 18000,
        'category': 'Servicios'
    },
    {
        'description': 'Agua - Áreas Comunes',
        'amount': 12000,
        'category': 'Servicios'
    },
    {
        'description': 'Seguridad y Vigilancia',
        'amount': 20000,
        'category': 'Servicios'
    },
    {
        'description': 'Mantenimiento de Jardines',
        'amount': 8000,
        'category': 'Mantenimiento'
    },
    {
        'description': 'Administración',
        'amount': 12000,
        'category': 'Administrativo'
    },
]


def _format_money(cents, currency='usd'):
    """Formatea dinero con separadores de miles y símbolo de moneda."""
    try:
        amount = cents / 100
        symbols = {
            'usd': '$',
            'eur': '€',
            'bob': 'Bs',
            'ars': '$',
            'cop': '$',
            'clp': '$',
            'brl': 'R$',
            'mxn': '$'
        }
        symbol = symbols.get(currency.lower(), currency.upper())
        return f"{symbol} {amount:,.2f}"
    except Exception:
        return f"{cents}"


def _build_qr_payload(invoice):
    """Construye el payload del código QR con información de la factura."""
    payload = {
        "v": "inv_v1",
        "id": f"inv_{invoice.id}",
        "amt": invoice.amount,
        "cur": getattr(invoice, 'currency', 'usd'),
        "iss": getattr(settings, 'DEFAULT_FROM_EMAIL', 'edificio'),
        "iat": invoice.issued_at.isoformat() if invoice.issued_at else None,
    }
    
    # Firma con HMAC-SHA256 si hay clave presente
    key = getattr(settings, 'INVOICE_SIGNING_KEY', None)
    if key:
        payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode('utf-8')
        sig = hmac.new(key.encode('utf-8'), payload_bytes, hashlib.sha256).hexdigest()
        payload['sig'] = sig
    
    # Codificación base64 compacta
    b64 = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ).decode()
    
    site = getattr(settings, 'SITE_URL', None) or 'http://localhost:8000'
    verify_url = f"{site.rstrip('/')}/api/finanzas/invoices/verify/?t={b64}"
    return verify_url


def build_invoice_pdf_bytes(invoice, logo_path=None, **kwargs):
    """
    Genera un PDF profesional de recibo de condominio con diseño moderno.
    
    Características:
    - Diseño limpio estilo condominio profesional
    - Conceptos de gastos predeterminados (ascensor, limpieza, etc.)
    - Marca INNOVABUILD como nombre predeterminado
    - Layout optimizado similar a recibos de edificios reales
    - Secciones claramente organizadas con mejor jerarquía visual
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=12 * mm,
        bottomMargin=18 * mm
    )
    
    # Paleta de colores profesional actualizada
    COLOR_PRIMARY = colors.HexColor('#1a237e')      # Azul marino profundo
    COLOR_SECONDARY = colors.HexColor('#0277bd')    # Azul corporativo
    COLOR_SUCCESS = colors.HexColor('#2e7d32')      # Verde
    COLOR_HEADER_BG = colors.HexColor('#e8eaf6')    # Azul muy claro
    COLOR_LIGHT_BG = colors.HexColor('#f5f5f5')     # Gris claro
    COLOR_TABLE_HEADER = colors.HexColor('#283593') # Azul oscuro
    COLOR_BORDER = colors.HexColor('#c5cae9')       # Borde suave
    
    # Estilos personalizados mejorados
    base_styles = getSampleStyleSheet()
    
    styles = {
        'company_name': ParagraphStyle(
            'CompanyName',
            parent=base_styles['Title'],
            fontSize=26,
            textColor=COLOR_PRIMARY,
            spaceAfter=2,
            leading=30,
            fontName='Helvetica-Bold',
            letterSpacing=1
        ),
        'tagline': ParagraphStyle(
            'Tagline',
            parent=base_styles['Normal'],
            fontSize=9,
            textColor=COLOR_SECONDARY,
            fontName='Helvetica-Oblique',
            alignment=TA_CENTER
        ),
        'doc_title': ParagraphStyle(
            'DocTitle',
            parent=base_styles['Heading1'],
            fontSize=22,
            textColor=COLOR_PRIMARY,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold',
            spaceAfter=4,
            spaceBefore=4
        ),
        'section_title': ParagraphStyle(
            'SectionTitle',
            parent=base_styles['Heading2'],
            fontSize=11,
            textColor=colors.white,
            fontName='Helvetica-Bold',
            spaceAfter=0,
            spaceBefore=0,
            alignment=TA_LEFT,
            leftIndent=6
        ),
        'label_bold': ParagraphStyle(
            'LabelBold',
            parent=base_styles['Normal'],
            fontSize=8,
            textColor=colors.HexColor('#424242'),
            fontName='Helvetica-Bold'
        ),
        'label': ParagraphStyle(
            'Label',
            parent=base_styles['Normal'],
            fontSize=8,
            textColor=colors.HexColor('#616161'),
            fontName='Helvetica'
        ),
        'value': ParagraphStyle(
            'Value',
            parent=base_styles['Normal'],
            fontSize=9,
            textColor=COLOR_PRIMARY,
            fontName='Helvetica'
        ),
        'value_bold': ParagraphStyle(
            'ValueBold',
            parent=base_styles['Normal'],
            fontSize=9,
            textColor=COLOR_PRIMARY,
            fontName='Helvetica-Bold'
        ),
        'table_header': ParagraphStyle(
            'TableHeader',
            parent=base_styles['Normal'],
            fontSize=9,
            textColor=colors.white,
            fontName='Helvetica-Bold',
            alignment=TA_LEFT
        ),
        'table_cell': ParagraphStyle(
            'TableCell',
            parent=base_styles['Normal'],
            fontSize=8.5,
            textColor=COLOR_PRIMARY,
            fontName='Helvetica',
            leading=11
        ),
        'table_cell_right': ParagraphStyle(
            'TableCellRight',
            parent=base_styles['Normal'],
            fontSize=9,
            textColor=COLOR_PRIMARY,
            fontName='Helvetica',
            alignment=TA_RIGHT
        ),
        'amount_highlight': ParagraphStyle(
            'AmountHighlight',
            parent=base_styles['Heading1'],
            fontSize=16,
            textColor=COLOR_SUCCESS,
            fontName='Helvetica-Bold',
            alignment=TA_RIGHT
        ),
        'footer_text': ParagraphStyle(
            'FooterText',
            parent=base_styles['Normal'],
            fontSize=7,
            textColor=colors.grey,
            alignment=TA_JUSTIFY,
            fontName='Helvetica',
            leading=9
        ),
        'footer_center': ParagraphStyle(
            'FooterCenter',
            parent=base_styles['Normal'],
            fontSize=7,
            textColor=colors.grey,
            alignment=TA_CENTER,
            fontName='Helvetica'
        ),
        'contact': ParagraphStyle(
            'Contact',
            parent=base_styles['Normal'],
            fontSize=8,
            textColor=colors.HexColor('#757575'),
            fontName='Helvetica',
            alignment=TA_CENTER
        ),
    }

    story = []
    
    # ========== ENCABEZADO PRINCIPAL ==========
    building_name = getattr(invoice, 'building_name', None) or getattr(settings, 'BUILDING_NAME', 'INNOVABUILD')
    building_address = getattr(settings, 'BUILDING_ADDRESS', 'Av. Principal 123, Torre A')
    building_phone = getattr(settings, 'BUILDING_PHONE', 'Tel: +591 (3) 123-4567')
    building_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'administracion@innovabuild.com')
    building_nit = getattr(settings, 'BUILDING_NIT', 'NIT: 1234567890')
    
    # Box superior con información de la empresa
    company_header = []
    company_header.append(Paragraph(building_name, styles['company_name']))
    company_header.append(Paragraph('Administración de Condominios', styles['tagline']))
    company_header.append(Spacer(1, 3))
    company_header.append(Paragraph(f"{building_address} | {building_phone}", styles['contact']))
    company_header.append(Paragraph(f"{building_email} | {building_nit}", styles['contact']))
    
    header_box = Table([[company_header]], colWidths=[174 * mm])
    header_box.setStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COLOR_HEADER_BG),
        ('BOX', (0, 0), (-1, -1), 1.5, COLOR_SECONDARY),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 12),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ])
    story.append(header_box)
    story.append(Spacer(1, 8))
    
    # Título del documento
    story.append(Paragraph('RECIBO DE CONDOMINIO', styles['doc_title']))
    story.append(Spacer(1, 10))
    
    # ========== INFO DEL RECIBO Y PROPIETARIO ==========
    invoice_number = str(getattr(invoice, 'invoice_number', f'RC-{invoice.id:06d}'))
    issued = getattr(invoice, 'issued_at', datetime.now())
    due = getattr(invoice, 'due_date', None)
    
    issued_str = issued.strftime('%d/%m/%Y') if hasattr(issued, 'strftime') else str(issued)
    due_str = due.strftime('%d/%m/%Y') if hasattr(due, 'strftime') else '-'
    
    # Calcular mes del recibo
    month_val = getattr(invoice, 'month', None) or getattr(invoice, 'issued_at', None)
    if hasattr(month_val, 'strftime'):
        month_str = month_val.strftime('%B %Y').capitalize()
    else:
        month_str = str(month_val) if month_val is not None else '-'
    
    # Obtener información del propietario
    propietario_nombre = ''
    try:
        propietario_nombre = invoice.usuario.get_full_name() or invoice.usuario.username
    except Exception:
        propietario_nombre = str(getattr(invoice, 'owner_name', getattr(invoice, 'usuario', 'Propietario')))
    
    apto = str(getattr(invoice, 'apartment', 
                       getattr(getattr(invoice, 'usuario', None), 'apartamento', 
                              getattr(invoice, 'apto', 'N/A'))))
    tax_id = str(getattr(invoice, 'tax_id', '-'))
    
    # Tabla de información combinada
    info_data = [
        # Fila 1
        [Paragraph('N° RECIBO', styles['label_bold']),
         Paragraph(invoice_number, styles['value_bold']),
         Paragraph('UNIDAD/APTO', styles['label_bold']),
         Paragraph(f'<b>{apto}</b>', styles['value_bold'])],
        # Fila 2
        [Paragraph('PERÍODO', styles['label_bold']),
         Paragraph(month_str, styles['value']),
         Paragraph('PROPIETARIO', styles['label_bold']),
         Paragraph(propietario_nombre, styles['value'])],
        # Fila 3
        [Paragraph('EMISIÓN', styles['label_bold']),
         Paragraph(issued_str, styles['value']),
         Paragraph('CI/NIT', styles['label_bold']),
         Paragraph(tax_id, styles['value'])],
        # Fila 4
        [Paragraph('VENCIMIENTO', styles['label_bold']),
         Paragraph(due_str, styles['value']),
         '', ''],
    ]
    
    info_table = Table(info_data, colWidths=[32 * mm, 55 * mm, 30 * mm, 57 * mm])
    info_table.setStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COLOR_LIGHT_BG),
        ('BOX', (0, 0), (-1, -1), 1, COLOR_BORDER),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ])
    story.append(info_table)
    story.append(Spacer(1, 12))
    
    # ========== DETALLE DE GASTOS ==========
    # Header de la sección
    section_header = Table([[Paragraph('DETALLE DE GASTOS COMUNES', styles['section_title'])]], 
                          colWidths=[174 * mm])
    section_header.setStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COLOR_TABLE_HEADER),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ])
    story.append(section_header)
    
    concepts = getattr(invoice, 'line_items', None)
    currency = getattr(invoice, 'currency', 'usd')
    
    # Si no hay conceptos, usar los predeterminados
    if not concepts:
        concepts = DEFAULT_LINE_ITEMS.copy()
    
    # Construir tabla de conceptos
    concept_rows = []
    
    # Encabezado de tabla
    concept_rows.append([
        Paragraph('N°', styles['table_header']),
        Paragraph('CONCEPTO', styles['table_header']),
        Paragraph('IMPORTE', styles['table_header'])
    ])
    
    # Agregar conceptos
    total_sum = 0
    for idx, item in enumerate(concepts, 1):
        desc = item.get('description', '') if isinstance(item, dict) else str(item)
        amt = item.get('amount', 0) if isinstance(item, dict) else 0
        total_sum += amt
        
        concept_rows.append([
            Paragraph(str(idx), styles['table_cell']),
            Paragraph(desc, styles['table_cell']),
            Paragraph(_format_money(amt, currency), styles['table_cell_right'])
        ])
    
    concept_table = Table(concept_rows, colWidths=[12 * mm, None, 40 * mm])
    
    # Estilo de la tabla
    table_style = [
        ('BACKGROUND', (0, 0), (-1, 0), COLOR_TABLE_HEADER),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, 0), 6),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        ('TOPPADDING', (0, 1), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ('GRID', (0, 0), (-1, -1), 0.5, COLOR_BORDER),
    ]
    
    # Alternar colores de filas
    for i in range(1, len(concept_rows)):
        if i % 2 == 0:
            table_style.append(('BACKGROUND', (0, i), (-1, i), colors.white))
        else:
            table_style.append(('BACKGROUND', (0, i), (-1, i), COLOR_LIGHT_BG))
    
    concept_table.setStyle(table_style)
    story.append(concept_table)
    story.append(Spacer(1, 8))
    
    # ========== TOTALES ==========
    subtotal = getattr(invoice, 'subtotal', None) or total_sum
    reserva = getattr(invoice, 'reserve_fund', None)
    total_amount = getattr(invoice, 'amount', total_sum)
    
    # Si hay fondo de reserva
    summary_rows = []
    if reserva and reserva > 0:
        summary_rows.append([
            Paragraph('Fondo de Reserva:', styles['value']),
            Paragraph(_format_money(reserva, currency), styles['table_cell_right'])
        ])
        total_amount = subtotal + reserva
    
    # Subtotal
    summary_rows.append([
        Paragraph('<b>SUB-TOTAL:</b>', styles['value_bold']),
        Paragraph(f'<b>{_format_money(subtotal, currency)}</b>', styles['table_cell_right'])
    ])
    
    if summary_rows:
        summary_table = Table(summary_rows, colWidths=[134 * mm, 40 * mm])
        summary_table.setStyle([
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LINEABOVE', (0, 0), (-1, 0), 0.5, COLOR_BORDER),
        ])
        story.append(summary_table)
    
    story.append(Spacer(1, 4))
    
    # TOTAL DESTACADO
    total_data = [[
        Paragraph('<b>TOTAL A PAGAR</b>', styles['amount_highlight']),
        Paragraph(f'<b>{_format_money(total_amount, currency)}</b>', styles['amount_highlight'])
    ]]
    
    total_table = Table(total_data, colWidths=[134 * mm, 40 * mm])
    total_table.setStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COLOR_SUCCESS),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.white),
        ('BOX', (0, 0), (-1, -1), 2, colors.HexColor('#1b5e20')),
        ('ALIGN', (0, 0), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ])
    story.append(total_table)
    story.append(Spacer(1, 15))
    
    # ========== INFORMACIÓN DE PAGO ==========
    payment_header = Table([[Paragraph('FORMAS DE PAGO', styles['section_title'])]], 
                          colWidths=[174 * mm])
    payment_header.setStyle([
        ('BACKGROUND', (0, 0), (-1, -1), COLOR_TABLE_HEADER),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ])
    story.append(payment_header)
    
    payment_info = getattr(settings, 'PAYMENT_INFO', 
        'Banco Nacional de Bolivia | Cuenta Corriente: 123-4567890-0 | A nombre de: INNOVABUILD SRL')
    
    # Generar código QR
    qr_text = _build_qr_payload(invoice)
    qr_img = qrcode.make(qr_text, box_size=8, border=1)
    qr_buf = BytesIO()
    qr_img.save(qr_buf, format='PNG')
    qr_buf.seek(0)
    
    try:
        qr_image = Image(qr_buf, width=35 * mm, height=35 * mm)
    except Exception:
        qr_image = None
    
    # Información de pago en columnas
    payment_left = []
    payment_left.append(Paragraph('<b>Transferencia Bancaria:</b>', styles['label_bold']))
    payment_left.append(Paragraph(payment_info, styles['label']))
    payment_left.append(Spacer(1, 6))
    payment_left.append(Paragraph('<b>Código de Referencia:</b>', styles['label_bold']))
    payment_left.append(Paragraph(f'Incluir N° de Recibo: {invoice_number}', styles['label']))
    
    if qr_image:
        qr_section = []
        qr_section.append(Paragraph('<b>Verificar Recibo</b>', styles['footer_center']))
        qr_section.append(Spacer(1, 2))
        qr_section.append(qr_image)
        
        payment_table = Table([[payment_left, qr_section]], colWidths=[130 * mm, 44 * mm])
        payment_table.setStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_LIGHT_BG),
            ('BOX', (0, 0), (-1, -1), 1, COLOR_BORDER),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ])
        story.append(payment_table)
    else:
        payment_box = Table([[payment_left]], colWidths=[174 * mm])
        payment_box.setStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_LIGHT_BG),
            ('BOX', (0, 0), (-1, -1), 1, COLOR_BORDER),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ])
        story.append(payment_box)
    
    story.append(Spacer(1, 15))
    
    # ========== OBSERVACIONES Y FIRMA ==========
    obs_data = [[
        Paragraph('<b>OBSERVACIONES:</b>', styles['label_bold']),
        Paragraph('_' * 100, styles['label'])
    ]]
    obs_table = Table(obs_data, colWidths=[35 * mm, 139 * mm])
    obs_table.setStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
    ])
    story.append(obs_table)
    story.append(Spacer(1, 15))
    
    # Firma
    signature_data = [[
        Paragraph('_' * 40, styles['value']),
        '',
        Paragraph('_' * 40, styles['value'])
    ], [
        Paragraph('<b>Firma del Administrador</b>', styles['label_bold']),
        '',
        Paragraph('<b>Firma del Propietario</b>', styles['label_bold'])
    ]]
    
    signature_table = Table(signature_data, colWidths=[65 * mm, 44 * mm, 65 * mm])
    signature_table.setStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
    ])
    story.append(signature_table)
    story.append(Spacer(1, 12))
    
    # ========== PIE DE PÁGINA ==========
    story.append(Paragraph(
        '<b>IMPORTANTE:</b> El pago debe realizarse antes de la fecha de vencimiento. '
        'Pagos posteriores a esta fecha tendrán un recargo del 5% mensual por mora. '
        'Los gastos comunes son obligatorios según la Ley de Propiedad Horizontal. '
        'Para cualquier consulta, comunicarse con la administración.',
        styles['footer_text']
    ))
    story.append(Spacer(1, 6))
    story.append(Paragraph(
        '━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━',
        styles['footer_center']
    ))
    story.append(Paragraph(
        f'<b>{building_name}</b> - Administración Profesional de Condominios | '
        f'Este documento es válido como comprobante de pago',
        styles['footer_center']
    ))
    
    # Generar PDF
    doc.build(story)
    pdf = buf.getvalue()
    buf.close()
    return pdf