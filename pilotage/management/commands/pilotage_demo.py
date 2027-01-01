"""
Données de démonstration pour tester la carte, les priorités et les prévisions.

    uv run python manage.py pilotage_demo             # crée les données
    uv run python manage.py pilotage_demo --supprimer # les retire

Tout ce qui est créé est marqué « [DÉMO] » (ou code « DEMO- ») pour être
retrouvé et supprimé facilement. Aucune donnée existante n'est modifiée, sauf
la position GPS des étals qui n'en ont pas encore (pour qu'ils apparaissent
sur la carte).
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

MARQUE = '[DÉMO]'
CENTRE = (36.8065, 10.1815)
# Quartiers où les incidents se répètent (pour montrer les « zones à risque »)
QUARTIERS = [(36.8120, 10.1700), (36.7990, 10.1900), (36.8200, 10.1950)]


def _autour(rng, ecart=0.03):
    return (
        Decimal(str(round(CENTRE[0] + rng.uniform(-ecart, ecart), 6))),
        Decimal(str(round(CENTRE[1] + rng.uniform(-ecart, ecart), 6))),
    )


class Command(BaseCommand):
    help = "Crée (ou supprime avec --supprimer) des données de démonstration pour le pilotage."

    def add_arguments(self, parser):
        parser.add_argument('--supprimer', action='store_true', help="Supprime les données de démonstration.")

    def handle(self, *args, **options):
        if options['supprimer']:
            self._supprimer()
        else:
            self._creer()

    # ------------------------------------------------------------------
    def _supprimer(self):
        compte = {}
        User = get_user_model()
        Incident = apps.get_model('incidents', 'Incident')
        compte['incidents'] = Incident.objects.filter(titre__startswith=MARQUE).delete()[0]
        Container = apps.get_model('agent_collect', 'Container')
        compte['conteneurs'] = Container.objects.filter(code__startswith='DEMO-').delete()[0]
        CollectionPoint = apps.get_model('agent_collect', 'CollectionPoint')
        CollectionPoint.objects.filter(name__startswith=MARQUE).delete()
        Demande = apps.get_model('demandes', 'DemandeAdministrative')
        compte['demandes'] = Demande.objects.filter(motif__startswith=MARQUE).delete()[0]
        DemandePermis = apps.get_model('marches', 'DemandePermis')
        compte['demandes_permis'] = DemandePermis.objects.filter(commentaire__startswith=MARQUE).delete()[0]
        Alerte = apps.get_model('actualites', 'Alerte')
        compte['alertes'] = Alerte.objects.filter(titre__startswith=MARQUE).delete()[0]
        User.objects.filter(username='demo_pilotage').delete()
        self.stdout.write(self.style.SUCCESS(f"Données de démonstration supprimées : {compte}"))

    # ------------------------------------------------------------------
    @transaction.atomic
    def _creer(self):
        rng = random.Random(2026)
        maintenant = timezone.now()
        User = get_user_model()
        auteur, cree = User.objects.get_or_create(username='demo_pilotage', defaults={'role': 'citoyen'})
        if cree:
            auteur.set_unusable_password()
            auteur.save()

        self._incidents(rng, maintenant, auteur)
        self._conteneurs(rng, maintenant)
        self._demandes(rng, maintenant, auteur)
        self._demandes_permis(rng, maintenant)
        self._alerte(rng, maintenant, auteur)
        self._coordonnees_etals(rng)
        self.stdout.write(self.style.SUCCESS(
            "Données de démonstration créées. Pour les retirer : "
            "uv run python manage.py pilotage_demo --supprimer"))

    def _incidents(self, rng, maintenant, auteur):
        Incident = apps.get_model('incidents', 'Incident')
        Categorie = apps.get_model('incidents', 'CategorieIncident')
        noms = ["Nid-de-poule", "Déchets", "Éclairage public", "Fuite d'eau"]
        cats = [Categorie.objects.get_or_create(nom=n)[0] for n in noms]
        # tendance à la hausse : 3, 4, 6, 7, 9, 11 incidents sur les 6 derniers mois
        for rang, nb in enumerate([3, 4, 6, 7, 9, 11]):
            mois_passe = 6 - rang
            for k in range(nb):
                jours = mois_passe * 30 - rng.randint(0, 25)
                if rng.random() < 0.6:
                    cx, cy = rng.choice(QUARTIERS)
                    lat = Decimal(str(round(cx + rng.uniform(-0.002, 0.002), 6)))
                    lng = Decimal(str(round(cy + rng.uniform(-0.002, 0.002), 6)))
                else:
                    lat, lng = _autour(rng)
                incident = Incident.objects.create(
                    titre=f"{MARQUE} Signalement {rang + 1}-{k + 1}", categorie=rng.choice(cats),
                    description="Donnée de démonstration.", latitude=lat, longitude=lng, auteur=auteur,
                    statut=('resolu' if jours > 30 else rng.choice(['signale', 'signale', 'en_cours', 'resolu'])),
                )
                Incident.objects.filter(pk=incident.pk).update(
                    date_signalement=maintenant - timedelta(days=jours))

    def _conteneurs(self, rng, maintenant):
        Zone = apps.get_model('agent_collect', 'Zone')
        Type = apps.get_model('agent_collect', 'WasteType')
        Point = apps.get_model('agent_collect', 'CollectionPoint')
        Container = apps.get_model('agent_collect', 'Container')
        Mesure = apps.get_model('agent_collect', 'FillLevelEstimate')
        zone, _ = Zone.objects.get_or_create(name=f"{MARQUE} Centre", city="Tunis")
        type_dechet, _ = Type.objects.get_or_create(name="Ménagers")
        niveaux = [92, 78, 55, 30, 88, 15]
        for n, niveau in enumerate(niveaux, start=1):
            lat, lng = _autour(rng, 0.025)
            point = Point.objects.create(name=f"{MARQUE} Point {n}", zone=zone, latitude=lat, longitude=lng)
            vidage = maintenant - timedelta(hours=48)
            conteneur = Container.objects.create(
                code=f"DEMO-C{n}", collection_point=point, waste_type=type_dechet,
                capacity_liters=660, fill_level=niveau, last_emptied_at=vidage,
                status='full' if niveau >= 90 else 'ok')
            for h, fraction in ((44, 0.2), (30, 0.45), (14, 0.75), (1, 1.0)):
                mesure = Mesure.objects.create(
                    container=conteneur, fill_level=round(niveau * fraction), source='agent')
                Mesure.objects.filter(pk=mesure.pk).update(created_at=maintenant - timedelta(hours=h))

    def _demandes(self, rng, maintenant, auteur):
        Demande = apps.get_model('demandes', 'DemandeAdministrative')
        for type_doc, statut, retard_h in (
            ('extrait_naissance', 'en_attente', 30), ('residence', 'en_cours', 10),
            ('legalisation', 'en_attente', -3), ('autre', 'validee', 0),
        ):
            d = Demande.objects.create(citoyen=auteur, type_document=type_doc, motif=f"{MARQUE} Démonstration")
            Demande.objects.filter(pk=d.pk).update(
                statut=statut, date_prevue=maintenant - timedelta(hours=retard_h))

    def _demandes_permis(self, rng, maintenant):
        Commercant = apps.get_model('marches', 'Commercant')
        DemandePermis = apps.get_model('marches', 'DemandePermis')
        commercant = Commercant.objects.first()
        if commercant is None:
            self.stdout.write("Aucun commerçant : les demandes de permis de démonstration sont ignorées.")
            return
        zones = ['Centre-ville', 'Marché couvert', 'Quartier nord']
        for rang, nb in enumerate([2, 3, 3, 5, 6, 8]):
            mois_passe = 6 - rang
            for k in range(nb):
                zone = zones[k % len(zones)]
                d = DemandePermis.objects.create(
                    commercant=commercant, zone_souhaitee=zone, activite=commercant.activite,
                    date_debut_souhaitee=maintenant.date(), commentaire=f"{MARQUE} Démonstration",
                    statut='acceptee')
                DemandePermis.objects.filter(pk=d.pk).update(
                    date_creation=maintenant - timedelta(days=mois_passe * 30 - rng.randint(0, 20)))

    def _alerte(self, rng, maintenant, auteur):
        Alerte = apps.get_model('actualites', 'Alerte')
        lat, lng = _autour(rng, 0.02)
        try:
            Alerte.objects.create(
                titre=f"{MARQUE} Coupure d'eau programmée", contenu="Donnée de démonstration.",
                niveau_urgence='elevee', date_expiration=maintenant + timedelta(days=3),
                latitude=lat, longitude=lng, auteur=auteur)
        except Exception as erreur:  # le modèle Alerte a beaucoup de règles propres
            self.stdout.write(f"Alerte de démonstration ignorée ({erreur}).")

    def _coordonnees_etals(self, rng):
        Emplacement = apps.get_model('marches', 'Emplacement')
        sans_gps = Emplacement.objects.filter(latitude__isnull=True) | Emplacement.objects.filter(longitude__isnull=True)
        for etal in sans_gps:
            etal.latitude, etal.longitude = _autour(rng, 0.02)
            etal.save(update_fields=['latitude', 'longitude'])
