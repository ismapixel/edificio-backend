# apps/tickets_mantenimiento/apps.py
from django.apps import AppConfig

class TicketsMantenimientoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.tickets_mantenimiento'
    verbose_name = 'Sistema de Tickets y Mantenimiento'
    
    def ready(self):
        import apps.tickets_mantenimiento.signals  # Asegura que las señales se registren al iniciar la aplicación