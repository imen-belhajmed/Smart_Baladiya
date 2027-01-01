from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from agent_collect.models import CollectionPoint, Container, WasteType, Zone
from incidents.models import CategorieIncident, Incident
from marches.models import Commercant, Emplacement

from . import services

User = get_user_model()


class RegressionTests(TestCase):
    def test_droite_parfaite(self):
        a, b, r2 = services.regression_lineaire([1, 2, 3, 4, 5])
        self.assertAlmostEqual(a, 1.0)
        self.assertAlmostEqual(b, 1.0)
        self.assertAlmostEqual(r2, 1.0)

    def test_serie_constante(self):
        a, b, r2 = services.regression_lineaire([4, 4, 4, 4])
        self.assertAlmostEqual(a, 0.0)
        self.assertAlmostEqual(r2, 1.0)

    def test_une_seule_valeur(self):
        self.assertEqual(services.regression_lineaire([7])[0], 0.0)

    def test_prevision_jamais_negative(self):
        prevus, pente, _ = services._prolonger([9, 6, 3, 1], 3)
        self.assertTrue(all(v >= 0 for v in prevus))
        self.assertLess(pente, 0)


class PrioritesTests(TestCase):
    def setUp(self):
        self.auteur = User.objects.create_user('citoyen1', password='x')
        self.categorie = CategorieIncident.objects.create(nom="Fuite d'eau")
        zone = Zone.objects.create(name='Centre', city='Tunis')
        point = CollectionPoint.objects.create(
            name='Place', zone=zone, latitude=Decimal('36.8'), longitude=Decimal('10.18'))
        self.type = WasteType.objects.create(name='Ménagers')
        self.point = point

    def incident(self, titre, jours=0, statut='signale'):
        i = Incident.objects.create(
            titre=titre, categorie=self.categorie, description='x', statut=statut,
            latitude=Decimal('36.8'), longitude=Decimal('10.18'), auteur=self.auteur)
        Incident.objects.filter(pk=i.pk).update(
            date_signalement=timezone.now() - timedelta(days=jours))
        return i

    def test_incident_ancien_passe_avant_incident_recent(self):
        self.incident('Recent', jours=0)
        self.incident('Ancien', jours=6)
        titres = [i['titre'] for i in services.priorites() if i['module'] == 'incident']
        self.assertEqual(titres, ['Ancien', 'Recent'])

    def test_incident_resolu_est_ignore(self):
        self.incident('Fini', statut='resolu')
        self.assertEqual([i for i in services.priorites() if i['module'] == 'incident'], [])

    def test_score_incident_explique(self):
        self.incident('Fuite', jours=3)
        item = services.priorites()[0]
        # 30 base + 12 (3 jours) + 10 (non pris en charge) + 15 (fuite d'eau) = 67
        self.assertEqual(item['score'], 67)
        self.assertEqual(item['niveau'], 'elevee')
        self.assertTrue(len(item['raisons']) >= 4)

    def test_conteneur_plein_est_prioritaire(self):
        Container.objects.create(code='C1', collection_point=self.point, waste_type=self.type,
                                 capacity_liters=500, fill_level=95, status='full')
        Container.objects.create(code='C2', collection_point=self.point, waste_type=self.type,
                                 capacity_liters=500, fill_level=40)
        codes = [i['titre'] for i in services.priorites() if i['module'] == 'conteneur']
        self.assertEqual(len(codes), 1)
        self.assertIn('C1', codes[0])

    def test_score_plafonne_a_100(self):
        self.incident('Tres ancien', jours=400)
        self.assertLessEqual(services.priorites()[0]['score'], 100)

    def test_repartition_somme_proche_de_100(self):
        self.incident('A', jours=2)
        Container.objects.create(code='C1', collection_point=self.point, waste_type=self.type,
                                 capacity_liters=500, fill_level=95, status='full')
        total = sum(l['part'] for l in services.repartition_charge(services.priorites()))
        self.assertTrue(98 <= total <= 102)


class PrevisionsTests(TestCase):
    def test_sans_incident_la_prevision_est_vide(self):
        self.assertTrue(services.previsions_incidents()['vide'])

    def test_tendance_a_la_hausse_detectee(self):
        auteur = User.objects.create_user('u', password='x')
        cat = CategorieIncident.objects.create(nom='Déchets')
        maintenant = timezone.now()
        for mois_passe, nb in zip(range(6, 0, -1), [1, 2, 3, 4, 5, 6]):
            for _ in range(nb):
                i = Incident.objects.create(
                    titre='x', categorie=cat, description='x',
                    latitude=Decimal('36.8'), longitude=Decimal('10.18'), auteur=auteur)
                Incident.objects.filter(pk=i.pk).update(
                    date_signalement=maintenant - timedelta(days=mois_passe * 30 - 15))
        res = services.previsions_incidents()
        self.assertEqual(res['tendance'], 'hausse')
        self.assertGreaterEqual(res['previsions'][0]['valeur'], 6)
        self.assertEqual(len(res['previsions']), 3)

    def test_conteneur_plein_dans_quelques_heures(self):
        zone = Zone.objects.create(name='Z', city='V')
        point = CollectionPoint.objects.create(name='P', zone=zone)
        type_ = WasteType.objects.create(name='T')
        Container.objects.create(
            code='C9', collection_point=point, waste_type=type_, capacity_liters=100,
            fill_level=50, last_emptied_at=timezone.now() - timedelta(hours=25))
        res = services.previsions_conteneurs()
        self.assertFalse(res['vide'])
        self.assertAlmostEqual(res['conteneurs'][0]['heures'], 25, delta=1)


