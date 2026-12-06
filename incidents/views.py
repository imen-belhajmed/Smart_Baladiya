from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .classifier import analyser_incident
from .doublons import FENETRE_JOURS, RAYON_METRES, detecter_doublon
from .forms import IncidentForm, IncidentUpdateForm
from .models import CategorieIncident, Incident

# Alertes que l'agent doit vérifier
DOUBLON_ACTIF = Q(doublon_de__isnull=False, doublon_de__est_archive=False)
FILTRES_VERIF = {
    "doublons": DOUBLON_ACTIF,
    "photo": Q(photo_pertinente=False),
    "categorie": Q(categorie_ia__isnull=False) & ~Q(categorie_ia=F("categorie")),
}
A_VERIFIER = FILTRES_VERIF["doublons"] | FILTRES_VERIF["photo"] | FILTRES_VERIF["categorie"]


def _points_carte():
    """Un point par vrai problème : les doublons sont regroupés dans l'incident d'origine."""
    incidents = (
        Incident.objects.filter(est_archive=False)
        .filter(Q(doublon_de__isnull=True) | Q(doublon_de__est_archive=True))
        .select_related("categorie")
        .annotate(nb_similaires=Count("doublons", filter=Q(doublons__est_archive=False)))
    )
    return [
        {
            "titre": i.titre,
            "categorie": i.categorie.nom,
            "categorie_id": i.categorie_id,
            "statut": i.statut,
            "statut_label": i.get_statut_display(),
            "date": i.date_signalement.strftime("%d/%m/%Y"),
            "lat": float(i.latitude),
            "lng": float(i.longitude),
            "nb_similaires": i.nb_similaires,
            "url": reverse("incidents:detail", args=[i.pk]),
        }
        for i in incidents
    ]


def _recalculer_doublon(incident):
    """Efface puis recalcule le doublon d'un incident déjà enregistré."""
    incident.doublon_de = None
    incident.confiance_doublon = None
    incident.explication_doublon = ""
    resultat = detecter_doublon(incident)
    incident.save(update_fields=["doublon_de", "confiance_doublon", "explication_doublon"])
    return resultat


# ---------- CREATE ----------
@login_required
def ajouter_incident(request):
    if request.method == "POST":
        form = IncidentForm(request.POST, request.FILES)
        if form.is_valid():
            incident = form.save(commit=False)
            incident.auteur = request.user
            incident.statut = Incident.Statut.SIGNALE

            photo = form.cleaned_data.get("photo")
            if photo:
                analyser_incident(incident, photo)  # IA : classification de la photo
            detecter_doublon(incident, photo)       # IA : recherche de doublons

            incident.save()
            messages.success(request, "Votre signalement a bien été enregistré.")
            return redirect("incidents:list")
    else:
        form = IncidentForm()
    return render(
        request,
        "incidents/ajouter_incident.html",
        {"form": form, "points": _points_carte()},
    )


# ---------- READ ----------
@login_required
def liste_incidents(request):
    base = Incident.objects.filter(est_archive=False)
    incidents = (
        base.select_related("categorie", "categorie_ia", "doublon_de", "auteur")
        .annotate(nb_similaires=Count("doublons", filter=Q(doublons__est_archive=False)))
        .order_by("-date_signalement")
    )

    # Réservé aux agents : compteurs, filtres d'alertes, doublons masqués par défaut
    compteurs = {}
    verif = ""
    if request.user.is_staff:
        compteurs = {cle: base.filter(q).count() for cle, q in FILTRES_VERIF.items()}
        compteurs["tout"] = base.filter(A_VERIFIER).count()
        verif = request.GET.get("verif", "")
        if verif == "tout":
            incidents = incidents.filter(A_VERIFIER)
        elif verif in FILTRES_VERIF:
            incidents = incidents.filter(FILTRES_VERIF[verif])
        else:
            verif = ""
            incidents = incidents.exclude(DOUBLON_ACTIF)  # un seul rang par vrai problème

    statut = request.GET.get("statut", "")
    categorie = request.GET.get("categorie", "")
    if statut in Incident.Statut.values:
        incidents = incidents.filter(statut=statut)
    if categorie.isdigit():
        incidents = incidents.filter(categorie_id=int(categorie))

    context = {
        "incidents": incidents,
        "categories": CategorieIncident.objects.all(),
        "statuts": Incident.Statut.choices,
        "statut_actif": statut,
        "categorie_active": categorie,
        "verif": verif,
        "compteurs": compteurs,
    }
    return render(request, "incidents/liste_incidents.html", context)


