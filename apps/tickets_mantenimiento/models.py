# apps/tickets_mantenimiento/models.py
from django.db import models
from django.contrib.auth import get_user_model
from apps.usuarios.models import Usuario
from django.utils import timezone
from model_utils import FieldTracker
import uuid
import os

User = get_user_model()

class CategoriaMantenimiento(models.Model):
    id_categoria = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True)
    activo = models.BooleanField(default=True)
    
    class Meta:
        verbose_name = 'Categoría de Mantenimiento'
        verbose_name_plural = 'Categorías de Mantenimiento'
        ordering = ['nombre']
    
    def __str__(self):
        return self.nombre

def upload_to_tickets(instance, filename):
    """Función para generar la ruta de upload de imágenes de tickets"""
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4().hex}.{ext}"
    return f"tickets/{instance.ticket.codigo}/{filename}"

def upload_to_comentarios(instance, filename):
    """Función para generar la ruta de upload de archivos de comentarios"""
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4().hex}.{ext}"
    return f"comentarios/{instance.ticket.codigo}/{filename}"

class Ticket(models.Model):
    ESTADOS = (
        ('abierto', '🟡 Abierto'),
        ('en_progreso', '🔵 En Progreso'),
        ('espera_repuestos', '🟠 Espera de Repuestos'),
        ('cerrado', '🟢 Cerrado'),
        ('cancelado', '🔴 Cancelado'),
    )
    
    PRIORIDADES = (
        ('baja', '🟢 Baja'),
        ('media', '🟡 Media'),
        ('alta', '🟠 Alta'),
        ('urgente', '🔴 Urgente'),
    )
    
    id_ticket = models.AutoField(primary_key=True)
    codigo = models.CharField(max_length=20, unique=True, editable=False)
    titulo = models.CharField(max_length=200)
    descripcion = models.TextField()
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name='tickets_reportados')
    tecnico_asignado = models.ForeignKey(Usuario, on_delete=models.SET_NULL, 
                                       null=True, blank=True, related_name='tickets_asignados')
    categoria = models.ForeignKey(CategoriaMantenimiento, on_delete=models.SET_NULL, null=True)
    
    estado = models.CharField(max_length=20, choices=ESTADOS, default='abierto')
    prioridad = models.CharField(max_length=20, choices=PRIORIDADES, default='media')
    
    # Ubicación específica del problema
    ubicacion = models.CharField(max_length=200, blank=True)
    piso = models.CharField(max_length=50, blank=True)
    departamento = models.CharField(max_length=50, blank=True)
    area = models.CharField(max_length=100, blank=True, help_text="Área específica: cocina, baño, sala, etc.")
    
    # Fechas importantes
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    fecha_limite = models.DateTimeField(null=True, blank=True)
    
    # Metadatos
    es_urgente = models.BooleanField(default=False)
    tiempo_estimado_reparacion = models.IntegerField(null=True, blank=True, help_text="Tiempo estimado en minutos")
    costo_estimado = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    costo_real = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    
    # Seguimiento y evaluación
    calificacion_servicio = models.PositiveSmallIntegerField(null=True, blank=True, choices=[(i, i) for i in range(1, 6)])
    comentario_calificacion = models.TextField(blank=True)
    # NUEVO CAMPO - Agregar esto al modelo Ticket
    salario_tecnico = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        null=True, 
        blank=True,
        verbose_name='Salario del técnico'
    )
    # Campo para tracking de cambios
    tracker = FieldTracker(fields=[
        'estado', 
        'prioridad', 
        'tecnico_asignado',  # ✅ AGREGAR ESTE CAMPO
        'categoria',
        'fecha_limite',
        'salario_tecnico'    # ✅ Y ESTE TAMBIÉN
    ])
    
    class Meta:
        verbose_name = 'Ticket'
        verbose_name_plural = 'Tickets'
        ordering = ['-fecha_creacion']
        permissions = [
            ("can_assign_ticket", "Puede asignar tickets"),
            ("can_close_ticket", "Puede cerrar tickets"),
            ("view_all_tickets", "Puede ver todos los tickets"),
            ("can_export_tickets", "Puede exportar tickets"),
        ]
        indexes = [
            models.Index(fields=['estado', 'prioridad']),
            models.Index(fields=['fecha_creacion']),
            models.Index(fields=['usuario', 'estado']),
        ]
    
    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = self.generar_codigo()
        
        # Auto-marcar como urgente si la prioridad es urgente
        if self.prioridad == 'urgente':
            self.es_urgente = True
            
        # Actualizar fecha de actualización
        self.fecha_actualizacion = timezone.now()
            
        super().save(*args, **kwargs)
    
    def generar_codigo(self):
        """Genera un código único para el ticket"""
        fecha_actual = timezone.now().strftime('%Y%m%d')
        random_part = uuid.uuid4().hex[:6].upper()
        return f"TK-{fecha_actual}-{random_part}"
    
    @property
    def dias_abierto(self):
        """Calcula los días que ha estado abierto el ticket"""
        if self.fecha_cierre:
            return (self.fecha_cierre - self.fecha_creacion).days
        return (timezone.now() - self.fecha_creacion).days
    
    @property
    def esta_vencido(self):
        """Verifica si el ticket está vencido"""
        if self.fecha_limite and timezone.now() > self.fecha_limite:
            return True
        return False
    
    @property
    def puede_cerrar(self):
        """Verifica si el ticket puede ser cerrado"""
        return self.estado in ['en_progreso', 'espera_repuestos']
    
    @property
    def nombre_completo_usuario(self):
        """Devuelve el nombre completo del usuario que reportó"""
        return f"{self.usuario.persona.nombre} {self.usuario.persona.apellido}"
    
    @property
    def nombre_completo_tecnico(self):
        """Devuelve el nombre completo del técnico asignado"""
        if self.tecnico_asignado:
            return f"{self.tecnico_asignado.persona.nombre} {self.tecnico_asignado.persona.apellido}"
        return "No asignado"
    
    def get_estado_display_class(self):
        """Devuelve una clase CSS para el estado"""
        classes = {
            'abierto': 'badge bg-warning',
            'en_progreso': 'badge bg-primary',
            'espera_repuestos': 'badge bg-orange',
            'cerrado': 'badge bg-success',
            'cancelado': 'badge bg-danger',
        }
        return classes.get(self.estado, 'badge bg-secondary')
    
    def get_prioridad_display_class(self):
        """Devuelve una clase CSS para la prioridad"""
        classes = {
            'baja': 'badge bg-success',
            'media': 'badge bg-warning',
            'alta': 'badge bg-orange',
            'urgente': 'badge bg-danger',
        }
        return classes.get(self.prioridad, 'badge bg-secondary')
    
    def __str__(self):
        return f"{self.codigo} - {self.titulo}"

