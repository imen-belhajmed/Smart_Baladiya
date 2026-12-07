from decimal import Decimal, InvalidOperation
import json
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from .alert_types import (
    PorteeDiffusion,
    RAYON_DEFAUT_KM,
    SESSION_LAT_KEY,
    SESSION_LNG_KEY,
    SESSION_ZONE_KEY,
    ZONES_COMMUNE,
    ZONES_PAR_CODE,
    alerte_concerne_localisation,
    distance_alerte_resident_km,
    extraire_localisation_resident,
    zone_par_code,
)
from .forms import AlerteForm, MaZoneForm
from .models import Alerte
from .summarizer import (
    SEUIL_CARACTERES_LONG,
    SEUIL_MOTS_LONG,
    calculer_stats_resume,
    est_communique_long,
    generer_resume_automatique,
)
from .types_alerte import CATALOGUE, CHOIX_TYPES


@staff_member_required(login_url='accounts:login')
def creer_alerte(request):
    """
    Vue réservée aux agents municipaux et administrateurs
    permettant de créer et publier une annonce ou alerte officielle.
    """
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        messages.error(request, "Accès refusé : la publication d'alertes est strictement réservée aux agents municipaux.")
        return redirect('actualites:list')

    if request.method == 'POST':
        form = AlerteForm(request.POST, request.FILES)
        if form.is_valid():
            alerte = form.save(commit=False)
            alerte.auteur = request.user
            alerte.save()
            messages.success(request, f"L'alerte officielle « {alerte.titre} » a été publiée avec succès.")
            return redirect('actualites:detail_alerte', pk=alerte.pk)
        else:
            messages.error(request, "Veuillez corriger les erreurs ci-dessous avant de publier l'alerte.")
    else:
        form = AlerteForm()

    return render(request, 'actualities/creer_alerte.html', {
        'form': form,
        'catalogue': CATALOGUE,
        'zones_commune': ZONES_COMMUNE,
    })


