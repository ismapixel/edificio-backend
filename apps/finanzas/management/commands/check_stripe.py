from django.core.management.base import BaseCommand

try:
    # Python 3.8+
    from importlib.metadata import version, PackageNotFoundError
except Exception:
    # Fallback: try pkg_resources (setuptools) to get the installed version
    try:
        from pkg_resources import get_distribution, DistributionNotFound

        def version(pkg_name):
            try:
                return get_distribution(pkg_name).version
            except DistributionNotFound:
                raise PackageNotFoundError()

        class PackageNotFoundError(Exception):
            pass
    except Exception:
        # As a last resort, provide a stub that always raises so callers handle it
        def version(pkg_name):
            raise PackageNotFoundError()

        class PackageNotFoundError(Exception):
            pass


class Command(BaseCommand):
    help = "Comprueba la instalación de stripe y muestra la versión instalada"

    def handle(self, *args, **options):
        # 1) intentar obtener la versión desde importlib.metadata
        try:
            v = version('stripe')
            self.stdout.write(self.style.SUCCESS(f"stripe version (importlib.metadata): {v}"))
        except PackageNotFoundError:
            self.stdout.write(self.style.ERROR("Paquete 'stripe' no encontrado por importlib.metadata"))
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f"No se pudo leer la versión con importlib.metadata: {exc}"))

        # 2) intentar importar el módulo y leer atributos conocidos
        try:
            import stripe

            # stripe puede no exponer __version__; usar _version como fallback
            v_mod = getattr(stripe, '__version__', None) or getattr(stripe, '_version', None)
            if v_mod:
                self.stdout.write(self.style.SUCCESS(f"stripe version (stripe module): {v_mod}"))
            else:
                self.stdout.write(self.style.WARNING("El módulo 'stripe' está instalado pero no expone '__version__' ni '_version'."))
        except Exception as exc:
            self.stdout.write(self.style.ERROR(f"Error al importar 'stripe': {exc}"))
