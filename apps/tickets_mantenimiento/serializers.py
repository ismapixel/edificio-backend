# apps/tickets_mantenimiento/serializers.py
from rest_framework import serializers
from .models import *

class ImagenTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImagenTicket
        fields = ['id_imagen', 'imagen', 'descripcion', 'es_principal', 'fecha_subida']

class ComentarioTicketSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.persona.nombre', read_only=True)
    usuario_apellido = serializers.CharField(source='usuario.persona.apellido', read_only=True)
    usuario_email = serializers.CharField(source='usuario.email', read_only=True)
    
    class Meta:
        model = ComentarioTicket
        fields = ['id_comentario', 'usuario', 'usuario_nombre', 'usuario_apellido', 'usuario_email',
                 'contenido', 'tipo', 'es_interno', 'adjunto', 'fecha_creacion', 'editado', 'fecha_edicion']
        read_only_fields = ['usuario', 'fecha_creacion', 'editado', 'fecha_edicion']

class MaterialUtilizadoSerializer(serializers.ModelSerializer):
    costo_total = serializers.ReadOnlyField()
    
    class Meta:
        model = MaterialUtilizado
        fields = ['id_material', 'nombre', 'cantidad', 'unidad', 
                 'costo_unitario', 'costo_total', 'proveedor', 'fecha_uso']

class HistorialTicketSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.persona.nombre', read_only=True)
    usuario_apellido = serializers.CharField(source='usuario.persona.apellido', read_only=True)
    
    class Meta:
        model = HistorialTicket
        fields = ['id_historial', 'usuario', 'usuario_nombre', 'usuario_apellido', 'accion', 'detalles', 'fecha']

class CategoriaMantenimientoSerializer(serializers.ModelSerializer):
    class Meta:
        model = CategoriaMantenimiento
        fields = ['id_categoria', 'nombre', 'descripcion', 'activo']

class TicketSerializer(serializers.ModelSerializer):
    # Información del usuario que reportó
    usuario_nombre = serializers.CharField(source='usuario.persona.nombre', read_only=True)
    usuario_apellido = serializers.CharField(source='usuario.persona.apellido', read_only=True)
    usuario_email = serializers.CharField(source='usuario.email', read_only=True)
    
    # Información del técnico asignado - MEJORADO
    tecnico_nombre = serializers.CharField(source='tecnico_asignado.persona.nombre', read_only=True)
    tecnico_apellido = serializers.CharField(source='tecnico_asignado.persona.apellido', read_only=True)
    tecnico_email = serializers.CharField(source='tecnico_asignado.email', read_only=True)
    tecnico_info = serializers.SerializerMethodField()
    
    # NUEVO: Información del admin que asignó
    admin_asignador_info = serializers.SerializerMethodField()
    
    # Información de categoría
    categoria_nombre = serializers.CharField(source='categoria.nombre', read_only=True)
    
    # Campos adicionales calculados
    dias_abierto = serializers.ReadOnlyField()
    esta_vencido = serializers.ReadOnlyField()
    
    # Relaciones
    imagenes = ImagenTicketSerializer(many=True, read_only=True)
    comentarios = ComentarioTicketSerializer(many=True, read_only=True)
    materiales = MaterialUtilizadoSerializer(many=True, read_only=True)
    historial = HistorialTicketSerializer(many=True, read_only=True)
    
    class Meta:
        model = Ticket
        fields = [
            # IDs y códigos
            'id_ticket', 'codigo',
            
            # Información básica
            'titulo', 'descripcion', 
            
            # Usuario que reportó
            'usuario', 'usuario_nombre', 'usuario_apellido', 'usuario_email',
            
            # Técnico asignado
            'tecnico_asignado', 'tecnico_nombre', 'tecnico_apellido', 'tecnico_email', 'tecnico_info',
            'salario_tecnico',
            
            # NUEVO: Admin que asignó
            'admin_asignador_info',
            
            # Categoría
            'categoria', 'categoria_nombre',
            
            # Estado y prioridad
            'estado', 'prioridad', 'es_urgente',
            
            # Ubicación
            'ubicacion', 'piso', 'departamento', 'area',
            
            # Fechas
            'fecha_creacion', 'fecha_actualizacion', 'fecha_limite', 'fecha_cierre',
            
            # Costos y tiempos
            'tiempo_estimado_reparacion', 'costo_estimado', 'costo_real',
            
            # Calificación
            'calificacion_servicio', 'comentario_calificacion',
            
            # Campos calculados
            'dias_abierto', 'esta_vencido',
            
            # Relaciones
            'imagenes', 'comentarios', 'materiales', 'historial'
        ]
        read_only_fields = [
            'id_ticket', 'codigo', 'fecha_creacion', 'fecha_actualizacion', 
            'usuario_nombre', 'usuario_apellido', 'usuario_email',
            'tecnico_nombre', 'tecnico_apellido', 'tecnico_email', 'tecnico_info',
            'admin_asignador_info', 'categoria_nombre', 'dias_abierto', 'esta_vencido'
        ]
    
    def get_tecnico_info(self, obj):
        """Información completa del técnico"""
        if obj.tecnico_asignado:
            return {
                'id': obj.tecnico_asignado.id,
                'nombre_completo': f"{obj.tecnico_asignado.persona.nombre} {obj.tecnico_asignado.persona.apellido}",
                'email': obj.tecnico_asignado.email,
                'username': obj.tecnico_asignado.username
            }
        return None
    
    
    def get_admin_asignador_info(self, obj):
        """Información del admin que realizó la asignación"""
        # Buscar en el historial la última asignación
        asignacion = HistorialTicket.objects.filter(
            ticket=obj, 
            detalles__has_key='admin_asignador'  # Busca en JSON field
        ).order_by('-fecha').first()
        
        if asignacion and asignacion.usuario:
            return {
                'id': asignacion.usuario.id,
                'nombre_completo': f"{asignacion.usuario.persona.nombre} {asignacion.usuario.persona.apellido}",
                'email': asignacion.usuario.email,
                'username': asignacion.usuario.username,
                'fecha_asignacion': asignacion.fecha
            }
        return None

class TicketCreateSerializer(serializers.ModelSerializer):
    """Serializer específico para crear tickets"""
    class Meta:
        model = Ticket
        fields = [
            'titulo', 'descripcion', 'categoria', 'prioridad',
            'ubicacion', 'piso', 'departamento', 'area',
            'fecha_limite', 'tiempo_estimado_reparacion', 'costo_estimado'
        ]
    
    def create(self, validated_data):
        validated_data['usuario'] = self.context['request'].user
        return super().create(validated_data)

class TicketUpdateSerializer(serializers.ModelSerializer):
    """Serializer específico para actualizar tickets"""
    class Meta:
        model = Ticket
        fields = [
            'titulo', 'descripcion', 'categoria', 'prioridad', 'estado',
            'ubicacion', 'piso', 'departamento', 'area',
            'fecha_limite', 'tiempo_estimado_reparacion', 
            'costo_estimado', 'costo_real', 'tecnico_asignado',
            'calificacion_servicio', 'comentario_calificacion', 'salario_tecnico'
        ]