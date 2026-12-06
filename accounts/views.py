from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView
from django.views.decorators.http import require_POST

from .forms import MemberProfileForm, RegistrationForm, UserProfileForm
from .navigation import module_cards_for
from Forum_Events.models import MemberProfile


class PlatformLoginView(LoginView):
    def get_default_redirect_url(self):
        return reverse_lazy("accounts:dashboard")


class LegacyLoginView(LoginView):
    def get_default_redirect_url(self):
        return reverse_lazy("forum:dashboard")


def home(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    return render(
        request,
        "home.html",
        {"role_choices": get_user_model().PUBLIC_ROLE_CHOICES},
    )


class SignUpView(CreateView):
    form_class = RegistrationForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("accounts:dashboard")

    def get_initial(self):
        initial = super().get_initial()
        requested_role = self.request.GET.get("requested_role")
        allowed_roles = dict(get_user_model().PUBLIC_ROLE_CHOICES)
        if requested_role in allowed_roles:
            initial["requested_role"] = requested_role
        return initial

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        if self.object.requested_role:
            messages.success(
                self.request,
                "Votre compte citoyen a été créé. Votre demande de rôle "
                f"« {self.object.get_requested_role_display()} » sera examinée "
                "par un administrateur.",
            )
        else:
            messages.success(self.request, "Votre compte a été créé.")
        return response


@login_required
def dashboard(request):
    return render(
        request,
        "accounts/dashboard.html",
        {
            "module_cards": module_cards_for(request.user),
            "is_role_admin": request.user.est_administrateur,
        },
    )


def _can_manage_roles(user):
    return (
        user.is_authenticated
        and user.is_active
        and user.est_administrateur
    )


@user_passes_test(_can_manage_roles, login_url="accounts:login")
def role_management(request):
    user_model = get_user_model()
    accounts = user_model.objects.order_by("username")
    pending_requests = accounts.exclude(requested_role="")
    if not request.user.is_superuser:
        accounts = accounts.exclude(is_superuser=True).exclude(role=user_model.Role.ADMIN)
        pending_requests = pending_requests.exclude(is_superuser=True).exclude(
            role=user_model.Role.ADMIN
        )
    return render(
        request,
        "accounts/role_management.html",
        {
            "accounts": accounts,
            "pending_requests": pending_requests,
            "pending_count": pending_requests.count(),
        },
    )


@user_passes_test(_can_manage_roles, login_url="accounts:login")
@require_POST
def review_role_request(request, user_id):
    user_model = get_user_model()
    account = get_object_or_404(user_model, pk=user_id)
    if (
        account.is_superuser or account.role == user_model.Role.ADMIN
    ) and not request.user.is_superuser:
        raise PermissionDenied

    action = request.POST.get("action")
    if not account.requested_role:
        messages.error(request, "Cette demande de rôle a déjà été traitée.")
    elif action == "approve":
        if account.requested_role not in dict(user_model.PUBLIC_ROLE_CHOICES):
            messages.error(request, "Le rôle demandé n’est pas reconnu.")
        else:
            account.role = account.requested_role
            account.requested_role = ""
            account.is_staff = (
                account.is_superuser
                or account.role in (user_model.Role.AGENT, user_model.Role.ADMIN)
            )
            account.save(update_fields={"role", "requested_role", "is_staff"})
            messages.success(
                request,
                f"Le rôle « {account.get_role_display()} » a été attribué à {account.username}.",
            )
    elif action == "reject":
        account.requested_role = ""
        account.save(update_fields={"requested_role"})
        messages.success(request, f"La demande de rôle de {account.username} a été refusée.")
    else:
        messages.error(request, "Action de validation inconnue.")
    return redirect("accounts:role-management")


@login_required
def profile(request, username=None):
    if username:
        profile_user = get_object_or_404(get_user_model(), username=username)
    else:
        profile_user = request.user

    member_profile, _ = MemberProfile.objects.get_or_create(user=profile_user)
    context = {
        "profile": profile_user,
        "member_profile": member_profile,
        "is_owner": request.user.is_authenticated and request.user.pk == profile_user.pk,
    }
    return render(request, "registration/profile.html", context)


@login_required
def profile_edit(request):
    member_profile, _ = MemberProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        user_form = UserProfileForm(request.POST, instance=request.user)
        profile_form = MemberProfileForm(request.POST, request.FILES, instance=member_profile)
        if user_form.is_valid() and profile_form.is_valid():
            user = user_form.save()
            profile_form.save()
            messages.success(request, "Votre profil a ete mis a jour.")
            return redirect("accounts:profile")
    else:
        user_form = UserProfileForm(instance=request.user)
        profile_form = MemberProfileForm(instance=member_profile)

    return render(
        request,
        "registration/profile_edit.html",
        {"user_form": user_form, "profile_form": profile_form},
    )


@login_required
def delete_account(request):
    if request.method == "POST":
        user = request.user
        user_id = user.pk
        from django.contrib.auth import logout
        logout(request)
        get_user_model().objects.filter(pk=user_id).delete()
        messages.success(request, "Votre compte a ete definitivement supprimé.")
        return redirect("home")

    return render(request, "registration/account_delete.html")
