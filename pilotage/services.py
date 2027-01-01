"""
Logique de l'application « pilotage » (partie commune du groupe).

Principe : cette app ne possède AUCUN modèle et ne modifie AUCUN fichier des
autres modules. Elle LIT les données de chacun (incidents, marchés, collecte,
demandes, alertes) et les combine. Chaque module est lu dans un bloc protégé :
si un module est absent ou vide, les autres pages continuent de fonctionner.

IA utilisée (volontairement simple et explicable devant le jury) :
  - priorité : score pondéré par des règles métier (chaque point est justifié) ;
  - prévision : régression linéaire simple (moindres carrés) avec indice de
    fiabilité (R²) et avertissement quand il y a trop peu de données.
"""
from collections import defaultdict
from datetime import timedelta

from django.apps import apps
from django.db.models import Avg, Count, Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

# ---------------------------------------------------------------------------
# Outils généraux
# ---------------------------------------------------------------------------

CALQUES = [
    ('incidents', 'Incidents', '#B3372B'),
    ('etals', 'Étals de marché', '#315D7A'),
    ('conteneurs', 'Conteneurs', '#247652'),
    ('alertes', 'Alertes', '#9A6212'),
]

MODULES_PRIORITE = [
    ('incident', 'Incidents'),
    ('conteneur', 'Conteneurs'),
    ('demande', 'Demandes administratives'),
    ('permis_demande', 'Demandes de permis'),
    ('permis_fin', 'Permis qui expirent'),
    ('forum', 'Forum (modération)'),
]


def _modele(app_label, nom):
    """Retourne le modèle d'un autre module, ou None s'il n'est pas installé."""
    try:
        return apps.get_model(app_label, nom)
    except LookupError:
        return None


def _url(nom, *args):
    try:
        return reverse(nom, args=args)
    except NoReverseMatch:
        return ''


def _niveau(score):
    if score >= 75:
        return 'critique'
    if score >= 50:
        return 'elevee'
    return 'moyenne'


def _cle_zone(texte):
    """Clé de comparaison d'une zone : sans accents, sans majuscules, tirets = espaces."""
    import unicodedata
    t = unicodedata.normalize('NFD', (texte or '').strip().lower().replace('-', ' '))
    return ' '.join(''.join(c for c in t if unicodedata.category(c) != 'Mn').split())


def _f(valeur):
    return float(valeur) if valeur is not None else None


# ---------------------------------------------------------------------------
# 1. CARTE GLOBALE
# ---------------------------------------------------------------------------

def _points_incidents():
    Incident = _modele('incidents', 'Incident')
    if Incident is None:
        return []
    qs = (
        Incident.objects.filter(est_archive=False)
        .filter(Q(doublon_de__isnull=True) | Q(doublon_de__est_archive=True))
        .select_related('categorie')
    )
    couleurs = {'signale': '#B3372B', 'en_cours': '#9A6212', 'resolu': '#247652'}
    return [{
        'calque': 'incidents',
        'lat': _f(i.latitude), 'lng': _f(i.longitude),
        'titre': i.titre,
        'detail': f"{i.categorie.nom} · {i.get_statut_display()} · {i.date_signalement:%d/%m/%Y}",
        'couleur': couleurs.get(i.statut, '#B3372B'),
        'url': _url('incidents:detail', i.pk),
    } for i in qs if i.latitude is not None and i.longitude is not None]


def _points_etals():
    Emplacement = _modele('marches', 'Emplacement')
    if Emplacement is None:
        return []
    qs = Emplacement.objects.exclude(latitude__isnull=True).exclude(longitude__isnull=True)
    return [{
        'calque': 'etals',
        'lat': _f(e.latitude), 'lng': _f(e.longitude),
        'titre': f"Étal {e.numero} – {e.zone}",
        'detail': f"{e.activite} · {e.get_statut_display()}",
        'couleur': '#247652' if e.statut == 'libre' else '#315D7A',
        'url': _url('marches:detail_emplacement', e.pk),
    } for e in qs]


