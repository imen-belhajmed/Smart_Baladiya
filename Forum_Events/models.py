import os
import re
from urllib.parse import parse_qs, urlsplit

from PIL import Image, UnidentifiedImageError
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


MAX_MEDIA_SIZE = 25 * 1024 * 1024
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov"}


def validate_upload_size(upload):
    if upload.size > MAX_MEDIA_SIZE:
        raise ValidationError("Each media file must be 25 MB or smaller.")


def get_video_embed_url(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as error:
        raise ValidationError("Use a secure HTTPS video link.") from error
    if parsed.scheme != "https" or parsed.username or parsed.password or port not in (None, 443):
        raise ValidationError("Use a secure HTTPS video link.")

    video_id = ""
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        else:
            match = re.fullmatch(r"/(?:embed|shorts|live)/([A-Za-z0-9_-]{11})/?", parsed.path)
            if match:
                video_id = match.group(1)
        if video_id:
            return f"https://www.youtube-nocookie.com/embed/{video_id}"
    elif host == "youtu.be":
        match = re.fullmatch(r"/([A-Za-z0-9_-]{11})/?", parsed.path)
        if match:
            return f"https://www.youtube-nocookie.com/embed/{match.group(1)}"
    elif host in {"vimeo.com", "www.vimeo.com"}:
        match = re.fullmatch(r"/(?:video/)?([0-9]+)/?", parsed.path)
        if match:
            return f"https://player.vimeo.com/video/{match.group(1)}"

    raise ValidationError("Use a valid YouTube or Vimeo video link.")


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    allow_discussions = models.BooleanField(default=True)
    allow_events = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class ModerationStatus(models.TextChoices):
    APPROVED = "approved", "Approved"
    FLAGGED = "flagged", "Flagged for review"
    HIDDEN = "hidden", "Hidden"


class ModeratedContent(models.Model):
    moderation_status = models.CharField(
        max_length=12,
        choices=ModerationStatus.choices,
        default=ModerationStatus.APPROVED,
    )
    moderation_reason = models.TextField(blank=True)
    ai_moderation_suggestion = models.JSONField(default=dict, blank=True)

    class Meta:
        abstract = True


class Thread(ModeratedContent, models.Model):
    class Kind(models.TextChoices):
        DISCUSSION = "discussion", "Discussion"
        EVENT = "event", "Event"

    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="threads"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_threads",
        null=True,
        blank=True,
    )
    title = models.CharField(max_length=200)
    content = models.TextField()
    kind = models.CharField(
        max_length=20, choices=Kind.choices, default=Kind.DISCUSSION
    )
    event_start = models.DateTimeField(null=True, blank=True)
    event_end = models.DateTimeField(null=True, blank=True)
    location = models.CharField(max_length=255, blank=True)
    header_image = models.ImageField(
        upload_to="forum_events/headers/%Y/%m/",
        blank=True,
        null=True,
        validators=[validate_upload_size],
    )
    is_locked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        errors = {}
        if self.category_id:
            if self.kind == self.Kind.DISCUSSION and not self.category.allow_discussions:
                errors["category"] = "This category does not allow discussions."
            elif self.kind == self.Kind.EVENT and not self.category.allow_events:
                errors["category"] = "This category does not allow events."

        if self.kind == self.Kind.EVENT:
            if not self.event_start:
                errors["event_start"] = "Events need a start date and time."
            if not self.event_end:
                errors["event_end"] = "Events need an end date and time."
            if self.event_start and self.event_end and self.event_end < self.event_start:
                errors["event_end"] = "The event end must be after its start."
        elif self.event_start or self.event_end or self.location or self.header_image:
            errors["kind"] = "Only events can have event dates, a location, or a header image."

        if errors:
            raise ValidationError(errors)


