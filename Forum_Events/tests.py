from io import BytesIO
import json
import tempfile
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from django.utils import timezone
from groq import GroqError
from PIL import Image

from .models import (
    Category,
    Comment,
    ContentReport,
    DetectedEventCandidate,
    ForumLike,
    ForumSanction,
    MemberProfile,
    ModerationAction,
    ModerationRule,
    ModerationStatus,
    Thread,
)
from .ai_moderation import _validate_assessment, moderate_forum_content
from .moderation import (
    detect_event_candidate,
    looks_like_gibberish,
    trending_categories,
)


class ForumCrudTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.staff = user_model.objects.create_user(
            username="moderator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(self.staff)

    def create_category(self, name="Community"):
        return Category.objects.create(name=name)

    def test_staff_can_create_update_and_delete_category(self):
        response = self.client.post(
            reverse("forum:category-create"),
            {
                "name": "Announcements",
                "description": "News from the municipality.",
                "allow_discussions": "on",
                "allow_events": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get(name="Announcements")

        response = self.client.post(
            reverse("forum:category-update", args=[category.pk]),
            {
                "name": "Community News",
                "description": "Updated description.",
                "allow_discussions": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        category.refresh_from_db()
        self.assertEqual(category.name, "Community News")
        self.assertFalse(category.allow_events)

        response = self.client.post(
            reverse("forum:category-delete", args=[category.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())

    def test_staff_can_manage_discussion_and_comments(self):
        category = self.create_category()
        response = self.client.post(
            reverse("forum:thread-create"),
            {
                "title": "Neighborhood meeting",
                "category": category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "What should we discuss?",
                "event_start": "",
                "event_end": "",
                "location": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        thread = Thread.objects.get(title="Neighborhood meeting")
        self.assertEqual(thread.author, self.staff)

        response = self.client.post(
            reverse("forum:comment-create", args=[thread.pk]),
            {"content": "I will attend."},
        )
        self.assertEqual(response.status_code, 302)
        comment = Comment.objects.get(thread=thread)
        self.assertEqual(comment.author, self.staff)
        thread_detail = self.client.get(
            reverse("forum:thread-detail", args=[thread.pk])
        )
        self.assertContains(
            thread_detail,
            'data-open-forum-dialog="thread-comment-create-dialog"',
        )

        response = self.client.post(
            reverse("forum:comment-update", args=[comment.pk]),
            {"content": "I will be there."},
        )
        self.assertEqual(response.status_code, 302)
        comment.refresh_from_db()
        self.assertEqual(comment.content, "I will be there.")

        response = self.client.post(
            reverse("forum:comment-delete", args=[comment.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Comment.objects.filter(pk=comment.pk).exists())

        response = self.client.post(
            reverse("forum:thread-update", args=[thread.pk]),
            {
                "title": "Updated meeting",
                "category": category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "Updated agenda.",
                "event_start": "",
                "event_end": "",
                "location": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        thread.refresh_from_db()
        self.assertEqual(thread.title, "Updated meeting")
        self.assertEqual(
            self.client.get(
                reverse("forum:thread-detail", args=[thread.pk])
            ).status_code,
            200,
        )

        response = self.client.post(
            reverse("forum:thread-delete", args=[thread.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Thread.objects.filter(pk=thread.pk).exists())

    def test_events_require_a_start_time_and_appear_under_upcoming_events(self):
        category = self.create_category()
        url = reverse("forum:thread-create")
        starts = timezone.localtime(
            timezone.now() + timedelta(days=2)
        ).strftime("%Y-%m-%dT%H:%M")
        ends = timezone.localtime(
            timezone.now() + timedelta(days=2, hours=2)
        ).strftime("%Y-%m-%dT%H:%M")
        invalid_response = self.client.post(
            url,
            {
                "title": "Clean-up day",
                "category": category.pk,
                "kind": Thread.Kind.EVENT,
                "content": "Join the clean-up.",
                "event_start": "",
                "event_end": "",
                "location": "Central park",
            },
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertFalse(Thread.objects.exists())

        invalid_end_response = self.client.post(
            url,
            {
                "title": "Community clean-up",
                "category": category.pk,
                "kind": Thread.Kind.EVENT,
                "content": "Join the clean-up.",
                "event_start": starts,
                "event_end": "",
                "location": "Central park",
            },
        )
        self.assertEqual(invalid_end_response.status_code, 200)
        self.assertFalse(Thread.objects.exists())

        response = self.client.post(
            url,
            {
                "title": "Clean-up day",
                "category": category.pk,
                "kind": Thread.Kind.EVENT,
                "content": "Join the clean-up.",
                "event_start": starts,
                "event_end": ends,
                "location": "Central park",
            },
        )
        self.assertEqual(response.status_code, 302)
        event = Thread.objects.get(title="Clean-up day")
        self.assertEqual(event.kind, Thread.Kind.EVENT)
        self.assertEqual(event.location, "Central park")
        self.assertEqual(
            self.client.get(reverse("forum:event-list")).status_code,
            200,
        )
        response = self.client.get(reverse("forum:thread-list"))
        self.assertContains(response, "Clean-up day")
        self.assertContains(response, "Central park")
        self.assertEqual(list(response.context["threads"]), [])
        self.assertContains(response, "Upcoming events")

    def test_thread_feed_shows_five_threads_per_category_and_category_page_shows_all(self):
        community = self.create_category()
        announcements = self.create_category("Announcements")
        community_threads = [
            Thread.objects.create(
                category=community,
                title=f"Community topic {index}",
                content="A discussion.",
            )
            for index in range(6)
        ]
        Thread.objects.create(
            category=announcements,
            title="Important update",
            content="An announcement.",
        )

        response = self.client.get(reverse("forum:thread-list"))

        community_preview = next(
            category
            for category in response.context["categories"]
            if category.pk == community.pk
        )
        self.assertEqual(len(community_preview.preview_threads), 5)
        self.assertContains(response, "Explore forums")
        self.assertContains(response, "Show latest 5 threads")

        response = self.client.get(
            reverse("forum:category-threads", args=[community.pk])
        )
        self.assertContains(response, community_threads[5].title)
        self.assertNotContains(response, "Important update")

    def test_discussion_search_matches_title_content_and_category(self):
        parks = self.create_category("Parks")
        community = self.create_category("Community")
        title_match = Thread.objects.create(
            category=community,
            title="Neighborhood meeting",
            content="Bring your questions.",
        )
        content_match = Thread.objects.create(
            category=community,
            title="Weekend plans",
            content="Let's meet at the garden.",
        )
        category_match = Thread.objects.create(
            category=parks,
            title="Trail cleanup",
            content="Help keep our paths clear.",
        )

        response = self.client.get(
            reverse("forum:thread-list"), {"q": "meeting"}
        )
        self.assertEqual(
            list(response.context["threads"]), [title_match]
        )
        self.assertContains(response, "Search results for")
        self.assertNotContains(response, "Weekend plans")

        response = self.client.get(
            reverse("forum:thread-list"), {"q": "garden"}
        )
        self.assertEqual(
            list(response.context["threads"]), [content_match]
        )

        response = self.client.get(
            reverse("forum:thread-list"), {"q": "Parks"}
        )
        self.assertEqual(
            list(response.context["threads"]), [category_match]
        )

    def test_upcoming_events_are_separate_from_discussions_and_categories(self):
        events_category = self.create_category("Events")
        other_category = self.create_category("Community")
        featured_event = Thread.objects.create(
            category=events_category,
            title="Featured event",
            content="Join us.",
            kind=Thread.Kind.EVENT,
            event_start=timezone.now() + timedelta(days=2),
        )
        other_event = Thread.objects.create(
            category=other_category,
            title="Other event",
            content="Join us too.",
            kind=Thread.Kind.EVENT,
            event_start=timezone.now() + timedelta(days=3),
        )

        response = self.client.get(reverse("forum:thread-list"))
        self.assertContains(response, "Featured event")
        self.assertContains(response, "Other event")
        self.assertContains(response, 'data-event-previous aria-label="Previous event"')
        self.assertContains(response, 'data-event-next aria-label="Next event"')
        self.assertContains(response, "Event image placeholder")
        page = response.content.decode()
        self.assertLess(
            page.index("Upcoming events"), page.index("Latest discussions")
        )
        self.assertEqual(list(response.context["threads"]), [])
        self.assertEqual(
            list(response.context["events"]), [featured_event, other_event]
        )
        self.assertNotIn(
            events_category.pk,
            [category.pk for category in response.context["categories"]],
        )
        engaged_member = get_user_model().objects.create_user(
            username="engaged-member",
            password="test-password",
        )
        comment = Comment.objects.create(
            thread=other_event,
            author=engaged_member,
            content="I can help organize this event.",
        )
        ForumLike.objects.create(user=self.staff, thread=other_event)
        ForumLike.objects.create(user=engaged_member, comment=comment)

        updated_response = self.client.get(reverse("forum:thread-list"))

        self.assertEqual(
            list(updated_response.context["events"]),
            [other_event, featured_event],
        )
        self.assertContains(updated_response, "1 comment")
        self.assertContains(updated_response, "2 likes")

        dashboard_response = self.client.get(reverse("forum:dashboard"))
        self.assertContains(dashboard_response, "Featured event")
        self.assertContains(dashboard_response, "Upcoming events")

    def test_authenticated_users_can_comment_and_superusers_are_labeled_admin(self):
        category = self.create_category()
        thread = Thread.objects.create(
            category=category,
            title="Community topic",
            content="A discussion.",
        )
        regular_user = get_user_model().objects.create_user(
            username="neighbor",
            password="test-password",
        )
        self.client.force_login(regular_user)

        response = self.client.post(
            reverse("forum:comment-create", args=[thread.pk]),
            {"content": "A neighbor comment."},
        )

        self.assertRedirects(
            response, f'{reverse("forum:thread-detail", args=[thread.pk])}#comments'
        )
        self.assertEqual(Comment.objects.get(thread=thread).author, regular_user)

        admin = get_user_model().objects.create_superuser(
            username="siteadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin)
        self.client.post(
            reverse("forum:comment-create", args=[thread.pk]),
            {"content": "An administrator comment."},
        )

        response = self.client.get(reverse("forum:thread-detail", args=[thread.pk]))
        self.assertContains(response, "An administrator comment.")
        self.assertContains(response, "Admin")
        self.assertEqual(
            Comment.objects.get(content="An administrator comment.").author,
            admin,
        )

    def test_superuser_can_lock_threads_and_locked_threads_reject_comments(self):
        category = self.create_category()
        thread = Thread.objects.create(
            category=category,
            title="Locked topic",
            content="A discussion.",
        )
        admin = get_user_model().objects.create_superuser(
            username="siteadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin)
        lock_url = reverse("forum:thread-lock-toggle", args=[thread.pk])

        response = self.client.post(lock_url)

        self.assertRedirects(
            response, reverse("forum:thread-detail", args=[thread.pk])
        )
        thread.refresh_from_db()
        self.assertTrue(thread.is_locked)
        self.assertEqual(
            self.client.post(
                reverse("forum:comment-create", args=[thread.pk]),
                {"content": "This should be rejected."},
            ).status_code,
            302,
        )
        self.assertFalse(Comment.objects.filter(thread=thread).exists())
        response = self.client.get(reverse("forum:thread-detail", args=[thread.pk]))
        self.assertContains(response, "This thread is locked")
        self.assertNotContains(response, "Add comment")

        self.client.post(lock_url)
        thread.refresh_from_db()
        self.assertFalse(thread.is_locked)

    def test_category_with_threads_cannot_be_deleted(self):
        category = self.create_category()
        Thread.objects.create(
            category=category,
            title="Existing thread",
            content="Keep this content.",
        )

        response = self.client.post(
            reverse("forum:category-delete", args=[category.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Category.objects.filter(pk=category.pk).exists())

    def test_dashboard_and_category_pages_render(self):
        self.create_category()
        self.assertEqual(
            self.client.get(reverse("forum:dashboard")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("forum:category-list")).status_code,
            200,
        )

    def test_crud_pages_require_staff(self):
        self.client.logout()
        response = self.client.get(reverse("forum:category-create"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)


class ForumModerationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.member = user_model.objects.create_user(
            username="community-member",
            password="test-password",
        )
        self.other_member = user_model.objects.create_user(
            username="other-member",
            password="test-password",
        )
        self.moderator = user_model.objects.create_user(
            username="forum-moderator",
            password="test-password",
            role=user_model.Role.MODERATEUR,
        )
        self.category = Category.objects.create(name="Community")
        self.thread = Thread.objects.create(
            category=self.category,
            author=self.member,
            title="Neighborhood discussion",
            content="Let's have a meeting on 2026-12-10 at the community hall.",
        )

    def test_moderation_popup_is_available_on_thread_and_comment(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A comment to moderate.",
        )
        self.client.force_login(self.moderator)

        response = self.client.get(
            reverse("forum:thread-detail", args=[self.thread.pk])
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertContains(response, f'thread-moderation-{self.thread.pk}')
        self.assertContains(response, f'comment-moderation-{comment.pk}')
        self.assertContains(response, f'thread-edit-confirm-{self.thread.pk}')
        self.assertContains(response, f'thread-delete-confirm-{self.thread.pk}')
        self.assertContains(response, f'thread-lock-confirm-{self.thread.pk}')
        self.assertContains(response, f'comment-edit-confirm-{comment.pk}')
        self.assertContains(response, f'comment-delete-confirm-{comment.pk}')
        self.assertContains(response, f'comment-lock-confirm-{comment.pk}')
        self.assertContains(response, "Issue warning")
        self.assertContains(response, "Issue ban")
        self.assertContains(response, "Content action")
        self.assertContains(response, "Additional information")
        self.assertContains(response, 'aria-label="Comment formatting"')
        self.assertContains(response, 'data-format="bold"')
        self.assertContains(response, "js/forum_editor.js")
        self.assertContains(response, "View member profile")
        self.assertContains(response, "View member discussions")
        self.assertNotContains(response, "View member comments")
        self.assertContains(
            response, 'class="thread-detail-avatar avatar-placeholder"'
        )
        self.assertContains(
            response, 'class="forum-comment-avatar avatar-placeholder"'
        )
        self.assertContains(
            response,
            'data-open-forum-dialog="thread-comment-create-dialog"',
        )
        self.assertContains(
            response,
            f'data-open-forum-dialog="comment-reply-dialog-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'id="comment-reply-dialog-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'action="{reverse("forum:comment-reply", args=[self.thread.pk, comment.pk])}"',
        )
        self.assertNotContains(response, 'class="moderation-note-form"')
        self.assertContains(
            response,
            f'data-open-forum-dialog="thread-member-action-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'data-open-forum-dialog="comment-member-action-{comment.pk}"',
        )
        self.client.force_login(self.other_member)
        member_response = self.client.get(
            reverse("forum:thread-detail", args=[self.thread.pk])
        )
        self.assertContains(
            member_response,
            f'data-open-forum-dialog="comment-reply-dialog-{comment.pk}"',
        )
        comment_menu_start = html.rfind(
            'class="forum-post-menu-panel"',
            0,
            html.index(
                f'data-open-forum-dialog="comment-member-action-{comment.pk}"'
            ),
        )
        comment_menu_end = html.index("</div>", comment_menu_start)
        comment_member_action_button = html.index(
            f'data-open-forum-dialog="comment-member-action-{comment.pk}"'
        )
        self.assertNotIn(
            f'data-open-forum-dialog="comment-member-action-{comment.pk}"',
            html[comment_menu_start:comment_menu_end],
        )
        comment_row_start = html.rfind(
            '<div class="forum-post-menu-row">', 0, comment_member_action_button
        )
        comment_report_button = html.index(
            'aria-label="Report comment"', comment_row_start
        )
        self.assertLess(comment_report_button, comment_member_action_button)
        comment_action_start = html.index(
            f'id="comment-moderation-action-{comment.pk}"'
        )
        comment_action_end = html.index("</select>", comment_action_start)
        comment_actions = html[comment_action_start:comment_action_end]
        self.assertIn('value="hide"', comment_actions)
        self.assertIn('value="delete"', comment_actions)
        self.assertIn('value="lock"', comment_actions)
        self.assertNotIn('value="unlock"', comment_actions)
        self.assertNotIn('value="approve"', comment_actions)
        self.assertNotIn('value="restore"', comment_actions)
        self.assertContains(response, "Cannot start discussions; comments allowed")
        self.assertContains(response, "Cannot post discussions or comments")
        self.assertContains(response, "Lock account and block sign-in")
        thread_menu_start = html.rfind(
            'class="forum-post-menu-panel"',
            0,
            html.index(
                f'data-open-forum-dialog="thread-member-action-{self.thread.pk}"'
            ),
        )
        thread_menu_end = html.index("</div>", thread_menu_start)
        thread_member_action_button = html.index(
            f'data-open-forum-dialog="thread-member-action-{self.thread.pk}"'
        )
        self.assertNotIn(
            f'data-open-forum-dialog="thread-member-action-{self.thread.pk}"',
            html[thread_menu_start:thread_menu_end],
        )
        thread_row_start = html.rfind(
            '<div class="forum-post-menu-row">', 0, thread_member_action_button
        )
        thread_report_button = html.index(
            'aria-label="Report discussion"', thread_row_start
        )
        self.assertLess(thread_report_button, thread_member_action_button)
        thread_dialog_start = html.index(f'id="thread-moderation-{self.thread.pk}"')
        thread_dialog_end = html.index("</dialog>", thread_dialog_start)
        thread_member_action_start = html.index(
            f'id="thread-member-action-{self.thread.pk}"'
        )
        self.assertGreater(thread_member_action_start, thread_dialog_end)
        thread_report_dialog_start = html.index(
            f'id="thread-report-dialog-{self.thread.pk}"'
        )
        thread_report_dialog_end = html.index("</dialog>", thread_report_dialog_start)
        thread_report_position = html.index("Report this discussion")
        self.assertGreater(thread_report_dialog_start, thread_dialog_end)
        self.assertLess(thread_report_dialog_start, thread_report_position)
        self.assertLess(thread_report_position, thread_report_dialog_end)
        self.assertContains(
            response,
            f'data-open-forum-dialog="thread-report-dialog-{self.thread.pk}"',
        )
        comment_dialog_start = html.index(f'id="comment-moderation-{comment.pk}"')
        comment_dialog_end = html.index("</dialog>", comment_dialog_start)
        comment_member_action_start = html.index(
            f'id="comment-member-action-{comment.pk}"'
        )
        self.assertGreater(comment_member_action_start, comment_dialog_end)
        comment_report_dialog_start = html.index(
            f'id="comment-report-dialog-{comment.pk}"'
        )
        comment_report_dialog_end = html.index("</dialog>", comment_report_dialog_start)
        comment_report_position = html.index("Report this comment")
        self.assertGreater(comment_report_dialog_start, comment_dialog_end)
        self.assertLess(comment_report_dialog_start, comment_report_position)
        self.assertLess(comment_report_position, comment_report_dialog_end)
        self.assertContains(
            response,
            f'data-open-forum-dialog="comment-report-dialog-{comment.pk}"',
        )

    def test_comment_moderation_offers_history_and_opens_only_its_member_action(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A comment to moderate.",
        )
        ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.WARNING,
            reason="Previous warning",
        )
        self.client.force_login(self.moderator)
        detail_url = reverse("forum:thread-detail", args=[self.thread.pk])

        response = self.client.get(detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'id="comment-member-action-followup-{comment.pk}"',
        )
        self.assertContains(response, "Warning and ban history")
        self.assertContains(response, "Previous warning")
        self.assertContains(response, "Apply content action only")
        self.assertContains(response, "Apply and continue to member action")

        response = self.client.post(
            reverse("forum:moderate-content", args=["comment", comment.pk]),
            {
                "action": "hide",
                "reason": "spam",
                "details": "Needs moderator review.",
                "open_member_action": "1",
                "open_member_action_comment": str(comment.pk),
            },
        )

        self.assertEqual(
            response.url,
            f"{detail_url}?open_member_action=1"
            f"&open_member_action_comment={comment.pk}#comment-{comment.pk}",
        )
        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.HIDDEN)

        response = self.client.get(response.url.split("#", 1)[0])

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        comment_dialog_start = html.index(
            f'id="comment-member-action-{comment.pk}"'
        )
        comment_dialog_tag = html[comment_dialog_start : html.index(">", comment_dialog_start)]
        thread_dialog_start = html.index(
            f'id="thread-member-action-{self.thread.pk}"'
        )
        thread_dialog_tag = html[thread_dialog_start : html.index(">", thread_dialog_start)]
        self.assertIn("data-open-on-load", comment_dialog_tag)
        self.assertNotIn("data-open-on-load", thread_dialog_tag)

    def test_thread_edit_form_is_embedded_in_detail_popup_and_invalid_data_keeps_it_open(self):
        self.client.force_login(self.moderator)
        detail_url = reverse("forum:thread-detail", args=[self.thread.pk])

        response = self.client.get(detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="thread-edit-confirm-')
        self.assertContains(response, 'name="title"')
        self.assertContains(response, 'name="media_files"')

        response = self.client.post(
            reverse("forum:thread-update", args=[self.thread.pk]),
            {
                "title": "",
                "category": self.category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "Updated content.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ce champ est obligatoire.")
        self.assertContains(response, "data-open-on-load")

    def test_locked_comment_rejects_replies_until_it_is_unlocked(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Replies will be paused.",
        )
        action_url = reverse("forum:moderate-content", args=["comment", comment.pk])
        reply_url = reverse("forum:comment-reply", args=[self.thread.pk, comment.pk])
        self.client.force_login(self.moderator)

        response = self.client.post(action_url, {"action": "lock"})

        self.assertEqual(response.status_code, 302)
        comment.refresh_from_db()
        self.assertTrue(comment.is_locked)
        self.assertTrue(comment.moderation_actions.filter(kind="lock").exists())

        self.client.force_login(self.other_member)
        response = self.client.post(reply_url, {"content": "This reply must be blocked."})

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            Comment.objects.filter(content="This reply must be blocked.").exists()
        )

        self.client.force_login(self.moderator)
        response = self.client.post(action_url, {"action": "unlock"})

        self.assertEqual(response.status_code, 302)
        comment.refresh_from_db()
        self.assertFalse(comment.is_locked)

        self.client.force_login(self.other_member)
        response = self.client.post(reply_url, {"content": "Replies are open again."})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Comment.objects.filter(content="Replies are open again.").exists()
        )

    def test_moderator_role_can_review_and_non_moderators_are_forbidden(self):
        queue_url = reverse("forum:moderation-queue")

        self.client.force_login(self.other_member)
        self.assertEqual(self.client.get(queue_url).status_code, 403)

        self.client.force_login(self.moderator)
        response = self.client.get(queue_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Local content filter")
        self.assertContains(
            response,
            'data-open-forum-dialog="local-content-filter-dialog"',
        )
        self.assertContains(response, 'id="local-content-filter-dialog"')
        self.assertContains(response, "Possible events detected")
        self.assertFalse(self.moderator.is_staff)

    def test_flagged_queue_items_have_action_dialogs_and_direct_links(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Flagged comment.",
            moderation_status=ModerationStatus.FLAGGED,
        )
        reply = Comment.objects.create(
            thread=self.thread,
            parent=comment,
            author=self.member,
            content="Flagged reply.",
            moderation_status=ModerationStatus.FLAGGED,
        )
        ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.WARNING,
            reason="Previous warning",
        )
        self.thread.moderation_status = ModerationStatus.FLAGGED
        self.thread.save(update_fields=["moderation_status"])
        self.client.force_login(self.moderator)

        response = self.client.get(reverse("forum:moderation-queue"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'data-open-forum-dialog="queue-thread-action-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'id="queue-thread-action-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'id="flagged-thread-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'href="{reverse("forum:thread-detail", args=[self.thread.pk])}"',
        )
        self.assertContains(response, 'aria-label="Open flagged discussion"')
        self.assertContains(
            response,
            f'data-open-forum-dialog="queue-thread-member-action-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'id="queue-thread-member-action-{self.thread.pk}"',
        )
        self.assertContains(
            response,
            f'data-open-forum-dialog="queue-comment-action-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'id="queue-comment-action-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'href="{reverse("forum:thread-detail", args=[self.thread.pk])}#comment-{comment.pk}"',
        )
        self.assertContains(response, 'aria-label="Open flagged comment"')
        self.assertContains(
            response,
            f'data-open-forum-dialog="queue-comment-member-action-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'id="queue-comment-member-action-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'id="queue-comment-member-action-followup-{comment.pk}"',
        )
        self.assertContains(
            response,
            f'data-member-action-comment-id="{comment.pk}"',
        )
        self.assertContains(
            response,
            '<button type="submit" class="button danger">Apply content action</button>',
        )
        self.assertContains(response, "Warning and ban history")
        self.assertContains(response, "Previous warning")
        html = response.content.decode()
        comment_action_start = html.index(f'id="comment-action-{comment.pk}"')
        comment_action_end = html.index("</select>", comment_action_start)
        comment_actions = html[comment_action_start:comment_action_end]
        self.assertIn('value="hide"', comment_actions)
        self.assertIn('value="delete"', comment_actions)
        self.assertIn('value="lock"', comment_actions)
        self.assertNotIn('value="unlock"', comment_actions)
        self.assertNotIn('value="approve"', comment_actions)
        self.assertNotIn('value="restore"', comment_actions)
        reply_response = self.client.get(
            reverse("forum:moderation-queue"),
            {"flagged_comments_page": "2"},
        )
        reply_html = reply_response.content.decode()
        reply_action_start = reply_html.index(f'id="comment-action-{reply.pk}"')
        reply_action_end = reply_html.index("</select>", reply_action_start)
        reply_actions = reply_html[reply_action_start:reply_action_end]
        self.assertIn('value="hide"', reply_actions)
        self.assertIn('value="delete"', reply_actions)
        self.assertNotIn('value="lock"', reply_actions)
        self.assertNotIn('value="unlock"', reply_actions)
        self.assertContains(response, "Cannot start discussions; comments allowed")
        self.assertContains(response, "Leave blank for permanent")
        self.assertContains(
            response,
            f'value="{reverse("forum:moderation-queue")}#flagged-comment-{comment.pk}"',
        )
        self.assertNotContains(response, "Private moderator note")

    def test_report_cards_link_to_moderation_and_member_action_without_decision_forms(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Reported comment.",
            moderation_status=ModerationStatus.FLAGGED,
        )
        self.thread.moderation_status = ModerationStatus.FLAGGED
        self.thread.save(update_fields=["moderation_status"])
        thread_report = ContentReport.objects.create(
            reporter=self.other_member,
            thread=self.thread,
            reason=ContentReport.Reason.HARASSMENT,
        )
        comment_report = ContentReport.objects.create(
            reporter=self.other_member,
            comment=comment,
            reason=ContentReport.Reason.SPAM,
        )
        self.client.force_login(self.moderator)

        report_html = ""
        for page_number in ("1", "2"):
            response = self.client.get(
                reverse("forum:moderation-queue"),
                {"reports_page": page_number},
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "Save decision")
            self.assertNotContains(response, 'name="decision"')
            report_html += response.content.decode()

        self.assertIn('aria-label="Open reported discussion"', report_html)
        self.assertIn('aria-label="Moderate reported discussion"', report_html)
        self.assertIn(
            f'href="{reverse("forum:thread-detail", args=[self.thread.pk])}?open_moderation_thread=1"',
            report_html,
        )
        self.assertIn('aria-label="Open reported comment"', report_html)
        self.assertIn('aria-label="Moderate reported comment"', report_html)
        self.assertIn(
            f'open_moderation_comment={comment.pk}#comment-{comment.pk}',
            report_html,
        )
        self.assertIn('aria-label="Member action"', report_html)

        thread_detail = self.client.get(
            f'{reverse("forum:thread-detail", args=[self.thread.pk])}'
            "?open_moderation_thread=1"
        )
        comment_detail = self.client.get(
            f'{reverse("forum:thread-detail", args=[self.thread.pk])}'
            f"?open_moderation_comment={comment.pk}#comment-{comment.pk}"
        )
        self.assertContains(thread_detail, 'id="thread-moderation-')
        self.assertContains(comment_detail, 'id="comment-moderation-')
        self.assertContains(thread_detail, "data-open-on-load")
        self.assertContains(comment_detail, "data-open-on-load")

        response = self.client.post(
            reverse("forum:moderate-content", args=["thread", self.thread.pk]),
            {"action": "hide", "reason": "harassment"},
        )
        self.assertEqual(response.status_code, 302)
        thread_report.refresh_from_db()
        self.assertEqual(thread_report.status, ContentReport.Status.REVIEWED)
        self.assertTrue(
            ModerationAction.objects.filter(
                report=thread_report,
                kind=ModerationAction.Kind.REVIEW_REPORT,
            ).exists()
        )
        comment_report.refresh_from_db()
        self.assertEqual(comment_report.status, ContentReport.Status.OPEN)

    def test_moderation_queue_paginates_each_section_independently(self):
        for index in range(11):
            thread = Thread.objects.create(
                category=self.category,
                author=self.member,
                title=f"Pagination discussion {index}",
                content="Discussion content for pagination.",
                moderation_status=ModerationStatus.FLAGGED,
            )
            ContentReport.objects.create(
                reporter=self.other_member,
                thread=thread,
                reason=ContentReport.Reason.SPAM,
            )
            Comment.objects.create(
                thread=self.thread,
                author=self.member,
                content=f"Pagination comment {index}",
                moderation_status=ModerationStatus.FLAGGED,
            )
            ForumSanction.objects.create(
                user=self.member,
                moderator=self.moderator,
                kind=ForumSanction.Kind.WARNING,
                reason=f"Pagination warning {index}",
            )
            DetectedEventCandidate.objects.create(
                source_thread=self.thread,
                suggested_title=f"Pagination event {index}",
                date_text=f"pagination-date-{index}",
            )
            ModerationAction.objects.create(
                moderator=self.moderator,
                thread=thread,
                kind=ModerationAction.Kind.HIDE,
                reason=f"Pagination action {index}",
            )

        page_parameters = {
            "reports_page": "2",
            "flagged_threads_page": "2",
            "flagged_comments_page": "2",
            "sanctions_page": "2",
            "event_candidates_page": "2",
            "actions_page": "1",
        }
        self.client.force_login(self.moderator)

        response = self.client.get(
            reverse("forum:moderation-queue"),
            page_parameters,
        )

        self.assertEqual(response.status_code, 200)
        pagination_keys = (
            "reports_pagination",
            "flagged_threads_pagination",
            "flagged_comments_pagination",
            "sanctions_pagination",
            "event_candidates_pagination",
            "actions_pagination",
        )
        for key in pagination_keys:
            page_obj = response.context[key]["page_obj"]
            expected_page = 1 if key == "actions_pagination" else 2
            self.assertEqual(page_obj.number, expected_page)
            self.assertEqual(page_obj.paginator.count, 11)
            expected_page_size = 10 if key == "actions_pagination" else 1
            self.assertEqual(len(page_obj.object_list), expected_page_size)
        for label in (
            "Member reports pages",
            "Flagged discussions pages",
            "Flagged comments pages",
            "Warnings and bans pages",
            "Possible events pages",
            "Moderation actions pages",
        ):
            self.assertContains(response, f'aria-label="{label}"')
        self.assertContains(response, 'aria-label="Previous page"')
        self.assertContains(response, 'aria-label="Next page"')
        self.assertContains(response, 'class="moderation-pagination-page"')
        previous_reports_url = response.context["reports_pagination"][
            "previous_url"
        ]
        self.assertIn("flagged_threads_page=2", previous_reports_url)
        self.assertIn("actions_page=1", previous_reports_url)
        self.assertNotIn("reports_page", previous_reports_url)
        next_actions_url = response.context["actions_pagination"]["next_url"]
        self.assertIn("actions_page=2", next_actions_url)
        next_response = self.client.get(next_actions_url)
        self.assertEqual(
            next_response.context["actions_pagination"]["page_obj"].number,
            2,
        )

    def test_local_rule_flags_new_comment_without_hiding_it(self):
        rule = ModerationRule.objects.create(
            phrase="unsafe phrase",
            reason="Configured local rule",
        )
        self.client.force_login(self.member)

        response = self.client.post(
            reverse("forum:comment-create", args=[self.thread.pk]),
            {"content": "This has an unsafe phrase in it."},
        )

        comment = Comment.objects.get(thread=self.thread)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(comment.moderation_status, ModerationStatus.FLAGGED)
        self.assertIn(rule.reason, comment.moderation_reason)
        self.assertContains(
            self.client.get(reverse("forum:thread-detail", args=[self.thread.pk])),
            "This has an unsafe phrase in it.",
        )

    def test_gibberish_heuristic_flags_hsgfusg_but_not_normal_text(self):
        self.assertTrue(looks_like_gibberish("hsgfusg"))
        self.assertFalse(looks_like_gibberish("This is a normal sentence."))
        self.assertFalse(looks_like_gibberish("مرحبا"))

    def test_invalid_ai_ban_duration_is_not_recommended_as_permanent(self):
        assessment = _validate_assessment(
            {
                "flagged": True,
                "confidence": 95,
                "reason": "Repeated severe abuse.",
                "content_action": "hide",
                "member_action": "ban",
                "sanction_scope": "forum",
                "duration_days": "unknown",
            }
        )

        self.assertEqual(assessment["member_action"], "none")
        self.assertIsNone(assessment["sanction_scope"])
        self.assertIsNone(assessment["duration_days"])

    @override_settings(
        FORUM_AI_MODERATION_ENABLED=True,
        GROQ_API_KEY="test-key",
    )
    def test_local_filter_runs_before_groq(self):
        ModerationRule.objects.create(
            phrase="unsafe phrase",
            reason="Configured local rule",
        )
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="This contains an unsafe phrase.",
        )

        with patch("Forum_Events.ai_moderation.Groq") as groq_client:
            reasons = moderate_forum_content(comment)

        comment.refresh_from_db()
        self.assertEqual(reasons, ["Configured local rule"])
        self.assertEqual(comment.moderation_status, ModerationStatus.FLAGGED)
        groq_client.assert_not_called()

    @override_settings(
        FORUM_AI_MODERATION_ENABLED=True,
        GROQ_API_KEY="test-key",
        FORUM_AI_MODERATION_MIN_CONFIDENCE=70,
    )
    def test_groq_flags_content_with_suggestions_without_applying_sanctions(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A synthetic sentence that is incoherent.",
        )
        assessment = {
            "flagged": True,
            "confidence": 92,
            "reason": "The text appears to be random typing.",
            "content_action": "hide",
            "member_action": "warning",
            "sanction_scope": None,
            "duration_days": None,
        }
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(assessment))
                )
            ]
        )
        groq_instance = MagicMock()
        groq_instance.chat.completions.create.return_value = response

        with patch(
            "Forum_Events.ai_moderation.Groq",
            return_value=groq_instance,
        ) as groq_factory:
            reasons = moderate_forum_content(comment)

        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.FLAGGED)
        self.assertEqual(
            groq_factory.call_args.kwargs["max_retries"],
            2,
        )
        self.assertEqual(reasons, [assessment["reason"]])
        self.assertEqual(
            comment.ai_moderation_suggestion["content_action"],
            "hide",
        )
        self.assertEqual(
            comment.ai_moderation_suggestion["member_action"],
            "warning",
        )
        self.assertFalse(ForumSanction.objects.filter(user=self.member).exists())
        self.assertFalse(
            ModerationAction.objects.filter(
                target_user=self.member,
                kind__in=(ModerationAction.Kind.WARN, ModerationAction.Kind.BAN),
            ).exists()
        )
        self.client.force_login(self.moderator)
        queue_response = self.client.get(reverse("forum:moderation-queue"))
        self.assertContains(queue_response, "Groq AI suggestion")
        self.assertContains(queue_response, "Not applied")
        self.assertContains(queue_response, "92% confidence")
        detail_response = self.client.get(
            reverse("forum:thread-detail", args=[self.thread.pk])
        )
        self.assertContains(detail_response, "Groq AI suggestion")

    @override_settings(
        FORUM_AI_MODERATION_ENABLED=True,
        GROQ_API_KEY="test-key",
    )
    def test_groq_failure_does_not_block_content_creation(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A normal synthetic comment.",
        )
        groq_instance = MagicMock()
        groq_instance.chat.completions.create.side_effect = GroqError(
            "temporary provider error"
        )

        with patch(
            "Forum_Events.ai_moderation.Groq",
            return_value=groq_instance,
        ):
            reasons = moderate_forum_content(comment)

        comment.refresh_from_db()
        self.assertEqual(reasons, [])
        self.assertEqual(comment.moderation_status, ModerationStatus.APPROVED)
        self.assertEqual(comment.ai_moderation_suggestion, {})

    def test_reports_are_deduplicated_and_reviewed_by_moderators(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A reportable comment.",
        )
        report_url = reverse(
            "forum:content-report", args=["comment", comment.pk]
        )
        self.client.force_login(self.other_member)

        self.assertEqual(
            self.client.post(
                report_url,
                {"reason": ContentReport.Reason.SPAM, "details": "Repeated links."},
            ).status_code,
            302,
        )
        self.client.post(report_url, {"reason": ContentReport.Reason.SPAM})
        report = ContentReport.objects.get(comment=comment)
        self.assertEqual(ContentReport.objects.filter(comment=comment).count(), 1)
        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.FLAGGED)

        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("forum:moderation-report-review", args=[report.pk]),
            {"decision": "reviewed", "reason": "Checked by a moderator."},
        )
        self.assertEqual(response.status_code, 302)
        report.refresh_from_db()
        self.assertEqual(report.status, ContentReport.Status.REVIEWED)

    def test_member_can_edit_own_comment_and_cannot_edit_another_members(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Original comment.",
        )
        url = reverse("forum:comment-update", args=[comment.pk])

        self.client.force_login(self.other_member)
        self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.member)
        self.assertEqual(
            self.client.post(url, {"content": "Edited by its author."}).status_code,
            302,
        )
        comment.refresh_from_db()
        self.assertEqual(comment.content, "Edited by its author.")

    def test_replies_are_threaded_and_private_notes_stay_private(self):
        parent = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Parent comment.",
        )
        reply_url = reverse(
            "forum:comment-reply", args=[self.thread.pk, parent.pk]
        )
        self.client.force_login(self.other_member)
        self.assertEqual(
            self.client.post(reply_url, {"content": "Public reply."}).status_code,
            302,
        )
        reply = Comment.objects.get(parent=parent)

        self.client.force_login(self.moderator)
        note_url = reverse("forum:moderation-note-create", args=["comment", reply.pk])
        self.client.post(note_url, {"content": "Private review note."})
        detail_url = reverse("forum:thread-detail", args=[self.thread.pk])
        self.assertContains(self.client.get(detail_url), "Private review note.")

        self.client.force_login(self.other_member)
        self.assertNotContains(self.client.get(detail_url), "Private review note.")

    def test_moderator_can_hide_and_restore_content_with_an_audit_record(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Visible until hidden.",
        )
        url = reverse("forum:moderate-content", args=["comment", comment.pk])
        self.client.force_login(self.moderator)

        response = self.client.post(
            url,
            {
                "action": "hide",
                "reason": ContentReport.Reason.HARASSMENT,
                "details": "Repeated personal attacks.",
            },
        )
        self.assertEqual(response.status_code, 302)
        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.HIDDEN)
        self.assertTrue(comment.moderation_actions.filter(kind="hide").exists())

        self.client.force_login(self.other_member)
        self.assertNotContains(
            self.client.get(reverse("forum:thread-detail", args=[self.thread.pk])),
            "Visible until hidden.",
        )

        self.client.force_login(self.moderator)
        edit_response = self.client.post(
            reverse("forum:comment-update", args=[comment.pk]),
            {"content": "Edited while hidden."},
        )
        self.assertEqual(edit_response.status_code, 302)
        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.HIDDEN)

        self.client.force_login(self.other_member)
        self.assertNotContains(
            self.client.get(reverse("forum:thread-detail", args=[self.thread.pk])),
            "Edited while hidden.",
        )

        self.client.force_login(self.moderator)
        self.client.post(
            url,
            {
                "action": "restore",
                "reason": ContentReport.Reason.OTHER,
                "details": "Reviewed and restored.",
            },
        )
        comment.refresh_from_db()
        self.assertEqual(comment.moderation_status, ModerationStatus.APPROVED)
        self.assertTrue(
            comment.moderation_actions.filter(
                kind="hide",
                reason="Harassment: Repeated personal attacks.",
            ).exists()
        )

    def test_forum_ban_blocks_posting_but_not_browsing(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse(
                "forum:moderation-sanction-create",
                args=[self.member.pk],
            ),
            {
                "kind": ForumSanction.Kind.BAN,
                "scope": ForumSanction.Scope.FORUM,
                "reason": "Repeated abuse.",
                "duration_days": 7,
            },
        )
        self.assertEqual(response.status_code, 302)
        sanction = ForumSanction.objects.get(user=self.member)
        self.assertTrue(sanction.is_active)

        self.client.force_login(self.member)
        self.assertEqual(
            self.client.get(reverse("forum:thread-detail", args=[self.thread.pk])).status_code,
            200,
        )
        self.client.post(
            reverse("forum:comment-create", args=[self.thread.pk]),
            {"content": "This must not be posted."},
        )
        self.assertFalse(
            Comment.objects.filter(content="This must not be posted.").exists()
        )

    def test_warning_is_visible_to_member_and_ban_can_be_revoked(self):
        self.client.force_login(self.moderator)
        sanction_url = reverse(
            "forum:moderation-sanction-create",
            args=[self.member.pk],
        )
        self.client.post(
            sanction_url,
            {
                "kind": ForumSanction.Kind.WARNING,
                "reason": "Please follow the community guidelines.",
            },
        )
        self.client.force_login(self.member)
        self.assertContains(
            self.client.get(reverse("forum:dashboard")),
            "Please follow the community guidelines.",
        )

        self.client.force_login(self.moderator)
        response = self.client.post(
            sanction_url,
            {
                "kind": ForumSanction.Kind.BAN,
                "scope": ForumSanction.Scope.FORUM,
                "reason": "Temporary forum ban.",
                "duration_days": 2,
            },
        )
        sanction = ForumSanction.objects.get(kind=ForumSanction.Kind.BAN)
        self.assertEqual(response.status_code, 302)
        response = self.client.post(
            reverse("forum:moderation-sanction-revoke", args=[sanction.pk])
        )
        self.assertEqual(response.status_code, 302)
        sanction.refresh_from_db()
        self.assertIsNotNone(sanction.revoked_at)
        self.assertFalse(sanction.is_active)

    def test_threads_only_ban_blocks_new_discussions_but_allows_comments(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("forum:moderation-sanction-create", args=[self.member.pk]),
            {
                "kind": ForumSanction.Kind.BAN,
                "scope": ForumSanction.Scope.THREADS,
                "reason": "Repeated duplicate discussions.",
            },
        )
        self.assertEqual(response.status_code, 302)
        sanction = ForumSanction.objects.get(user=self.member)
        self.assertEqual(sanction.scope, ForumSanction.Scope.THREADS)
        self.assertIsNone(sanction.expires_at)

        self.client.force_login(self.member)
        thread_response = self.client.post(
            reverse("forum:thread-create"),
            {
                "title": "Blocked discussion",
                "category": self.category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "This discussion must not be created.",
            },
        )
        self.assertEqual(thread_response.status_code, 302)
        self.assertFalse(
            Thread.objects.filter(title="Blocked discussion").exists()
        )
        comment_response = self.client.post(
            reverse("forum:comment-create", args=[self.thread.pk]),
            {"content": "Comments remain allowed."},
        )
        self.assertEqual(comment_response.status_code, 302)
        self.assertTrue(
            Comment.objects.filter(content="Comments remain allowed.").exists()
        )

    def test_account_lock_blocks_login_until_expiration(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("forum:moderation-sanction-create", args=[self.member.pk]),
            {
                "kind": ForumSanction.Kind.BAN,
                "scope": ForumSanction.Scope.ACCOUNT,
                "reason": "Repeated severe abuse.",
            },
        )
        self.assertEqual(response.status_code, 302)
        sanction = ForumSanction.objects.get(user=self.member)
        self.assertIsNone(sanction.expires_at)

        self.client.logout()
        login_url = reverse("accounts:login")
        response = self.client.post(
            login_url,
            {"username": self.member.username, "password": "test-password"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        sanction.expires_at = timezone.now() - timedelta(seconds=1)
        sanction.save(update_fields=["expires_at"])
        response = self.client.post(
            login_url,
            {"username": self.member.username, "password": "test-password"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.session.get("_auth_user_id"), str(self.member.pk)
        )

    def test_profile_sanction_history_is_visible_to_staff_and_unlocked_owner_only(self):
        oldest_warning = ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.WARNING,
            reason="Oldest warning in the history.",
        )
        ForumSanction.objects.filter(pk=oldest_warning.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        for index in range(10):
            ForumSanction.objects.create(
                user=self.member,
                moderator=self.moderator,
                kind=ForumSanction.Kind.WARNING,
                reason=f"Warning history entry {index}.",
            )
        ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.BAN,
            scope=ForumSanction.Scope.FORUM,
            reason="Active forum ban history entry.",
        )
        admin = get_user_model().objects.create_user(
            username="forum-admin-profile",
            password="test-password",
            role=get_user_model().Role.ADMIN,
        )
        profile_url = reverse("forum:profile", args=[self.member.username])

        for staff_user in (self.moderator, admin):
            self.client.force_login(staff_user)
            response = self.client.get(profile_url)
            self.assertContains(response, "Warning and ban history")
            self.assertContains(response, "Oldest warning in the history.")
            self.assertContains(response, "Warning history entry 9.")
            self.assertContains(response, "Active forum ban history entry.")
            self.assertContains(response, "Issued by")

        self.client.force_login(self.other_member)
        response = self.client.get(profile_url)
        self.assertNotContains(response, "Warning and ban history")
        self.assertNotContains(response, "Oldest warning in the history.")

        self.client.force_login(self.member)
        response = self.client.get(profile_url)
        self.assertContains(response, "Warning and ban history")
        self.assertContains(response, "Oldest warning in the history.")
        self.assertContains(response, "Active forum ban history entry.")

        account_lock = ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.BAN,
            scope=ForumSanction.Scope.ACCOUNT,
            reason="Active account lock.",
        )
        self.client.force_login(self.member)
        response = self.client.get(profile_url)
        self.assertNotContains(response, "Warning and ban history")
        self.assertNotContains(response, "Active account lock.")

        self.client.force_login(self.moderator)
        response = self.client.get(profile_url)
        self.assertContains(response, "Active account lock.")
        account_lock.refresh_from_db()
        self.assertTrue(account_lock.is_active)

    def test_moderator_can_open_member_action_from_profile(self):
        self.client.force_login(self.moderator)

        response = self.client.get(
            reverse("forum:profile", args=[self.member.username])
        )

        self.assertEqual(response.status_code, 200)
        profile_html = response.content.decode()
        actions_start = profile_html.index('aria-label="Profile actions"')
        heading_start = profile_html.index("<h1>", actions_start)
        self.assertLess(
            profile_html.index('aria-label="Member activity"', actions_start),
            heading_start,
        )
        self.assertLess(
            profile_html.index('aria-label="Member action"', actions_start),
            heading_start,
        )
        self.assertContains(
            response,
            'data-open-forum-dialog="profile-member-action"',
        )
        self.assertContains(response, 'id="profile-member-action"')
        self.assertContains(response, "profile-sanction-kind")
        self.assertContains(response, "profile-sanction-reason")
        self.assertContains(response, "js/forum_moderation.js")

    def test_thread_moderation_offers_member_action_and_displays_history(self):
        ForumSanction.objects.create(
            user=self.member,
            moderator=self.moderator,
            kind=ForumSanction.Kind.WARNING,
            reason="Previous warning for repeated spam.",
        )
        self.client.force_login(self.moderator)
        detail_url = reverse("forum:thread-detail", args=[self.thread.pk])

        response = self.client.get(detail_url)

        self.assertContains(
            response,
            f'id="thread-member-action-followup-{self.thread.pk}"',
        )
        self.assertContains(response, "Warning and ban history")
        self.assertContains(response, "Previous warning for repeated spam.")

        response = self.client.post(
            reverse("forum:moderate-content", args=["thread", self.thread.pk]),
            {
                "action": "hide",
                "reason": ContentReport.Reason.SPAM,
                "details": "Repeated links.",
                "open_member_action": "1",
            },
        )

        self.assertRedirects(
            response,
            f"{detail_url}?open_member_action=1",
            fetch_redirect_response=False,
        )
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.moderation_status, ModerationStatus.HIDDEN)
        response = self.client.get(response.url)
        self.assertContains(response, "data-open-on-load")
        self.assertContains(response, f'id="thread-member-action-{self.thread.pk}"')

    def test_thread_moderation_replaces_content_and_displays_moderator_attribution(self):
        self.client.force_login(self.moderator)
        detail_url = reverse("forum:thread-detail", args=[self.thread.pk])
        response = self.client.get(detail_url)
        html = response.content.decode()
        action_select_start = html.index(
            f'<select id="thread-moderation-action-{self.thread.pk}"'
        )
        action_select_end = html.index("</select>", action_select_start)
        action_options = html[action_select_start:action_select_end]
        self.assertNotIn('value="approve"', action_options)
        self.assertNotIn('value="restore"', action_options)
        self.assertIn('value="hide"', action_options)
        self.assertIn('value="delete"', action_options)
        self.assertIn('value="lock"', action_options)
        self.assertIn('value="edit"', action_options)

        replacement = "Updated discussion text approved by a moderator."
        response = self.client.post(
            reverse("forum:moderate-content", args=["thread", self.thread.pk]),
            {"action": "edit", "details": replacement},
        )

        self.assertEqual(response.status_code, 302)
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.content, replacement)
        edit_action = self.thread.moderation_actions.get(
            kind=ModerationAction.Kind.EDIT
        )
        self.assertEqual(edit_action.reason, replacement)
        self.assertIn("Let's have a meeting", edit_action.content_snapshot)

        self.client.force_login(self.other_member)
        response = self.client.get(detail_url)
        self.assertContains(response, replacement)
        self.assertContains(
            response,
            f"Moderated by {self.moderator.username}:",
        )

    def test_deleting_thread_can_continue_to_member_action_on_profile(self):
        self.client.force_login(self.moderator)

        response = self.client.post(
            reverse("forum:moderate-content", args=["thread", self.thread.pk]),
            {
                "action": "delete",
                "reason": ContentReport.Reason.SPAM,
                "details": "Repeated spam.",
                "open_member_action": "1",
            },
        )

        profile_url = reverse("forum:profile", args=[self.member.username])
        self.assertRedirects(
            response,
            f"{profile_url}?open_member_action=1",
            fetch_redirect_response=False,
        )
        self.assertFalse(Thread.objects.filter(pk=self.thread.pk).exists())
        response = self.client.get(response.url)
        self.assertContains(response, "data-open-on-load")
        self.assertContains(response, 'id="profile-member-action"')

    def test_staff_profile_shows_member_action_restriction(self):
        staff_member = get_user_model().objects.create_user(
            username="staff-profile-member",
            password="test-password",
            role=get_user_model().Role.AGENT,
        )
        self.client.force_login(self.moderator)

        response = self.client.get(
            reverse("forum:profile", args=[staff_member.username])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-label="Member action unavailable"')
        self.assertContains(
            response,
            "Only superusers can sanction staff accounts",
        )
        self.assertNotContains(
            response,
            'data-open-forum-dialog="profile-member-action"',
        )

    def test_event_candidate_is_detected_and_requires_moderator_promotion(self):
        detect_event_candidate(self.thread, self.thread.content)
        candidate = self.thread.event_candidates.get()
        self.assertEqual(candidate.suggested_title, self.thread.title)
        self.assertIn("2026-12-10", candidate.date_text)

        self.client.force_login(self.moderator)
        queue_response = self.client.get(reverse("forum:moderation-queue"))
        self.assertContains(queue_response, "Confidence: 85%")
        self.assertContains(
            queue_response,
            f'data-open-forum-dialog="event-promotion-dialog-{candidate.pk}"',
        )
        self.assertContains(
            queue_response,
            f'id="event-promotion-dialog-{candidate.pk}"',
        )
        self.assertContains(queue_response, 'aria-label="Create event from suggestion"')
        self.assertContains(queue_response, "Confirmed event title")
        starts = timezone.localtime(
            timezone.now() + timedelta(days=5)
        ).strftime("%Y-%m-%dT%H:%M")
        ends = timezone.localtime(
            timezone.now() + timedelta(days=5, hours=2)
        ).strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(
            reverse("forum:moderation-event-promote", args=[candidate.pk]),
            {
                "title": "Confirmed neighborhood meeting",
                "event_start": starts,
                "event_end": ends,
                "location": "Community hall",
            },
        )
        self.assertEqual(response.status_code, 302)
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, DetectedEventCandidate.Status.PROMOTED)
        self.assertEqual(candidate.promoted_thread.kind, Thread.Kind.EVENT)

    def test_dashboard_shows_event_suggestions_only_to_moderators(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="Workshop on 2026-12-10 at the community hall.",
        )
        candidate = DetectedEventCandidate.objects.create(
            source_thread=self.thread,
            source_comment=comment,
            suggested_title="Neighborhood workshop",
            date_text="2026-12-10",
            confidence="0.85",
        )
        higher_confidence_thread = Thread.objects.create(
            category=self.category,
            author=self.member,
            title="Another possible event",
            content="Source for a higher-confidence suggestion.",
        )
        higher_confidence_candidate = DetectedEventCandidate.objects.create(
            source_thread=higher_confidence_thread,
            suggested_title="Another possible event",
            date_text="2026-12-11",
            confidence="0.95",
        )
        self.client.force_login(self.moderator)

        moderator_response = self.client.get(reverse("forum:dashboard"))

        self.assertContains(moderator_response, "Detected event suggestions")
        self.assertContains(moderator_response, candidate.suggested_title)
        self.assertContains(
            moderator_response,
            'aria-label="Review source comment"',
        )
        self.assertContains(
            moderator_response,
            'aria-label="Review source discussion"',
        )
        self.assertContains(
            moderator_response,
            f'href="{reverse("forum:thread-detail", args=[self.thread.pk])}#comment-{comment.pk}"',
        )
        self.assertContains(
            moderator_response,
            f'href="{reverse("forum:thread-detail", args=[higher_confidence_thread.pk])}"',
        )
        self.assertContains(moderator_response, "85% confidence")
        self.assertEqual(
            [
                event_candidate.pk
                for event_candidate in moderator_response.context["event_candidates"]
            ],
            [higher_confidence_candidate.pk, candidate.pk],
        )
        self.client.force_login(self.member)

        member_response = self.client.get(reverse("forum:dashboard"))

        self.assertNotContains(member_response, candidate.suggested_title)

    def test_comment_submission_detects_event_suggestion(self):
        self.client.force_login(self.member)
        response = self.client.post(
            reverse("forum:comment-create", args=[self.thread.pk]),
            {
                "content": (
                    "Join our workshop on 2026-12-10 at the community hall."
                )
            },
        )
        self.assertEqual(response.status_code, 302)
        comment = Comment.objects.get(thread=self.thread)
        candidate = comment.event_candidates.get()
        self.assertEqual(candidate.source_comment, comment)
        self.assertEqual(candidate.date_text, "2026-12-10")

    def test_members_can_like_and_unlike_discussions_and_comments(self):
        comment = Comment.objects.create(
            thread=self.thread,
            author=self.member,
            content="A discussion reply.",
        )
        self.client.force_login(self.other_member)
        thread_like_url = reverse(
            "forum:content-like-toggle",
            args=["thread", self.thread.pk],
        )
        comment_like_url = reverse(
            "forum:content-like-toggle",
            args=["comment", comment.pk],
        )

        response = self.client.post(thread_like_url, {"action": "like"})

        self.assertRedirects(
            response,
            reverse("forum:thread-detail", args=[self.thread.pk]),
            fetch_redirect_response=False,
        )
        self.client.post(thread_like_url, {"action": "like"})
        self.assertEqual(
            ForumLike.objects.filter(thread=self.thread).count(),
            1,
        )

        response = self.client.post(comment_like_url, {"action": "like"})
        self.assertRedirects(
            response,
            f"{reverse('forum:thread-detail', args=[self.thread.pk])}#comment-{comment.pk}",
            fetch_redirect_response=False,
        )
        self.assertEqual(ForumLike.objects.filter(comment=comment).count(), 1)

        detail_response = self.client.get(
            reverse("forum:thread-detail", args=[self.thread.pk])
        )
        self.assertContains(detail_response, "aria-pressed=\"true\"", count=2)
        self.assertContains(detail_response, "Unlike", count=2)

        self.client.post(thread_like_url, {"action": "unlike"})
        self.client.post(comment_like_url, {"action": "unlike"})
        self.assertFalse(ForumLike.objects.filter(thread=self.thread).exists())
        self.assertFalse(ForumLike.objects.filter(comment=comment).exists())

    def test_hidden_content_cannot_be_liked(self):
        self.thread.moderation_status = ModerationStatus.HIDDEN
        self.thread.save(update_fields=["moderation_status"])
        self.client.force_login(self.other_member)

        response = self.client.post(
            reverse(
                "forum:content-like-toggle",
                args=["thread", self.thread.pk],
            ),
            {"action": "like"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(ForumLike.objects.filter(thread=self.thread).exists())

    def test_trending_topics_use_recent_visible_discussions_and_comments(self):
        popular = Category.objects.create(name="Popular")
        quiet = Category.objects.create(name="Quiet")
        popular_thread = Thread.objects.create(
            category=popular,
            title="Active topic",
            content="Recent discussion.",
        )
        Thread.objects.create(
            category=quiet,
            title="Hidden topic",
            content="Not public.",
            moderation_status=ModerationStatus.HIDDEN,
        )
        recent_comments = []
        for index in range(2):
            recent_comments.append(
                Comment.objects.create(
                    thread=popular_thread,
                    author=self.member,
                    content=f"Recent reply {index}",
                )
            )
        old_thread = Thread.objects.create(
            category=popular,
            title="Older discussion with new activity",
            content="An older thread can become active again.",
        )
        Thread.objects.filter(pk=old_thread.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        ForumLike.objects.create(user=self.other_member, thread=popular_thread)
        ForumLike.objects.create(user=self.member, comment=recent_comments[0])
        ForumLike.objects.create(user=self.other_member, thread=old_thread)

        ranked = list(trending_categories())

        self.assertEqual(ranked[0].pk, popular.pk)
        self.assertEqual(ranked[0].trending_score, 11)
        self.assertEqual(ranked[0].recent_thread_likes, 2)
        self.assertEqual(ranked[0].recent_comment_likes, 1)
        self.assertNotIn(quiet.pk, [category.pk for category in ranked])
        dashboard_response = self.client.get(reverse("forum:dashboard"))
        self.assertContains(
            dashboard_response,
            "1 post · 2 comments · 3 likes",
        )

    def test_discussion_list_is_paginated_and_events_exclude_past_dates(self):
        for index in range(21):
            Thread.objects.create(
                category=self.category,
                title=f"Paged discussion {index}",
                content="Discussion content.",
            )
        past_event = Thread.objects.create(
            category=self.category,
            title="Past meeting",
            content="Already happened.",
            kind=Thread.Kind.EVENT,
            event_start=timezone.now() - timedelta(days=1),
        )
        future_event = Thread.objects.create(
            category=self.category,
            title="Future meeting",
            content="Coming soon.",
            kind=Thread.Kind.EVENT,
            event_start=timezone.now() + timedelta(days=1),
        )

        discussion_response = self.client.get(reverse("forum:thread-list"))
        self.assertTrue(discussion_response.context["is_paginated"])
        self.assertEqual(len(discussion_response.context["threads"]), 20)
        self.assertContains(discussion_response, "Page 1 of 2")

        event_response = self.client.get(reverse("forum:event-list"))
        self.assertEqual(list(event_response.context["threads"]), [future_event])
        self.assertNotContains(event_response, past_event.title)


class CitizenThreadCreationTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(self.media_directory.cleanup)
        self.addCleanup(media_settings.disable)
        self.citizen = get_user_model().objects.create_user(
            username="citizen",
            password="test-password",
        )
        self.category = Category.objects.create(name="Neighborhood")
        self.url = reverse("forum:thread-create")
        self.client.force_login(self.citizen)

    def image_upload(self, name, image_format):
        image_bytes = BytesIO()
        Image.new("RGB", (4, 4), color="blue").save(
            image_bytes, format=image_format
        )
        content_type = "image/gif" if image_format == "GIF" else "image/png"
        return SimpleUploadedFile(
            name, image_bytes.getvalue(), content_type=content_type
        )

    def test_authenticated_citizen_can_create_discussion(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Add discussion or event")
        self.assertContains(response, 'name="event_start"')

        response = self.client.post(
            self.url,
            {
                "title": "Community garden",
                "category": self.category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "Can we organize a community garden?",
                "event_start": "2026-12-01T10:00",
                "event_end": "2026-12-01T12:00",
                "location": "Neighborhood park",
            },
        )

        self.assertEqual(response.status_code, 302)
        thread = Thread.objects.get(title="Community garden")
        self.assertEqual(thread.author, self.citizen)
        self.assertEqual(thread.kind, Thread.Kind.DISCUSSION)
        self.assertIsNone(thread.event_start)
        self.assertIsNone(thread.event_end)
        self.assertEqual(thread.location, "")

    @patch("Forum_Events.views._enforce_local_rules")
    def test_discussion_submission_creates_event_suggestion(self, _mock_rules):
        response = self.client.post(
            self.url,
            {
                "title": "Community meeting",
                "category": self.category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "Join us on 2026-12-10 at the neighborhood park.",
            },
        )

        self.assertEqual(response.status_code, 302)
        thread = Thread.objects.get(title="Community meeting")
        candidate = thread.event_candidates.get()
        self.assertEqual(candidate.suggested_title, thread.title)
        self.assertEqual(candidate.date_text, "2026-12-10")
        self.assertEqual(candidate.location_hint, "the neighborhood park")

    def test_authenticated_citizen_can_create_event_and_detail_shows_event_info(self):
        events = Category.objects.create(
            name="Events only",
            allow_discussions=False,
            allow_events=True,
        )
        starts = timezone.localtime(
            timezone.now() + timedelta(days=5)
        ).strftime("%Y-%m-%dT%H:%M")
        ends = timezone.localtime(
            timezone.now() + timedelta(days=5, hours=2)
        ).strftime("%Y-%m-%dT%H:%M")

        response = self.client.post(
            self.url,
            {
                "title": "Community meeting",
                "category": events.pk,
                "kind": Thread.Kind.EVENT,
                "content": (
                    "<script>alert('unsafe')</script>\n\n"
                    "**Please register**\n\n"
                    "[[media:0]]\n\n[[media:1]]\n\n[[media:2]]"
                ),
                "event_start": starts,
                "event_end": ends,
                "location": "Community hall",
            },
        )

        self.assertEqual(response.status_code, 302)
        event = Thread.objects.get(title="Community meeting")
        self.assertEqual(event.author, self.citizen)
        self.assertEqual(event.kind, Thread.Kind.EVENT)
        self.assertEqual(event.location, "Community hall")
        response = self.client.get(reverse("forum:thread-detail", args=[event.pk]))
        self.assertContains(response, "Begins")
        self.assertContains(response, "Ends")
        self.assertContains(response, "Community hall")
        self.assertContains(response, "<strong>Please register</strong>", html=True)
        self.assertNotContains(response, "<script>", html=True)

    def test_event_header_and_discussion_media_uploads_and_video_embeds_render(self):
        event_category = Category.objects.create(
            name="Events",
            allow_discussions=False,
            allow_events=True,
        )
        starts = timezone.localtime(
            timezone.now() + timedelta(days=5)
        ).strftime("%Y-%m-%dT%H:%M")
        ends = timezone.localtime(
            timezone.now() + timedelta(days=5, hours=2)
        ).strftime("%Y-%m-%dT%H:%M")
        mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"

        response = self.client.post(
            self.url,
            {
                "title": "Media-rich neighborhood event",
                "category": event_category.pk,
                "kind": Thread.Kind.EVENT,
                "content": "Join our event.\n\n[[media:0]]\n\n[[media:1]]\n\n[[media:2]]",
                "event_start": starts,
                "event_end": ends,
                "location": "Community hall",
                "header_image": self.image_upload("header.png", "PNG"),
                "media_files": [
                    self.image_upload("event.gif", "GIF"),
                    SimpleUploadedFile(
                        "event.mp4", mp4, content_type="video/mp4"
                    ),
                ],
                "video_links": "https://youtu.be/dQw4w9WgXcQ",
            },
        )

        self.assertEqual(response.status_code, 302)
        event = Thread.objects.get(title="Media-rich neighborhood event")
        self.assertTrue(event.header_image)
        self.assertEqual(event.media.count(), 3)
        response = self.client.get(reverse("forum:thread-detail", args=[event.pk]))
        self.assertContains(response, "Header image for Media-rich neighborhood event")
        self.assertContains(response, "event.gif")
        self.assertContains(response, "<video", html=False)
        self.assertNotContains(response, "[[media:")
        self.assertNotContains(response, "thread-media-grid")
        self.assertContains(
            response,
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        )

    def test_discussion_accepts_image_and_gif_attachments(self):
        response = self.client.post(
            self.url,
            {
                "title": "Neighborhood photo discussion",
                "category": self.category.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": (
                    "Here are images for our discussion.\n\n"
                    "[[media:0]]\n\n[[media:1]]"
                ),
                "media_files": [
                    self.image_upload("street.png", "PNG"),
                    self.image_upload("garden.gif", "GIF"),
                ],
            },
        )

        self.assertEqual(response.status_code, 302)
        discussion = Thread.objects.get(title="Neighborhood photo discussion")
        self.assertEqual(discussion.kind, Thread.Kind.DISCUSSION)
        self.assertEqual(discussion.media.count(), 2)
        response = self.client.get(
            reverse("forum:thread-detail", args=[discussion.pk])
        )
        self.assertContains(response, "street.png")
        self.assertContains(response, "garden.gif")
        self.assertNotContains(response, "thread-media-grid")

    def test_unsupported_video_host_is_rejected(self):
        event_category = Category.objects.create(
            name="Events",
            allow_discussions=False,
            allow_events=True,
        )
        starts = timezone.localtime(
            timezone.now() + timedelta(days=5)
        ).strftime("%Y-%m-%dT%H:%M")
        ends = timezone.localtime(
            timezone.now() + timedelta(days=5, hours=2)
        ).strftime("%Y-%m-%dT%H:%M")

        response = self.client.post(
            self.url,
            {
                "title": "Unsafe video link",
                "category": event_category.pk,
                "kind": Thread.Kind.EVENT,
                "content": "This event has an untrusted video host.",
                "event_start": starts,
                "event_end": ends,
                "video_links": "https://example.com/video",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Thread.objects.filter(title="Unsafe video link").exists())

    def test_citizen_cannot_create_discussion_in_events_only_category(self):
        events = Category.objects.create(
            name="Events only",
            allow_discussions=False,
            allow_events=True,
        )

        response = self.client.post(
            self.url,
            {
                "title": "Not a discussion category",
                "category": events.pk,
                "kind": Thread.Kind.DISCUSSION,
                "content": "This should not be accepted.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Thread.objects.filter(title="Not a discussion category").exists()
        )

    def test_anonymous_visitor_must_sign_in_to_create_thread(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/comptes/connexion/", response.url)


class AuthenticationTests(TestCase):
    def test_signup_creates_and_logs_in_a_user(self):
        response = self.client.post(
            reverse("signup"),
            {
                "username": "new-neighbor",
                "password1": "Blue-Horse-Tree-2026!",
                "password2": "Blue-Horse-Tree-2026!",
            },
        )

        self.assertRedirects(response, reverse("forum:dashboard"))
        user = get_user_model().objects.get(username="new-neighbor")
        self.assertEqual(
            str(self.client.session["_auth_user_id"]), str(user.pk)
        )
        response = self.client.get(reverse("forum:dashboard"))
        self.assertContains(response, "Sign out")
        self.assertNotContains(response, "Log in")
        self.assertNotContains(response, "Sign up")

    def test_navigation_shows_login_links_and_logout_is_post_only(self):
        user = get_user_model().objects.create_user(
            username="neighbor",
            password="Blue-Horse-Tree-2026!",
        )
        response = self.client.get(reverse("forum:dashboard"))
        self.assertContains(response, "Log in")
        self.assertContains(response, "Sign up")
        self.assertNotContains(response, "Sign out")

        response = self.client.post(
            reverse("login"),
            {"username": "neighbor", "password": "Blue-Horse-Tree-2026!"},
        )
        self.assertRedirects(response, reverse("forum:dashboard"))
        self.assertEqual(
            str(self.client.session["_auth_user_id"]), str(user.pk)
        )
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, reverse("forum:dashboard"))
        response = self.client.get(reverse("forum:dashboard"))
        self.assertContains(response, "Log in")
        self.assertNotContains(response, "Sign out")

    def test_profile_displays_members_threads_and_comments(self):
        member = get_user_model().objects.create_user(
            username="profile-member",
            password="test-password",
        )
        category = Category.objects.create(name="Community")
        thread = Thread.objects.create(
            category=category,
            author=member,
            title="Member thread",
            content="A profile activity test.",
        )
        Comment.objects.create(
            thread=thread,
            author=member,
            content="A profile comment.",
        )

        response = self.client.get(
            reverse("forum:profile", args=[member.username])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "profile-member")
        self.assertEqual(
            response.content.decode().count('aria-label="Member activity"'), 1
        )
        self.assertContains(
            response,
            f'href="{reverse("forum:profile-threads", args=[member.username])}"',
        )
        self.assertContains(
            response,
            f'href="{reverse("forum:profile-comments", args=[member.username])}"',
        )
        self.assertNotContains(response, "Member thread")
        self.assertNotContains(response, "A profile comment.")

        threads_response = self.client.get(
            reverse("forum:profile-threads", args=[member.username])
        )
        self.assertTemplateUsed(
            threads_response, "forum_events/profile_activity.html"
        )
        self.assertContains(threads_response, "Member thread")
        self.assertContains(threads_response, 'id="member-threads"')
        self.assertNotContains(threads_response, "A profile comment.")
        self.assertContains(threads_response, "Back to profile")
        self.assertNotContains(threads_response, "Member since")
        self.assertNotContains(threads_response, "No profile picture uploaded.")
        self.assertEqual(
            threads_response.content.decode().count(
                'aria-label="Member activity"'
            ),
            1,
        )

        comments_response = self.client.get(
            reverse("forum:profile-comments", args=[member.username])
        )
        self.assertTemplateUsed(
            comments_response, "forum_events/profile_activity.html"
        )
        self.assertContains(comments_response, "A profile comment.")
        self.assertContains(comments_response, 'id="member-comments"')
        self.assertContains(comments_response, "Back to profile")
        self.assertContains(
            comments_response,
            f'href="{reverse("forum:thread-detail", args=[thread.pk])}"',
        )
        self.assertNotContains(comments_response, "A profile activity test.")
        self.assertNotContains(comments_response, "Member since")
        self.assertNotContains(
            comments_response, "No profile picture uploaded."
        )
        self.assertEqual(
            comments_response.content.decode().count(
                'aria-label="Member activity"'
            ),
            1,
        )

    def test_only_superusers_can_access_django_admin(self):
        staff_user = get_user_model().objects.create_user(
            username="moderator",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(staff_user)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 302)
        self.assertNotContains(
            self.client.get(reverse("forum:dashboard")), "Admin"
        )

        admin_user = get_user_model().objects.create_superuser(
            username="siteadmin",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Site administration")


class ProfileImageTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(self.media_directory.cleanup)
        self.addCleanup(media_settings.disable)

    def image_upload(self, name="avatar.png"):
        image_bytes = BytesIO()
        Image.new("RGB", (4, 4), color="blue").save(image_bytes, format="PNG")
        return SimpleUploadedFile(
            name, image_bytes.getvalue(), content_type="image/png"
        )

    def test_account_profile_editor_exposes_image_crop_controls(self):
        member = get_user_model().objects.create_user(
            username="crop-controls-member",
            password="test-password",
        )
        self.client.force_login(member)

        response = self.client.get(reverse("accounts:profile-edit"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-profile-image-form")
        self.assertContains(response, "data-profile-crop-stage")
        self.assertContains(response, "data-profile-crop-zoom")
        self.assertContains(response, "profile_image_cropper.js")

    def test_member_can_upload_and_view_profile_image(self):
        member = get_user_model().objects.create_user(
            username="picture-member",
            password="test-password",
        )
        self.client.force_login(member)

        edit_url = reverse("forum:profile-edit", args=[member.username])
        edit_page = self.client.get(edit_url)
        self.assertContains(edit_page, "data-profile-image-form")
        self.assertContains(edit_page, "data-profile-crop-stage")
        self.assertContains(edit_page, "data-profile-crop-zoom")

        response = self.client.post(
            edit_url,
            {"image": self.image_upload()},
        )

        self.assertRedirects(
            response, reverse("forum:profile", args=[member.username])
        )
        profile = MemberProfile.objects.get(user=member)
        self.assertTrue(profile.image)
        self.assertTrue(profile.image.storage.exists(profile.image.name))
        response = self.client.get(
            reverse("forum:profile", args=[member.username])
        )
        self.assertContains(response, profile.image.url)
        self.assertContains(response, 'class="profile-picture avatar-image"')

        category = Category.objects.create(name="Avatar test")
        Thread.objects.create(
            category=category,
            author=member,
            title="Thread with profile picture",
            content="This thread should show the selected avatar.",
        )
        thread = Thread.objects.get(title="Thread with profile picture")
        Comment.objects.create(
            thread=thread,
            author=member,
            content="Comment with the selected avatar.",
        )
        member_without_image = get_user_model().objects.create_user(
            username="no-picture-member",
            password="test-password",
        )
        Thread.objects.create(
            category=category,
            author=member_without_image,
            title="Thread with default picture",
            content="This thread should show the default avatar.",
        )
        dashboard = self.client.get(reverse("forum:dashboard"))
        self.assertContains(dashboard, profile.image.url)
        self.assertContains(
            dashboard, 'class="thread-avatar-content avatar-image"'
        )
        self.assertContains(
            dashboard, 'class="thread-avatar-content avatar-placeholder"'
        )
        thread_detail = self.client.get(
            reverse("forum:thread-detail", args=[thread.pk])
        )
        self.assertContains(
            thread_detail, 'class="thread-detail-avatar avatar-image"'
        )
        self.assertContains(
            thread_detail, 'class="forum-comment-avatar avatar-image"'
        )
        self.assertContains(thread_detail, profile.image.url)

        original_image_name = profile.image.name
        response = self.client.post(
            edit_url,
            {"image": self.image_upload(name="replacement-avatar.png")},
        )
        self.assertRedirects(
            response, reverse("forum:profile", args=[member.username])
        )
        profile.refresh_from_db()
        self.assertNotEqual(profile.image.name, original_image_name)
        self.assertContains(
            self.client.get(reverse("forum:profile", args=[member.username])),
            profile.image.url,
        )

    def test_profile_image_upload_rejects_non_images_and_other_profiles(self):
        member = get_user_model().objects.create_user(
            username="picture-member",
            password="test-password",
        )
        other_member = get_user_model().objects.create_user(
            username="other-member",
            password="test-password",
        )
        self.client.force_login(member)

        response = self.client.post(
            reverse("forum:profile-edit", args=[member.username]),
            {
                "image": SimpleUploadedFile(
                    "not-an-image.png", b"invalid image data", content_type="image/png"
                )
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MemberProfile.objects.get(user=member).image)
        self.assertEqual(
            self.client.get(
                reverse("forum:profile-edit", args=[other_member.username])
            ).status_code,
            404,
        )
