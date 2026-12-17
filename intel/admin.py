from django.contrib import admin
from . import models
for m in (models.ResearchJob, models.AgentExecution, models.EvidenceSource, models.ResearchFinding, models.OpportunitySignal,
          models.QualificationResult, models.IntelligenceReport):
    admin.site.register(m)
