from django.contrib import admin
from .models import Anuncio, MensajeCorreo, QuejaSugerencia, Encuesta, OpcionEncuesta, Voto, ChatComunitario

@admin.register(Anuncio)
class AnuncioAdmin(admin.ModelAdmin):
    list_display = ['titulo', 'tipo', 'autor', 'fecha_creacion', 'destinatarios_count']
    list_filter = ['tipo', 'fecha_creacion']
    search_fields = ['titulo', 'contenido']
    filter_horizontal = ['destinatarios', 'leido_por']
    
    def destinatarios_count(self, obj):
        return obj.destinatarios.count()
    destinatarios_count.short_description = 'Destinatarios'

@admin.register(MensajeCorreo)
class MensajeCorreoAdmin(admin.ModelAdmin):
    list_display = ['asunto', 'remitente', 'destinatario', 'fecha_envio', 'leido']
    list_filter = ['leido', 'fecha_envio']
    search_fields = ['asunto', 'contenido']

@admin.register(QuejaSugerencia)
class QuejaSugerenciaAdmin(admin.ModelAdmin):
    list_display = ['asunto', 'tipo', 'usuario', 'estado', 'fecha_creacion']
    list_filter = ['tipo', 'estado', 'fecha_creacion']
    search_fields = ['asunto', 'contenido']

class OpcionEncuestaInline(admin.TabularInline):
    model = OpcionEncuesta
    extra = 3

@admin.register(Encuesta)
class EncuestaAdmin(admin.ModelAdmin):
    list_display = ['titulo', 'creador', 'activa', 'fecha_creacion', 'total_votos']
    list_filter = ['activa', 'fecha_creacion']
    inlines = [OpcionEncuestaInline]
    search_fields = ['titulo', 'descripcion']
    
    def total_votos(self, obj):
        return Voto.objects.filter(opcion__encuesta=obj).count()
    total_votos.short_description = 'Total Votos'

@admin.register(Voto)
class VotoAdmin(admin.ModelAdmin):
    list_display = ['usuario', 'opcion', 'fecha_voto']
    list_filter = ['fecha_voto']

@admin.register(ChatComunitario)
class ChatComunitarioAdmin(admin.ModelAdmin):
    list_display = ['usuario', 'mensaje_preview', 'fecha_envio']
    list_filter = ['fecha_envio']
    search_fields = ['mensaje', 'usuario__username']
    
    def mensaje_preview(self, obj):
        return obj.mensaje[:50] + '...' if len(obj.mensaje) > 50 else obj.mensaje
    mensaje_preview.short_description = 'Mensaje'