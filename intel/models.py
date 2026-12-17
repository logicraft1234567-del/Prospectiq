from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class ResearchJob(models.Model):
    class Kind(models.TextChoices):
        DISCOVERY = "discovery", "Find and research companies"
        WEBSITE = "website", "Research one website"
        RESEARCH = "research", "Research companies"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        REVIEW = "review", "Needs your review"
        CANCELLED = "cancelled", "Cancelled"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="jobs")
    icp = models.ForeignKey("crm.ICPProfile", null=True, on_delete=models.SET_NULL, related_name="jobs")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    title = models.CharField(max_length=200, blank=True)
    params = models.JSONField(default=dict)
    state = models.JSONField(default=dict)  # intermediate results: completed prospect ids, etc.
    fingerprint = models.CharField(max_length=64, db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    current_step = models.CharField(max_length=200, blank=True)
    error = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"]), models.Index(fields=["user", "status"])]

    @property
    def active(self):
        return self.status in (self.Status.QUEUED, self.Status.RUNNING)

    @property
    def duration_seconds(self):
        if self.started_at:
            return int(((self.finished_at or timezone.now()) - self.started_at).total_seconds())
        return 0


class AgentExecution(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        REVIEW = "review", "Needs your review"
        SKIPPED = "skipped", "Skipped"

    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.CASCADE, related_name="executions")
    prospect = models.ForeignKey("crm.Prospect", null=True, blank=True, on_delete=models.SET_NULL, related_name="executions")
    agent = models.CharField(max_length=40)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    summary = models.CharField(max_length=500, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=1)
    used_ai = models.BooleanField(default=False)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["started_at", "id"]
        indexes = [models.Index(fields=["job", "started_at"])]

    @property
    def duration_ms(self):
        if self.finished_at:
            return int((self.finished_at - self.started_at).total_seconds() * 1000)
        return None


class EvidenceSource(models.Model):
    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="sources")
    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="sources")
    url = models.URLField(max_length=800)
    title = models.CharField(max_length=300, blank=True)
    kind = models.CharField(max_length=20, default="page")  # page|search_result|csv|manual
    provider = models.CharField(max_length=30, blank=True)
    snippet = models.TextField(blank=True)
    content = models.TextField(blank=True)  # visible text, capped; used to verify quotes
    content_hash = models.CharField(max_length=64, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    published_at = models.DateField(null=True, blank=True)  # when the *underlying* content was published, if known
    fetched_at = models.DateTimeField(default=timezone.now)  # when WE researched it

    class Meta:
        ordering = ["-fetched_at"]
        constraints = [models.UniqueConstraint(fields=["prospect", "url"], name="uniq_prospect_source_url")]

    @property
    def text(self):
        return f"{self.title}\n{self.content}\n{self.snippet}"


class ResearchFinding(models.Model):
    class Classification(models.TextChoices):
        FACT = "verified_fact", "Confirmed on their site"
        INFERENCE = "inference", "Likely, reasoned from evidence"
        HYPOTHESIS = "hypothesis", "Unconfirmed guess"

    class Verification(models.TextChoices):
        UNCHECKED = "unchecked", "Not checked yet"
        VERIFIED = "verified", "Checked against the page"
        PARTIAL = "partial", "Only partly matches"
        UNSUPPORTED = "unsupported", "Not found on the page"
        CONTRADICTED = "contradicted", "Sources disagree"

    CONFIDENCE = [("high", "High"), ("medium", "Medium"), ("low", "Low")]
    CATEGORIES = [("overview", "Overview"), ("product", "Products & services"), ("business_model", "Business model"),
                  ("development", "Public development"), ("challenge", "Potential challenge"), ("other", "Other")]

    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="findings")
    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="findings")
    category = models.CharField(max_length=20, choices=CATEGORIES, default="other")
    fact_key = models.CharField(max_length=40, blank=True)  # e.g. founded_year, used for contradiction checks
    fact_value = models.CharField(max_length=120, blank=True)
    statement = models.TextField()
    classification = models.CharField(max_length=14, choices=Classification.choices, default=Classification.HYPOTHESIS)
    confidence = models.CharField(max_length=6, choices=CONFIDENCE, default="low")
    verification = models.CharField(max_length=12, choices=Verification.choices, default=Verification.UNCHECKED)
    verification_note = models.CharField(max_length=300, blank=True)
    source = models.ForeignKey(EvidenceSource, null=True, blank=True, on_delete=models.SET_NULL, related_name="findings")
    quote = models.TextField(blank=True)
    event_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["category", "-created_at"]
        indexes = [models.Index(fields=["prospect", "category"])]


class OpportunitySignal(models.Model):
    TYPES = [("expansion", "Expansion"), ("hiring", "Hiring"), ("launch", "Product launch"),
             ("funding", "Funding"), ("pain", "Publicly discussed problem"),
             ("operations", "Operational challenge"), ("other", "Other")]
    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="signals")
    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="signals")
    signal_type = models.CharField(max_length=12, choices=TYPES, default="other")
    description = models.TextField()
    why_relevant = models.TextField(blank=True)
    classification = models.CharField(max_length=14, choices=ResearchFinding.Classification.choices,
                                      default=ResearchFinding.Classification.HYPOTHESIS)
    confidence = models.CharField(max_length=6, choices=ResearchFinding.CONFIDENCE, default="low")
    verification = models.CharField(max_length=12, choices=ResearchFinding.Verification.choices,
                                    default=ResearchFinding.Verification.UNCHECKED)
    verification_note = models.CharField(max_length=300, blank=True)
    source = models.ForeignKey(EvidenceSource, null=True, blank=True, on_delete=models.SET_NULL, related_name="signals")
    quote = models.TextField(blank=True)
    event_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class QualificationResult(models.Model):
    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="qualifications")
    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="qualifications")
    icp = models.ForeignKey("crm.ICPProfile", null=True, on_delete=models.SET_NULL)
    total_score = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=20)
    breakdown = models.JSONField(default=dict)  # {dim: {score, weight, points, reason, basis}}
    matches = models.JSONField(default=list)
    mismatches = models.JSONField(default=list)
    unknowns = models.JSONField(default=list)
    explanation = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class IntelligenceReport(models.Model):
    prospect = models.ForeignKey("crm.Prospect", on_delete=models.CASCADE, related_name="reports")
    job = models.ForeignKey(ResearchJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="reports")
    summary = models.TextField()
    recommended_approach = models.TextField(blank=True)
    objections = models.JSONField(default=list)
    confidence_overview = models.JSONField(default=dict)
    used_ai = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
