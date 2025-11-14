from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny


class StripePublishableKeyAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        # Devuelve la publishable key (pk_test... o pk_live...) para que el frontend la use.
        pk = getattr(settings, 'STRIPE_PUBLISHABLE_KEY', None) or getattr(settings, 'STRIPE_PUBLISHABLE', None)
        if not pk:
            return Response({'error': 'stripe publishable key no configurada'}, status=404)
        return Response({'publishable_key': pk})
