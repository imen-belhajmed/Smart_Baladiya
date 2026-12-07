from decimal import Decimal
import os
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from .alert_types import (
    CHOIX_ZONES,
    PorteeDiffusion,
    RAYON_DEFAUT_KM,
    TypeAlerte,
    alerte_concerne_resident,
    distance_gps_km,
    libelle_zone_pour,
    zone_par_code,
)
from .types_alerte import CHOIX_TYPES, icone_pour, libelle_pour, lignes_pour
from .summarizer import (
    calculer_stats_resume,
    construire_fiche_resume,
    est_communique_long,
    generer_resume_automatique,
)


class Alerte(models.Model):
    class Urgence(models.TextChoices):
        FAIBLE = 'faible', 'Faible'
        MOYENNE = 'moyenne', 'Moyenne'
        ELEVEE = 'elevee', 'Élevée'
        CRITIQUE = 'critique', 'Critique'

    titre = models.CharField(
        max_length=200,
        verbose_name="Titre",
        help_text="Titre résumé de l'alerte ou de l'annonce officielle"
    )
    contenu = models.TextField(
        verbose_name="Contenu",
        help_text="Description complète, consignes et informations importantes"
    )
    niveau_urgency_choices = Urgence.choices
    niveau_urgence = models.CharField(
        max_length=20,
        choices=Urgence.choices,
        default=Urgence.MOYENNE,
        verbose_name="Niveau d'urgence"
    )
    date_expiration = models.DateTimeField(
        verbose_name="Date d'expiration",
        help_text="Date et heure de fin de validité de l'alerte"
    )
    piece_jointe = models.FileField(
        upload_to='alertes/pieces_jointes/%Y/%m/',
        blank=True,
        null=True,
        verbose_name="Pièce jointe",
        help_text="Document justificatif, arrêté municipal, photo ou plan (max 5 Mo)"
    )
    est_active = models.BooleanField(
        default=True,
        verbose_name="Est active",
        help_text="Indique si l'alerte est actuellement active"
    )
    type_alerte = models.CharField(
        max_length=40,
        choices=TypeAlerte.choices,
        blank=True,
        default='',
        verbose_name="Type d'alerte",
        help_text="Situation municipale concernée"
    )
    type_personnalise = models.CharField(
        max_length=120,
        blank=True,
        default='',
        verbose_name="Type personnalisé",
        help_text="Intitulé libre lorsque le type choisi est « Autre »"
    )
    attributs = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Caractéristiques",
        help_text="Détails propres au type d'alerte"
    )
    details_specifiques = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Détails spécifiques",
        help_text="Champs spécifiques structurés selon la catégorie d'alerte"
    )
    portee_diffusion = models.CharField(
        max_length=20,
        choices=PorteeDiffusion.choices,
        default=PorteeDiffusion.COMMUNE,
        verbose_name="Portée de diffusion",
        help_text="Choisissez si l'alerte vise toute la commune ou une zone ciblée"
    )
    zone_impactee = models.CharField(
        max_length=60,
        choices=CHOIX_ZONES,
        blank=True,
        default='',
        verbose_name="Zone géographique impactée",
        help_text="Secteur ou quartier concerné par la diffusion ciblée"
    )
    rayon_km = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('2.00'),
        validators=[MinValueValidator(Decimal('0.10')), MaxValueValidator(Decimal('50.00'))],
        verbose_name="Rayon d'impact (km)",
        help_text="Rayon en kilomètres autour du point GPS de l'alerte"
    )
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        verbose_name="Latitude"
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        verbose_name="Longitude"
    )
    resume_auto = models.TextField(
        blank=True,
        default='',
        verbose_name="Résumé court automatique",
        help_text="Synthèse courte générée automatiquement pour les communiqués longs."
    )
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='alertes',
        verbose_name="Auteur"
    )
    date_publication = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Date de publication"
    )
    date_mise_a_jour = models.DateTimeField(
        auto_now=True,
        verbose_name="Dernière mise à jour"
    )

    class Meta:
        ordering = ['-date_publication']
        verbose_name = "Alerte officielle"
        verbose_name_plural = "Alertes officielles"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._init_attributs = dict(self.attributs) if isinstance(self.attributs, dict) else {}
        self._init_details_specifiques = (
            dict(self.details_specifiques) if isinstance(self.details_specifiques, dict) else {}
        )

    def __str__(self):
        return f"[{self.get_niveau_urgence_display()}] {self.titre}"

    def _synchroniser_metadonnees(self):
        attr_val = dict(self.attributs or {}) if isinstance(self.attributs, dict) else {}
        det_val = dict(self.details_specifiques or {}) if isinstance(self.details_specifiques, dict) else {}

        if attr_val != getattr(self, '_init_attributs', {}):
            det_val = dict(attr_val)
        elif det_val != getattr(self, '_init_details_specifiques', {}):
            attr_val = dict(det_val)
        elif attr_val and not det_val:
            det_val = dict(attr_val)
        elif det_val and not attr_val:
            attr_val = dict(det_val)

        if self.type_alerte == TypeAlerte.AUTRE:
            nom_type = (self.type_personnalise or str(attr_val.get('nom_type') or '')).strip()[:120]
            self.type_personnalise = nom_type
            if nom_type:
                attr_val['nom_type'] = nom_type
                det_val['nom_type'] = nom_type
        else:
            self.type_personnalise = ''

        self.attributs = attr_val
        self.details_specifiques = det_val

        if self.zone_impactee and self.portee_diffusion == PorteeDiffusion.COMMUNE:
            self.portee_diffusion = PorteeDiffusion.ZONE

        if self.est_ciblee and self.zone_impactee and (self.latitude is None or self.longitude is None):
            zone_def = zone_par_code(self.zone_impactee)
            if zone_def:
                self.latitude = Decimal(f"{zone_def['latitude']:.6f}")
                self.longitude = Decimal(f"{zone_def['longitude']:.6f}")

    def save(self, *args, **kwargs):
        # Synchronise automatiquement l'état actif selon l'échéance
        if self.date_expiration and self.date_expiration <= timezone.now():
            self.est_active = False

        self._synchroniser_metadonnees()

        # Génère ou met à jour le résumé court pour les longs communiqués
        if not getattr(self, '_conserver_resume_manuel', False):
            if est_communique_long(self.contenu):
                self.resume_auto = generer_resume_automatique(self.contenu, self.titre)
            else:
                self.resume_auto = ''

        super().save(*args, **kwargs)
        self._init_attributs = dict(self.attributs or {})
        self._init_details_specifiques = dict(self.details_specifiques or {})

    @property
    def est_expiree(self):
        """Indique si l'alerte est déjà expirée."""
        if self.date_expiration:
            return self.date_expiration <= timezone.now()
        return not self.est_active

    @property
    def est_image_piece_jointe(self):
        """Vérifie si la pièce jointe est une image visualisable."""
        if self.piece_jointe:
            ext = os.path.splitext(self.piece_jointe.name)[1].lower()
            return ext in ['.png', '.jpg', '.jpeg', '.webp']
        return False

    @property
    def extension_piece_jointe(self):
        """Retourne l'extension lisible du fichier attaché."""
        if self.piece_jointe:
            return os.path.splitext(self.piece_jointe.name)[1].lower().replace('.', '').upper()
        return ""

    @property
    def icone_type(self):
        return icone_pour(self.type_alerte)

    @property
    def libelle_type(self):
        if self.type_alerte == TypeAlerte.AUTRE and self.type_personnalise:
            return self.type_personnalise.strip()
        return libelle_pour(self.type_alerte, self.attributs or self.details_specifiques)

    @property
    def lignes_attributs(self):
        return lignes_pour(self.type_alerte, self.attributs or self.details_specifiques)

    @property
    def a_position(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def est_ciblee(self):
        return self.portee_diffusion == PorteeDiffusion.ZONE or bool(self.zone_impactee)

    @property
    def libelle_zone(self):
        if not self.est_ciblee:
            return "Toute la commune"
        return libelle_zone_pour(self.zone_impactee, self.rayon_km)

    @property
    def rayon_metres(self):
        return int(round(float(self.rayon_km or RAYON_DEFAUT_KM) * 1000))

    def distance_depuis_km(self, latitude, longitude):
        return distance_gps_km(self.latitude, self.longitude, latitude, longitude)

    def concerne_resident(self, utilisateur=None, session=None):
        return alerte_concerne_resident(self, utilisateur=utilisateur, session=session)

    @property
    def est_long_communique(self):
        return est_communique_long(self.contenu)

    @property
    def resume_court(self):
        if self.resume_auto and self.resume_auto.strip():
            return self.resume_auto.strip()
        return generer_resume_automatique(self.contenu, self.titre)

    @property
    def stats_resume(self):
        return calculer_stats_resume(self.contenu, self.resume_court)

    @property
    def fiche_resume(self):
        return construire_fiche_resume(self)

    @property
    def badge_classe(self):
        """Retourne la classe CSS de badge appropriée selon l'urgence."""
        mapping = {
            self.Urgence.FAIBLE: 'badge-faible',
            self.Urgence.MOYENNE: 'badge-moyenne',
            self.Urgence.ELEVEE: 'badge-elevee',
            self.Urgence.CRITIQUE: 'badge-critique',
        }
        return mapping.get(self.niveau_urgence, 'badge-moyenne')
