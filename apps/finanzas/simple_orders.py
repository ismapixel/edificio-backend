import json
import stripe
from django.conf import settings
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from .models import Order


@csrf_exempt
def simple_create_checkout_session(request):
    """
    POST /api/finanzas/simple/create-checkout-session/
    Body JSON: { "order_id": <id> }
    Returns: { "id": "<session.id>" }
    """
    try:
        data = json.loads(request.body.decode())
    except Exception:
        return JsonResponse({'error': 'payload inválido'}, status=400)
    order_id = data.get('order_id')
    if not order_id:
        return JsonResponse({'error': 'order_id requerido'}, status=400)
    try:
        order = Order.objects.get(id=order_id)
    except Order.DoesNotExist:
        return JsonResponse({'error': 'order no encontrado'}, status=404)

    stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', None)
    try:
        session = stripe.checkout.Session.create(
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': order.currency,
                    'product_data': {'name': order.product_name},
                    'unit_amount': order.amount,
                },
                'quantity': 1,
            }],
            mode='payment',
            success_url=data.get('success_url', 'http://localhost:4200/success?session_id={CHECKOUT_SESSION_ID}'),
            cancel_url=data.get('cancel_url', 'http://localhost:4200/cancel'),
        )
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

    order.stripe_session_id = session.id
    order.save(update_fields=['stripe_session_id'])
    # Return both id and hosted url to allow redirecting the user in tests
    return JsonResponse({'id': session.id, 'url': getattr(session, 'url', None)})


@csrf_exempt
def simple_create_payment_link(request):
    """
    POST /api/finanzas/simple/create-payment-link/
    Body JSON: { "product_name": "...", "unit_amount": 1500, "currency": "usd" }
    Returns: { "url": "https://buy.stripe.com/..." }
    """
    try:
        data = json.loads(request.body.decode())
    except Exception:
        return JsonResponse({'error': 'payload inválido'}, status=400)
    product_name = data.get('product_name')
    unit_amount = data.get('unit_amount')
    currency = data.get('currency', 'usd')
    if not product_name or not unit_amount:
        return JsonResponse({'error': 'product_name y unit_amount requeridos'}, status=400)

    stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', None)
    try:
        product = stripe.Product.create(name=product_name)
        price = stripe.Price.create(unit_amount=unit_amount, currency=currency, product=product.id)
        link = stripe.PaymentLink.create(line_items=[{"price": price.id, "quantity": 1}])
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

    return JsonResponse({'url': getattr(link, 'url', None)})