class ImagenTicket(models.Model):
    id_imagen = models.AutoField(primary_key=True)
    ticket = models.ForeignKey(Ticket, related_name='imagenes', on_delete=models.CASCADE)
    imagen = models.ImageField(upload_to=upload_to_tickets)
    descripcion = models.CharField(max_length=200, blank=True)
    es_principal = models.BooleanField(default=False)
    fecha_subida = models.DateTimeField(auto_now_add=True)
    orden = models.PositiveIntegerField(default=0, help_text="Orden de visualización")
    
    class Meta:
        verbose_name = 'Imagen de Ticket'
        verbose_name_plural = 'Imágenes de Tickets'
        ordering = ['orden', 'fecha_subida']
    
    def save(self, *args, **kwargs):
        if self.es_principal:
            # Asegurar que solo haya una imagen principal
            ImagenTicket.objects.filter(ticket=self.ticket, es_principal=True).update(es_principal=False)
        super().save(*args, **kwargs)
    
    def delete(self, *args, **kwargs):
        """Elimina el archivo físico al eliminar el registro"""
        if self.imagen:
            if os.path.isfile(self.imagen.path):
                os.remove(self.imagen.path)
        super().delete(*args, **kwargs)
    
    def __str__(self):
        return f"Imagen {self.id_imagen} - {self.ticket.codigo}"

