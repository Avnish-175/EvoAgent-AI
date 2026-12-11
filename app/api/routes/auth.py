"""Authentication, profile, and admin RBAC endpoints."""

from typing import List, Optional
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from app.api.dependencies import (
    extract_request_token,
    get_auth_service,
    get_current_user,
    require_admin,
)
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.db.models import UserModel
from app.schemas.auth import (
    AuthTokenResponse,
    PasswordChangeRequest,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    UserRoleUpdateRequest,
    UserStatusUpdateRequest,
)
from app.services.auth_service import (
    AuthAccountLockedError,
    AuthConflictError,
    AuthError,
    AuthNotFoundError,
    AuthService,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_auth_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        max_age=settings.auth_token_expire_minutes * 60,
        path="/",
    )
    # Readable double-submit CSRF cookie for browser state-changing requests
    response.set_cookie(
        key=settings.auth_csrf_cookie_name,
        value=secrets.token_urlsafe(32),
        httponly=False,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        max_age=settings.auth_token_expire_minutes * 60,
        path="/",
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegisterRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> AuthTokenResponse:
    """Register a new user account (always assigned role='user')."""
    try:
        user = auth_service.register_user(
            email=payload.email,
            username=payload.username,
            password=payload.password,
        )
    except AuthConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    token_info = create_access_token(
        user_id=user.id,
        role=user.role,
        secret_key=settings.auth_secret_key,
        expires_minutes=settings.auth_token_expire_minutes,
    )
    _set_auth_cookie(response, token_info["access_token"], settings)
    return AuthTokenResponse(
        access_token=token_info["access_token"],
        expires_in=token_info["expires_in"],
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: UserLoginRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
) -> AuthTokenResponse:
    """Authenticate user credentials and issue a signed access token + HttpOnly cookie."""
    try:
        user, token_info = auth_service.authenticate_user(
            username_or_email=payload.username_or_email,
            password=payload.password,
        )
    except AuthAccountLockedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    _set_auth_cookie(response, token_info["access_token"], settings)
    return AuthTokenResponse(
        access_token=token_info["access_token"],
        expires_in=token_info["expires_in"],
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Revoke the current access token and clear the HttpOnly session cookie."""
    token = extract_request_token(request, settings, authorization)
    if token:
        auth_service.revoke_token(token)
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    response.delete_cookie(key=settings.auth_csrf_cookie_name, path="/")


@router.get("/me", response_model=UserResponse)
def get_me(current_user: UserModel = Depends(get_current_user)) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    current_user: UserModel = Depends(get_current_user),
    auth_service: AuthService = Depends(get_auth_service),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Change password and invalidate the current session token."""
    try:
        auth_service.change_password(
            user=current_user,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except AuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    token = extract_request_token(request, settings, authorization)
    if token:
        auth_service.revoke_token(token)
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    response.delete_cookie(key=settings.auth_csrf_cookie_name, path="/")


@router.get("/users", response_model=List[UserResponse])
def list_users(
    _admin: UserModel = Depends(require_admin),
    auth_service: AuthService = Depends(get_auth_service),
) -> List[UserResponse]:
    """List user accounts (admin only)."""
    return [UserResponse.model_validate(u) for u in auth_service.list_users()]


@router.patch("/users/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: str,
    payload: UserStatusUpdateRequest,
    admin_user: UserModel = Depends(require_admin),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    """Activate or deactivate a user account (admin only)."""
    if user_id == admin_user.id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Administrators cannot deactivate their own account.",
        )
    try:
        updated = auth_service.update_user_status(user_id=user_id, is_active=payload.is_active)
        return UserResponse.model_validate(updated)
    except AuthNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/users/{user_id}/role", response_model=UserResponse)
def update_user_role(
    user_id: str,
    payload: UserRoleUpdateRequest,
    admin_user: UserModel = Depends(require_admin),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    """Assign a user's RBAC role (admin only; self-demotion prevented)."""
    if user_id == admin_user.id and payload.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Administrators cannot change their own role.",
        )
    try:
        updated = auth_service.update_user_role(user_id=user_id, role=payload.role)
        return UserResponse.model_validate(updated)
    except AuthNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
