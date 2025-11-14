from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q
from django.utils import timezone
from .models import Anuncio, MensajeCorreo, QuejaSugerencia, Encuesta, OpcionEncuesta, Voto, ChatComunitario
from .serializers import (
    AnuncioSerializer, MensajeCorreoSerializer, QuejaSugerenciaSerializer,
    EncuestaSerializer, VotoSerializer, ChatComunitarioSerializer
)

class AnuncioViewSet(viewsets.ModelViewSet):
    serializer_class = AnuncioSerializer
    permission_classes = [permissions.AllowAny]
    queryset = Anuncio.objects.all()
    
    def get_queryset(self):
        # Filtros por tipo y búsqueda
        tipo = self.request.query_params.get('tipo', None)
        search = self.request.query_params.get('search', None)
        queryset = Anuncio.objects.all().order_by('-fecha_creacion')
        
        if tipo:
            queryset = queryset.filter(tipo=tipo)
        if search:
            queryset = queryset.filter(
                Q(titulo__icontains=search) | 
                Q(contenido__icontains=search)
            )
            
        return queryset
    
    def perform_create(self, serializer):
        # Usar usuario del sistema
        from apps.usuarios.models import Usuario
        try:
            usuario_sistema = Usuario.objects.get(username='sistema')
        except Usuario.DoesNotExist:
            # Usar el primer usuario disponible
            usuario_sistema = Usuario.objects.first()
        serializer.save(autor=usuario_sistema)
    
    @action(detail=True, methods=['post'])
    def marcar_leido(self, request, pk=None):
        anuncio = self.get_object()
        # En un sistema real, aquí se marcaría para el usuario actual
        return Response({'status': 'marcado como leído'})
    
    @action(detail=False, methods=['get'])
    def estadisticas(self, request):
        total = Anuncio.objects.count()
        urgentes = Anuncio.objects.filter(tipo='URGENTE').count()
        eventos = Anuncio.objects.filter(tipo='EVENTO').count()
        
        return Response({
            'total_anuncios': total,
            'urgentes': urgentes,
            'eventos': eventos
        })

class MensajeCorreoViewSet(viewsets.ModelViewSet):
    serializer_class = MensajeCorreoSerializer
    permission_classes = [permissions.AllowAny]
    queryset = MensajeCorreo.objects.all()
    
    def get_queryset(self):
        # Filtrar por remitente/destinatario (en sistema real)
        search = self.request.query_params.get('search', None)
        queryset = MensajeCorreo.objects.all().order_by('-fecha_envio')
        
        if search:
            queryset = queryset.filter(
                Q(asunto__icontains=search) | 
                Q(contenido__icontains=search)
            )
            
        return queryset
    
    def perform_create(self, serializer):
        from apps.usuarios.models import Usuario
        try:
            usuario_sistema = Usuario.objects.get(username='sistema')
        except Usuario.DoesNotExist:
            usuario_sistema = Usuario.objects.first()
        serializer.save(remitente=usuario_sistema)
    
    @action(detail=True, methods=['post'])
    def marcar_leido(self, request, pk=None):
        mensaje = self.get_object()
        mensaje.leido = True
        mensaje.save()
        return Response({'status': 'mensaje marcado como leído'})
    
    @action(detail=False, methods=['get'])
    def no_leidos(self, request):
        # En sistema real, filtraría por usuario actual
        no_leidos = MensajeCorreo.objects.filter(leido=False).count()
        return Response({'no_leidos': no_leidos})

class QuejaSugerenciaViewSet(viewsets.ModelViewSet):
    serializer_class = QuejaSugerenciaSerializer
    permission_classes = [permissions.AllowAny]
    queryset = QuejaSugerencia.objects.all()
    
    def get_queryset(self):
        tipo = self.request.query_params.get('tipo', None)
        estado = self.request.query_params.get('estado', None)
        search = self.request.query_params.get('search', None)
        queryset = QuejaSugerencia.objects.all().order_by('-fecha_creacion')
        
        if tipo:
            queryset = queryset.filter(tipo=tipo)
        if estado:
            queryset = queryset.filter(estado=estado)
        if search:
            queryset = queryset.filter(
                Q(asunto__icontains=search) | 
                Q(contenido__icontains=search)
            )
            
        return queryset
    
    def perform_create(self, serializer):
        from apps.usuarios.models import Usuario
        try:
            usuario_sistema = Usuario.objects.get(username='sistema')
        except Usuario.DoesNotExist:
            usuario_sistema = Usuario.objects.first()
        serializer.save(usuario=usuario_sistema)
    
    @action(detail=True, methods=['post'])
    def cambiar_estado(self, request, pk=None):
        queja = self.get_object()
        nuevo_estado = request.data.get('estado')
        
        if nuevo_estado in ['PENDIENTE', 'EN_PROCESO', 'RESUELTO']:
            queja.estado = nuevo_estado
            queja.save()
            return Response({'status': f'estado cambiado a {nuevo_estado}'})
        return Response({'error': 'Estado no válido'}, status=400)
    
    @action(detail=False, methods=['get'])
    def resumen(self, request):
        total = QuejaSugerencia.objects.count()
        quejas = QuejaSugerencia.objects.filter(tipo='QUEJA').count()
        sugerencias = QuejaSugerencia.objects.filter(tipo='SUGERENCIA').count()
        pendientes = QuejaSugerencia.objects.filter(estado='PENDIENTE').count()
        
        return Response({
            'total': total,
            'quejas': quejas,
            'sugerencias': sugerencias,
            'pendientes': pendientes
        })

