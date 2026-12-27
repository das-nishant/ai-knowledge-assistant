from datetime import timedelta
import logging
import os
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import ENVIRONMENT, FRONTEND_URL
from app.core.database import get_db
from app.core.browser_session import clear_cookie, issue_session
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
    BrowserSessionResponse,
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
from app.services.auth_limits import enforce
from app.api.deps import get_current_user
from app.models.user import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])


def _show_local_links() -> bool:
    return ENVIRONMENT in {"development", "test"} and os.getenv("SHOW_DEV_EMAIL_LINKS") == "1"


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
        logger.warning("Failed to send email '%s' (%s)", subject, type(exc).__name__)


@router.post("/register", response_model=TokenResponse | BrowserSessionResponse)
def register(
    request: Request,
    response: Response,
    user_data: UserRegister,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    enforce(db, request, "register", user_data.email)
    user = None
    if get_user_by_email(db, email=user_data.email) is None:
        db.rollback()  # Release the read transaction before hashing.
        user = create_user(
            db=db,
            name=user_data.name,
            email=user_data.email,
            hashed_password=hash_password(user_data.password),
        )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email address already registered",
        )
    
    if smtp_configured():
        verify_url = _build_verify_url(user)
        background_tasks.add_task(
            _send_email_safe,
            user.email,
            "Verify your AI Knowledge Assistant email",
            f"Hi {user.name},\n\nVerify your email address using the link below (valid for 24 hours):\n{verify_url}\n",
        )
    return {**issue_session(request, response, user.id, user.session_version),
            "user": UserResponse.model_validate(user)}


@router.post("/login", response_model=TokenResponse | BrowserSessionResponse)
def login(request: Request, response: Response, credentials: UserLogin, db: Session = Depends(get_db)):
    enforce(db, request, "login", credentials.email)
    user = get_user_by_email(db, email=credentials.email)
    if not user or not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return {**issue_session(request, response, user.id, user.session_version),
            "user": UserResponse.model_validate(user)}


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    clear_cookie(request, response)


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
    request: Request,
    response: Response,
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
    session = issue_session(request, response, current_user.id, version + 1)
    db.commit()
    return {"message": "Password updated successfully", **session}


@router.post("/forgot-password")
def forgot_password(
    request: Request,
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    enforce(db, request, "forgot", data.email)
    generic_message = "If an account with that email exists, a password reset link has been sent."
    user = get_user_by_email(db, email=data.email)
    if not user:
        return {"message": generic_message}

    reset_url = _build_reset_url(user)
    payload: dict = {"message": generic_message}
    if smtp_configured():
        background_tasks.add_task(
            _send_email_safe, user.email, "Reset your AI Knowledge Assistant password",
            f"Hi {user.name},\n\nReset your password using this link within 30 minutes: {reset_url}\n",
        )
    elif _show_local_links():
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
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.is_verified:
        return {"message": "Your email is already verified.", "already_verified": True}

    verify_url = _build_verify_url(current_user)
    email, name = current_user.email, current_user.name
    db.rollback()
    enforce(db, request, "resend", email)
    sent = False
    if smtp_configured():
        try:
            sent = send_email(
                email,
                "Verify your AI Knowledge Assistant email",
                f"Hi {name},\n\nClick the link below to verify your email address (valid for 24 hours):\n{verify_url}\n",
            )
        except Exception as exc:
            logger.warning("Verification email failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email service unavailable. Please try again later.",
            ) from exc

    payload: dict = {"message": "Verification link sent to your email."}
    if not sent and not _show_local_links():
        raise HTTPException(503, "Email service unavailable.")
    if not sent:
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
