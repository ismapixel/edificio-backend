from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    AnuncioViewSet, MensajeCorreoViewSet, QuejaSugerenciaViewSet,
    EncuestaViewSet, ChatComunitarioViewSet
)

router = DefaultRouter()
router.register(r'anuncios', AnuncioViewSet, basename='anuncio')
router.register(r'mensajes', MensajeCorreoViewSet, basename='mensajecorreo')
router.register(r'quejas-sugerencias', QuejaSugerenciaViewSet, basename='quejasugerencia')
router.register(r'encuestas', EncuestaViewSet, basename='encuesta')
router.register(r'chat', ChatComunitarioViewSet, basename='chatcomunitario')

urlpatterns = [
    path('', include(router.urls)),
]