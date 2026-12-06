from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .classifier import analyser_incident
from .forms import IncidentForm, IncidentUpdateForm
from .models import CategorieIncident, Incident

A_VERIFIER = Q(photo_pertinente=False) | (
    Q(categorie_ia__isnull=False) & ~Q(categorie_ia=F("categorie"))
)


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
                analyser_incident(incident, photo) 

            incident.save()
            messages.success(request, "Votre signalement a bien été enregistré.")
            return redirect("incidents:list")
    else:
        form = IncidentForm()
    return render(request, "incidents/ajouter_incident.html", {"form": form})


@login_required
def liste_incidents(request):
    incidents = Incident.objects.filter(est_archive=False).select_related(
        "categorie", "categorie_ia", "auteur"
    )

    nb_a_verifier = 0
    a_verifier = False
    if request.user.is_staff:
        nb_a_verifier = incidents.filter(A_VERIFIER).count()
        a_verifier = request.GET.get("a_verifier") == "1"
        if a_verifier:
            incidents = incidents.filter(A_VERIFIER)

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
        "a_verifier": a_verifier,
        "nb_a_verifier": nb_a_verifier,
    }
    return render(request, "incidents/liste_incidents.html", context)


@login_required
def detail_incident(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    return render(request, "incidents/detail_incident.html", {"incident": incident})


@staff_member_required(login_url="accounts:login")
def modifier_incident(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    if request.method == "POST":
        form = IncidentUpdateForm(request.POST, request.FILES, instance=incident)
        if form.is_valid():
            form.save()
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
def archiver_incident(request, pk):
    incident = get_object_or_404(Incident, pk=pk, est_archive=False)
    incident.est_archive = True
    incident.save(update_fields=["est_archive"])
    messages.success(request, f"Le signalement « {incident.titre} » a été archivé.")
    return redirect("incidents:list")