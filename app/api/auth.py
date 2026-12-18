from datetime import timedelta
import logging
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import ENVIRONMENT, FRONTEND_URL
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.repositories.user_repository import create_user, get_user_by_email, get_user_by_id
from app.schemas.user import (
    UserRegister,
    UserLogin,
    UserResponse,
    TokenResponse,
    ChangePasswordRequest,
    UpdateProfileRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
    UserUsageResponse,
)
from app.services.email_service import send_email, smtp_configured
from app.services.usage_service import get_user_usage
from app.api.deps import get_current_user
from app.models.user import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])


def _build_verify_url(user: User) -> str:
    token = create_access_token(
        data={"sub": str(user.id), "email": user.email, "purpose": "email_verify"},
        expires_delta=timedelta(hours=24),
    )
    return f"{FRONTEND_URL}/verify-email?token={quote(token)}"


def _build_reset_url(user: User) -> str:
    token = create_access_token(
        data={"sub": str(user.id), "version": user.session_version, "purpose": "password_reset"},
        expires_delta=timedelta(minutes=30),
    )
    return f"{FRONTEND_URL}/reset-password?token={quote(token)}"


def _send_email_safe(to_email: str, subject: str, body: str) -> None:
    try:
        send_email(to_email, subject, body)
    except Exception as exc:
        logger.warning("Failed to send email '%s' to %s (%s)", subject, to_email, type(exc).__name__)


@router.post("/register", response_model=TokenResponse)
def register(
    user_data: UserRegister,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    existing = get_user_by_email(db, email=user_data.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email address already registered",
        )
    
    hashed_pwd = hash_password(user_data.password)
    user = create_user(
        db=db,
        name=user_data.name,
        email=user_data.email,
        hashed_password=hashed_pwd,
    )
    
    access_token = create_access_token(data={"sub": str(user.id), "version": user.session_version})
    if smtp_configured():
        verify_url = _build_verify_url(user)
        background_tasks.add_task(
            _send_email_safe,
            user.email,
            "Verify your AI Knowledge Assistant email",
            f"Hi {user.name},\n\nVerify your email address using the link below (valid for 24 hours):\n{verify_url}\n",
        )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
def login(credentials: UserLogin, db: Session = Depends(get_db)):
    user = get_user_by_email(db, email=credentials.email)
    if not user or not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    access_token = create_access_token(data={"sub": str(user.id), "version": user.session_version})
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return UserResponse.model_validate(current_user)


@router.get("/usage", response_model=UserUsageResponse)
def get_usage(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return UserUsageResponse(**get_user_usage(db, current_user.id))


@router.put("/profile", response_model=UserResponse)
def update_profile(
    data: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_user.name = data.name.strip()
    db.commit()
    db.refresh(current_user)
    return UserResponse.model_validate(current_user)


@router.put("/change-password")
def change_password(
    data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    version = current_user.session_version
    changed = db.query(User).filter(
        User.id == current_user.id, User.session_version == version
    ).update({User.hashed_password: hash_password(data.new_password), User.session_version: version + 1})
    if not changed:
        raise HTTPException(409, "Password changed concurrently. Sign in again.")
    token = create_access_token({"sub": str(current_user.id), "version": version + 1})
    db.commit()
    return {"message": "Password updated successfully", "access_token": token}


@router.post("/forgot-password")
def forgot_password(
    data: ForgotPasswordRequest,
    db: Session = Depends(get_db),
):
    generic_message = "If an account with that email exists, a password reset link has been sent."
    user = get_user_by_email(db, email=data.email)
    if not user:
        return {"message": generic_message}

    reset_url = _build_reset_url(user)
    sent = False
    if smtp_configured():
        try:
            sent = send_email(
                user.email,
                "Reset your AI Knowledge Assistant password",
                f"Hi {user.name},\n\nReset your password using the link below (valid for 30 minutes):\n{reset_url}\n\nIf you did not request this, you can ignore this email.",
            )
        except Exception as exc:
            logger.warning("Password reset email failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email service unavailable. Please try again later.",
            ) from exc

    payload: dict = {"message": generic_message}
    if not sent and ENVIRONMENT != "production":
        payload["dev_reset_url"] = reset_url
    return payload


@router.post("/reset-password")
def reset_password(
    data: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    payload = decode_access_token(data.token)
    if not payload or payload.get("purpose") != "password_reset" or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link.",
        )

    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid reset token.") from exc

    user = get_user_by_id(db, user_id=user_id)
    if not user or payload.get("version", 0) != user.session_version:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link is invalid or has already been used.",
        )

    version = user.session_version
    changed = db.query(User).filter(
        User.id == user.id, User.session_version == version
    ).update({
        User.hashed_password: hash_password(data.new_password),
        User.session_version: version + 1,
    })
    if not changed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Please request a new reset link.")
    db.commit()
    return {"message": "Password reset successfully. You can now sign in with your new password."}


@router.post("/resend-verification")
def resend_verification(
    current_user: User = Depends(get_current_user),
):
    if current_user.is_verified:
        return {"message": "Your email is already verified.", "already_verified": True}

    verify_url = _build_verify_url(current_user)
    sent = False
    if smtp_configured():
        try:
            sent = send_email(
                current_user.email,
                "Verify your AI Knowledge Assistant email",
                f"Hi {current_user.name},\n\nClick the link below to verify your email address (valid for 24 hours):\n{verify_url}\n",
            )
        except Exception as exc:
            logger.warning("Verification email failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email service unavailable. Please try again later.",
            ) from exc

    payload: dict = {"message": "Verification link sent to your email."}
    if not sent and ENVIRONMENT != "production":
        payload["message"] = "Local dev mode: click the verification link below."
        payload["dev_verify_url"] = verify_url
    return payload


@router.post("/verify-email", response_model=UserResponse)
def verify_email(
    data: VerifyEmailRequest,
    db: Session = Depends(get_db),
):
    payload = decode_access_token(data.token)
    if not payload or payload.get("purpose") != "email_verify" or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification link.",
        )

    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification token.") from exc

    user = get_user_by_id(db, user_id=user_id)
    if not user or payload.get("email") != user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link does not match this account.",
        )

    if not user.is_verified:
        user.is_verified = True
        db.commit()
        db.refresh(user)
    return UserResponse.model_validate(user)
