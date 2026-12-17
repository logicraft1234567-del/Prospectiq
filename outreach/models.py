from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class OutreachDraft(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        LINKEDIN = "linkedin", "LinkedIn message"
        INTRO = "intro", "Short intro"
        FOLLOWUP = "followup", "Follow-up"

    class Tone(models.TextChoices):
        PROFESSIONAL = "professional", "Professional"
        FRIENDLY = "friendly", "Friendly"
        DIRECT = "direct", "Direct"
        CONSULTATIVE = "consultative", "Consultative"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        SENT = "sent", "Marked as sent"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="drafts")
    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="drafts")
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.EMAIL)
    tone = models.CharField(max_length=14, choices=Tone.choices, default=Tone.PROFESSIONAL)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    rationale = models.TextField(blank=True)  # why this message is relevant
    references = models.JSONField(default=list)  # ids of ResearchFinding rows the draft relies on
    generated_by = models.CharField(max_length=10, default="manual")  # ai|template|manual
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveSmallIntegerField(default=1)
    approved_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "status"]), models.Index(fields=["user", "-created_at"])]


class DraftRevision(models.Model):
    """Message history: every save of a draft body keeps the previous text."""
    draft = models.ForeignKey(OutreachDraft, on_delete=models.CASCADE, related_name="revisions")
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    note = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