def liste_alertes(request):
    """
    Vue publique du fil d'actualités et des alertes officielles.
    Filtre les alertes actives, applique le ciblage géographique pour les résidents
    et propose des filtres par mot-clé, type, urgence et zone impactée.
    """
    maintenant = timezone.now()
    Alerte.objects.filter(est_active=True, date_expiration__lte=maintenant).update(est_active=False)

    statut = request.GET.get('statut', 'actives')
    urgence_filtre = request.GET.get('urgence', '').strip()
    type_filtre = request.GET.get('type', '').strip()
    zone_filtre = request.GET.get('zone', '').strip()
    portee_filtre = request.GET.get('portee', '').strip()
    recherche = request.GET.get('q', '').strip()

    est_agent = request.user.is_authenticated and (
        request.user.is_superuser or getattr(request.user, 'est_agent', False)
    )
    resident_loc = extraire_localisation_resident(
        utilisateur=request.user,
        session=request.session,
    )

    if statut == 'archives':
        alertes = Alerte.objects.filter(est_active=False)
    elif statut == 'toutes':
        alertes = Alerte.objects.all()
    else:
        alertes = Alerte.objects.filter(est_active=True)

    if recherche:
        codes_types = [
            type_def['code'] for type_def in CATALOGUE
            if recherche.lower() in type_def['label'].lower()
        ]
        codes_zones = [
            zone['code'] for zone in ZONES_COMMUNE
            if recherche.lower() in zone['label'].lower()
        ]
        alertes = alertes.filter(
            Q(titre__icontains=recherche)
            | Q(contenu__icontains=recherche)
            | Q(type_alerte__in=codes_types)
            | Q(type_personnalise__icontains=recherche)
            | Q(attributs__nom_type__icontains=recherche)
            | Q(zone_impactee__in=codes_zones)
        )

    if urgence_filtre and urgence_filtre in dict(Alerte.Urgence.choices):
        alertes = alertes.filter(niveau_urgence=urgence_filtre)

    if type_filtre and type_filtre in dict(CHOIX_TYPES):
        alertes = alertes.filter(type_alerte=type_filtre)
    else:
        type_filtre = ''

    if portee_filtre and portee_filtre in dict(PorteeDiffusion.choices):
        alertes = alertes.filter(portee_diffusion=portee_filtre)
    else:
        portee_filtre = ''

    if zone_filtre and zone_filtre in ZONES_PAR_CODE:
        alertes = alertes.filter(zone_impactee=zone_filtre)
    else:
        zone_filtre = ''

    toutes_candidates = list(alertes.order_by('-date_publication'))

    if est_agent:
        alertes_liste = toutes_candidates
        nb_alertes_hors_zone = 0
    else:
        alertes_liste = [
            item for item in toutes_candidates
            if alerte_concerne_localisation(item, resident_loc)
        ]
        nb_alertes_hors_zone = len(toutes_candidates) - len(alertes_liste)

    for item in alertes_liste:
        item.distance_resident_km = distance_alerte_resident_km(item, resident_loc)

    urgentes_actives = list(
        Alerte.objects.filter(
            est_active=True,
            niveau_urgence__in=[Alerte.Urgence.CRITIQUE, Alerte.Urgence.ELEVEE],
            date_expiration__gt=maintenant,
        ).order_by('-niveau_urgence', '-date_publication')
    )
    if est_agent:
        alerte_urgente_vedette = urgentes_actives[0] if urgentes_actives else None
    else:
        urgentes_locales = [
            a for a in urgentes_actives if alerte_concerne_localisation(a, resident_loc)
        ]
        alerte_urgente_vedette = urgentes_locales[0] if urgentes_locales else None

    echeances_qs = Alerte.objects.filter(
        est_active=True,
        date_expiration__gt=maintenant,
    ).order_by('date_expiration')
    if est_agent:
        prochaines_echeances = list(echeances_qs[:5])
    else:
        prochaines_echeances = [
            a for a in echeances_qs if alerte_concerne_localisation(a, resident_loc)
        ][:5]

    nb_resumes_disponibles = sum(1 for item in alertes_liste if item.est_long_communique)
    ma_zone_form = MaZoneForm(initial={
        'zone_residence': resident_loc['zone_code'],
        'latitude': resident_loc['latitude'] if resident_loc['gps_explicite'] else None,
        'longitude': resident_loc['longitude'] if resident_loc['gps_explicite'] else None,
    })

    return render(request, 'actualities/liste_alertes.html', {
        'alertes': alertes_liste,
        'alerte_urgente_vedette': alerte_urgente_vedette,
        'prochaines_echeances': prochaines_echeances,
        'urgence_active': urgence_filtre,
        'statut_actif': statut,
        'recherche': recherche,
        'type_actif': type_filtre,
        'zone_active': zone_filtre,
        'portee_active': portee_filtre,
        'types_alerte': CATALOGUE,
        'zones_commune': ZONES_COMMUNE,
        'portees': PorteeDiffusion.choices,
        'urgences': Alerte.Urgence.choices,
        'total_actives': Alerte.objects.filter(est_active=True).count(),
        'total_archives': Alerte.objects.filter(est_active=False).count(),
        'nb_resumes_disponibles': nb_resumes_disponibles,
        'nb_alertes_hors_zone': nb_alertes_hors_zone,
        'est_agent': est_agent,
        'ma_zone_form': ma_zone_form,
    })


def detail_alerte(request, pk):
    """
    Vue publique de détail d'une alerte ou annonce municipale.
    Affiche la fiche « L'essentiel », la zone ciblée sur carte avec périmètre
    et une bascule entre résumé court et texte intégral.
    """
    alerte = get_object_or_404(Alerte, pk=pk)
    fiche_resume = alerte.fiche_resume
    mode = (request.GET.get('mode') or '').strip().lower()
    if mode in ('court', 'complet'):
        mode_lecture = mode
    else:
        mode_lecture = 'court' if fiche_resume['est_long'] else 'complet'

    resident_loc = extraire_localisation_resident(
        utilisateur=request.user,
        session=request.session,
    )
    distance_resident_km = distance_alerte_resident_km(alerte, resident_loc)
    concerne_resident = alerte_concerne_localisation(alerte, resident_loc)

    return render(request, 'actualities/detail_alerte.html', {
        'alerte': alerte,
        'fiche_resume': fiche_resume,
        'mode_lecture': mode_lecture,
        'distance_resident_km': distance_resident_km,
        'concerne_resident': concerne_resident,
    })


