"""Orchestrator Agent: real application logic that sequences agents, persists intermediate state and recovers from failure."""
import logging

from insights.guidance import friendly
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import notify
from crm.models import Prospect, log
from .agents.base import Context, StepFailed
from .agents.contact import ContactIntelligenceAgent
from .agents.discovery import DiscoveryAgent, website_prospect
from .agents.opportunity import OpportunityAgent
from .agents.qualification import QualificationAgent
from .agents.research import ResearchAgent
from .agents.verification import VerificationAgent
from .llm import get_llm
from .models import AgentExecution, IntelligenceReport, OpportunitySignal, QualificationResult, ResearchFinding, ResearchJob
from .providers import get_search_providers

logger = logging.getLogger(__name__)
J = ResearchJob.Status

REPORT_SCHEMA = {"type": "object", "required": ["summary", "recommended_approach", "objections"], "properties": {
    "summary": {"type": "string", "maxLength": 1200}, "recommended_approach": {"type": "string", "maxLength": 900},
    "objections": {"type": "array", "maxItems": 5, "items": {"type": "object", "required": ["objection", "response"],
        "properties": {"objection": {"type": "string", "maxLength": 200}, "response": {"type": "string", "maxLength": 300}}}}}}


def _touch(job, step=None, progress=None):
    fields = {"heartbeat_at": timezone.now()}
    if step is not None:
        fields["current_step"] = step
    if progress is not None:
        fields["progress"] = progress
    ResearchJob.objects.filter(pk=job.pk).update(**fields)
    for k, v in fields.items():
        setattr(job, k, v)


def build_report(ctx, prospect):
    """Final intelligence report. AI text is restricted to verified material; otherwise a factual template is stored."""
    q = QualificationResult.objects.filter(prospect=prospect).first()
    findings = list(ResearchFinding.objects.filter(prospect=prospect))
    signals = list(OpportunitySignal.objects.filter(prospect=prospect))
    ver = [f for f in findings if f.verification in ("verified", "partial")]
    overview = {"verified_findings": len(ver), "unsupported_or_hypothesis": len(findings) - len(ver),
                "signals": len(signals), "sources": prospect.sources.count()}
    used_ai, data = False, None
    if ctx.llm and ver:
        try:
            data = ctx.llm.chat_json(
                "Write a concise prospect intelligence brief for a sales person. Use ONLY the verified facts supplied. State what is not known. "
                "Do not assert the company has a problem unless a fact says so. objections = likely objections with an honest response.",
                f"Seller ICP: {ctx.icp.summary_for_prompt() if ctx.icp else {}}\nCompany: {prospect.name}\nScore: {q.total_score if q else 'n/a'} {q.label if q else ''}\n"
                f"Mismatches: {q.mismatches if q else []}\nUnknowns: {q.unknowns if q else []}\nVerified facts:\n" +
                "\n".join(f"- {f.statement}" for f in ver[:10]) + "\nSignals:\n" + "\n".join(f"- {s.description[:200]}" for s in signals[:6]),
                REPORT_SCHEMA, max_tokens=1100)
            used_ai = True
        except Exception as exc:
            ctx.shared.setdefault("warnings", []).append(f"AI report failed ({exc}); wrote a factual summary instead.")
    if data is None:
        parts = [f"{prospect.name}" + (f" operates in {prospect.industry}" if prospect.industry else "") + (f", based in {prospect.location}" if prospect.location else "") + "."]
        if q:
            parts.append(f"Fit score: {q.total_score}/100 ({q.label}).")
        parts.append(f"{len(ver)} finding(s) were confirmed on their website; {len(findings) - len(ver)} could not be confirmed and are marked as guesses.")
        top = next((s for s in signals if s.verification == "verified" and s.signal_type != "pain"), None)
        approach = (f"Lead with something confirmed on their own website: “{top.quote[:200]}”." if top else
                    "No confirmed buying signal was found. Open with a short, friendly introduction and avoid claiming to know what they need.")
        obj = [{"objection": m.split(":")[0], "response": "This is a gap: " + m.split(": ", 1)[-1]} for m in (q.mismatches if q else [])[:3]]
        obj += [{"objection": "We don't know enough yet", "response": u.split(": ", 1)[-1]} for u in (q.unknowns if q else [])[:2]]
        data = {"summary": " ".join(parts), "recommended_approach": approach, "objections": obj}
    IntelligenceReport.objects.create(prospect=prospect, job=ctx.job, summary=data["summary"],
        recommended_approach=data["recommended_approach"], objections=data["objections"], confidence_overview=overview, used_ai=used_ai)


