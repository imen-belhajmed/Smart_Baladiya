from django.urls import path
from . import views

app_name = 'actualites'

urlpatterns = [
    path('', views.liste_alertes, name='list'),
    path('ma-zone/', views.definir_ma_zone, name='definir_ma_zone'),
    path('alertes/', views.liste_alertes, name='liste_alertes'),
    path('alertes/creer/', views.creer_alerte, name='creer_alerte'),
    path('alertes/apercu-resume/', views.previsualiser_resume, name='previsualiser_resume'),
    path('alertes/residents-zone/', views.api_residents_zone, name='api_residents_zone'),
    path('alertes/<int:pk>/', views.detail_alerte, name='detail_alerte'),
    path('alertes/<int:pk>/modifier/', views.modifier_alerte, name='modifier_alerte'),
    path('alertes/<int:pk>/supprimer/', views.supprimer_alerte, name='supprimer_alerte'),
    path('alertes/<int:pk>/archiver/', views.archiver_alerte, name='archiver_alerte'),
]