class ThreadMedia(models.Model):
    class Kind(models.TextChoices):
        IMAGE = "image", "Image or GIF"
        VIDEO = "video", "Video"

    thread = models.ForeignKey(
        Thread, on_delete=models.CASCADE, related_name="media"
    )
    position = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    file = models.FileField(
        upload_to="forum_events/media/%Y/%m/",
        blank=True,
        null=True,
        validators=[validate_upload_size],
    )
    external_url = models.URLField(blank=True)
    caption = models.CharField(max_length=200, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_media",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at"]
        verbose_name = "Thread media"
        verbose_name_plural = "Thread media"

    def __str__(self):
        return self.caption or f"{self.get_kind_display()} for {self.thread}"

    @classmethod
    def kind_for_filename(cls, filename):
        extension = os.path.splitext(filename)[1].lower()
        if extension in IMAGE_EXTENSIONS:
            return cls.Kind.IMAGE
        if extension in VIDEO_EXTENSIONS:
            return cls.Kind.VIDEO
        return ""

    def clean(self):
        errors = {}
        has_file = bool(self.file)
        has_url = bool(self.external_url)
        if has_file == has_url:
            errors["file"] = "Provide exactly one uploaded file or video link."

        if has_url:
            if self.kind != self.Kind.VIDEO:
                errors["external_url"] = "Only videos can use an external link."
            else:
                try:
                    get_video_embed_url(self.external_url)
                except ValidationError as error:
                    errors["external_url"] = error

        if has_file:
            extension = os.path.splitext(self.file.name)[1].lower()
            if self.kind == self.Kind.IMAGE:
                if extension not in IMAGE_EXTENSIONS:
                    errors["file"] = "Use a JPG, PNG, GIF, or WEBP image."
                else:
                    try:
                        self.file.seek(0)
                        with Image.open(self.file) as image:
                            expected_formats = {
                                ".jpg": "JPEG",
                                ".jpeg": "JPEG",
                                ".png": "PNG",
                                ".gif": "GIF",
                                ".webp": "WEBP",
                            }
                            if image.format != expected_formats[extension]:
                                errors["file"] = "The image format does not match its file extension."
                            image.verify()
                    except (OSError, UnidentifiedImageError, ValueError):
                        errors["file"] = "The uploaded image is invalid."
                    finally:
                        self.file.seek(0)
            elif extension not in VIDEO_EXTENSIONS:
                errors["file"] = "Use an MP4, WEBM, or MOV video."
            else:
                try:
                    self.file.seek(0)
                    signature = self.file.read(12)
                    valid_video = (
                        signature.startswith(b"\x1a\x45\xdf\xa3")
                        if extension == ".webm"
                        else len(signature) >= 8 and signature[4:8] == b"ftyp"
                    )
                    if not valid_video:
                        errors["file"] = "The uploaded video is invalid."
                finally:
                    self.file.seek(0)

        if errors:
            raise ValidationError(errors)

    @property
    def embed_url(self):
        if self.external_url and self.kind == self.Kind.VIDEO:
            try:
                return get_video_embed_url(self.external_url)
            except ValidationError:
                return ""
        return ""

    @property
    def file_content_type(self):
        extension = os.path.splitext(self.file.name)[1].lower() if self.file else ""
        return {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".mov": "video/quicktime",
        }.get(extension, "")


class Comment(ModeratedContent, models.Model):
    thread = models.ForeignKey(
        Thread, on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_comments",
        null=True,
        blank=True,
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        related_name="replies",
        null=True,
        blank=True,
    )
    is_locked = models.BooleanField(default=False)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Comment on {self.thread}"

    def clean(self):
        errors = {}
        if self.parent_id and self.thread_id and self.parent.thread_id != self.thread_id:
            errors["parent"] = "A reply must belong to the same discussion as its parent."
        if self.parent_id and self.parent.parent_id:
            errors["parent"] = "Replies can only be one level deep."
        if errors:
            raise ValidationError(errors)


class ForumLike(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="forum_likes",
    )
    thread = models.ForeignKey(
        Thread,
        on_delete=models.CASCADE,
        related_name="likes",
        null=True,
        blank=True,
    )
    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="likes",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(thread__isnull=False, comment__isnull=True)
                    | Q(thread__isnull=True, comment__isnull=False)
                ),
                name="forum_like_exactly_one_target",
            ),
            models.UniqueConstraint(
                fields=["user", "thread"],
                condition=Q(thread__isnull=False),
                name="forum_unique_thread_like",
            ),
            models.UniqueConstraint(
                fields=["user", "comment"],
                condition=Q(comment__isnull=False),
                name="forum_unique_comment_like",
            ),
        ]


class ContentReport(models.Model):
    class Reason(models.TextChoices):
        SPAM = "spam", "Spam"
        HARASSMENT = "harassment", "Harassment"
        HATEFUL = "hateful", "Hateful content"
        MISINFORMATION = "misinformation", "Misleading information"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        REVIEWED = "reviewed", "Reviewed"
        DISMISSED = "dismissed", "Dismissed"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_reports",
        null=True,
        blank=True,
    )
    thread = models.ForeignKey(
        Thread,
        on_delete=models.CASCADE,
        related_name="reports",
        null=True,
        blank=True,
    )
    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="reports",
        null=True,
        blank=True,
    )
    reason = models.CharField(max_length=20, choices=Reason.choices)
    details = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.OPEN
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(thread__isnull=False, comment__isnull=True)
                    | Q(thread__isnull=True, comment__isnull=False)
                ),
                name="forum_report_exactly_one_target",
            ),
            models.UniqueConstraint(
                fields=["reporter", "thread"],
                condition=Q(thread__isnull=False, comment__isnull=True),
                name="forum_unique_thread_reporter",
            ),
            models.UniqueConstraint(
                fields=["reporter", "comment"],
                condition=Q(comment__isnull=False, thread__isnull=True),
                name="forum_unique_comment_reporter",
            ),
        ]

    def clean(self):
        if bool(self.thread_id) == bool(self.comment_id):
            raise ValidationError("A report must target exactly one thread or comment.")

    def __str__(self):
        return f"{self.get_reason_display()} report"


