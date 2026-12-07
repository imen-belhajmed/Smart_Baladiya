from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q
from django.db.models.deletion import ProtectedError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from .forms import (
    CategoryForm,
    CommentForm,
    ContentReportForm,
    EventPromotionForm,
    ForumSanctionForm,
    MemberProfileForm,
    ModerationContentActionForm,
    ModerationNoteForm,
    ModerationRuleForm,
    ThreadForm,
)
from accounts.forms import RegistrationForm
from .models import (
    Category,
    Comment,
    ContentReport,
    DetectedEventCandidate,
    ForumLike,
    ForumSanction,
    MemberProfile,
    ModerationAction,
    ModerationNote,
    ModerationRule,
    ModerationStatus,
    Thread,
    ThreadMedia,
)
from .ai_moderation import moderate_forum_content
from .moderation import detect_event_candidate, trending_categories
from .permissions import (
    ForumModeratorRequiredMixin,
    can_moderate_forum,
    can_sanction_forum_member,
    cannot_create_forum_threads,
    forum_moderator_required,
    is_forum_account_locked,
    is_forum_banned,
)


PUBLIC_MODERATION_STATUSES = (
    ModerationStatus.APPROVED,
    ModerationStatus.FLAGGED,
)
MODERATION_QUEUE_SECTION_PAGE_SIZE = 1
MODERATION_ACTIONS_PAGE_SIZE = 10


def _upcoming_events_queryset():
    return (
        Thread.objects.filter(
            kind=Thread.Kind.EVENT,
            moderation_status__in=PUBLIC_MODERATION_STATUSES,
            event_start__gte=timezone.now(),
        )
        .annotate(
            visible_comment_count=Count(
                "comments",
                filter=Q(comments__moderation_status__in=PUBLIC_MODERATION_STATUSES),
                distinct=True,
            ),
            thread_like_count=Count("likes", distinct=True),
            comment_like_count=Count(
                "comments__likes",
                filter=Q(
                    comments__moderation_status__in=PUBLIC_MODERATION_STATUSES
                ),
                distinct=True,
            ),
        )
        .annotate(
            engagement_like_count=F("thread_like_count") + F("comment_like_count"),
            engagement_score=(
                F("visible_comment_count") * 3
                + F("thread_like_count")
                + F("comment_like_count")
            ),
        )
        .select_related("category", "author", "author__member_profile")
        .order_by("-engagement_score", "event_start", "pk")
    )


def _moderation_page_url(request, parameter, page_number):
    query = request.GET.copy()
    if page_number == 1:
        query.pop(parameter, None)
    else:
        query[parameter] = page_number
    encoded_query = query.urlencode()
    return f"{request.path}?{encoded_query}" if encoded_query else request.path


def _moderation_page_context(
    request,
    queryset,
    parameter,
    page_size=MODERATION_QUEUE_SECTION_PAGE_SIZE,
):
    page_obj = Paginator(queryset, page_size).get_page(
        request.GET.get(parameter)
    )
    return {
        "page_obj": page_obj,
        "previous_url": (
            _moderation_page_url(
                request,
                parameter,
                page_obj.previous_page_number(),
            )
            if page_obj.has_previous()
            else ""
        ),
        "next_url": (
            _moderation_page_url(
                request,
                parameter,
                page_obj.next_page_number(),
            )
            if page_obj.has_next()
            else ""
        ),
    }


def _record_action(moderator, kind, reason="", **targets):
    return ModerationAction.objects.create(
        moderator=moderator,
        kind=kind,
        reason=reason,
        **targets,
    )


def _enforce_local_rules(content):
    return moderate_forum_content(content)


def _check_forum_ban(request):
    if not is_forum_banned(request.user):
        return None
    messages.error(
        request,
        "Your forum account is suspended. You can still browse and report content.",
    )
    return redirect("forum:dashboard")


def _check_thread_creation_ban(request):
    if not cannot_create_forum_threads(request.user) or is_forum_banned(request.user):
        return None
    messages.error(
        request,
        "You cannot start new discussions right now, but you can still comment.",
    )
    return redirect("forum:dashboard")


def save_thread_media(thread, form, user):
    last_media_position = (
        thread.media.order_by("-position").values_list("position", flat=True).first()
    )
    position = 0 if last_media_position is None else last_media_position + 1
    for upload in form.cleaned_data.get("media_files", []):
        media = ThreadMedia(
            thread=thread,
            position=position,
            kind=ThreadMedia.kind_for_filename(upload.name),
            file=upload,
            uploaded_by=user,
        )
        media.full_clean()
        media.save()
        position += 1
    for video_url in form.cleaned_data.get("video_links", []):
        media = ThreadMedia(
            thread=thread,
            position=position,
            kind=ThreadMedia.Kind.VIDEO,
            external_url=video_url,
            uploaded_by=user,
        )
        media.full_clean()
        media.save()
        position += 1


class IntegratedUserCreationForm(UserCreationForm):
    pass


class DashboardView(TemplateView):
    template_name = "forum_events/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["categories"] = (
            Category.objects.exclude(name__iexact="Events")
            .annotate(
                thread_count=Count(
                    "threads",
                    filter=Q(
                        threads__kind=Thread.Kind.DISCUSSION,
                        threads__moderation_status__in=PUBLIC_MODERATION_STATUSES,
                    ),
                    distinct=True,
                )
            )
        )
        context["recent_threads"] = (
            Thread.objects.filter(
                kind=Thread.Kind.DISCUSSION,
                moderation_status__in=PUBLIC_MODERATION_STATUSES,
            )
            .exclude(category__name__iexact="Events")
            .annotate(
                visible_comment_count=Count(
                    "comments",
                    filter=Q(
                        comments__moderation_status__in=PUBLIC_MODERATION_STATUSES
                    ),
                    distinct=True,
                )
            )
            .select_related("category", "author", "author__member_profile")[:8]
        )
        context["events"] = _upcoming_events_queryset()
        context["trending_categories"] = trending_categories()
        context["can_moderate"] = can_moderate_forum(self.request.user)
        context["is_forum_banned"] = is_forum_banned(self.request.user)
        context["is_thread_creation_banned"] = (
            cannot_create_forum_threads(self.request.user)
            and not context["is_forum_banned"]
        )
        context["user_sanctions"] = (
            ForumSanction.objects.filter(user=self.request.user)[:10]
            if self.request.user.is_authenticated
            else ForumSanction.objects.none()
        )
        context["event_candidates"] = (
            DetectedEventCandidate.objects.none()
            if not context["can_moderate"]
            else DetectedEventCandidate.objects.filter(
                status=DetectedEventCandidate.Status.SUGGESTED,
                source_thread__moderation_status__in=PUBLIC_MODERATION_STATUSES,
            )
            .select_related("source_thread", "source_comment")
            .order_by("-confidence", "created_at")[:8]
        )
        return context


