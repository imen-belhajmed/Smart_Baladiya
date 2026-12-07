"""Module de résumé automatique extractif pour les communiqués municipaux.

Détecte les communiqués longs, extrait les phrases les plus informatives
(faits principaux, dates, horaires, lieux et consignes), calcule les
statistiques de réduction du texte et construit la fiche « L'essentiel ».
"""

from collections import Counter
import math
import re

SEUIL_CARACTERES_LONG = 250
SEUIL_MOTS_LONG = 45
MAX_PHRASES_RESUME = 3
MAX_CARACTERES_RESUME = 320
MOTS_PAR_SECONDE = 3.3

STOPWORDS_FR = {
    'a', 'à', 'ai', 'aie', 'aient', 'aies', 'ait', 'alors', 'après', 'as',
    'au', 'aucun', 'aucune', 'aujourd', 'hui', 'auprès', 'auquel', 'aura',
    'aurai', 'auraient', 'aurais', 'aurait', 'auras', 'aurez', 'auriez',
    'aurions', 'aurons', 'auront', 'aussi', 'autre', 'autres', 'aux',
    'auxquelles', 'auxquels', 'avaient', 'avais', 'avait', 'avant', 'avec',
    'avez', 'aviez', 'avions', 'avoir', 'avons', 'ayant', 'ayez', 'ayons',
    'car', 'ce', 'ceci', 'cela', 'celle', 'celles', 'celui', 'cependant',
    'certain', 'certaine', 'certaines', 'certains', 'ces', 'cet', 'cette',
    'ceux', 'chaque', 'chez', 'ci', 'comme', 'comment', 'd', 'dans', 'de',
    'des', 'du', 'dedans', 'dehors', 'delà', 'depuis', 'desquelles',
    'desquels', 'dessous', 'dessus', 'deux', 'devant', 'doit', 'doivent',
    'donc', 'dont', 'duquel', 'durant', 'elle', 'elles', 'en', 'encore',
    'entre', 'envers', 'est', 'et', 'étaient', 'étais', 'était', 'étant',
    'été', 'êtes', 'étiez', 'étions', 'être', 'eux', 'faire', 'fais',
    'faisant', 'fait', 'faites', 'font', 'fois', 'fut', 'grâce', 'hors',
    'ici', 'il', 'ils', 'j', 'je', 'jusqu', 'jusque', 'l', 'la', 'le',
    'les', 'leur', 'leurs', 'lors', 'lorsque', 'lui', 'm', 'ma', 'mais',
    'me', 'même', 'mêmes', 'mes', 'moi', 'moins', 'mon', 'n', 'ne', 'ni',
    'non', 'nos', 'notre', 'nôtre', 'nôtres', 'nous', 'on', 'ont', 'ou',
    'où', 'par', 'parce', 'parmi', 'pas', 'pendant', 'peu', 'peut',
    'peuvent', 'peux', 'plus', 'plusieurs', 'plutôt', 'pour', 'pourquoi',
    'pourra', 'pourront', 'près', 'puis', 'puisque', 'qu', 'quand', 'que',
    'quel', 'quelle', 'quelles', 'quels', 'quelque', 'quelques', 'qui',
    'quoi', 's', 'sa', 'sans', 'se', 'sera', 'serai', 'seraient', 'serais',
    'serait', 'seras', 'serez', 'seriez', 'serions', 'serons', 'seront',
    'ses', 'si', 'sien', 'sienne', 'siennes', 'siens', 'soi', 'soient',
    'sois', 'soit', 'sommes', 'son', 'sont', 'sous', 'soyez', 'soyons',
    'suis', 'sur', 't', 'ta', 'tandis', 'tant', 'te', 'tes', 'tien',
    'tienne', 'tiennes', 'tiens', 'toi', 'ton', 'tous', 'tout', 'toute',
    'toutes', 'très', 'tu', 'un', 'une', 'unes', 'uns', 'vers', 'vos',
    'votre', 'vôtre', 'vôtres', 'vous', 'y',
}

MOTS_CLES_MUNICIPAUX = {
    'interdit', 'interdite', 'interdiction', 'obligatoire', 'obligation',
    'fermeture', 'fermé', 'fermée', 'coupure', 'déviation', 'travaux',
    'horaire', 'horaires', 'secteur', 'quartier', 'quartiers', 'avenue',
    'rue', 'boulevard', 'place', 'gratuit', 'gratuite', 'inscription',
    'consigne', 'consignes', 'sécurité', 'danger', 'urgence', 'urgent',
    'évacuation', 'attention', 'recommandé', 'recommandée', 'indispensable',
    'contact', 'mairie', 'municipalité', 'commune', 'arrêté', 'circulation',
    'stationnement', 'collecte', 'eau', 'électricité', 'météo', 'vigilance',
    'accès', 'ouvert', 'ouverte', 'rappel', 'important', 'importante',
    'secours', 'citernes', 'itinéraire', 'périmètre',
}

