import base64
import io
import json
import logging
import math
import os
from datetime import timedelta

from django.utils import timezone
from groq import Groq
from PIL import Image

from .classifier import VISION_MODEL
from .models import Incident

RAYON_METRES = 150       # distance maximale entre deux signalements voisins
FENETRE_JOURS = 30       # on ne compare que des incidents proches dans le temps
RAYON_SANS_IA = 25       # règle de secours si l'IA est indisponible
MAX_CANDIDATS = 4
SEUIL_CONFIANCE = 60     # confiance minimale de l'IA pour parler de doublon
SEUIL_PHOTO = 8          # écart d'empreinte (sur 64) en dessous duquel deux photos sont "la même image"

QUESTION = """Le signalement À VÉRIFIER décrit-il le MÊME problème (même endroit, même objet) qu'un des signalements existants ?
Compare les textes ET les photos.
Réponds uniquement avec un objet JSON, sans texte autour :
{"correspondance": <numéro du signalement identique, ou 0 si aucun>, "confiance": <entier de 0 à 100>, "explication": "<une phrase courte en français>"}"""


def distance_metres(lat1, lng1, lat2, lng2):
    """Distance entre deux points GPS (formule de haversine)."""
    rayon_terre = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_lat = p2 - p1
    d_lng = math.radians(lng2 - lng1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lng / 2) ** 2
    return 2 * rayon_terre * math.asin(math.sqrt(a))


def trouver_candidats(incident):
    """Incidents de même catégorie, proches dans l'espace (RAYON_METRES) et dans le temps."""
    lat, lng = float(incident.latitude), float(incident.longitude)
    marge_lat = RAYON_METRES / 111_000
    marge_lng = RAYON_METRES / (111_000 * max(math.cos(math.radians(lat)), 0.01))
    reference = incident.date_signalement or timezone.now()
    fenetre = timedelta(days=FENETRE_JOURS)

    qs = Incident.objects.filter(
        est_archive=False,
        categorie=incident.categorie,
        date_signalement__gte=reference - fenetre,
        date_signalement__lte=reference + fenetre,
        latitude__range=(lat - marge_lat, lat + marge_lat),
        longitude__range=(lng - marge_lng, lng + marge_lng),
    ).select_related("doublon_de")
    if incident.pk:
        qs = qs.exclude(pk=incident.pk).exclude(doublon_de=incident)

    trouves = []
    for autre in qs:
        d = distance_metres(lat, lng, float(autre.latitude), float(autre.longitude))
        if d <= RAYON_METRES:
            trouves.append((d, autre))
    trouves.sort(key=lambda t: t[0])
    return trouves[:MAX_CANDIDATS]



def _lire_upload(photo):
    """Octets de la photo qui vient d'être envoyée (None si absente)."""
    if not photo:
        return None
    try:
        photo.seek(0)
        donnees = photo.read()
        photo.seek(0)  
        return donnees
    except Exception:
        return None


def _lire_champ(champ):
    """Octets de la photo d'un incident déjà enregistré (None si absente ou illisible)."""
    if not champ:
        return None
    try:
        champ.open("rb")
        try:
            return champ.read()
        finally:
            champ.close()
    except Exception:
        return None


def _empreinte(donnees):
    """Empreinte perceptuelle (dHash 64 bits) : deux photos quasi identiques ont des empreintes proches."""
    img = Image.open(io.BytesIO(donnees)).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = img.tobytes()
    bits = 0
    for ligne in range(8):
        for col in range(8):
            gauche = pixels[ligne * 9 + col]
            droite = pixels[ligne * 9 + col + 1]
            bits = (bits << 1) | (1 if gauche > droite else 0)
    return bits


def _ecart(a, b):
    return bin(a ^ b).count("1")


def _reduire(donnees):
    """Image réduite en JPEG pour l'envoi à l'IA."""
    img = Image.open(io.BytesIO(donnees)).convert("RGB")
    img.thumbnail((768, 768))
    tampon = io.BytesIO()
    img.save(tampon, format="JPEG", quality=80)
    return tampon.getvalue()