@login_required
def detail_incident(request, pk):
    incident = get_object_or_404(
        Incident.objects.select_related("categorie", "categorie_ia", "doublon_de"),
        pk=pk, est_archive=False,
    )
    similaires = []
    nb_fusionnes = 0
    if request.user.is_staff:
        similaires = incident.doublons.filter(est_archive=False).select_related("auteur")
        nb_fusionnes = incident.doublons.filter(est_archive=True).count()
    return render(
        request,
        "incidents/detail_incident.html",
        {"incident": incident, "similaires": similaires, "nb_fusionnes": nb_fusionnes},
    )


@login_required
def carte_incidents(request):
    return render(request, "incidents/carte_incidents.html", {
        "points": _points_carte(),
        "categories": CategorieIncident.objects.all(),
        "statuts": Incident.Statut.choices,
    })


# ---------- UPDATE (agent) ----------
@staff_member_required(login_url="accounts:login")
def modifier_incident(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    if request.method == "POST":
        form = IncidentUpdateForm(request.POST, request.FILES, instance=incident)
        if form.is_valid():
            incident = form.save()
            # Position ou catégorie modifiée : on relance la recherche de doublons
            if {"latitude", "longitude", "categorie"} & set(form.changed_data):
                _recalculer_doublon(incident)
            messages.success(request, "L'incident a été mis à jour.")
            return redirect("incidents:detail", pk=incident.pk)
    else:
        form = IncidentUpdateForm(instance=incident)
    return render(
        request,
        "incidents/modifier_incident.html",
        {"form": form, "incident": incident},
    )


@staff_member_required(login_url="accounts:login")
@require_POST
def relancer_doublons(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    resultat = _recalculer_doublon(incident)
    if resultat == "ce":
        messages.success(request, "Doublon possible détecté : voir le panneau « Doublons ».")
    elif resultat == "autre":
        messages.success(request, "Un signalement plus récent a été marqué comme doublon de celui-ci.")
    else:
        messages.info(
            request,
            f"Aucun doublon trouvé (même catégorie, à moins de {RAYON_METRES} m, "
            f"à moins de {FENETRE_JOURS} jours d'écart).",
        )
    return redirect("incidents:detail", pk=incident.pk)


@staff_member_required(login_url="accounts:login")
@require_POST
def ignorer_doublon(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    incident.doublon_de = None
    incident.confiance_doublon = None
    incident.explication_doublon = ""
    incident.save(update_fields=["doublon_de", "confiance_doublon", "explication_doublon"])
    messages.success(request, "Ce signalement n'est plus considéré comme un doublon.")
    return redirect("incidents:detail", pk=incident.pk)


@staff_member_required(login_url="accounts:login")
@require_POST
def confirmer_doublon(request, pk):
    """Fusionne le doublon dans l'incident d'origine : il est archivé, l'original garde le compte."""
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    original = incident.doublon_actif
    if not original:
        return redirect("incidents:detail", pk=incident.pk)
    incident.est_archive = True
    incident.save(update_fields=["est_archive"])
    messages.success(request, f"Doublon fusionné dans « {original.titre} ».")
    return redirect("incidents:detail", pk=original.pk)


# ---------- DELETE / ARCHIVE (agent) ----------
@staff_member_required(login_url="accounts:login")
@staff_member_required(login_url="accounts:login")
@require_POST
def archiver_incident(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    incident.est_archive = True
    # un doublon archivé (supprimé) ne compte plus pour l'incident d'origine
    incident.doublon_de = None
    incident.confiance_doublon = None
    incident.explication_doublon = ""
    incident.save(update_fields=["est_archive", "doublon_de", "confiance_doublon", "explication_doublon"])
    messages.success(request, f"Le signalement « {incident.titre} » a été archivé.")
    return redirect("incidents:list")