def run_pipeline_for(ctx, prospect):
    """Research → Opportunity → Contact → Verification → Qualification → Report. Returns True if every step produced output."""
    ok = True
    Prospect.objects.filter(pk=prospect.pk).update(research_state="running")
    if prospect.status == Prospect.Status.NEW:
        prospect.status = Prospect.Status.RESEARCHING
        prospect.save(update_fields=["status", "updated_at"])
    ex, _ = ResearchAgent(ctx).run(prospect)
    if ex.status == "failed":
        Prospect.objects.filter(pk=prospect.pk).update(research_state="failed")
        return False  # nothing to analyse without evidence
    for agent in (OpportunityAgent, ContactIntelligenceAgent, VerificationAgent, QualificationAgent):
        ex, _ = agent(ctx).run(prospect)
        ok &= ex.status != "failed"
    if QualificationResult.objects.filter(prospect=prospect, job=ctx.job).exists() or not ctx.icp:
        build_report(ctx, prospect)
    Prospect.objects.filter(pk=prospect.pk).update(research_state="done", last_researched_at=timezone.now())
    return ok


def run_job(job_id):
    claimed = ResearchJob.objects.filter(pk=job_id, status=J.QUEUED).update(
        status=J.RUNNING, started_at=timezone.now(), heartbeat_at=timezone.now(), attempts=F("attempts") + 1, error="")
    if not claimed:
        return  # already running/finished: duplicate execution prevented
    job = ResearchJob.objects.select_related("user", "icp").get(pk=job_id)
    ctx = Context(job=job, user=job.user, icp=job.icp, llm=get_llm(job.user), providers=get_search_providers(job.user))
    done = set(job.state.get("done", []))
    errors, prospects = [], []
    try:
        _touch(job, "Planning", 3)
        if job.kind == ResearchJob.Kind.DISCOVERY:
            pending = job.state.get("prospect_ids")
            if pending is None:
                _touch(job, "Discovery Agent is searching the web", 5)
                ex, created = DiscoveryAgent(ctx).run(params=job.params)
                if ex.status == "failed":
                    raise StepFailed(ex.error)
                pending = [p.id for p in created]
                job.state["prospect_ids"] = pending
                job.save(update_fields=["state"])
            prospects = list(Prospect.objects.filter(user=job.user, id__in=pending))
        elif job.kind == ResearchJob.Kind.WEBSITE:
            ex = AgentExecution.objects.create(job=job, agent="discovery")
            p, created = website_prospect(ctx, job.params["url"])
            ex.summary = f"{'Created' if created else 'Reused existing'} prospect {p.domain} from the supplied website."
            ex.status, ex.finished_at = "completed", timezone.now()
            ex.save()
            prospects = [p]
        else:
            prospects = list(Prospect.objects.filter(user=job.user, id__in=job.params.get("prospect_ids", [])))
        total = max(len(prospects), 1)
        for i, p in enumerate(prospects):
            if p.id in done:
                continue
            if ResearchJob.objects.filter(pk=job.pk, status=J.CANCELLED).exists():
                return
            _touch(job, f"Investigating {p.name} ({i + 1} of {len(prospects)})", 10 + int(85 * i / total))
            try:
                if not run_pipeline_for(ctx, p):
                    errors.append(f"{p.name}: one or more agents failed")
                else:
                    done.add(p.id)
            except Exception as exc:  # noqa: BLE001
                logger.exception("pipeline failed for %s", p.pk)
                errors.append(f"{p.name}: {exc}")
            job.state["done"] = sorted(done)
            job.save(update_fields=["state"])
        warn = ctx.shared.get("warnings", [])
        if errors or warn:
            job.status = J.REVIEW
            job.error = "\n".join(errors + warn)[:2000]
        else:
            job.status = J.COMPLETED
        job.progress, job.current_step = 100, "Finished"
        title, level = ("Research needs review", "warning") if job.status == J.REVIEW else ("Research complete", "success")
        notify(job.user, title, f"{job.title or job.get_kind_display()}: {len(done)} of {len(prospects)} prospect(s) fully processed.", level, f"/activity/{job.pk}/")
    except StepFailed as exc:
        job.status, job.error = J.FAILED, str(exc)
        notify(job.user, "Research didn’t finish", friendly(str(exc)), "error", f"/activity/{job.pk}/")
    except Exception as exc:  # noqa: BLE001
        logger.exception("job %s crashed", job.pk)
        job.status, job.error = J.FAILED, f"Unexpected error: {exc.__class__.__name__}: {exc}"
        notify(job.user, "Research failed", "An unexpected error occurred. Open Agent Activity for details.", "error", f"/activity/{job.pk}/")
    finally:
        job.finished_at = timezone.now()
        if ctx.llm:
            job.tokens_in += ctx.llm.tokens_in
            job.tokens_out += ctx.llm.tokens_out
        job.save()
        for p in prospects:
            if p.research_state == "running":
                Prospect.objects.filter(pk=p.pk, research_state="running").update(research_state="failed")
        log(job.user, "job_finished", f"{job.title or job.kind}: {job.get_status_display()}")
