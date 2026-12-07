from django.test import RequestFactory
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from .admin import CustomUserAdmin, smart_admin_site
from .forms import RegistrationForm


class SignupRoleRegistrationTests(TestCase):
    def test_home_role_picker_lists_public_roles_but_not_administrator(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, '<select id="home-role" name="role">')
        self.assertContains(response, '<option value="commercant">Commerçant</option>')
        self.assertContains(response, '<option value="controleur">Contrôleur de marché</option>')
        self.assertContains(response, '<option value="collecte">Agent de collecte</option>')
        self.assertNotContains(response, '<option value="admin">')

    def test_navigation_lists_six_modules_for_visitors_and_signed_in_users(self):
        module_urls = (
            reverse("demandes:accueil"),
            reverse("marches:list"),
            reverse("incidents:list"),
            reverse("forum:dashboard"),
            reverse("actualites:list"),
            reverse("collecte:route_list"),
        )

        responses = [self.client.get(reverse("home"))]
        user = get_user_model().objects.create_user(
            username="navigation-user",
            password="Strong-Passphrase-2026!",
        )
        self.client.force_login(user)
        responses.append(self.client.get(reverse("accounts:dashboard")))

        for response in responses:
            for module_url in module_urls:
                self.assertContains(response, f'href="{module_url}"')

    def test_signup_activates_agent_role_immediately(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "username": "new-agent",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "role": "agent",
            },
        )

        self.assertRedirects(response, reverse("accounts:dashboard"))
        user = get_user_model().objects.get(username="new-agent")
        self.assertEqual(user.role, get_user_model().Role.AGENT)
        self.assertTrue(user.is_staff)
        agent_workspace = self.client.get(reverse("demandes:accueil"))
        self.assertEqual(agent_workspace.status_code, 200)
        self.assertContains(agent_workspace, "Espace agent")

    def test_signup_activates_each_public_actor_role_without_approval(self):
        user_model = get_user_model()
        for index, (role, _) in enumerate(user_model.PUBLIC_ROLE_CHOICES):
            with self.subTest(role=role):
                self.client.logout()
                response = self.client.post(
                    reverse("accounts:signup"),
                    {
                        "username": f"actor-{index}",
                        "password1": "Strong-Passphrase-2026!",
                        "password2": "Strong-Passphrase-2026!",
                        "role": role,
                    },
                )

                self.assertRedirects(response, reverse("accounts:dashboard"))
                user = user_model.objects.get(username=f"actor-{index}")
                self.assertEqual(user.role, role)
                self.assertEqual(user.is_staff, role == user_model.Role.AGENT)

    def test_signup_rejects_administrator_role(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "username": "attempted-admin",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "role": "admin",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            get_user_model().objects.filter(username="attempted-admin").exists()
        )

    def test_signup_rejects_malformed_telephone(self):
        form = RegistrationForm(
            {
                "username": "phone-check",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "telephone": "not a phone",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("telephone", form.errors)

    def test_signup_accepts_international_telephone_format(self):
        form = RegistrationForm(
            {
                "username": "phone-check",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "telephone": "+216 12 345 678",
            }
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_home_role_choice_prefills_signup(self):
        response = self.client.get(
            reverse("accounts:signup"),
            {"role": "controleur"},
        )

        self.assertEqual(
            response.context["form"]["role"].value(),
            "controleur",
        )

    def test_admin_role_change_removes_staff_access_when_role_is_demoted(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username="former-agent",
            password="Strong-Passphrase-2026!",
            role=user_model.Role.AGENT,
        )
        user.role = user_model.Role.MODERATEUR
        user_admin = CustomUserAdmin(user_model, smart_admin_site)

        user_admin.save_model(RequestFactory().post("/admin/"), user, None, True)

        user.refresh_from_db()
        self.assertFalse(user.is_staff)

    def test_role_dashboard_only_lists_modules_for_the_active_role(self):
        user = get_user_model().objects.create_user(
            username="collector",
            password="Strong-Passphrase-2026!",
            role=get_user_model().Role.COLLECTE,
        )
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Collecte des déchets")
        self.assertNotContains(response, "Demandes administratives")
        self.assertNotContains(response, "Forum & événements")
        self.assertNotContains(response, "File de modération")

    def test_moderator_dashboard_lists_the_moderation_queue(self):
        user = get_user_model().objects.create_user(
            username="forum-moderator",
            password="Strong-Passphrase-2026!",
            role=get_user_model().Role.MODERATEUR,
        )
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "File de modération")
        self.assertContains(response, reverse("forum:moderation-queue"))

    def test_authenticated_home_redirects_to_the_role_workspace(self):
        user = get_user_model().objects.create_user(
            username="citizen",
            password="Strong-Passphrase-2026!",
        )
        self.client.force_login(user)

        self.assertRedirects(
            self.client.get(reverse("home")),
            reverse("accounts:dashboard"),
        )

    def test_namespaced_login_redirects_to_role_workspace(self):
        get_user_model().objects.create_user(
            username="workspace-login",
            password="Strong-Passphrase-2026!",
        )

        response = self.client.post(
            reverse("accounts:login"),
            {
                "username": "workspace-login",
                "password": "Strong-Passphrase-2026!",
            },
        )

        self.assertRedirects(response, reverse("accounts:dashboard"))

    def test_superuser_is_presented_as_administrator(self):
        user = get_user_model().objects.create_superuser(
            username="root",
            password="Strong-Passphrase-2026!",
            email="root@example.test",
        )

        self.assertEqual(user.get_role_display(), "Administrateur")
        self.assertTrue(user.est_administrateur)

    def test_only_administrators_can_view_account_roles(self):
        response = self.client.get(reverse("accounts:role-management"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

        admin = get_user_model().objects.create_user(
            username="platform-admin",
            password="Strong-Passphrase-2026!",
            role=get_user_model().Role.ADMIN,
        )
        self.client.force_login(admin)
        response = self.client.get(reverse("accounts:role-management"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Comptes et rôles")
        self.assertNotContains(response, "demande de rôle en attente")
