import os
from decimal import Decimal, InvalidOperation
from django import forms
from django.utils import timezone
from django.utils.text import get_valid_filename
from .alert_types import (
    CHOIX_ZONES,
    PorteeDiffusion,
    TypeAlerte,
    ZONES_COMMUNE,
    zone_par_code,
)
from .models import Alerte
from .summarizer import SEUIL_CARACTERES_LONG, SEUIL_MOTS_LONG, generer_resume_automatique
from .types_alerte import CATALOGUE, par_code

# Formats de fichiers autorisés pour les uploads de pièces jointes
EXTENSIONS_AUTORISEES = ['.pdf', '.png', '.jpg', '.jpeg', '.webp', '.doc', '.docx']
# Taille maximale autorisée : 5 Mo
TAILLE_MAX_FICHIER = 5 * 1024 * 1024  # 5 Mo
MAX_CHAMPS_LIBRES = 12


class CoordonneeField(forms.DecimalField):
    """Accepte une coordonnée avec un point ou une virgule décimale."""

    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip().replace(' ', '').replace(',', '.')
        return super().to_python(value)


class PermissiveClearableFileInput(forms.ClearableFileInput):
    """
    Widget de téléversement permissif :
    Si l'utilisateur coche la case 'Supprimer' et sélectionne en même temps
    un nouveau fichier, le nouveau fichier remplace l'existant sans déclencher
    l'erreur de contradiction standard de Django (FILE_INPUT_CONTRADICTION).
    """
    clear_checkbox_label = "Supprimer la pièce jointe actuelle"
    initial_text = "Fichier actuellement associé"
    input_text = "Sélectionner un nouveau fichier"

    def value_from_datadict(self, data, files, name):
        upload = files.get(name)
        # Si un nouveau fichier est téléversé, il a la priorité absolue (remplacement)
        if upload:
            return upload
        # Sinon, si la case d'effacement est cochée, on supprime le fichier
        if not self.is_required and forms.CheckboxInput().value_from_datadict(
            data, files, self.clear_checkbox_name(name)
        ):
            return False
        return upload


def _lire_champ(champ, brut):
    """Valide une caractéristique et la rend sérialisable en JSON."""
    if champ['type'] == 'checkbox':
        coche = str(brut or '').strip().lower() in {'on', 'true', '1', 'oui'}
        return True, coche, None

    texte = '' if brut is None else str(brut).strip()
    if not texte:
        if champ.get('requis'):
            return False, None, "Ce champ est obligatoire pour ce type d'alerte."
        return True, None, None

    if champ['type'] == 'select':
        if texte not in {valeur for valeur, _label in champ['choices']}:
            return False, None, 'Choisissez une valeur de la liste.'
        return True, texte, None

    if champ['type'] == 'number':
        try:
            nombre = Decimal(texte.replace(',', '.'))
        except InvalidOperation:
            return False, None, 'Indiquez un nombre valide.'
        if 'min' in champ and nombre < champ['min']:
            return False, None, f"La valeur minimale est {champ['min']}."
        if 'max' in champ and nombre > champ['max']:
            return False, None, f"La valeur maximale est {champ['max']}."
        affiche = format(nombre, 'f')
        if '.' in affiche:
            affiche = affiche.rstrip('0').rstrip('.')
        return True, affiche, None

    limite = champ.get('max_length', 800 if champ['type'] == 'textarea' else 180)
    if len(texte) > limite:
        return False, None, f'Ce texte ne peut pas dépasser {limite} caractères.'
    minimum = champ.get('min_length', 1)
    if len(texte) < minimum:
        return False, None, f'Ce champ doit comporter au moins {minimum} caractères.'
    return True, texte, None


def _valeurs_multiples(data, nom):
    if hasattr(data, 'getlist'):
        return data.getlist(nom)
    brut = data.get(nom, [])
    if brut in (None, ''):
        return []
    if isinstance(brut, (list, tuple)):
        return list(brut)
    return [brut]


