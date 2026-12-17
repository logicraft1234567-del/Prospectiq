"""Shared agent plumbing: execution records, retries, token accounting."""
import logging
import time
from dataclasses import dataclass, field

from django.utils import timezone

from ..models import AgentExecution, ResearchJob

log = logging.getLogger(__name__)


class RecoverableError(Exception):
    """Transient failure (network, rate limit): the agent step is retried."""


class StepFailed(Exception):
    """Permanent failure of an agent step; message is shown to the user."""


@dataclass
class Context:
    job: ResearchJob
    user: object
    icp: object
    llm: object = None
    providers: list = field(default_factory=list)
    sleep: callable = time.sleep
    shared: dict = field(default_factory=dict)  # per-prospect scratch data passed between agents


class BaseAgent:
    name = "agent"
    label = "Agent"
    max_attempts = 3

    def __init__(self, ctx: Context):
        self.ctx = ctx

    def run(self, prospect=None, **kw):
        """Execute with an AgentExecution record. Returns (execution, result)."""
        ex = AgentExecution.objects.create(job=self.ctx.job, prospect=prospect, agent=self.name,
                                           used_ai=bool(self.ctx.llm and self.uses_ai))
        before = (self.ctx.llm.tokens_in, self.ctx.llm.tokens_out) if self.ctx.llm else (0, 0)
        result, attempt = None, 0
        while True:
            attempt += 1
            ex.attempts = attempt
            try:
                result = self.execute(prospect=prospect, execution=ex, **kw)
                ex.status = ex.detail.pop("_status", AgentExecution.Status.COMPLETED)
                break
            except RecoverableError as exc:
                if attempt >= self.max_attempts:
                    ex.status, ex.error = AgentExecution.Status.FAILED, f"{exc} (gave up after {attempt} attempts)"
                    break
                self.ctx.sleep(min(2 ** attempt, 8))
            except StepFailed as exc:
                ex.status, ex.error = AgentExecution.Status.FAILED, str(exc)
                break
            except Exception as exc:  # noqa: BLE001 - never let one agent crash the whole job silently
                log.exception("agent %s crashed", self.name)
                ex.status, ex.error = AgentExecution.Status.FAILED, f"Unexpected error: {exc.__class__.__name__}: {exc}"
                break
        if self.ctx.llm:
            ex.tokens_in = self.ctx.llm.tokens_in - before[0]
            ex.tokens_out = self.ctx.llm.tokens_out - before[1]
        ex.finished_at = timezone.now()
        ex.save()
        return ex, result

    uses_ai = False

    def execute(self, prospect=None, execution=None, **kw):
        raise NotImplementedError

    def llm_call(self, *a, **kw):
        from ..llm import LLMError
        try:
            return self.ctx.llm.chat_json(*a, **kw)
        except LLMError as exc:
            msg = str(exc)
            if "rate limit" in msg or "reach" in msg:
                raise RecoverableError(msg)
            raise