def _comparer_par_ia(incident, octets_incident, candidats):
    contenu = [
        {
            "type": "text",
            "text": f"Signalement À VÉRIFIER : « {incident.titre} » — "
            f"{incident.description[:300]}",
        }
    ]
    images_count = 0
    if octets_incident:
        contenu.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": "data:image/jpeg;base64,"
                    + base64.b64encode(_reduire(octets_incident)).decode("ascii")
                },
            }
        )
        images_count += 1

    for i, (distance, autre, octets) in enumerate(candidats, start=1):
        contenu.append({
            "type": "text",
            "text": f"Signalement existant n°{i} : « {autre.titre} » — "
            f"{autre.description[:300]} (à {round(distance)} m, "
            f"le {autre.date_signalement:%d/%m/%Y})",
        })
        if octets and images_count < 3:
            contenu.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64,"
                        + base64.b64encode(_reduire(octets)).decode("ascii")
                    },
                }
            )
            images_count += 1
    contenu.append({"type": "text", "text": QUESTION})

    response = Groq(
        api_key=os.environ.get("GROQ_API_KEY"),
        timeout=20.0,
        max_retries=0,
    ).chat.completions.create(
        model=VISION_MODEL,
        messages=[{"role": "user", "content": contenu}],
        response_format={"type": "json_object"},
        temperature=0,
        max_completion_tokens=200,
    )
    if not response.choices or not response.choices[0].message.content:
        raise ValueError("Groq returned an empty duplicate-detection response.")
    resultat = json.loads(response.choices[0].message.content)
    numero = int(resultat.get("correspondance", 0))
    confiance = max(0, min(100, int(resultat.get("confiance", 0))))
    return numero, confiance, str(resultat.get("explication", ""))[:200]


def detecter_doublon(incident, photo=None):
    """Cherche un signalement identique déjà enregistré.

    - "ce"    : l'incident donné est le doublon (ses champs sont remplis, sans enregistrement)
    - "autre" : un incident plus récent est le doublon de celui-ci (il est enregistré)
    - None    : aucun doublon trouvé (ou échec silencieux)
    """
    try:
        trouves = trouver_candidats(incident)
        if not trouves:
            return None

        octets_incident = _lire_upload(photo) if photo else _lire_champ(incident.photo)
        candidats = [(d, autre, _lire_champ(autre.photo)) for d, autre in trouves]

        choix, confiance, explication = None, 0, ""

       
        if octets_incident:
            try:
                empreinte = _empreinte(octets_incident)
                meilleur = None
                for distance, autre, octets in candidats:
                    if not octets:
                        continue
                    ecart = _ecart(empreinte, _empreinte(octets))
                    if ecart <= SEUIL_PHOTO and (meilleur is None or ecart < meilleur[0]):
                        meilleur = (ecart, distance, autre)
                if meilleur:
                    ecart, distance, autre = meilleur
                    choix = autre
                    confiance = 100 - 2 * ecart
                    explication = f"Photo quasi identique à celle de « {autre.titre} » (à {round(distance)} m)."
            except Exception:
                logging.exception("Comparaison des photos impossible")

       
        if not choix:
            try:
                numero, confiance, explication = _comparer_par_ia(incident, octets_incident, candidats)
                if 1 <= numero <= len(candidats) and confiance >= SEUIL_CONFIANCE:
                    choix = candidats[numero - 1][1]
            except Exception:
                logging.exception("Détection de doublons par IA impossible, règle de proximité utilisée")
                distance, plus_proche, _ = candidats[0]
                if distance <= RAYON_SANS_IA:
                    choix, confiance = plus_proche, 50
                    explication = f"Même catégorie à {round(distance)} m (règle de proximité)."

        if not choix:
            return None

       
        if incident.pk and choix.date_signalement > incident.date_signalement:
            if choix.doublon_de_id is None:
                choix.doublon_de = incident.doublon_actif or incident
                choix.confiance_doublon = confiance
                choix.explication_doublon = explication
                choix.save(update_fields=["doublon_de", "confiance_doublon", "explication_doublon"])
                return "autre"
            return None

     
        incident.doublon_de = choix.doublon_actif or choix
        incident.confiance_doublon = confiance
        incident.explication_doublon = explication
        return "ce"
    except Exception:
        logging.exception("Détection de doublons impossible")
        return None