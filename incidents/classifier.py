import base64
import io
import json
import logging
import os

from dotenv import load_dotenv
from groq import Groq, GroqError
from PIL import Image, UnidentifiedImageError

from .models import CategorieIncident

load_dotenv()

# clé retournée par l'IA -> nom de la catégorie en base (à adapter à tes noms exacts)
CATEGORIES_IA = {
    "pothole": "Nid-de-poule",
    "poubelle_pleine": "Déchets",
    "ampoule_grillee": "Éclairage public",
    "fuite_eau": "Fuite d'eau",
    "autre": "Autre",
}
CLES_VALIDES = set(CATEGORIES_IA) | {"autre", "hors_sujet"}

VISION_MODEL = os.environ.get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")

PROMPT = """Tu analyses une photo envoyée par un citoyen pour signaler un problème urbain.
Classe-la dans UNE seule catégorie :
- pothole : nid-de-poule, trou ou chaussée très dégradée
- poubelle_pleine : poubelle ou conteneur plein ou qui déborde, déchets accumulés
- ampoule_grillee : lampadaire ou éclairage public éteint, cassé ou endommagé
- fuite_eau : fuite d'eau, conduite ou canalisation cassée, eau qui jaillit ou s'écoule en continu sur la chaussée ou le trottoir (une simple flaque de pluie n'est pas une fuite)
- autre : un vrai problème urbain (voirie, mobilier, arbre tombé...) qui n'est pas dans les catégories ci-dessus
- hors_sujet : photo sans rapport avec un problème urbain (selfie, personne, capture d'écran, intérieur, document, photo illisible)
Réponds uniquement avec un objet JSON, sans texte autour :
{"categorie": "...", "confiance": <entier de 0 à 100>, "explication": "<une phrase courte en français>"}"""


def _preparer_image(fichier):
    """Réduit l'image et la convertit en octets JPEG (plus rapide à envoyer)."""
    fichier.seek(0)
    img = Image.open(fichier).convert("RGB")
    fichier.seek(0)  # indispensable pour que le fichier soit encore enregistré ensuite
    img.thumbnail((1024, 1024))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def classer_image(fichier):
    """Retourne {"ok": True, "cle", "confiance", "explication", "pertinente"} ou {"ok": False}."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        logging.error("Incident image classification requires GROQ_API_KEY.")
        return {"ok": False}

    try:
        image = _preparer_image(fichier)
        response = Groq(
            api_key=api_key,
            timeout=15.0,
            max_retries=0,
        ).chat.completions.create(
            model=VISION_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/jpeg;base64,"
                                + base64.b64encode(image).decode("ascii")
                            },
                        },
                    ],
                }
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_completion_tokens=200,
        )
        if not response.choices or not response.choices[0].message.content:
            logging.error("Groq image classification returned an empty response.")
            return {"ok": False}
        resultat = json.loads(response.choices[0].message.content)
    except GroqError:
        logging.exception("Groq image classification failed.")
        return {"ok": False}
    except (OSError, UnidentifiedImageError, ValueError, json.JSONDecodeError):
        logging.exception("Groq image classification returned invalid image or JSON.")
        return {"ok": False}

    if not isinstance(resultat, dict):
        logging.error("Groq image classification did not return a JSON object.")
        return {"ok": False}
    cle = resultat.get("categorie")
    if cle not in CLES_VALIDES:
        cle = "autre"
    try:
        raw_confidence = resultat.get("confiance", 0)
        if isinstance(raw_confidence, bool):
            raise ValueError("Confidence cannot be boolean.")
        confiance = max(0, min(100, int(raw_confidence)))
    except (TypeError, ValueError):
        confiance = 0
    return {
        "ok": True,
        "cle": cle,
        "confiance": confiance,
        "explication": str(resultat.get("explication", ""))[:200],
        "pertinente": cle != "hors_sujet",
    }


def analyser_incident(incident, photo):
    """Remplit les champs IA de l'incident (sans l'enregistrer). Silencieux en cas d'échec."""
    resultat = classer_image(photo)
    if not resultat["ok"]:
        return
    nom = CATEGORIES_IA.get(resultat["cle"])
    incident.categorie_ia = (
        CategorieIncident.objects.filter(nom__iexact=nom).first() if nom else None
    )
    incident.confiance_ia = resultat["confiance"]
    incident.photo_pertinente = resultat["pertinente"]
    incident.explication_ia = resultat["explication"]