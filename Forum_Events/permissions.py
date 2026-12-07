from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.contrib.auth.mixins import UserPassesTestMixin
from django.db.models import Q
from django.utils import timezone

from accounts.models import User

from .models import ForumSanction


def can_moderate_forum(user):
    return user.is_authenticated and user.is_active and (
        user.is_superuser
        or user.is_staff
        or user.role in (User.Role.MODERATEUR, User.Role.ADMIN)
    )


def can_sanction_forum_member(moderator, target):
    if not can_moderate_forum(moderator) or moderator.pk == target.pk:
        return False
    return moderator.is_superuser or (
        not target.is_staff
        and not target.is_superuser
        and target.role not in (User.Role.MODERATEUR, User.Role.ADMIN)
    )


def is_forum_banned(user):
    if not user.is_authenticated:
        return False
    return active_forum_sanctions(user).filter(
        scope__in=(ForumSanction.Scope.FORUM, ForumSanction.Scope.ACCOUNT)
    ).exists()


def cannot_create_forum_threads(user):
    if not user.is_authenticated:
        return False
    return active_forum_sanctions(user).filter(
        scope__in=(
            ForumSanction.Scope.THREADS,
            ForumSanction.Scope.FORUM,
            ForumSanction.Scope.ACCOUNT,
        )
    ).exists()


def is_forum_account_locked(user):
    if not user.is_authenticated:
        return False
    return active_forum_sanctions(user).filter(
        scope=ForumSanction.Scope.ACCOUNT
    ).exists()


def active_forum_sanctions(user):
    return ForumSanction.objects.filter(
        user=user,
        kind=ForumSanction.Kind.BAN,
        revoked_at__isnull=True,
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))


def forum_moderator_required(view_func):
    @wraps(view_func)
    @login_required(login_url=settings.LOGIN_URL)
    def wrapped(request, *args, **kwargs):
        if not can_moderate_forum(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return wrapped


class ForumModeratorRequiredMixin(UserPassesTestMixin):
    login_url = settings.LOGIN_URL

    def test_func(self):
        return can_moderate_forum(self.request.user)