class ComentarioTicket(models.Model):
    TIPOS_COMENTARIO = (
        ('general', 'Comentario General'),
        ('actualizacion', 'Actualización de Estado'),
        ('asignacion', 'Asignación de Técnico'),
        ('material', 'Uso de Material'),
        ('presupuesto', 'Actualización de Presupuesto'),
    )
    
    id_comentario = models.AutoField(primary_key=True)
    ticket = models.ForeignKey(Ticket, related_name='comentarios', on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    contenido = models.TextField()
    tipo = models.CharField(max_length=20, choices=TIPOS_COMENTARIO, default='general')
    es_interno = models.BooleanField(default=False, help_text="Solo visible para técnicos y administradores")
    adjunto = models.FileField(upload_to=upload_to_comentarios, null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_edicion = models.DateTimeField(null=True, blank=True)
    editado = models.BooleanField(default=False)
    
    class Meta:
        verbose_name = 'Comentario de Ticket'
        verbose_name_plural = 'Comentarios de Tickets'
        ordering = ['fecha_creacion']
        indexes = [
            models.Index(fields=['ticket', 'fecha_creacion']),
            models.Index(fields=['es_interno']),
        ]
    
    def save(self, *args, **kwargs):
        if self.pk:  # Si el objeto ya existe (está siendo editado)
            self.editado = True
            self.fecha_edicion = timezone.now()
        super().save(*args, **kwargs)
    
    def delete(self, *args, **kwargs):
        """Elimina el archivo adjunto físico al eliminar el registro"""
        if self.adjunto:
            if os.path.isfile(self.adjunto.path):
                os.remove(self.adjunto.path)
        super().delete(*args, **kwargs)
    
    @property
    def contenido_preview(self):
        """Devuelve una vista previa del contenido"""
        return self.contenido[:100] + '...' if len(self.contenido) > 100 else self.contenido
    
    def __str__(self):
        return f"Comentario {self.id_comentario} - {self.ticket.codigo}"

class HistorialTicket(models.Model):
    id_historial = models.AutoField(primary_key=True)
    ticket = models.ForeignKey(Ticket, related_name='historial', on_delete=models.CASCADE)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    accion = models.CharField(max_length=200)
    detalles = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    fecha = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'Historial de Ticket'
        verbose_name_plural = 'Historial de Tickets'
        ordering = ['-fecha']
        indexes = [
            models.Index(fields=['ticket', 'fecha']),
            models.Index(fields=['usuario', 'fecha']),
        ]
    
    def __str__(self):
        return f"{self.usuario} - {self.accion} - {self.fecha.strftime('%Y-%m-%d %H:%M')}"

class MaterialUtilizado(models.Model):
    UNIDADES = (
        ('unidad', 'Unidad'),
        ('metro', 'Metro'),
        ('litro', 'Litro'),
        ('kilogramo', 'Kilogramo'),
        ('caja', 'Caja'),
        ('rollo', 'Rollo'),
        ('paquete', 'Paquete'),
        ('otro', 'Otro'),
    )
    
    id_material = models.AutoField(primary_key=True)
    ticket = models.ForeignKey(Ticket, related_name='materiales', on_delete=models.CASCADE)
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    unidad = models.CharField(max_length=50, choices=UNIDADES, default='unidad')
    costo_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    proveedor = models.CharField(max_length=200, blank=True)
    numero_parte = models.CharField(max_length=100, blank=True)
    fecha_uso = models.DateTimeField(default=timezone.now)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'Material Utilizado'
        verbose_name_plural = 'Materiales Utilizados'
        ordering = ['-fecha_uso']
    
    @property
    def costo_total(self):
        """Calcula el costo total del material"""
        return self.cantidad * self.costo_unitario
    
    def __str__(self):
        return f"{self.nombre} - {self.cantidad} {self.get_unidad_display()}"

class Proveedor(models.Model):
    id_proveedor = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=200)
    contacto = models.CharField(max_length=200, blank=True)
    telefono = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    direccion = models.TextField(blank=True)
    activo = models.BooleanField(default=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'Proveedor'
        verbose_name_plural = 'Proveedores'
        ordering = ['nombre']
    
    def __str__(self):
        return self.nombre

class PlantillaTicket(models.Model):
    id_plantilla = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=200)
    categoria = models.ForeignKey(CategoriaMantenimiento, on_delete=models.CASCADE)
    descripcion = models.TextField(help_text="Descripción predefinida para este tipo de ticket")
    instrucciones = models.TextField(blank=True, help_text="Instrucciones específicas para el técnico")
    materiales_sugeridos = models.TextField(blank=True, help_text="Materiales comúnmente utilizados")
    tiempo_estimado = models.IntegerField(help_text="Tiempo estimado en minutos", default=60)
    activo = models.BooleanField(default=True)
    
    class Meta:
        verbose_name = 'Plantilla de Ticket'
        verbose_name_plural = 'Plantillas de Tickets'
    
    def __str__(self):
        return self.nombre

class ConfiguracionMantenimiento(models.Model):
    id_configuracion = models.AutoField(primary_key=True)
    clave = models.CharField(max_length=100, unique=True)
    valor = models.TextField()
    descripcion = models.TextField(blank=True)
    tipo = models.CharField(max_length=50, default='string', 
                          choices=[('string', 'Texto'), ('integer', 'Número'), ('boolean', 'Booleano'), ('json', 'JSON')])
    
    class Meta:
        verbose_name = 'Configuración de Mantenimiento'
        verbose_name_plural = 'Configuraciones de Mantenimiento'
    
    def get_valor_typed(self):
        """Devuelve el valor convertido al tipo correcto"""
        if self.tipo == 'integer':
            return int(self.valor)
        elif self.tipo == 'boolean':
            return self.valor.lower() in ('true', '1', 'yes')
        elif self.tipo == 'json':
            import json
            return json.loads(self.valor)
        return self.valor
    
    def __str__(self):
        return f"{self.clave} = {self.valor}"

# Modelos para reportes y estadísticas
class ReporteMantenimiento(models.Model):
    id_reporte = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True)
    parametros = models.JSONField(default=dict)
    fecha_generacion = models.DateTimeField(auto_now_add=True)
    generado_por = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    archivo = models.FileField(upload_to='reportes/', null=True, blank=True)
    
    class Meta:
        verbose_name = 'Reporte de Mantenimiento'
        verbose_name_plural = 'Reportes de Mantenimiento'
        ordering = ['-fecha_generacion']
    
    def __str__(self):
        return f"{self.nombre} - {self.fecha_generacion.strftime('%Y-%m-%d')}"

