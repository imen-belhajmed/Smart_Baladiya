from django.urls import path

from . import views

app_name = "forum"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("moderation/", views.ModerationQueueView.as_view(), name="moderation-queue"),
    path(
        "moderation/updates/",
        views.moderation_queue_updates,
        name="moderation-queue-updates",
    ),
    path(
        "moderation/content/<str:target_type>/<int:pk>/",
        views.moderate_content,
        name="moderate-content",
    ),
    path(
        "moderation/reports/<int:pk>/review/",
        views.review_report,
        name="moderation-report-review",
    ),
    path(
        "moderation/notes/<str:target_type>/<int:pk>/",
        views.add_moderation_note,
        name="moderation-note-create",
    ),
    path(
        "moderation/members/<int:user_id>/sanctions/",
        views.create_forum_sanction,
        name="moderation-sanction-create",
    ),
    path(
        "moderation/sanctions/<int:pk>/revoke/",
        views.revoke_forum_sanction,
        name="moderation-sanction-revoke",
    ),
    path(
        "moderation/rules/create/",
        views.create_moderation_rule,
        name="moderation-rule-create",
    ),
    path(
        "moderation/rules/<int:pk>/toggle/",
        views.toggle_moderation_rule,
        name="moderation-rule-toggle",
    ),
    path(
        "moderation/events/<int:pk>/promote/",
        views.promote_event_candidate,
        name="moderation-event-promote",
    ),
    path(
        "moderation/events/<int:pk>/dismiss/",
        views.dismiss_event_candidate,
        name="moderation-event-dismiss",
    ),
    path("categories/", views.CategoryListView.as_view(), name="category-list"),
    path(
        "categories/create/",
        views.CategoryCreateView.as_view(),
        name="category-create",
    ),
    path(
        "categories/<int:pk>/edit/",
        views.CategoryUpdateView.as_view(),
        name="category-update",
    ),
    path(
        "categories/<int:pk>/delete/",
        views.CategoryDeleteView.as_view(),
        name="category-delete",
    ),
    path(
        "categories/<int:pk>/threads/",
        views.CategoryThreadListView.as_view(),
        name="category-threads",
    ),
    path("discussions/", views.ThreadListView.as_view(), name="thread-list"),
    path("events/", views.EventListView.as_view(), name="event-list"),
    path(
        "content/<str:target_type>/<int:pk>/report/",
        views.report_content,
        name="content-report",
    ),
    path(
        "content/<str:target_type>/<int:pk>/like/",
        views.toggle_content_like,
        name="content-like-toggle",
    ),
    path(
        "members/<str:username>/edit/",
        views.ProfileUpdateView.as_view(),
        name="profile-edit",
    ),
    path(
        "members/<str:username>/threads/",
        views.ProfileView.as_view(activity_page="threads"),
        name="profile-threads",
    ),
    path(
        "members/<str:username>/comments/",
        views.ProfileView.as_view(activity_page="comments"),
        name="profile-comments",
    ),
    path("members/<str:username>/", views.ProfileView.as_view(), name="profile"),
    path("threads/create/", views.ThreadCreateView.as_view(), name="thread-create"),
    path("threads/<int:pk>/", views.ThreadDetailView.as_view(), name="thread-detail"),
    path(
        "threads/<int:pk>/edit/",
        views.ThreadUpdateView.as_view(),
        name="thread-update",
    ),
    path(
        "threads/<int:pk>/delete/",
        views.ThreadDeleteView.as_view(),
        name="thread-delete",
    ),
    path(
        "threads/<int:pk>/toggle-lock/",
        views.toggle_thread_lock,
        name="thread-lock-toggle",
    ),
    path(
        "threads/<int:thread_pk>/comments/create/",
        views.ThreadCommentCreateView.as_view(),
        name="comment-create",
    ),
    path(
        "threads/<int:thread_pk>/comments/<int:parent_pk>/reply/",
        views.ThreadCommentCreateView.as_view(),
        name="comment-reply",
    ),
    path(
        "comments/<int:pk>/edit/",
        views.CommentUpdateView.as_view(),
        name="comment-update",
    ),
    path(
        "comments/<int:pk>/delete/",
        views.CommentDeleteView.as_view(),
        name="comment-delete",
    ),
]