def _points_conteneurs():
    Container = _modele('agent_collect', 'Container')
    if Container is None:
        return []
    qs = (
        Container.objects.select_related('collection_point', 'waste_type')
        .exclude(collection_point__latitude__isnull=True)
        .exclude(collection_point__longitude__isnull=True)
    )
    points = []
    for c in qs:
        if c.fill_level >= 85 or c.status != 'ok':
            couleur = '#B3372B'
        elif c.fill_level >= 60:
            couleur = '#9A6212'
        else:
            couleur = '#247652'
        points.append({
            'calque': 'conteneurs',
            'lat': _f(c.collection_point.latitude),
            'lng': _f(c.collection_point.longitude),
            'titre': f"Conteneur {c.code}",
            'detail': f"{c.collection_point.name} · {c.waste_type} · rempli à {c.fill_level} %",
            'couleur': couleur,
            'url': _url('collecte:container_list'),
        })
    return points


def _points_alertes():
    Alerte = _modele('actualites', 'Alerte')
    if Alerte is None:
        return []
    qs = (
        Alerte.objects.filter(est_active=True, date_expiration__gte=timezone.now())
        .exclude(latitude__isnull=True).exclude(longitude__isnull=True)
    )
    couleurs = {'critique': '#B3372B', 'elevee': '#9A6212'}
    return [{
        'calque': 'alertes',
        'lat': _f(a.latitude), 'lng': _f(a.longitude),
        'titre': a.titre,
        'detail': f"Urgence : {a.get_niveau_urgence_display()}",
        'couleur': couleurs.get(a.niveau_urgence, '#315D7A'),
        'url': _url('actualites:detail_alerte', a.pk),
    } for a in qs]


def points_carte():
    """Tous les points géolocalisés de la plateforme, avec leur calque."""
    points = []
    for lire in (_points_incidents, _points_etals, _points_conteneurs, _points_alertes):
        try:
            points.extend(lire())
        except Exception:  # un module en panne ne doit pas casser la carte
            continue
    return points


def compter_par_calque(points):
    compteur = defaultdict(int)
    for p in points:
        compteur[p['calque']] += 1
    return {cle: compteur.get(cle, 0) for cle, _, _ in CALQUES}


# ---------------------------------------------------------------------------
# 2. SYSTÈME DE PRIORITÉ (score pondéré, chaque point est expliqué)
# ---------------------------------------------------------------------------

REGLES_SCORE = [
    ('Incident', "30 de base + 4 par jour d'ancienneté (max 30) + 10 s'il n'est pas encore pris en charge "
                 "+ 5 par signalement similaire (max 15) + poids de la catégorie (fuite d'eau 15, nid-de-poule 10, "
                 "éclairage 8, déchets 5)."),
    ('Conteneur', "60 % du taux de remplissage + 15 (plein) ou 20 (endommagé / hors service) "
                  "+ 2 par jour sans vidage au-delà de 3 jours (max 15). Retenu dès 70 % de remplissage."),
    ('Demande administrative', "55 de base si le délai est dépassé + 1 point toutes les 6 h de retard (max 25) ; "
                               "35 si l'échéance tombe dans les 6 prochaines heures."),
    ('Demande de permis', "30 de base + 3 par jour d'attente (max 30)."),
    ('Permis qui expire', "35 de base si le permis actif expire dans moins de 14 jours + 2,5 par jour restant en moins."),
]

_POIDS_CATEGORIE = (
    ('fuite', 15), ('nid', 10), ('eclairage', 8), ('éclairage', 8), ('dechet', 5), ('déchet', 5),
)


def _poids_categorie(nom):
    nom = (nom or '').lower()
    for mot, poids in _POIDS_CATEGORIE:
        if mot in nom:
            return poids
    return 0


