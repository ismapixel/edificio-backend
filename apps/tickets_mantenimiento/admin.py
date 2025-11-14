# apps/tickets_mantenimiento/admin.py
from django.contrib import admin
from .models import *

@admin.register(CategoriaMantenimiento)
class CategoriaMantenimientoAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'descripcion', 'activo']
    search_fields = ['nombre']

class ImagenTicketInline(admin.TabularInline):
    model = ImagenTicket
    extra = 1
    readonly_fields = ['fecha_subida']

class ComentarioTicketInline(admin.TabularInline):
    model = ComentarioTicket
    extra = 0
    readonly_fields = ['fecha_creacion']
    fields = ['usuario', 'contenido', 'es_interno', 'adjunto', 'fecha_creacion']

class MaterialUtilizadoInline(admin.TabularInline):
    model = MaterialUtilizado
    extra = 1

class HistorialTicketInline(admin.TabularInline):
    model = HistorialTicket
    extra = 0
    readonly_fields = ['usuario', 'accion', 'detalles', 'fecha']
    can_delete = False

@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ['codigo', 'titulo', 'usuario', 'tecnico_asignado', 'estado', 'prioridad', 'fecha_creacion']
    list_filter = ['estado', 'prioridad', 'categoria', 'fecha_creacion']
    search_fields = ['codigo', 'titulo', 'descripcion', 'usuario__username']
    readonly_fields = ['codigo', 'fecha_creacion', 'fecha_actualizacion']
    inlines = [ImagenTicketInline, ComentarioTicketInline, MaterialUtilizadoInline, HistorialTicketInline]
    fieldsets = (
        ('Información Principal', {
            'fields': ('codigo', 'titulo', 'descripcion', 'categoria', 'usuario')
        }),
        ('Asignación y Estado', {
            'fields': ('tecnico_asignado', 'estado', 'prioridad', 'es_urgente')
        }),
        ('Ubicación', {
            'fields': ('ubicacion', 'piso', 'departamento')
        }),
        ('Fechas', {
            'fields': ('fecha_creacion', 'fecha_actualizacion', 'fecha_limite', 'fecha_cierre')
        }),
        ('Presupuesto', {
            'fields': ('tiempo_estimado_reparacion', 'costo_estimado')
        })
    )
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser or request.user.has_perm('tickets_mantenimiento.view_all_tickets'):
            return qs
        # Los técnicos solo ven tickets asignados a ellos
        return qs.filter(tecnico_asignado=request.user)

@admin.register(ImagenTicket)
class ImagenTicketAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'descripcion', 'es_principal', 'fecha_subida']
    list_filter = ['es_principal', 'fecha_subida']

@admin.register(ComentarioTicket)
class ComentarioTicketAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'usuario', 'contenido_preview', 'es_interno', 'fecha_creacion']
    list_filter = ['es_interno', 'fecha_creacion']
    search_fields = ['contenido', 'ticket__codigo']
    
    def contenido_preview(self, obj):
        return obj.contenido[:50] + '...' if len(obj.contenido) > 50 else obj.contenido
    contenido_preview.short_description = 'Contenido'

@admin.register(MaterialUtilizado)
class MaterialUtilizadoAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'nombre', 'cantidad', 'unidad', 'costo_total']
    list_filter = ['fecha_uso']

@admin.register(HistorialTicket)
class HistorialTicketAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'usuario', 'accion', 'fecha']
    list_filter = ['fecha']
    readonly_fields = ['ticket', 'usuario', 'accion', 'detalles', 'fecha']
    
    def has_add_permission(self, request):
        return False  # El historial se crea automáticamente