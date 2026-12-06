from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import RegexValidator

from Forum_Events.models import MemberProfile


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
    requested_role = forms.ChoiceField(
        label="Rôle souhaité",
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
            "requested_role",
        )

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
        user.role = get_user_model().Role.CITOYEN
        requested_role = (
            self.cleaned_data.get("requested_role")
            or get_user_model().Role.CITOYEN
        )
        user.requested_role = (
            requested_role
            if requested_role != get_user_model().Role.CITOYEN
            else ""
        )
        if commit:
            user.save()
        return user


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = get_user_model()
        fields = ("username", "first_name", "last_name", "email", "telephone")

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if get_user_model().objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Cette adresse e-mail est deja utilisee.")
        return email


class MemberProfileForm(forms.ModelForm):
    class Meta:
        model = MemberProfile
        fields = ("image",)

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("La photo ne doit pas depasser 5 Mo.")
        return image