def _priorites_incidents(maintenant):
    Incident = _modele('incidents', 'Incident')
    if Incident is None:
        return []
    qs = (
        Incident.objects.filter(est_archive=False, doublon_de__isnull=True)
        .exclude(statut='resolu')
        .select_related('categorie')
        .annotate(nb_similaires=Count('doublons', filter=Q(doublons__est_archive=False)))
    )
    items = []
    for i in qs:
        raisons = ['Base : problème signalé non résolu (+30)']
        score = 30
        jours = max((maintenant - i.date_signalement).days, 0)
        pts = min(jours * 4, 30)
        if pts:
            score += pts
            raisons.append(f"Signalé depuis {jours} jour(s) (+{pts})")
        if i.statut == 'signale':
            score += 10
            raisons.append("Pas encore pris en charge (+10)")
        if i.nb_similaires:
            pts = min(i.nb_similaires * 5, 15)
            score += pts
            raisons.append(f"{i.nb_similaires} signalement(s) similaire(s) (+{pts})")
        poids = _poids_categorie(i.categorie.nom)
        if poids:
            score += poids
            raisons.append(f"Catégorie sensible : {i.categorie.nom} (+{poids})")
        items.append(_item('incident', 'Services techniques et voirie',
                           i.titre, min(score, 100), raisons, _url('incidents:detail', i.pk)))
    return items


def _priorites_conteneurs(maintenant):
    Container = _modele('agent_collect', 'Container')
    if Container is None:
        return []
    qs = Container.objects.select_related('collection_point', 'waste_type').filter(
        Q(fill_level__gte=70) | ~Q(status='ok')
    )
    items = []
    for c in qs:
        score = c.fill_level * 0.6
        raisons = [f"Rempli à {c.fill_level} % (+{round(c.fill_level * 0.6)})"]
        if c.status == 'full':
            score += 15
            raisons.append("Marqué « plein » (+15)")
        elif c.status in ('damaged', 'out_of_service'):
            score += 20
            raisons.append(f"État : {c.get_status_display()} (+20)")
        if c.last_emptied_at:
            jours = (maintenant - c.last_emptied_at).days
            if jours > 3:
                pts = min((jours - 3) * 2, 15)
                score += pts
                raisons.append(f"Pas vidé depuis {jours} jours (+{pts})")
        items.append(_item('conteneur', 'Équipe de collecte',
                           f"Conteneur {c.code} – {c.collection_point.name}",
                           min(round(score), 100), raisons, _url('collecte:container_list')))
    return items


