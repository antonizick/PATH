"""User profile + learning-profile routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from ..database import get_session
from ..models import User, utcnow
from ..schemas import (
    LearningProfileUpdate,
    MFAConfirm,
    MFASetupResponse,
    MFAVerify,
    UiPrefsUpdate,
    UserRead,
)
from ..security import (
    create_mfa_secret,
    generate_mfa_qr,
    get_current_user,
    verify_totp,
)

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/me", response_model=UserRead)
def get_me(user: User = Depends(get_current_user)) -> User:
    return user


@router.put("/me/profile", response_model=UserRead)
def update_profile(
    payload: LearningProfileUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> User:
    user.learning_profile = payload.learning_profile
    user.updated_at = utcnow()
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.put("/me/prefs", response_model=UserRead)
def update_prefs(
    payload: UiPrefsUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> User:
    """Save the display theme and Visibility Boost for this user."""
    user.ui_prefs = payload.model_dump()
    user.updated_at = utcnow()
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.post("/me/onboarding/reset", response_model=UserRead)
def reset_onboarding(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> User:
    """Clear the learning profile so the user is routed back through onboarding."""
    user.learning_profile = {}
    user.updated_at = utcnow()
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.post("/me/mfa/setup", response_model=MFASetupResponse)
def setup_mfa(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MFASetupResponse:
    """Initiate MFA setup. Returns QR code and secret."""
    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is already enabled for this account",
        )

    secret = create_mfa_secret()

    # Temporarily store the secret on the user (not yet enabled)
    user.mfa_secret = secret
    session.add(user)
    session.commit()

    return MFASetupResponse(
        secret=secret,
        qr_code=generate_mfa_qr(secret, user.email),
        manual_entry_key=secret,
    )


@router.post("/me/mfa/verify", response_model=MFAConfirm)
def verify_mfa_setup(
    payload: MFAVerify,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MFAConfirm:
    """Verify TOTP code to complete MFA setup."""
    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is already enabled",
        )

    if not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No MFA setup in progress",
        )

    if not verify_totp(user.mfa_secret, payload.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication code",
        )

    user.mfa_enabled = True
    session.add(user)
    session.commit()

    # No backup codes by design — see MFAConfirm's docstring. Recovery from a
    # lost authenticator is `./manage.sh user clear-mfa <email>`.
    return MFAConfirm(success=True)


@router.post("/me/mfa/disable")
def disable_mfa(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Disable MFA for the current user."""
    if not user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA is not enabled",
        )

    user.mfa_enabled = False
    user.mfa_secret = None
    session.add(user)
    session.commit()

    return {"message": "MFA disabled successfully"}
