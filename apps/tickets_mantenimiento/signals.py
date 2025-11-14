# apps/tickets_mantenimiento/signals.py
from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone
from .models import Ticket, ComentarioTicket, HistorialTicket

@receiver(post_save, sender=Ticket)
def crear_historial_ticket(sender, instance, created, **kwargs):
    if created:
        HistorialTicket.objects.create(
            ticket=instance,
            usuario=instance.usuario,
            accion=f"Ticket creado - Estado: {instance.get_estado_display()}",
            detalles={
                'estado': instance.estado,
                'prioridad': instance.prioridad,
                'categoria': instance.categoria.nombre if instance.categoria else None
            }
        )
    else:
        # Detectar cambios específicos
        if instance.tracker.has_changed('estado'):
            estado_anterior = instance.tracker.previous('estado')
            estado_nuevo = instance.estado
            HistorialTicket.objects.create(
                ticket=instance,
                usuario=instance.usuario,
                accion=f"Estado cambiado: {estado_anterior} → {estado_nuevo}",
                detalles={
                    'estado_anterior': estado_anterior,
                    'estado_nuevo': estado_nuevo
                }
            )
        
        if instance.tracker.has_changed('tecnico_asignado'):
            tecnico_anterior = instance.tracker.previous('tecnico_asignado')
            tecnico_nuevo = instance.tecnico_asignado
            accion = "Técnico asignado" if tecnico_nuevo else "Técnico removido"
            HistorialTicket.objects.create(
                ticket=instance,
                usuario=instance.usuario,
                accion=accion,
                detalles={
                    'tecnico_anterior_id': tecnico_anterior,
                    'tecnico_nuevo_id': tecnico_nuevo.id if tecnico_nuevo else None
                }
            )

@receiver(post_save, sender=ComentarioTicket)
def crear_historial_comentario(sender, instance, created, **kwargs):
    if created:
        tipo = "interno" if instance.es_interno else "público"
        HistorialTicket.objects.create(
            ticket=instance.ticket,
            usuario=instance.usuario,
            accion=f"Comentario {tipo} agregado",
            detalles={
                'comentario_id': instance.id_comentario,
                'es_interno': instance.es_interno
            }
        )

@receiver(pre_save, sender=Ticket)
def track_changes(sender, instance, **kwargs):
    """Prepara el objeto para tracking de cambios"""
    if not hasattr(instance, 'tracker'):
        from model_utils import FieldTracker
        instance.tracker = FieldTracker()
    
    # Actualizar fecha de cierre si el estado cambia a cerrado
    if instance.estado == 'cerrado' and not instance.fecha_cierre:
        instance.fecha_cierre = timezone.now()
    
    # Limpiar fecha de cierre si se reabre el ticket
    if instance.estado != 'cerrado' and instance.fecha_cierre:
        instance.fecha_cierre = None

@receiver(post_save, sender=Ticket)
def notificar_cambio_estado(sender, instance, created, **kwargs):
    """Aquí podrías agregar notificaciones por email o websocket"""
    if not created and instance.tracker.has_changed('estado'):
        # En un sistema real, aquí enviarías notificaciones
        # Por ejemplo: enviar_email_cambio_estado(instance)
        pass

@receiver(post_save, sender=Ticket)
def notificar_asignacion(sender, instance, created, **kwargs):
    """Notificar cuando se asigna un técnico"""
    if not created and instance.tracker.has_changed('tecnico_asignado') and instance.tecnico_asignado:
        # En un sistema real, notificar al técnico
        # Por ejemplo: enviar_email_asignacion(instance)
        pass