ABREVIATIONS_FR = (
    'M', 'Mme', 'Mmes', 'Mlle', 'Dr', 'Prof', 'art', 'cf', 'ex', 'etc',
    'av', 'bd', 'st', 'ste', 'tél', 'env', 'min', 'max', 'hab', 'km',
)

_RE_ABREV = re.compile(r'\b(' + '|'.join(ABREVIATIONS_FR) + r')\.', re.IGNORECASE)
_RE_DECIMAL = re.compile(r'(\d)\.(\d)')
_RE_DATE_HEURE = re.compile(
    r'\b(?:\d{1,2}h\d{0,2}|\d{1,2}:\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{1,2}\s+'
    r'(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre))\b',
    re.IGNORECASE,
)
_RE_QUANTITE = re.compile(
    r'\b\d+(?:[.,]\d+)?\s*(?:km/h|km|m|cm|mm|heures?|jours?|mois|ans?|%|°c|dt|dinars?)\b',
    re.IGNORECASE,
)
_RE_SALUTATION = re.compile(
    r'^(?:chers?\s+(?:habitants?|citoyens?|administrés?|concito?yens?)|'
    r'mesdames(?:\s+et\s+messieurs)?|bonjour|bonsoir)',
    re.IGNORECASE,
)


def _normaliser_espace(texte: str) -> str:
    return ' '.join((texte or '').split())


def est_communique_long(texte: str) -> bool:
    """Retourne True si le communiqué dépasse le seuil justifiant un résumé court."""
    propre = _normaliser_espace(texte)
    if not propre:
        return False
    return len(propre) >= SEUIL_CARACTERES_LONG or len(propre.split()) >= SEUIL_MOTS_LONG


def _tokeniser_mots(texte: str) -> list[str]:
    mots = re.findall(r"[a-zàâäéèêëïîôöùûüç0-9]+", (texte or '').lower())
    return [m for m in mots if m not in STOPWORDS_FR and len(m) > 2]


def decouper_phrases(texte: str) -> list[str]:
    """Découpe un texte français en phrases propres en préservant abréviations et listes."""
    if not texte or not texte.strip():
        return []

    phrases = []
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if not ligne:
            continue
        ligne = re.sub(r'^(?:[-•*]|\d+[.)])\s+', '', ligne)
        if not ligne:
            continue

        protegee = _RE_ABREV.sub(lambda m: m.group(1) + '__DOT__', ligne)
        protegee = _RE_DECIMAL.sub(r'\1__DOT__\2', protegee)

        morceaux = re.split(r'(?<=[.!?])\s+', protegee)
        for morceau in morceaux:
            phrase = morceau.replace('__DOT__', '.').strip()
            if not phrase:
                continue
            if phrase[-1] not in '.!?:…':
                phrase += '.'
            phrases.append(phrase)

    return phrases


def _tronquer_proprement(texte: str, limite: int) -> str:
    if len(texte) <= limite:
        return texte
    coupe = texte[: max(1, limite - 3)].rsplit(' ', 1)[0].rstrip(' ,;:')
    return (coupe or texte[: max(1, limite - 3)]) + '...'


