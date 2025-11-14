# apps/finanzas/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    FinanzasViewSet,
    CreateCustomerAPIView,
    CreatePaymentIntentAPIView,
    ReconcilePaymentAPIView,
    PaymentListAPIView,
    PaymentDetailAPIView,
    ManualPaymentAPIView,
    GatewaysListAPIView,
    InvoicesListCreateAPIView,
    InvoiceDetailAPIView,
    InvoiceDownloadAPIView,
    InvoiceDebugFileAPIView,
    InvoiceCreatePaymentIntentAPIView,
    InvoiceCreatePaymentIntentByBodyAPIView,
    PaymentReceiptDownloadAPIView,
    PaymentStatusAPIView,
    OverdueChargeAPIView,
    PayrollListCreateAPIView,
    PayrollDownloadAPIView,
    PayrollEntryListCreateAPIView,
    PayrollEntryDetailAPIView,
    PayrollUIView,
    InvoiceTemplateListCreateAPIView,
    CreateInvoiceFromTemplateAPIView,
    MaintenanceInvoiceListCreateAPIView,
    MaintenanceInvoiceDetailAPIView,
    CheckoutSessionAPIView,
    CheckoutPreviewAPIView,
    PendingAmountAPIView,
    SubscriptionCreateAPIView,
    ConfirmMockPaymentAPIView,
    ProductPriceAdminAPIView,
    ProductListAPIView,
    PriceListAPIView,
    RefundAPIView,
)
from .webhook import stripe_webhook
from .keys import StripePublishableKeyAPIView
from .simple_orders import simple_create_checkout_session, simple_create_payment_link

router = DefaultRouter()
# Register the ViewSet at the root of this app's include to avoid duplicating
# the "finanzas" prefix when the app is included at /api/finanzas/ in the
# project-level urls.py. This makes action URLs like
# /api/finanzas/crear_cuenta_financiera/ available (no double "finanzas/").
router.register(r'', FinanzasViewSet, basename='finanzas')

urlpatterns = [
    path('', include(router.urls)),
    path('create-customer/', CreateCustomerAPIView.as_view(), name='finanzas-create-customer'),
    path('create-payment-intent/', CreatePaymentIntentAPIView.as_view(), name='finanzas-create-payment-intent'),
    path('payments/', PaymentListAPIView.as_view(), name='finanzas-payments'),
    path('payments/<int:pk>/', PaymentDetailAPIView.as_view(), name='finanzas-payments-detail'),
    # aliases expected by tests
    path('payments/list/', PaymentListAPIView.as_view(), name='finanzas-payments-list'),
    path('payments/manual/', ManualPaymentAPIView.as_view(), name='finanzas-payments-manual'),
    path('payments/manual/register/', ManualPaymentAPIView.as_view(), name='finanzas-register-manual'),
    path('gateways/', GatewaysListAPIView.as_view(), name='finanzas-gateways'),
    path('gateways/admin/', GatewaysListAPIView.as_view(), name='finanzas-gateway'),
    path('invoices/', InvoicesListCreateAPIView.as_view(), name='finanzas-invoices'),
    path('invoices/<int:pk>/', InvoiceDetailAPIView.as_view(), name='finanzas-invoice-detail'),
    path('invoices/<int:pk>/download/', InvoiceDownloadAPIView.as_view(), name='finanzas-invoice-download'),
    path('invoices/<int:pk>/create-payment-intent/', InvoiceCreatePaymentIntentAPIView.as_view(), name='finanzas-invoice-create-payment-intent'),
    path('invoices/create-payment-intent/', InvoiceCreatePaymentIntentByBodyAPIView.as_view(), name='finanzas-invoice-create-payment-intent-by-body'),
    path('invoices/<int:pk>/debug-file/', InvoiceDebugFileAPIView.as_view(), name='finanzas-invoice-debug-file'),
    path('maintenance/', MaintenanceInvoiceListCreateAPIView.as_view(), name='finanzas-maintenance-list'),
    path('maintenance/<int:pk>/', MaintenanceInvoiceDetailAPIView.as_view(), name='finanzas-maintenance-detail'),
    path('maintenance/templates/', InvoiceTemplateListCreateAPIView.as_view(), name='finanzas-maintenance-templates'),
    path('maintenance/create-from-template/', CreateInvoiceFromTemplateAPIView.as_view(), name='finanzas-create-invoice-from-template'),
    path('payroll-ui/', PayrollUIView.as_view(), name='finanzas-payroll-ui'),
    path('overdue/charge/', OverdueChargeAPIView.as_view(), name='finanzas-overdue-charge'),
    path('payroll/', PayrollListCreateAPIView.as_view(), name='finanzas-payroll'),
    path('payroll/<int:pk>/download/', PayrollDownloadAPIView.as_view(), name='finanzas-payroll-download'),
    path('payroll/<int:payroll_id>/entries/', PayrollEntryListCreateAPIView.as_view(), name='finanzas-payroll-entries'),
    path('payroll/entries/<int:pk>/', PayrollEntryDetailAPIView.as_view(), name='finanzas-payroll-entry-detail'),
    path('create-checkout-session/', CheckoutSessionAPIView.as_view(), name='finanzas-create-checkout-session'),
    path('create-checkout-preview/', CheckoutPreviewAPIView.as_view(), name='finanzas-create-checkout-preview'),
    path('pending-amount/', PendingAmountAPIView.as_view(), name='finanzas-pending-amount'),
    path('payments/<int:pk>/download/', PaymentReceiptDownloadAPIView.as_view(), name='finanzas-payment-download'),
    path('payments/<int:pk>/status/', PaymentStatusAPIView.as_view(), name='finanzas-payment-status'),
    path('payments/<int:pk>/reconcile/', ReconcilePaymentAPIView.as_view(), name='finanzas-payment-reconcile'),
    path('subscriptions/create/', SubscriptionCreateAPIView.as_view(), name='finanzas-subscriptions-create'),
    path('admin/product-price/', ProductPriceAdminAPIView.as_view(), name='finanzas-product-price-admin'),
    path('admin/products/', ProductListAPIView.as_view(), name='finanzas-products-list'),
    path('admin/prices/', PriceListAPIView.as_view(), name='finanzas-prices-list'),
    path('admin/refund/', RefundAPIView.as_view(), name='finanzas-refund'),
    path('webhooks/stripe/', stripe_webhook, name='finanzas-webhook'),
    path('webhooks/stripe/raw/', stripe_webhook, name='stripe-webhook'),
    path('stripe-key/', StripePublishableKeyAPIView.as_view(), name='finanzas-stripe-key'),
    # mock confirm endpoint for local dev when stripe package is not installed
    path('mock-confirm/', ConfirmMockPaymentAPIView.as_view(), name='finanzas-mock-confirm'),
    # simple order helpers (non-conflicting simple endpoints)
    path('simple/create-checkout-session/', simple_create_checkout_session),
    path('simple/create-payment-link/', simple_create_payment_link),
]