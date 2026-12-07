from decimal import Decimal, InvalidOperation
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import RegexValidator

from Forum_Events.models import MemberProfile
from actualites.alert_types import CHOIX_ZONES


telephone_validator = RegexValidator(
    regex=r"^\+?[0-9][0-9\s().-]{6,13}$",
    message="Saisissez un numéro valide : chiffres, espaces, +, parenthèses ou tirets.",
)


class RegistrationForm(UserCreationForm):
    first_name = forms.CharField(label="Prénom", max_length=150, required=False)
    last_name = forms.CharField(label="Nom", max_length=150, required=False)
    email = forms.EmailField(
        label="Adresse e-mail",
        required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    telephone = forms.CharField(
        label="Téléphone",
        max_length=15,
        required=False,
        validators=[telephone_validator],
        help_text="Exemple : +216 12 345 678",
        widget=forms.TextInput(
            attrs={"autocomplete": "tel", "inputmode": "tel"}
        ),
    )
    role = forms.ChoiceField(
        label="Rôle",
        choices=get_user_model().PUBLIC_ROLE_CHOICES,
        initial=get_user_model().Role.CITOYEN,
        required=False,
    )

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "telephone",
            "role",
        )

    def __init__(self, *args, **kwargs):
        if args and args[0] is not None:
            data = args[0].copy()
            if not data.get("role") and data.get("requested_role"):
                data["role"] = data["requested_role"]
            args = (data, *args[1:])
        elif kwargs.get("data") is not None:
            data = kwargs["data"].copy()
            if not data.get("role") and data.get("requested_role"):
                data["role"] = data["requested_role"]
            kwargs["data"] = data
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        if email and get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Cette adresse e-mail est déjà utilisée.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["first_name"].strip()
        user.last_name = self.cleaned_data["last_name"].strip()
        user.email = self.cleaned_data["email"].strip()
        user.telephone = self.cleaned_data.get("telephone", "").strip()
        user.role = self.cleaned_data.get("role") or get_user_model().Role.CITOYEN
        if commit:
            user.save()
        return user


class UserProfileForm(forms.ModelForm):
    zone_residence = forms.ChoiceField(
        label="Quartier / Zone de résidence",
        choices=[('', '— Non renseignée —'), *CHOIX_ZONES],
        required=False,
    )

    class Meta:
        model = get_user_model()
        fields = (
            "username",
            "first_name",
            "last_name",
            "email",
            "telephone",
            "zone_residence",
            "latitude",
            "longitude",
        )
        widgets = {
            "latitude": forms.NumberInput(attrs={"step": "any", "placeholder": "Ex : 36.806500"}),
            "longitude": forms.NumberInput(attrs={"step": "any", "placeholder": "Ex : 10.181500"}),
        }
        help_texts = {
            "zone_residence": "Permet de recevoir uniquement les alertes ciblées sur votre secteur.",
            "latitude": "Optionnel : affinez votre position GPS pour les alertes par rayon.",
            "longitude": "Optionnel : doit être indiqué avec la latitude.",
        }

    def clean(self):
        cleaned = super().clean()
        lat = cleaned.get("latitude")
        lng = cleaned.get("longitude")
        if (lat is None) != (lng is None):
            self.add_error("latitude", "Indiquez à la fois la latitude et la longitude.")
        return cleaned

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if get_user_model().objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Cette adresse e-mail est deja utilisee.")
        return email


class MemberProfileForm(forms.ModelForm):
    class Meta:
        model = MemberProfile
        fields = ("image",)
        widgets = {
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"})
        }

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("La photo ne doit pas depasser 5 Mo.")
        return image
