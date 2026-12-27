"""Background job tracking for long-running operations (curriculum synthesis, etc.)."""

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class JobStatus(str, Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


@dataclass
class Job:
    id: str
    status: JobStatus = JobStatus.pending
    result: Any = None
    error: Optional[str] = None
    progress: Optional[dict] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status.value,
            "result": self.result,
            "error": self.error,
            "progress": self.progress,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


class JobStore:
    """Thread-safe in-memory job store."""

    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        """Create a new pending job, return its ID."""
        job_id = str(uuid.uuid4())
        with self._lock:
            self._jobs[job_id] = Job(id=job_id)
        return job_id

    def get(self, job_id: str) -> Optional[Job]:
        """Get job by ID."""
        with self._lock:
            return self._jobs.get(job_id)

    def start(self, job_id: str) -> None:
        """Mark job as running."""
        with self._lock:
            if job := self._jobs.get(job_id):
                job.status = JobStatus.running
                job.started_at = datetime.utcnow()

    def complete(self, job_id: str, result: Any) -> None:
        """Mark job as completed with result."""
        with self._lock:
            if job := self._jobs.get(job_id):
                job.status = JobStatus.completed
                job.result = result
                job.completed_at = datetime.utcnow()

    def fail(self, job_id: str, error: str) -> None:
        """Mark job as failed with error message."""
        with self._lock:
            if job := self._jobs.get(job_id):
                job.status = JobStatus.failed
                job.error = error
                job.completed_at = datetime.utcnow()

    def update_progress(self, job_id: str, stage: str, message: str, pct: int) -> None:
        """Update job progress (visible to poll callers)."""
        with self._lock:
            if job := self._jobs.get(job_id):
                elapsed_s = None
                if job.started_at:
                    elapsed_s = int((datetime.utcnow() - job.started_at).total_seconds())
                job.progress = {
                    "stage": stage,
                    "message": message,
                    "pct": pct,
                    "elapsed_s": elapsed_s,
                }

    def run_async(self, job_id: str, func: Callable[[], Any]) -> None:
        """Run a function in background thread, tracking as a job."""

        def worker():
            self.start(job_id)
            try:
                result = func()
                self.complete(job_id, result)
            except Exception as e:
                self.fail(job_id, str(e))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()


# Global job store
jobs = JobStore()