class AlerteForm(forms.ModelForm):
    generer_resume_auto = forms.BooleanField(
        required=False,
        initial=True,
        label="Générer automatiquement le résumé court",
        help_text=(
            f"Activé par défaut pour synthétiser tout communiqué dès "
            f"{SEUIL_CARACTERES_LONG} caractères ou {SEUIL_MOTS_LONG} mots."
        ),
        widget=forms.CheckboxInput(attrs={'class': 'resume-toggle-checkbox'}),
    )

    class Meta:
        model = Alerte
        fields = [
            'type_alerte', 'type_personnalise', 'titre', 'contenu', 'resume_auto',
            'niveau_urgence', 'date_expiration',
            'portee_diffusion', 'zone_impactee', 'rayon_km',
            'latitude', 'longitude', 'piece_jointe',
        ]
        widgets = {
            'type_alerte': forms.RadioSelect(),
            'type_personnalise': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Ex : Essaim d'abeilles ou affaissement de voirie",
                'maxlength': '120',
            }),
            'titre': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Ex : Vigilance orange — vents violents sur le centre-ville",
                'maxlength': '200',
            }),
            'contenu': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 5,
                'placeholder': "Message diffusé aux citoyens : objet de l'alerte, mesures à respecter et secteurs concernés...",
            }),
            'resume_auto': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': "Laissez vide pour la génération automatique, ou saisissez un résumé court personnalisé...",
            }),
            'niveau_urgence': forms.Select(attrs={
                'class': 'form-control form-select',
            }),
            'date_expiration': forms.DateTimeInput(
                attrs={
                    'class': 'form-control',
                    'type': 'datetime-local',
                },
                format='%Y-%m-%dT%H:%M'
            ),
            'portee_diffusion': forms.RadioSelect(),
            'zone_impactee': forms.Select(attrs={
                'class': 'form-control form-select',
            }),
            'rayon_km': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': '0.1',
                'min': '0.1',
                'max': '50',
                'inputmode': 'decimal',
                'placeholder': '2.0',
            }),
            'latitude': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': 'any',
                'inputmode': 'decimal',
                'placeholder': '36.806500',
            }),
            'longitude': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': 'any',
                'inputmode': 'decimal',
                'placeholder': '10.181500',
            }),
            'piece_jointe': PermissiveClearableFileInput(attrs={
                'class': 'form-control',
                'accept': '.pdf,.png,.jpg,.jpeg,.webp,.doc,.docx',
            }),
        }
        labels = {
            'type_alerte': "Type d'alerte",
            'type_personnalise': "Nom du type personnalisé",
            'titre': "Titre de l'alerte",
            'contenu': "Message aux citoyens",
            'resume_auto': "Version courte (résumé automatique)",
            'niveau_urgence': "Niveau d'urgence",
            'date_expiration': "Date et heure d'expiration",
            'portee_diffusion': "Ciblage géographique",
            'zone_impactee': "Quartier / Zone impactée",
            'rayon_km': "Rayon d'impact (km)",
            'latitude': 'Latitude',
            'longitude': 'Longitude',
            'piece_jointe': "Pièce jointe (Arrêté, schéma, communiqué)",
        }
        help_texts = {
            'type_alerte': "Choisissez la situation. Ses caractéristiques s'affichent ensuite.",
            'type_personnalise': "Utilisé lorsque le type choisi est « Autre ».",
            'titre': "Un intitulé clair et explicite pour les citoyens.",
            'contenu': "Texte officiel de l'alerte. Les caractéristiques du type précisent les faits.",
            'resume_auto': "Affichée en priorité dans le fil et dans la fiche « L'essentiel » lorsque le communiqué est long.",
            'date_expiration': "L'alerte ne doit pas expirer dans le passé.",
            'portee_diffusion': "Diffusez à toute la commune ou avertissez uniquement les résidents d'une zone impactée.",
            'zone_impactee': "Sélectionnez le secteur concerné pour centrer automatiquement le périmètre.",
            'rayon_km': "Distance maximale (en km) depuis le point GPS pour recevoir l'alerte ciblée.",
            'piece_jointe': "Formats acceptés : PDF, PNG, JPG, JPEG, WEBP, DOC, DOCX (Max : 5 Mo).",
        }
        error_messages = {
            'type_alerte': {'required': "Choisissez le type d'alerte."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['type_alerte'].required = True
        self.fields['type_personnalise'].required = False
        self.fields['portee_diffusion'].required = False
        self.fields['zone_impactee'].required = False
        self.fields['zone_impactee'].choices = [('', '— Périmètre libre sur carte —'), *CHOIX_ZONES]
        for nom in ('latitude', 'longitude'):
            ancien = self.fields[nom]
            self.fields[nom] = CoordonneeField(
                required=False,
                max_digits=9,
                decimal_places=6,
                label=ancien.label,
                help_text=ancien.help_text,
                widget=ancien.widget,
            )
            self.fields[nom].localize = False
        ancien_rayon = self.fields['rayon_km']
        self.fields['rayon_km'] = CoordonneeField(
            required=False,
            max_digits=5,
            decimal_places=2,
            label=ancien_rayon.label,
            help_text=ancien_rayon.help_text,
            widget=ancien_rayon.widget,
        )
        self.fields['rayon_km'].localize = False
        if not self.is_bound and not self.initial.get('portee_diffusion'):
            self.initial['portee_diffusion'] = (
                self.instance.portee_diffusion if self.instance and self.instance.pk else PorteeDiffusion.COMMUNE
            )
        if not self.is_bound and self.initial.get('rayon_km') in (None, ''):
            self.initial['rayon_km'] = (
                self.instance.rayon_km if self.instance and self.instance.pk else Decimal('2.00')
            )
        self.erreurs_attributs = {}
        self.attributs_nettoyes = {}
        self.valeurs_attributs = {}
        self.catalogue = CATALOGUE
        self.zones_commune = ZONES_COMMUNE
        self.seuil_long_caracteres = SEUIL_CARACTERES_LONG
        self.seuil_long_mots = SEUIL_MOTS_LONG
        self.fields['resume_auto'].required = False

        if self.instance and self.instance.pk and self.instance.date_expiration:
            self.initial['date_expiration'] = self.instance.date_expiration.strftime('%Y-%m-%dT%H:%M')

        if self.instance and self.instance.pk and self.instance.resume_auto:
            auto_attendu = generer_resume_automatique(self.instance.contenu, self.instance.titre)
            if self.instance.resume_auto.strip() != auto_attendu.strip():
                self.initial['generer_resume_auto'] = False

        if self.is_bound:
            self.type_selectionne = self.data.get('type_alerte') or ''
            mode = self.data.get('mode_localisation') or 'carte'
            for type_def in CATALOGUE:
                for champ in type_def['champs']:
                    if champ['type'] == 'checkbox':
                        self.valeurs_attributs[champ['field_name']] = 'on' if self.data.get(champ['field_name']) else ''
                    else:
                        self.valeurs_attributs[champ['field_name']] = self.data.get(champ['field_name'], '')
        else:
            self.type_selectionne = self.instance.type_alerte if self.instance and self.instance.pk else ''
            attributs = self.instance.attributs or {} if self.instance and self.instance.pk else {}
            mode = attributs.get('mode_localisation') or 'carte'
            type_def = par_code(self.type_selectionne)
            if type_def:
                for champ in type_def['champs']:
                    brut = attributs.get(champ['nom'], '')
                    if champ['type'] == 'checkbox':
                        self.valeurs_attributs[champ['field_name']] = 'on' if brut else ''
                    elif brut is None:
                        self.valeurs_attributs[champ['field_name']] = ''
                    else:
                        self.valeurs_attributs[champ['field_name']] = brut

        if mode not in ('carte', 'numerique'):
            mode = 'carte'
        self.valeurs_attributs['mode_localisation'] = mode
        type_courant = par_code(self.type_selectionne)
        self.localisation_visible = bool(type_courant and type_courant.get('geo'))
        self.type_geo_requis = bool(type_courant and type_courant.get('geo_requis'))

    @property
    def champs_libres_saisis(self):
        if self.is_bound:
            labels = _valeurs_multiples(self.data, 'libre_label')
            valeurs = _valeurs_multiples(self.data, 'libre_valeur')
            total = max(len(labels), len(valeurs))
            lignes = []
            for index in range(total):
                label = labels[index] if index < len(labels) else ''
                valeur = valeurs[index] if index < len(valeurs) else ''
                lignes.append({'label': label, 'valeur': valeur})
            return lignes or [{'label': '', 'valeur': ''}]
        if self.instance and self.instance.pk:
            libres = (self.instance.attributs or {}).get('champs_libres') or []
            if libres:
                return libres
        return [{'label': '', 'valeur': ''}]

    def clean_titre(self):
        titre = self.cleaned_data.get('titre', '').strip()
        if len(titre) < 5:
            raise forms.ValidationError("Le titre doit comporter au moins 5 caractères.")
        return titre

    def clean_contenu(self):
        contenu = self.cleaned_data.get('contenu', '').strip()
        if len(contenu) < 10:
            raise forms.ValidationError("Le contenu doit comporter au moins 10 caractères explicatifs.")
        return contenu

    def clean_date_expiration(self):
        date_expiration = self.cleaned_data.get('date_expiration')
        if not date_expiration:
            raise forms.ValidationError("La date d'expiration est obligatoire.")
        if date_expiration <= timezone.now():
            # Si l'alerte existe déjà et qu'on ne modifie pas sa date déjà passée
            if not (self.instance.pk and self.instance.date_expiration == date_expiration):
                raise forms.ValidationError("La date d'expiration doit être ultérieure à la date et heure actuelles.")
        return date_expiration

    def clean_latitude(self):
        latitude = self.cleaned_data.get('latitude')
        if latitude is not None and (latitude < -90 or latitude > 90):
            raise forms.ValidationError("La latitude doit être comprise entre -90 et 90.")
        return latitude

    def clean_longitude(self):
        longitude = self.cleaned_data.get('longitude')
        if longitude is not None and (longitude < -180 or longitude > 180):
            raise forms.ValidationError("La longitude doit être comprise entre -180 et 180.")
        return longitude

    def clean_piece_jointe(self):
        piece_jointe = self.cleaned_data.get('piece_jointe')
        if piece_jointe:
            # 1. Validation de la taille du fichier
            if piece_jointe.size > TAILLE_MAX_FICHIER:
                taille_mo = piece_jointe.size / (1024 * 1024)
                raise forms.ValidationError(
                    f"Le fichier est trop volumineux ({taille_mo:.1f} Mo). La taille maximale autorisée est de 5 Mo."
                )

            # 2. Validation de l'extension de fichier
            nom_fichier = piece_jointe.name
            extension = os.path.splitext(nom_fichier)[1].lower()
            if extension not in EXTENSIONS_AUTORISEES:
                formats_str = ", ".join([ext.upper().replace('.', '') for ext in EXTENSIONS_AUTORISEES])
                raise forms.ValidationError(
                    f"Le format '{extension}' n'est pas autorisé. Formats acceptés : {formats_str}."
                )

            # 3. Sécurisation du nom de fichier
            piece_jointe.name = get_valid_filename(nom_fichier)

        return piece_jointe

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get('type_alerte')
        self.attributs_nettoyes = {}
        if not code:
            return cleaned

        type_def = par_code(code)
        if not type_def:
            self.add_error('type_alerte', "Ce type d'alerte n'est pas reconnu.")
            return cleaned

        attributs = {}
        for champ in type_def['champs']:
            brut_champ = self.data.get(champ['field_name'], '')
            if code == TypeAlerte.AUTRE and champ['nom'] == 'nom_type' and not str(brut_champ or '').strip():
                brut_champ = cleaned.get('type_personnalise') or self.data.get('type_personnalise', '')
            ok, valeur, message = _lire_champ(champ, brut_champ)
            if not ok:
                self.erreurs_attributs[champ['field_name']] = message
                continue
            if champ['type'] == 'checkbox':
                if valeur:
                    attributs[champ['nom']] = True
            elif valeur not in (None, ''):
                attributs[champ['nom']] = valeur

        if type_def.get('champs_libres'):
            libres, erreur_libres = self._champs_libres()
            if erreur_libres:
                self.erreurs_attributs['champs_libres'] = erreur_libres
            elif libres:
                attributs['champs_libres'] = libres

        if self.erreurs_attributs:
            self.add_error(None, "Complétez les caractéristiques propres au type d'alerte choisi.")

        if code == TypeAlerte.AUTRE:
            cleaned['type_personnalise'] = str(attributs.get('nom_type') or cleaned.get('type_personnalise') or '').strip()
        else:
            cleaned['type_personnalise'] = ''

        latitude = cleaned.get('latitude')
        longitude = cleaned.get('longitude')
        if (latitude is None) != (longitude is None):
            self.add_error('latitude', 'Indiquez à la fois la latitude et la longitude.')

        zone = (cleaned.get('zone_impactee') or '').strip()
        portee = cleaned.get('portee_diffusion') or PorteeDiffusion.COMMUNE
        if zone and not self.data.get('portee_diffusion'):
            portee = PorteeDiffusion.ZONE
        cleaned['portee_diffusion'] = portee

        rayon = cleaned.get('rayon_km')
        zone_def = zone_par_code(zone) if zone else None

        if portee == PorteeDiffusion.COMMUNE:
            cleaned['zone_impactee'] = ''
            if rayon is None:
                cleaned['rayon_km'] = Decimal('2.00')
        else:
            if not zone_def and (latitude is None or longitude is None):
                self.add_error(
                    'zone_impactee',
                    "Pour une diffusion ciblée, sélectionnez une zone impactée ou indiquez une position GPS.",
                )
            if zone_def and latitude is None and longitude is None:
                latitude = Decimal(f"{zone_def['latitude']:.6f}")
                longitude = Decimal(f"{zone_def['longitude']:.6f}")
                cleaned['latitude'] = latitude
                cleaned['longitude'] = longitude
            if rayon is None:
                rayon = Decimal(str(zone_def['rayon_defaut_km'])) if zone_def else Decimal('2.00')
                cleaned['rayon_km'] = rayon
            elif rayon < Decimal('0.10') or rayon > Decimal('50.00'):
                self.add_error('rayon_km', "Le rayon d'impact doit être compris entre 0,1 et 50 km.")

        if type_def.get('geo_requis') and latitude is None:
            self.add_error(
                'latitude',
                "L'emplacement est obligatoire : cliquez sur la carte ou saisissez les coordonnées.",
            )
        elif type_def.get('geo') and latitude is not None and longitude is not None:
            mode = self.data.get('mode_localisation') or 'carte'
            attributs['mode_localisation'] = mode if mode in ('carte', 'numerique') else 'carte'

        self.attributs_nettoyes = attributs
        return cleaned

    def _champs_libres(self):
        labels = _valeurs_multiples(self.data, 'libre_label')
        valeurs = _valeurs_multiples(self.data, 'libre_valeur')
        total = max(len(labels), len(valeurs))
        if total > MAX_CHAMPS_LIBRES:
            return [], f"Vous pouvez ajouter au plus {MAX_CHAMPS_LIBRES} caractéristiques."
        libres = []
        for index in range(total):
            label = (labels[index] if index < len(labels) else '').strip()
            valeur = (valeurs[index] if index < len(valeurs) else '').strip()
            if not label and not valeur:
                continue
            if not label or not valeur:
                return [], "Chaque caractéristique ajoutée doit avoir un intitulé et une valeur."
            if len(label) > 80 or len(valeur) > 300:
                return [], "Un intitulé est limité à 80 caractères et une valeur à 300."
            libres.append({'label': label, 'valeur': valeur})
        return libres, None

    def save(self, commit=True):
        alerte = super().save(commit=False)
        alerte.attributs = dict(self.attributs_nettoyes)
        alerte.details_specifiques = dict(self.attributs_nettoyes)
        alerte.type_personnalise = self.cleaned_data.get('type_personnalise', '')
        resume_saisi = (self.cleaned_data.get('resume_auto') or '').strip()
        mode_auto = bool(self.cleaned_data.get('generer_resume_auto'))
        if not mode_auto and resume_saisi:
            alerte._conserver_resume_manuel = True
            alerte.resume_auto = resume_saisi
        else:
            alerte._conserver_resume_manuel = False
        if commit:
            alerte.save()
            self.save_m2m()
        return alerte


class MaZoneForm(forms.Form):
    """Permet à un résident de déclarer son secteur ou sa position GPS pour les alertes ciblées."""

    zone_residence = forms.ChoiceField(
        required=False,
        choices=[('', '— Choisir mon quartier —'), *CHOIX_ZONES],
        label="Mon quartier / secteur",
        widget=forms.Select(attrs={'class': 'form-control form-select'}),
    )
    latitude = CoordonneeField(
        required=False,
        max_digits=9,
        decimal_places=6,
        label="Ma latitude",
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': 'any',
            'inputmode': 'decimal',
            'placeholder': '36.806500',
        }),
    )
    longitude = CoordonneeField(
        required=False,
        max_digits=9,
        decimal_places=6,
        label="Ma longitude",
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': 'any',
            'inputmode': 'decimal',
            'placeholder': '10.181500',
        }),
    )

    def clean(self):
        cleaned = super().clean()
        lat = cleaned.get('latitude')
        lng = cleaned.get('longitude')
        if (lat is None) != (lng is None):
            self.add_error('latitude', "Indiquez à la fois la latitude et la longitude.")
        return cleaned
