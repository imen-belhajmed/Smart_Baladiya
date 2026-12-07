"""Catalogue des alertes municipales courantes et de leurs caractéristiques."""


def _finaliser(catalogue):
    pret = []
    for type_def in catalogue:
        champs = []
        for champ in type_def['champs']:
            copie = dict(champ)
            copie['field_name'] = f"attr_{type_def['code']}_{champ['nom']}"
            champs.append(copie)
        pret.append({**type_def, 'champs': champs})
    return pret


CATALOGUE = _finaliser([
    {
        'code': 'meteo',
        'label': 'Problème météorologique',
        'icone': '⛈️',
        'resume': 'Pluie, vent, canicule, neige et degré de vigilance.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'phenomene',
                'label': 'Phénomène',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('pluie', 'Fortes pluies'),
                    ('orage', 'Orages'),
                    ('tempete', 'Tempête'),
                    ('vent', 'Vent violent'),
                    ('canicule', 'Canicule'),
                    ('grand_froid', 'Grand froid'),
                    ('neige', 'Neige ou verglas'),
                    ('grele', 'Grêle'),
                    ('brouillard', 'Brouillard dense'),
                    ('crue', 'Risque de crue'),
                ],
            },
            {
                'nom': 'degre',
                'label': 'Degré de vigilance',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('jaune', 'Jaune — soyez attentif'),
                    ('orange', 'Orange — soyez très vigilant'),
                    ('rouge', 'Rouge — vigilance absolue'),
                ],
            },
            {
                'nom': 'temperature',
                'label': 'Température',
                'type': 'number',
                'requis': False,
                'unite': '°C',
                'min': -40,
                'max': 60,
            },
            {
                'nom': 'vent_kmh',
                'label': 'Rafales de vent',
                'type': 'number',
                'requis': False,
                'unite': 'km/h',
                'min': 0,
                'max': 400,
            },
            {
                'nom': 'precipitations_mm',
                'label': 'Précipitations',
                'type': 'number',
                'requis': False,
                'unite': 'mm',
                'min': 0,
                'max': 500,
            },
            {
                'nom': 'secteur',
                'label': 'Secteur ou quartier',
                'type': 'text',
                'requis': False,
                'max_length': 180,
            },
        ],
    },
    {
        'code': 'circulation',
        'label': 'Circulation',
        'icone': '🚗',
        'resume': 'Bouchon, route barrée, déviation ou obstacle.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'nature',
                'label': 'Nature de la perturbation',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('embouteillage', 'Embouteillage'),
                    ('route_barree', 'Route barrée'),
                    ('deviation', 'Déviation'),
                    ('ralentissement', 'Circulation ralentie'),
                    ('manifestation', 'Manifestation'),
                    ('obstacle', 'Obstacle sur la chaussée'),
                ],
            },
            {
                'nom': 'voie',
                'label': 'Voie ou axe concerné',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
            {
                'nom': 'sens',
                'label': 'Sens touché',
                'type': 'select',
                'requis': False,
                'choices': [
                    ('double', 'Les deux sens'),
                    ('unique', 'Un seul sens'),
                    ('partiel', 'Voie partielle'),
                ],
            },
            {
                'nom': 'duree',
                'label': 'Durée estimée',
                'type': 'text',
                'requis': False,
                'max_length': 120,
            },
            {
                'nom': 'itineraire',
                'label': 'Itinéraire conseillé',
                'type': 'textarea',
                'requis': False,
                'max_length': 800,
            },
        ],
    },
    {
        'code': 'accident',
        'label': 'Accident grave',
        'icone': '🚨',
        'resume': 'Accident important, voies bloquées, secours sur place.',
        'geo': True,
        'geo_requis': True,
        'champs': [
            {
                'nom': 'gravite',
                'label': 'Gravité',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('grave', 'Grave'),
                    ('tres_grave', 'Très grave'),
                    ('mortel', 'Mortel'),
                ],
            },
            {
                'nom': 'type_accident',
                'label': "Type d'accident",
                'type': 'select',
                'requis': True,
                'choices': [
                    ('routier', 'Routier'),
                    ('pieton', 'Piéton'),
                    ('deux_roues', 'Deux-roues'),
                    ('poids_lourd', 'Poids lourd'),
                    ('transport', 'Transport en commun'),
                ],
            },
            {
                'nom': 'voie',
                'label': 'Voie concernée',
                'type': 'text',
                'requis': False,
                'max_length': 180,
            },
            {
                'nom': 'voies_bloquees',
                'label': 'Des voies sont bloquées',
                'type': 'checkbox',
                'requis': False,
            },
            {
                'nom': 'services',
                'label': 'Secours sur place',
                'type': 'select',
                'requis': False,
                'choices': [
                    ('pompiers', 'Pompiers'),
                    ('police', 'Police'),
                    ('secours', 'Secours médicaux'),
                    ('plusieurs', 'Plusieurs services'),
                ],
            },
        ],
    },
    {
        'code': 'nuit',
        'label': 'Nuit dangereuse',
        'icone': '🌙',
        'resume': 'Éclairage en panne, zone à éviter ou risque nocturne.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'motif',
                'label': 'Motif',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('eclairage', 'Éclairage public en panne'),
                    ('zone', 'Zone à éviter'),
                    ('rassemblement', 'Rassemblement nocturne'),
                    ('intemperies', 'Intempéries nocturnes'),
                    ('animal', 'Animal dangereux'),
                ],
            },
            {
                'nom': 'quartier',
                'label': 'Quartier',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
            {
                'nom': 'debut',
                'label': 'À partir de',
                'type': 'text',
                'requis': False,
                'max_length': 40,
                'aide': 'Exemple : 22:00',
            },
            {
                'nom': 'fin',
                'label': "Jusqu'à",
                'type': 'text',
                'requis': False,
                'max_length': 40,
            },
        ],
    },
    {
        'code': 'incendie',
        'label': 'Incendie',
        'icone': '🔥',
        'resume': 'Feu de bâtiment, de végétation ou de véhicule.',
        'geo': True,
        'geo_requis': True,
        'champs': [
            {
                'nom': 'nature',
                'label': "Nature de l'incendie",
                'type': 'select',
                'requis': True,
                'choices': [
                    ('batiment', 'Bâtiment'),
                    ('vegetation', 'Végétation'),
                    ('vehicule', 'Véhicule'),
                    ('industriel', 'Site industriel'),
                    ('autre_feu', 'Autre foyer'),
                ],
            },
            {
                'nom': 'evacuation',
                'label': 'Évacuation demandée',
                'type': 'checkbox',
                'requis': False,
            },
            {
                'nom': 'perimetre_m',
                'label': 'Périmètre de sécurité',
                'type': 'number',
                'requis': False,
                'unite': 'm',
                'min': 0,
                'max': 5000,
            },
        ],
    },
    {
        'code': 'inondation',
        'label': 'Inondation',
        'icone': '🌊',
        'resume': 'Crue, ruissellement ou rupture de canalisation.',
        'geo': True,
        'geo_requis': True,
        'champs': [
            {
                'nom': 'origine',
                'label': "Origine de l'eau",
                'type': 'select',
                'requis': True,
                'choices': [
                    ('crue', 'Crue'),
                    ('ruissellement', 'Ruissellement'),
                    ('canalisation', 'Rupture de canalisation'),
                    ('submersion', 'Submersion'),
                ],
            },
            {
                'nom': 'hauteur_cm',
                'label': "Hauteur d'eau estimée",
                'type': 'number',
                'requis': False,
                'unite': 'cm',
                'min': 0,
                'max': 1000,
            },
            {
                'nom': 'secteur',
                'label': 'Secteur inondé',
                'type': 'text',
                'requis': False,
                'max_length': 180,
            },
        ],
    },
    {
        'code': 'coupure_eau',
        'label': "Coupure d'eau",
        'icone': '💧',
        'resume': 'Interruption de la distribution d\'eau potable.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'motif',
                'label': 'Motif',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('travaux', 'Travaux'),
                    ('casse', 'Casse de conduite'),
                    ('pollution', 'Eau non conforme'),
                    ('maintenance', 'Maintenance'),
                ],
            },
            {
                'nom': 'secteur',
                'label': 'Secteur desservi',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
            {
                'nom': 'debut',
                'label': 'Début prévu',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
            {
                'nom': 'fin',
                'label': 'Fin prévue',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
            {
                'nom': 'point_relais',
                'label': "Point d'eau de remplacement",
                'type': 'textarea',
                'requis': False,
                'max_length': 800,
            },
        ],
    },
    {
        'code': 'coupure_electricite',
        'label': "Coupure d'électricité",
        'icone': '⚡',
        'resume': 'Panne de courant, éclairage ou feux tricolores.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'motif',
                'label': 'Motif',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('avarie', 'Avarie'),
                    ('travaux', 'Travaux'),
                    ('intemperie', 'Intempérie'),
                    ('surcharge', 'Surcharge'),
                ],
            },
            {
                'nom': 'secteur',
                'label': 'Secteur concerné',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
            {
                'nom': 'debut',
                'label': 'Début',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
            {
                'nom': 'fin',
                'label': 'Fin estimée',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
            {
                'nom': 'impact',
                'label': 'Impact principal',
                'type': 'select',
                'requis': False,
                'choices': [
                    ('habitations', 'Habitations'),
                    ('eclairage', 'Éclairage public'),
                    ('feux', 'Feux de signalisation'),
                    ('plusieurs', 'Plusieurs usages'),
                ],
            },
        ],
    },
    {
        'code': 'pollution',
        'label': 'Pollution',
        'icone': '🌫️',
        'resume': 'Air, odeur, eau, déchets ou bruit.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'nature',
                'label': 'Nature',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('air', "Qualité de l'air"),
                    ('odeur', 'Odeur'),
                    ('eau', "Pollution de l'eau"),
                    ('dechets', 'Dépôt de déchets'),
                    ('bruit', 'Nuisance sonore'),
                ],
            },
            {
                'nom': 'indice',
                'label': 'Intensité',
                'type': 'select',
                'requis': False,
                'choices': [
                    ('faible', 'Faible'),
                    ('modere', 'Modérée'),
                    ('eleve', 'Élevée'),
                    ('tres_eleve', 'Très élevée'),
                ],
            },
        ],
    },
    {
        'code': 'sante',
        'label': 'Alerte sanitaire',
        'icone': '🩺',
        'resume': 'Eau impropre, épidémie, intoxication ou chaleur.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'nature',
                'label': 'Nature',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('eau', 'Eau non potable'),
                    ('epidemie', 'Épidémie'),
                    ('intoxication', 'Intoxication'),
                    ('chaleur', 'Risque lié à la chaleur'),
                    ('autre_sante', 'Autre risque sanitaire'),
                ],
            },
            {
                'nom': 'public_concerne',
                'label': 'Public concerné',
                'type': 'text',
                'requis': False,
                'max_length': 180,
            },
        ],
    },
    {
        'code': 'travaux',
        'label': 'Travaux',
        'icone': '🚧',
        'resume': 'Chantier de voirie, réseaux ou espaces publics.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'nature',
                'label': 'Nature des travaux',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('voirie', 'Voirie'),
                    ('assainissement', 'Assainissement'),
                    ('eclairage', 'Éclairage'),
                    ('reseaux', 'Réseaux'),
                    ('espaces', 'Espaces verts'),
                ],
            },
            {
                'nom': 'voie',
                'label': 'Lieu du chantier',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
            {
                'nom': 'impact',
                'label': 'Impact sur la circulation',
                'type': 'select',
                'requis': False,
                'choices': [
                    ('aucun', 'Aucun'),
                    ('ralentissement', 'Ralentissement'),
                    ('fermeture', 'Fermeture'),
                    ('deviation', 'Déviation'),
                ],
            },
            {
                'nom': 'debut',
                'label': 'Début',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
            {
                'nom': 'fin',
                'label': 'Fin prévue',
                'type': 'text',
                'requis': False,
                'max_length': 80,
            },
        ],
    },
    {
        'code': 'securite',
        'label': 'Sécurité publique',
        'icone': '🛡️',
        'resume': 'Périmètre, fermeture, rassemblement ou disparition.',
        'geo': True,
        'geo_requis': False,
        'champs': [
            {
                'nom': 'nature',
                'label': 'Nature',
                'type': 'select',
                'requis': True,
                'choices': [
                    ('perimetre', 'Périmètre de sécurité'),
                    ('fermeture', "Fermeture d'un lieu"),
                    ('rassemblement', 'Rassemblement'),
                    ('disparition', 'Disparition'),
                    ('dispositif', 'Dispositif préventif'),
                ],
            },
            {
                'nom': 'lieu',
                'label': 'Lieu',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 180,
            },
        ],
    },
    {
        'code': 'autre',
        'label': 'Autre',
        'icone': '➕',
        'resume': 'Une alerte qui ne figure pas dans la liste.',
        'geo': True,
        'geo_requis': False,
        'champs_libres': True,
        'champs': [
            {
                'nom': 'nom_type',
                'label': 'Nom de cette alerte',
                'type': 'text',
                'requis': True,
                'min_length': 3,
                'max_length': 80,
                'aide': "Par exemple « Essaim d'abeilles » ou « Affaissement de chaussée ».",
            },
        ],
    },
])

