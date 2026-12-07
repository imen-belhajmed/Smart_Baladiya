from django.contrib import admin

from accounts.admin import smart_admin_site

from .models import (
    Category,
    Comment,
    ContentReport,
    DetectedEventCandidate,
    ForumSanction,
    MemberProfile,
    ModerationAction,
    ModerationNote,
    ModerationRule,
    Thread,
    ThreadMedia,
)


class CommentInline(admin.TabularInline):
    model = Comment
    extra = 0
    readonly_fields = ("created_at", "updated_at")


class ThreadMediaInline(admin.TabularInline):
    model = ThreadMedia
    extra = 0
    readonly_fields = ("created_at",)


@admin.register(Category, site=smart_admin_site)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "allow_discussions", "allow_events", "updated_at")
    list_filter = ("allow_discussions", "allow_events")
    search_fields = ("name", "description")
    readonly_fields = ("created_at", "updated_at")


@admin.register(Thread, site=smart_admin_site)
class ThreadAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "kind",
        "category",
        "author",
        "is_locked",
        "moderation_status",
        "created_at",
    )
    list_filter = ("kind", "category", "is_locked", "moderation_status", "created_at")
    search_fields = ("title", "content", "category__name")
    readonly_fields = ("created_at", "updated_at")
    inlines = (CommentInline, ThreadMediaInline)


@admin.register(Comment, site=smart_admin_site)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("thread", "author", "parent", "moderation_status", "created_at")
    list_filter = ("moderation_status", "created_at")
    search_fields = ("content", "thread__title")
    readonly_fields = ("created_at", "updated_at")


@admin.register(MemberProfile, site=smart_admin_site)
class MemberProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "image")
    search_fields = ("user__username",)


@admin.register(ThreadMedia, site=smart_admin_site)
class ThreadMediaAdmin(admin.ModelAdmin):
    list_display = ("thread", "kind", "caption", "uploaded_by", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("thread__title", "caption", "uploaded_by__username")
    readonly_fields = ("created_at",)


@admin.register(ContentReport, site=smart_admin_site)
class ContentReportAdmin(admin.ModelAdmin):
    list_display = ("reason", "reporter", "thread", "comment", "status", "created_at")
    list_filter = ("status", "reason", "created_at")
    search_fields = ("details", "thread__title", "comment__content", "reporter__username")
    readonly_fields = ("created_at", "reviewed_at")


@admin.register(ForumSanction, site=smart_admin_site)
class ForumSanctionAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "scope", "moderator", "created_at", "expires_at", "revoked_at")
    list_filter = ("kind", "scope", "created_at", "revoked_at")
    search_fields = ("user__username", "reason", "moderator__username")
    readonly_fields = ("created_at",)


@admin.register(ModerationAction, site=smart_admin_site)
class ModerationActionAdmin(admin.ModelAdmin):
    list_display = ("kind", "moderator", "target_user", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("reason", "content_snapshot", "moderator__username", "target_user__username")
    readonly_fields = (
        "moderator",
        "target_user",
        "thread",
        "comment",
        "report",
        "sanction",
        "kind",
        "reason",
        "content_snapshot",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ModerationNote, site=smart_admin_site)
class ModerationNoteAdmin(admin.ModelAdmin):
    list_display = ("moderator", "thread", "comment", "created_at")
    search_fields = ("content", "moderator__username")
    readonly_fields = ("moderator", "thread", "comment", "content", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ModerationRule, site=smart_admin_site)
class ModerationRuleAdmin(admin.ModelAdmin):
    list_display = ("phrase", "reason", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("phrase", "reason")
    readonly_fields = ("created_at",)


@admin.register(DetectedEventCandidate, site=smart_admin_site)
class DetectedEventCandidateAdmin(admin.ModelAdmin):
    list_display = (
        "suggested_title",
        "source_thread",
        "date_text",
        "confidence",
        "status",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("suggested_title", "date_text", "location_hint")
    readonly_fields = ("created_at",)
