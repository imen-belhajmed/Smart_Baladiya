from django.test import RequestFactory
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from .admin import CustomUserAdmin, smart_admin_site
from .forms import RegistrationForm


class SignupRoleRequestTests(TestCase):
    def test_home_role_picker_lists_public_roles_but_not_administrator(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, '<select id="home-role" name="requested_role">')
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

    def test_signup_stores_requested_role_without_granting_it(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "username": "new-agent",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "requested_role": "agent",
            },
        )

        self.assertRedirects(response, reverse("accounts:dashboard"))
        user = get_user_model().objects.get(username="new-agent")
        self.assertEqual(user.role, get_user_model().Role.CITOYEN)
        self.assertEqual(user.requested_role, get_user_model().Role.AGENT)
        self.assertFalse(user.is_staff)

    def test_signup_can_request_merchant_role_without_granting_it(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "username": "new-merchant",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "requested_role": "commercant",
            },
        )

        self.assertRedirects(response, reverse("accounts:dashboard"))
        user = get_user_model().objects.get(username="new-merchant")
        self.assertEqual(user.role, get_user_model().Role.CITOYEN)
        self.assertEqual(user.requested_role, get_user_model().Role.COMMERCANT)

    def test_signup_rejects_administrator_role(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "username": "attempted-admin",
                "password1": "Strong-Passphrase-2026!",
                "password2": "Strong-Passphrase-2026!",
                "requested_role": "admin",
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
            {"requested_role": "controleur"},
        )

        self.assertEqual(
            response.context["form"]["requested_role"].value(),
            "controleur",
        )

    def test_admin_approval_applies_requested_role_and_clears_request(self):
        user = get_user_model().objects.create_user(
            username="pending-agent",
            password="Strong-Passphrase-2026!",
            requested_role=get_user_model().Role.AGENT,
        )
        user.role = get_user_model().Role.AGENT
        user_admin = CustomUserAdmin(get_user_model(), smart_admin_site)

        user_admin.save_model(RequestFactory().post("/admin/"), user, None, True)
        user.refresh_from_db()

        self.assertEqual(user.role, get_user_model().Role.AGENT)
        self.assertEqual(user.requested_role, "")
        self.assertTrue(user.is_staff)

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

    def test_only_administrators_can_manage_role_requests(self):
        response = self.client.get(reverse("accounts:role-management"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

        admin = get_user_model().objects.create_user(
            username="platform-admin",
            password="Strong-Passphrase-2026!",
            role=get_user_model().Role.ADMIN,
        )
        self.client.force_login(admin)
        self.assertEqual(
            self.client.get(reverse("accounts:role-management")).status_code,
            200,
        )

    def test_approval_applies_requested_role_and_removes_stale_staff_access(self):
        user_model = get_user_model()
        admin = user_model.objects.create_user(
            username="platform-admin",
            password="Strong-Passphrase-2026!",
            role=user_model.Role.ADMIN,
        )
        applicant = user_model.objects.create_user(
            username="pending-moderator",
            password="Strong-Passphrase-2026!",
            role=user_model.Role.AGENT,
            requested_role=user_model.Role.MODERATEUR,
        )
        self.assertTrue(applicant.is_staff)
        self.client.force_login(admin)

        response = self.client.post(
            reverse("accounts:review-role-request", args=[applicant.pk]),
            {"action": "approve"},
        )

        self.assertRedirects(response, reverse("accounts:role-management"))
        applicant.refresh_from_db()
        self.assertEqual(applicant.role, user_model.Role.MODERATEUR)
        self.assertEqual(applicant.requested_role, "")
        self.assertFalse(applicant.is_staff)

    def test_non_superuser_cannot_change_administrator_accounts(self):
        user_model = get_user_model()
        admin = user_model.objects.create_user(
            username="platform-admin",
            password="Strong-Passphrase-2026!",
            role=user_model.Role.ADMIN,
        )
        protected_admin = user_model.objects.create_user(
            username="another-admin",
            password="Strong-Passphrase-2026!",
            role=user_model.Role.ADMIN,
            requested_role=user_model.Role.AGENT,
        )
        self.client.force_login(admin)

        response = self.client.post(
            reverse("accounts:review-role-request", args=[protected_admin.pk]),
            {"action": "approve"},
        )

        self.assertEqual(response.status_code, 403)
        protected_admin.refresh_from_db()
        self.assertEqual(protected_admin.role, user_model.Role.ADMIN)
        self.assertEqual(protected_admin.requested_role, user_model.Role.AGENT)
