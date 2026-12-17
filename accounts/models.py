from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from . import crypto


class UserProfile(models.Model):
    THEMES = [("system", "Match system"), ("light", "Light"), ("dark", "Dark")]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    company_name = models.CharField(max_length=120, blank=True)
    job_title = models.CharField(max_length=120, blank=True)
    timezone = models.CharField(max_length=64, blank=True, default="UTC")
    theme = models.CharField(max_length=10, choices=THEMES, default="system")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profile<{self.user.username}>"


@receiver(post_save, sender=User)
def create_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)


class IntegrationConfiguration(models.Model):
    PROVIDERS = [("groq", "AI writer (Groq)"), ("tavily", "Web search (Tavily)")]
    STATUS = [("unconfigured", "Not configured"), ("connected", "Connected"), ("failed", "Validation failed")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="integrations")
    provider = models.CharField(max_length=20, choices=PROVIDERS)
    api_key_encrypted = models.TextField(blank=True)
    model_name = models.CharField(max_length=80, blank=True)
    enabled = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=STATUS, default="unconfigured")
    status_message = models.CharField(max_length=300, blank=True)
    last_validated_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "provider"], name="uniq_user_provider")]

    def set_key(self, raw: str):
        self.api_key_encrypted = crypto.encrypt(raw.strip())

    def get_key(self) -> str:
        return crypto.decrypt(self.api_key_encrypted)

    @property
    def masked_key(self):
        return crypto.mask(self.get_key())


class UserNotification(models.Model):
    LEVELS = [("info", "Info"), ("success", "Success"), ("warning", "Warning"), ("error", "Error")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    level = models.CharField(max_length=10, choices=LEVELS, default="info")
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=400, blank=True)
    url = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read", "-created_at"])]


def notify(user, title, message="", level="info", url=""):
    return UserNotification.objects.create(user=user, title=title[:160], message=message[:400], level=level, url=url[:300])
