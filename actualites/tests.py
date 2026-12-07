from datetime import timedelta
import os
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from .forms import AlerteForm, TAILLE_MAX_FICHIER
from .models import Alerte

User = get_user_model()

CARACTERISTIQUES_MIN = {
    'type_alerte': 'circulation',
    'attr_circulation_nature': 'ralentissement',
    'attr_circulation_voie': 'Avenue de la République',
}


class AlerteModelTests(TestCase):
    def setUp(self):
        self.agent = User.objects.create_user(
            username='agent_test',
            password='Password123!',
            role=User.Role.AGENT,
        )

    def test_creer_alerte_modele(self):
        expiration = timezone.now() + timedelta(days=2)
        alerte = Alerte.objects.create(
            titre="Alerte Canicule",
            contenu="Consignes d'hydratation et vigilance météo pour tous les citoyens.",
            niveau_urgence=Alerte.Urgence.CRITIQUE,
            date_expiration=expiration,
            auteur=self.agent,
        )
        self.assertEqual(alerte.titre, "Alerte Canicule")
        self.assertEqual(alerte.niveau_urgence, Alerte.Urgence.CRITIQUE)
        self.assertTrue(alerte.est_active)
        self.assertFalse(alerte.est_expiree)
        self.assertEqual(alerte.badge_classe, "badge-critique")
        self.assertIn("Alerte Canicule", str(alerte))
        self.assertIn("Critique", str(alerte))

    def test_alerte_expiree(self):
        passe = timezone.now() - timedelta(days=1)
        alerte = Alerte.objects.create(
            titre="Travaux passés",
            contenu="Les travaux de voirie sont terminés.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=passe,
            auteur=self.agent,
        )
        self.assertFalse(alerte.est_active)
        self.assertTrue(alerte.est_expiree)
        self.assertEqual(alerte.badge_classe, "badge-faible")


