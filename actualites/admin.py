from django.contrib import admin
from accounts.admin import smart_admin_site
from .models import Alerte


@admin.register(Alerte, site=smart_admin_site)
class AlerteAdmin(admin.ModelAdmin):
    list_display = ('titre', 'type_affiche', 'niveau_urgence', 'auteur', 'date_publication', 'date_expiration', 'est_active', 'piece_jointe')
    list_filter = ('type_alerte', 'niveau_urgence', 'date_publication', 'date_expiration')
    search_fields = ('titre', 'contenu', 'auteur__username', 'auteur__first_name', 'auteur__last_name')
    readonly_fields = ('date_publication', 'date_mise_a_jour', 'est_active')
    fieldsets = (
        ('Informations Générales', {
            'fields': ('type_alerte', 'titre', 'contenu', 'niveau_urgence', 'auteur', 'attributs')
        }),
        ('Localisation', {
            'fields': ('latitude', 'longitude')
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