class EncuestaViewSet(viewsets.ModelViewSet):
    serializer_class = EncuestaSerializer
    permission_classes = [permissions.AllowAny]
    queryset = Encuesta.objects.all()
    
    def get_queryset(self):
        activas = self.request.query_params.get('activas', None)
        search = self.request.query_params.get('search', None)
        queryset = Encuesta.objects.all().order_by('-fecha_creacion')
        
        if activas == 'true':
            queryset = queryset.filter(activa=True)
        if search:
            queryset = queryset.filter(
                Q(titulo__icontains=search) | 
                Q(descripcion__icontains=search)
            )
            
        return queryset
    
    def perform_create(self, serializer):
        from apps.usuarios.models import Usuario
        try:
            usuario_sistema = Usuario.objects.get(username='sistema')
        except Usuario.DoesNotExist:
            usuario_sistema = Usuario.objects.first()
        serializer.save(creador=usuario_sistema)
    
    @action(detail=True, methods=['post'])
    def votar(self, request, pk=None):
        encuesta = self.get_object()
        opcion_id = request.data.get('opcion_id')
        
        if not opcion_id:
            return Response({'error': 'Se requiere opcion_id'}, status=400)
        
        try:
            opcion = OpcionEncuesta.objects.get(id=opcion_id, encuesta=encuesta)
        except OpcionEncuesta.DoesNotExist:
            return Response({'error': 'Opción no válida'}, status=400)
        
        # En sistema real, verificaría si el usuario ya votó
        # Voto.objects.create(usuario=request.user, opcion=opcion)
        Voto.objects.create(usuario=None, opcion=opcion)  # Temporal
        
        return Response({'status': 'Voto registrado'})
    
    @action(detail=True, methods=['post'])
    def cerrar(self, request, pk=None):
        encuesta = self.get_object()
        encuesta.activa = False
        encuesta.save()
        return Response({'status': 'Encuesta cerrada'})
    
    @action(detail=True, methods=['get'])
    def resultados(self, request, pk=None):
        encuesta = self.get_object()
        opciones = encuesta.opciones.all()
        
        resultados = []
        for opcion in opciones:
            votos_count = Voto.objects.filter(opcion=opcion).count()
            resultados.append({
                'opcion_id': opcion.id,
                'texto': opcion.texto,
                'votos': votos_count
            })
        
        total_votos = Voto.objects.filter(opcion__encuesta=encuesta).count()
        
        return Response({
            'encuesta': encuesta.titulo,
            'total_votos': total_votos,
            'resultados': resultados
        })

class ChatComunitarioViewSet(viewsets.ModelViewSet):
    serializer_class = ChatComunitarioSerializer
    permission_classes = [permissions.AllowAny]
    queryset = ChatComunitario.objects.all()
    
    def get_queryset(self):
        # Solo últimos 50 mensajes
        return ChatComunitario.objects.all().order_by('-fecha_envio')[:50]
    
    def perform_create(self, serializer):
        from apps.usuarios.models import Usuario
        try:
            usuario_sistema = Usuario.objects.get(username='sistema')
        except Usuario.DoesNotExist:
            usuario_sistema = Usuario.objects.first()
        serializer.save(usuario=usuario_sistema)
    
    @action(detail=False, methods=['get'])
    def ultimos(self, request):
        # Últimos 20 mensajes
        mensajes = ChatComunitario.objects.all().order_by('-fecha_envio')[:20]
        serializer = self.get_serializer(mensajes, many=True)
        return Response(serializer.data)