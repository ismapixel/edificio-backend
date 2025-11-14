# apps/tickets_mantenimiento/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

app_name = 'tickets_api'

router = DefaultRouter()
router.register(r'tickets', views.TicketViewSet, basename='ticket')
router.register(r'categorias', views.CategoriaMantenimientoViewSet, basename='categoria')
router.register(r'comentarios', views.ComentarioTicketViewSet, basename='comentario')
router.register(r'imagenes', views.ImagenTicketViewSet, basename='imagen')

urlpatterns = [
    path('', include(router.urls)),
]