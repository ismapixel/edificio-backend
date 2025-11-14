from rest_framework import serializers
from django.utils import timezone
from .models import Anuncio, MensajeCorreo, QuejaSugerencia, Encuesta, OpcionEncuesta, Voto, ChatComunitario
from apps.usuarios.models import Usuario

class AnuncioSerializer(serializers.ModelSerializer):
    autor_nombre = serializers.CharField(source='autor.username', read_only=True)
    destinatarios_count = serializers.SerializerMethodField()
    fecha_expiracion_valida = serializers.BooleanField(read_only=True)
    
    class Meta:
        model = Anuncio
        fields = '__all__'
        read_only_fields = ('autor', 'fecha_creacion', 'leido_por')
    
    def get_destinatarios_count(self, obj):
        return obj.destinatarios.count()
    
    def validate_fecha_expiracion(self, value):
        """Validación en el serializer para fecha de expiración"""
        if value and value < timezone.now():
            raise serializers.ValidationError("La fecha de expiración no puede ser en el pasado.")
        return value
    
    def validate(self, data):
        """Validación general del anuncio"""
        fecha_expiracion = data.get('fecha_expiracion')
        
        if fecha_expiracion:
            fecha_creacion = self.instance.fecha_creacion if self.instance else timezone.now()
            if fecha_expiracion <= fecha_creacion:
                raise serializers.ValidationError({
                    'fecha_expiracion': 'La fecha de expiración debe ser después de la fecha de creación.'
                })
        
        return data

class MensajeCorreoSerializer(serializers.ModelSerializer):
    remitente_nombre = serializers.CharField(source='remitente.username', read_only=True)
    destinatario_nombre = serializers.CharField(source='destinatario.username', read_only=True)
    
    class Meta:
        model = MensajeCorreo
        fields = '__all__'
        read_only_fields = ('remitente', 'fecha_envio')

class QuejaSugerenciaSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.username', read_only=True)
    
    class Meta:
        model = QuejaSugerencia
        fields = '__all__'
        read_only_fields = ('usuario', 'fecha_creacion')

class OpcionEncuestaSerializer(serializers.ModelSerializer):
    votos_count = serializers.SerializerMethodField()
    
    class Meta:
        model = OpcionEncuesta
        fields = '__all__'
    
    def get_votos_count(self, obj):
        return Voto.objects.filter(opcion=obj).count()

class EncuestaSerializer(serializers.ModelSerializer):
    opciones = OpcionEncuestaSerializer(many=True, read_only=True)
    creador_nombre = serializers.CharField(source='creador.username', read_only=True)
    total_votos = serializers.SerializerMethodField()
    opciones_con_votos = serializers.SerializerMethodField()
    fecha_cierre_valida = serializers.BooleanField(read_only=True)
    
    class Meta:
        model = Encuesta
        fields = '__all__'
        read_only_fields = ('creador', 'fecha_creacion')
    
    def get_total_votos(self, obj):
        return Voto.objects.filter(opcion__encuesta=obj).count()
    
    def get_opciones_con_votos(self, obj):
        opciones = obj.opciones.all()
        return OpcionEncuestaSerializer(opciones, many=True).data
    
    def validate_fecha_cierre(self, value):
        """Validación en el serializer para fecha de cierre"""
        if value and value < timezone.now():
            raise serializers.ValidationError("La fecha de cierre no puede ser en el pasado.")
        return value
    
    def validate(self, data):
        """Validación general de la encuesta"""
        fecha_cierre = data.get('fecha_cierre')
        
        if fecha_cierre:
            fecha_creacion = self.instance.fecha_creacion if self.instance else timezone.now()
            if fecha_cierre <= fecha_creacion:
                raise serializers.ValidationError({
                    'fecha_cierre': 'La fecha de cierre debe ser después de la fecha de creación.'
                })
        
        return data

class VotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Voto
        fields = '__all__'
        read_only_fields = ('usuario', 'fecha_voto')

class ChatComunitarioSerializer(serializers.ModelSerializer):
    usuario_nombre = serializers.CharField(source='usuario.username', read_only=True)
    
    class Meta:
        model = ChatComunitario
        fields = '__all__'
        read_only_fields = ('usuario', 'fecha_envio')