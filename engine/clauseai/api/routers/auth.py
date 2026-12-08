"""Account authentication: CSRF, registration, login, sessions, and tokens."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select

from ...config import Settings
from ...security.bootstrap import (
    consume_bootstrap_token,
    ensure_bootstrap_token,
    verify_bootstrap_token,
)
from ...security.csrf import new_csrf_token
from ...security.disclaimer import DISCLAIMER_VERSION
from ...security.invites import (
    InviteError,
    consume_invite,
    create_invite,
    expiry_from_now,
    invite_problem,
    list_invites,
    revoke_invite,
)
from ...security.passwords import (
    dummy_verify,
    hash_password,
    needs_rehash,
    verify_password,
)
from ...security.policy import (
    IdentityPolicyError,
    PasswordPolicyError,
    validate_display_name,
    validate_email,
    validate_password,
    validate_username,
)
from ...security.recovery import (
    consume_recovery_code,
    generate_recovery_codes,
    hash_recovery_code,
)
from ...security.sessions import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    create_session,
    list_sessions,
    lockout_backoff_seconds,
    revoke_all_sessions,
    revoke_session,
    rotate_session,
)
from ...security.tokens import create_api_token, list_api_tokens, revoke_api_token
from ...services.accounts import is_last_admin, soft_delete_account
from ...storage import Database
from ...storage.models import (
    LoginAttempt,
    PasswordHistory,
    RecoveryCode,
    User,
    utcnow,
)
from ..deps import AdminDep, CsrfDep, DatabaseDep, PrincipalDep, SettingsDep
from ..errors import ApiError
from ..schemas import (
    AccountDeleteIn,
    BootstrapStatus,
    CsrfResponse,
    InviteCreated,
    InviteCreateIn,
    InviteOut,
    InvitePage,
    LoginIn,
    LoginOut,
    MeOut,
    PasswordChangeIn,
    ProfileUpdate,
    RecoveryCodesOut,
    RecoveryForgotIn,
    RecoveryRegenerateIn,
    RecoveryResetIn,
    RecoveryStatusOut,
    RegisterIn,
    RegisterOut,
    SessionOut,
    SessionPage,
    TokenCreated,
    TokenCreateIn,
    TokenOut,
    TokenPage,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

GENERIC_LOGIN_ERROR = "Invalid username or password."
RECOVERY_CODE_COUNT = 10
PASSWORD_HISTORY_LIMIT = 5


def _client_ip(request: Request, trust_proxy: bool) -> str | None:
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",", 1)[0].strip() or None
    return request.client.host if request.client else None


def _cookie_secure(settings: Settings) -> bool:
    """TLS is either terminated here or by the trusted proxy in front of us."""
    access = settings.app.access
    return access.tls.enabled or access.trust_proxy


def _set_session_cookie(response: Response, token: str, *, max_age: int, secure: bool) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def _set_csrf_cookie(response: Response, token: str, *, secure: bool) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=7 * 24 * 3600,
        httponly=False,
        samesite="lax",
        secure=secure,
        path="/",
    )


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        status=user.status,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
    )


def _find_user(session: Any, identifier: str) -> User | None:
    needle = identifier.strip().lower()
    if not needle:
        return None
    return cast(
        User | None,
        session.scalar(
            select(User).where(
                (func.lower(User.username) == needle) | (func.lower(User.email) == needle)
            )
        ),
    )


def _active_user_count(database: Database) -> int:
    with database.session() as session:
        return int(session.scalar(select(func.count()).select_from(User)) or 0)


def _bootstrap_problem(settings: Any, supplied: str | None, *, users: int) -> str | None:
    """Validate the first-admin token; there is no fallback when it is missing."""
    if users != 0:
        return None
    ensure_bootstrap_token(settings.paths)
    if not verify_bootstrap_token(settings.paths, supplied):
        return (
            "Bootstrap token is invalid. Read it from data/bootstrap.token "
            "on the server."
        )
    return None


def _recent_failures(session: Any, identifier: str, ip: str | None, minutes: int) -> int:
    since = (
        (datetime.now(UTC) - timedelta(minutes=minutes))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    criteria = [func.lower(LoginAttempt.identifier) == identifier.lower()]
    if ip:
        criteria.append(LoginAttempt.ip == ip)
    statement = (
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.success.is_(False),
            LoginAttempt.created_at >= since,
            (criteria[0] if len(criteria) == 1 else criteria[0] | criteria[1]),
        )
    )
    return int(session.scalar(statement) or 0)


def _record_attempt(
    session: Any,
    *,
    identifier: str,
    ip: str | None,
    success: bool,
    user_id: str | None = None,
    reason: str | None = None,
) -> None:
    session.add(
        LoginAttempt(
            identifier=identifier.strip()[:254] or None,
            ip=ip,
            user_id=user_id,
            success=success,
            reason=reason,
            created_at=utcnow(),
        )
    )
    session.flush()


# --------------------------------------------------------------------------- #
# Public endpoints
# --------------------------------------------------------------------------- #


@router.get("/csrf", response_model=CsrfResponse)
def issue_csrf(request: Request, response: Response, settings: SettingsDep) -> CsrfResponse:
    token = new_csrf_token()
    _set_csrf_cookie(response, token, secure=_cookie_secure(settings))
    return CsrfResponse(csrf_token=token)


@router.get("/bootstrap-status", response_model=BootstrapStatus)
def bootstrap_status(settings: SettingsDep, database: DatabaseDep) -> BootstrapStatus:
    required = _active_user_count(database) == 0
    if required:
        ensure_bootstrap_token(settings.paths)
    return BootstrapStatus(required=required)


@router.post("/register", response_model=RegisterOut, status_code=201)
def register(
    payload: RegisterIn,
    request: Request,
    database: DatabaseDep,
    settings: SettingsDep,
    _: CsrfDep,
) -> RegisterOut:
    policy = settings.app.access.registration_policy
    if not payload.accept_disclaimer:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "The disclaimer must be accepted before creating an account.",
            details={"disclaimer_version": DISCLAIMER_VERSION},
        )

    first_user = False
    role = "analyst"
    with database.transaction() as session:
        total_users = int(session.scalar(select(func.count()).select_from(User)) or 0)
        if total_users == 0:
            problem = _bootstrap_problem(settings, payload.bootstrap_token, users=0)
            if problem:
                raise ApiError(403, "AUTH_BOOTSTRAP_INVALID", problem)
            first_user = True
            role = "admin"
        elif policy == "open":
            role = "analyst"
        elif policy == "invite":
            try:
                invite = consume_invite(session, payload.invite_code or "")
            except InviteError as exc:
                raise ApiError(403, "AUTH_INVITE_INVALID", str(exc)) from exc
            role = invite.role
        else:
            raise ApiError(
                403,
                "AUTH_REGISTRATION_CLOSED",
                "Registration is closed. Ask an administrator to create the account.",
            )

        try:
            username = validate_username(payload.username)
            email = validate_email(payload.email)
            display_name = validate_display_name(payload.display_name or payload.username)
        except IdentityPolicyError as exc:
            raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc

        if session.scalar(select(User.id).where(func.lower(User.username) == username)):
            raise ApiError(409, "AUTH_USERNAME_TAKEN", "That username is already taken.")
        if email and session.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise ApiError(409, "AUTH_EMAIL_TAKEN", "That email address is already registered.")

        try:
            validate_password(payload.password, username=username, email=email)
        except PasswordPolicyError as exc:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Password does not meet policy.",
                details={"problems": exc.problems},
            ) from exc

        password_hash = hash_password(payload.password)
        user = User(
            username=username,
            email=email,
            display_name=display_name,
            password_hash=password_hash,
            role=role,
            status="active",
            disclaimer_version=DISCLAIMER_VERSION,
            password_changed_at=utcnow(),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(user)
        session.flush()
        session.add(
            PasswordHistory(
                user_id=user.id,
                password_hash=password_hash,
                created_at=utcnow(),
            )
        )
        codes = generate_recovery_codes(RECOVERY_CODE_COUNT)
        for code in codes:
            session.add(
                RecoveryCode(
                    user_id=user.id,
                    code_hash=hash_recovery_code(code),
                    created_at=utcnow(),
                )
            )
        session.flush()
        if first_user and not consume_bootstrap_token(settings.paths):
            raise ApiError(
                403,
                "AUTH_BOOTSTRAP_INVALID",
                "This bootstrap registration was already completed.",
            )
        result = _user_out(user)

    return RegisterOut(user=result, recovery_codes=codes)


@router.post("/login", response_model=LoginOut)
def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    database: DatabaseDep,
    settings: SettingsDep,
    _: CsrfDep,
) -> LoginOut:
    access = settings.app.access
    identifier = payload.identifier.strip()
    ip = _client_ip(request, access.trust_proxy)
    user_agent = request.headers.get("user-agent")
    token = ""
    csrf = ""
    absolute_days = access.session_absolute_days
    result: LoginOut | None = None
    reason: str | None = None

    with database.transaction() as session:
        failures = _recent_failures(session, identifier, ip, access.lockout_minutes)
        retry_after = lockout_backoff_seconds(
            failures,
            threshold=access.lockout_failures,
            base_minutes=access.lockout_minutes,
        )
        if retry_after is not None:
            raise ApiError(
                429,
                "AUTH_RATE_LIMITED",
                "Too many sign-in attempts; try again later.",
                details={"retry_after": retry_after, "failures": failures},
                headers={"Retry-After": str(retry_after)},
            )

        user = _find_user(session, identifier)
        if user is None or not user.is_active:
            dummy_verify(payload.password)
            reason = "unknown" if user is None else "inactive"
            _record_attempt(
                session,
                identifier=identifier,
                ip=ip,
                success=False,
                user_id=user.id if user is not None else None,
                reason=reason,
            )
        elif not verify_password(user.password_hash, payload.password):
            reason = "bad_password"
            _record_attempt(
                session,
                identifier=identifier,
                ip=ip,
                success=False,
                user_id=user.id,
                reason=reason,
            )
        else:
            if needs_rehash(user.password_hash):
                user.password_hash = hash_password(payload.password)
            absolute_days = (
                access.remember_days if payload.remember else access.session_absolute_days
            )
            token, row = create_session(
                session,
                user,
                ip=ip,
                user_agent=user_agent,
                idle_hours=access.session_idle_hours,
                absolute_days=absolute_days,
            )
            _record_attempt(
                session,
                identifier=identifier,
                ip=ip,
                success=True,
                user_id=user.id,
                reason="ok",
            )
            csrf = new_csrf_token()
            result = LoginOut(
                user=_user_out(user),
                csrf_token=csrf,
                session_id=row.id,
                expires_at=row.expires_at,
            )

    if result is None:
        raise ApiError(401, "AUTH_INVALID_CREDENTIALS", GENERIC_LOGIN_ERROR)

    secure = _cookie_secure(settings)
    _set_session_cookie(response, token, max_age=absolute_days * 86400, secure=secure)
    _set_csrf_cookie(response, csrf, secure=secure)
    return result


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> Response:
    with database.transaction() as session:
        if principal.session_id:
            revoke_session(session, principal.user_id, principal.session_id)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    response.status_code = 204
    return response


@router.delete("/me", status_code=204)
def delete_account(
    payload: AccountDeleteIn,
    response: Response,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> Response:
    """Soft-delete the caller's account after password and username confirmation.

    The row survives so analyses and audit events stay attributable, but every
    credential is revoked and the personal fields are replaced.
    """
    with database.transaction() as session:
        user = session.get(User, principal.user_id)
        if user is None:
            raise ApiError(404, "NOT_FOUND", "Account not found.")
        if not verify_password(user.password_hash, payload.password):
            raise ApiError(401, "AUTH_INVALID_CREDENTIALS", "Password is incorrect.")
        if payload.confirm_username.strip().lower() != user.username:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Type your username exactly to confirm deletion.",
            )
        if is_last_admin(session, user):
            raise ApiError(
                409,
                "AUTH_LAST_ADMIN",
                "The last administrator cannot delete their account.",
            )
        soft_delete_account(session, user)

    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    response.status_code = 204
    return response


# --------------------------------------------------------------------------- #
# Password recovery (no email required)
# --------------------------------------------------------------------------- #

RECOVERY_GENERIC_REPLY = (
    "If the account exists and has unused recovery codes, you can reset the "
    "password with one of them."
)


def _recovery_status(session: Any, user_id: str) -> tuple[int, int]:
    total = int(
        session.scalar(
            select(func.count())
            .select_from(RecoveryCode)
            .where(RecoveryCode.user_id == user_id)
        )
        or 0
    )
    remaining = int(
        session.scalar(
            select(func.count())
            .select_from(RecoveryCode)
            .where(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
        )
        or 0
    )
    return total, remaining


@router.get("/recovery-codes", response_model=RecoveryStatusOut)
def recovery_codes_status(
    database: DatabaseDep,
    principal: PrincipalDep,
) -> RecoveryStatusOut:
    with database.session() as session:
        total, remaining = _recovery_status(session, principal.user_id)
    return RecoveryStatusOut(total=total, remaining=remaining)


@router.post("/recovery-codes", response_model=RecoveryCodesOut, status_code=201)
def regenerate_recovery_codes(
    payload: RecoveryRegenerateIn,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> RecoveryCodesOut:
    """Replace every unused code with a fresh set; requires the password."""
    with database.transaction() as session:
        user = session.get(User, principal.user_id)
        if user is None:
            raise ApiError(404, "NOT_FOUND", "Account not found.")
        if not verify_password(user.password_hash, payload.password):
            raise ApiError(401, "AUTH_INVALID_CREDENTIALS", "Password is incorrect.")
        for row in session.scalars(
            select(RecoveryCode).where(
                RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None)
            )
        ):
            row.used_at = utcnow()
        codes = generate_recovery_codes(RECOVERY_CODE_COUNT)
        for code in codes:
            session.add(
                RecoveryCode(
                    user_id=user.id,
                    code_hash=hash_recovery_code(code),
                    created_at=utcnow(),
                )
            )
        session.flush()
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/password/forgot", status_code=202)
def forgot_password(
    payload: RecoveryForgotIn,
    database: DatabaseDep,
    _: CsrfDep,
) -> dict[str, str]:
    """Generic reply: never reveal whether an account exists."""
    with database.session() as session:
        user = _find_user(session, payload.identifier)
        if user is not None and user.is_active:
            # Touch the code table so the reply time does not depend on whether
            # unused codes exist.
            _recovery_status(session, user.id)
    return {"message": RECOVERY_GENERIC_REPLY}


@router.post("/password/reset", status_code=204)
def reset_password(
    payload: RecoveryResetIn,
    database: DatabaseDep,
    _: CsrfDep,
) -> Response:
    """Reset a password with a single-use recovery code.

    The code is consumed only after the new password passes policy, so a typo
    does not burn a code. Remaining codes stay valid, and every session is
    revoked: the account owner has to sign in again.
    """
    with database.transaction() as session:
        user = _find_user(session, payload.identifier)
        if user is None or not user.is_active:
            dummy_verify(payload.recovery_code)
            raise ApiError(401, "AUTH_RECOVERY_CODE_INVALID", "Invalid code or account.")
        history = list(
            session.scalars(
                select(PasswordHistory)
                .where(PasswordHistory.user_id == user.id)
                .order_by(PasswordHistory.created_at.desc())
                .limit(PASSWORD_HISTORY_LIMIT)
            )
        )
        try:
            validate_password(
                payload.new_password,
                username=user.username,
                email=user.email,
                previous_hashes=[row.password_hash for row in history],
            )
        except PasswordPolicyError as exc:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Password does not meet policy.",
                details={"problems": exc.problems},
            ) from exc
        if not consume_recovery_code(session, user.id, payload.recovery_code):
            raise ApiError(401, "AUTH_RECOVERY_CODE_INVALID", "Invalid code or account.")
        new_hash = hash_password(payload.new_password)
        user.password_hash = new_hash
        user.password_changed_at = utcnow()
        user.must_change_password = False
        user.updated_at = utcnow()
        session.add(
            PasswordHistory(
                user_id=user.id,
                password_hash=new_hash,
                created_at=utcnow(),
            )
        )
        revoke_all_sessions(session, user.id)
        session.flush()
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# Invitations (admin)
# --------------------------------------------------------------------------- #


def _invite_out(row: Any) -> InviteOut:
    return InviteOut(
        id=row.id,
        role=row.role,
        expires_at=row.expires_at,
        max_uses=row.max_uses,
        uses=row.uses,
        revoked_at=row.revoked_at,
        created_by=row.created_by,
        created_at=row.created_at,
        usable=invite_problem(row) is None,
    )


@router.get("/invites", response_model=InvitePage)
def invites(database: DatabaseDep, _: AdminDep) -> InvitePage:
    with database.session() as session:
        rows = list_invites(session)
        items = [_invite_out(row) for row in rows]
    return InvitePage(items=items, total=len(items))


@router.post("/invites", response_model=InviteCreated, status_code=201)
def create_invitation(
    payload: InviteCreateIn,
    database: DatabaseDep,
    principal: AdminDep,
    _: CsrfDep,
) -> InviteCreated:
    expires_at = expiry_from_now(payload.expires_hours) if payload.expires_hours else None
    with database.transaction() as session:
        try:
            code, row = create_invite(
                session,
                role=payload.role,
                created_by=principal.user_id,
                expires_at=expires_at,
                max_uses=payload.max_uses,
            )
        except InviteError as exc:
            raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
        return InviteCreated(
            id=row.id,
            code=code,
            role=row.role,
            expires_at=row.expires_at,
            max_uses=row.max_uses,
            uses=row.uses,
            created_at=row.created_at,
        )


@router.delete("/invites/{invite_id}", status_code=204)
def revoke_invitation(
    invite_id: str,
    database: DatabaseDep,
    _: AdminDep,
    __: CsrfDep,
) -> Response:
    with database.transaction() as session:
        row = revoke_invite(session, invite_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", f"Invite {invite_id} not found.")
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# Current account
# --------------------------------------------------------------------------- #


@router.get("/me", response_model=MeOut)
def me(principal: PrincipalDep) -> MeOut:
    user = UserOut(
        id=principal.user_id,
        username=principal.username,
        email=principal.email,
        display_name=principal.display_name,
        role=principal.role,
        status="active",
        must_change_password=principal.must_change_password,
        created_at=principal.created_at,
    )
    return MeOut(
        user=user,
        session_id=principal.session_id,
        token_id=principal.token_id,
        scopes=list(principal.scopes),
        is_admin=principal.is_admin,
    )


@router.patch("/me", response_model=UserOut)
def update_profile(
    payload: ProfileUpdate,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> UserOut:
    supplied = payload.model_fields_set
    if not supplied:
        raise ApiError(422, "VALIDATION_ERROR", "Nothing to update.")
    try:
        display_name = (
            validate_display_name(payload.display_name)
            if "display_name" in supplied and payload.display_name is not None
            else None
        )
        email = validate_email(payload.email) if "email" in supplied else None
    except IdentityPolicyError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
    with database.transaction() as session:
        user = session.get(User, principal.user_id)
        if user is None:
            raise ApiError(404, "NOT_FOUND", "Account not found.")
        if email and email != user.email:
            taken = session.scalar(
                select(User.id).where(func.lower(User.email) == email, User.id != user.id)
            )
            if taken:
                raise ApiError(409, "AUTH_EMAIL_TAKEN", "That email address is already registered.")
        if "email" in supplied:
            user.email = email
        if display_name is not None:
            user.display_name = display_name
        user.updated_at = utcnow()
        session.flush()
        return _user_out(user)


@router.post("/password", status_code=204)
def change_password(
    payload: PasswordChangeIn,
    request: Request,
    response: Response,
    database: DatabaseDep,
    principal: PrincipalDep,
    settings: SettingsDep,
    _: CsrfDep,
) -> Response:
    session_token = ""
    absolute_days = settings.app.access.session_absolute_days
    with database.transaction() as session:
        user = session.get(User, principal.user_id)
        if user is None:
            raise ApiError(404, "NOT_FOUND", "Account not found.")
        if principal.token_id is not None:
            raise ApiError(403, "FORBIDDEN", "Use the web session to change your password.")
        if not verify_password(user.password_hash, payload.current_password):
            raise ApiError(401, "AUTH_INVALID_CREDENTIALS", "Current password is incorrect.")
        history = list(
            session.scalars(
                select(PasswordHistory)
                .where(PasswordHistory.user_id == user.id)
                .order_by(PasswordHistory.created_at.desc())
                .limit(PASSWORD_HISTORY_LIMIT)
            )
        )
        try:
            validate_password(
                payload.new_password,
                username=user.username,
                email=user.email,
                previous_hashes=[row.password_hash for row in history],
            )
        except PasswordPolicyError as exc:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Password does not meet policy.",
                details={"problems": exc.problems},
            ) from exc

        new_hash = hash_password(payload.new_password)
        user.password_hash = new_hash
        user.password_changed_at = utcnow()
        user.must_change_password = False
        user.updated_at = utcnow()
        session.add(
            PasswordHistory(
                user_id=user.id,
                password_hash=new_hash,
                created_at=utcnow(),
            )
        )
        revoke_all_sessions(session, user.id, except_session_id=principal.session_id)
        # Rotate the caller's own session: a cookie stolen before the change must
        # stop working, while the person who changed the password stays signed in.
        session_token, _row = rotate_session(
            session,
            principal.session_id,
            user,
            ip=_client_ip(request, settings.app.access.trust_proxy),
            user_agent=request.headers.get("user-agent"),
            absolute_days=absolute_days,
        )

    csrf = new_csrf_token()
    secure = _cookie_secure(settings)
    if session_token:
        _set_session_cookie(
            response,
            session_token,
            max_age=absolute_days * 86400,
            secure=secure,
        )
    _set_csrf_cookie(response, csrf, secure=secure)
    response.status_code = 204
    return response


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #


@router.get("/sessions", response_model=SessionPage)
def sessions(
    database: DatabaseDep,
    principal: PrincipalDep,
) -> SessionPage:
    with database.session() as session:
        rows = list_sessions(session, principal.user_id)
    return SessionPage(
        items=[
            SessionOut(
                id=row.id,
                ip=row.ip,
                user_agent=row.user_agent,
                created_at=row.created_at,
                last_seen_at=row.last_seen_at,
                expires_at=row.expires_at,
                current=row.id == principal.session_id,
            )
            for row in rows
        ]
    )


@router.delete("/sessions/{session_id}", status_code=204)
def remove_session(
    session_id: str,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> Response:
    with database.transaction() as session:
        revoked = revoke_session(session, principal.user_id, session_id)
    if not revoked:
        raise ApiError(404, "NOT_FOUND", "Session not found.")
    return Response(status_code=204)


@router.post("/sessions/revoke-all", status_code=204)
def revoke_everywhere(
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> Response:
    with database.transaction() as session:
        revoke_all_sessions(session, principal.user_id)
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# API tokens
# --------------------------------------------------------------------------- #


def _token_out(row: Any) -> TokenOut:
    return TokenOut(
        id=row.id,
        name=row.name,
        scopes=json.loads(row.scopes) if row.scopes else [],
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


@router.get("/tokens", response_model=TokenPage)
def tokens(database: DatabaseDep, principal: PrincipalDep) -> TokenPage:
    with database.session() as session:
        rows = list_api_tokens(session, principal.user_id)
    return TokenPage(items=[_token_out(row) for row in rows])


@router.post("/tokens", response_model=TokenCreated, status_code=201)
def create_token(
    payload: TokenCreateIn,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> TokenCreated:
    if principal.token_id is not None:
        held = set(principal.scopes)
        if not held & {"write", "admin"}:
            raise ApiError(
                403,
                "FORBIDDEN",
                "This API token cannot create tokens.",
                details={"scopes": list(principal.scopes)},
            )
        requested = set(payload.scopes)
        if "admin" not in held and not requested.issubset(held):
            raise ApiError(
                403,
                "FORBIDDEN",
                "A token cannot grant scopes it does not hold.",
                details={
                    "scopes": list(principal.scopes),
                    "requested_scopes": sorted(requested),
                },
            )
    with database.transaction() as session:
        try:
            plaintext, row = create_api_token(
                session,
                principal.user_id,
                name=payload.name.strip(),
                scopes=payload.scopes,
                expires_days=payload.expires_days,
            )
        except ValueError as exc:
            raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
        base = _token_out(row)
    return TokenCreated(**base.model_dump(), token=plaintext)


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(
    token_id: str,
    database: DatabaseDep,
    principal: PrincipalDep,
    _: CsrfDep,
) -> Response:
    with database.transaction() as session:
        revoked = revoke_api_token(session, principal.user_id, token_id)
    if not revoked:
        raise ApiError(404, "NOT_FOUND", "API token not found.")
    return Response(status_code=204)


__all__ = ["router"]
