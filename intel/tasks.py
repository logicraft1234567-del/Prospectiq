"""Job creation, de-duplication, dispatch (thread | djangoq | sync) and stale-job recovery."""
import hashlib
import json
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.db import OperationalError, close_old_connections
from django.utils import timezone

from .models import ResearchJob

logger = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=12)


def fingerprint(user_id, kind, params, icp_id):
    raw = json.dumps([user_id, kind, params, icp_id], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def create_job(user, kind, params, icp=None, title=""):
    """Returns (job, created). An identical queued/running job is reused instead of duplicated."""
    fp = fingerprint(user.id, kind, params, icp.id if icp else None)
    existing = ResearchJob.objects.filter(user=user, fingerprint=fp, status__in=["queued", "running"]).first()
    if existing:
        return existing, False
    return ResearchJob.objects.create(user=user, icp=icp, kind=kind, params=params, fingerprint=fp, title=title[:200]), True


def _run(job_id):
    from .orchestrator import run_job
    close_old_connections()
    try:
        run_job(job_id)
    finally:
        close_old_connections()


def enqueue(job):
    mode = settings.TASK_MODE
    if mode == "sync":
        _run(job.id)
    elif mode == "djangoq":
        from django_q.tasks import async_task
        async_task("intel.tasks._run", job.id)
    else:
        threading.Thread(target=_run, args=(job.id,), daemon=True, name=f"job-{job.id}").start()


def retry(job):
    if job.status not in ("failed", "review", "cancelled"):
        return False
    ResearchJob.objects.filter(pk=job.pk).update(status="queued", error="", progress=0, current_step="Queued for retry",
                                                 finished_at=None)
    job.refresh_from_db()
    enqueue(job)
    return True


def recover_stale(user=None):
    """Mark RUNNING jobs whose heartbeat stopped (worker restarted/crashed) as failed so they can be retried."""
    qs = ResearchJob.objects.filter(status="running", heartbeat_at__lt=timezone.now() - STALE_AFTER)
    qs = qs.filter(user=user) if user else qs
    if not qs.exists():          # nothing to clean up: don't touch the database for writing
        return 0
    try:
        return qs.update(status="failed", error="The worker stopped responding (server restart or crash). Retry to continue — "
                                                "completed prospects are skipped and nothing is duplicated.", finished_at=timezone.now())
    except OperationalError:     # database busy with a running job; the next page load will try again
        logger.warning("recover_stale skipped: database busy")
        return 0
