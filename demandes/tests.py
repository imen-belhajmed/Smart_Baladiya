import hashlib
from datetime import timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import DemandeAdministrative, Notification

User = get_user_model()
PDF = b"%PDF-1.4 document officiel"


class DemandesTests(TestCase):
    def setUp(self):
        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)

        self.citoyen = User.objects.create_user('citoyen', password='x', role='citoyen')
        self.autre = User.objects.create_user('autre', password='x', role='citoyen')
        self.agent = User.objects.create_user('agent', password='x', role='agent')

    def demande(self, **kw):
        kw.setdefault('type_document', 'residence')
        return DemandeAdministrative.objects.create(citoyen=self.citoyen, **kw)

    # ---------- CRUD citoyen
    def test_creation_estime_delai_et_notifie(self):
        self.client.force_login(self.citoyen)
        r = self.client.post(
            reverse('demandes:creer'),
            {
                'type_document': 'extrait_naissance',
                'motif': 'x',
                'piece_jointe': SimpleUploadedFile(
                    'justificatif.pdf',
                    PDF,
                    content_type='application/pdf',
                ),
            },
        )
        d = DemandeAdministrative.objects.get()
        self.assertRedirects(r, reverse('demandes:detail', args=[d.pk]))
        self.assertGreaterEqual(d.delai_estime_heures, 1)
        self.assertIsNotNone(d.date_prevue)
        self.assertTrue(Notification.objects.filter(destinataire=self.citoyen).exists())
        self.assertTrue(Notification.objects.filter(destinataire=self.agent).exists())

    def test_creation_requires_justificatif(self):
        self.client.force_login(self.citoyen)

        response = self.client.post(
            reverse('demandes:creer'),
            {'type_document': 'extrait_naissance', 'motif': 'x'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].has_error('piece_jointe'))
        self.assertFalse(DemandeAdministrative.objects.exists())

    def test_citoyen_ne_voit_que_ses_demandes(self):
        mine = self.demande(motif='la mienne')
        DemandeAdministrative.objects.create(citoyen=self.autre, type_document='autre', motif='autre')
        self.client.force_login(self.citoyen)
        r = self.client.get(reverse('demandes:liste'))
        self.assertEqual(list(r.context['demandes']), [mine])
        other = DemandeAdministrative.objects.get(citoyen=self.autre)
        self.assertEqual(self.client.get(reverse('demandes:detail', args=[other.pk])).status_code, 403)

    def test_piece_jointe_download_is_limited_to_owner_and_agents(self):
        demande = self.demande(
            piece_jointe=SimpleUploadedFile(
                'justificatif.pdf',
                PDF,
                content_type='application/pdf',
            ),
        )
        url = reverse('demandes:piece_jointe', args=[demande.pk])

        self.client.force_login(self.citoyen)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        response.close()

        self.client.force_login(self.autre)
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(self.agent)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_modifier_et_annuler_seulement_en_attente(self):
        d = self.demande()
        self.client.force_login(self.citoyen)
        self.assertEqual(self.client.get(reverse('demandes:modifier', args=[d.pk])).status_code, 200)
        self.client.post(reverse('demandes:annuler', args=[d.pk]))
        d.refresh_from_db()
        self.assertEqual(d.statut, 'annulee')
        d2 = self.demande(statut='validee')
        self.client.post(reverse('demandes:annuler', args=[d2.pk]))
        d2.refresh_from_db()
        self.assertEqual(d2.statut, 'validee')
        self.assertRedirects(self.client.get(reverse('demandes:modifier', args=[d2.pk])), reverse('demandes:liste'))

    # ---------- Agent
    # ---------- Séparation des acteurs
    def test_citoyen_ne_peut_pas_entrer_dans_l_espace_agent(self):
        d = self.demande()
        accueil = reverse('demandes:accueil')
        self.client.force_login(self.citoyen)
        for nom, args in [('tableau_agent', []), ('traiter_demande', [d.pk]), ('supprimer', [d.pk])]:
            self.assertRedirects(self.client.get(reverse(f'demandes:{nom}', args=args)), accueil)
        self.assertTrue(DemandeAdministrative.objects.filter(pk=d.pk).exists())
        r = self.client.get(accueil)
        self.assertContains(r, 'Mes demandes')
        self.assertNotContains(r, 'Espace agent')

    def test_agent_ne_peut_pas_entrer_dans_l_espace_citoyen(self):
        d = self.demande()
        accueil = reverse('demandes:accueil')
        self.client.force_login(self.agent)
        for nom, args in [('liste', []), ('creer', []), ('modifier', [d.pk])]:
            self.assertRedirects(self.client.get(reverse(f'demandes:{nom}', args=args)), accueil)
        self.client.post(reverse('demandes:annuler', args=[d.pk]))
        d.refresh_from_db()
        self.assertEqual(d.statut, 'en_attente')
        r = self.client.get(accueil)
        self.assertContains(r, 'Espace agent')
        self.assertNotContains(r, 'Nouvelle demande')
        self.assertNotContains(r, 'Mes demandes')
        self.assertEqual(self.client.get(reverse('demandes:tableau_agent')).status_code, 200)

    def test_roles_metiers_non_concernes_ne_peuvent_pas_entrer_dans_demandes(self):
        for role in (
            User.Role.COMMERCANT,
            User.Role.CONTROLEUR,
            User.Role.MODERATEUR,
            User.Role.COLLECTE,
        ):
            with self.subTest(role=role):
                account = User.objects.create_user(
                    username=f'role-{role}',
                    password='x',
                    role=role,
                )
                self.client.force_login(account)
                response = self.client.get(reverse('demandes:accueil'))
                self.assertRedirects(response, reverse('accounts:dashboard'))
                response = self.client.get(reverse('demandes:liste'))
                self.assertRedirects(response, reverse('accounts:dashboard'))

    def test_visiteur_non_connecte(self):
        self.assertEqual(self.client.get(reverse('demandes:accueil')).status_code, 302)
        self.assertEqual(self.client.get(reverse('demandes:liste')).status_code, 302)
        self.assertEqual(self.client.get(reverse('demandes:verifier')).status_code, 200)

    def test_validation_exige_un_document(self):
        d = self.demande()
        self.client.force_login(self.agent)
        r = self.client.post(reverse('demandes:traiter_demande', args=[d.pk]), {'statut': 'validee'})
        self.assertEqual(r.status_code, 200)
        d.refresh_from_db()
        self.assertEqual(d.statut, 'en_attente')

    def test_agent_peut_rejeter_une_demande_et_notifier_le_citoyen(self):
        demande = self.demande()
        self.client.force_login(self.agent)

        response = self.client.post(
            reverse('demandes:traiter_demande', args=[demande.pk]),
            {'statut': 'rejetee', 'commentaire_agent': 'Pièce manquante.'},
        )

        self.assertRedirects(response, reverse('demandes:tableau_agent'))
        demande.refresh_from_db()
        self.assertEqual(demande.statut, 'rejetee')
        self.assertEqual(demande.commentaire_agent, 'Pièce manquante.')
        self.assertTrue(
            Notification.objects.filter(
                destinataire=self.citoyen,
                message__contains='Rejetée',
            ).exists()
        )

    def test_document_delivre_ne_peut_pas_etre_telecharge_avant_validation(self):
        demande = self.demande(
            statut='en_cours',
            document_delivre=SimpleUploadedFile(
                'acte.pdf',
                PDF,
                content_type='application/pdf',
            ),
        )
        self.client.force_login(self.citoyen)

        response = self.client.get(
            reverse('demandes:telecharger', args=[demande.pk]),
        )

        self.assertEqual(response.status_code, 404)

    def valider(self, d):
        self.client.force_login(self.agent)
        self.client.post(reverse('demandes:traiter_demande', args=[d.pk]), {
            'statut': 'validee', 'commentaire_agent': 'ok',
            'document_delivre': SimpleUploadedFile('acte.pdf', PDF)})
        d.refresh_from_db()

    def test_validation_empreinte_notification_telechargement(self):
        d = self.demande()
        avant = Notification.objects.filter(destinataire=self.citoyen).count()
        self.valider(d)
        self.assertEqual(d.statut, 'validee')
        self.assertEqual(d.empreinte_document, hashlib.sha256(PDF).hexdigest())
        self.assertEqual(d.agent_traitant, self.agent)
        self.assertEqual(Notification.objects.filter(destinataire=self.citoyen).count(), avant + 1)
        self.client.force_login(self.citoyen)
        response = self.client.get(reverse('demandes:telecharger', args=[d.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()
        self.client.force_login(self.autre)
        self.assertEqual(self.client.get(reverse('demandes:telecharger', args=[d.pk])).status_code, 403)

    def test_citoyen_ne_peut_pas_supprimer(self):
        d = self.demande()
        self.client.force_login(self.citoyen)
        self.client.post(reverse('demandes:supprimer', args=[d.pk]))
        self.assertTrue(DemandeAdministrative.objects.filter(pk=d.pk).exists())

    def test_suppression_par_agent(self):
        d = self.demande()
        self.client.force_login(self.agent)
        self.client.post(reverse('demandes:supprimer', args=[d.pk]))
        self.assertFalse(DemandeAdministrative.objects.filter(pk=d.pk).exists())

    # ---------- Vérification d'authenticité (publique)
    def test_verification_authenticite(self):
        d = self.demande()
        self.valider(d)
        self.client.logout()
        url = reverse('demandes:verifier')
        r = self.client.post(url, {'code': d.empreinte_verification, 'document': SimpleUploadedFile('a.pdf', PDF)})
        self.assertEqual(r.context['resultat'], 'authentique')
        r = self.client.post(url, {'code': d.empreinte_verification, 'document': SimpleUploadedFile('a.pdf', PDF + b'x')})
        self.assertEqual(r.context['resultat'], 'modifie')
        r = self.client.post(url, {'code': '00000000-0000-0000-0000-000000000000'})
        self.assertEqual(r.context['resultat'], 'inconnu')
        r = self.client.get(url, {'code': d.empreinte_verification})
        self.assertEqual(r.context['resultat'], 'trouve')
        self.assertNotContains(r, self.citoyen.username)  # nom masqué

    # ---------- Délais intelligents & retards
    def test_delai_appris_de_l_historique_et_de_la_charge(self):
        base = services.estimer_delai_heures('legalisation')
        for _ in range(4):
            x = self.demande(type_document='legalisation', statut='validee')
            DemandeAdministrative.objects.filter(pk=x.pk).update(date_creation=timezone.now() - timedelta(hours=11))
        self.assertGreater(services.estimer_delai_heures('legalisation'), base)
        for _ in range(12):
            self.demande(type_document='autre')
        self.assertGreater(services.estimer_delai_heures('autre'), services.DELAIS_BASE_HEURES['autre'])

    def test_estimation_utilise_une_mediane_robuste_aux_delais_extremes(self):
        maintenant = timezone.now()
        for heures in (2, 3, 100):
            demande = self.demande(
                type_document='legalisation',
                statut='validee',
            )
            DemandeAdministrative.objects.filter(pk=demande.pk).update(
                date_creation=maintenant - timedelta(hours=heures),
                date_mise_a_jour=maintenant,
            )

        self.assertEqual(services.estimer_delai_heures('legalisation'), 2)

    def test_charge_est_ajustee_selon_le_nombre_d_agents_actifs(self):
        for _ in range(6):
            self.demande(type_document='autre')

        avec_un_agent = services.estimer_delai_heures('autre')
        User.objects.create_user('second-agent', password='x', role='agent')
        avec_deux_agents = services.estimer_delai_heures('autre')

        self.assertEqual(
            avec_un_agent,
            services.DELAIS_BASE_HEURES['autre'] + 2,
        )
        self.assertEqual(
            avec_deux_agents,
            services.DELAIS_BASE_HEURES['autre'] + 1,
        )

    def test_retard_notifie_une_seule_fois(self):
        d = self.demande()
        DemandeAdministrative.objects.filter(pk=d.pk).update(date_prevue=timezone.now() - timedelta(hours=1))
        self.assertEqual(services.notifier_retards(), 1)
        self.assertEqual(services.notifier_retards(), 0)
        self.assertTrue(Notification.objects.filter(destinataire=self.citoyen, message__startswith='Retard').exists())
        self.client.force_login(self.citoyen)
        self.assertContains(self.client.get(reverse('demandes:detail', args=[d.pk])), 'dépasse le délai')

    def test_notifications_marquees_lues(self):
        self.demande()
        self.client.force_login(self.citoyen)
        non_lues = self.citoyen.notifications_demandes.filter(lue=False).count()
        self.assertGreater(non_lues, 0)
        self.assertContains(self.client.get(reverse('demandes:accueil')), f'>{non_lues}</span>')
        response = self.client.get(reverse('demandes:notifications'))
        self.assertContains(response, 'class="dm-notifications"')
        self.assertContains(response, 'class="card dm-notif non-lue"')
        self.assertEqual(self.citoyen.notifications_demandes.filter(lue=False).count(), 0)
