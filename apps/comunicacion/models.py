from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone
from apps.usuarios.models import Usuario

def validar_fecha_futura(value):
    """Valida que la fecha no sea en el pasado"""
    if value and value < timezone.now():
        raise ValidationError('La fecha no puede ser en el pasado.')
    return value

class Anuncio(models.Model):
    TIPO_CHOICES = [
        ('ANUNCIO', 'Anuncio General'),
        ('URGENTE', 'Urgente'),
        ('EVENTO', 'Evento'),
    ]
    
    titulo = models.CharField(max_length=200)
    contenido = models.TextField()
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, default='ANUNCIO')
    autor = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_expiracion = models.DateTimeField(
        null=True, 
        blank=True,
        validators=[validar_fecha_futura]
    )
    destinatarios = models.ManyToManyField(Usuario, related_name='anuncios_recibidos', blank=True)
    leido_por = models.ManyToManyField(Usuario, related_name='anuncios_leidos', blank=True)
    
    def clean(self):
        """Validación adicional para asegurar fechas lógicas"""
        if self.fecha_expiracion:
            if self.fecha_expiracion < timezone.now():
                raise ValidationError({'fecha_expiracion': 'La fecha de expiración no puede ser en el pasado.'})
            
            # Usar fecha_creacion si existe, sino usar tiempo actual
            fecha_comparacion = self.fecha_creacion if self.fecha_creacion else timezone.now()
            if self.fecha_expiracion <= fecha_comparacion:
                raise ValidationError({'fecha_expiracion': 'La fecha de expiración debe ser después de la fecha de creación.'})
    
    def save(self, *args, **kwargs):
        # Ejecutar validaciones antes de guardar
        self.full_clean()
        super().save(*args, **kwargs)
    
    def __str__(self):
        return self.titulo

class Encuesta(models.Model):
    titulo = models.CharField(max_length=200)
    descripcion = models.TextField()
    creador = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_cierre = models.DateTimeField(
        null=True, 
        blank=True,
        validators=[validar_fecha_futura]
    )
    activa = models.BooleanField(default=True)
    
    def clean(self):
        if self.fecha_cierre:
            if self.fecha_cierre < timezone.now():
                raise ValidationError({'fecha_cierre': 'La fecha de cierre no puede ser en el pasado.'})
            
            # Usar fecha_creacion si existe, sino usar tiempo actual
            fecha_comparacion = self.fecha_creacion if self.fecha_creacion else timezone.now()
            if self.fecha_cierre <= fecha_comparacion:
                raise ValidationError({'fecha_cierre': 'La fecha de cierre debe ser después de la fecha de creación.'})
    
    def save(self, *args, **kwargs):
        # Ejecutar validaciones antes de guardar
        self.full_clean()
        super().save(*args, **kwargs)
    
    def __str__(self):
        return self.titulo

# Los otros modelos permanecen igual...
class MensajeCorreo(models.Model):
    remitente = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name='mensajes_enviados')
    destinatario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name='mensajes_recibidos')
    asunto = models.CharField(max_length=200)
    contenido = models.TextField()
    fecha_envio = models.DateTimeField(auto_now_add=True)
    leido = models.BooleanField(default=False)
    
    def __str__(self):
        return f"{self.remitente} -> {self.destinatario}: {self.asunto}"

class QuejaSugerencia(models.Model):
    TIPO_CHOICES = [
        ('QUEJA', 'Queja'),
        ('SUGERENCIA', 'Sugerencia'),
    ]
    
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    asunto = models.CharField(max_length=200)
    contenido = models.TextField()
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=20, default='PENDIENTE')
    
    def __str__(self):
        return f"{self.tipo}: {self.asunto}"

class OpcionEncuesta(models.Model):
    encuesta = models.ForeignKey(Encuesta, on_delete=models.CASCADE, related_name='opciones')
    texto = models.CharField(max_length=200)
    
    def __str__(self):
        return self.texto

class Voto(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    opcion = models.ForeignKey(OpcionEncuesta, on_delete=models.CASCADE)
    fecha_voto = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ['usuario', 'opcion']
        
    @property
    def encuesta(self):
        return self.opcion.encuesta

class ChatComunitario(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    mensaje = models.TextField()
    fecha_envio = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.usuario}: {self.mensaje[:50]}..."