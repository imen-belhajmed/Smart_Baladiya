"""Catégories d'alertes, zones municipales et calcul de ciblage géographique GPS."""

import math
from django.db import models


RAYON_TERRE_KM = 6371.0
RAYON_DEFAUT_KM = 2.0

SESSION_ZONE_KEY = 'smartbaladiya_zone_residence'
SESSION_LAT_KEY = 'smartbaladiya_resident_lat'
SESSION_LNG_KEY = 'smartbaladiya_resident_lng'


class TypeAlerte(models.TextChoices):
    METEO = 'meteo', 'Problème météorologique'
    CIRCULATION = 'circulation', 'Circulation'
    ACCIDENT = 'accident', 'Accident grave'
    NUIT = 'nuit', 'Nuit dangereuse'
    INCENDIE = 'incendie', 'Incendie'
    INONDATION = 'inondation', 'Inondation'
    COUPURE_EAU = 'coupure_eau', "Coupure d'eau"
    COUPURE_ELECTRICITE = 'coupure_electricite', "Coupure d'électricité"
    POLLUTION = 'pollution', 'Pollution'
    SANTE = 'sante', 'Alerte sanitaire'
    TRAVAUX = 'travaux', 'Travaux'
    SECURITE = 'securite', 'Sécurité publique'
    AUTRE = 'autre', 'Autre'


class PorteeDiffusion(models.TextChoices):
    COMMUNE = 'commune', 'Toute la commune (tous les résidents)'
    ZONE = 'zone', 'Zone géographique ciblée'


ZONES_COMMUNE = [
    {
        'code': 'centre_ville',
        'label': 'Centre-ville',
        'latitude': 36.806500,
        'longitude': 10.181500,
        'rayon_defaut_km': 2.0,
        'description': 'Avenue Habib Bourguiba, médina et secteur administratif.',
    },
    {
        'code': 'quartier_nord',
        'label': 'Quartier Nord',
        'latitude': 36.846500,
        'longitude': 10.181500,
        'rayon_defaut_km': 2.0,
        'description': 'Cité résidentielle Nord, campus et équipements sportifs.',
    },
    {
        'code': 'quartier_sud',
        'label': 'Quartier Sud',
        'latitude': 36.766500,
        'longitude': 10.181500,
        'rayon_defaut_km': 2.0,
        'description': 'Secteur résidentiel Sud et zones agricoles limitrophes.',
    },
    {
        'code': 'zone_est',
        'label': 'Zone Est',
        'latitude': 36.806500,
        'longitude': 10.228000,
        'rayon_defaut_km': 2.0,
        'description': 'Façade maritime Est, corniche et axes côtiers.',
    },
    {
        'code': 'zone_ouest',
        'label': 'Zone Ouest',
        'latitude': 36.806500,
        'longitude': 10.135000,
        'rayon_defaut_km': 2.0,
        'description': 'Boulevard Ouest, parcs et lotissements universitaires.',
    },
    {
        'code': 'zone_industrielle',
        'label': 'Zone industrielle',
        'latitude': 36.762000,
        'longitude': 10.235000,
        'rayon_defaut_km': 2.5,
        'description': "Parc d'activités, dépôts logistiques et axes poids lourds.",
    },
]

CHOIX_ZONES = [(zone['code'], zone['label']) for zone in ZONES_COMMUNE]
ZONES_PAR_CODE = {zone['code']: zone for zone in ZONES_COMMUNE}


def zone_par_code(code):
    return ZONES_PAR_CODE.get(code)


def libelle_zone_pour(code, rayon_km=None):
    if code and code in ZONES_PAR_CODE:
        return ZONES_PAR_CODE[code]['label']
    if code:
        return code
    if rayon_km is not None:
        return f"Périmètre GPS ({float(rayon_km):g} km)"
    return "Zone ciblée"


def _to_float(valeur):
    if valeur in (None, ''):
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def distance_gps_km(lat1, lng1, lat2, lng2):
    """Calcule la distance orthodromique (Haversine) en kilomètres entre deux coordonnées GPS."""
    f_lat1 = _to_float(lat1)
    f_lng1 = _to_float(lng1)
    f_lat2 = _to_float(lat2)
    f_lng2 = _to_float(lng2)
    if None in (f_lat1, f_lng1, f_lat2, f_lng2):
        return None

    p1 = math.radians(f_lat1)
    p2 = math.radians(f_lat2)
    d_lat = p2 - p1
    d_lng = math.radians(f_lng2 - f_lng1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lng / 2) ** 2
    a = min(1.0, max(0.0, a))
    return round(2.0 * RAYON_TERRE_KM * math.asin(math.sqrt(a)), 3)


