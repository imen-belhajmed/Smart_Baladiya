from django.conf import settings
from django.db import models


class CategorieIncident(models.Model):
    nom = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = "Catégorie d'incident"
        verbose_name_plural = "Catégories d'incident"
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class Incident(models.Model):
    class Statut(models.TextChoices):
        SIGNALE = "signale", "Signalé"
        EN_COURS = "en_cours", "En cours"
        RESOLU = "resolu", "Résolu"

    titre = models.CharField(max_length=200)
    categorie = models.ForeignKey(
        CategorieIncident, on_delete=models.PROTECT, related_name="incidents"
    )
    description = models.TextField()
    statut = models.CharField(
        max_length=20, choices=Statut.choices, default=Statut.SIGNALE
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    photo = models.ImageField(upload_to="incidents/%Y/%m/", blank=True, null=True)
    date_signalement = models.DateTimeField(auto_now_add=True)
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="incidents"
    )
    est_archive = models.BooleanField(default=False)

    # Résultat de l'analyse IA de la photo (rempli par le serveur, jamais par le citoyen)
    categorie_ia = models.ForeignKey(
        CategorieIncident, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    confiance_ia = models.PositiveSmallIntegerField(null=True, blank=True)
    photo_pertinente = models.BooleanField(null=True, blank=True)  # None = non analysée
    explication_ia = models.CharField(max_length=200, blank=True)

    # Détection de doublons (rempli par le serveur, jamais par le citoyen)
    doublon_de = models.ForeignKey(
        "self", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="doublons",
    )
    confiance_doublon = models.PositiveSmallIntegerField(null=True, blank=True)
    explication_doublon = models.CharField(max_length=200, blank=True)

    @property
    def doublon_actif(self):
        """L'incident d'origine, si celui-ci est un doublon et que l'original n'est pas archivé."""
        original = self.doublon_de
        return original if original and not original.est_archive else None

    @property
    def categorie_divergente(self):
        return bool(self.categorie_ia_id and self.categorie_ia_id != self.categorie_id)

    class Meta:
        ordering = ["-date_signalement"]

    def __str__(self):
        return f"{self.titre} ({self.get_statut_display()})"