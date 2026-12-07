from io import BytesIO
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
import qrcode


class Commercant(models.Model):
    utilisateur = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='profil_commercant',
    )
    nom = models.CharField(max_length=100)
    prenom = models.CharField(max_length=100)
    cin = models.CharField("CIN", max_length=8, unique=True)
    telephone = models.CharField(max_length=15, blank=True)
    activite = models.CharField("Type d'activité", max_length=100)
    besoin_eau = models.BooleanField("Besoin en eau", default=False)
    besoin_electricite = models.BooleanField("Besoin en électricité", default=False)
    surface_souhaitee = models.DecimalField(
        "Surface souhaitée (m²)",
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    actif = models.BooleanField("Actif", default=True)

    class Meta:
        ordering = ['nom', 'prenom']

    def __str__(self):
        return f"{self.prenom} {self.nom}"


class Emplacement(models.Model):
    class Statut(models.TextChoices):
        LIBRE = 'libre', 'Libre'
        RESERVE = 'reserve', 'Réservé'

    class CategorieZone(models.TextChoices):
        CENTRE_VILLE = 'centre_ville', 'Centre-ville'
        MARCHE_COUVERT = 'marche_couvert', 'Marché couvert'
        QUARTIER = 'quartier', 'Quartier / Proximité'
        PERIPHERIE = 'peripherie', 'Périphérie'

    numero = models.CharField("Numéro", max_length=20)
    zone = models.CharField(max_length=100)
    categorie_zone = models.CharField(
        "Catégorie de zonage",
        max_length=20,
        choices=CategorieZone.choices,
        default=CategorieZone.CENTRE_VILLE,
    )
    activite = models.CharField("Type d'activité", max_length=100)
    a_eau = models.BooleanField("Point d'eau disponible", default=False)
    a_electricite = models.BooleanField("Branchement électrique", default=False)
    autres_equipements = models.CharField(
        "Autres équipements",
        max_length=255,
        blank=True,
        default="",
    )
    surface_m2 = models.DecimalField(
        "Surface (m²)",
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    statut = models.CharField(
        max_length=10, choices=Statut.choices, default=Statut.LIBRE
    )
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )

    class Meta:
        ordering = ['zone', 'numero']
        constraints = [
            models.UniqueConstraint(
                fields=['zone', 'numero'], name='emplacement_unique_par_zone'
            )
        ]

    def __str__(self):
        return f"Étal {self.numero} - {self.zone}"


class Permis(models.Model):
    class Statut(models.TextChoices):
        ACTIF = 'actif', 'Actif'
        SUSPENDU = 'suspendu', 'Suspendu'
        ANNULE = 'annule', 'Annulé'
        EXPIRE = 'expire', 'Expiré'

    commercant = models.ForeignKey(
        Commercant, on_delete=models.PROTECT, related_name='permis'
    )
    emplacement = models.ForeignKey(
        Emplacement, on_delete=models.PROTECT, related_name='permis'
    )
    date_debut = models.DateField("Date de début")
    date_fin = models.DateField("Date de fin")
    statut = models.CharField(
        max_length=10, choices=Statut.choices, default=Statut.ACTIF
    )
    code = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Pas de "default" ici : un default calculé sur un champ unique donnerait
    # le même UUID à tous les permis existants lors de la migration.
    # Le jeton est généré dans save().
    token_verification = models.UUIDField(
        unique=True, editable=False, null=True, blank=True
    )
    qr_code = models.ImageField(
        upload_to='permis/qr_codes/', blank=True, null=True
    )
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='permis_crees',
    )
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']
        verbose_name_plural = 'permis'

    @property
    def est_valide(self):
        aujourdhui = timezone.localdate()
        return (
            self.statut == self.Statut.ACTIF
            and self.date_debut <= aujourdhui <= self.date_fin
        )

    @property
    def statut_reel(self):
        if self.statut == self.Statut.ANNULE:
            return 'annule'
        if self.statut == self.Statut.SUSPENDU:
            return 'suspendu'
        aujourdhui = timezone.localdate()
        if self.statut == self.Statut.EXPIRE or aujourdhui > self.date_fin:
            return 'expire'
        if self.statut == self.Statut.ACTIF and self.date_debut <= aujourdhui <= self.date_fin:
            return 'valide'
        return 'en_attente'

    def get_verification_path(self):
        try:
            return reverse('marches:verifier_permis', kwargs={'token': self.token_verification})
        except NoReverseMatch:
            return f"/marches/verifier/{self.token_verification}/"

    def generer_qr_code(self, base_url=""):
        # Le QR doit contenir une adresse complète pour qu'un téléphone puisse
        # l'ouvrir. On utilise SITE_URL (settings.py) si elle existe.
        base_url = base_url or getattr(settings, 'SITE_URL', 'http://127.0.0.1:8000')
        contenu_qr = f"{base_url.rstrip('/')}{self.get_verification_path()}"

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=3,
        )
        qr.add_data(contenu_qr)
        qr.make(fit=True)

        img = qr.make_image(fill_color="#0f172a", back_color="white")
        buffer = BytesIO()
        img.save(buffer, format="PNG")
        nom_fichier = f"permis_{self.token_verification}.png"
        self.qr_code.save(nom_fichier, ContentFile(buffer.getvalue()), save=False)

    def clean(self):
        if not (self.date_debut and self.date_fin):
            return
        if self.date_fin <= self.date_debut:
            raise ValidationError(
                "La date de fin doit être après la date de début."
            )
        if self.emplacement_id and self.statut in (
            self.Statut.ACTIF,
            self.Statut.SUSPENDU,
        ):
            conflit = Permis.objects.filter(
                emplacement_id=self.emplacement_id,
                statut__in=[self.Statut.ACTIF, self.Statut.SUSPENDU],
                date_debut__lte=self.date_fin,
                date_fin__gte=self.date_debut,
            ).exclude(pk=self.pk)
            if conflit.exists():
                raise ValidationError(
                    "Cet emplacement a déjà un permis sur cette période."
                )

    def save(self, *args, **kwargs):
        if not self.token_verification:
            self.token_verification = uuid.uuid4()
            # Si la sauvegarde est partielle (update_fields), on y ajoute le
            # jeton pour qu'il soit bien enregistré en base avec le QR code.
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'token_verification'}

        est_creation = self.pk is None
        super().save(*args, **kwargs)

        if est_creation or not self.qr_code:
            self.generer_qr_code()
            super().save(update_fields=['qr_code'])

    def __str__(self):
        return f"Permis {self.commercant} - {self.emplacement}"