def generer_resume_automatique(
    texte: str,
    titre: str = '',
    max_phrases: int = MAX_PHRASES_RESUME,
    max_caracteres: int = MAX_CARACTERES_RESUME,
) -> str:
    """Génère un résumé extractif court d'un communiqué officiel en français.

    Sélectionne les phrases les plus informatives selon la fréquence des termes
    significatifs, la correspondance avec le titre, les données pratiques
    (dates, horaires, mesures) et la position, tout en préservant l'ordre
    d'apparition original.
    """
    propre = _normaliser_espace(texte)
    if not propre:
        return ''

    phrases = decouper_phrases(texte)
    if not phrases:
        return _tronquer_proprement(propre, max_caracteres)

    if len(phrases) == 1:
        return _tronquer_proprement(phrases[0], max_caracteres)

    tous_mots = _tokeniser_mots(propre)
    frequences = Counter(tous_mots)
    max_freq = max(frequences.values()) if frequences else 1
    poids_mots = {mot: freq / max_freq for mot, freq in frequences.items()}
    mots_titre = set(_tokeniser_mots(titre))

    scores = []
    premier_fait_trouve = False

    for index, phrase in enumerate(phrases):
        mots_phrase = _tokeniser_mots(phrase)
        nb_mots_total = len(phrase.split())

        if mots_phrase:
            score_tf = sum(poids_mots.get(m, 0.0) for m in mots_phrase) / (len(mots_phrase) ** 0.55)
        else:
            score_tf = 0.0

        chevauchement = len(mots_titre.intersection(mots_phrase))
        bonus_titre = min(chevauchement * 0.35, 1.05)

        a_date_heure = bool(_RE_DATE_HEURE.search(phrase))
        a_quantite = bool(_RE_QUANTITE.search(phrase))
        bonus_pratique = (0.65 if a_date_heure else 0.0) + (0.4 if a_quantite else 0.0)

        nb_cles = sum(1 for m in mots_phrase if m in MOTS_CLES_MUNICIPAUX)
        bonus_municipal = min(nb_cles * 0.3, 0.9)

        est_salutation = bool(_RE_SALUTATION.match(phrase)) and not (a_date_heure or nb_cles >= 2)
        penalite_salutation = -0.9 if est_salutation else 0.0
        penalite_courte = -0.35 if nb_mots_total < 5 else 0.0

        bonus_position = 0.0
        if not est_salutation and not premier_fait_trouve:
            bonus_position = 0.45
            premier_fait_trouve = True
        elif index <= 2 and not est_salutation:
            bonus_position = 0.15

        score_total = (
            score_tf
            + bonus_titre
            + bonus_pratique
            + bonus_municipal
            + bonus_position
            + penalite_salutation
            + penalite_courte
        )
        scores.append((score_total, index, phrase))

    classes = sorted(scores, key=lambda item: (-item[0], item[1]))
    selection = []
    longueur_courante = 0

    for _, index, phrase in classes:
        if len(selection) >= max_phrases:
            break
        cout = len(phrase) + (1 if selection else 0)
        if not selection:
            if len(phrase) > max_caracteres:
                selection.append((index, _tronquer_proprement(phrase, max_caracteres)))
                longueur_courante = len(selection[0][1])
                break
            selection.append((index, phrase))
            longueur_courante += cout
        elif longueur_courante + cout <= max_caracteres:
            selection.append((index, phrase))
            longueur_courante += cout

    selection.sort(key=lambda item: item[0])
    resume = ' '.join(phrase for _, phrase in selection)

    if len(selection) > 1 and len(resume) >= len(propre) * 0.9:
        top_phrase = classes[0][2]
        resume = _tronquer_proprement(top_phrase, max_caracteres)

    return resume


def calculer_stats_resume(contenu: str, resume: str) -> dict:
    """Calcule les statistiques de réduction du texte et le gain de temps de lecture."""
    contenu_propre = _normaliser_espace(contenu)
    resume_propre = _normaliser_espace(resume)
    mots_complet = len(contenu_propre.split()) if contenu_propre else 0
    mots_resume = len(resume_propre.split()) if resume_propre else 0
    caracteres_complet = len(contenu_propre)
    caracteres_resume = len(resume_propre)

    if mots_complet > 0 and mots_resume < mots_complet:
        reduction_pct = round(((mots_complet - mots_resume) / mots_complet) * 100)
    else:
        reduction_pct = 0

    temps_complet = max(1, math.ceil(mots_complet / MOTS_PAR_SECONDE)) if mots_complet else 0
    temps_resume = max(1, math.ceil(mots_resume / MOTS_PAR_SECONDE)) if mots_resume else 0
    gain_temps_sec = max(0, temps_complet - temps_resume)

    return {
        'mots_complet': mots_complet,
        'mots_resume': mots_resume,
        'caracteres_complet': caracteres_complet,
        'caracteres_resume': caracteres_resume,
        'reduction_pct': reduction_pct,
        'temps_lecture_complet_sec': temps_complet,
        'temps_lecture_resume_sec': temps_resume,
        'gain_temps_sec': gain_temps_sec,
    }


def construire_fiche_resume(alerte) -> dict:
    """Construit la fiche « L'essentiel » combinant caractéristiques et résumé court."""
    est_long = bool(getattr(alerte, 'est_long_communique', est_communique_long(alerte.contenu)))
    resume_texte = alerte.resume_court if est_long else _normaliser_espace(alerte.contenu)
    stats = calculer_stats_resume(alerte.contenu, resume_texte) if est_long else None
    points_cles = list(getattr(alerte, 'lignes_attributs', []) or [])
    a_position = bool(getattr(alerte, 'a_position', False))
    position_texte = (
        f"{alerte.latitude}, {alerte.longitude}"
        if a_position and alerte.latitude is not None and alerte.longitude is not None
        else ''
    )

    return {
        'est_long': est_long,
        'a_fiche': bool(est_long or points_cles or a_position),
        'type_icone': getattr(alerte, 'icone_type', ''),
        'type_libelle': getattr(alerte, 'libelle_type', ''),
        'niveau_urgence_label': alerte.get_niveau_urgence_display() if hasattr(alerte, 'get_niveau_urgence_display') else '',
        'points_cles': points_cles,
        'a_position': a_position,
        'position_texte': position_texte,
        'resume_texte': resume_texte,
        'stats': stats,
    }

