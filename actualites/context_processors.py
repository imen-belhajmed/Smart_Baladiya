from django.db.models import Case, IntegerField, Value, When
from django.utils import timezone
from .alert_types import (
    ZONES_COMMUNE,
    alerte_concerne_localisation,
    distance_alerte_resident_km,
    extraire_localisation_resident,
)
from .models import Alerte


def _ordre_priorite_urgence():
    return Case(
        When(niveau_urgence=Alerte.Urgence.CRITIQUE, then=Value(4)),
        When(niveau_urgence=Alerte.Urgence.ELEVEE, then=Value(3)),
        When(niveau_urgence=Alerte.Urgence.MOYENNE, then=Value(2)),
        default=Value(1),
        output_field=IntegerField(),
    )


def alerte_urgente_contexte(request):
    """
    Fournit au template global base.html les alertes actives adaptées à la zone
    géographique du résident (bandeau d'alerte urgente + alertes ciblées locales).
    """
    resident_loc = extraire_localisation_resident(
        utilisateur=getattr(request, 'user', None),
        session=getattr(request, 'session', None),
    )
    alerte_urgente = None
    alerte_urgente_distance_km = None
    alertes_zone_resident = []
    alertes_ciblees_actives_total = 0

    try:
        maintenant = timezone.now()
        Alerte.objects.filter(est_active=True, date_expiration__lte=maintenant).update(est_active=False)

        actives = list(
            Alerte.objects.filter(
                est_active=True,
                date_expiration__gt=maintenant,
            )
            .annotate(priorite_urgence=_ordre_priorite_urgence())
            .order_by('-priorite_urgence', '-date_publication')
        )

        alertes_ciblees_actives_total = sum(1 for a in actives if a.est_ciblee)

        for alerte in actives:
            if not alerte_concerne_localisation(alerte, resident_loc):
                continue
            dist = distance_alerte_resident_km(alerte, resident_loc)
            if (
                alerte_urgente is None
                and alerte.niveau_urgence in (Alerte.Urgence.CRITIQUE, Alerte.Urgence.ELEVEE)
            ):
                alerte_urgente = alerte
                alerte_urgente_distance_km = dist
            if alerte.est_ciblee:
                alertes_zone_resident.append({
                    'alerte': alerte,
                    'distance_km': dist,
                })
    except Exception:
        alerte_urgente = None
        alerte_urgente_distance_km = None
        alertes_zone_resident = []
        alertes_ciblees_actives_total = 0

    return {
        'alerte_urgente_bandeau': alerte_urgente,
        'alerte_urgente_distance_km': alerte_urgente_distance_km,
        'alertes_zone_resident': alertes_zone_resident,
        'resident_localisation': resident_loc,
        'zones_ciblage_disponibles': ZONES_COMMUNE,
        'alertes_ciblees_actives_total': alertes_ciblees_actives_total,
    }
