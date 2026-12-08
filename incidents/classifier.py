import io
import json
import logging
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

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

MODELE = os.environ.get("CLASSIFIER_MODEL", "gemini-2.5-flash")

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
    try:
        client = genai.Client(
            api_key=os.environ.get("GEMINI_API_KEY"),
            http_options=types.HttpOptions(timeout=15000),  # 15 secondes
        )
        reponse = client.models.generate_content(
            model=MODELE,
            contents=[
                types.Part.from_bytes(data=_preparer_image(fichier), mime_type="image/jpeg"),
                PROMPT,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0,
            ),
        )
        texte = (reponse.text or "").strip()
        texte = texte.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        resultat = json.loads(texte)

        cle = resultat.get("categorie")
        if cle not in CLES_VALIDES:
            cle = "autre"
        try:
            confiance = max(0, min(100, int(resultat.get("confiance", 0))))
        except (TypeError, ValueError):
            confiance = 0
        return {
            "ok": True,
            "cle": cle,
            "confiance": confiance,
            "explication": str(resultat.get("explication", ""))[:200],
            "pertinente": cle != "hors_sujet",
        }
    except Exception:
        logging.exception("Classification IA impossible")
        return {"ok": False}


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