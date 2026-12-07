import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from Forum_Events.ai_moderation import moderate_forum_content
from Forum_Events.models import Comment, ModerationStatus, Thread


class Command(BaseCommand):
    help = "Scan previously approved forum discussions and comments for moderation."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--batch-size", type=int, default=50)
        parser.add_argument(
            "--delay",
            type=float,
            default=5.0,
            help="Seconds to wait between Groq requests (default: 5).",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        batch_size = options["batch_size"]
        delay = options["delay"]
        if limit < 1:
            raise CommandError("--limit must be at least 1.")
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")
        if delay < 0:
            raise CommandError("--delay cannot be negative.")
        if not settings.FORUM_AI_MODERATION_ENABLED:
            raise CommandError(
                "Enable FORUM_AI_MODERATION_ENABLED before scanning existing content."
            )
        if not settings.GROQ_API_KEY:
            raise CommandError("Set GROQ_API_KEY before scanning existing content.")

        scanned = 0
        flagged = 0
        assessed = 0
        failed = 0
        has_requested_ai = False
        for model in (Thread, Comment):
            remaining = limit - scanned
            if remaining <= 0:
                break
            queryset = model.objects.filter(
                moderation_status=ModerationStatus.APPROVED,
                ai_moderation_suggestion={},
            ).order_by("pk")[:remaining]
            for content in queryset.iterator(chunk_size=batch_size):
                if has_requested_ai and delay:
                    time.sleep(delay)
                moderate_forum_content(content)
                scanned += 1
                has_requested_ai = True
                if content.moderation_status == ModerationStatus.FLAGGED:
                    flagged += 1
                if content.ai_moderation_suggestion:
                    assessed += 1
                elif content.moderation_status == ModerationStatus.APPROVED:
                    failed += 1
                if scanned % batch_size == 0:
                    self.stdout.write(
                        f"Scanned {scanned}; {assessed} AI assessments completed; "
                        f"{flagged} flagged; {failed} AI requests failed."
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Finished: scanned {scanned}; {assessed} AI assessments completed; "
                f"{flagged} flagged; {failed} AI requests failed."
            )
        )