class SignUpView(CreateView):
    form_class = IntegratedUserCreationForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("forum:dashboard")

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        return response


class ProfileView(TemplateView):
    template_name = "forum_events/profile.html"
    activity_page = None

    def get_template_names(self):
        if self.activity_page in {"threads", "comments"}:
            return ["forum_events/profile_activity.html"]
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = get_object_or_404(
            get_user_model(), username=self.kwargs["username"]
        )
        context["profile"] = profile
        is_profile_page = self.activity_page is None
        context["can_view_sanction_history"] = is_profile_page and (
            can_moderate_forum(self.request.user)
            or (
                self.request.user.is_authenticated
                and self.request.user.pk == profile.pk
                and not is_forum_account_locked(profile)
            )
        )
        if context["can_view_sanction_history"]:
            context["profile_sanctions"] = ForumSanction.objects.filter(
                user=profile
            ).select_related("moderator", "revoked_by")
        context["can_moderate_profile"] = is_profile_page and (
            can_moderate_forum(self.request.user)
            and self.request.user.pk != profile.pk
        )
        context["can_sanction_profile"] = is_profile_page and (
            can_sanction_forum_member(self.request.user, profile)
        )
        if is_profile_page:
            context["member_profile"], _ = MemberProfile.objects.get_or_create(
                user=profile
            )
        profile_threads = Thread.objects.filter(
            author=profile,
            moderation_status__in=PUBLIC_MODERATION_STATUSES,
        ).annotate(
            visible_comment_count=Count(
                "comments",
                filter=Q(comments__moderation_status__in=PUBLIC_MODERATION_STATUSES),
                distinct=True,
            )
        ).select_related(
            "category", "author", "author__member_profile"
        ).prefetch_related(
            Prefetch(
                "comments",
                queryset=Comment.objects.filter(
                    moderation_status__in=PUBLIC_MODERATION_STATUSES
                ),
            )
        )
        profile_comments = (
            Comment.objects.filter(author=profile)
            .filter(
                moderation_status__in=PUBLIC_MODERATION_STATUSES,
                thread__moderation_status__in=PUBLIC_MODERATION_STATUSES,
            )
            .select_related("thread", "thread__category")
            .order_by("-created_at")
        )
        context["profile_section"] = self.activity_page
        context["profile_thread_count"] = profile_threads.count()
        context["profile_comment_count"] = profile_comments.count()
        context["profile_threads"] = (
            profile_threads
            if self.activity_page == "threads"
            else Thread.objects.none()
        )
        context["profile_comments"] = (
            profile_comments
            if self.activity_page == "comments"
            else Comment.objects.none()
        )
        return context


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    form_class = MemberProfileForm
    template_name = "forum_events/profile_form.html"

    def get_object(self, queryset=None):
        if self.request.user.get_username() != self.kwargs["username"]:
            raise Http404
        profile, _ = MemberProfile.objects.get_or_create(user=self.request.user)
        return profile

    def get_success_url(self):
        return reverse(
            "forum:profile", kwargs={"username": self.request.user.username}
        )


class CategoryListView(ListView):
    model = Category
    context_object_name = "categories"
    template_name = "forum_events/category_list.html"

    def get_queryset(self):
        queryset = super().get_queryset().annotate(
            visible_thread_count=Count(
                "threads",
                filter=Q(
                    threads__moderation_status__in=PUBLIC_MODERATION_STATUSES
                ),
                distinct=True,
            )
        )
        if not can_moderate_forum(self.request.user):
            queryset = queryset.exclude(name__iexact="Events")
        return queryset