# Señales (pueden moverse a signals.py después)
from django.db.models.signals import post_save, post_delete, pre_save
from django.dispatch import receiver

@receiver(pre_save, sender=Ticket)
def actualizar_fechas_ticket(sender, instance, **kwargs):
    """Actualiza fechas automáticamente basado en cambios de estado"""
    if instance.estado == 'cerrado' and not instance.fecha_cierre:
        instance.fecha_cierre = timezone.now()
    elif instance.estado != 'cerrado' and instance.fecha_cierre:
        instance.fecha_cierre = None

@receiver(post_save, sender=Ticket)
def crear_historial_automatico(sender, instance, created, **kwargs):
    """Crea entradas de historial automáticamente"""
    from .models import HistorialTicket
    
    if created:
        HistorialTicket.objects.create(
            ticket=instance,
            usuario=instance.usuario,
            accion="Ticket creado",
            detalles={
                'estado': instance.estado,
                'prioridad': instance.prioridad,
                'categoria': instance.categoria.nombre if instance.categoria else 'Sin categoría'
            }
        )
    else:
        # Aquí puedes agregar lógica para detectar cambios específicos
        pass

@receiver(post_save, sender=ComentarioTicket)
def historial_comentario(sender, instance, created, **kwargs):
    """Registra en el historial cuando se agrega un comentario"""
    from .models import HistorialTicket
    
    if created:
        tipo = "interno" if instance.es_interno else "público"
        HistorialTicket.objects.create(
            ticket=instance.ticket,
            usuario=instance.usuario,
            accion=f"Comentario {tipo} agregado",
            detalles={
                'comentario_id': instance.id_comentario,
                'tipo': instance.tipo
            }
        )