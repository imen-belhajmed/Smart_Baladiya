from django.contrib.auth.models import AbstractUser
from django.db import models

class User(AbstractUser):
    class Role(models.TextChoices):
        CITOYEN = 'citoyen', 'Citoyen'
        COMMERCANT = 'commercant', 'Commerçant'
        AGENT = 'agent', 'Agent municipal'
        CONTROLEUR = 'controleur', 'Contrôleur de marché'
        MODERATEUR = 'moderateur', 'Modérateur'
        COLLECTE = 'collecte', 'Agent de collecte'
        ADMIN = 'admin', 'Administrateur'

    PUBLIC_ROLE_CHOICES = (
        (Role.CITOYEN, Role.CITOYEN.label),
        (Role.COMMERCANT, Role.COMMERCANT.label),
        (Role.AGENT, Role.AGENT.label),
        (Role.CONTROLEUR, Role.CONTROLEUR.label),
        (Role.MODERATEUR, Role.MODERATEUR.label),
        (Role.COLLECTE, Role.COLLECTE.label),
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CITOYEN,
    )
    requested_role = models.CharField(
        max_length=20,
        choices=PUBLIC_ROLE_CHOICES,
        blank=True,
        verbose_name="Rôle demandé",
    )
    telephone = models.CharField(max_length=15, blank=True)

    @property
    def est_agent(self):
        return self.is_superuser or self.role in (self.Role.AGENT, self.Role.ADMIN)

    @property
    def est_administrateur(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    def get_role_display(self):
        if self.is_superuser:
            return self.Role.ADMIN.label
        return dict(self.Role.choices).get(self.role, self.role)

    def save(self, *args, **kwargs):
        if self.role in (self.Role.AGENT, self.Role.ADMIN) and not self.is_staff:
            self.is_staff = True
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"is_staff"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.get_full_name() or self.username
