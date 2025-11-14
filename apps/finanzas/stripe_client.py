"""Centraliza la inicialización y detección segura del cliente Stripe.

Proporciona funciones ligeras que las otras partes del módulo pueden llamar
sin depender de importar/ajustar stripe en múltiples sitios.
"""
from django.conf import settings
import importlib
import logging


def get_stripe_or_none():
    """Intentar importar stripe y configurar la api_key desde settings.

    Devuelve el módulo `stripe` si está disponible, o None si no está
    instalado. No lanza si falta el paquete.
    """
    try:
        stripe = importlib.import_module('stripe')
    except Exception:
        return None

    api_key = getattr(settings, 'STRIPE_SECRET_KEY', None)
    if api_key:
        try:
            stripe.api_key = api_key
        except Exception:
            logging.exception('No se pudo asignar stripe.api_key')
    return stripe


def get_stripe():
    """Como get_stripe_or_none(), pero lanza RuntimeError si stripe no está.
    Útil cuando la llamada requiere obligatoriamente el SDK.
    """
    s = get_stripe_or_none()
    if s is None:
        raise RuntimeError('stripe library not installed')
    return s


def version():
    """Intentar obtener versión conocida del paquete stripe, si existe."""
    try:
        mod = importlib.import_module('stripe')
        return getattr(mod, '__version__', None) or getattr(mod, '_version', None)
    except Exception:
        return None
