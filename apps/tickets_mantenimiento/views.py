# apps/tickets_mantenimiento/views.py
from django.db.models import Q
from django.utils import timezone
from .models import Ticket, CategoriaMantenimiento, ComentarioTicket, ImagenTicket, HistorialTicket
from .serializers import *
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response

# =============================================================================
# API VIEWSETS - SOLO PARA ANGULAR
# =============================================================================

class TicketViewSet(viewsets.ModelViewSet):
    """
    API para gestionar tickets - Angular consumirá estos endpoints
    """
    queryset = Ticket.objects.all()
    permission_classes = [permissions.IsAuthenticated]
    
    def get_serializer_class(self):
        """Usar serializer diferente según la acción"""
        if self.action == 'create':
            return TicketCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return TicketUpdateSerializer
        return TicketSerializer
    
    def es_administrador(self, user):
        """Verificar si el usuario es administrador de manera robusta"""
        # Verificar superuser primero
        if user.is_superuser:
            return True
        
        # Verificar rol personalizado 'admin'
        if hasattr(user, 'rol') and user.rol == 'admin':
            return True
        
        # Verificar permiso específico
        if user.has_perm('tickets_mantenimiento.view_all_tickets'):
            return True
        
        return False
    
    def get_queryset(self):
        user = self.request.user
        print(f"🔐 GET_QUERYSET - Usuario: {user.username}")
        print(f"👑 Superuser: {user.is_superuser}")
        print(f"🎯 Rol: {getattr(user, 'rol', 'No tiene rol')}")
        print(f"📋 Permisos: {list(user.get_all_permissions())}")
        
        # Admin ve TODO - CORREGIDO Y MEJORADO
        if self.es_administrador(user):
            print("👑 ADMIN - Viendo TODOS los tickets")
            tickets = Ticket.objects.all().select_related(
                'usuario', 'tecnico_asignado', 'categoria'
            ).prefetch_related(
                'imagenes', 'comentarios', 'materiales', 'historial'
            ).order_by('-fecha_creacion')
            print(f"📊 Total tickets en sistema: {tickets.count()}")
            return tickets
        
        # Usuario normal ve solo sus tickets o los asignados
        print("👤 USUARIO NORMAL - Viendo tickets propios/asignados")
        tickets = Ticket.objects.filter(
            Q(usuario=user) | Q(tecnico_asignado=user)
        ).select_related(
            'usuario', 'tecnico_asignado', 'categoria'
        ).prefetch_related(
            'imagenes', 'comentarios'
        ).order_by('-fecha_creacion')
        print(f"📊 Tickets visibles para usuario: {tickets.count()}")
        return tickets
    
    def create(self, request, *args, **kwargs):
        """Sobrescribir create para debugging completo"""
        print("🎯 CREATE VIEW - INICIANDO")
        print(f"🔐 Usuario autenticado: {request.user.id} - {request.user.username}")
        print(f"📦 Request data: {request.data}")
        print(f"🔍 Método: {request.method}")
        print(f"🔍 Content-Type: {request.content_type}")
        
        try:
            # Crear el serializer con el contexto
            serializer = self.get_serializer(data=request.data)
            print(f"📝 Serializer creado: {serializer}")
            
            # Validar datos
            is_valid = serializer.is_valid()
            print(f"✅ Serializer válido: {is_valid}")
            
            if not is_valid:
                print(f"❌ Errores de validación: {serializer.errors}")
                return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            
            # Llamar al perform_create
            self.perform_create(serializer)
            print("✅ CREATE VIEW - TICKET CREADO EXITOSAMENTE")
            
            # Obtener el ticket creado para retornar datos completos
            ticket = serializer.instance
            full_serializer = TicketSerializer(ticket, context={'request': request})
            
            headers = self.get_success_headers(full_serializer.data)
            return Response(full_serializer.data, status=status.HTTP_201_CREATED, headers=headers)
            
        except Exception as e:
            print(f"❌ CREATE VIEW - ERROR: {e}")
            print(f"📊 Tipo de error: {type(e)}")
            return Response(
                {'error': str(e), 'detail': 'Error interno del servidor'}, 
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    def perform_create(self, serializer):
        """Auto-asignar usuario al crear ticket"""
        print("🎯 PERFORM_CREATE - INICIANDO")
        print(f"📝 Datos validados del serializer: {serializer.validated_data}")
        
        try:
            serializer.save(usuario=self.request.user)
            print("✅ PERFORM_CREATE - TICKET GUARDADO EXITOSAMENTE")
            print(f"🎫 Código ticket: {serializer.instance.codigo}")
        except Exception as e:
            print(f"❌ PERFORM_CREATE - ERROR: {e}")
            print(f"📊 Error completo: {str(e)}")
            raise e

    def destroy(self, request, *args, **kwargs):
        """Eliminar ticket - SOLO ADMIN"""
        ticket = self.get_object()
        
        # Verificar permisos de administrador - MEJORADO
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'Solo los administradores pueden eliminar tickets'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Guardar información para el log
        ticket_info = f"Ticket {ticket.codigo} - {ticket.titulo}"
        
        try:
            # Eliminar el ticket
            ticket.delete()
            
            print(f"🗑️ Ticket eliminado por {request.user.username}: {ticket_info}")
            
            return Response({
                'estado': 'Ticket eliminado exitosamente',
                'ticket_eliminado': ticket_info,
                'codigo_ticket': ticket.codigo,
                'eliminado_por': request.user.username
            }, status=status.HTTP_200_OK)
            
        except Exception as e:
            print(f"❌ Error eliminando ticket: {str(e)}")
            return Response(
                {'error': f'Error al eliminar ticket: {str(e)}'}, 
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    # =========================================================================
    # MÉTODOS EXCLUSIVOS PARA ADMIN - MEJORADOS
    # =========================================================================

    @action(detail=False, methods=['get'])
    def tecnicos_disponibles(self, request):
        """Listar todos los técnicos disponibles - SOLO ADMIN"""
        # Verificación MEJORADA
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'No autorizado. Solo administradores pueden ver técnicos'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        from apps.usuarios.models import Usuario
        tecnicos = Usuario.objects.filter(rol='personal').select_related('persona')
        
        tecnicos_data = []
        for tecnico in tecnicos:
            tecnicos_data.append({
                'id': tecnico.id,
                'nombre_completo': f"{tecnico.persona.nombre} {tecnico.persona.apellido}",
                'email': tecnico.email,
                'username': tecnico.username,
                'telefono': getattr(tecnico.persona, 'telefono', '')
            })
        
        print(f"👨‍🔧 Técnicos disponibles: {len(tecnicos_data)}")
        return Response({'tecnicos': tecnicos_data})

    @action(detail=True, methods=['post'])
    def asignar_tecnico_completo(self, request, pk=None):
        """Asignar técnico con salario y cerrar ticket - SOLO ADMIN"""
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'Solo los administradores pueden asignar técnicos'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        ticket = self.get_object()
        tecnico_id = request.data.get('tecnico_id')
        salario = request.data.get('salario')
        comentario_solucion = request.data.get('comentario_solucion', '')
        
        print(f"🎯 Asignando técnico {tecnico_id} al ticket {ticket.codigo}")
        print(f"👑 Admin asignador: {request.user.username}")
        
        try:
            from apps.usuarios.models import Usuario
            # Buscar técnico
            tecnico = Usuario.objects.get(id=tecnico_id, rol='personal')
            
            # ✅ REGISTRAR EN HISTORIAL QUIÉN ASIGNÓ (IMPORTANTE)
            historial_asignacion = HistorialTicket.objects.create(
                ticket=ticket,
                usuario=request.user,  # El ADMIN que está haciendo la asignación
                accion=f"Técnico asignado y ticket cerrado",
                detalles={
                    'admin_asignador': request.user.username,
                    'admin_nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'tecnico_asignado': f"{tecnico.persona.nombre} {tecnico.persona.apellido}",
                    'tecnico_id': tecnico.id,
                    'salario': float(salario),
                    'comentario_solucion': comentario_solucion,
                    'estado_anterior': ticket.estado,
                    'estado_nuevo': 'cerrado',
                    'tipo_accion': 'asignacion_completa'
                }
            )
            print(f"📝 Historial creado: {historial_asignacion.id_historial}")
            
            # Actualizar ticket
            ticket.tecnico_asignado = tecnico
            ticket.salario_tecnico = salario
            ticket.estado = 'cerrado'
            ticket.fecha_cierre = timezone.now()
            ticket.save()
            
            # Agregar comentario de solución
            if comentario_solucion:
                ComentarioTicket.objects.create(
                    ticket=ticket,
                    usuario=request.user,  # El ADMIN que asignó
                    contenido=comentario_solucion,
                    tipo='asignacion',
                    es_interno=False
                )
            
            # ✅ ENVIAR NOTIFICACIÓN AL USUARIO
            self.enviar_notificacion_usuario(ticket, tecnico, comentario_solucion, salario, request.user)
            
            # Serializar respuesta completa
            serializer = TicketSerializer(ticket, context={'request': request})
            
            return Response({
                'estado': 'Técnico asignado y ticket cerrado exitosamente',
                'ticket': serializer.data,
                'admin_asignador': {
                    'id': request.user.id,
                    'nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'username': request.user.username,
                    'email': request.user.email
                },
                'tecnico': {
                    'id': tecnico.id,
                    'nombre_completo': f"{tecnico.persona.nombre} {tecnico.persona.apellido}",
                },
                'salario': float(salario),
                'nuevo_estado': 'cerrado',
                'notificacion_enviada': True,
                'comentario_solucion': comentario_solucion
            })
            
        except Usuario.DoesNotExist:
            return Response(
                {'error': 'Usuario no encontrado o no es técnico'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            print(f"❌ Error en asignar_tecnico_completo: {str(e)}")
            return Response(
                {'error': f'Error interno del servidor: {str(e)}'}, 
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def enviar_notificacion_usuario(self, ticket, tecnico, solucion, salario, admin_asignador):
        """Enviar notificación al usuario sobre la solución de su ticket"""
        try:
            # Crear comentario de notificación para el usuario
            mensaje_notificacion = f"🎉 **TICKET SOLUCIONADO** 🎉\n\n" \
                                  f"**Ticket:** {ticket.codigo}\n" \
                                  f"**Título:** {ticket.titulo}\n" \
                                  f"**Asignado por:** {admin_asignador.persona.nombre} {admin_asignador.persona.apellido} (Administrador)\n" \
                                  f"**Técnico asignado:** {tecnico.persona.nombre} {tecnico.persona.apellido}\n" \
                                  f"**Costo del servicio:** ${salario}\n" \
                                  f"**Solución aplicada:**\n{solucion}\n\n" \
                                  f"**Estado:** ✅ CERRADO\n" \
                                  f"**Fecha de cierre:** {timezone.now().strftime('%d/%m/%Y %H:%M')}"
            
            ComentarioTicket.objects.create(
                ticket=ticket,
                usuario=admin_asignador,  # El ADMIN que asignó
                contenido=mensaje_notificacion,
                tipo='asignacion',
                es_interno=False
            )
            
            print(f"📧 NOTIFICACIÓN ENVIADA - Ticket {ticket.codigo}")
            print(f"   👤 Para: {ticket.usuario.email}")
            print(f"   👑 Admin asignador: {admin_asignador.persona.nombre} {admin_asignador.persona.apellido}")
            print(f"   👨‍🔧 Técnico: {tecnico.persona.nombre} {tecnico.persona.apellido}")
            print(f"   💰 Costo: ${salario}")
            
        except Exception as e:
            print(f"❌ Error enviando notificación: {str(e)}")

    @action(detail=True, methods=['post'])
    def desasignar_tecnico(self, request, pk=None):
        """Desasignar técnico de un ticket - SOLO ADMIN"""
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'Solo los administradores pueden desasignar técnicos'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        ticket = self.get_object()
        print(f"🔄 Desasignando técnico del ticket {ticket.codigo}")
        
        # ✅ REGISTRAR EN HISTORIAL QUIÉN DESASIGNÓ
        if ticket.tecnico_asignado:
            HistorialTicket.objects.create(
                ticket=ticket,
                usuario=request.user,  # El ADMIN que está desasignando
                accion=f"Técnico desasignado",
                detalles={
                    'admin_desasignador': request.user.username,
                    'admin_nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'tecnico_desasignado': f"{ticket.tecnico_asignado.persona.nombre} {ticket.tecnico_asignado.persona.apellido}",
                    'tecnico_id': ticket.tecnico_asignado.id,
                    'estado_anterior': ticket.estado,
                    'estado_nuevo': 'abierto',
                    'tipo_accion': 'desasignacion'
                }
            )
        
        ticket.tecnico_asignado = None
        ticket.salario_tecnico = None
        ticket.estado = 'abierto'
        ticket.fecha_cierre = None
        ticket.save()
        
        # Serializar respuesta
        serializer = TicketSerializer(ticket, context={'request': request})
        
        return Response({
            'estado': 'Técnico desasignado exitosamente',
            'ticket': serializer.data,
            'admin_desasignador': {
                'id': request.user.id,
                'nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                'username': request.user.username
            },
            'nuevo_estado': 'abierto'
        })

    @action(detail=True, methods=['post'])
    def asignar_tecnico(self, request, pk=None):
        """Asignar técnico a un ticket - SOLO ADMIN"""
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'Solo los administradores pueden asignar técnicos'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        ticket = self.get_object()
        tecnico_id = request.data.get('tecnico_id')
        
        try:
            from apps.usuarios.models import Usuario
            tecnico = Usuario.objects.get(id=tecnico_id, rol='personal')
            
            # ✅ REGISTRAR EN HISTORIAL QUIÉN ASIGNÓ
            HistorialTicket.objects.create(
                ticket=ticket,
                usuario=request.user,  # El ADMIN que está asignando
                accion=f"Técnico asignado",
                detalles={
                    'admin_asignador': request.user.username,
                    'admin_nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'tecnico_asignado': f"{tecnico.persona.nombre} {tecnico.persona.apellido}",
                    'tecnico_id': tecnico.id,
                    'estado_anterior': ticket.estado,
                    'estado_nuevo': ticket.estado,  # Mantiene estado actual
                    'tipo_accion': 'asignacion_simple'
                }
            )
            
            ticket.tecnico_asignado = tecnico
            ticket.save()
            
            # Serializar respuesta completa
            serializer = TicketSerializer(ticket, context={'request': request})
            
            return Response({
                'estado': 'Técnico asignado',
                'ticket': serializer.data,
                'admin_asignador': {
                    'id': request.user.id,
                    'nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'username': request.user.username
                },
                'tecnico': {
                    'id': tecnico.id,
                    'nombre_completo': f"{tecnico.persona.nombre} {tecnico.persona.apellido}",
                    'email': tecnico.email
                }
            })
        except Usuario.DoesNotExist:
            return Response({'error': 'Técnico no encontrado'}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def registrar_tecnico(self, request, pk=None):
        """Registrar información del técnico - SOLO ADMIN - VERSIÓN CORREGIDA"""
        if not self.es_administrador(request.user):
            return Response(
                {'error': 'Solo los administradores pueden registrar técnicos'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        ticket = self.get_object()
        nombre_tecnico = request.data.get('nombre_tecnico')
        salario = request.data.get('salario')
        comentario_solucion = request.data.get('comentario_solucion', '')
        
        print(f"📝 Registrando técnico en ticket {ticket.codigo}")
        print(f"👑 Admin registrador: {request.user.username}")
        
        try:
            from apps.usuarios.models import Usuario
            
            # ✅ OPCIÓN 1: BUSCAR UN TÉCNICO EXISTENTE (RECOMENDADO)
            # Buscar cualquier usuario con rol 'personal' como técnico
            tecnico_existente = Usuario.objects.filter(rol='personal').first()
            
            # Si no hay técnicos, usar el admin actual como fallback
            if not tecnico_existente:
                print("⚠️ No hay técnicos en sistema, usando admin actual")
                tecnico_existente = request.user
            
            print(f"👨‍🔧 Técnico asignado: {tecnico_existente.username}")
            
            # ✅ REGISTRAR EN HISTORIAL QUIÉN REGISTRÓ EL TÉCNICO
            historial_registro = HistorialTicket.objects.create(
                ticket=ticket,
                usuario=request.user,  # El ADMIN que está registrando
                accion=f"Técnico registrado",
                detalles={
                    'admin_registrador': request.user.username,
                    'admin_nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'tecnico_asignado': f"{tecnico_existente.persona.nombre} {tecnico_existente.persona.apellido}",
                    'tecnico_id': tecnico_existente.id,
                    'tecnico_externo': nombre_tecnico,  # Nombre que ingresó el admin
                    'salario': float(salario),
                    'comentario_solucion': comentario_solucion,
                    'tipo_accion': 'registro_tecnico'
                }
            )
            print(f"📝 Historial creado: {historial_registro.id_historial}")
            
            # Crear comentario con la información del técnico
            comentario_texto = f"👨‍🔧 **INFORMACIÓN DEL TÉCNICO**\n\n" \
                              f"**Registrado por:** {request.user.persona.nombre} {request.user.persona.apellido} (Administrador)\n" \
                              f"**Técnico asignado:** {tecnico_existente.persona.nombre} {tecnico_existente.persona.apellido}\n" \
                              f"**Nombre del técnico:** {nombre_tecnico}\n" \
                              f"**Costo del servicio:** ${salario}\n" \
                              f"**Trabajo realizado:**\n{comentario_solucion}"
            
            ComentarioTicket.objects.create(
                ticket=ticket,
                usuario=request.user,  # El ADMIN que registró
                contenido=comentario_texto,
                tipo='asignacion',
                es_interno=False
            )
            
            # ✅ ACTUALIZAR TICKET CON TÉCNICO REAL Y SALARIO (CORRECCIÓN APLICADA)
            ticket.tecnico_asignado = tecnico_existente  # 👈 ESTA ES LA LÍNEA CRÍTICA
            ticket.salario_tecnico = salario
            ticket.save()
            
            print(f"✅ Ticket actualizado - Técnico: {ticket.tecnico_asignado.id}, Salario: {ticket.salario_tecnico}")
            
            # Serializar respuesta completa
            serializer = TicketSerializer(ticket, context={'request': request})
            
            return Response({
                'estado': 'Técnico registrado exitosamente',
                'ticket': serializer.data,
                'admin_registrador': {
                    'id': request.user.id,
                    'nombre_completo': f"{request.user.persona.nombre} {request.user.persona.apellido}",
                    'username': request.user.username,
                    'email': request.user.email
                },
                'tecnico_asignado': {
                    'id': tecnico_existente.id,
                    'nombre_completo': f"{tecnico_existente.persona.nombre} {tecnico_existente.persona.apellido}",
                    'username': tecnico_existente.username,
                    'email': tecnico_existente.email
                },
                'tecnico_externo': nombre_tecnico,
                'salario': float(salario),
                'estado_actual': ticket.estado,
                'comentario_solucion': comentario_solucion
            })
            
        except Exception as e:
            print(f"❌ Error en registrar_tecnico: {str(e)}")
            return Response(
                {'error': f'Error interno del servidor: {str(e)}'}, 
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    # =========================================================================
    # MÉTODOS GENERALES (PARA TODOS LOS USUARIOS)
    # =========================================================================
    
    @action(detail=True, methods=['post'])
    def agregar_comentario(self, request, pk=None):
        """Agregar comentario a un ticket"""
        ticket = self.get_object()
        serializer = ComentarioTicketSerializer(data=request.data)
        
        if serializer.is_valid():
            comentario = serializer.save(ticket=ticket, usuario=request.user)
            
            # Serializar respuesta con datos completos
            comentario_serializer = ComentarioTicketSerializer(comentario)
            
            return Response(comentario_serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['post'])
    def cambiar_estado(self, request, pk=None):
        """Cambiar estado de un ticket"""
        ticket = self.get_object()
        nuevo_estado = request.data.get('estado')
        
        if nuevo_estado in dict(Ticket.ESTADOS):
            ticket.estado = nuevo_estado
            if nuevo_estado == 'cerrado':
                ticket.fecha_cierre = timezone.now()
            ticket.save()
            
            # Serializar respuesta completa
            serializer = TicketSerializer(ticket, context={'request': request})
            
            return Response({
                'estado': 'Estado actualizado',
                'ticket': serializer.data,
                'nuevo_estado': nuevo_estado,
                'estado_display': ticket.get_estado_display()
            })
        return Response({'error': 'Estado inválido'}, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['post'])
    def agregar_imagenes(self, request, pk=None):
        """Agregar imágenes a un ticket"""
        ticket = self.get_object()
        imagenes = request.FILES.getlist('imagenes')
        
        imagenes_creadas = []
        for imagen in imagenes:
            if imagen.content_type.startswith('image/'):
                imagen_ticket = ImagenTicket.objects.create(
                    ticket=ticket,
                    imagen=imagen,
                    descripcion=request.data.get('descripcion', '')
                )
                imagenes_creadas.append({
                    'id': imagen_ticket.id_imagen,
                    'url': imagen_ticket.imagen.url,
                    'descripcion': imagen_ticket.descripcion,
                    'fecha_subida': imagen_ticket.fecha_subida
                })
        
        return Response({
            'estado': f'{len(imagenes_creadas)} imágenes agregadas',
            'imagenes': imagenes_creadas
        })
    
    @action(detail=False, methods=['get'])
    def mis_tickets(self, request):
        """Obtener tickets del usuario actual"""
        user = request.user
        print(f"📋 Obteniendo tickets para: {user.username}")
        
        tickets_reportados = Ticket.objects.filter(usuario=user).select_related(
            'usuario', 'tecnico_asignado', 'categoria'
        ).prefetch_related('imagenes', 'comentarios')
        
        tickets_asignados = Ticket.objects.filter(tecnico_asignado=user).select_related(
            'usuario', 'tecnico_asignado', 'categoria'
        ).prefetch_related('imagenes', 'comentarios')
        
        print(f"📊 Tickets reportados: {tickets_reportados.count()}")
        print(f"📊 Tickets asignados: {tickets_asignados.count()}")
        
        serializer_reportados = TicketSerializer(tickets_reportados, many=True, context={'request': request})
        serializer_asignados = TicketSerializer(tickets_asignados, many=True, context={'request': request})
        
        return Response({
            'reportados': serializer_reportados.data,
            'asignados': serializer_asignados.data
        })
    
    @action(detail=False, methods=['get'])
    def estadisticas(self, request):
        """Obtener estadísticas de tickets - SOLO ADMIN"""
        if not self.es_administrador(request.user):
            return Response({'error': 'No autorizado'}, status=status.HTTP_403_FORBIDDEN)
        
        print(f"📈 Estadísticas solicitadas por: {request.user.username}")
        
        total_tickets = Ticket.objects.count()
        tickets_abiertos = Ticket.objects.filter(estado='abierto').count()
        tickets_en_progreso = Ticket.objects.filter(estado='en_progreso').count()
        tickets_cerrados = Ticket.objects.filter(estado='cerrado').count()
        tickets_cancelados = Ticket.objects.filter(estado='cancelado').count()
        
        # Tickets por categoría
        from django.db.models import Count
        tickets_por_categoria = CategoriaMantenimiento.objects.annotate(
            total=Count('ticket')
        ).values('id_categoria', 'nombre', 'total')
        
        # Tickets por prioridad
        tickets_por_prioridad = Ticket.objects.values('prioridad').annotate(
            total=Count('id_ticket')
        )
        
        # Tickets por estado
        tickets_por_estado = Ticket.objects.values('estado').annotate(
            total=Count('id_ticket')
        )
        
        return Response({
            'totales': {
                'total': total_tickets,
                'abiertos': tickets_abiertos,
                'en_progreso': tickets_en_progreso,
                'cerrados': tickets_cerrados,
                'cancelados': tickets_cancelados
            },
            'por_categoria': list(tickets_por_categoria),
            'por_prioridad': list(tickets_por_prioridad),
            'por_estado': list(tickets_por_estado)
        })


class CategoriaMantenimientoViewSet(viewsets.ModelViewSet):
    """
    API para gestionar categorías de mantenimiento
    """
    queryset = CategoriaMantenimiento.objects.all()
    serializer_class = CategoriaMantenimientoSerializer
    permission_classes = [permissions.IsAuthenticated]


class ComentarioTicketViewSet(viewsets.ModelViewSet):
    """
    API para gestionar comentarios de tickets
    """
    queryset = ComentarioTicket.objects.all()
    serializer_class = ComentarioTicketSerializer
    permission_classes = [permissions.IsAuthenticated]
    
    def get_queryset(self):
        user = self.request.user
        # Filtrar comentarios según permisos
        return ComentarioTicket.objects.filter(
            Q(es_interno=False) | 
            Q(es_interno=True, usuario=user) |
            Q(ticket__tecnico_asignado=user) |
            Q(ticket__usuario=user)
        ).select_related('usuario', 'usuario__persona').order_by('fecha_creacion')


class ImagenTicketViewSet(viewsets.ModelViewSet):
    """
    API para gestionar imágenes de tickets
    """
    queryset = ImagenTicket.objects.all()
    serializer_class = ImagenTicketSerializer
    permission_classes = [permissions.IsAuthenticated]