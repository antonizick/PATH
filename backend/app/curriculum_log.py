"""Structured curriculum operation logging — track timing, LLM metrics, and errors.

This module provides the CurriculumLogger class, which instruments curriculum design
and synthesis operations with detailed checkpoints, LLM call metrics, and error context.

Usage:
    logger = CurriculumLogger("design_turn", user_id=42, subject="GSEC exam prep")
    logger.checkpoint("start")
    logger.checkpoint("sources_loaded", attached_count=2)
    # ... LLM call ...
    logger.llm_call("design_turn", model="qwen3.5:latest",
                    prompt_tokens=3200, generated_tokens=850, duration_ms=45000)
    summary = logger.finish(result=prose, structure_generated=True)
    log_to_file(summary, db)  # Persist to database + stderr

Data flow:
    1. CurriculumLogger tracks checkpoints and LLM calls during operation
    2. finish() produces a summary dict with all metrics
    3. log_to_file(summary, db) persists to curriculum_logs table
    4. Admin API serves curriculum_logs via /api/admin/curriculum-logs
    5. Admin UI displays with filtering and detailed breakdown

See LOGGING.md for admin-facing documentation.
"""

import json
import logging
import time
from datetime import datetime
from typing import Any, Optional

from sqlmodel import Session

logger = logging.getLogger(__name__)


class CurriculumLogger:
    """Structured curriculum operation logger for performance monitoring + debugging.

    Tracks checkpoints (per-step timing), LLM calls (model, tokens, inference duration),
    context (subject, source count), and errors. Produces a summary dict persisted to the
    curriculum_logs table for admin diagnostics.

    Example:
        logger = CurriculumLogger("design_turn", user_id=1, subject="GSEC")
        logger.checkpoint("sources_loaded", attached_count=2)
        logger.llm_call("design_turn", model="qwen3.5", prompt_tokens=3200,
                        generated_tokens=850, duration_ms=45000)
        summary = logger.finish(result=prose, structure_generated=True)
        log_to_file(summary, db)
    """

    def __init__(self, operation: str, user_id: int, **context: Any):
        """Start a curriculum operation log.

        Args:
            operation: "design_turn", "synthesize_from_sources", etc.
            user_id: Owner user ID
            **context: Additional context (subject, source_count, curriculum_id, message_count, etc.)
        """
        self.operation = operation
        self.user_id = user_id
        self.context = context
        self.start_time = time.time()
        self.started_at = datetime.utcnow().isoformat()
        self.checkpoints: list[dict[str, Any]] = []
        self.llm_calls: list[dict[str, Any]] = []

    def checkpoint(self, name: str, **data: Any) -> None:
        """Log a checkpoint with elapsed time."""
        elapsed = time.time() - self.start_time
        entry = {
            "timestamp": datetime.utcnow().isoformat(),
            "checkpoint": name,
            "elapsed_ms": round(elapsed * 1000, 1),
            **data,
        }
        self.checkpoints.append(entry)
        logger.info(f"[{self.operation}] {name}: {elapsed:.2f}s", extra=entry)

    def llm_call(
        self,
        step: str,
        model: str,
        prompt_tokens: int,
        generated_tokens: int,
        duration_ms: int,
        input_summary: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Log an LLM call with token and timing info."""
        call_data = {
            "step": step,
            "model": model,
            "prompt_tokens": prompt_tokens,
            "generated_tokens": generated_tokens,
            "duration_ms": duration_ms,
            "input_summary": input_summary,
            "error": error,
            "timestamp": datetime.utcnow().isoformat(),
        }
        self.llm_calls.append(call_data)
        self.checkpoint(
            f"llm_call:{step}",
            **call_data,
        )

    def source_summary(
        self,
        source_id: int,
        source_title: str,
        text_len: int,
        duration_ms: int,
        tokens_in: int,
        tokens_out: int,
    ) -> None:
        """Log source summarization."""
        self.checkpoint(
            "summarize_source",
            source_id=source_id,
            source_title=source_title,
            text_length=text_len,
            duration_ms=duration_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )

    def finish(
        self,
        result: Optional[Any] = None,
        error: Optional[str] = None,
        structure_generated: bool = False,
        curriculum_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Finalize the log and return summary."""
        elapsed_total = time.time() - self.start_time
        summary = {
            "operation": self.operation,
            "user_id": self.user_id,
            "curriculum_id": curriculum_id,
            "started_at": self.started_at,
            "ended_at": datetime.utcnow().isoformat(),
            "duration_ms": round(elapsed_total * 1000, 1),
            "context": self.context,
            "checkpoints": self.checkpoints,
            "llm_calls": self.llm_calls,
            "result_preview": str(result)[:200] if result else None,
            "structure_generated": structure_generated,
            "error": error,
            "status": "failed" if error else "completed",
        }

        if error:
            logger.error(
                f"[{self.operation}] FAILED after {elapsed_total:.2f}s: {error}",
                extra=summary,
            )
        else:
            logger.info(
                f"[{self.operation}] completed in {elapsed_total:.2f}s",
                extra=summary,
            )

        return summary


def log_to_file(summary: dict[str, Any], db: Optional[Session] = None) -> None:
    """Persist curriculum log to database for admin dashboard access."""
    try:
        # Log to stderr first for immediate visibility
        log_entry = json.dumps(summary, default=str)
        logger.debug(f"Curriculum operation log: {log_entry}")

        # Persist to database if session provided
        if db:
            from .models import CurriculumLog

            log_record = CurriculumLog(
                user_id=summary["user_id"],
                curriculum_id=summary.get("curriculum_id"),
                operation=summary["operation"],
                status=summary.get("status", "completed"),
                started_at=datetime.fromisoformat(summary["started_at"]),
                ended_at=datetime.fromisoformat(summary["ended_at"]),
                duration_ms=summary["duration_ms"],
                context=summary.get("context", {}),
                checkpoints=summary.get("checkpoints", []),
                llm_calls=summary.get("llm_calls", []),
                result_preview=summary.get("result_preview"),
                structure_generated=summary.get("structure_generated", False),
                error=summary.get("error"),
            )
            db.add(log_record)
            db.commit()
    except Exception as e:
        logger.error(f"Failed to persist curriculum log: {e}")