class AlerteFormTests(TestCase):
    def setUp(self):
        self.agent = User.objects.create_user(
            username='agent_form',
            password='Password123!',
            role=User.Role.AGENT,
        )

    def test_formulaire_valide_sans_fichier(self):
        future_date = timezone.now() + timedelta(days=3)
        data = {
            'titre': "Coupure d'eau programmée",
            'contenu': "Une coupure d'eau aura lieu dans le secteur nord entre 14h et 18h.",
            'niveau_urgence': Alerte.Urgence.MOYENNE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
        }
        data.update(CARACTERISTIQUES_MIN)
        form = AlerteForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_date_expiration_dans_le_passe(self):
        passe = timezone.now() - timedelta(days=1)
        data = {
            'titre': "Avis météo",
            'contenu': "Consignes de sécurité suite à tempête.",
            'niveau_urgence': Alerte.Urgence.ELEVEE,
            'date_expiration': passe.strftime('%Y-%m-%dT%H:%M'),
        }
        form = AlerteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('date_expiration', form.errors)
        self.assertIn("ultérieure", form.errors['date_expiration'][0])

    def test_titre_trop_court(self):
        future_date = timezone.now() + timedelta(days=1)
        data = {
            'titre': "Test",
            'contenu': "Consignes de sécurité détaillées pour le quartier.",
            'niveau_urgence': Alerte.Urgence.FAIBLE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
        }
        form = AlerteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('titre', form.errors)

    def test_piece_jointe_valide(self):
        future_date = timezone.now() + timedelta(days=2)
        pdf_file = SimpleUploadedFile("arrete_municipal.pdf", b"%PDF-1.4 test document content", content_type="application/pdf")
        data = {
            'titre': "Arrêté de circulation",
            'contenu': "Veuillez trouver ci-joint l'arrêté municipal relatif à la circulation.",
            'niveau_urgence': Alerte.Urgence.ELEVEE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
        }
        data.update(CARACTERISTIQUES_MIN)
        file_data = {'piece_jointe': pdf_file}
        form = AlerteForm(data=data, files=file_data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_piece_jointe_extension_invalide(self):
        future_date = timezone.now() + timedelta(days=2)
        script_file = SimpleUploadedFile("script_malveillant.exe", b"binarycontent", content_type="application/octet-stream")
        data = {
            'titre': "Arrêté de circulation",
            'contenu': "Veuillez trouver ci-joint l'arrêté municipal relatif aux travaux.",
            'niveau_urgence': Alerte.Urgence.MOYENNE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
        }
        file_data = {'piece_jointe': script_file}
        form = AlerteForm(data=data, files=file_data)
        self.assertFalse(form.is_valid())
        self.assertIn('piece_jointe', form.errors)
        self.assertIn("n'est pas autorisé", form.errors['piece_jointe'][0])

    def test_piece_jointe_taille_excessive(self):
        future_date = timezone.now() + timedelta(days=2)
        large_content = b"0" * (TAILLE_MAX_FICHIER + 1024)
        large_file = SimpleUploadedFile("gros_fichier.pdf", large_content, content_type="application/pdf")
        data = {
            'titre': "Grand plan communal",
            'contenu': "Veuillez trouver ci-joint le plan d'urbanisme grand format.",
            'niveau_urgence': Alerte.Urgence.FAIBLE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
        }
        file_data = {'piece_jointe': large_file}
        form = AlerteForm(data=data, files=file_data)
        self.assertFalse(form.is_valid())
        self.assertIn('piece_jointe', form.errors)
        self.assertIn("trop volumineux", form.errors['piece_jointe'][0])

    def test_piece_jointe_suppression_et_remplacement_simultanes(self):
        """Vérifie qu'on peut cocher 'effacer' et envoyer un nouveau fichier sans erreur de contradiction."""
        future_date = timezone.now() + timedelta(days=2)
        new_pdf = SimpleUploadedFile("nouveau_document.pdf", b"%PDF-1.4 nouveau contenu", content_type="application/pdf")
        data = {
            'titre': "Arrêté mis à jour",
            'contenu': "Nouvelle version de l'arrêté municipal.",
            'niveau_urgence': Alerte.Urgence.MOYENNE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
            'piece_jointe-clear': 'on',  # Case supprimer cochée
        }
        data.update(CARACTERISTIQUES_MIN)
        file_data = {'piece_jointe': new_pdf}  # Nouveau fichier téléversé simultanément
        form = AlerteForm(data=data, files=file_data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['piece_jointe'], new_pdf)

    def test_piece_jointe_suppression_seule(self):
        """Vérifie que cocher 'effacer' sans nouveau fichier supprime la pièce jointe."""
        future_date = timezone.now() + timedelta(days=2)
        data = {
            'titre': "Arrêté sans document",
            'contenu': "L'arrêté ne comporte plus de document joint.",
            'niveau_urgence': Alerte.Urgence.MOYENNE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
            'piece_jointe-clear': 'on',
        }
        data.update(CARACTERISTIQUES_MIN)
        form = AlerteForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data['piece_jointe'])


class AlerteViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.citoyen = User.objects.create_user(
            username='citoyen_normal',
            password='Password123!',
            role=User.Role.CITOYEN,
        )
        self.agent = User.objects.create_user(
            username='agent_officiel',
            password='Password123!',
            role=User.Role.AGENT,
        )
        # Note: agent.save() automatically sets is_staff = True for agents

    def test_acces_anonyme_creer_alerte_redirige(self):
        url = reverse('actualites:creer_alerte')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)

    def test_acces_citoyen_bloque_creer_alerte(self):
        self.client.login(username='citoyen_normal', password='Password123!')
        url = reverse('actualites:creer_alerte')
        response = self.client.get(url)
        # Non-staff user redirected by @staff_member_required
        self.assertEqual(response.status_code, 302)

    def test_staff_non_agent_bloque_creer_alerte(self):
        user_staff = User.objects.create_user(
            username='staff_non_agent',
            password='Password123!',
            role=User.Role.CITOYEN,
            is_staff=True,
        )
        self.client.login(username='staff_non_agent', password='Password123!')
        url = reverse('actualites:creer_alerte')
        response = self.client.get(url, follow=True)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "Accès refusé")

    def test_acces_agent_autorise_creer_alerte_get(self):
        self.client.login(username='agent_officiel', password='Password123!')
        url = reverse('actualites:creer_alerte')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/creer_alerte.html')
        self.assertContains(response, "Publier une alerte")
        self.assertContains(response, 'enctype="multipart/form-data"')

    def test_publication_alerte_agent_post(self):
        self.client.login(username='agent_officiel', password='Password123!')
        url = reverse('actualites:creer_alerte')
        future_date = timezone.now() + timedelta(days=5)
        pdf = SimpleUploadedFile("avis_alerte.pdf", b"%PDF-1.4 test document content", content_type="application/pdf")

        data = {
            'titre': "Avis de tempête et vents violents",
            'contenu': "Des rafales de vent dépassant les 90 km/h sont prévues dans la commune.",
            'niveau_urgence': Alerte.Urgence.CRITIQUE,
            'date_expiration': future_date.strftime('%Y-%m-%dT%H:%M'),
            'type_alerte': 'meteo',
            'attr_meteo_phenomene': 'tempete',
            'attr_meteo_degre': 'rouge',
            'attr_meteo_vent_kmh': '90',
            'mode_localisation': 'numerique',
            'latitude': '36.806500',
            'longitude': '10.181500',
            'piece_jointe': pdf,
        }
        response = self.client.post(url, data=data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/detail_alerte.html')
        self.assertContains(response, "Avis de tempête et vents violents")
        self.assertContains(response, "Critique")

        alerte = Alerte.objects.get(titre="Avis de tempête et vents violents")
        self.assertEqual(alerte.auteur, self.agent)
        self.assertEqual(alerte.niveau_urgence, Alerte.Urgence.CRITIQUE)
        self.assertEqual(alerte.type_alerte, 'meteo')
        self.assertEqual(alerte.attributs['degre'], 'rouge')
        self.assertEqual(alerte.attributs['phenomene'], 'tempete')
        self.assertTrue(alerte.a_position)
        self.assertContains(response, "Rouge — vigilance absolue")
        self.assertTrue(alerte.piece_jointe)

    def test_liste_alertes_publique(self):
        expiration = timezone.now() + timedelta(days=2)
        Alerte.objects.create(
            titre="Alerte pollution",
            contenu="Pic d'ozone enregistré, merci de réduire la vitesse.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=expiration,
            auteur=self.agent,
        )
        url = reverse('actualites:list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alerte pollution")

    def test_liste_alertes_filtre_actives_uniquement(self):
        # Alerte active
        Alerte.objects.create(
            titre="Travaux avenue Habib Bourguiba",
            contenu="Circulation ralentie en centre-ville.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        # Alerte expirée
        Alerte.objects.create(
            titre="Alerte ancienne terminée",
            contenu="Cet avis n'est plus valable.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=timezone.now() - timedelta(days=3),
            auteur=self.agent,
            est_active=False,
        )
        url = reverse('actualites:list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Travaux avenue Habib Bourguiba")
        self.assertNotContains(response, "Alerte ancienne terminée")

    def test_liste_alertes_recherche_et_urgence(self):
        alerte_coupure = Alerte.objects.create(
            titre="Coupure eau quartier Sud",
            contenu="Travaux sur le réseau principal de distribution.",
            niveau_urgence=Alerte.Urgence.ELEVEE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        alerte_collecte = Alerte.objects.create(
            titre="Collecte encombrants",
            contenu="Ramassage exceptionnel ce samedi.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        # Recherche par mot-clé
        response = self.client.get(reverse('actualites:list') + '?q=Coupure')
        self.assertIn(alerte_coupure, response.context['alertes'])
        self.assertNotIn(alerte_collecte, response.context['alertes'])

        # Filtre par niveau d'urgence
        response = self.client.get(reverse('actualites:list') + '?urgence=elevee')
        self.assertIn(alerte_coupure, response.context['alertes'])
        self.assertNotIn(alerte_collecte, response.context['alertes'])

    def test_bandeau_alerte_urgente_dans_base_html(self):
        # Création d'une alerte critique
        Alerte.objects.create(
            titre="Inondations - Restez chez vous",
            contenu="Vigilance rouge crue subite dans la région.",
            niveau_urgence=Alerte.Urgence.CRITIQUE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            est_active=True,
        )
        # Vérification que le bandeau apparaît même sur la page d'accueil (base.html)
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ALERTE URGENTE")
        self.assertContains(response, "Inondations - Restez chez vous")

    def test_detail_alerte_avec_telechargement_piece_jointe(self):
        pdf = SimpleUploadedFile("arrete_securite.pdf", b"%PDF-1.4 contenu officiel", content_type="application/pdf")
        alerte = Alerte.objects.create(
            titre="Arrêté de périmètre de sécurité",
            contenu="Détails complets des mesures de sécurité prises par la mairie.",
            niveau_urgence=Alerte.Urgence.ELEVEE,
            date_expiration=timezone.now() + timedelta(days=4),
            piece_jointe=pdf,
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:detail_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/detail_alerte.html')
        self.assertContains(response, "Arrêté de périmètre de sécurité")
        self.assertContains(response, "Télécharger le document joint")
        self.assertContains(response, alerte.piece_jointe.url)

    def test_modifier_alerte_acces_anonyme_redirige(self):
        alerte = Alerte.objects.create(
            titre="Avis initial",
            contenu="Contenu initial à modifier plus tard.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=3),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)

    def test_modifier_alerte_citoyen_bloque(self):
        self.client.login(username='citoyen_normal', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Avis initial",
            contenu="Contenu initial à modifier plus tard.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=3),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url, follow=True)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "Accès refusé")

    def test_modifier_alerte_agent_get_formulaire_pre_rempli(self):
        self.client.login(username='agent_officiel', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Titre original à corriger",
            contenu="Description détaillée initiale des travaux sur le pont.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=4),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/modifier_alerte.html')
        self.assertContains(response, "Titre original à corriger")
        self.assertContains(response, "Description détaillée initiale des travaux")

    def test_modifier_alerte_agent_post_mise_a_jour_et_horodatage(self):
        self.client.login(username='agent_officiel', password='Password123!')
        future_date = timezone.now() + timedelta(days=5)
        alerte = Alerte.objects.create(
            titre="Titre initial",
            contenu="Contenu avant correction par l'agent municipal.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=future_date,
            auteur=self.agent,
            est_active=True,
        )
        date_initiale_maj = alerte.date_mise_a_jour

        # Modification POST
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        nouvelle_date_exp = timezone.now() + timedelta(days=7)
        data = {
            'titre': "Titre corrigé et mis à jour",
            'contenu': "Nouveau contenu révisé avec consignes complémentaires.",
            'niveau_urgence': Alerte.Urgence.ELEVEE,
            'date_expiration': nouvelle_date_exp.strftime('%Y-%m-%dT%H:%M'),
        }
        data.update(CARACTERISTIQUES_MIN)
        response = self.client.post(url, data=data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/detail_alerte.html')
        self.assertContains(response, "Titre corrigé et mis à jour")
        self.assertContains(response, "Mis à jour le")

        alerte.refresh_from_db()
        self.assertEqual(alerte.titre, "Titre corrigé et mis à jour")
        self.assertEqual(alerte.niveau_urgence, Alerte.Urgence.ELEVEE)
        self.assertGreaterEqual(alerte.date_mise_a_jour, date_initiale_maj)

    def test_modifier_alerte_supprimer_et_remplacer_fichier_simultanement(self):
        self.client.login(username='agent_officiel', password='Password123!')
        fichier_initial = SimpleUploadedFile("ancien.pdf", b"%PDF-1.4 ancien", content_type="application/pdf")
        alerte = Alerte.objects.create(
            titre="Avis avec document",
            contenu="Consignes avec fichier joint initialement.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=5),
            piece_jointe=fichier_initial,
            auteur=self.agent,
            est_active=True,
        )

        nouveau_fichier = SimpleUploadedFile("nouveau.pdf", b"%PDF-1.4 nouveau", content_type="application/pdf")
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        data = {
            'titre': "Avis avec document actualisé",
            'contenu': "Consignes avec nouveau fichier joint de remplacement.",
            'niveau_urgence': Alerte.Urgence.MOYENNE,
            'date_expiration': (timezone.now() + timedelta(days=5)).strftime('%Y-%m-%dT%H:%M'),
            'piece_jointe-clear': 'on',  # Case effacer cochée
            'piece_jointe': nouveau_fichier,  # Nouveau fichier joint
        }
        data.update(CARACTERISTIQUES_MIN)
        response = self.client.post(url, data=data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/detail_alerte.html')
        self.assertContains(response, "mis à jour avec succès")

        alerte.refresh_from_db()
        self.assertTrue(alerte.piece_jointe)
        self.assertIn("nouveau", alerte.piece_jointe.name)

    def test_supprimer_alerte_acces_anonyme_redirige(self):
        alerte = Alerte.objects.create(
            titre="Alerte à supprimer",
            contenu="Contenu de test pour la suppression.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:supprimer_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)

    def test_supprimer_alerte_citoyen_bloque(self):
        self.client.login(username='citoyen_normal', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Alerte à supprimer",
            contenu="Contenu de test pour la suppression.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:supprimer_alerte', kwargs={'pk': alerte.pk})
        response = self.client.post(url, data={'action': 'supprimer'}, follow=True)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "Accès refusé")
        self.assertTrue(Alerte.objects.filter(pk=alerte.pk).exists())

    def test_supprimer_alerte_agent_confirmation_page_get(self):
        self.client.login(username='agent_officiel', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Alerte travaux terminés",
            contenu="Description de l'alerte dont les travaux sont achevés.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:supprimer_alerte', kwargs={'pk': alerte.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/supprimer_alerte.html')
        self.assertContains(response, "Alerte travaux terminés")
        self.assertContains(response, "Archiver (Soft-delete)")

    def test_supprimer_alerte_soft_delete_action_archiver(self):
        self.client.login(username='agent_officiel', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Avis tempête passé",
            contenu="Avis obsolète à archiver pour conserver l'historique.",
            niveau_urgence=Alerte.Urgence.CRITIQUE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:supprimer_alerte', kwargs={'pk': alerte.pk})
        response = self.client.post(url, data={'action': 'archiver'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "a été archivée avec succès")

        alerte.refresh_from_db()
        self.assertFalse(alerte.est_active)
        self.assertTrue(Alerte.objects.filter(pk=alerte.pk).exists())

    def test_supprimer_alerte_hard_delete_action_supprimer(self):
        self.client.login(username='agent_officiel', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Alerte erreur de saisie",
            contenu="Contenu erroné devant être supprimé définitivement.",
            niveau_urgence=Alerte.Urgence.FAIBLE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            est_active=True,
        )
        pk = alerte.pk
        url = reverse('actualites:supprimer_alerte', kwargs={'pk': pk})
        response = self.client.post(url, data={'action': 'supprimer'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "a été définitivement supprimée")
        self.assertFalse(Alerte.objects.filter(pk=pk).exists())

    def test_archiver_alerte_action_dediee(self):
        self.client.login(username='agent_officiel', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Alerte route barrée achevée",
            contenu="La voie est de nouveau praticable.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            est_active=True,
        )
        url = reverse('actualites:archiver_alerte', kwargs={'pk': alerte.pk})
        response = self.client.post(url, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'actualities/liste_alertes.html')
        self.assertContains(response, "a été archivée avec succès")

        alerte.refresh_from_db()
        self.assertFalse(alerte.est_active)


class AlerteTypeTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.agent = User.objects.create_user(
            username='agent_types',
            password='Password123!',
            role=User.Role.AGENT,
        )
        self.future = (timezone.now() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')

    def _base(self, **extra):
        data = {
            'titre': "Alerte de test suffisamment claire",
            'contenu': "Message officiel destiné aux habitants de la commune.",
            'niveau_urgence': Alerte.Urgence.ELEVEE,
            'date_expiration': self.future,
        }
        data.update(extra)
        return data

    def test_page_creation_propose_les_types_courants(self):
        self.client.login(username='agent_types', password='Password123!')
        response = self.client.get(reverse('actualites:creer_alerte'))
        self.assertEqual(response.status_code, 200)
        for libelle in (
            "Problème météorologique",
            "Circulation",
            "Accident grave",
            "Nuit dangereuse",
            "Incendie",
            "Inondation",
            "Coupure d'eau",
            "Autre",
        ):
            self.assertContains(response, escape(libelle))
        self.assertContains(response, 'id="carte-alerte-choix"')
        self.assertContains(response, 'name="mode_localisation"')

    def test_meteo_degre_obligatoire(self):
        data = self._base(type_alerte='meteo', attr_meteo_phenomene='vent')
        form = AlerteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('attr_meteo_degre', form.erreurs_attributs)

    def test_meteo_coordonnees_numeriques(self):
        data = self._base(
            type_alerte='meteo',
            attr_meteo_phenomene='canicule',
            attr_meteo_degre='orange',
            attr_meteo_temperature='41',
            mode_localisation='numerique',
            latitude='36,8065',
            longitude='10.1815',
        )
        form = AlerteForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        alerte = form.save(commit=False)
        alerte.auteur = self.agent
        alerte.save()
        self.assertEqual(alerte.attributs['degre'], 'orange')
        self.assertEqual(alerte.attributs['temperature'], '41')
        self.assertEqual(alerte.attributs['mode_localisation'], 'numerique')
        self.assertEqual(alerte.libelle_type, 'Problème météorologique')
        self.assertTrue(any(ligne['valeur'] == '41 °C' for ligne in alerte.lignes_attributs))

    def test_accident_sans_position_invalide(self):
        data = self._base(
            type_alerte='accident',
            attr_accident_gravite='grave',
            attr_accident_type_accident='routier',
        )
        form = AlerteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('latitude', form.errors)

    def test_autre_avec_caracteristiques_libres(self):
        from django.http import QueryDict
        data = QueryDict(mutable=True)
        data.update(self._base(
            type_alerte='autre',
            attr_autre_nom_type="Essaim d'abeilles",
            attr_autre_description="Un essaim s'est posé près de l'école.",
        ))
        data.setlist('libre_label', ['Lieu précis', ''])
        data.setlist('libre_valeur', ["Cour de l'école Nord", ''])
        form = AlerteForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        alerte = form.save(commit=False)
        alerte.auteur = self.agent
        alerte.save()
        self.assertEqual(alerte.libelle_type, "Essaim d'abeilles")
        self.assertEqual(alerte.attributs['champs_libres'][0]['label'], 'Lieu précis')

    def test_filtre_liste_par_type(self):
        alerte_meteo = Alerte.objects.create(
            titre="Canicule sur la ville",
            contenu="Hydratez-vous et limitez les sorties aux heures chaudes.",
            niveau_urgence=Alerte.Urgence.ELEVEE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            type_alerte='meteo',
            attributs={'phenomene': 'canicule', 'degre': 'orange'},
        )
        alerte_circ = Alerte.objects.create(
            titre="Route du stade fermée",
            contenu="La circulation est déviée jusqu'à la fin des travaux.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            type_alerte='circulation',
            attributs={'nature': 'route_barree', 'voie': 'Route du stade'},
        )
        response = self.client.get(reverse('actualites:list') + '?type=meteo')
        self.assertEqual(response.status_code, 200)
        self.assertIn(alerte_meteo, response.context['alertes'])
        self.assertNotIn(alerte_circ, response.context['alertes'])
        self.assertContains(response, "Canicule sur la ville")

    def test_accident_avec_position_valide(self):
        data = self._base(
            type_alerte='accident',
            attr_accident_gravite='grave',
            attr_accident_type_accident='routier',
            attr_accident_voies_bloquees='on',
            mode_localisation='carte',
            latitude='36.806500',
            longitude='10.181500',
        )
        form = AlerteForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        alerte = form.save(commit=False)
        alerte.auteur = self.agent
        alerte.save()
        self.assertTrue(alerte.a_position)
        self.assertTrue(alerte.attributs.get('voies_bloquees'))
        self.assertTrue(any(l['label'] == 'Des voies sont bloquées' and l['valeur'] == 'Oui' for l in alerte.lignes_attributs))

    def test_detail_affiche_caracteristiques_et_carte(self):
        alerte = Alerte.objects.create(
            titre="Inondation quartier Nord",
            contenu="Montée des eaux suite aux fortes pluies.",
            niveau_urgence=Alerte.Urgence.CRITIQUE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            type_alerte='inondation',
            attributs={'origine': 'ruissellement', 'hauteur_cm': '35', 'secteur': 'Nord'},
            latitude='36.812345',
            longitude='10.187654',
        )
        response = self.client.get(reverse('actualites:detail_alerte', kwargs={'pk': alerte.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Caractéristiques")
        self.assertContains(response, "Ruissellement")
        self.assertContains(response, "35 cm")
        self.assertContains(response, 'id="carte-detail-alerte"')
        self.assertContains(response, "mlat=36.812345&amp;mlon=10.187654")

    def test_edition_pre_remplit_type_attributs_et_bascule(self):
        self.client.login(username='agent_types', password='Password123!')
        alerte = Alerte.objects.create(
            titre="Nuit sans éclairage",
            contenu="Panne sur l'éclairage public dans le secteur Ouest.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=2),
            auteur=self.agent,
            type_alerte='nuit',
            attributs={'motif': 'eclairage', 'quartier': 'Secteur Ouest', 'debut': '21:00'},
        )
        url = reverse('actualites:modifier_alerte', kwargs={'pk': alerte.pk})
        res_get = self.client.get(url)
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'value="Secteur Ouest"')
        self.assertContains(res_get, 'value="21:00"')

        res_post = self.client.post(
            url,
            data=self._base(
                type_alerte='coupure_eau',
                attr_coupure_eau_motif='travaux',
                attr_coupure_eau_secteur='Centre-ville',
            ),
            follow=True,
        )
        self.assertEqual(res_post.status_code, 200)
        alerte.refresh_from_db()
        self.assertEqual(alerte.type_alerte, 'coupure_eau')
        self.assertEqual(alerte.attributs, {'motif': 'travaux', 'secteur': 'Centre-ville'})

    def test_recherche_par_nom_type_personnalise(self):
        alerte = Alerte.objects.create(
            titre="Intervention près de l'école",
            contenu="Périmètre temporaire mis en place par les secours.",
            niveau_urgence=Alerte.Urgence.MOYENNE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            type_alerte='autre',
            attributs={'nom_type': "Essaim d'abeilles"},
        )
        response = self.client.get(reverse('actualites:list') + '?q=abeilles')
        self.assertIn(alerte, response.context['alertes'])

    def test_carte_utilise_fournisseur_tuiles_autorise(self):
        self.client.login(username='agent_types', password='Password123!')
        res_creer = self.client.get(reverse('actualites:creer_alerte'))
        self.assertEqual(res_creer.status_code, 200)
        self.assertContains(res_creer, 'actualites_carte.js')
        self.assertNotContains(res_creer, 'tile.openstreetmap.org')

        alerte = Alerte.objects.create(
            titre="Accident avenue de France",
            contenu="Circulation bloquée suite à un accident.",
            niveau_urgence=Alerte.Urgence.CRITIQUE,
            date_expiration=timezone.now() + timedelta(days=1),
            auteur=self.agent,
            type_alerte='accident',
            attributs={'gravite': 'grave', 'type_accident': 'routier'},
            latitude='36.806500',
            longitude='10.181500',
        )
        res_detail = self.client.get(reverse('actualites:detail_alerte', kwargs={'pk': alerte.pk}))
        self.assertEqual(res_detail.status_code, 200)
        self.assertContains(res_detail, 'actualites_carte.js')
        self.assertNotContains(res_detail, 'tile.openstreetmap.org')

        from django.conf import settings
        js_path = os.path.join(settings.BASE_DIR, 'static', 'js', 'actualites_carte.js')
        with open(js_path, 'r', encoding='utf-8') as f:
            js_src = f.read()
        self.assertIn('tile.openstreetmap.fr/osmfr', js_src)
        self.assertIn('server.arcgisonline.com', js_src)
        self.assertNotIn('basemaps.cartocdn.com', js_src)
