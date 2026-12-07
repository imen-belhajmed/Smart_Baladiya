import unicodedata
from decimal import Decimal

from .models import Emplacement, Permis


def _normaliser_texte(texte: str) -> str:
    """Minuscules + suppression des accents pour comparer proprement zones et activités."""
    if not texte:
        return ""
    texte = unicodedata.normalize("NFD", texte.strip().lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def _correspondance_texte(source: str, cible: str) -> str:
    """Retourne 'exact', 'partiel' ou 'aucun'."""
    s = _normaliser_texte(source)
    c = _normaliser_texte(cible)
    if not s or not c:
        return "aucun"
    if s == c:
        return "exact"
    if s in c or c in s:
        return "partiel"
    mots_s = {m for m in s.split() if len(m) > 2}
    mots_c = {m for m in c.split() if len(m) > 2}
    if mots_s & mots_c:
        return "partiel"
    return "aucun"


def recommander_emplacements(
    commercant=None,
    zone_souhaitee: str = "",
    activite: str = "",
    date_debut=None,
    date_fin=None,
    besoin_eau: bool = False,
    besoin_electricite: bool = False,
    surface_souhaitee=None,
    limite: int = 5,
):
    """
    Calcule un score sur 100 pour chaque emplacement disponible sur la période demandée,
    avec une justification lisible et détaillée pour l'agent municipal.
    """
    # Récupération des critères depuis le profil commerçant si fourni
    if commercant is not None:
        if not activite:
            activite = commercant.activite or ""
        besoin_eau = besoin_eau or bool(commercant.besoin_eau)
        besoin_electricite = besoin_electricite or bool(commercant.besoin_electricite)
        if surface_souhaitee is None:
            surface_souhaitee = commercant.surface_souhaitee

    # Emplacements occupés sur la période [date_debut, date_fin]
    emplacements_occupes_ids = set()
    if date_debut and date_fin and date_fin >= date_debut:
        emplacements_occupes_ids = set(
            Permis.objects.filter(
                statut__in=[Permis.Statut.ACTIF, Permis.Statut.SUSPENDU],
                date_debut__lte=date_fin,
                date_fin__gte=date_debut,
            ).values_list("emplacement_id", flat=True)
        )

    recommandations = []

    for emp in Emplacement.objects.all():
        # Exclusion si conflit de dates sur la période demandée
        if emp.id in emplacements_occupes_ids:
            continue

        # Si aucune période n'est précisée, on n'affiche que les étals actuellement libres
        if not (date_debut and date_fin) and emp.statut != Emplacement.Statut.LIBRE:
            continue

        score = 0
        raisons = []
        alertes = []

        # 1. Critère Zone (30 points)
        if zone_souhaitee:
            match_zone = _correspondance_texte(zone_souhaitee, emp.zone)
            match_cat = _correspondance_texte(
                zone_souhaitee, emp.get_categorie_zone_display()
            )
            if match_zone == "exact" or match_cat == "exact":
                score += 30
                raisons.append(f"Zone exacte ({emp.zone})")
            elif match_zone == "partiel" or match_cat == "partiel":
                score += 18
                raisons.append(f"Zone compatible ({emp.zone})")
            else:
                alertes.append(f"Autre zone ({emp.zone})")
        else:
            score += 15
            raisons.append(f"Zone : {emp.zone}")

        # 2. Critère Activité (30 points)
        if activite:
            match_act = _correspondance_texte(activite, emp.activite)
            if match_act == "exact":
                score += 30
                raisons.append(f"Activité dédiée ({emp.activite})")
            elif match_act == "partiel":
                score += 20
                raisons.append(f"Activité compatible ({emp.activite})")
            else:
                alertes.append(f"Étal prévu pour : {emp.activite}")
        else:
            score += 15

        # 3. Équipements : Eau & Électricité (25 points)
        pts_equip = 0
        if besoin_eau:
            if emp.a_eau:
                pts_equip += 13
                raisons.append("Accès eau disponible")
            else:
                alertes.append("Pas d'accès à l'eau")
        else:
            pts_equip += 13

        if besoin_electricite:
            if emp.a_electricite:
                pts_equip += 12
                raisons.append("Accès électricité disponible")
            else:
                alertes.append("Pas d'électricité")
        else:
            pts_equip += 12

        score += pts_equip

        # 4. Surface (10 points)
        if surface_souhaitee and emp.surface_m2:
            s_souh = Decimal(str(surface_souhaitee))
            if emp.surface_m2 >= s_souh:
                score += 10
                raisons.append(f"Surface adaptée ({emp.surface_m2} m²)")
            elif emp.surface_m2 >= s_souh * Decimal("0.8"):
                score += 5
                alertes.append(f"Surface un peu juste ({emp.surface_m2} m²)")
            else:
                alertes.append(f"Surface insuffisante ({emp.surface_m2} m²)")
        else:
            score += 5
            if emp.surface_m2:
                raisons.append(f"Surface : {emp.surface_m2} m²")

        # 5. Disponibilité immédiate (5 points)
        if emp.statut == Emplacement.Statut.LIBRE:
            score += 5
            raisons.append("Disponible immédiatement")
        else:
            score += 3
            raisons.append("Libre sur la période demandée")

        # Niveau visuel (badge Bootstrap)
        if score >= 80:
            niveau = "excellent"
            badge_class = "bg-success"
            libelle_niveau = "Recommandé"
        elif score >= 55:
            niveau = "bon"
            badge_class = "bg-primary"
            libelle_niveau = "Compatible"
        else:
            niveau = "moyen"
            badge_class = "bg-warning text-dark"
            libelle_niveau = "Alternatif"

        recommandations.append({
            "emplacement": emp,
            "score": min(score, 100),
            "niveau": niveau,
            "badge_class": badge_class,
            "libelle_niveau": libelle_niveau,
            "raisons": raisons,
            "alertes": alertes,
        })

    recommandations.sort(
        key=lambda r: (-r["score"], r["emplacement"].zone, r["emplacement"].numero)
    )
    return recommandations[:limite]