class ThreadListView(ListView):
    model = Thread
    context_object_name = "threads"
    template_name = "forum_events/thread_list.html"
    thread_kind = Thread.Kind.DISCUSSION
    page_title = "Forums"
    paginate_by = 20

    def get_queryset(self):
        queryset = (
            Thread.objects.filter(
                kind=self.thread_kind,
                moderation_status__in=PUBLIC_MODERATION_STATUSES,
            )
            .annotate(
                visible_comment_count=Count(
                    "comments",
                    filter=Q(
                        comments__moderation_status__in=PUBLIC_MODERATION_STATUSES
                    ),
                    distinct=True,
                )
            )
            .select_related("category", "author", "author__member_profile")
            .prefetch_related(
                Prefetch(
                    "comments",
                    queryset=Comment.objects.filter(
                        moderation_status__in=PUBLIC_MODERATION_STATUSES
                    ),
                )
            )
        )
        if self.thread_kind == Thread.Kind.DISCUSSION:
            queryset = queryset.exclude(category__name__iexact="Events").order_by(
                "-created_at", "pk"
            )
        else:
            queryset = queryset.filter(event_start__gte=timezone.now()).order_by(
                "event_start", "pk"
            )
        self.search_query = self.request.GET.get("q", "").strip()
        if self.search_query:
            queryset = queryset.filter(
                Q(title__icontains=self.search_query)
                | Q(content__icontains=self.search_query)
                | Q(category__name__icontains=self.search_query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title
        context["search_query"] = getattr(self, "search_query", "")
        category = getattr(self, "category", None)
        context["category"] = category
        context["is_event_list"] = self.thread_kind == Thread.Kind.EVENT
        events = _upcoming_events_queryset()
        if context["search_query"]:
            events = events.filter(
                Q(title__icontains=context["search_query"])
                | Q(content__icontains=context["search_query"])
                | Q(category__name__icontains=context["search_query"])
            )
        context["events"] = events
        context["categories"] = (
            []
            if category
            else Category.objects.exclude(name__iexact="Events")
            .annotate(
                thread_count=Count(
                    "threads",
                    filter=Q(
                        threads__kind=Thread.Kind.DISCUSSION,
                        threads__moderation_status__in=PUBLIC_MODERATION_STATUSES,
                    ),
                    distinct=True,
                ),
                comment_count=Count(
                    "threads__comments",
                    filter=Q(
                        threads__kind=Thread.Kind.DISCUSSION,
                        threads__moderation_status__in=PUBLIC_MODERATION_STATUSES,
                        threads__comments__moderation_status__in=PUBLIC_MODERATION_STATUSES,
                    ),
                    distinct=True,
                ),
            )
            .prefetch_related(
                Prefetch(
                    "threads",
                    queryset=Thread.objects.select_related(
                        "category", "author", "author__member_profile"
                    )
                    .filter(
                        kind=Thread.Kind.DISCUSSION,
                        moderation_status__in=PUBLIC_MODERATION_STATUSES,
                    )
                    .annotate(
                        visible_comment_count=Count(
                            "comments",
                            filter=Q(
                                comments__moderation_status__in=PUBLIC_MODERATION_STATUSES
                            ),
                            distinct=True,
                        )
                    )
                    .order_by("-created_at")[:5],
                    to_attr="preview_threads",
                )
            )
        )
        context["create_label"] = "Add discussion or event"
        context["can_moderate"] = can_moderate_forum(self.request.user)
        context["is_forum_banned"] = is_forum_banned(self.request.user)
        context["is_thread_creation_banned"] = (
            cannot_create_forum_threads(self.request.user)
            and not context["is_forum_banned"]
        )
        return context


class CategoryThreadListView(ThreadListView):
    def get_queryset(self):
        self.category = get_object_or_404(Category, pk=self.kwargs["pk"])
        if self.category.name.casefold() == "events":
            self.thread_kind = Thread.Kind.EVENT
            self.page_title = "Upcoming events"
        return super().get_queryset().filter(category=self.category)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not context["is_event_list"]:
            context["page_title"] = f"{self.category.name} threads"
        return context


class EventListView(ThreadListView):
    thread_kind = Thread.Kind.EVENT
    page_title = "Upcoming events"


class ThreadDetailView(DetailView):
    model = Thread
    context_object_name = "thread"
    template_name = "forum_events/thread_detail.html"

    def get_queryset(self):
        queryset = Thread.objects.select_related(
            "category", "author", "author__member_profile"
        ).annotate(
            like_count=Count("likes", distinct=True),
            liked_by_user=Exists(
                ForumLike.objects.filter(
                    thread_id=OuterRef("pk"),
                    user_id=self.request.user.pk,
                )
            ),
        )
        if not can_moderate_forum(self.request.user):
            queryset = queryset.filter(
                moderation_status__in=PUBLIC_MODERATION_STATUSES
            )
        return queryset.prefetch_related("comments__author", "comments__replies__author")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_moderate"] = can_moderate_forum(self.request.user)
        context["can_sanction_thread_author"] = (
            can_sanction_forum_member(self.request.user, self.object.author)
            if self.object.author
            else False
        )
        context["thread_content_moderation_edit"] = (
            self.object.moderation_actions.filter(
                kind=ModerationAction.Kind.EDIT
            )
            .select_related("moderator")
            .first()
        )
        if context["can_moderate"]:
            context["edit_form"] = ThreadForm(instance=self.object)
        comment_statuses = (
            tuple(ModerationStatus.values)
            if context["can_moderate"]
            else PUBLIC_MODERATION_STATUSES
        )
        comment_sanctions = ForumSanction.objects.select_related(
            "moderator",
            "revoked_by",
        ).order_by("-created_at")[:10]
        comment_sanctions_prefetch = Prefetch(
            "author__forum_sanctions",
            queryset=comment_sanctions,
            to_attr="forum_sanctions_for_moderation",
        )
        comments = (
            self.object.comments.filter(
                parent__isnull=True,
                moderation_status__in=comment_statuses,
            )
            .annotate(
                like_count=Count("likes", distinct=True),
                liked_by_user=Exists(
                    ForumLike.objects.filter(
                        comment_id=OuterRef("pk"),
                        user_id=self.request.user.pk,
                    )
                ),
            )
            .select_related("author", "author__member_profile")
            .prefetch_related(
                comment_sanctions_prefetch,
                Prefetch(
                    "replies",
                    queryset=Comment.objects.filter(
                        moderation_status__in=comment_statuses
                    )
                    .annotate(
                        like_count=Count("likes", distinct=True),
                        liked_by_user=Exists(
                            ForumLike.objects.filter(
                                comment_id=OuterRef("pk"),
                                user_id=self.request.user.pk,
                            )
                        ),
                    )
                    .select_related("author", "author__member_profile")
                    .prefetch_related(comment_sanctions_prefetch),
                ),
            )
        )
        context["comments"] = list(comments)
        for comment in context["comments"]:
            comment.can_sanction_author = can_sanction_forum_member(
                self.request.user,
                comment.author,
            ) if comment.author else False
            for reply in comment.replies.all():
                reply.can_sanction_author = can_sanction_forum_member(
                    self.request.user,
                    reply.author,
                ) if reply.author else False
        context["comment_count"] = self.object.comments.filter(
            moderation_status__in=comment_statuses
        ).count()
        context["is_forum_banned"] = is_forum_banned(self.request.user)
        context["report_reasons"] = ContentReport.Reason.choices
        context["sanctions"] = (
            ForumSanction.objects.filter(user=self.object.author).select_related(
                "moderator",
                "revoked_by",
            )
            if context["can_moderate"] and self.object.author
            else ForumSanction.objects.none()
        )
        return context


@method_decorator(staff_member_required, name="dispatch")
class CategoryCreateView(CreateView):
    model = Category
    form_class = CategoryForm
    template_name = "forum_events/object_form.html"
    success_url = reverse_lazy("forum:category-list")
    extra_context = {
        "page_title": "Add category",
        "cancel_url": reverse_lazy("forum:category-list"),
    }

    def form_valid(self, form):
        messages.success(self.request, "Category added.")
        return super().form_valid(form)


@method_decorator(staff_member_required, name="dispatch")
class CategoryUpdateView(UpdateView):
    model = Category
    form_class = CategoryForm
    template_name = "forum_events/object_form.html"
    success_url = reverse_lazy("forum:category-list")
    extra_context = {
        "page_title": "Edit category",
        "cancel_url": reverse_lazy("forum:category-list"),
    }

    def form_valid(self, form):
        messages.success(self.request, "Category updated.")
        return super().form_valid(form)


@method_decorator(staff_member_required, name="dispatch")
class CategoryDeleteView(DeleteView):
    model = Category
    template_name = "forum_events/confirm_delete.html"
    success_url = reverse_lazy("forum:category-list")
    extra_context = {"cancel_url": reverse_lazy("forum:category-list")}

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        try:
            return super().post(request, *args, **kwargs)
        except ProtectedError:
            messages.error(
                request,
                "This category still has threads. Move or delete them before deleting the category.",
            )
            return redirect(self.success_url)


class ThreadCreateView(LoginRequiredMixin, CreateView):
    model = Thread
    form_class = ThreadForm
    template_name = "forum_events/object_form.html"
    extra_context = {
        "page_title": "Add discussion or event",
        "cancel_url": reverse_lazy("forum:thread-list"),
    }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.request.user.is_staff:
            context["page_title"] = "Add discussion or event"
        return context

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and cannot_create_forum_threads(request.user):
            forum_ban_response = _check_forum_ban(request)
            if forum_ban_response:
                return forum_ban_response
            return _check_thread_creation_ban(request)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.author = self.request.user
        messages.success(
            self.request,
            f"{form.instance.get_kind_display()} added.",
        )
        response = super().form_valid(form)
        save_thread_media(self.object, form, self.request.user)
        _enforce_local_rules(self.object)
        detect_event_candidate(
            self.object,
            f"{self.object.title}\n{self.object.content}",
        )
        return response

    def get_success_url(self):
        return reverse("forum:thread-detail", kwargs={"pk": self.object.pk})


class ThreadUpdateView(ForumModeratorRequiredMixin, UpdateView):
    model = Thread
    form_class = ThreadForm
    template_name = "forum_events/object_form.html"
    extra_context = {
        "page_title": "Edit discussion or event",
        "cancel_url": reverse_lazy("forum:thread-list"),
    }

    def form_invalid(self, form):
        detail_view = ThreadDetailView()
        detail_view.setup(self.request, *self.args, **self.kwargs)
        detail_view.object = self.object
        context = detail_view.get_context_data(object=self.object)
        context["edit_form"] = form
        return render(self.request, "forum_events/thread_detail.html", context)

    def form_valid(self, form):
        response = super().form_valid(form)
        save_thread_media(self.object, form, self.request.user)
        _enforce_local_rules(self.object)
        detect_event_candidate(
            self.object,
            f"{self.object.title}\n{self.object.content}",
        )
        _record_action(
            self.request.user,
            ModerationAction.Kind.EDIT,
            thread=self.object,
            reason="Thread edited by a moderator.",
        )
        messages.success(self.request, "Discussion or event updated.")
        return response

    def get_success_url(self):
        return reverse("forum:thread-detail", kwargs={"pk": self.object.pk})


class ThreadDeleteView(ForumModeratorRequiredMixin, DeleteView):
    model = Thread
    template_name = "forum_events/confirm_delete.html"
    success_url = reverse_lazy("forum:thread-list")
    extra_context = {"cancel_url": reverse_lazy("forum:thread-list")}

    def form_valid(self, form):
        _record_action(
            self.request.user,
            ModerationAction.Kind.DELETE,
            thread=self.object,
            reason="Thread deleted from its detail page.",
            content_snapshot=f"{self.object.title}\n\n{self.object.content}",
        )
        messages.success(self.request, "Discussion or event deleted.")
        return super().form_valid(form)


@forum_moderator_required
@require_POST
def toggle_thread_lock(request, pk):
    thread = get_object_or_404(Thread, pk=pk)
    thread.is_locked = not thread.is_locked
    thread.save(update_fields=["is_locked", "updated_at"])
    status = "locked" if thread.is_locked else "unlocked"
    _record_action(
        request.user,
        ModerationAction.Kind.LOCK if thread.is_locked else ModerationAction.Kind.UNLOCK,
        thread=thread,
    )
    messages.success(request, f"Thread {status}.")
    return redirect("forum:thread-detail", pk=thread.pk)


@method_decorator(login_required, name="dispatch")
class ThreadCommentCreateView(CreateView):
    model = Comment
    form_class = CommentForm
    template_name = "forum_events/object_form.html"
    page_title = "Add comment"

    def dispatch(self, request, *args, **kwargs):
        self.thread = get_object_or_404(
            Thread.objects.filter(moderation_status__in=PUBLIC_MODERATION_STATUSES),
            pk=kwargs["thread_pk"],
        )
        self.parent = None
        if kwargs.get("parent_pk"):
            self.parent = get_object_or_404(
                Comment.objects.filter(
                    thread=self.thread,
                    parent__isnull=True,
                    moderation_status__in=PUBLIC_MODERATION_STATUSES,
                ),
                pk=kwargs["parent_pk"],
            )
            self.page_title = f"Reply to {self.parent.author or 'comment'}"
        if request.user.is_authenticated and is_forum_banned(request.user):
            return _check_forum_ban(request)
        if self.parent and self.parent.is_locked:
            messages.error(request, "Replies to this comment are locked.")
            return redirect(
                f"{reverse('forum:thread-detail', kwargs={'pk': self.thread.pk})}"
                f"#comment-{self.parent.pk}"
            )
        if self.thread.is_locked:
            messages.error(
                request, "This thread is locked and cannot receive new comments."
            )
            return redirect("forum:thread-detail", pk=self.thread.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title
        context["cancel_url"] = reverse(
            "forum:thread-detail", kwargs={"pk": self.thread.pk}
        )
        context["parent_comment"] = self.parent
        return context

    def form_valid(self, form):
        form.instance.thread = self.thread
        form.instance.author = self.request.user
        form.instance.parent = self.parent
        messages.success(self.request, "Comment added.")
        response = super().form_valid(form)
        _enforce_local_rules(self.object)
        detect_event_candidate(
            self.thread,
            self.object.content,
            source_comment=self.object,
        )
        return response

    def get_success_url(self):
        return (
            f"{reverse('forum:thread-detail', kwargs={'pk': self.thread.pk})}"
            "#comments"
        )


class CommentUpdateView(LoginRequiredMixin, UpdateView):
    model = Comment
    form_class = CommentForm
    template_name = "forum_events/object_form.html"
    extra_context = {"page_title": "Edit comment"}

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and is_forum_banned(request.user):
            return _check_forum_ban(request)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Comment.objects.select_related("thread", "author")
        if can_moderate_forum(self.request.user):
            return queryset
        return queryset.filter(
            author=self.request.user,
            moderation_status__in=PUBLIC_MODERATION_STATUSES,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_url"] = reverse(
            "forum:thread-detail", kwargs={"pk": self.object.thread_id}
        )
        return context

    def form_valid(self, form):
        was_moderator_edit = can_moderate_forum(self.request.user)
        response = super().form_valid(form)
        reasons = _enforce_local_rules(self.object)
        detect_event_candidate(
            self.object.thread,
            self.object.content,
            source_comment=self.object,
        )
        if was_moderator_edit:
            _record_action(
                self.request.user,
                ModerationAction.Kind.EDIT,
                comment=self.object,
                reason="Comment edited by a moderator.",
            )
        if reasons:
            messages.warning(
                self.request,
                "The edited comment was flagged for moderator review.",
            )
        messages.success(self.request, "Comment updated.")
        return response

    def get_success_url(self):
        return reverse("forum:thread-detail", kwargs={"pk": self.object.thread_id})


class CommentDeleteView(ForumModeratorRequiredMixin, DeleteView):
    model = Comment
    template_name = "forum_events/confirm_delete.html"

    def get_queryset(self):
        return Comment.objects.select_related("thread")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_url"] = reverse(
            "forum:thread-detail", kwargs={"pk": self.object.thread_id}
        )
        return context

    def form_valid(self, form):
        _record_action(
            self.request.user,
            ModerationAction.Kind.DELETE,
            comment=self.object,
            reason="Comment deleted from its detail page.",
            content_snapshot=self.object.content,
        )
        messages.success(self.request, "Comment deleted.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("forum:thread-detail", kwargs={"pk": self.object.thread_id})


def _moderation_queue_revision():
    timestamps = [
        ContentReport.objects.filter(status=ContentReport.Status.OPEN)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first(),
        Thread.objects.filter(
            moderation_status__in=(ModerationStatus.FLAGGED, ModerationStatus.HIDDEN)
        )
        .order_by("-updated_at")
        .values_list("updated_at", flat=True)
        .first(),
        Comment.objects.filter(
            moderation_status__in=(ModerationStatus.FLAGGED, ModerationStatus.HIDDEN)
        )
        .order_by("-updated_at")
        .values_list("updated_at", flat=True)
        .first(),
        DetectedEventCandidate.objects.filter(
            status=DetectedEventCandidate.Status.SUGGESTED
        )
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first(),
    ]
    latest = max((timestamp for timestamp in timestamps if timestamp), default=None)
    return latest.isoformat() if latest else ""


class ModerationQueueView(
    LoginRequiredMixin,
    ForumModeratorRequiredMixin,
    TemplateView,
):
    template_name = "forum_events/moderation_queue.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["report_reasons"] = ContentReport.Reason.choices
        reports = ContentReport.objects.filter(
            status=ContentReport.Status.OPEN
        ).select_related(
            "reporter",
            "thread",
            "thread__author",
            "comment",
            "comment__author",
            "comment__thread",
        )
        context["reports_pagination"] = _moderation_page_context(
            self.request,
            reports,
            "reports_page",
        )
        context["open_reports"] = context["reports_pagination"][
            "page_obj"
        ].object_list
        context["open_reports"] = list(context["open_reports"])
        context["open_reports_count"] = context["reports_pagination"][
            "page_obj"
        ].paginator.count
        for report in context["open_reports"]:
            target = report.thread if report.thread_id else report.comment
            report.can_sanction_author = (
                can_sanction_forum_member(self.request.user, target.author)
                if target.author
                else False
            )

        flagged_threads = Thread.objects.filter(
            moderation_status__in=(
                ModerationStatus.FLAGGED,
                ModerationStatus.HIDDEN,
            )
        ).select_related("author", "category").prefetch_related(
            Prefetch(
                "author__forum_sanctions",
                queryset=ForumSanction.objects.select_related(
                    "moderator",
                    "revoked_by",
                ).order_by("-created_at")[:10],
                to_attr="forum_sanctions_for_moderation",
            )
        )
        context["flagged_threads_pagination"] = _moderation_page_context(
            self.request,
            flagged_threads,
            "flagged_threads_page",
        )
        context["flagged_threads"] = list(
            context["flagged_threads_pagination"]["page_obj"].object_list
        )
        context["flagged_threads_count"] = context[
            "flagged_threads_pagination"
        ]["page_obj"].paginator.count
        for thread in context["flagged_threads"]:
            thread.can_sanction_author = can_sanction_forum_member(
                self.request.user,
                thread.author,
            ) if thread.author else False
        flagged_comments = Comment.objects.filter(
            moderation_status__in=(
                ModerationStatus.FLAGGED,
                ModerationStatus.HIDDEN,
            )
        ).select_related("author", "thread", "thread__author").prefetch_related(
            Prefetch(
                "author__forum_sanctions",
                queryset=ForumSanction.objects.select_related(
                    "moderator",
                    "revoked_by",
                ).order_by("-created_at")[:10],
                to_attr="forum_sanctions_for_moderation",
            )
        )
        context["flagged_comments_pagination"] = _moderation_page_context(
            self.request,
            flagged_comments,
            "flagged_comments_page",
        )
        context["flagged_comments"] = list(
            context["flagged_comments_pagination"]["page_obj"].object_list
        )
        context["flagged_comments_count"] = context[
            "flagged_comments_pagination"
        ]["page_obj"].paginator.count
        for comment in context["flagged_comments"]:
            comment.can_sanction_author = can_sanction_forum_member(
                self.request.user,
                comment.author,
            ) if comment.author else False
        context["rules"] = ModerationRule.objects.all()
        event_candidates = (
            DetectedEventCandidate.objects.filter(
                status=DetectedEventCandidate.Status.SUGGESTED
            )
            .select_related("source_thread", "source_comment")
            .order_by("-confidence", "created_at")
        )
        context["event_candidates_pagination"] = _moderation_page_context(
            self.request,
            event_candidates,
            "event_candidates_page",
        )
        context["event_candidates"] = context["event_candidates_pagination"][
            "page_obj"
        ].object_list
        sanctions = ForumSanction.objects.select_related(
            "user", "moderator", "revoked_by"
        )
        context["sanctions_pagination"] = _moderation_page_context(
            self.request,
            sanctions,
            "sanctions_page",
        )
        context["recent_sanctions"] = context["sanctions_pagination"][
            "page_obj"
        ].object_list
        actions = ModerationAction.objects.select_related(
            "moderator", "target_user", "thread", "comment"
        )
        context["actions_pagination"] = _moderation_page_context(
            self.request,
            actions,
            "actions_page",
            MODERATION_ACTIONS_PAGE_SIZE,
        )
        context["recent_actions"] = context["actions_pagination"][
            "page_obj"
        ].object_list
        context["queue_count"] = (
            context["open_reports_count"]
            + context["flagged_threads_count"]
            + context["flagged_comments_count"]
        )
        context["queue_revision"] = _moderation_queue_revision()
        return context


def _moderation_target(target_type, pk):
    if target_type == "thread":
        return get_object_or_404(Thread, pk=pk)
    if target_type == "comment":
        return get_object_or_404(Comment.objects.select_related("thread"), pk=pk)
    raise Http404("Unknown moderation target.")


def _target_redirect(target):
    thread_id = target.pk if isinstance(target, Thread) else target.thread_id
    return redirect("forum:thread-detail", pk=thread_id)


def _resolve_open_reports_for_target(moderator, target):
    target_fields = (
        {"thread": target}
        if isinstance(target, Thread)
        else {"comment": target}
    )
    reviewed_at = timezone.now()
    reports = ContentReport.objects.filter(
        status=ContentReport.Status.OPEN,
        **target_fields,
    )
    for report in reports:
        report.status = ContentReport.Status.REVIEWED
        report.reviewed_at = reviewed_at
        report.save(update_fields=["status", "reviewed_at"])
        _record_action(
            moderator,
            ModerationAction.Kind.REVIEW_REPORT,
            report=report,
            reason="Reviewed through content moderation.",
            **target_fields,
        )


@forum_moderator_required
def moderation_queue_updates(request):
    return JsonResponse(
        {
            "open_reports": ContentReport.objects.filter(
                status=ContentReport.Status.OPEN
            ).count(),
            "flagged_content": Thread.objects.filter(
                moderation_status__in=(
                    ModerationStatus.FLAGGED,
                    ModerationStatus.HIDDEN,
                )
            ).count()
            + Comment.objects.filter(
                moderation_status__in=(
                    ModerationStatus.FLAGGED,
                    ModerationStatus.HIDDEN,
                )
            ).count(),
            "revision": _moderation_queue_revision(),
        }
    )


@login_required
@require_POST
def report_content(request, target_type, pk):
    target = _moderation_target(target_type, pk)
    if target.author_id == request.user.pk:
        messages.error(request, "You cannot report your own content.")
        return _target_redirect(target)

    form = ContentReportForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid reason before submitting a report.")
        return _target_redirect(target)

    target_fields = (
        {"thread": target}
        if isinstance(target, Thread)
        else {"comment": target}
    )
    if ContentReport.objects.filter(
        reporter=request.user,
        **target_fields,
    ).exists():
        messages.info(request, "You have already reported this content.")
        return _target_redirect(target)
    try:
        with transaction.atomic():
            report = ContentReport(
                reporter=request.user,
                reason=form.cleaned_data["reason"],
                details=form.cleaned_data["details"],
                **target_fields,
            )
            report.full_clean()
            report.save()
            if target.moderation_status == ModerationStatus.APPROVED:
                target.moderation_status = ModerationStatus.FLAGGED
                target.moderation_reason = "Reported by a community member."
                target.save(
                    update_fields=[
                        "moderation_status",
                        "moderation_reason",
                        "updated_at",
                    ]
                )
    except IntegrityError:
        messages.info(request, "You have already reported this content.")
    else:
        messages.success(request, "Your report was sent to the moderators.")
    return _target_redirect(target)


@login_required
@require_POST
def toggle_content_like(request, target_type, pk):
    target = _moderation_target(target_type, pk)
    if isinstance(target, Thread):
        thread = target
        like_target = {"thread": target}
    else:
        thread = target.thread
        like_target = {"comment": target}

    if (
        target.moderation_status not in PUBLIC_MODERATION_STATUSES
        or thread.moderation_status not in PUBLIC_MODERATION_STATUSES
    ):
        raise Http404

    forum_ban_response = _check_forum_ban(request)
    if forum_ban_response:
        return forum_ban_response

    action = request.POST.get("action")
    if action == "like":
        ForumLike.objects.get_or_create(user=request.user, **like_target)
    elif action == "unlike":
        ForumLike.objects.filter(user=request.user, **like_target).delete()
    else:
        messages.error(request, "Choose a valid like action.")

    if isinstance(target, Comment):
        return redirect(
            f"{reverse('forum:thread-detail', args=[thread.pk])}#comment-{target.pk}"
        )
    return _target_redirect(thread)


@forum_moderator_required
@require_POST
def moderate_content(request, target_type, pk):
    target = _moderation_target(target_type, pk)
    form = ModerationContentActionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid moderation action and reason.")
        return _target_redirect(target)

    action = form.cleaned_data["action"]
    if action == "edit" and not isinstance(target, Thread):
        messages.error(request, "Only discussions can use the replace-content action.")
        return _target_redirect(target)
    followup_value = request.POST.get("open_member_action", "")
    followup_requested = (
        followup_value == "1"
        if isinstance(target, Thread)
        else (
            followup_value == "1"
            and request.POST.get("open_member_action_comment")
            == str(target.pk)
        )
    )
    followup_user = target.author if followup_requested else None
    open_member_action = (
        followup_user is not None
        and can_sanction_forum_member(request.user, followup_user)
    )
    reason_label = dict(ContentReport.Reason.choices).get(
        form.cleaned_data["reason"],
        "",
    )
    additional_information = form.cleaned_data["details"].strip()
    if action == "edit":
        reason = additional_information
    elif reason_label and additional_information:
        reason = f"{reason_label}: {additional_information}"
    else:
        reason = reason_label or additional_information
    if (
        action in {"lock", "unlock"}
        and isinstance(target, Comment)
        and target.parent_id is not None
    ):
        raise PermissionDenied("Only top-level comments can be locked.")
    target_fields = (
        {"thread": target}
        if isinstance(target, Thread)
        else {"comment": target}
    )
    snapshot = (
        f"{target.title}\n\n{target.content}"
        if isinstance(target, Thread)
        else target.content
    )

    if action == "approve":
        target.moderation_status = ModerationStatus.APPROVED
        target.moderation_reason = ""
        target.save(
            update_fields=[
                "moderation_status",
                "moderation_reason",
                "updated_at",
            ]
        )
    elif action == "hide":
        target.moderation_status = ModerationStatus.HIDDEN
        target.moderation_reason = reason
        target.save(
            update_fields=[
                "moderation_status",
                "moderation_reason",
                "updated_at",
            ]
        )
    elif action == "restore":
        target.moderation_status = ModerationStatus.APPROVED
        target.moderation_reason = ""
        target.save(
            update_fields=[
                "moderation_status",
                "moderation_reason",
                "updated_at",
            ]
        )
    elif action == "edit":
        target.content = additional_information
        target.save(update_fields=["content", "updated_at"])
    elif action in {"lock", "unlock"}:
        target.is_locked = action == "lock"
        target.save(update_fields=["is_locked", "updated_at"])
    elif action == "delete":
        _record_action(
            request.user,
            ModerationAction.Kind.DELETE,
            reason=reason,
            content_snapshot=snapshot,
            **target_fields,
        )
        target.delete()
        messages.success(request, "Content deleted and logged.")
        if open_member_action:
            profile_url = reverse(
                "forum:profile",
                kwargs={"username": followup_user.username},
            )
            return redirect(f"{profile_url}?open_member_action=1")
        return redirect("forum:moderation-queue")

    action_kind = {
        "approve": ModerationAction.Kind.APPROVE,
        "hide": ModerationAction.Kind.HIDE,
        "restore": ModerationAction.Kind.RESTORE,
        "edit": ModerationAction.Kind.EDIT,
        "lock": ModerationAction.Kind.LOCK,
        "unlock": ModerationAction.Kind.UNLOCK,
    }[action]
    _record_action(
        request.user,
        action_kind,
        reason=reason,
        content_snapshot=snapshot if action == "edit" else "",
        **target_fields,
    )
    _resolve_open_reports_for_target(request.user, target)
    messages.success(request, f"Moderation action “{action}” applied.")
    if open_member_action:
        thread_url = reverse(
            "forum:thread-detail",
            kwargs={
                "pk": target.pk if isinstance(target, Thread) else target.thread_id
            },
        )
        query = f"{thread_url}?open_member_action=1"
        if not isinstance(target, Thread):
            query += f"&open_member_action_comment={target.pk}#comment-{target.pk}"
        return redirect(query)
    return _target_redirect(target)


@forum_moderator_required
@require_POST
def review_report(request, pk):
    report = get_object_or_404(
        ContentReport.objects.select_related("thread", "comment", "reporter"),
        pk=pk,
    )
    decision = request.POST.get("decision")
    if decision not in {"reviewed", "dismissed"}:
        messages.error(request, "Choose a valid report decision.")
        return redirect("forum:moderation-queue")
    if report.status != ContentReport.Status.OPEN:
        messages.info(request, "This report has already been reviewed.")
        return redirect("forum:moderation-queue")

    report.status = (
        ContentReport.Status.REVIEWED
        if decision == "reviewed"
        else ContentReport.Status.DISMISSED
    )
    report.reviewed_at = timezone.now()
    report.save(update_fields=["status", "reviewed_at"])
    target_fields = (
        {"thread": report.thread}
        if report.thread_id
        else {"comment": report.comment}
    )
    _record_action(
        request.user,
        ModerationAction.Kind.REVIEW_REPORT
        if decision == "reviewed"
        else ModerationAction.Kind.DISMISS_REPORT,
        report=report,
        reason=request.POST.get("reason", "").strip(),
        **target_fields,
    )
    messages.success(request, "Report review saved.")
    return redirect("forum:moderation-queue")


@forum_moderator_required
@require_POST
def add_moderation_note(request, target_type, pk):
    target = _moderation_target(target_type, pk)
    form = ModerationNoteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "A moderation note cannot be empty.")
        return _target_redirect(target)
    note_fields = (
        {"thread": target}
        if isinstance(target, Thread)
        else {"comment": target}
    )
    note = ModerationNote.objects.create(
        moderator=request.user,
        content=form.cleaned_data["content"],
        **note_fields,
    )
    _record_action(
        request.user,
        ModerationAction.Kind.ADD_NOTE,
        thread=target if isinstance(target, Thread) else target.thread,
        comment=target if isinstance(target, Comment) else None,
        reason=f"Private moderator note #{note.pk} added.",
    )
    messages.success(request, "Private moderator note saved.")
    return _target_redirect(target)


@forum_moderator_required
@require_POST
def create_forum_sanction(request, user_id):
    target_user = get_object_or_404(get_user_model(), pk=user_id)
    if target_user.pk == request.user.pk:
        messages.error(request, "You cannot sanction your own account.")
        return redirect("forum:moderation-queue")
    if (
        not request.user.is_superuser
        and (
            target_user.is_staff
            or target_user.is_superuser
            or target_user.role == get_user_model().Role.MODERATEUR
        )
    ):
        raise PermissionDenied("Only a superuser can sanction a staff account.")

    next_url = request.POST.get("next", "")
    safe_next = url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )
    form = ForumSanctionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Provide a valid sanction and reason.")
        return redirect(next_url if safe_next else "forum:moderation-queue")

    expires_at = None
    if form.cleaned_data["duration_days"]:
        expires_at = timezone.now() + timedelta(
            days=form.cleaned_data["duration_days"]
        )
    sanction = ForumSanction.objects.create(
        user=target_user,
        moderator=request.user,
        kind=form.cleaned_data["kind"],
        scope=form.cleaned_data["scope"] or ForumSanction.Scope.FORUM,
        reason=form.cleaned_data["reason"].strip(),
        expires_at=expires_at,
    )
    action_reason = sanction.reason
    if sanction.kind == ForumSanction.Kind.BAN:
        action_reason = f"{sanction.get_scope_display()}: {sanction.reason}"
    _record_action(
        request.user,
        ModerationAction.Kind.BAN
        if sanction.kind == ForumSanction.Kind.BAN
        else ModerationAction.Kind.WARN,
        target_user=target_user,
        sanction=sanction,
        reason=action_reason,
    )
    action_label = sanction.get_kind_display()
    if sanction.kind == ForumSanction.Kind.BAN:
        action_label = f"{action_label} ({sanction.get_scope_display()})"
    messages.success(request, f"{action_label} recorded.")
    if safe_next:
        return redirect(next_url)
    return redirect("forum:moderation-queue")


@forum_moderator_required
@require_POST
def revoke_forum_sanction(request, pk):
    sanction = get_object_or_404(ForumSanction, pk=pk)
    if sanction.revoked_at is not None:
        messages.info(request, "This sanction has already been revoked.")
        return redirect("forum:moderation-queue")
    sanction.revoked_at = timezone.now()
    sanction.revoked_by = request.user
    sanction.save(update_fields=["revoked_at", "revoked_by"])
    _record_action(
        request.user,
        ModerationAction.Kind.REVOKE_SANCTION,
        target_user=sanction.user,
        sanction=sanction,
        reason="Sanction revoked by a moderator.",
    )
    messages.success(request, "Sanction revoked.")
    return redirect("forum:moderation-queue")


@forum_moderator_required
@require_POST
def create_moderation_rule(request):
    form = ModerationRuleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a unique moderation phrase.")
        return redirect("forum:moderation-queue")
    rule = form.save()
    messages.success(request, f"Filter phrase “{rule.phrase}” added.")
    return redirect("forum:moderation-queue")


@forum_moderator_required
@require_POST
def toggle_moderation_rule(request, pk):
    rule = get_object_or_404(ModerationRule, pk=pk)
    rule.is_active = not rule.is_active
    rule.save(update_fields=["is_active"])
    messages.success(
        request,
        f"Filter phrase “{rule.phrase}” "
        f"{'enabled' if rule.is_active else 'disabled'}.",
    )
    return redirect("forum:moderation-queue")


@forum_moderator_required
@require_POST
def promote_event_candidate(request, pk):
    candidate = get_object_or_404(
        DetectedEventCandidate.objects.select_related(
            "source_thread", "source_thread__category", "source_comment"
        ),
        pk=pk,
        status=DetectedEventCandidate.Status.SUGGESTED,
    )
    form = EventPromotionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid event title and date range.")
        return redirect("forum:moderation-queue")
    source = candidate.source_thread
    if source.moderation_status != ModerationStatus.APPROVED:
        messages.error(request, "Approve the source discussion before promoting it.")
        return redirect("forum:moderation-queue")
    if (
        candidate.source_comment
        and candidate.source_comment.moderation_status != ModerationStatus.APPROVED
    ):
        messages.error(request, "Approve the source comment before promoting it.")
        return redirect("forum:moderation-queue")
    if not source.category.allow_events:
        messages.error(
            request,
            "This category does not allow events. Change the category before promoting.",
        )
        return redirect("forum:moderation-queue")

    with transaction.atomic():
        event = Thread(
            category=source.category,
            author=request.user,
            title=form.cleaned_data["title"],
            content=source.content,
            kind=Thread.Kind.EVENT,
            event_start=form.cleaned_data["event_start"],
            event_end=form.cleaned_data["event_end"],
            location=form.cleaned_data["location"],
        )
        event.full_clean()
        event.save()
        _enforce_local_rules(event)
        candidate.status = DetectedEventCandidate.Status.PROMOTED
        candidate.promoted_thread = event
        candidate.save(update_fields=["status", "promoted_thread"])
        _record_action(
            request.user,
            ModerationAction.Kind.PROMOTE_EVENT,
            thread=event,
            reason=f"Promoted discussion #{source.pk} to an event.",
        )
    messages.success(request, "Event created from the detected suggestion.")
    return redirect("forum:thread-detail", pk=event.pk)


@forum_moderator_required
@require_POST
def dismiss_event_candidate(request, pk):
    candidate = get_object_or_404(
        DetectedEventCandidate,
        pk=pk,
        status=DetectedEventCandidate.Status.SUGGESTED,
    )
    candidate.status = DetectedEventCandidate.Status.DISMISSED
    candidate.save(update_fields=["status"])
    _record_action(
        request.user,
        ModerationAction.Kind.DISMISS_EVENT,
        thread=candidate.source_thread,
        reason="Event suggestion dismissed.",
    )
    messages.success(request, "Event suggestion dismissed.")
    return redirect("forum:moderation-queue")
