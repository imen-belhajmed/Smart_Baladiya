from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from . import services


def personnel_requis(view_func):
    """Pages réservées aux agents municipaux et aux administrateurs."""
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not getattr(request.user, 'est_agent', False):
            messages.error(
                request,
                "Cet espace de pilotage est réservé aux agents municipaux et aux administrateurs.",
            )
            return redirect('home')
        return view_func(request, *args, **kwargs)
    return _wrapped


@personnel_requis
def tableau_bord(request):
    """Tableau de bord : chiffres clés de tous les modules."""
    return render(request, 'pilotage/tableau_bord.html', {
        'sections': services.indicateurs(),
        'resume_priorites': services.priorites()[:5],
        'repartition': services.repartition_charge(services.priorites()),
    })


@personnel_requis
def carte_globale(request):
    """Carte unique : incidents, étals, conteneurs et alertes."""
    points = services.points_carte()
    compteurs = services.compter_par_calque(points)
    calques = [
        {'cle': cle, 'libelle': libelle, 'couleur': couleur, 'nb': compteurs[cle]}
        for cle, libelle, couleur in services.CALQUES
    ]
    return render(request, 'pilotage/carte.html', {'points': points, 'calques': calques})


@personnel_requis
def priorites_ia(request):
    """Système de priorité : liste unique classée par urgence."""
    items = services.priorites()
    niveau = request.GET.get('niveau', '')
    module = request.GET.get('module', '')
    if niveau:
        items = [i for i in items if i['niveau'] == niveau]
    if module:
        items = [i for i in items if i['module'] == module]
    return render(request, 'pilotage/priorites.html', {
        'items': items,
        'niveau_choisi': niveau,
        'module_choisi': module,
        'modules': services.MODULES_PRIORITE,
        'repartition': services.repartition_charge(services.priorites()),
        'regles': services.REGLES_SCORE,
    })


@personnel_requis
def predictions(request):
    """Prédiction des incidents et des besoins municipaux."""
    incidents = services.previsions_incidents()
    permis = services.previsions_demande_permis()
    conteneurs = services.previsions_conteneurs()
    return render(request, 'pilotage/predictions.html', {
        'zones_risque': services.zones_a_risque(),
        'incidents': incidents,
        'permis': permis,
        'conteneurs': conteneurs,
        'graphique_incidents': incidents.get('graphique') if incidents else None,
    })
