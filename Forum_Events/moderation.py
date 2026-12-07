import re
from datetime import datetime, timedelta

from django.db.models import Count, F, Q
from django.utils import timezone

from .models import (
    Category,
    DetectedEventCandidate,
    ModerationRule,
    ModerationStatus,
    Thread,
)


EVENT_CUES = (
    "meeting",
    "workshop",
    "assembly",
    "cleanup",
    "clean-up",
    "event",
    "festival",
    "concert",
    "réunion",
    "reunion",
    "atelier",
    "assemblée",
    "assemblee",
    "nettoyage",
    "événement",
    "evenement",
    "rencontre",
    "fête",
    "fete",
    "اجتماع",
    "ورشة",
    "حملة تنظيف",
    "فعالية",
    "ندوة",
    "لقاء",
)

MONTHS = {
    "janvier": 1,
    "january": 1,
    "février": 2,
    "fevrier": 2,
    "february": 2,
    "mars": 3,
    "march": 3,
    "avril": 4,
    "april": 4,
    "mai": 5,
    "may": 5,
    "juin": 6,
    "june": 6,
    "juillet": 7,
    "july": 7,
    "août": 8,
    "aout": 8,
    "august": 8,
    "septembre": 9,
    "september": 9,
    "octobre": 10,
    "october": 10,
    "novembre": 11,
    "november": 11,
    "décembre": 12,
    "decembre": 12,
    "december": 12,
}

DATE_PATTERN = re.compile(
    r"\b(?P<date>"
    r"\d{4}-\d{1,2}-\d{1,2}(?:[ T]\d{1,2}:\d{2})?"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}(?:\s+\d{1,2}:\d{2})?"
    r"|\d{1,2}\s+[a-zà-ÿ]+\s+\d{4}(?:\s+\d{1,2}:\d{2})?"
    r")\b",
    re.IGNORECASE,
)


def scan_local_rules(text):
    normalized_text = text.casefold()
    matches = [
        rule
        for rule in ModerationRule.objects.filter(is_active=True)
        if re.search(
            rf"(?<!\w){re.escape(rule.phrase.casefold())}(?!\w)",
            normalized_text,
        )
    ]
    return [rule.reason or f"Matched rule: {rule.phrase}" for rule in matches]


def looks_like_gibberish(text):
    letters = re.findall(r"[^\W\d_]", text, re.UNICODE)
    if not letters or any(not letter.isascii() for letter in letters):
        return False
    words = re.findall(r"[a-z]+", text.casefold())
    if not 1 <= len(words) <= 2:
        return False
    for word in words:
        if len(word) < 7:
            continue
        vowel_ratio = sum(letter in "aeiou" for letter in word) / len(word)
        longest_consonant_run = max(
            (len(run) for run in re.findall(r"[^aeiou]+", word)),
            default=0,
        )
        if vowel_ratio < 0.2 and longest_consonant_run <= 4:
            return True
    return False


def apply_local_moderation(content):
    was_hidden = content.moderation_status == ModerationStatus.HIDDEN
    previous_reason = content.moderation_reason
    text = " ".join(
        part
        for part in (getattr(content, "title", ""), content.content)
        if part
    )
    reasons = scan_local_rules(text)
    if not reasons and looks_like_gibberish(text):
        reasons.append("Likely gibberish or random typing.")
    if was_hidden:
        content.moderation_status = ModerationStatus.HIDDEN
        content.moderation_reason = "\n".join(
            reason for reason in (previous_reason, *reasons) if reason
        )
    else:
        content.moderation_status = (
            ModerationStatus.FLAGGED if reasons else ModerationStatus.APPROVED
        )
        content.moderation_reason = "\n".join(reasons)
    content.save(update_fields=["moderation_status", "moderation_reason", "updated_at"])
    return reasons


def _parse_detected_date(value):
    formats = (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y",
        "%d-%m-%Y",
    )
    for date_format in formats:
        try:
            parsed = datetime.strptime(value, date_format)
            return timezone.make_aware(parsed, timezone.get_current_timezone())
        except ValueError:
            continue

    match = re.fullmatch(
        r"(?P<day>\d{1,2})\s+(?P<month>[a-zà-ÿ]+)\s+(?P<year>\d{4})"
        r"(?:\s+(?P<hour>\d{1,2}):(?P<minute>\d{2}))?",
        value,
        re.IGNORECASE,
    )
    if not match:
        return None
    month = MONTHS.get(match.group("month").casefold())
    if month is None:
        return None
    try:
        parsed = datetime(
            int(match.group("year")),
            month,
            int(match.group("day")),
            int(match.group("hour") or 0),
            int(match.group("minute") or 0),
        )
    except ValueError:
        return None
    return timezone.make_aware(parsed, timezone.get_current_timezone())


def detect_event_candidate(thread, text, source_comment=None):
    if thread.kind != Thread.Kind.DISCUSSION:
        return None

    normalized_text = text.casefold()
    if not any(cue in normalized_text for cue in EVENT_CUES):
        return None

    date_match = DATE_PATTERN.search(text)
    if not date_match:
        return None

    date_text = date_match.group("date").strip()
    location_match = re.search(
        r"(?:\b(?:at|in|location|à|au|aux|chez)\s+)(?!\d)([^,.;\n]{3,80})",
        text,
        re.IGNORECASE,
    )
    location_hint = location_match.group(1).strip() if location_match else ""
    detected_start = _parse_detected_date(date_text)
    candidate, _ = DetectedEventCandidate.objects.get_or_create(
        source_thread=thread,
        date_text=date_text,
        defaults={
            "source_comment": source_comment,
            "suggested_title": thread.title,
            "detected_start": detected_start,
            "location_hint": location_hint,
            "confidence": "0.85" if detected_start else "0.60",
        },
    )
    return candidate


def trending_categories(days=7, limit=5):
    cutoff = timezone.now() - timedelta(days=days)
    visible_statuses = (ModerationStatus.APPROVED, ModerationStatus.FLAGGED)
    return (
        Category.objects.exclude(name__iexact="Events")
        .annotate(
            recent_threads=Count(
                "threads",
                filter=Q(
                    threads__kind=Thread.Kind.DISCUSSION,
                    threads__created_at__gte=cutoff,
                    threads__moderation_status__in=visible_statuses,
                ),
                distinct=True,
            ),
            recent_comments=Count(
                "threads__comments",
                filter=Q(
                    threads__kind=Thread.Kind.DISCUSSION,
                    threads__comments__created_at__gte=cutoff,
                    threads__moderation_status__in=visible_statuses,
                    threads__comments__moderation_status__in=visible_statuses,
                ),
                distinct=True,
            ),
            recent_thread_likes=Count(
                "threads__likes",
                filter=Q(
                    threads__kind=Thread.Kind.DISCUSSION,
                    threads__moderation_status__in=visible_statuses,
                    threads__likes__created_at__gte=cutoff,
                ),
                distinct=True,
            ),
            recent_comment_likes=Count(
                "threads__comments__likes",
                filter=Q(
                    threads__kind=Thread.Kind.DISCUSSION,
                    threads__moderation_status__in=visible_statuses,
                    threads__comments__moderation_status__in=visible_statuses,
                    threads__comments__likes__created_at__gte=cutoff,
                ),
                distinct=True,
            ),
        )
        .annotate(
            trending_score=(
                F("recent_comments") * 3
                + F("recent_threads") * 2
                + F("recent_thread_likes")
                + F("recent_comment_likes")
            )
        )
        .filter(trending_score__gt=0)
        .order_by("-trending_score", "name")[:limit]
    )