@require_POST
def definir_ma_zone(request):
    """Enregistre la zone ou position GPS d'un résident en session et sur son profil."""
    prochaine_url = request.POST.get('next') or ''
    if not prochaine_url or not url_has_allowed_host_and_scheme(
        prochaine_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        prochaine_url = None

    if request.POST.get('effacer') == '1':
        for cle in (SESSION_ZONE_KEY, SESSION_LAT_KEY, SESSION_LNG_KEY):
            request.session.pop(cle, None)
        if request.user.is_authenticated:
            request.user.zone_residence = ''
            request.user.latitude = None
            request.user.longitude = None
            request.user.save(update_fields=['zone_residence', 'latitude', 'longitude'])
        messages.info(request, "Votre secteur géographique a été réinitialisé.")
        return redirect(prochaine_url) if prochaine_url else redirect('actualites:list')

    form = MaZoneForm(request.POST)
    if form.is_valid():
        zone_code = (form.cleaned_data.get('zone_residence') or '').strip()
        lat = form.cleaned_data.get('latitude')
        lng = form.cleaned_data.get('longitude')

        if zone_code:
            request.session[SESSION_ZONE_KEY] = zone_code
        else:
            request.session.pop(SESSION_ZONE_KEY, None)

        if lat is not None and lng is not None:
            request.session[SESSION_LAT_KEY] = str(lat)
            request.session[SESSION_LNG_KEY] = str(lng)
        else:
            request.session.pop(SESSION_LAT_KEY, None)
            request.session.pop(SESSION_LNG_KEY, None)

        if request.user.is_authenticated:
            request.user.zone_residence = zone_code
            request.user.latitude = lat
            request.user.longitude = lng
            request.user.save(update_fields=['zone_residence', 'latitude', 'longitude'])

        zone_def = zone_par_code(zone_code)
        libelle = zone_def['label'] if zone_def else 'position GPS personnalisée'
        if zone_code or lat is not None:
            messages.success(request, f"Votre secteur pour les alertes ciblées est réglé sur : {libelle}.")
        else:
            messages.info(request, "Aucun secteur enregistré.")
    else:
        messages.error(request, "Coordonnées géographiques invalides pour votre secteur.")

    return redirect(prochaine_url) if prochaine_url else redirect('actualites:list')


@login_required(login_url='accounts:login')
def api_residents_zone(request):
    """Estime en JSON le nombre de résidents concernés par un ciblage géographique."""
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        return JsonResponse(
            {'error': "Accès refusé : estimation réservée aux agents municipaux."},
            status=403,
        )

    donnees = request.POST if request.method == 'POST' else request.GET
    portee = (donnees.get('portee_diffusion') or PorteeDiffusion.COMMUNE).strip()
    zone_code = (donnees.get('zone_impactee') or '').strip()

    def _dec(nom):
        brut = (donnees.get(nom) or '').strip().replace(',', '.')
        if not brut:
            return None
        try:
            return Decimal(brut)
        except InvalidOperation:
            return None

    lat = _dec('latitude')
    lng = _dec('longitude')
    rayon = _dec('rayon_km') or Decimal(str(RAYON_DEFAUT_KM))

    zone_def = zone_par_code(zone_code)
    if portee == PorteeDiffusion.ZONE and zone_def and lat is None and lng is None:
        lat = Decimal(f"{zone_def['latitude']:.6f}")
        lng = Decimal(f"{zone_def['longitude']:.6f}")

    simulee = Alerte(
        portee_diffusion=portee if portee in dict(PorteeDiffusion.choices) else PorteeDiffusion.COMMUNE,
        zone_impactee=zone_code if zone_code in ZONES_PAR_CODE else '',
        rayon_km=rayon,
        latitude=lat,
        longitude=lng,
    )

    UserModel = get_user_model()
    actifs = list(UserModel.objects.filter(is_active=True))
    total_comptes = len(actifs)
    total_localises = 0
    residents_concernes = 0

    for compte in actifs:
        loc = extraire_localisation_resident(utilisateur=compte)
        if loc['configuree']:
            total_localises += 1
        if simulee.est_ciblee:
            if alerte_concerne_localisation(simulee, loc):
                residents_concernes += 1
        else:
            residents_concernes += 1

    return JsonResponse({
        'est_ciblee': simulee.est_ciblee,
        'libelle_zone': simulee.libelle_zone,
        'rayon_km': float(rayon),
        'residents_concernes': residents_concernes,
        'total_localises': total_localises,
        'total_comptes': total_comptes,
    })


@login_required(login_url='accounts:login')
@require_POST
def previsualiser_resume(request):
    """Prévisualise le résumé automatique et les statistiques de réduction en JSON."""
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        return JsonResponse(
            {'error': "Accès refusé : la prévisualisation est réservée aux agents municipaux."},
            status=403,
        )

    titre = request.POST.get('titre', '')
    contenu = request.POST.get('contenu', '')
    if not contenu and request.content_type == 'application/json':
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            payload = {}
        titre = payload.get('titre', '')
        contenu = payload.get('contenu', '')

    est_long = est_communique_long(contenu)
    resume = generer_resume_automatique(contenu, titre) if est_long else ''
    stats = calculer_stats_resume(contenu, resume)

    return JsonResponse({
        'est_long': est_long,
        'resume': resume,
        'stats': stats,
        'seuil_caracteres': SEUIL_CARACTERES_LONG,
        'seuil_mots': SEUIL_MOTS_LONG,
    })


@login_required(login_url='accounts:login')
def modifier_alerte(request, pk):
    """
    Vue réservée aux agents municipaux et administrateurs
    permettant de modifier le contenu d'un communiqué ou d'une alerte.
    L'enregistrement actualise automatiquement l'horodatage de révision (date_mise_a_jour via auto_now=True).
    """
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        messages.error(request, "Accès refusé : la modification d'alertes est strictement réservée aux agents municipaux.")
        return redirect('actualites:list')

    alerte = get_object_or_404(Alerte, pk=pk)

    if request.method == 'POST':
        form = AlerteForm(request.POST, request.FILES, instance=alerte)
        if form.is_valid():
            form.save()
            messages.success(request, f"Le communiqué officiel « {alerte.titre} » a été mis à jour avec succès.")
            return redirect('actualites:detail_alerte', pk=alerte.pk)
        else:
            messages.error(request, "Veuillez corriger les erreurs ci-dessous avant d'enregistrer.")
    else:
        form = AlerteForm(instance=alerte)

    return render(request, 'actualities/modifier_alerte.html', {
        'form': form,
        'alerte': alerte,
        'catalogue': CATALOGUE,
        'zones_commune': ZONES_COMMUNE,
    })


@login_required(login_url='accounts:login')
def supprimer_alerte(request, pk):
    """
    Vue réservée aux agents municipaux et administrateurs
    permettant la suppression définitive ou l'archivage sécurisé (soft-delete est_active=False).
    """
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        messages.error(request, "Accès refusé : la suppression d'alertes est strictement réservée aux agents municipaux.")
        return redirect('actualites:list')

    alerte = get_object_or_404(Alerte, pk=pk)

    if request.method == 'POST':
        action = request.POST.get('action', 'supprimer')
        if action == 'archiver':
            alerte.est_active = False
            alerte.save()
            messages.success(request, f"L'alerte officielle « {alerte.titre} » a été archivée avec succès.")
        else:
            titre = alerte.titre
            alerte.delete()
            messages.success(request, f"L'alerte officielle « {titre} » a été définitivement supprimée.")
        return redirect('actualites:list')

    return render(request, 'actualities/supprimer_alerte.html', {
        'alerte': alerte,
    })


@login_required(login_url='accounts:login')
def archiver_alerte(request, pk):
    """
    Action dédiée d'archivage sécurisé (soft-delete est_active=False)
    sans suppression définitive de la base de données.
    """
    if not (request.user.is_superuser or getattr(request.user, 'est_agent', False)):
        messages.error(request, "Accès refusé : l'archivage d'alertes est strictement réservé aux agents municipaux.")
        return redirect('actualites:list')

    alerte = get_object_or_404(Alerte, pk=pk)

    if request.method == 'POST':
        alerte.est_active = False
        alerte.save()
        messages.success(request, f"L'alerte officielle « {alerte.titre} » a été archivée avec succès.")
    return redirect('actualites:list')