class VuesTests(TestCase):
    def setUp(self):
        self.agent = User.objects.create_user('agent1', password='x', role='agent')
        self.citoyen = User.objects.create_user('cit1', password='x', role='citoyen')

    def test_anonyme_redirige_vers_connexion(self):
        for nom in ('tableau_bord', 'carte', 'priorites', 'predictions'):
            r = self.client.get(reverse(f'pilotage:{nom}'))
            self.assertEqual(r.status_code, 302, nom)
            self.assertIn('connexion', r.url)

    def test_citoyen_est_refuse(self):
        self.client.force_login(self.citoyen)
        for nom in ('tableau_bord', 'carte', 'priorites', 'predictions'):
            self.assertEqual(self.client.get(reverse(f'pilotage:{nom}')).status_code, 302, nom)

    def test_agent_voit_les_quatre_pages_meme_sans_donnees(self):
        self.client.force_login(self.agent)
        for nom in ('tableau_bord', 'carte', 'priorites', 'predictions'):
            self.assertEqual(self.client.get(reverse(f'pilotage:{nom}')).status_code, 200, nom)

    def test_lien_pilotage_visible_pour_agent_seulement(self):
        self.client.force_login(self.agent)
        self.assertContains(self.client.get(reverse('accounts:dashboard')), reverse('pilotage:tableau_bord'))
        self.client.force_login(self.citoyen)
        self.assertNotContains(self.client.get(reverse('accounts:dashboard')), reverse('pilotage:tableau_bord'))

    def test_carte_contient_un_etal_geolocalise(self):
        Emplacement.objects.create(numero='A1', zone='Centre', activite='Fruits',
                                   latitude=Decimal('36.8'), longitude=Decimal('10.18'))
        self.client.force_login(self.agent)
        r = self.client.get(reverse('pilotage:carte'))
        self.assertEqual([p['titre'] for p in r.context['points']], ['Étal A1 – Centre'])

    def test_filtre_priorites(self):
        self.client.force_login(self.agent)
        r = self.client.get(reverse('pilotage:priorites') + '?niveau=critique')
        self.assertEqual(r.status_code, 200)


class DemoTests(TestCase):
    def test_demo_cree_puis_supprime(self):
        Commercant.objects.create(nom='A', prenom='B', cin='11111111', activite='Fruits')
        call_command('pilotage_demo', stdout=StringIO())
        self.assertTrue(Incident.objects.filter(titre__startswith='[DÉMO]').exists())
        self.assertTrue(Container.objects.filter(code__startswith='DEMO-').exists())
        agent = User.objects.create_user('agent2', password='x', role='agent')
        self.client.force_login(agent)
        self.assertGreater(len(services.priorites()), 3)
        self.assertEqual(services.previsions_incidents()['tendance'], 'hausse')
        for nom in ('tableau_bord', 'carte', 'priorites', 'predictions'):
            self.assertEqual(self.client.get(reverse(f'pilotage:{nom}')).status_code, 200, nom)
        call_command('pilotage_demo', '--supprimer', stdout=StringIO())
        self.assertFalse(Incident.objects.filter(titre__startswith='[DÉMO]').exists())
        self.assertFalse(Container.objects.filter(code__startswith='DEMO-').exists())


class ZonesTests(TestCase):
    def test_zones_ecrites_differemment_sont_regroupees(self):
        self.assertEqual(services._cle_zone('Centre-ville'), services._cle_zone(' centre ville '))
        self.assertEqual(services._cle_zone('Marché couvert'), services._cle_zone('marche couvert'))


class ForumTests(TestCase):
    """Le forum de Nour apparaît dans le tableau de bord et les priorités (lecture seule)."""

    def setUp(self):
        from Forum_Events.models import Category, ContentReport, Thread
        auteur = User.objects.create_user('nour_test', password='x')
        cat = Category.objects.create(name='Général')
        self.thread = Thread.objects.create(
            category=cat, author=auteur, title='Sujet', content='Contenu')
        self.ContentReport = ContentReport

    def test_pas_de_signalement_pas_de_priorite(self):
        self.assertEqual(
            [i for i in services.priorites() if i['module'] == 'forum'], [])

    def test_signalement_ouvert_donne_une_priorite(self):
        self.ContentReport.objects.create(
            thread=self.thread, reason='spam', status='open')
        items = [i for i in services.priorites() if i['module'] == 'forum']
        self.assertEqual(len(items), 1)
        self.assertIn('1 signalement', items[0]['titre'])

    def test_indicateurs_forum(self):
        titres = [s['titre'] for s in services.indicateurs()]
        self.assertIn('Forum et événements', titres)


class ZonesRisqueTests(TestCase):
    def setUp(self):
        self.auteur = User.objects.create_user('zr', password='x')
        self.cat = CategorieIncident.objects.create(nom='Éclairage')

    def _incident(self, lat, lon):
        return Incident.objects.create(
            titre='i', categorie=self.cat, description='d',
            latitude=Decimal(lat), longitude=Decimal(lon), auteur=self.auteur)

    def test_vide_sans_incident(self):
        self.assertTrue(services.zones_a_risque()['vide'])

    def test_un_seul_incident_ne_fait_pas_une_zone(self):
        self._incident('36.8000', '10.1800')
        self.assertTrue(services.zones_a_risque()['vide'])

    def test_deux_incidents_proches_forment_une_zone(self):
        self._incident('36.8001', '10.1801')
        self._incident('36.8002', '10.1802')
        self._incident('36.9000', '10.3000')  # isolé : ignoré
        res = services.zones_a_risque()
        self.assertFalse(res['vide'])
        self.assertEqual(len(res['zones']), 1)
        self.assertEqual(res['zones'][0]['n90'], 2)
        self.assertEqual(res['zones'][0]['categorie'], 'Éclairage')
