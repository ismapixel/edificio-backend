"""
URL configuration for edificiobackend project.
"""

from django.contrib import admin
from django.urls import include, path, re_path
import logging
from django.conf import settings
from django.conf.urls.static import static

from apps.finanzas.webhook import stripe_webhook

urlpatterns = []

# Register django-plotly-dash urls only when the package is available.
try:
    import importlib
    importlib.import_module('django_plotly_dash.urls')
except Exception:
    logging.getLogger(__name__).debug('django_plotly_dash not available; skipping Dash URL registration')
else:
    urlpatterns.append(path('django_plotly_dash/', include(("django_plotly_dash.urls", "the_django_plotly_dash"), namespace='the_django_plotly_dash')))

# Core application routes
urlpatterns += [
    path('admin/', admin.site.urls),
    path("api/usuarios/", include("apps.usuarios.urls")),
    path("api/finanzas/", include("apps.finanzas.urls")),
    path("api/reservas/", include("apps.reservas.urls")),
    # Compatibilidad con clientes que esperan /api/areas/ (sin el prefijo reservas)
    #path("api/areas/", include("apps.reservas.public_urls")),
    path('api/tickets/', include('apps.tickets_mantenimiento.urls')),
    path('api/comunicacion/', include('apps.comunicacion.urls')),
    path('webhook/stripe/', stripe_webhook, name='stripe-webhook'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Optional API docs (drf_yasg)
try:
    from drf_yasg.views import get_schema_view
    from drf_yasg import openapi
    from rest_framework import permissions
    schema_view = get_schema_view(
        openapi.Info(
            title="API de Pagos",
            default_version='v1',
            description="API para procesar pagos con Stripe",
        ),
        public=True,
        permission_classes=(permissions.AllowAny,)
    )
    urlpatterns += [
        re_path(r'^docs(?P<format>\.json|\.yaml)$', schema_view.without_ui(cache_timeout=0), name='schema-json'),
        path('docs/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    ]
except Exception:
    pass