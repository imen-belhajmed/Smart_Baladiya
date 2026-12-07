from django.contrib import admin
from accounts.admin import smart_admin_site
from .models import Alerte


@admin.register(Alerte, site=smart_admin_site)
class AlerteAdmin(admin.ModelAdmin):
    list_display = ('titre', 'type_affiche', 'niveau_urgence', 'portee_diffusion', 'zone_impactee', 'auteur', 'date_publication', 'date_expiration', 'est_active', 'piece_jointe')
    list_filter = ('type_alerte', 'niveau_urgence', 'portee_diffusion', 'zone_impactee', 'date_publication', 'date_expiration')
    search_fields = ('titre', 'contenu', 'type_personnalise', 'auteur__username', 'auteur__first_name', 'auteur__last_name')
    readonly_fields = ('date_publication', 'date_mise_a_jour', 'est_active', 'resume_auto', 'details_specifiques')
    fieldsets = (
        ('Informations Générales', {
            'fields': ('type_alerte', 'type_personnalise', 'titre', 'contenu', 'resume_auto', 'niveau_urgence', 'auteur', 'attributs', 'details_specifiques')
        }),
        ('Ciblage & Localisation', {
            'fields': ('portee_diffusion', 'zone_impactee', 'rayon_km', 'latitude', 'longitude')
        }),
        ('Validité & Fichiers', {
            'fields': ('date_expiration', 'piece_jointe', 'est_active')
        }),
        ('Métadonnées', {
            'fields': ('date_publication', 'date_mise_a_jour'),
            'classes': ('collapse',)
        }),
    )

    def type_affiche(self, obj):
        return obj.libelle_type
    type_affiche.short_description = "Type"

    def est_active(self, obj):
        return obj.est_active
    est_active.boolean = True
    est_active.short_description = "Active ?"
