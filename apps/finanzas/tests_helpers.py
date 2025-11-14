from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.finanzas import utils as fin_utils
from apps.usuarios.models import Persona


class UserHelperTests(TestCase):
    def test_get_user_display_name_with_persona(self):
        User = get_user_model()
        persona = Persona.objects.create(nombre='Ana', apellido='Perez', ci='ci_0001', email='ana@example.com')
        user = User.objects.create_user(username='ana', email='ana@example.com', password='pass1234', persona=persona)
        name = fin_utils.get_user_display_name(user)
        self.assertIn('Ana', name)
        self.assertIn('Perez', name)

    def test_get_user_display_name_with_get_full_name(self):
        class Dummy:
            def __init__(self):
                self.username = 'jdoe'
                self.email = 'jdoe@example.com'
            def get_full_name(self):
                return 'John Doe'

        dummy = Dummy()
        name = fin_utils.get_user_display_name(dummy)
        self.assertEqual(name, 'John Doe')

    def test_get_user_display_name_fallbacks(self):
        class Dummy2:
            def __init__(self):
                self.username = 'u1'
                self.email = 'u1@example.com'

        dummy = Dummy2()
        name = fin_utils.get_user_display_name(dummy)
        self.assertEqual(name, 'u1')

    def test_get_user_email_preferences(self):
        User = get_user_model()
        persona = Persona.objects.create(nombre='Luis', apellido='Gomez', ci='ci_0002', email='luis.persona@example.com')
        user = User.objects.create_user(username='luis', email='luis.user@example.com', password='pass1234', persona=persona)
        # user.email should be preferred
        self.assertEqual(fin_utils.get_user_email(user), 'luis.user@example.com')
        # dummy with persona-like attribute
        class Dummy3:
            def __init__(self):
                self.persona = persona
        dummy = Dummy3()
        self.assertEqual(fin_utils.get_user_email(dummy), 'luis.persona@example.com')