def _priorites_demandes(maintenant):
    Demande = _modele('demandes', 'DemandeAdministrative')
    if Demande is None:
        return []
    qs = Demande.objects.filter(statut__in=('en_attente', 'en_cours'), date_prevue__isnull=False)
    items = []
    for d in qs.select_related('citoyen'):
        if maintenant > d.date_prevue:
            heures = int((maintenant - d.date_prevue).total_seconds() // 3600)
            pts = min(heures // 6, 25)
            score = 55 + pts
            raisons = ["Délai dépassé (+55)"]
            if pts:
                raisons.append(f"{heures} h de retard (+{pts})")
        elif d.date_prevue - maintenant <= timedelta(hours=6):
            score = 35
            raisons = ["Échéance dans moins de 6 h (+35)"]
        else:
            continue
        items.append(_item('demande', 'Agents administratifs',
                           f"{d.get_type_document_display()} – {d.citoyen}",
                           score, raisons, _url('demandes:detail', d.pk)))
    return items


def _priorites_demandes_permis(maintenant):
    Demande = _modele('marches', 'DemandePermis')
    if Demande is None:
        return []
    items = []
    for d in Demande.objects.filter(statut='en_attente').select_related('commercant'):
        jours = max((maintenant - d.date_creation).days, 0)
        pts = min(jours * 3, 30)
        raisons = ["Demande en attente de décision (+30)"]
        if pts:
            raisons.append(f"En attente depuis {jours} jour(s) (+{pts})")
        items.append(_item('permis_demande', 'Agents des marchés',
                           f"Permis {d.commercant} – {d.zone_souhaitee}",
                           30 + pts, raisons, _url('marches:liste_demandes_permis')))
    return items


def _priorites_permis_fin(maintenant):
    Permis = _modele('marches', 'Permis')
    if Permis is None:
        return []
    aujourdhui = timezone.localdate()
    qs = Permis.objects.filter(
        statut='actif', date_fin__gte=aujourdhui, date_fin__lte=aujourdhui + timedelta(days=14)
    ).select_related('commercant', 'emplacement')
    items = []
    for p in qs:
        restants = (p.date_fin - aujourdhui).days
        score = 35 + (14 - restants) * 2.5
        items.append(_item('permis_fin', 'Agents des marchés',
                           f"Permis de {p.commercant} – {p.emplacement}",
                           min(round(score), 100),
                           [f"Expire le {p.date_fin:%d/%m/%Y}, dans {restants} jour(s) "
                            f"(+{round(score)})"],
                           _url('marches:detail_permis', p.pk)))
    return items


def _priorites_forum(maintenant):
    """Signalements du forum encore ouverts : une seule ligne, plus urgente s'ils s'accumulent."""
    Rapport = _modele('Forum_Events', 'ContentReport')
    if Rapport is None:
        return []
    ouverts = Rapport.objects.filter(status='open')
    nb = ouverts.count()
    if nb == 0:
        return []
    plus_ancien = ouverts.order_by('created_at').first()
    jours = max((maintenant - plus_ancien.created_at).days, 0)
    pts_nb = min(nb * 5, 30)
    pts_age = min(jours * 3, 20)
    raisons = [f"{nb} signalement(s) ouvert(s) (+{pts_nb})"]
    if pts_age:
        raisons.append(f"Le plus ancien attend depuis {jours} jour(s) (+{pts_age})")
    return [_item('forum', 'Modérateurs du forum',
                  f"{nb} signalement(s) du forum à examiner",
                  20 + pts_nb + pts_age, raisons, _url('forum:moderation-queue'))]


def _item(module, equipe, titre, score, raisons, url):
    return {
        'module': module,
        'module_libelle': dict(MODULES_PRIORITE).get(module, module),
        'equipe': equipe,
        'titre': titre,
        'score': score,
        'niveau': _niveau(score),
        'raisons': raisons,
        'url': url,
    }


def priorites():
    """Liste unique d'actions à mener, classées de la plus urgente à la moins urgente."""
    maintenant = timezone.now()
    items = []
    for calculer in (_priorites_incidents, _priorites_conteneurs, _priorites_demandes,
                     _priorites_demandes_permis, _priorites_permis_fin, _priorites_forum):
        try:
            items.extend(calculer(maintenant))
        except Exception:
            continue
    items.sort(key=lambda x: (-x['score'], x['titre']))
    return items


def repartition_charge(items):
    """Répartition des tâches : combien d'actions et quelle urgence cumulée par équipe."""
    equipes = defaultdict(lambda: {'nb': 0, 'critiques': 0, 'score_total': 0})
    for i in items:
        e = equipes[i['equipe']]
        e['nb'] += 1
        e['score_total'] += i['score']
        if i['niveau'] == 'critique':
            e['critiques'] += 1
    total = sum(e['score_total'] for e in equipes.values()) or 1
    lignes = [{
        'equipe': nom, 'nb': e['nb'], 'critiques': e['critiques'],
        'part': round(100 * e['score_total'] / total),
    } for nom, e in equipes.items()]
    lignes.sort(key=lambda x: -x['part'])
    return lignes


# ---------------------------------------------------------------------------
# 3. TABLEAU DE BORD
# ---------------------------------------------------------------------------

def _ind(libelle, valeur, alerte=False, aide=''):
    return {'libelle': libelle, 'valeur': valeur, 'alerte': alerte, 'aide': aide}


def indicateurs():
    """Chiffres clés par module (un bloc par module présent)."""
    maintenant = timezone.now()
    aujourdhui = timezone.localdate()
    sections = []

    Incident = _modele('incidents', 'Incident')
    if Incident is not None:
        try:
            base = Incident.objects.filter(est_archive=False)
            total = base.count()
            resolus = base.filter(statut='resolu').count()
            ouverts = total - resolus
            sections.append({
                'titre': 'Incidents urbains', 'url': _url('incidents:list'), 'items': [
                    _ind('Incidents ouverts', ouverts, ouverts > 10),
                    _ind('Non pris en charge', base.filter(statut='signale').count()),
                    _ind('Taux de résolution', f"{round(100 * resolus / total)} %" if total else '—'),
                    _ind('Signalés ces 30 jours', base.filter(
                        date_signalement__gte=maintenant - timedelta(days=30)).count()),
                ]})
        except Exception:
            pass

    Container = _modele('agent_collect', 'Container')
    if Container is not None:
        try:
            total = Container.objects.count()
            pleins = Container.objects.filter(Q(fill_level__gte=85) | Q(status='full')).count()
            moyenne = Container.objects.aggregate(m=Avg('fill_level'))['m']
            sections.append({
                'titre': 'Collecte des déchets', 'url': _url('collecte:container_list'), 'items': [
                    _ind('Conteneurs suivis', total),
                    _ind('Pleins ou presque (≥ 85 %)', pleins, pleins > 0),
                    _ind('Remplissage moyen', f"{round(moyenne)} %" if moyenne is not None else '—'),
                    _ind('En panne / endommagés',
                         Container.objects.filter(status__in=('damaged', 'out_of_service')).count()),
                ]})
        except Exception:
            pass

    Demande = _modele('demandes', 'DemandeAdministrative')
    if Demande is not None:
        try:
            a_traiter = Demande.objects.filter(statut__in=('en_attente', 'en_cours'))
            en_retard = a_traiter.filter(date_prevue__lt=maintenant).count()
            sections.append({
                'titre': 'Demandes administratives', 'url': _url('demandes:accueil'), 'items': [
                    _ind('À traiter', a_traiter.count()),
                    _ind('En retard', en_retard, en_retard > 0),
                    _ind('Validées', Demande.objects.filter(statut='validee').count()),
                    _ind('Rejetées', Demande.objects.filter(statut='rejetee').count()),
                ]})
        except Exception:
            pass

    Permis = _modele('marches', 'Permis')
    Emplacement = _modele('marches', 'Emplacement')
    DemandePermis = _modele('marches', 'DemandePermis')
    if Permis is not None and Emplacement is not None:
        try:
            nb_etals = Emplacement.objects.count()
            occupes = Permis.objects.filter(
                statut='actif', date_debut__lte=aujourdhui, date_fin__gte=aujourdhui
            ).values('emplacement').distinct().count()
            expirent = Permis.objects.filter(
                statut='actif', date_fin__gte=aujourdhui,
                date_fin__lte=aujourdhui + timedelta(days=30)).count()
            en_attente = DemandePermis.objects.filter(statut='en_attente').count() if DemandePermis else 0
            sections.append({
                'titre': 'Marchés et permis', 'url': _url('marches:list'), 'items': [
                    _ind('Taux d’occupation', f"{round(100 * occupes / nb_etals)} %" if nb_etals else '—',
                         aide=f"{occupes} étal(s) occupé(s) sur {nb_etals}"),
                    _ind('Permis valides', Permis.objects.filter(
                        statut='actif', date_debut__lte=aujourdhui, date_fin__gte=aujourdhui).count()),
                    _ind('Expirent sous 30 jours', expirent, expirent > 0),
                    _ind('Demandes en attente', en_attente, en_attente > 0),
                ]})
        except Exception:
            pass

    Alerte = _modele('actualites', 'Alerte')
    if Alerte is not None:
        try:
            actives = Alerte.objects.filter(est_active=True, date_expiration__gte=maintenant)
            sections.append({
                'titre': 'Actualités et alertes', 'url': _url('actualites:list'), 'items': [
                    _ind('Alertes actives', actives.count()),
                    _ind('Critiques ou élevées',
                         actives.filter(niveau_urgence__in=('critique', 'elevee')).count()),
                ]})
        except Exception:
            pass

    Rapport = _modele('Forum_Events', 'ContentReport')
    Thread = _modele('Forum_Events', 'Thread')
    if Rapport is not None and Thread is not None:
        try:
            ouverts = Rapport.objects.filter(status='open').count()
            sections.append({
                'titre': 'Forum et événements', 'url': _url('forum:dashboard'), 'items': [
                    _ind('Discussions', Thread.objects.count()),
                    _ind('Signalements ouverts', ouverts, ouverts > 0,
                         'À examiner dans la file de modération'),
                    _ind('Discussions ces 30 jours', Thread.objects.filter(
                        created_at__gte=maintenant - timedelta(days=30)).count()),
                ]})
        except Exception:
            pass

    return sections


# ---------------------------------------------------------------------------
# 4. PRÉVISIONS (régression linéaire simple)
# ---------------------------------------------------------------------------

def regression_lineaire(ys):
    """
    Droite des moindres carrés y = a*x + b sur x = 0..n-1.
    Retourne (a, b, r2). r2 ∈ [0, 1] mesure la fiabilité de la tendance.
    """
    n = len(ys)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0), 0.0
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    a = sxy / sxx if sxx else 0.0
    b = my - a * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (a * x + b)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else 1.0
    return a, b, max(0.0, min(1.0, r2))


def _prolonger(ys, horizon):
    """Valeurs prévues (entiers ≥ 0) pour les `horizon` périodes suivantes."""
    a, b, r2 = regression_lineaire(ys)
    n = len(ys)
    return [max(0, round(a * (n + k) + b)) for k in range(horizon)], a, r2


def _debut_mois(d, decalage=0):
    """Premier jour du mois de `d`, décalé de `decalage` mois (négatif = passé)."""
    index = d.year * 12 + (d.month - 1) + decalage
    return d.replace(year=index // 12, month=index % 12 + 1, day=1)


_MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin',
         'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']


def _libelle_mois(d):
    return f"{_MOIS[d.month - 1]} {d.year}"


def _fiabilite(r2, nb_mois_avec_donnees):
    if nb_mois_avec_donnees < 4:
        return 'faible', "Historique trop court (moins de 4 mois avec des données) : tendance indicative."
    if r2 >= 0.6:
        return 'bonne', "La tendance suit bien l'historique."
    if r2 >= 0.3:
        return 'moyenne', "La tendance est visible mais les chiffres varient beaucoup d'un mois à l'autre."
    return 'faible', "Les chiffres varient de façon irrégulière : la prévision est peu fiable."


def previsions_incidents(mois_historique=6, horizon=3):
    """Incidents par mois : historique des mois complets + prévision des mois suivants."""
    Incident = _modele('incidents', 'Incident')
    if Incident is None:
        return None
    aujourdhui = timezone.localdate()
    debut_courant = _debut_mois(aujourdhui)
    debut = _debut_mois(aujourdhui, -mois_historique)
    mois = [_debut_mois(aujourdhui, k) for k in range(-mois_historique, 0)]

    lignes = Incident.objects.filter(
        date_signalement__date__gte=debut, date_signalement__date__lt=debut_courant
    ).select_related('categorie')
    total = {m: 0 for m in mois}
    par_cat = defaultdict(lambda: {m: 0 for m in mois})
    for i in lignes:
        m = _debut_mois(timezone.localtime(i.date_signalement).date())
        if m in total:
            total[m] += 1
            par_cat[i.categorie.nom][m] += 1

    serie = [total[m] for m in mois]
    nb_avec_donnees = sum(1 for v in serie if v)
    if sum(serie) == 0:
        return {'vide': True}

    prevus, pente, r2 = _prolonger(serie, horizon)
    futurs = [_debut_mois(aujourdhui, k) for k in range(horizon)]
    fiabilite, message = _fiabilite(r2, nb_avec_donnees)

    categories = []
    for nom, valeurs in par_cat.items():
        s = [valeurs[m] for m in mois]
        p, a, r = _prolonger(s, 1)
        categories.append({
            'categorie': nom, 'total': sum(s), 'prochain_mois': p[0],
            'evolution': 'hausse' if a > 0.15 else ('baisse' if a < -0.15 else 'stable'),
        })
    categories.sort(key=lambda c: -c['total'])

    return {
        'vide': False,
        'historique': [{'mois': _libelle_mois(m), 'valeur': total[m]} for m in mois],
        'previsions': [{'mois': _libelle_mois(m), 'valeur': v} for m, v in zip(futurs, prevus)],
        'pente': round(pente, 2),
        'tendance': 'hausse' if pente > 0.15 else ('baisse' if pente < -0.15 else 'stable'),
        'fiabilite': fiabilite, 'message_fiabilite': message, 'r2': round(r2, 2),
        'categories': categories,
        'graphique': {
            'labels': [_libelle_mois(m) for m in mois] + [_libelle_mois(m) for m in futurs],
            'historique': serie + [None] * horizon,
            'prevision': [None] * (len(serie) - 1) + [serie[-1]] + prevus,
        },
    }


TAILLE_CARRE = 0.005  # degrés de latitude/longitude : environ 500 m de côté


def zones_a_risque(limite=5, jours=90):
    """
    Où les incidents risquent-ils de se reproduire ?
    On découpe la carte en carrés d'environ 500 m, on compte les incidents des
    90 derniers jours par carré, et chaque incident des 30 derniers jours compte
    un point de plus (la situation récente pèse davantage).
    Risque = incidents sur 90 jours + incidents sur 30 jours.
    """
    Incident = _modele('incidents', 'Incident')
    if Incident is None:
        return None
    maintenant = timezone.now()
    depuis = maintenant - timedelta(days=jours)
    recent = maintenant - timedelta(days=30)
    carres = {}
    lignes = Incident.objects.filter(
        est_archive=False, date_signalement__gte=depuis
    ).select_related('categorie')
    for i in lignes:
        lat, lon = float(i.latitude), float(i.longitude)
        cle = (round(lat // TAILLE_CARRE), round(lon // TAILLE_CARRE))
        c = carres.setdefault(cle, {'n90': 0, 'n30': 0, 'cats': defaultdict(int)})
        c['n90'] += 1
        c['cats'][i.categorie.nom] += 1
        if i.date_signalement >= recent:
            c['n30'] += 1
    resultat = []
    for (ky, kx), c in carres.items():
        if c['n90'] < 2:
            continue
        lat = (ky + 0.5) * TAILLE_CARRE
        lon = (kx + 0.5) * TAILLE_CARRE
        principale = max(c['cats'].items(), key=lambda t: t[1])[0]
        resultat.append({
            'score': c['n90'] + c['n30'], 'n90': c['n90'], 'n30': c['n30'],
            'categorie': principale,
            'latitude': round(lat, 4), 'longitude': round(lon, 4),
            'lien': f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=17/{lat:.5f}/{lon:.5f}",
        })
    resultat.sort(key=lambda x: (-x['score'], -x['n30']))
    return {'vide': not resultat, 'zones': resultat[:limite], 'jours': jours}


def previsions_demande_permis(mois_historique=6):
    """Demandes de permis attendues le mois prochain, par zone, comparées aux étals libres."""
    Demande = _modele('marches', 'DemandePermis')
    Emplacement = _modele('marches', 'Emplacement')
    if Demande is None:
        return None
    aujourdhui = timezone.localdate()
    debut_courant = _debut_mois(aujourdhui)
    mois = [_debut_mois(aujourdhui, k) for k in range(-mois_historique, 0)]
    debut = mois[0]

    par_zone = defaultdict(lambda: {m: 0 for m in mois})
    noms_zone = {}
    for d in Demande.objects.filter(date_creation__date__gte=debut, date_creation__date__lt=debut_courant):
        m = _debut_mois(timezone.localtime(d.date_creation).date())
        cle = _cle_zone(d.zone_souhaitee)
        noms_zone.setdefault(cle, d.zone_souhaitee.strip())
        if m in par_zone[cle]:
            par_zone[cle][m] += 1
    if not par_zone:
        return {'vide': True}

    libres = defaultdict(int)
    if Emplacement is not None:
        for e in Emplacement.objects.filter(statut='libre'):
            libres[_cle_zone(e.zone)] += 1

    lignes = []
    for cle, valeurs in par_zone.items():
        s = [valeurs[m] for m in mois]
        prevu, a, r2 = _prolonger(s, 1)
        nb_libres = libres.get(cle, 0)
        lignes.append({
            'zone': noms_zone[cle], 'total': sum(s), 'prevu': prevu[0], 'libres': nb_libres,
            'deficit': max(prevu[0] - nb_libres, 0),
            'evolution': 'hausse' if a > 0.15 else ('baisse' if a < -0.15 else 'stable'),
        })
    lignes.sort(key=lambda x: (-x['deficit'], -x['prevu']))
    nb_mois = sum(1 for m in mois if any(v[m] for v in par_zone.values()))
    return {
        'vide': False,
        'mois_prochain': _libelle_mois(aujourdhui),
        'zones': lignes,
        'avertissement': ("Historique court : prévision indicative."
                          if nb_mois < 4 else ''),
    }


def previsions_conteneurs(limite=10):
    """Pour chaque conteneur : dans combien d'heures sera-t-il plein ?"""
    Container = _modele('agent_collect', 'Container')
    Mesure = _modele('agent_collect', 'FillLevelEstimate')
    if Container is None:
        return None
    maintenant = timezone.now()
    lignes = []
    for c in Container.objects.select_related('collection_point').exclude(fill_level__gte=100):
        mesures = []
        if Mesure is not None:
            qs = Mesure.objects.filter(container=c).order_by('created_at')
            if c.last_emptied_at:
                qs = qs.filter(created_at__gte=c.last_emptied_at)
            mesures = list(qs.values_list('created_at', 'fill_level'))
        vitesse, methode = None, ''
        if len(mesures) >= 2:
            t0 = mesures[0][0]
            xs = [(t - t0).total_seconds() / 3600 for t, _ in mesures]
            ys = [v for _, v in mesures]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx:
                vitesse = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
                methode = f"régression sur {len(mesures)} mesures"
        if (vitesse is None or vitesse <= 0) and c.last_emptied_at:
            heures = (maintenant - c.last_emptied_at).total_seconds() / 3600
            if heures >= 1 and c.fill_level > 0:
                vitesse = c.fill_level / heures
                methode = "depuis le dernier vidage"
        if not vitesse or vitesse <= 0:
            continue
        heures_restantes = (100 - c.fill_level) / vitesse
        lignes.append({
            'code': c.code, 'point': c.collection_point.name, 'niveau': c.fill_level,
            'heures': round(heures_restantes),
            'echeance': maintenant + timedelta(hours=heures_restantes),
            'vitesse': round(vitesse * 24, 1), 'methode': methode,
            'urgent': heures_restantes <= 24,
        })
    lignes.sort(key=lambda x: x['heures'])
    return {'vide': not lignes, 'conteneurs': lignes[:limite]}
