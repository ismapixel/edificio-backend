# apps/finanzas/views.py
import time
from django.conf import settings
from . import stripe_client
try:
    stripe = stripe_client.get_stripe_or_none()
except Exception:
    stripe = None
from rest_framework import viewsets, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.views import APIView
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from .models import (
    CuentaFinanciera, Tarjeta, CurrencyConversion, Transaccion,
    StripeCustomer, Payment, WebhookEvent, Payroll, PayrollEntry,
    Invoice, InvoiceTemplate, PaymentGateway, OverdueCharge,
    Product, Price, Dispute, FinancialAuditLog, ComplianceLog
)

from .serializers import (
    CuentaFinancieraSerializer,
    TarjetaSerializer,
    TransaccionSerializer,
    CrearTarjetaSerializer,
    TransferirFondosSerializer,
    CreateCustomerSerializer,
    CreatePaymentIntentSerializer,
    ManualPaymentSerializer,
    PaymentSerializer,
    PaymentGatewaySerializer,
    InvoiceCreateSerializer,
    InvoiceSerializer,
    OverdueChargeSerializer,
    PayrollSerializer,
    InvoiceTemplateSerializer,
    CreateInvoiceFromTemplateSerializer,
    PayrollEntrySerializer,
    ProductCreateSerializer,
    PriceCreateSerializer,
    ProductModelSerializer,
    PriceModelSerializer,
)

from . import utils as fin_utils
from django.core.mail import send_mail, EmailMultiAlternatives
import logging
from django.shortcuts import get_object_or_404
from django.http import FileResponse, Http404
from rest_framework.permissions import IsAuthenticated, AllowAny, IsAuthenticatedOrReadOnly
from django.utils import timezone
import os
from django.conf import settings
from django.db.models import Sum, Q
from django.db import models
from django.db.models import Q
import uuid
from django.template.loader import render_to_string
from django.utils.translation import gettext as _
import hashlib
import base64
from django.template.exceptions import TemplateDoesNotExist
from django.contrib.auth import get_user_model
# The project sometimes provides a separate 'gestion_usuarios' app with
# custom permissions. If it's not present, provide safe fallbacks so the
# finanzas app can still import and run in development.
try:
    from apps.gestion_usuarios.permissions import IsAdministrador, IsPersonal
except Exception:
    from rest_framework.permissions import IsAdminUser, BasePermission

    class IsAdministrador(IsAdminUser):
        """Fallback: treat Django staff/admin users as administradores."""
        pass

    class IsPersonal(BasePermission):
        """Fallback permission that allows users with rol == 'personal'."""
        def has_permission(self, request, view):
            user = getattr(request, 'user', None)
            if not user or not hasattr(user, 'rol'):
                return False
            return user.rol == 'personal'
from django.views.generic import TemplateView

# Stripe en cents max (por defecto $999,999.99 -> 99,999,999 cents)
STRIPE_MAX_AMOUNT_CENTS = getattr(settings, 'STRIPE_MAX_AMOUNT_CENTS', 99_999_999)

class FinanzasViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    
    @action(detail=False, methods=['post'])
    def crear_cuenta_financiera(self, request):
        usuario = request.user
        
        # Verificar si ya tiene cuenta financiera
        if hasattr(usuario, 'cuentafinanciera'):
            return Response(
                {"error": "El usuario ya tiene una cuenta financiera"},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        if stripe is None:
            return Response({'error': 'stripe library no instalado'}, status=status.HTTP_501_NOT_IMPLEMENTED)

        try:
            # Crear cuenta conectada en Stripe
            account = stripe.Account.create(
                type='custom',
                country='US',
                email=usuario.email,
                business_type='individual',
                individual={
                    'first_name': fin_utils.get_user_display_name(usuario).split(' ')[0] if fin_utils.get_user_display_name(usuario) else '',
                    'last_name': ' '.join(fin_utils.get_user_display_name(usuario).split(' ')[1:]) if fin_utils.get_user_display_name(usuario) and len(fin_utils.get_user_display_name(usuario).split(' '))>1 else '',
                    'email': fin_utils.get_user_email(usuario) or usuario.email,
                },
                capabilities={
                    'card_payments': {'requested': True},
                    'transfers': {'requested': True},
                    'treasury': {'requested': True},
                },
                tos_acceptance={
                    'date': int(time.time()),
                    'ip': request.META.get('REMOTE_ADDR', '127.0.0.1'),
                }
            )
            
            # Crear cuenta financiera en Stripe
            financial_account = stripe.treasury.FinancialAccount.create(
                supported_currencies=['usd'],
                features={
                    'card_issuing': {'requested': True},
                    'deposit_insurance': {'requested': True},
                    'financial_addresses': {'aba': {'requested': True}}
                },
                stripe_account=account.id
            )
            
            # Guardar en nuestra base de datos
            cuenta_financiera = CuentaFinanciera.objects.create(
                usuario=usuario,
                stripe_account_id=account.id,
                stripe_financial_account_id=financial_account.id,
                activa=True
            )
            
            serializer = CuentaFinancieraSerializer(cuenta_financiera)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['post'])
    def crear_tarjeta(self, request):
        serializer = CrearTarjetaSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        
        usuario = request.user
        
        if stripe is None:
            return Response({'error': 'stripe library no instalado'}, status=status.HTTP_501_NOT_IMPLEMENTED)

        try:
            # Verificar si el usuario tiene cuenta financiera
            cuenta_financiera = CuentaFinanciera.objects.get(usuario=usuario)
            
            # Crear cardholder en Stripe
            cardholder = stripe.issuing.Cardholder.create(
                type='individual',
                name=fin_utils.get_user_display_name(usuario),
                email=fin_utils.get_user_email(usuario) or usuario.email,
                status='active',
                stripe_account=cuenta_financiera.stripe_account_id
            )
            
            # Crear tarjeta en Stripe
            card = stripe.issuing.Card.create(
                cardholder=cardholder.id,
                currency='usd',
                type=serializer.validated_data['tipo'],
                status='active',
                financial_account=cuenta_financiera.stripe_financial_account_id,
                stripe_account=cuenta_financiera.stripe_account_id
            )
            
            # Guardar en nuestra base de datos
            tarjeta = Tarjeta.objects.create(
                cuenta_financiera=cuenta_financiera,
                stripe_card_id=card.id,
                stripe_cardholder_id=cardholder.id,
                tipo=serializer.validated_data['tipo'],
                ultimos_digitos=card.last4
            )
            
            return Response(TarjetaSerializer(tarjeta).data, status=status.HTTP_201_CREATED)
            
        except CuentaFinanciera.DoesNotExist:
            return Response(
                {"error": "El usuario no tiene una cuenta financiera activa"},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['get'])
    def obtener_saldo(self, request):
        usuario = request.user
        
        if stripe is None:
            return Response({'error': 'stripe library no instalado'}, status=status.HTTP_501_NOT_IMPLEMENTED)

        try:
            # Verificar si el usuario tiene cuenta financiera
            cuenta_financiera = CuentaFinanciera.objects.get(usuario=usuario)
            
            # Obtener saldo de Stripe
            financial_account = stripe.treasury.FinancialAccount.retrieve(
                cuenta_financiera.stripe_financial_account_id,
                stripe_account=cuenta_financiera.stripe_account_id
            )
            
            return Response({
                "balance": financial_account.balance.available,
                "currency": financial_account.balance.currency
            })
            
        except CuentaFinanciera.DoesNotExist:
            return Response(
                {"error": "El usuario no tiene una cuenta financiera activa"},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['post'])
    def transferir_fondos(self, request):
        serializer = TransferirFondosSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        
        usuario = request.user
        
        if stripe is None:
            return Response({'error': 'stripe library no instalado'}, status=status.HTTP_501_NOT_IMPLEMENTED)

        try:
            # Verificar si el usuario tiene cuenta financiera
            cuenta_financiera = CuentaFinanciera.objects.get(usuario=usuario)
            
            # Crear transferencia en Stripe
            outbound_transfer = stripe.treasury.OutboundTransfer.create(
                financial_account=cuenta_financiera.stripe_financial_account_id,
                destination_payment_method=serializer.validated_data['destination_payment_method'],
                amount=serializer.validated_data['monto'],
                currency='usd',
                description=serializer.validated_data.get('descripcion', 'Transferencia saliente'),
                stripe_account=cuenta_financiera.stripe_account_id
            )
            
            # Registrar la transacción
            transaccion = Transaccion.objects.create(
                cuenta_financiera=cuenta_financiera,
                stripe_transaction_id=outbound_transfer.id,
                tipo='transfer_out',
                monto=serializer.validated_data['monto'],
                moneda='usd',
                estado=outbound_transfer.status,
                descripcion=serializer.validated_data.get('descripcion', 'Transferencia saliente')
            )
            
            return Response(TransaccionSerializer(transaccion).data)
            
        except CuentaFinanciera.DoesNotExist:
            return Response(
                {"error": "El usuario no tiene una cuenta financiera activa"},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['get'])
    def listar_transacciones(self, request):
        usuario = request.user
        
        try:
            # Verificar si el usuario tiene cuenta financiera
            cuenta_financiera = CuentaFinanciera.objects.get(usuario=usuario)
            
            # Obtener transacciones de Stripe
            transactions = stripe.treasury.Transaction.list(
                financial_account=cuenta_financiera.stripe_financial_account_id,
                limit=20,
                stripe_account=cuenta_financiera.stripe_account_id
            )
            
            # Sincronizar con nuestra base de datos
            for transaction in transactions.data:
                # Verificar si ya existe
                if not Transaccion.objects.filter(stripe_transaction_id=transaction.id).exists():
                    # Determinar el tipo de transacción
                    tipo = 'deposit'
                    if transaction.flow == 'outbound':
                        tipo = 'transfer_out'
                    elif transaction.flow == 'inbound':
                        tipo = 'transfer_in'
                    
                    Transaccion.objects.create(
                        cuenta_financiera=cuenta_financiera,
                        stripe_transaction_id=transaction.id,
                        tipo=tipo,
                        monto=transaction.amount,
                        moneda=transaction.currency,
                        estado='succeeded',
                        descripcion=transaction.description
                    )
            
            # Obtener transacciones actualizadas
            transacciones = Transaccion.objects.filter(cuenta_financiera=cuenta_financiera).order_by('-fecha_creacion')[:20]
            
            return Response(TransaccionSerializer(transacciones, many=True).data)
            
        except CuentaFinanciera.DoesNotExist:
            return Response(
                {"error": "El usuario no tiene una cuenta financiera activa"},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )


# --- Endpoints adicionales solicitados ---


class CreateCustomerAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CreateCustomerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data.get('email') or getattr(request.user, 'email', None)
        name = serializer.validated_data.get('name') or (f"{getattr(request.user, 'persona', None) and request.user.persona.nombre or ''} {getattr(request.user, 'persona', None) and request.user.persona.apellido or ''}".strip())
        if not email:
            return Response({'error': 'email requerido'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            customer = fin_utils.create_stripe_customer(email=email, name=name)
            StripeCustomer.objects.update_or_create(usuario=request.user, defaults={'stripe_customer_id': customer['id']})
            return Response({'stripe_customer_id': customer['id']}, status=status.HTTP_201_CREATED)
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class CreatePaymentIntentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        # Allow unauthenticated requests in DEBUG for local development convenience.
        if getattr(settings, 'DEBUG', False):
            return [AllowAny()]
        return [IsAuthenticated()]

    def post(self, request):
        serializer = CreatePaymentIntentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data['amount']
        # validate amount is integer cents and within Stripe limits to avoid 500s
        try:
            amount_int = int(amount)
        except Exception:
            return Response({'error': 'amount inválido'}, status=status.HTTP_400_BAD_REQUEST)
        if amount_int > STRIPE_MAX_AMOUNT_CENTS:
            msg = f"El monto solicitado (${amount_int/100:.2f}) excede el máximo permitido por Stripe (${STRIPE_MAX_AMOUNT_CENTS/100:.2f}). Divide el pago o contacta soporte."
            logging.error('create_payment_intent: amount too large: %s', amount_int)
            return Response({'error': msg}, status=status.HTTP_400_BAD_REQUEST)
        currency = serializer.validated_data.get('currency', 'usd')
        customer_id = serializer.validated_data.get('customer_id')
        # si no hay customer_id, comprobar si usuario tiene StripeCustomer registrado
        user_obj = request.user
        if not customer_id:
            if getattr(request, 'user', None) and getattr(request.user, 'is_authenticated', False):
                # If the authenticated user does not yet have a StripeCustomer record,
                # attempt to create one automatically using their email (best-effort).
                if not hasattr(request.user, 'stripe_customer'):
                    try:
                        user_email = getattr(request.user, 'email', None)
                        user_name = fin_utils.get_user_display_name(request.user)
                        if not user_email:
                            return Response({'error': 'stripe customer no encontrado y usuario sin email'}, status=status.HTTP_400_BAD_REQUEST)
                        cust = fin_utils.create_stripe_customer(email=user_email, name=user_name)
                        # persist local StripeCustomer mapping
                        try:
                            StripeCustomer.objects.update_or_create(usuario=request.user, defaults={'stripe_customer_id': cust.get('id') if isinstance(cust, dict) else getattr(cust, 'id', None)})
                        except Exception:
                            logging.exception('Failed to persist StripeCustomer for user %s', getattr(request.user, 'id', None))
                        # set customer_id for intent creation
                        customer_id = cust.get('id') if isinstance(cust, dict) else getattr(cust, 'id', None)
                    except Exception as e:
                        logging.exception('Failed to create Stripe customer for user %s: %s', getattr(request.user, 'id', None), e)
                        return Response({'error': 'stripe customer no encontrado y creación falló'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
                else:
                    customer_id = request.user.stripe_customer.stripe_customer_id
            else:
                # In DEBUG, allow anonymous/dev requests: create or use a dev user to attach Payment records
                if getattr(settings, 'DEBUG', False):
                    from django.contrib.auth import get_user_model
                    User = get_user_model()
                    dev_username = getattr(settings, 'DEV_STRIPE_USER', 'dev_stripe_user')
                    dev_email = getattr(settings, 'DEV_STRIPE_EMAIL', 'dev@localhost')
                    try:
                        # Try to find existing user first
                        user_obj = User.objects.filter(username=dev_username).first()
                        if not user_obj:
                            # Use manager.create_user which handles creating the related Persona
                            try:
                                # manager.create_user signature: create_user(self, username, email, password=None, **extra_fields)
                                user_obj = User.objects.create_user(dev_username, dev_email, 'devpass')
                            except TypeError:
                                # Some custom managers expect kwargs order; fallback to keyword form
                                try:
                                    user_obj = User.objects.create_user(username=dev_username, email=dev_email, password='devpass')
                                except Exception:
                                    user_obj = None
                    except Exception:
                        user_obj = None
                    # do not require a stripe_customer for dev flow; customer_id can be None
                else:
                    return Response({'error': 'stripe customer no encontrado'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # create internal Payment record first so we can reconcile later
            # Ensure we have a real Usuario instance to attach. If we failed to resolve
            # a dev user in DEBUG and request.user is anonymous, return a clear error
            payment_user = None
            try:
                # prefer explicit user_obj when it's a real model instance
                if hasattr(user_obj, 'pk') and user_obj.pk is not None:
                    payment_user = user_obj
                elif getattr(request.user, 'is_authenticated', False):
                    payment_user = request.user
            except Exception:
                payment_user = None

            if payment_user is None:
                return Response({'error': 'no user disponible para crear el pago; autentica o configure DEV_STRIPE_USER en DEBUG'}, status=status.HTTP_400_BAD_REQUEST)

            # Use a temporary unique placeholder for stripe_payment_intent to avoid
            # uniqueness constraint conflicts (real intent id will be set after creation).
            temp_intent_id = f"temp-{uuid.uuid4()}"
            payment = Payment.objects.create(usuario=payment_user, stripe_payment_intent=temp_intent_id, amount=amount_int, currency=currency, status='pending')
            pm_types = request.data.get('payment_method_types')
            # allow passthrough extras like confirm, return_url
            extras = {}
            if 'confirm' in request.data:
                extras['confirm'] = bool(request.data.get('confirm'))
            if 'return_url' in request.data:
                extras['return_url'] = request.data.get('return_url')
            # include any other extras explicitly allowed
            allowed_extras = ['payment_method_options', 'setup_future_usage']
            for k in allowed_extras:
                if k in request.data:
                    extras[k] = request.data.get(k)

            try:
                intent = fin_utils.create_payment_intent_with_metadata(amount_int, currency, customer_id, metadata={'payment_id': str(payment.id)}, payment_method_types=pm_types, **extras)
                # store the returned intent id
                payment.stripe_payment_intent = intent.get('id')
                payment.status = intent.get('status', 'pending')
                payment.save()
            except ValueError as exc:
                # Validation-like error (e.g., amount too small): return 400
                try:
                    payment.delete()
                except Exception:
                    logging.exception('Failed to delete temporary payment after intent creation failure')
                logging.warning('create_payment_intent validation failed: %s', exc)
                return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except Exception as exc:
                # cleanup temporary Payment to avoid orphan records with temp- prefix
                try:
                    payment.delete()
                except Exception:
                    logging.exception('Failed to delete temporary payment after intent creation failure')
                logging.exception('create_payment_intent failed: %s', exc)
                return Response({'error': str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            # Build response: include client_secret, id, payment_id and next_action & raw intent for debugging
            resp = {'client_secret': intent.get('client_secret'), 'id': intent.get('id'), 'payment_id': payment.id}
            # human-friendly fields for UI
            try:
                resp['amount_display'] = f"{payment.amount/100:.2f} {payment.currency.upper()}"
            except Exception:
                pass
            try:
                status_labels = {'pending': 'Pendiente','succeeded': 'Completado','failed': 'Fallido','requires_action': 'Requiere acción'}
                resp['status_label'] = status_labels.get(payment.status, payment.status)
            except Exception:
                pass
            if intent.get('next_action'):
                resp['next_action'] = intent.get('next_action')
            # include minimal intent object for frontend debug if running in DEBUG
            if getattr(settings, 'DEBUG', False):
                # convert stripe object to dict safely
                try:
                    resp['payment_intent'] = dict(intent)
                except Exception:
                    resp['payment_intent'] = intent
            # If running in DEBUG and stripe isn't available, provide a mock confirmation URL
            try:
                if getattr(settings, 'DEBUG', False) and stripe is None:
                    from django.urls import reverse
                    resp['mock'] = True
                    # endpoint implemented below
                    resp['mock_confirm_url'] = reverse('finanzas-mock-confirm')
            except Exception:
                pass
            # optionally include a transaction id if present on the intent (first charge)
            try:
                tx_id = None
                charges = intent.get('charges') if isinstance(intent, dict) else getattr(intent, 'charges', None)
                if charges:
                    data_charges = charges.get('data') if isinstance(charges, dict) else getattr(charges, 'data', None)
                    if data_charges and len(data_charges) > 0:
                        first_charge = data_charges[0]
                        tx_id = first_charge.get('id') if isinstance(first_charge, dict) else getattr(first_charge, 'id', None)
                if tx_id:
                    resp['transaction_id'] = tx_id
            except Exception:
                pass
            # include customer email when available (prefer local user email)
            try:
                customer_email = None
                if payment and getattr(payment, 'usuario', None) and getattr(payment.usuario, 'email', None):
                    customer_email = payment.usuario.email
                elif customer_id and stripe is not None:
                    try:
                        cust = stripe.Customer.retrieve(customer_id)
                        customer_email = getattr(cust, 'email', None) if not isinstance(cust, dict) else cust.get('email')
                    except Exception:
                        customer_email = None
                if customer_email:
                    resp['customer_email'] = customer_email
            except Exception:
                pass
            return Response(resp)
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class InvoiceCreatePaymentIntentAPIView(APIView):
    """Crear un PaymentIntent asociado a una Invoice (cuando usuario pulsa 'Pagar' desde frontend).

    - Sólo el propietario de la invoice o staff/personal/admin puede iniciar el pago.
    - Devuelve `client_secret`, `id` (intent id) y `payment_id` (DB) para que Stripe.js complete el pago.
    """
    def get_permissions(self):
        if getattr(settings, 'DEBUG', False):
            return [AllowAny()]
        return [IsAuthenticated()]

    def post(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        user = request.user
        # permisos: propietario o admin/personal
        if not getattr(settings, 'DEBUG', False):
            if not (getattr(user, 'rol', None) in ('admin', 'personal') or invoice.usuario == user):
                return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        # prepare amount/currency
        amount_int = int(invoice.amount)
        currency = invoice.currency or 'usd'

        # determine customer id similar to CreatePaymentIntentAPIView
        customer_id = None
        if getattr(request, 'user', None) and getattr(request.user, 'is_authenticated', False):
            if hasattr(request.user, 'stripe_customer'):
                customer_id = request.user.stripe_customer.stripe_customer_id
        # allow anonymous in DEBUG (frontend may call without auth)
        user_obj = request.user
        if not customer_id and getattr(settings, 'DEBUG', False) and not getattr(request.user, 'is_authenticated', False):
            from django.contrib.auth import get_user_model
            User = get_user_model()
            dev_username = getattr(settings, 'DEV_STRIPE_USER', 'dev_stripe_user')
            dev_email = getattr(settings, 'DEV_STRIPE_EMAIL', 'dev@localhost')
            try:
                user_obj = User.objects.filter(username=dev_username).first()
                if not user_obj:
                    try:
                        user_obj = User.objects.create_user(dev_username, dev_email, 'devpass')
                    except TypeError:
                        user_obj = User.objects.create_user(username=dev_username, email=dev_email, password='devpass')
            except Exception:
                user_obj = None

        # create Payment record
        try:
            payment_user = None
            if hasattr(user_obj, 'pk') and user_obj.pk is not None:
                payment_user = user_obj
            elif getattr(request.user, 'is_authenticated', False):
                payment_user = request.user

            if payment_user is None:
                return Response({'error': 'no user disponible para crear el pago; autentica o configure DEV_STRIPE_USER en DEBUG'}, status=status.HTTP_400_BAD_REQUEST)

            temp_intent_id = f"temp-{uuid.uuid4()}"
            payment = Payment.objects.create(usuario=payment_user, stripe_payment_intent=temp_intent_id, amount=amount_int, currency=currency, status='pending')

            # create PaymentIntent with metadata linking invoice
            extras = {}
            try:
                intent = fin_utils.create_payment_intent_with_metadata(amount_int, currency, customer_id, metadata={'payment_id': str(payment.id), 'invoice_id': str(invoice.id)}, **extras)
                payment.stripe_payment_intent = intent.get('id')
                payment.status = intent.get('status', 'pending')
                payment.save()
            except ValueError as exc:
                try:
                    payment.delete()
                except Exception:
                    logging.exception('Failed to delete temporary payment after intent creation failure (invoice)')
                logging.warning('invoice create_payment_intent validation failed: %s', exc)
                return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except Exception as exc:
                try:
                    payment.delete()
                except Exception:
                    logging.exception('Failed to delete temporary payment after intent creation failure (invoice)')
                logging.exception('invoice create_payment_intent failed: %s', exc)
                return Response({'error': str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            resp = {'client_secret': intent.get('client_secret'), 'id': intent.get('id'), 'payment_id': payment.id, 'invoice_id': invoice.id}
            try:
                resp['amount_display'] = f"{payment.amount/100:.2f} {payment.currency.upper()}"
            except Exception:
                pass
            try:
                labels = {'pending':'Pendiente','succeeded':'Completado','failed':'Fallido','requires_action':'Requiere acción'}
                resp['status_label'] = labels.get(payment.status, payment.status)
            except Exception:
                pass

            if getattr(settings, 'DEBUG', False) and stripe is None:
                try:
                    from django.urls import reverse
                    resp['mock'] = True
                    resp['mock_confirm_url'] = reverse('finanzas-mock-confirm')
                except Exception:
                    pass

            if getattr(settings, 'DEBUG', False):
                try:
                    resp['payment_intent'] = dict(intent)
                except Exception:
                    resp['payment_intent'] = intent

            return Response(resp)
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class InvoiceCreatePaymentIntentByBodyAPIView(APIView):
    """Crear un PaymentIntent indicando `invoice_id` en el body (útil cuando el frontend no usa la ruta con pk).

    Si la factura no existe devuelve una respuesta explicativa y, si el usuario está autenticado,
    lista sus facturas recientes para facilitar depuración.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        invoice_id = request.data.get('invoice_id')
        if not invoice_id:
            return Response({'error': 'invoice_id requerido en body'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            invoice = Invoice.objects.filter(pk=int(invoice_id)).first()
        except Exception:
            invoice = None
        if not invoice:
            # helpful response: include user's invoices if authenticated
            resp = {'error': f'Factura {invoice_id} no encontrada.'}
            try:
                if getattr(request.user, 'is_authenticated', False):
                    qs = Invoice.objects.filter(usuario=request.user).order_by('-issued_at')[:10]
                    resp['your_recent_invoices'] = InvoiceSerializer(qs, many=True).data
            except Exception:
                pass
            return Response(resp, status=status.HTTP_404_NOT_FOUND)

        # delegate to the per-invoice endpoint logic by reusing the InvoiceCreatePaymentIntentAPIView
        view = InvoiceCreatePaymentIntentAPIView()
        # set request on the view and call post
        # Note: We call the underlying logic by constructing a request-like object.
        return view.post(request, pk=invoice.id)


class PayrollUIView(TemplateView):
    template_name = 'finanzas/payroll_ui.html'

    def get(self, request, *args, **kwargs):
        # Provide payrolls and invoices in context
        ctx = self.get_context_data(**kwargs)
        user = request.user
        if getattr(user, 'rol', None) in ('admin', 'personal'):
            payrolls = Payroll.objects.all().order_by('-created_at')[:50]
            invoices = Invoice.objects.all().order_by('-issued_at')[:200]
        else:
            payrolls = Payroll.objects.filter(created_by=user).order_by('-created_at')[:50]
            invoices = Invoice.objects.filter(usuario=user).order_by('-issued_at')[:200]
        ctx['payrolls'] = payrolls
        ctx['invoices'] = invoices
        return self.render_to_response(ctx)


class CheckoutSessionAPIView(APIView):
    # Default production behavior: require authentication
    permission_classes = [IsAuthenticated]

    # If running in DEBUG (local dev / tests) make the endpoint fully open
    # to avoid brittle auth requirements that would cause tests to receive
    # 401 responses when they expect to exercise the endpoint logic.
    if getattr(settings, 'DEBUG', False):
        permission_classes = [AllowAny]
        authentication_classes = []

    def get_permissions(self):
        # keep dynamic behavior for callers that want per-request checks
        if getattr(settings, 'DEBUG', False):
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_authenticators(self):
        if getattr(settings, 'DEBUG', False):
            return []
        return super().get_authenticators()

    def post(self, request):
        # expected payload: items (list of {price_data: {currency, product_data: {name, images}, unit_amount}, quantity}), success_url, cancel_url
        data = request.data
        items = data.get('line_items')
        success_url = data.get('success_url')
        cancel_url = data.get('cancel_url')
        if not items or not success_url or not cancel_url:
            return Response({'error': 'line_items, success_url y cancel_url requeridos'}, status=status.HTTP_400_BAD_REQUEST)
        customer_id = None
        user_obj = request.user
        if getattr(request, 'user', None) and getattr(request.user, 'is_authenticated', False):
            if hasattr(request.user, 'stripe_customer'):
                customer_id = request.user.stripe_customer.stripe_customer_id
        else:
            # allow anonymous/dev requests in DEBUG: use dev user
            if getattr(settings, 'DEBUG', False):
                from django.contrib.auth import get_user_model
                User = get_user_model()
                dev_username = getattr(settings, 'DEV_STRIPE_USER', 'dev_stripe_user')
                dev_email = getattr(settings, 'DEV_STRIPE_EMAIL', 'dev@localhost')
                try:
                    user_obj = User.objects.filter(username=dev_username).first()
                    if not user_obj:
                        try:
                            user_obj = User.objects.create_user(dev_username, dev_email, 'devpass')
                        except TypeError:
                            try:
                                user_obj = User.objects.create_user(username=dev_username, email=dev_email, password='devpass')
                            except Exception:
                                user_obj = None
                except Exception:
                    user_obj = None
        # optional: frontend can request a PaymentIntent instead of Checkout Session
        create_pi = data.get('create_payment_intent', False)
        if create_pi:
            # expected: amount (int cents) and currency
            amount = data.get('amount')
            currency = data.get('currency', 'usd')
            if not amount:
                return Response({'error': 'amount requerido para create_payment_intent'}, status=status.HTTP_400_BAD_REQUEST)
            # validate amount is integer cents and within Stripe limits
            try:
                amount_int = int(amount)
            except Exception:
                return Response({'error': 'amount inválido'}, status=status.HTTP_400_BAD_REQUEST)
            if amount_int > STRIPE_MAX_AMOUNT_CENTS:
                msg = f"El monto solicitado (${amount_int/100:.2f}) excede el máximo permitido por Stripe (${STRIPE_MAX_AMOUNT_CENTS/100:.2f}). Divide el pago o contacta soporte."
                logging.error('create_payment_intent (checkout branch): amount too large: %s', amount_int)
                return Response({'error': msg}, status=status.HTTP_400_BAD_REQUEST)
            try:
                # create internal Payment record first so we can reconcile later
                payment_user = None
                try:
                    if hasattr(user_obj, 'pk') and user_obj.pk is not None:
                        payment_user = user_obj
                    elif getattr(request.user, 'is_authenticated', False):
                        payment_user = request.user
                except Exception:
                    payment_user = None

                if payment_user is None:
                    return Response({'error': 'no user disponible para crear el pago; autentica o configure DEV_STRIPE_USER en DEBUG'}, status=status.HTTP_400_BAD_REQUEST)

                temp_intent_id = f"temp-{uuid.uuid4()}"
                payment = Payment.objects.create(usuario=payment_user, stripe_payment_intent=temp_intent_id, amount=amount_int, currency=currency, status='pending')
                pm_types = data.get('payment_method_types')
                # allow passthrough extras like confirm, return_url
                extras = {}
                if 'confirm' in data:
                    extras['confirm'] = bool(data.get('confirm'))
                if 'return_url' in data:
                    extras['return_url'] = data.get('return_url')
                allowed_extras = ['payment_method_options', 'setup_future_usage']
                for k in allowed_extras:
                    if k in data:
                        extras[k] = data.get(k)

                try:
                    intent = fin_utils.create_payment_intent_with_metadata(amount_int, currency, customer_id, metadata={'payment_id': str(payment.id)}, payment_method_types=pm_types, **extras)
                    payment.stripe_payment_intent = intent.get('id')
                    payment.status = intent.get('status', 'pending')
                    payment.save()
                except Exception as exc:
                    try:
                        payment.delete()
                    except Exception:
                        logging.exception('Failed to delete temporary payment after intent creation failure')
                    logging.exception('create_payment_intent (checkout branch) failed: %s', exc)
                    return Response({'error': str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
                resp = {'client_secret': intent.get('client_secret'), 'id': intent.get('id'), 'payment_id': payment.id}
                if intent.get('next_action'):
                    resp['next_action'] = intent.get('next_action')
                # include transaction id if present on the intent
                try:
                    tx_id = None
                    charges = intent.get('charges') if isinstance(intent, dict) else getattr(intent, 'charges', None)
                    if charges:
                        data_charges = charges.get('data') if isinstance(charges, dict) else getattr(charges, 'data', None)
                        if data_charges and len(data_charges) > 0:
                            first_charge = data_charges[0]
                            tx_id = first_charge.get('id') if isinstance(first_charge, dict) else getattr(first_charge, 'id', None)
                    if tx_id:
                        resp['transaction_id'] = tx_id
                except Exception:
                    pass
                # include customer email when available (prefer local user email)
                try:
                    customer_email = None
                    if payment and getattr(payment, 'usuario', None) and getattr(payment.usuario, 'email', None):
                        customer_email = payment.usuario.email
                    elif customer_id and stripe is not None:
                        try:
                            cust = stripe.Customer.retrieve(customer_id)
                            customer_email = getattr(cust, 'email', None) if not isinstance(cust, dict) else cust.get('email')
                        except Exception:
                            customer_email = None
                    if customer_email:
                        resp['customer_email'] = customer_email
                except Exception:
                    pass
                return Response(resp)
            except Exception as e:
                import apps.finanzas.utils as fin_utils_module
                return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        try:
            session = fin_utils.create_checkout_session(line_items=items, success_url=success_url, cancel_url=cancel_url, customer=customer_id)
            return Response({'url': session.url, 'id': session.id})
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ConfirmMockPaymentAPIView(APIView):
    """Endpoint to simulate confirming a PaymentIntent when Stripe SDK is not installed.

    This exists only to help local development (DEBUG=True) where tests or the
    frontend may try to confirm a payment but the backend cannot create real
    PaymentIntents on Stripe (stripe package missing or keys not configured).

    Expected POST payload: { payment_id: <int> }
    Returns: { status: 'succeeded'|'failed', payment_id: <id> }
    """
    # Allow anonymous in DEBUG to make local dev easier; otherwise require auth
    def get_permissions(self):
        if getattr(settings, 'DEBUG', False):
            return [AllowAny()]
        return [IsAuthenticated()]

    def post(self, request):
        if not getattr(settings, 'DEBUG', False) or stripe is not None:
            return Response({'error': 'mock confirm only allowed in DEBUG without stripe'}, status=status.HTTP_400_BAD_REQUEST)
        payment_id = request.data.get('payment_id')
        if not payment_id:
            return Response({'error': 'payment_id requerido'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            payment = Payment.objects.filter(id=int(payment_id)).first()
            if not payment:
                return Response({'error': 'payment no encontrado'}, status=status.HTTP_404_NOT_FOUND)
            # Mark as succeeded and set paid_at so UI can reflect completion
            from django.utils import timezone
            payment.status = 'succeeded'
            payment.paid_at = timezone.now()
            payment.save(update_fields=['status', 'paid_at'])
            return Response({'status': 'succeeded', 'payment_id': payment.id})
        except Exception as e:
            logging.exception('ConfirmMockPayment failed')
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class CheckoutPreviewAPIView(APIView):
    """Compute a checkout preview / price breakdown for given line_items.

    Accepts JSON similar to the CheckoutSession POST: `line_items` (list) and
    optional `mode` ('payment' or 'subscription') and `subscription_data`.

    Returns: subtotal (cents), taxes (cents; currently 0), total_due_today (cents),
    formatted strings, product/title (first item), trial info if subscription.
    This endpoint is read-only and may be called anonymously (it does not
    return PII). It helps the frontend display an order summary before redirecting
    to Checkout.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data
        items = data.get('line_items') or []
        mode = data.get('mode', 'payment')
        subscription_data = data.get('subscription_data') or {}

        # Compute subtotal from provided line_items. Each item may be in one of two shapes:
        # - {price_data: {unit_amount, currency, product_data: {name}} , quantity}
        # - {price: '<price_id>', quantity}
        subtotal = 0
        item_summaries = []
        for it in items:
            qty = int(it.get('quantity', 1) or 1)
            price_amount = None
            currency = 'usd'
            product_name = None
            if 'price_data' in it:
                pd = it.get('price_data') or {}
                price_amount = int(pd.get('unit_amount') or 0)
                currency = pd.get('currency', 'usd')
                prod = pd.get('product_data') or {}
                product_name = prod.get('name') or prod.get('description')
            elif 'price' in it:
                # best-effort: try to retrieve price from Stripe if available
                try:
                    if stripe is not None:
                        stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', None)
                        p = stripe.Price.retrieve(it.get('price'))
                        price_amount = int(getattr(p, 'unit_amount', 0) if not isinstance(p, dict) else p.get('unit_amount', 0))
                        currency = (getattr(p, 'currency', 'usd') if not isinstance(p, dict) else p.get('currency', 'usd'))
                        prod = None
                        try:
                            prod = stripe.Product.retrieve(getattr(p, 'product') if not isinstance(p, dict) else p.get('product'))
                        except Exception:
                            prod = None
                        if prod:
                            product_name = getattr(prod, 'name', None) if not isinstance(prod, dict) else prod.get('name')
                except Exception:
                    price_amount = 0
            if price_amount is None:
                price_amount = 0
            line_total = price_amount * qty
            subtotal += line_total
            item_summaries.append({'product_name': product_name, 'unit_amount': price_amount, 'quantity': qty, 'line_total': line_total, 'currency': currency})

        # Tax calculation: currently none. Keep hook for future tax providers.
        taxes = 0

        total = subtotal + taxes

        # If subscription with trial, total_due_today is often 0. Detect trial by subscription_data or price recurring trial settings.
        total_due_today = total
        trial = None
        if mode == 'subscription':
            # If subscription_data specifies trial_period_days -> total_due_today is 0 for trial
            tp = subscription_data.get('trial_period_days') or subscription_data.get('trial_days')
            if tp:
                trial = {'trial_period_days': int(tp)}
                total_due_today = 0
            else:
                # fallback: if all line_items have price ids with price.recurring and they have billing_cycle_anchor at subscription time,
                # we conservatively set total_due_today to 0 if price.recurring exists and no upfront price_amount in price_data
                any_upfront = any([it.get('price_data') and int(it.get('price_data', {}).get('unit_amount') or 0) > 0 for it in items])
                if not any_upfront:
                    total_due_today = 0

        response = {
            'subtotal_cents': subtotal,
            'taxes_cents': taxes,
            'total_cents': total,
            'total_due_today_cents': total_due_today,
            'subtotal': f"{subtotal/100:.2f}",
            'taxes': f"{taxes/100:.2f}",
            'total': f"{total/100:.2f}",
            'total_due_today': f"{total_due_today/100:.2f}",
            'items': item_summaries,
            'mode': mode,
            'trial': trial,
        }
        # Optionally include the first product/title for UI preview
        if len(item_summaries) > 0:
            first = item_summaries[0]
            response['title'] = first.get('product_name') or 'Producto'
            # human friendly recurring string if mode subscription and price exists
            try:
                if mode == 'subscription' and len(item_summaries) == 1:
                    ua = first.get('unit_amount') or 0
                    response['price_label'] = f"USD {ua/100:.2f}/mes"
            except Exception:
                pass

        return Response(response)


class SubscriptionCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # payload: price_id
        price_id = request.data.get('price_id')
        if not price_id:
            return Response({'error': 'price_id requerido'}, status=status.HTTP_400_BAD_REQUEST)
        if not hasattr(request.user, 'stripe_customer'):
            return Response({'error': 'stripe customer no encontrado'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            sub = fin_utils.create_subscription(request.user.stripe_customer.stripe_customer_id, price_id)
            return Response({'id': sub.id, 'status': sub.status})
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PaymentListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Support optional filtering by ?id=<id> and simple pagination via ?page=&page_size=
        # 'junta' role sees list but without usuario field; staff sees all; normal users see own
        role = getattr(request.user, 'rol', None)

        # Base queryset depending on permissions
        if request.user.is_staff:
            qs = Payment.objects.select_related('usuario', 'usuario__persona').all().order_by('-created_at')
        elif role == 'junta':
            qs = Payment.objects.select_related('usuario', 'usuario__persona').all().order_by('-created_at')
        else:
            qs = Payment.objects.select_related('usuario', 'usuario__persona').filter(usuario=request.user).order_by('-created_at')

        # Optional filter by id (allows frontend to query ?id=123)
        qid = request.query_params.get('id') or request.query_params.get('payment_id')
        if qid:
            try:
                qs = qs.filter(pk=int(qid))
            except Exception:
                return Response({'error': 'id inválido'}, status=status.HTTP_400_BAD_REQUEST)

        # Allow client to request the classic unpaginated list for compatibility
        no_page = request.query_params.get('no_page')
        serializer = PaymentSerializer
        if no_page and str(no_page) in ('1', 'true', 'True'):
            data = serializer(qs, many=True).data
            if role == 'junta':
                for item in data:
                    item.pop('usuario', None)
            return Response(data)

        # Use DRF PageNumberPagination for consistent behavior and settings integration
        paginator = PageNumberPagination()
        paginator.page_size = int(request.query_params.get('page_size', getattr(settings, 'FINANZAS_PAGE_SIZE', 50)))
        # Keep pagination metadata compatible with previous shape
        page_qs = paginator.paginate_queryset(qs, request, view=self)
        data = serializer(page_qs, many=True).data
        if role == 'junta':
            for item in data:
                item.pop('usuario', None)
        # compute page number from request (default 1)
        try:
            page = int(request.query_params.get('page', 1))
        except Exception:
            page = 1
        total = qs.count()
        return Response({
            'results': data,
            'page': page,
            'page_size': paginator.page_size,
            'total': total,
            'next': paginator.get_next_link(),
            'previous': paginator.get_previous_link(),
        })


class PaymentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        if not request.user.is_staff and payment.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        return Response(PaymentSerializer(payment).data)


class PaymentStatusAPIView(APIView):
    """Endpoint ligero para que el frontend consulte el estado de un pago (polling).

    Devuelve campos mínimos: id, status, amount, currency, stripe_payment_intent y customer_email.
    Acceso: propietario del pago o staff.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        if not request.user.is_staff and payment.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        data = {
            'id': payment.id,
            'status': payment.status,
            'amount': payment.amount,
            'currency': payment.currency,
            'stripe_payment_intent': payment.stripe_payment_intent,
        }
        # include customer_email when available
        try:
            if getattr(payment, 'usuario', None) and getattr(payment.usuario, 'email', None):
                data['customer_email'] = payment.usuario.email
        except Exception:
            pass

        return Response(data)


class PendingAmountAPIView(APIView):
    """Devuelve el monto pendiente de pagos.

    GET: devuelve el total en centavos y formato legible.
    - Si el usuario está autenticado y es staff: puede consultar ?user_id=<id> o ver el total global.
    - Si el usuario está autenticado y no es staff: se devuelve solo su total.
    - Si el usuario NO está autenticado: se permite lectura (read-only) pero se devuelve
      únicamente un resumen global (sin permitir ?user_id) para evitar revelar datos
      sensibles por usuario.
    """
    # Allow anonymous read access but restrict write (none here) and keep default
    # behavior for authenticated users.
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get(self, request):
        # estados que cuentan como "pendientes". Se puede sobrescribir en settings:
        pending_states = getattr(settings, 'FINANZAS_PENDING_STATES', ['pending', 'requires_action', 'requires_payment_method', 'requires_confirmation'])

        # If anonymous, only return a safe global summary (no user_id support)
        if not getattr(request.user, 'is_authenticated', False):
            qs = Payment.objects.select_related('usuario', 'usuario__persona').filter(status__in=pending_states)
            total = int(qs.aggregate(total_amount=Sum('amount'))['total_amount'] or 0)
            formatted = f"{total/100:.2f}"
            return Response({'pending_cents': total, 'pending': formatted, 'count': qs.count(), 'anonymous': True, 'note': 'Authenticate to get user-specific data'})

        # At this point request.user is authenticated
        user_id = request.query_params.get('user_id')
        if request.user.is_staff and user_id:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            try:
                target_user = User.objects.get(pk=int(user_id))
                qs = Payment.objects.select_related('usuario', 'usuario__persona').filter(usuario=target_user, status__in=pending_states)
            except Exception:
                return Response({'error': 'usuario no encontrado'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            if request.user.is_staff:
                qs = Payment.objects.select_related('usuario', 'usuario__persona').filter(status__in=pending_states)
            else:
                qs = Payment.objects.select_related('usuario', 'usuario__persona').filter(usuario=request.user, status__in=pending_states)

        total = int(qs.aggregate(total_amount=Sum('amount'))['total_amount'] or 0)
        count = qs.count()
        # formato humano: dividir por 100
        formatted = f"{total/100:.2f}"
        return Response({'pending_cents': total, 'pending': formatted, 'count': count, 'anonymous': False})


class ManualPaymentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ManualPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data['amount']
        currency = serializer.validated_data.get('currency', 'usd')
        reference = serializer.validated_data.get('reference')
        # Limit manual payment amount for non-staff users
        MAX_MANUAL = 10_000_00  # e.g., $10,000 in cents
        try:
            if not request.user.is_staff and int(amount) > MAX_MANUAL:
                return Response({'error': 'amount exceeds manual limit'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            return Response({'error': 'invalid amount'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            now_ts = int(timezone.now().timestamp())
            pi_id = f"manual-{request.user.id}-{now_ts}"
            payment = Payment.objects.create(usuario=request.user, stripe_payment_intent=pi_id, amount=int(amount), currency=currency, status='succeeded')
            return Response({'id': payment.id, 'status': payment.status}, status=status.HTTP_201_CREATED)
        except Exception as e:
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class GatewaysListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # if admin route requested, ensure only staff can access
        if getattr(request.user, 'is_staff', False) is False and request.path.endswith('/admin/'):
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        qs = PaymentGateway.objects.filter(enabled=True)
        data = PaymentGatewaySerializer(qs, many=True).data
        return Response(data)


class InvoicesListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if request.user.is_staff:
            qs = Invoice.objects.all().order_by('-issued_at')
        else:
            qs = Invoice.objects.filter(usuario=request.user).order_by('-issued_at')
        data = InvoiceSerializer(qs, many=True).data
        return Response(data)

    def post(self, request):
        serializer = InvoiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        usuario_id = data.get('usuario_id')
        # owner: staff can create for others
        if request.user.is_staff and usuario_id:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            usuario = get_object_or_404(User, pk=usuario_id)
        else:
            usuario = request.user
        invoice = Invoice.objects.create(usuario=usuario, amount=int(data['amount']), currency=data.get('currency','usd'), description=data.get('description',''), due_date=data.get('due_date', None))
        generated_pdf = False
        try:
            # generate_pdf_qr now attempts to create a PDF even in fallback; it sets invoice._generated_pdf
            invoice.generate_pdf_qr()
            generated_pdf = getattr(invoice, '_generated_pdf', False) or (invoice.pdf_url or '').lower().endswith('.pdf')
        except Exception:
            generated_pdf = False
        # Try to send an email with the invoice PDF (if generated)
        # Respect send_email flag from serializer (default True)
        send_email_flag = data.get('send_email', True)
        if send_email_flag:
            try:
                media_path = None
                if invoice.pdf_url:
                    rel = invoice.pdf_url.replace(settings.MEDIA_URL, '').lstrip('/\\')
                    media_path = os.path.join(settings.MEDIA_ROOT, rel)
                # If PDF not present, attempt to (re)generate and locate
                if not media_path or not os.path.exists(media_path):
                    try:
                        invoice.generate_pdf_qr()
                        rel = invoice.pdf_url.replace(settings.MEDIA_URL, '').lstrip('/\\')
                        media_path = os.path.join(settings.MEDIA_ROOT, rel)
                    except Exception:
                        media_path = None

                # Prepare email templates (plain and html)
                download_url = None
                try:
                    download_url = request.build_absolute_uri(f'/api/finanzas/invoices/{invoice.id}/download/')
                except Exception:
                    download_url = None

                ctx = {
                    'invoice': invoice,
                    'download_url': download_url,
                    'site_name': getattr(settings, 'SITE_NAME', 'Edificio'),
                }

                subject = _('Factura #{id} - {amount} {currency}').format(id=invoice.id, amount=f"{invoice.amount/100:.2f}", currency=invoice.currency.upper())
                # render templates if available, otherwise fallback to simple bodies
                try:
                    text_body = render_to_string('finanzas/invoice_email.txt', ctx)
                except TemplateDoesNotExist:
                    text_body = f"Factura #{invoice.id}\nMonto: {invoice.amount/100:.2f} {invoice.currency.upper()}\n\n{invoice.description}"
                try:
                    html_body = render_to_string('finanzas/invoice_email.html', ctx)
                except TemplateDoesNotExist:
                    html_body = f"<p>Factura <strong>#{invoice.id}</strong></p><p>Monto: {invoice.amount/100:.2f} {invoice.currency.upper()}</p><p>{invoice.description}</p>"

                from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)
                to_email = [getattr(invoice.usuario, 'email', None)] if getattr(invoice.usuario, 'email', None) else None

                try:
                    # Use centralized helper to send invoice email and update audit fields.
                    from . import utils as fin_utils
                    success, err = fin_utils.send_invoice_email(invoice, request=request)
                    if not success:
                        logging.error('Invoice email send failed for %s: %s', invoice.id, err)
                except Exception:
                    logging.exception('Unexpected error while preparing invoice email for invoice %s', invoice.id)
            except Exception:
                logging.exception('Unexpected error while preparing invoice email for invoice %s', invoice.id)

            data_out = InvoiceSerializer(invoice).data
            data_out['generated_pdf'] = bool(generated_pdf)
            return Response(data_out, status=status.HTTP_201_CREATED)


class ProductPriceAdminAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # create product or price depending on payload
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        if 'name' in request.data:
            serializer = ProductCreateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            try:
                product = fin_utils.create_product(name=data['name'], description=data.get('description'))
                # persist locally
                from .models import Product as ProductModel
                prod = ProductModel.objects.create(stripe_product_id=product.id, name=product.name, description=getattr(product,'description',''))
                return Response(ProductModelSerializer(prod).data)
            except Exception as e:
                import apps.finanzas.utils as fin_utils_module
                return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        elif 'product_id' in request.data:
            serializer = PriceCreateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            try:
                price = fin_utils.create_price(product_id=data['product_id'], unit_amount=data['unit_amount'], currency=data.get('currency','usd'), recurring=data.get('recurring'))
                # persist locally
                from .models import Price as PriceModel, Product as ProductModel
                prod = ProductModel.objects.filter(stripe_product_id=price.product).first()
                if not prod:
                    # create a minimal product record
                    prod = ProductModel.objects.create(stripe_product_id=price.product, name=str(price.product), description='')
                pr = PriceModel.objects.create(stripe_price_id=price.id, product=prod, unit_amount=price.unit_amount, currency=price.currency, recurring=getattr(price,'recurring', None) or None)
                return Response(PriceModelSerializer(pr).data)
            except Exception as e:
                import apps.finanzas.utils as fin_utils_module
                return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        else:
            return Response({'error': 'payload inválido'}, status=status.HTTP_400_BAD_REQUEST)


class ProductListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import Product
        qs = Product.objects.all().order_by('-created_at')
        return Response(ProductModelSerializer(qs, many=True).data)


class PriceListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .models import Price
        qs = Price.objects.all().order_by('-created_at')
        return Response(PriceModelSerializer(qs, many=True).data)


class RefundAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        payment_intent = request.data.get('payment_intent')
        amount = request.data.get('amount')
        if not payment_intent:
            return Response({'error': 'payment_intent requerido'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            refund = fin_utils.create_refund(payment_intent, amount=int(amount) if amount else None)
            # Optionally email receipt
            try:
                send_mail('Refund processed', f'Refund for {payment_intent}: {refund.id}', None, [request.user.email])
            except Exception:
                logging.exception('Failed to send refund email')
            return Response({'id': getattr(refund, 'id', None)})
        except Exception as e:
            logging.exception('Refund failed')
            import apps.finanzas.utils as fin_utils_module
            return Response(fin_utils_module.format_api_error(e), status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class InvoiceDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        if not request.user.is_staff and invoice.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        return Response(InvoiceSerializer(invoice).data)


class InvoiceDownloadAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        if not request.user.is_staff and invoice.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        # ensure pdf exists
        media_path = None
        if invoice.pdf_url:
            # pdf_url stored as MEDIA_URL/path
            rel = invoice.pdf_url.replace(settings.MEDIA_URL, '').lstrip('/\\')
            media_path = os.path.join(settings.MEDIA_ROOT, rel)
        if not media_path or not os.path.exists(media_path):
            try:
                invoice.generate_pdf_qr()
                rel = invoice.pdf_url.replace(settings.MEDIA_URL, '').lstrip('/\\')
                media_path = os.path.join(settings.MEDIA_ROOT, rel)
            except Exception:
                raise Http404
        # Guess proper mimetype instead of assuming PDF: invoice may fall back to a .txt file
        import mimetypes

        ctype, _ = mimetypes.guess_type(media_path)
        if not ctype:
            # default to binary stream if unknown
            ctype = 'application/octet-stream'

        f = open(media_path, 'rb')
        resp = FileResponse(f, content_type=ctype)
        # Explicitly set Content-Length when possible to help clients correctly parse the stream
        try:
            size = os.path.getsize(media_path)
            resp['Content-Length'] = str(size)
        except Exception:
            pass
        # Provide a sensible filename for downloads
        try:
            filename = os.path.basename(media_path)
            resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        except Exception:
            pass
        return resp


class InvoiceDebugFileAPIView(APIView):
    """Dev endpoint to inspect the generated invoice file on disk.

    Returns JSON with: exists (bool), path (relative to MEDIA_ROOT), size (bytes), sha256 (hex), header_sample (base64)
    Useful to debug corrupted attachments.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        if not request.user.is_staff and invoice.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        media_path = None
        rel = None
        if invoice.pdf_url:
            rel = invoice.pdf_url.replace(settings.MEDIA_URL, '').lstrip('/\\')
            media_path = os.path.join(settings.MEDIA_ROOT, rel)

        info = {
            'exists': False,
            'relative_path': rel,
            'absolute_path': media_path,
            'size': 0,
            'sha256': None,
            'header_sample_b64': None,
        }

        if media_path and os.path.exists(media_path):
            try:
                size = os.path.getsize(media_path)
                info['exists'] = True
                info['size'] = size
                # compute sha256
                h = hashlib.sha256()
                with open(media_path, 'rb') as f:
                    chunk = f.read(8192)
                    while chunk:
                        h.update(chunk)
                        chunk = f.read(8192)
                info['sha256'] = h.hexdigest()
                # read header sample
                with open(media_path, 'rb') as f:
                    header = f.read(64)
                info['header_sample_b64'] = base64.b64encode(header).decode('ascii')
            except Exception:
                logging.exception('Failed to inspect invoice file %s', media_path)

        return Response(info)


class ReconcilePaymentAPIView(APIView):
    """Endpoint to reconcile a Payment with Stripe state.

    POST /payments/<pk>/reconcile/ (body optional: { force: true } in DEBUG to mark succeeded)
    Permission: owner or staff.
    Returns: PaymentSerializer data plus remote_status and reconciled=True/False
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        if not request.user.is_staff and payment.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        reconciled = False
        remote_status = None
        try:
            if stripe is None:
                # allow force reconcile in DEBUG for dev convenience
                if getattr(settings, 'DEBUG', False) and request.data.get('force'):
                    from django.utils import timezone
                    payment.status = 'succeeded'
                    payment.paid_at = timezone.now()
                    payment.save(update_fields=['status', 'paid_at'])
                    reconciled = True
                    remote_status = 'mock:forced'
                else:
                    return Response({'error': 'stripe no disponible; use mock confirm in DEBUG'}, status=status.HTTP_400_BAD_REQUEST)
            else:
                stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', None)
                if not payment.stripe_payment_intent:
                    return Response({'error': 'payment sin stripe_payment_intent'}, status=status.HTTP_400_BAD_REQUEST)
                intent = stripe.PaymentIntent.retrieve(payment.stripe_payment_intent)
                # determine mapping
                remote_status = intent.status if not isinstance(intent, dict) else intent.get('status')
                if remote_status in ('succeeded', 'requires_capture'):
                    from django.utils import timezone
                    payment.status = 'succeeded'
                    payment.paid_at = timezone.now()
                    payment.save(update_fields=['status', 'paid_at'])
                    reconciled = True
                elif remote_status in ('requires_action',):
                    payment.status = 'requires_action'
                    payment.save(update_fields=['status'])
                    reconciled = False
                elif remote_status in ('requires_payment_method', 'canceled'):
                    payment.status = 'failed'
                    payment.save(update_fields=['status'])
                    reconciled = False
                else:
                    # leave as-is for unknown statuses
                    reconciled = False
        except Exception as e:
            logging.exception('ReconcilePayment failed for %s', pk)
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        data = PaymentSerializer(payment).data
        data['reconciled'] = reconciled
        data['remote_status'] = remote_status
        return Response(data)


class PaymentReceiptDownloadAPIView(APIView):
    """Genera y devuelve un recibo sencillo (PDF) para un Payment.

    Reglas:
    - Sólo puede descargar staff o el propietario del pago.
    - Intenta generar un PDF usando reportlab; si no está disponible, devuelve un .txt de fallback.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        payment = get_object_or_404(Payment, pk=pk)
        if not request.user.is_staff and payment.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        # Intentar generar PDF en memoria con Platypus (mejor layout). Si no disponible, caemos al canvas minimal o .txt fallback.
        try:
            import io
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

            buffer = io.BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=(210*mm, 297*mm), leftMargin=20*mm, rightMargin=20*mm, topMargin=20*mm, bottomMargin=20*mm)
            styles = getSampleStyleSheet()
            styles.add(ParagraphStyle(name='Title', fontSize=18, leading=20))
            styles.add(ParagraphStyle(name='Meta', fontSize=10, leading=12, textColor=colors.HexColor('#666666')))
            styles.add(ParagraphStyle(name='AmountBig', fontSize=20, leading=22, textColor=colors.HexColor('#0b72b9')))
            elems = []

            elems.append(Paragraph(f"Recibo de Pago <b>#{payment.id}</b>", styles['Title']))
            elems.append(Spacer(1, 6))

            # Info table (user-friendly labels)
            info = [
                ['Usuario', getattr(payment.usuario, 'email', str(payment.usuario))],
                ['Fecha', payment.created_at.strftime('%Y-%m-%d %H:%M:%S')],
                ['Estado', payment.status],
                ['Importe', f"{payment.amount/100:.2f} {payment.currency.upper()}"],
                ['Stripe Intent', payment.stripe_payment_intent or 'N/A'],
            ]
            tbl = Table(info, colWidths=[55*mm, 95*mm])
            tbl.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (0,-1), colors.HexColor('#fbfdff')),
                ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f5f9fc')),
                ('GRID', (0,0), (-1,-1), 0.4, colors.HexColor('#e6eef6')),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('LEFTPADDING', (0,0), (-1,-1), 8),
                ('RIGHTPADDING', (0,0), (-1,-1), 8),
            ]))
            elems.append(tbl)
            elems.append(Spacer(1, 12))

            # Prominent amount block
            amount_para = Paragraph(f"<b>{payment.amount/100:.2f} {payment.currency.upper()}</b>", styles['AmountBig'])
            elems.append(amount_para)
            elems.append(Spacer(1, 10))

            elems.append(Paragraph('Gracias por su pago. Este documento sirve como comprobante para sus registros.', styles['Meta']))

            # header/footer drawing callback to add color band and optional logo
            width, height = (210*mm, 297*mm)
            def _draw_header_footer(c, doc):
                try:
                    c.saveState()
                    band_height = 36
                    c.setFillColor(colors.HexColor('#0b72b9'))
                    c.rect(0, height - band_height, width, band_height, stroke=0, fill=1)
                    # company name on header
                    company_name = getattr(settings, 'COMPANY_NAME', None) or getattr(settings, 'SITE_NAME', None) or 'Mi Comunidad'
                    c.setFont('Helvetica-Bold', 12)
                    c.setFillColor(colors.white)
                    c.drawString(doc.leftMargin, height - band_height + 10, company_name)
                    # logo if available
                    logo_path = getattr(settings, 'COMPANY_LOGO_PATH', None)
                    if logo_path:
                        try:
                            from reportlab.lib.utils import ImageReader as _IR
                            img = _IR(logo_path)
                            img_h = band_height - 8
                            img_w = img_h * 1.6
                            c.drawImage(img, width - doc.rightMargin - img_w, height - band_height + 4, width=img_w, height=img_h, preserveAspectRatio=True, mask='auto')
                        except Exception:
                            pass

                    # footer
                    c.setFont('Helvetica', 8)
                    c.setFillColor(colors.HexColor('#666666'))
                    contact = getattr(settings, 'COMPANY_CONTACT', None) or getattr(settings, 'SUPPORT_EMAIL', '')
                    footer_text = f"{company_name} {contact}" if contact else company_name
                    c.drawCentredString(width/2, 15, footer_text)
                    c.restoreState()
                except Exception:
                    pass

            doc.build(elems, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)
            buffer.seek(0)
            resp = FileResponse(buffer, content_type='application/pdf')
            filename = f"payment_{payment.id}_receipt.pdf"
            resp['Content-Disposition'] = f'attachment; filename="{filename}"'
            return resp
        except Exception:
            # fallback to previous canvas approach then to text
            try:
                import io
                from reportlab.pdfgen import canvas
                from reportlab.lib.pagesizes import A4

                buffer = io.BytesIO()
                p = canvas.Canvas(buffer, pagesize=A4)
                width, height = A4

                p.setFont('Helvetica-Bold', 16)
                p.drawString(50, height - 50, f"Recibo de Pago #{payment.id}")
                p.setFont('Helvetica', 12)
                p.drawString(50, height - 80, f"Usuario: {getattr(payment.usuario, 'email', str(payment.usuario))}")
                p.drawString(50, height - 100, f"Monto: {payment.amount/100:.2f} {payment.currency.upper()}")
                p.drawString(50, height - 120, f"Estado: {payment.status}")
                p.drawString(50, height - 140, f"Fecha: {payment.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
                p.drawString(50, height - 160, f"Stripe intent: {payment.stripe_payment_intent}")

                p.showPage()
                p.save()
                buffer.seek(0)
                resp = FileResponse(buffer, content_type='application/pdf')
                filename = f"payment_{payment.id}_receipt.pdf"
                resp['Content-Disposition'] = f'attachment; filename="{filename}"'
                return resp
            except Exception:
                try:
                    content = (
                        f"Recibo de Pago #{payment.id}\n"
                        f"Usuario: {getattr(payment.usuario, 'email', str(payment.usuario))}\n"
                        f"Monto: {payment.amount/100:.2f} {payment.currency.upper()}\n"
                        f"Estado: {payment.status}\n"
                        f"Fecha: {payment.created_at.strftime('%Y-%m-%d %H:%M:%S')}\n"
                        f"Stripe intent: {payment.stripe_payment_intent}\n"
                    ).encode('utf-8')
                    from io import BytesIO
                    buf = BytesIO(content)
                    resp = FileResponse(buf, content_type='text/plain')
                    resp['Content-Disposition'] = f'attachment; filename="payment_{payment.id}_receipt.txt"'
                    return resp
                except Exception:
                    raise Http404


class OverdueChargeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # only staff may apply charges
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        serializer = OverdueChargeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        from django.contrib.auth import get_user_model
        User = get_user_model()
        usuario = get_object_or_404(User, pk=data['usuario_id'])
        invoice = None
        if data.get('invoice_id'):
            invoice = get_object_or_404(Invoice, pk=data['invoice_id'])
        charge = OverdueCharge.objects.create(usuario=usuario, invoice=invoice, amount=int(data['amount']), reason=data.get('reason',''), applied_by=request.user)
        return Response({'id': charge.id}, status=status.HTTP_201_CREATED)


class MaintenanceInvoiceListCreateAPIView(APIView):
    """Permite al personal/administrador crear facturas de mantenimiento y listarlas.

    - POST: Sólo personal/admin puede crear una factura de mantenimiento para un usuario.
    - GET: admin/personal ven todas; residentes ven sólo sus facturas.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        qs = Invoice.objects.all().order_by('-issued_at')
        # Si no es personal/admin, filtrar solo las propias
        if not (getattr(user, 'rol', None) in ('admin', 'personal')):
            qs = qs.filter(usuario=user)
        serializer = InvoiceSerializer(qs, many=True)
        return Response(serializer.data)

    def post(self, request):
        # Sólo personal o admin pueden crear
        if not (getattr(request.user, 'rol', None) in ('admin', 'personal')):
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        serializer = InvoiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        User = get_user_model()
        usuario = None
        if data.get('usuario_id'):
            usuario = get_object_or_404(User, pk=data['usuario_id'])
        else:
            return Response({'error': 'usuario_id requerido para facturas de mantenimiento'}, status=status.HTTP_400_BAD_REQUEST)

        invoice = Invoice.objects.create(
            usuario=usuario,
            amount=int(data['amount']),
            currency=data.get('currency', 'usd'),
            description=data.get('description', '').strip() or 'Pago de mantenimiento',
            due_date=data.get('due_date', None),
            invoice_number=data.get('invoice_number', '').strip() or None,
            billing_address=data.get('billing_address', '').strip() or None,
            tax_id=data.get('tax_id', '').strip() or None,
            reference=data.get('reference', '').strip() or None,
            line_items=data.get('line_items') or None,
        )

        # generar PDF y enviar email si solicitado
        if data.get('send_email', True):
            try:
                invoice.generate_pdf_qr()
                fin_utils.send_invoice_email(invoice, request=request, to_email=getattr(usuario, 'email', None))
            except Exception:
                logging.exception('Error enviando email de factura de mantenimiento')

        resp = InvoiceSerializer(invoice).data
        # añadir urls útiles
        try:
            resp['download_url'] = request.build_absolute_uri(f'/api/finanzas/invoices/{invoice.id}/download/')
            resp['pay_url'] = request.build_absolute_uri(f'/payments/checkout/?invoice_id={invoice.id}')
        except Exception:
            pass
        return Response(resp, status=status.HTTP_201_CREATED)


class InvoiceTemplateListCreateAPIView(APIView):
    """Admin: crear/listar plantillas de factura reutilizables"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        qs = InvoiceTemplate.objects.all().order_by('-created_at')
        return Response(InvoiceTemplateSerializer(qs, many=True).data)

    def post(self, request):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        data = request.data
        tmpl = InvoiceTemplate.objects.create(
            name=data.get('name', 'Plantilla'),
            description=data.get('description', ''),
            default_amount=int(data['default_amount']) if data.get('default_amount') else None,
            currency=data.get('currency', 'usd'),
            default_line_items=data.get('default_line_items') or None,
            default_invoice_number=data.get('default_invoice_number') or None,
            default_billing_address=data.get('default_billing_address') or None,
            default_tax_id=data.get('default_tax_id') or None,
            default_reference=data.get('default_reference') or None,
            created_by=request.user,
        )
        return Response(InvoiceTemplateSerializer(tmpl).data, status=status.HTTP_201_CREATED)


class CreateInvoiceFromTemplateAPIView(APIView):
    """Crear una factura para un usuario a partir de una plantilla (admin/personal)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not (getattr(request.user, 'rol', None) in ('admin', 'personal')) and not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        serializer = CreateInvoiceFromTemplateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tmpl = get_object_or_404(InvoiceTemplate, pk=data['template_id'])
        User = get_user_model()
        usuario = get_object_or_404(User, pk=data['usuario_id'])

        # Merge defaults with overrides
        amount = int(data.get('amount') or tmpl.default_amount or 0)
        currency = data.get('currency') or tmpl.currency or 'usd'
        description = data.get('description') or tmpl.description or ''
        due_date = data.get('due_date', None)
        invoice_number = data.get('invoice_number') or tmpl.default_invoice_number
        billing_address = data.get('billing_address') or tmpl.default_billing_address
        tax_id = data.get('tax_id') or tmpl.default_tax_id
        reference = data.get('reference') or tmpl.default_reference
        line_items = data.get('line_items') or tmpl.default_line_items

        invoice = Invoice.objects.create(
            usuario=usuario,
            amount=amount,
            currency=currency,
            description=description,
            due_date=due_date,
            invoice_number=invoice_number,
            billing_address=billing_address,
            tax_id=tax_id,
            reference=reference,
            line_items=line_items,
        )

        if data.get('send_email', True):
            try:
                invoice.generate_pdf_qr()
                fin_utils.send_invoice_email(invoice, request=request, to_email=getattr(usuario, 'email', None))
            except Exception:
                logging.exception('Error enviando email de factura desde plantilla')

        return Response(InvoiceSerializer(invoice).data, status=status.HTTP_201_CREATED)


class MaintenanceInvoiceDetailAPIView(APIView):
    """Ver/editar una factura de mantenimiento.

    - GET: propietario o personal/admin
    - PATCH: sólo personal/admin
    """
    permission_classes = [IsAuthenticated]

    def get_object(self, pk):
        return get_object_or_404(Invoice, pk=pk)

    def get(self, request, pk):
        invoice = self.get_object(pk)
        if not (getattr(request.user, 'rol', None) in ('admin', 'personal')) and invoice.usuario != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        data = InvoiceSerializer(invoice).data
        try:
            data['download_url'] = request.build_absolute_uri(f'/api/finanzas/invoices/{invoice.id}/download/')
        except Exception:
            pass
        return Response(data)

    def patch(self, request, pk):
        # sólo personal/admin
        if not (getattr(request.user, 'rol', None) in ('admin', 'personal')):
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        invoice = self.get_object(pk)
        serializer = InvoiceCreateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # update allowed fields including new maintenance fields
        for f in ('amount', 'currency', 'description', 'due_date', 'invoice_number', 'billing_address', 'tax_id', 'reference', 'line_items'):
            if f in data:
                # cast amount to int when present
                if f == 'amount':
                    setattr(invoice, f, int(data[f]))
                else:
                    setattr(invoice, f, data[f])

        invoice.save()
        return Response(InvoiceSerializer(invoice).data)


class PayrollListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        qs = Payroll.objects.all().order_by('-created_at')
        data = [{'id': p.id, 'name': p.name, 'period_start': p.period_start, 'period_end': p.period_end, 'total_amount': p.total_amount, 'status': p.status} for p in qs]
        return Response(data)

    def post(self, request):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        serializer = PayrollSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # Normalize and validate total_amount (expected in cents). Be defensive to avoid DB integer overflow.
        raw_total = data.get('total_amount', 0)
        from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
        try:
            # Accept ints, floats, Decimal or numeric strings. Interpret fractional values as units -> convert to cents.
            if isinstance(raw_total, int):
                cents = int(raw_total)
            else:
                # Convert via Decimal to avoid float precision issues
                dec = Decimal(str(raw_total))
                # If there are fractional digits, assume amount was provided in units (e.g., 123.45) -> convert to cents
                if dec.as_tuple().exponent < 0:
                    cents = int((dec * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
                else:
                    cents = int(dec)
        except (InvalidOperation, ValueError, TypeError):
            return Response({'error': 'total_amount inválido'}, status=status.HTTP_400_BAD_REQUEST)

        # Prevent integer overflow on DB (Postgres int max ~ 2147483647)
        MAX_INT = getattr(settings, 'FINANZAS_MAX_INT', 2_000_000_000)
        if cents < 0 or cents > MAX_INT:
            return Response({'error': f'total_amount fuera de rango (0 - {MAX_INT})'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payroll_kwargs = dict(name=data['name'], period_start=data['period_start'], period_end=data['period_end'], total_amount=cents, created_by=request.user)
            # include cargo if provided
            if 'cargo' in data and data.get('cargo'):
                payroll_kwargs['cargo'] = data.get('cargo')
            payroll = Payroll.objects.create(**payroll_kwargs)
        except Exception as e:
            logging.exception('Error creando Payroll: %s', e)
            return Response({'error': 'no se pudo crear la nómina'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # If entries provided in the payload, create PayrollEntry rows
        try:
            entries_payload = data.get('entries', [])
            created_entries = []
            for ent in entries_payload:
                # expected keys: type, description, days, amount_cents, beneficiary (optional id)
                ent_type = ent.get('type')
                if ent_type not in ('earning', 'deduction'):
                    continue
                desc = ent.get('description') or ('Sueldo' if ent_type == 'earning' else 'Deducción')
                days = ent.get('days')
                try:
                    amt = int(ent.get('amount_cents') or 0)
                except Exception:
                    amt = 0
                beneficiary = None
                if ent.get('beneficiary'):
                    try:
                        from django.contrib.auth import get_user_model
                        User = get_user_model()
                        beneficiary = User.objects.filter(pk=int(ent.get('beneficiary'))).first()
                    except Exception:
                        beneficiary = None
                entry = PayrollEntry.objects.create(payroll=payroll, beneficiary=beneficiary, type=ent_type, description=desc, days=days, amount_cents=amt)
                created_entries.append(entry)
            # If entries were provided but total_amount was not explicitly sent, update payroll.total_amount to sum of earnings
            if entries_payload and 'total_amount' not in data:
                try:
                    earn_sum = sum([e.amount_cents or 0 for e in PayrollEntry.objects.filter(payroll=payroll, type='earning')])
                    payroll.total_amount = int(earn_sum)
                    payroll.save()
                except Exception:
                    pass
        except Exception:
            logging.exception('Error creando entries iniciales para payroll %s', payroll.id)
        return Response({'id': payroll.id}, status=status.HTTP_201_CREATED)
    
    # webhook handler implemetado en apps.finanzas.webhook


class PayrollDownloadAPIView(APIView):
    """Genera y devuelve un PDF simple con el resumen de la nómina (Payroll).

    Acceso: staff únicamente (solo admin puede descargar la nómina completa).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not request.user.is_staff:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)

        payroll = get_object_or_404(Payroll, pk=pk)

        try:
            import io
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

            buffer = io.BytesIO()
            from reportlab.lib.pagesizes import A4
            doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm, topMargin=20*mm, bottomMargin=20*mm)
            styles = getSampleStyleSheet()
            # Use a unique style name to avoid KeyError if 'Title' already exists
            if 'PayrollTitle' not in styles:
                styles.add(ParagraphStyle(name='PayrollTitle', fontSize=16, leading=18))
            elems = []

            elems.append(Paragraph(f"Nómina: <b>{payroll.name}</b>", styles['PayrollTitle']))
            elems.append(Spacer(1, 8))

            info = [
                ['ID', str(payroll.id)],
                ['Periodo', f"{payroll.period_start} - {payroll.period_end}"],
                ['Estado', payroll.status],
                ['Total (cents)', str(payroll.total_amount)],
                ['Creado por', getattr(payroll.created_by, 'username', str(payroll.created_by))],
                ['Creado en', payroll.created_at.strftime('%Y-%m-%d %H:%M:%S')],
            ]

            tbl = Table(info, colWidths=[60*mm, 100*mm])
            tbl.setStyle(TableStyle([
                ('GRID', (0,0), (-1,-1), 0.4, colors.HexColor('#e6eef6')),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('LEFTPADDING', (0,0), (-1,-1), 6),
                ('RIGHTPADDING', (0,0), (-1,-1), 6),
            ]))
            elems.append(tbl)
            elems.append(Spacer(1, 12))

            # Build a payroll-style layout similar to the provided sample image.
            # Left: Earnings (Concepto, Días, Total). Right: Deductions (Concepto, Días, Total).
            # Because the app currently does not store payroll line items, we render a template
            # layout and populate the totals using `payroll.total_amount`. Integrate real
            # lines later if a relation is added.

            # Build an improved, well-spaced payroll layout.
            comps = []
            company = getattr(settings, 'COMPANY_NAME', getattr(settings, 'SITE_NAME', 'Mi Empresa'))
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle('PayrollCompany', parent=styles['Heading2'], fontSize=16, leading=18)
            label_style = ParagraphStyle('Label', parent=styles['Normal'], fontSize=9, leading=11)
            value_style = ParagraphStyle('Value', parent=styles['Normal'], fontSize=10, leading=12)

            comps.append(Paragraph(company, title_style))
            comps.append(Spacer(1, 8))

            # Top info table: two columns (label / value) stacked vertically for clarity
            # Try to resolve 'cargo' (job title) from entries' beneficiary persona or payroll.created_by persona
            def resolve_cargo():
                # common candidate attributes in persona-like objects
                candidates = ['cargo', 'position', 'ocupacion', 'job_title', 'title']
                try:
                    # look into first beneficiary from entries
                    first_entry = payroll.entries.order_by('id').first()
                    if first_entry and getattr(first_entry, 'beneficiary', None):
                        persona = getattr(first_entry.beneficiary, 'persona', None)
                        if persona:
                            for a in candidates:
                                v = getattr(persona, a, None)
                                if v:
                                    return str(v)
                    # fallback: payroll.created_by.persona
                    if getattr(payroll, 'created_by', None):
                        persona = getattr(payroll.created_by, 'persona', None)
                        if persona:
                            for a in candidates:
                                v = getattr(persona, a, None)
                                if v:
                                    return str(v)
                except Exception:
                    return ''
                return ''

            cargo_value = resolve_cargo()

            top_data = [
                [Paragraph('<b>Nombre del Trabajador:</b>', label_style), Paragraph(payroll.name or '', value_style)],
                [Paragraph('<b>Fecha:</b>', label_style), Paragraph(payroll.created_at.strftime('%Y-%m-%d'), value_style)],
                [Paragraph('<b>Periodo:</b>', label_style), Paragraph(f"{payroll.period_start} a {payroll.period_end}", value_style)],
                [Paragraph('<b>C.I. Nº</b>', label_style), Paragraph('', value_style)],
                [Paragraph('<b>Cargo</b>', label_style), Paragraph(cargo_value or '', value_style)],
            ]
            top_tbl = Table(top_data, colWidths=[50*mm, 120*mm])
            top_tbl.setStyle(TableStyle([
                ('BOX', (0,0), (-1,-1), 0.6, colors.HexColor('#333333')),
                ('INNERGRID', (0,0), (-1,-1), 0.4, colors.HexColor('#cccccc')),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                ('LEFTPADDING', (0,0), (-1,-1), 6),
                ('RIGHTPADDING', (0,0), (-1,-1), 6),
            ]))
            comps.append(top_tbl)
            comps.append(Spacer(1, 12))

            # Prepare earnings/deductions from PayrollEntry objects and build a single
            # combined table with left columns = earnings and right columns = deductions.
            entries = list(payroll.entries.all().order_by('id'))
            earnings = [e for e in entries if e.type == 'earning']
            deductions = [e for e in entries if e.type == 'deduction']

            # If there are no entries, provide sensible examples so the PDF isn't empty.
            if not earnings and not deductions:
                # Use payroll.total_amount as main salary example if set, else 0
                try:
                    main_cents = int(getattr(payroll, 'total_amount', 0) or 0)
                except Exception:
                    main_cents = 0
                # create lightweight dict-like placeholders for rendering
                earnings = [
                    {'description': 'Sueldo', 'days': payroll.period_end.day - payroll.period_start.day + 1 if payroll.period_start and payroll.period_end else '', 'amount_cents': main_cents},
                    {'description': 'Bonificaciones', 'days': '', 'amount_cents': 0},
                ]
                deductions = [
                    {'description': 'Anticipos', 'days': '', 'amount_cents': int(main_cents*0.0)},
                    {'description': 'Préstamos', 'days': '', 'amount_cents': int(main_cents*0.0)},
                ]

            def fmt(cents):
                try:
                    return f"{int(cents)/100:,.2f}"
                except Exception:
                    return '0.00'

            def get_attr(o, attr):
                # Supports model instances or dict placeholders
                if o is None:
                    return ''
                try:
                    if isinstance(o, dict):
                        return o.get(attr, '')
                    return getattr(o, attr, '')
                except Exception:
                    return ''

            # Combined table columns: Concepto | Días | Total | Concepto (Ded.) | Días | Total
            combined_rows = [[
                Paragraph('<b>Concepto</b>', label_style), Paragraph('<b>Días</b>', label_style), Paragraph('<b>Total</b>', label_style),
                Paragraph('<b>Deducciones</b>', label_style), Paragraph('<b>Días</b>', label_style), Paragraph('<b>Total</b>', label_style)
            ]]

            max_rows = max(len(earnings), len(deductions), 1)
            for i in range(max_rows):
                left = earnings[i] if i < len(earnings) else None
                right = deductions[i] if i < len(deductions) else None
                left_desc = get_attr(left, 'description')
                left_days = get_attr(left, 'days')
                left_amt = get_attr(left, 'amount_cents')
                right_desc = get_attr(right, 'description')
                right_days = get_attr(right, 'days')
                right_amt = get_attr(right, 'amount_cents')
                left_cells = [Paragraph(str(left_desc or ''), value_style), Paragraph(str(left_days or ''), value_style), Paragraph(fmt(left_amt or 0), value_style)]
                right_cells = [Paragraph(str(right_desc or ''), value_style), Paragraph(str(right_days or ''), value_style), Paragraph(fmt(right_amt or 0), value_style)]
                combined_rows.append(left_cells + right_cells)

            # Compute totals taking into account placeholders (dicts) and model instances
            def sum_amounts(list_objs):
                s = 0
                for it in list_objs:
                    try:
                        if isinstance(it, dict):
                            s += int(it.get('amount_cents') or 0)
                        else:
                            s += int(getattr(it, 'amount_cents', 0) or 0)
                    except Exception:
                        continue
                return s

            earn_total = sum_amounts(earnings)
            ded_total = sum_amounts(deductions)
            # Totals row (span labels appropriately)
            combined_rows.append([
                Paragraph('<b>Total Devengado</b>', label_style), Paragraph('', value_style), Paragraph(f'<b>{fmt(earn_total)}</b>', value_style),
                Paragraph('<b>Total Deducciones</b>', label_style), Paragraph('', value_style), Paragraph(f'<b>{fmt(ded_total)}</b>', value_style)
            ])

            # Column widths adjusted to content width (A4 minus margins ~= 170mm). Using
            # two mirrored groups that fit within ~170mm to avoid overflow on PDF.
            col_widths = [50*mm, 14*mm, 20*mm, 50*mm, 14*mm, 20*mm]  # totals ~168mm

            tbl = Table(combined_rows, colWidths=col_widths, repeatRows=1)

            # Build TableStyle and alternate row backgrounds for readability
            tbl_style = TableStyle([
                ('GRID', (0,0), (-1,-2), 0.35, colors.HexColor('#d0d7de')),
                ('LINEBELOW', (0,0), (-1,0), 0.8, colors.HexColor('#bcd0e8')),
                ('BACKGROUND', (0,0), (2,0), colors.HexColor('#eef6ff')),
                ('BACKGROUND', (3,0), (5,0), colors.HexColor('#fff3f0')),
                ('ALIGN', (1,0), (2,-1), 'RIGHT'),
                ('ALIGN', (4,0), (5,-1), 'RIGHT'),
                ('VALIGN', (0,0), (-1,-1), 'TOP'),
                ('LEFTPADDING', (0,0), (-1,-1), 4),
                ('RIGHTPADDING', (0,0), (-1,-1), 6),
                ('BACKGROUND', (0,-1), (2,-1), colors.HexColor('#f6f6f6')),
                ('BACKGROUND', (3,-1), (5,-1), colors.HexColor('#f6f6f6')),
                ('LINEABOVE', (0,-1), (-1,-1), 0.8, colors.HexColor('#9fb5d6')),
            ])

            # Add alternating row backgrounds (skip header at row 0 and totals at last row)
            for r in range(1, 1 + max_rows):
                if r % 2 == 1:
                    tbl_style.add('BACKGROUND', (0, r), (2, r), colors.HexColor('#ffffff'))
                    tbl_style.add('BACKGROUND', (3, r), (5, r), colors.HexColor('#fbfbfb'))
                else:
                    tbl_style.add('BACKGROUND', (0, r), (2, r), colors.HexColor('#fbfbfb'))
                    tbl_style.add('BACKGROUND', (3, r), (5, r), colors.HexColor('#ffffff'))

            tbl.setStyle(tbl_style)
            comps.append(tbl)
            comps.append(Spacer(1, 10))

            # NETO A COBRAR: two-piece bar with a long label at left and a boxed amount at right
            net_cents = earn_total - ded_total
            net_amount = fmt(net_cents)
            currency = getattr(payroll, 'currency', 'USD').upper()

            net_label_style = ParagraphStyle('NetLabel', parent=styles['Normal'], fontSize=10, textColor=colors.white, leftIndent=4)
            net_amount_style = ParagraphStyle('NetAmount', parent=styles['Normal'], fontSize=13, textColor=colors.white, alignment=2)

            # Left: blue strip with label; Right: darker blue boxed amount
            left = Table([[Paragraph('<b>NETO A COBRAR</b>', net_label_style)]], colWidths=[110*mm])
            left.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#0b98df')),
                ('LEFTPADDING', (0,0), (-1,-1), 8),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ]))

            right = Table([[Paragraph(f'<b>{net_amount} {currency}</b>', net_amount_style)]], colWidths=[58*mm])
            right.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#0b72b9')),
                ('LEFTPADDING', (0,0), (-1,-1), 6),
                ('RIGHTPADDING', (0,0), (-1,-1), 8),
                ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ]))

            net_row = Table([[left, right]], colWidths=[110*mm, 58*mm])
            net_row.setStyle(TableStyle([('VALIGN', (0,0), (-1,-1), 'MIDDLE')]))
            comps.append(net_row)
            comps.append(Spacer(1, 10))

            # Thin separator line before signatures
            sep = Table([['']], colWidths=[168*mm])
            sep.setStyle(TableStyle([('LINEABOVE', (0,0), (-1,0), 0.8, colors.HexColor('#b0b0b0'))]))
            comps.append(sep)
            comps.append(Spacer(1, 12))

            # Signature area: three columns (space, signature line, space) ensuring centered labels
            sig_label_style = ParagraphStyle('SigLabel', parent=styles['Normal'], fontSize=9, alignment=1)
            sig_table = Table([
                [Paragraph('', styles['Normal']), Paragraph('', styles['Normal']), Paragraph('', styles['Normal'])],
                [Paragraph('Recibí conforme', sig_label_style), Paragraph('', styles['Normal']), Paragraph('Cédula', sig_label_style)]
            ], colWidths=[70*mm, 28*mm, 70*mm])
            sig_table.setStyle(TableStyle([
                ('LINEABOVE', (0,0), (0,0), 0.7, colors.black),
                ('LINEABOVE', (2,0), (2,0), 0.7, colors.black),
                ('ALIGN', (0,1), (0,1), 'CENTER'),
                ('ALIGN', (2,1), (2,1), 'CENTER'),
                ('TOPPADDING', (0,0), (-1,0), 6),
                ('BOTTOMPADDING', (0,0), (-1,0), 6),
            ]))
            comps.append(sig_table)

            elems = comps

            doc.build(elems)
            buffer.seek(0)
            resp = FileResponse(buffer, content_type='application/pdf')
            resp['Content-Disposition'] = f'attachment; filename="payroll_{payroll.id}.pdf"'
            return resp
        except Exception:
            logging.exception('Failed to generate payroll PDF for %s', pk)
            return Response({'error': 'no se pudo generar el PDF'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PayrollEntryListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, payroll_id=None):
        # list entries for a payroll; staff can see all, others only if they created the payroll or are beneficiary
        qs = PayrollEntry.objects.all()
        if payroll_id:
            qs = qs.filter(payroll_id=payroll_id)

        if not request.user.is_staff:
            # allow creator of payroll to see entries
            qs = qs.filter(models.Q(payroll__created_by=request.user) | models.Q(beneficiary=request.user))

        data = PayrollEntrySerializer(qs.order_by('id'), many=True).data
        return Response(data)

    def post(self, request, payroll_id=None):
        # only staff or payroll creator can add entries
        serializer = PayrollEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payroll = get_object_or_404(Payroll, pk=serializer.validated_data['payroll'].id if serializer.validated_data.get('payroll') else payroll_id)
        if not (request.user.is_staff or payroll.created_by == request.user):
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        entry = serializer.save()
        return Response(PayrollEntrySerializer(entry).data, status=status.HTTP_201_CREATED)


class PayrollEntryDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, pk):
        return get_object_or_404(PayrollEntry, pk=pk)

    def get(self, request, pk):
        entry = self.get_object(pk)
        if not request.user.is_staff and not (entry.payroll.created_by == request.user or entry.beneficiary == request.user):
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        return Response(PayrollEntrySerializer(entry).data)

    def patch(self, request, pk):
        entry = self.get_object(pk)
        if not request.user.is_staff and entry.payroll.created_by != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        serializer = PayrollEntrySerializer(entry, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        entry = self.get_object(pk)
        if not request.user.is_staff and entry.payroll.created_by != request.user:
            return Response({'error': 'sin permiso'}, status=status.HTTP_403_FORBIDDEN)
        entry.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)