CHOIX_TYPES = [(type_def['code'], type_def['label']) for type_def in CATALOGUE]
TYPES_PAR_CODE = {type_def['code']: type_def for type_def in CATALOGUE}


def par_code(code):
    return TYPES_PAR_CODE.get(code)


def icone_pour(type_alerte):
    type_def = par_code(type_alerte)
    return type_def['icone'] if type_def else ''


def libelle_pour(type_alerte, attributs=None):
    attributs = attributs or {}
    if type_alerte == 'autre':
        nom = str(attributs.get('nom_type') or '').strip()
        return nom or 'Autre'
    type_def = par_code(type_alerte)
    if type_def:
        return type_def['label']
    return 'Non classée'


def lignes_pour(type_alerte, attributs):
    """Caractéristiques prêtes à afficher, sans la position ni les clés internes."""
    attributs = attributs or {}
    type_def = par_code(type_alerte)
    if not type_def:
        return []
    lignes = []
    for champ in type_def['champs']:
        if champ['nom'] not in attributs:
            continue
        brut = attributs[champ['nom']]
        if brut in ('', None, False):
            continue
        if champ['type'] == 'select':
            affiche = dict(champ['choices']).get(brut, brut)
        elif champ['type'] == 'checkbox':
            affiche = 'Oui'
        else:
            affiche = brut
        unite = champ.get('unite')
        if unite:
            affiche = f'{affiche} {unite}'
        lignes.append({'label': champ['label'], 'valeur': affiche})
    for libre in attributs.get('champs_libres') or []:
        label = str(libre.get('label') or '').strip()
        valeur = str(libre.get('valeur') or '').strip()
        if label and valeur:
            lignes.append({'label': label, 'valeur': valeur})
    return lignes
