"""Conversational onboarding -> Learning Profile.

Stateless turn endpoint: the client keeps the running transcript and posts it
each turn. When the model signals completion (via <DONE> token or by emitting
profile JSON), we persist the profile onto the user and signal completion.
"""

import re

from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..database import get_session
from ..llm_parse import extract_json, split_on_token
from ..models import User, utcnow
from ..ollama_client import ModelRole, chat
from ..prompts import ONBOARDING_SYSTEM
from ..schemas import OnboardingReply, OnboardingTurn
from ..security import get_current_user

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

_GREETING = (
    "Welcome to PATH. I'd like to learn how *you* learn best so I can tailor "
    "everything to you. To start: what's your preferred learning style? For "
    "example, do you like Socratic questioning, structured lectures, hands-on "
    "practice, or something else?"
)

_PROFILE_KEYS = {"pace", "pedagogy", "modality", "learning_style"}

# Patterns the model might use instead of <DONE>
_DONE_PATTERNS = re.compile(r"</?(?:done|summary|complete|finish|profile)[^>]*>", re.IGNORECASE)


def _looks_like_profile(obj: dict) -> bool:
    """True if the JSON has enough profile-shaped keys."""
    return len(_PROFILE_KEYS & set(obj.keys())) >= 3


def clean_profile(profile: dict) -> dict:
    """Drop what the learner did not say: null, blank or placeholder values and empty lists."""
    out: dict = {}
    for key, value in profile.items():
        if isinstance(value, list):
            value = [
                v for v in value if isinstance(v, str) and v.strip() and not _PLACEHOLDER.match(v)
            ]
        elif isinstance(value, str):
            value = value.strip()
            if not value or _PLACEHOLDER.match(value):
                value = None
        if value in (None, [], ""):
            continue
        out[key] = value
    return out


# A reply that copied the prompt's template instead of answering: "<...>", "null", "n/a", "unknown"...
_PLACEHOLDER = re.compile(
    r"^\s*(<.*>|null|none|n/?a|unknown|unspecified|not (stated|specified))\s*$", re.I
)


def _clean_response(text: str) -> str:
    """Strip raw tokens and JSON from user-visible text."""
    text = _DONE_PATTERNS.sub("", text)
    # Remove JSON blocks
    text = re.sub(r"\{[^{}]*\}", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or "Your learning profile has been captured."


@router.post("/turn", response_model=OnboardingReply)
def onboarding_turn(
    payload: OnboardingTurn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> OnboardingReply:
    if not any(m.get("role") == "user" for m in payload.messages):
        return OnboardingReply(reply=_GREETING, done=False)

    messages = [{"role": "system", "content": ONBOARDING_SYSTEM}, *payload.messages]
    raw = chat(messages, role=ModelRole.fast)

    # Primary: look for <DONE> token (case-insensitive)
    prose, profile = split_on_token(raw, "<DONE>")

    # Fallback: model skipped the token but emitted profile-shaped JSON anyway
    if profile is None:
        candidate = extract_json(raw)
        if candidate and _looks_like_profile(candidate):
            profile = candidate

    if profile is not None:
        profile = clean_profile(profile)
        user.learning_profile = profile
        user.updated_at = utcnow()
        session.add(user)
        session.commit()
        clean = _clean_response(prose if prose else raw)
        return OnboardingReply(reply=clean, done=True, profile=profile)

    return OnboardingReply(reply=raw, done=False)
