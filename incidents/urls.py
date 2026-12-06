from django.urls import path

from . import views

app_name = "incidents"

urlpatterns = [
    path("", views.liste_incidents, name="list"),
    path("ajouter/", views.ajouter_incident, name="ajouter"),
    path("carte/", views.carte_incidents, name="carte"),
    path("<int:pk>/", views.detail_incident, name="detail"),
    path("<int:pk>/modifier/", views.modifier_incident, name="modifier"),
    path("<int:pk>/archiver/", views.archiver_incident, name="archiver"),
    path("<int:pk>/pas-doublon/", views.ignorer_doublon, name="pas_doublon"),
    path("<int:pk>/confirmer-doublon/", views.confirmer_doublon, name="confirmer_doublon"),
    path("<int:pk>/relancer-doublons/", views.relancer_doublons, name="relancer_doublons"),
]