class ForumSanction(models.Model):
    class Kind(models.TextChoices):
        WARNING = "warning", "Warning"
        BAN = "ban", "Forum ban"

    class Scope(models.TextChoices):
        THREADS = "threads", "Cannot start discussions; comments allowed"
        FORUM = "forum", "Cannot post discussions or comments"
        ACCOUNT = "account", "Account locked; sign-in blocked"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="forum_sanctions",
    )
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="issued_forum_sanctions",
        null=True,
        blank=True,
    )
    kind = models.CharField(max_length=12, choices=Kind.choices)
    scope = models.CharField(
        max_length=12,
        choices=Scope.choices,
        default=Scope.FORUM,
    )
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="revoked_forum_sanctions",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_active(self):
        return self.revoked_at is None and (
            self.expires_at is None or self.expires_at > timezone.now()
        )

    def __str__(self):
        return f"{self.get_kind_display()} for {self.user}"


class ModerationAction(models.Model):
    class Kind(models.TextChoices):
        APPROVE = "approve", "Approve"
        EDIT = "edit", "Edit"
        HIDE = "hide", "Hide"
        RESTORE = "restore", "Restore"
        DELETE = "delete", "Delete"
        LOCK = "lock", "Lock thread"
        UNLOCK = "unlock", "Unlock thread"
        WARN = "warn", "Warn member"
        BAN = "ban", "Ban member"
        UNBAN = "unban", "Remove forum ban"
        DISMISS_REPORT = "dismiss_report", "Dismiss report"
        REVIEW_REPORT = "review_report", "Review report"
        REVOKE_SANCTION = "revoke_sanction", "Revoke sanction"
        PROMOTE_EVENT = "promote_event", "Promote event suggestion"
        DISMISS_EVENT = "dismiss_event", "Dismiss event suggestion"
        ADD_NOTE = "add_note", "Add private note"

    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_moderation_actions",
        null=True,
        blank=True,
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_moderation_received",
        null=True,
        blank=True,
    )
    thread = models.ForeignKey(
        Thread,
        on_delete=models.SET_NULL,
        related_name="moderation_actions",
        null=True,
        blank=True,
    )
    comment = models.ForeignKey(
        Comment,
        on_delete=models.SET_NULL,
        related_name="moderation_actions",
        null=True,
        blank=True,
    )
    report = models.ForeignKey(
        ContentReport,
        on_delete=models.SET_NULL,
        related_name="moderation_actions",
        null=True,
        blank=True,
    )
    sanction = models.ForeignKey(
        ForumSanction,
        on_delete=models.SET_NULL,
        related_name="moderation_actions",
        null=True,
        blank=True,
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    reason = models.TextField(blank=True)
    content_snapshot = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} at {self.created_at:%Y-%m-%d %H:%M}"


class ModerationRule(models.Model):
    phrase = models.CharField(max_length=120, unique=True)
    reason = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["phrase"]

    def __str__(self):
        return self.phrase


class ModerationNote(models.Model):
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="forum_moderation_notes",
        null=True,
        blank=True,
    )
    thread = models.ForeignKey(
        Thread,
        on_delete=models.CASCADE,
        related_name="moderation_notes",
        null=True,
        blank=True,
    )
    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="moderation_notes",
        null=True,
        blank=True,
    )
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(thread__isnull=False, comment__isnull=True)
                    | Q(thread__isnull=True, comment__isnull=False)
                ),
                name="forum_note_exactly_one_target",
            )
        ]

    def clean(self):
        if bool(self.thread_id) == bool(self.comment_id):
            raise ValidationError("A note must target exactly one thread or comment.")


class DetectedEventCandidate(models.Model):
    class Status(models.TextChoices):
        SUGGESTED = "suggested", "Suggested"
        PROMOTED = "promoted", "Promoted"
        DISMISSED = "dismissed", "Dismissed"

    source_thread = models.ForeignKey(
        Thread,
        on_delete=models.CASCADE,
        related_name="event_candidates",
    )
    source_comment = models.ForeignKey(
        Comment,
        on_delete=models.SET_NULL,
        related_name="event_candidates",
        null=True,
        blank=True,
    )
    promoted_thread = models.ForeignKey(
        Thread,
        on_delete=models.SET_NULL,
        related_name="promoted_event_candidates",
        null=True,
        blank=True,
    )
    suggested_title = models.CharField(max_length=200)
    date_text = models.CharField(max_length=120, blank=True)
    detected_start = models.DateTimeField(null=True, blank=True)
    location_hint = models.CharField(max_length=255, blank=True)
    confidence = models.DecimalField(max_digits=3, decimal_places=2, default=0.50)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.SUGGESTED
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["detected_start", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_thread", "date_text"],
                name="forum_unique_event_candidate_date",
            )
        ]

    def __str__(self):
        return self.suggested_title

class MemberProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="member_profile",
    )
    image = models.ImageField(upload_to="profile_images/", blank=True)

    def __str__(self):
        return f"Profile for {self.user}"
