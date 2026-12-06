import json
import logging
import math
import os
from datetime import timedelta

from django.utils import timezone
from google import genai
from google.genai import types

from .classifier import MODELE
from .models import Incident

RAYON_METRES = 100       # distance maximale entre deux signalements voisins
FENETRE_JOURS = 30       # on ne compare qu'aux incidents récents
RAYON_SANS_IA = 25       # règle de secours si l'IA est indisponible
MAX_CANDIDATS = 3
SEUIL_CONFIANCE = 60     # confiance minimale de l'IA pour parler de doublon

PROMPT = """Tu aides une mairie à repérer les signalements en double.
Un citoyen vient de signaler :
NOUVEAU : « {titre} » — {description}

Signalements existants, proches et de même catégorie :
{candidats}

Le nouveau signalement décrit-il le MÊME problème (même endroit, même objet) que l'un d'eux ?
Réponds uniquement avec un objet JSON, sans texte autour :
{{"correspondance": <numéro du signalement identique, ou 0 si aucun>, "confiance": <entier de 0 à 100>, "explication": "<une phrase courte en français>"}}"""


def distance_metres(lat1, lng1, lat2, lng2):
    """Distance entre deux points GPS (formule de haversine)."""
    rayon_terre = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_lat = p2 - p1
    d_lng = math.radians(lng2 - lng1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lng / 2) ** 2
    return 2 * rayon_terre * math.asin(math.sqrt(a))


def trouver_candidats(incident):
    """Incidents récents, de même catégorie, à moins de RAYON_METRES (du plus proche au plus lointain)."""
    lat, lng = float(incident.latitude), float(incident.longitude)
    marge_lat = RAYON_METRES / 111_000
    marge_lng = RAYON_METRES / (111_000 * max(math.cos(math.radians(lat)), 0.01))
    depuis = timezone.now() - timedelta(days=FENETRE_JOURS)

    qs = Incident.objects.filter(
        est_archive=False,
        categorie=incident.categorie,
        date_signalement__gte=depuis,
        latitude__range=(lat - marge_lat, lat + marge_lat),
        longitude__range=(lng - marge_lng, lng + marge_lng),
    ).select_related("doublon_de")
    if incident.pk:
        qs = qs.exclude(pk=incident.pk)

    trouves = []
    for autre in qs:
        d = distance_metres(lat, lng, float(autre.latitude), float(autre.longitude))
        if d <= RAYON_METRES:
            trouves.append((d, autre))
    trouves.sort(key=lambda t: t[0])
    return trouves[:MAX_CANDIDATS]


def _demander_a_l_ia(incident, candidats):
    lignes = []
    for i, (distance, autre) in enumerate(candidats, start=1):
        lignes.append(
            f"{i}. « {autre.titre} » — {autre.description[:300]} "
            f"(à {round(distance)} m, signalé le {autre.date_signalement:%d/%m/%Y})"
        )
    client = genai.Client(
        api_key=os.environ.get("GEMINI_API_KEY"),
        http_options=types.HttpOptions(timeout=15000),  # 15 secondes
    )
    reponse = client.models.generate_content(
        model=MODELE,
        contents=PROMPT.format(
            titre=incident.titre,
            description=incident.description[:300],
            candidats="\n".join(lignes),
        ),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0,
        ),
    )
    texte = (reponse.text or "").strip()
    texte = texte.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    resultat = json.loads(texte)
    numero = int(resultat.get("correspondance", 0))
    confiance = max(0, min(100, int(resultat.get("confiance", 0))))
    return numero, confiance, str(resultat.get("explication", ""))[:200]


def detecter_doublon(incident):
    """Cherche un signalement identique déjà enregistré et remplit les champs doublon
    de l'incident (sans l'enregistrer). Silencieux en cas d'échec."""
    try:
        candidats = trouver_candidats(incident)
        if not candidats:
            return

        choix, confiance, explication = None, 0, ""
        try:
            numero, confiance, explication = _demander_a_l_ia(incident, candidats)
            if 1 <= numero <= len(candidats) and confiance >= SEUIL_CONFIANCE:
                choix = candidats[numero - 1][1]
        except Exception:
            logging.exception("Détection de doublons par IA impossible, règle de proximité utilisée")
            distance, plus_proche = candidats[0]
            if distance <= RAYON_SANS_IA:
                choix, confiance = plus_proche, 50
                explication = f"Même catégorie à {round(distance)} m (règle de proximité)."

        if choix:
            
            incident.doublon_de = choix.doublon_actif or choix
            incident.confiance_doublon = confiance
            incident.explication_doublon = explication
    except Exception:
        logging.exception("Détection de doublons impossible")