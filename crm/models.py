from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .utils import name_key, normalize_domain, split_terms

DEFAULT_WEIGHTS = {"industry": 25, "business_model": 20, "characteristics": 15,
                   "problem": 20, "evidence": 10, "geography": 10}
WEIGHT_LABELS = {"industry": "Industry fit", "business_model": "Business model fit",
                 "characteristics": "Company characteristics", "problem": "Problem relevance",
                 "evidence": "Available evidence", "geography": "Geographic fit"}


def default_weights():
    return dict(DEFAULT_WEIGHTS)


class ICPProfile(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="icps")
    name = models.CharField("Profile name", max_length=120)
    business_name = models.CharField(max_length=160)
    offering = models.TextField("Product or service offered")
    industry = models.CharField("Your industry", max_length=120, blank=True)
    target_industries = models.TextField(blank=True, help_text="Comma or line separated")
    business_size = models.CharField(max_length=120, blank=True)
    company_stage = models.CharField(max_length=120, blank=True)
    geographic_market = models.CharField(max_length=200, blank=True)
    customer_type = models.CharField("Target customer type", max_length=120, blank=True)
    decision_maker_roles = models.TextField(blank=True)
    revenue_range = models.CharField(max_length=120, blank=True)
    problems_solved = models.TextField(blank=True)
    pain_points = models.TextField(blank=True)
    preferred_characteristics = models.TextField(blank=True)
    excluded_industries = models.TextField(blank=True)
    excluded_company_types = models.TextField(blank=True)
    keywords = models.TextField(blank=True)
    additional_instructions = models.TextField(blank=True)
    weights = models.JSONField(default=default_weights)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "-updated_at"]
        indexes = [models.Index(fields=["user", "-updated_at"])]

    def __str__(self):
        return self.name

    def terms(self, field):
        return split_terms(getattr(self, field))

    def normalized_weights(self):
        w = {k: float(self.weights.get(k, v)) for k, v in DEFAULT_WEIGHTS.items()}
        total = sum(w.values()) or 1
        return {k: v / total for k, v in w.items()}

    def summary_for_prompt(self):
        fields = ["business_name", "offering", "industry", "target_industries", "business_size", "company_stage",
                  "geographic_market", "customer_type", "decision_maker_roles", "problems_solved", "pain_points",
                  "preferred_characteristics", "excluded_industries", "excluded_company_types", "keywords",
                  "additional_instructions"]
        return {f: getattr(self, f) for f in fields if getattr(self, f)}


class ProspectTag(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=40)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="uniq_user_tag")]
        ordering = ["name"]

    def __str__(self):
        return self.name


class Prospect(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        RESEARCHING = "researching", "Being researched"
        QUALIFIED = "qualified", "Good fit"
        REVIEW = "review", "Needs your review"
        CONTACTED = "contacted", "Contacted"
        RESPONDED = "responded", "Replied"
        CONVERTED = "converted", "Won"
        DISQUALIFIED = "disqualified", "Not a fit"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    class Source(models.TextChoices):
        WEB = "web", "Web research"
        WEBSITE = "website", "Website research"
        CSV = "csv", "CSV import"
        MANUAL = "manual", "Manual entry"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="prospects")
    icp = models.ForeignKey(ICPProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name="prospects")
    name = models.CharField(max_length=200)
    name_key = models.CharField(max_length=200, blank=True, editable=False)
    website = models.URLField(max_length=500, blank=True)
    domain = models.CharField(max_length=255, blank=True, db_index=True)
    industry = models.CharField(max_length=160, blank=True)
    location = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    employee_range = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    source_url = models.URLField(max_length=700, blank=True)
    discovered_at = models.DateTimeField(default=timezone.now)
    status_changed_at = models.DateTimeField(default=timezone.now)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    score_label = models.CharField(max_length=20, blank=True)
    research_state = models.CharField(max_length=12, default="none")  # none|queued|running|done|failed
    last_researched_at = models.DateTimeField(null=True, blank=True)
    tags = models.ManyToManyField(ProspectTag, blank=True, related_name="prospects")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "domain"], condition=~Q(domain=""), name="uniq_user_domain"),
        ]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["user", "name_key"]),
            models.Index(fields=["user", "-score"]),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name_key = name_key(self.name)
        if self.website and not self.domain:
            self.domain = normalize_domain(self.website)
        super().save(*args, **kwargs)

    @property
    def score_band(self):
        if self.score is None:
            return "unscored"
        return "high" if self.score >= 70 else "medium" if self.score >= 50 else "low"

    def set_status(self, new_status, user=None, note=""):
        if new_status == self.status or new_status not in self.Status.values:
            return False
        old = self.status
        self.status = new_status
        self.status_changed_at = timezone.now()
        self.save(update_fields=["status", "status_changed_at", "updated_at"])
        log(self.user, "status_changed", f"{self.name}: {old} → {new_status}", self)
        return True


class ProspectContact(models.Model):
    VERIFICATION = [("listed", "Listed publicly on source page"), ("unverified", "Unverified")]
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=160, blank=True)
    role = models.CharField(max_length=160, blank=True)
    department = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=60, blank=True)
    linkedin_url = models.URLField(max_length=500, blank=True)
    contact_page_url = models.URLField(max_length=500, blank=True)
    source_url = models.URLField(max_length=700, blank=True)
    verification = models.CharField(max_length=12, choices=VERIFICATION, default="unverified")
    notes = models.CharField(max_length=300, blank=True)
    found_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-found_at"]


class ProspectNote(models.Model):
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="notes")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class FollowUp(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="followups")
    prospect = models.ForeignKey(Prospect, on_delete=models.CASCADE, related_name="followups")
    due_date = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["done", "due_date"]
        indexes = [models.Index(fields=["user", "done", "due_date"])]


class ActivityLog(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activity")
    prospect = models.ForeignKey(Prospect, null=True, blank=True, on_delete=models.SET_NULL, related_name="activity")
    verb = models.CharField(max_length=40)
    detail = models.CharField(max_length=400, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]


def log(user, verb, detail="", prospect=None):
    return ActivityLog.objects.create(user=user, verb=verb, detail=detail[:400], prospect=prospect)