class Notification(models.Model):
    destinataire = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications_marches',
    )
    permis = models.ForeignKey(
        Permis, null=True, blank=True, on_delete=models.SET_NULL
    )
    message = models.CharField(max_length=255)
    lue = models.BooleanField(default=False)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']

    def __str__(self):
        return f"{self.destinataire} : {self.message[:40]}"


class DemandePermis(models.Model):
    class Statut(models.TextChoices):
        EN_ATTENTE = 'en_attente', 'En attente'
        ACCEPTEE = 'acceptee', 'Acceptée'
        REFUSEE = 'refusee', 'Refusée'

    commercant = models.ForeignKey(
        Commercant, on_delete=models.CASCADE, related_name='demandes_permis'
    )
    zone_souhaitee = models.CharField("Zone souhaitée", max_length=100)
    activite = models.CharField("Type d'activité", max_length=100)
    equipements_demandes = models.CharField(
        "Équipements & raccordements demandés",
        max_length=255,
        blank=True,
        default="",
    )
    date_debut_souhaitee = models.DateField("Date de début souhaitée")
    duree_jours = models.PositiveIntegerField("Durée souhaitée (jours)", default=30)
    commentaire = models.TextField("Commentaire", blank=True)
    statut = models.CharField(
        max_length=15, choices=Statut.choices, default=Statut.EN_ATTENTE
    )
    motif_refus = models.CharField("Motif de refus", max_length=255, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']

    def __str__(self):
        return f"Demande {self.commercant} ({self.get_statut_display()})"