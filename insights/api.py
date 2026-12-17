"""REST API (Django REST Framework). Every queryset is filtered to request.user, so IDs of other users 404."""
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from crm.models import Prospect
from intel.models import ResearchFinding, ResearchJob
from intel.tasks import retry
from outreach.models import OutreachDraft


class FindingSerializer(serializers.ModelSerializer):
    source_url = serializers.CharField(source="source.url", default="", read_only=True)

    class Meta:
        model = ResearchFinding
        fields = ["id", "category", "statement", "classification", "confidence", "verification", "verification_note", "source_url", "event_date", "created_at"]


class ProspectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Prospect
        fields = ["id", "name", "website", "industry", "location", "description", "status", "priority", "source", "score", "score_label", "discovered_at"]
        read_only_fields = ["id", "source", "score", "score_label", "discovered_at"]

    def validate_name(self, v):
        if not v.strip():
            raise serializers.ValidationError("Name is required.")
        return v.strip()


class JobSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResearchJob
        fields = ["id", "kind", "status", "title", "progress", "current_step", "error", "created_at", "started_at", "finished_at", "tokens_in", "tokens_out"]


class DraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = OutreachDraft
        fields = ["id", "prospect", "channel", "tone", "subject", "body", "status", "generated_by", "created_at"]
        read_only_fields = ["id", "generated_by", "created_at", "status", "tone", "channel", "prospect"]


class ProspectViewSet(viewsets.ModelViewSet):
    serializer_class = ProspectSerializer

    def get_queryset(self):
        qs = Prospect.objects.filter(user=self.request.user)
        if s := self.request.query_params.get("status"):
            qs = qs.filter(status=s)
        return qs

    def perform_create(self, serializer):
        serializer.save(user=self.request.user, source=Prospect.Source.MANUAL)

    @action(detail=True)
    def findings(self, request, pk=None):
        p = self.get_object()
        return Response(FindingSerializer(p.findings.select_related("source"), many=True).data)


class JobViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = JobSerializer

    def get_queryset(self):
        return ResearchJob.objects.filter(user=self.request.user)

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        ok = retry(self.get_object())
        return Response({"retried": ok}, status=200 if ok else 409)


class DraftViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = DraftSerializer

    def get_queryset(self):
        return OutreachDraft.objects.filter(user=self.request.user)