def extraire_localisation_resident(utilisateur=None, session=None):
    """Résout le secteur et les coordonnées GPS effectives d'un résident ou visiteur."""
    zone_code = ''
    lat = None
    lng = None
    gps_explicite = False
    source = ''

    if utilisateur is not None and getattr(utilisateur, 'is_authenticated', False):
        u_zone = (getattr(utilisateur, 'zone_residence', '') or '').strip()
        u_lat = _to_float(getattr(utilisateur, 'latitude', None))
        u_lng = _to_float(getattr(utilisateur, 'longitude', None))
        if u_lat is not None and u_lng is not None:
            lat, lng = u_lat, u_lng
            gps_explicite = True
            source = 'profil_gps'
        if u_zone:
            zone_code = u_zone
            if not source:
                source = 'profil_zone'

    if session is not None and not source:
        s_zone = (session.get(SESSION_ZONE_KEY) or '').strip()
        s_lat = _to_float(session.get(SESSION_LAT_KEY))
        s_lng = _to_float(session.get(SESSION_LNG_KEY))
        if s_lat is not None and s_lng is not None:
            lat, lng = s_lat, s_lng
            gps_explicite = True
            source = 'session_gps'
        if s_zone:
            zone_code = s_zone
            if not source:
                source = 'session_zone'

    if (lat is None or lng is None) and zone_code in ZONES_PAR_CODE:
        zone_def = ZONES_PAR_CODE[zone_code]
        lat = zone_def['latitude']
        lng = zone_def['longitude']

    zone_label = ZONES_PAR_CODE[zone_code]['label'] if zone_code in ZONES_PAR_CODE else zone_code
    configuree = bool(zone_code or (lat is not None and lng is not None))

    return {
        'configuree': configuree,
        'zone_code': zone_code,
        'zone_label': zone_label,
        'latitude': lat,
        'longitude': lng,
        'gps_explicite': gps_explicite,
        'source': source,
    }


def distance_alerte_resident_km(alerte, resident_loc):
    """Retourne la distance en km entre le centre de l'alerte et la position du résident."""
    a_lat = _to_float(getattr(alerte, 'latitude', None))
    a_lng = _to_float(getattr(alerte, 'longitude', None))
    r_lat = _to_float((resident_loc or {}).get('latitude'))
    r_lng = _to_float((resident_loc or {}).get('longitude'))
    if None in (a_lat, a_lng, r_lat, r_lng):
        return None
    return distance_gps_km(a_lat, a_lng, r_lat, r_lng)


def alerte_concerne_localisation(alerte, resident_loc):
    """Détermine si une alerte doit être diffusée à un résident selon sa position et son secteur."""
    if not getattr(alerte, 'est_ciblee', False):
        return True

    if not resident_loc or not resident_loc.get('configuree'):
        return False

    a_lat = _to_float(getattr(alerte, 'latitude', None))
    a_lng = _to_float(getattr(alerte, 'longitude', None))
    rayon = _to_float(getattr(alerte, 'rayon_km', None)) or RAYON_DEFAUT_KM
    zone_alerte = (getattr(alerte, 'zone_impactee', '') or '').strip()
    zone_resident = (resident_loc.get('zone_code') or '').strip()

    if a_lat is not None and a_lng is not None and resident_loc.get('latitude') is not None and resident_loc.get('longitude') is not None:
        dist = distance_gps_km(a_lat, a_lng, resident_loc['latitude'], resident_loc['longitude'])
        if resident_loc.get('gps_explicite'):
            return dist is not None and dist <= rayon
        if zone_alerte and zone_resident == zone_alerte:
            return True
        if zone_alerte and zone_resident and zone_alerte != zone_resident:
            return dist is not None and dist <= rayon
        return dist is not None and dist <= rayon

    if zone_alerte and zone_resident:
        return zone_alerte == zone_resident

    return False


def alerte_concerne_resident(alerte, utilisateur=None, session=None):
    loc = extraire_localisation_resident(utilisateur=utilisateur, session=session)
    return alerte_concerne_localisation(alerte, loc)


def filtrer_alertes_par_zone(alertes, utilisateur=None, session=None):
    loc = extraire_localisation_resident(utilisateur=utilisateur, session=session)
    return [alerte for alerte in alertes if alerte_concerne_localisation(alerte, loc)]
