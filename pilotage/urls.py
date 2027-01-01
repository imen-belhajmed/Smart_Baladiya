from django.urls import path

from . import views

app_name = 'pilotage'

urlpatterns = [
    path('', views.tableau_bord, name='tableau_bord'),
    path('carte/', views.carte_globale, name='carte'),
    path('priorites/', views.priorites_ia, name='priorites'),
    path('predictions/', views.predictions, name='predictions'),
]
