"""Email and password accounts. Active only when DATABASE_URL is set."""
import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
import time
import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field

from app.core.log import log_event
from app.services.trial_service import TrialError, trial_manager
from app.services.trial_store import password_resets as resets, sessions, users

router = APIRouter(prefix="/auth")
_attempts: dict[str, list[float]] = {}


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)


def _engine():
    return trial_manager.store.engine if trial_manager.store else None


def _fail(status: int, code: str, message: str) -> TrialError:
    return TrialError(status_code=status, code=code, message=message)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _hash(password: str, salt: bytes) -> str:
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{key.hex()}"


COOKIE = "cc_session"


def current_user(request: Request) -> str | None:
    engine = _engine()
    if not engine:
        return None
    token = request.cookies.get(COOKIE, "")
    # CSRF: a cross-site page cannot set a custom header without a CORS grant (there is none).
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "code-court":
        raise _fail(403, "CSRF", "Request rejected.")
    with engine.connect() as db:
        user = db.scalar(sa.select(sessions.c.user_id).where(
            sessions.c.token_hash == _digest(token),
            sessions.c.expires_at > datetime.now(timezone.utc)))
    if not user:
        raise _fail(401, "UNAUTHENTICATED", "Sign in to continue.")
    _limit(user, 120)  # Per user per minute, per process.
    return user


def _cookie(response: Response, token: str) -> dict:
    response.set_cookie(COOKIE, token, max_age=7 * 24 * 3600, httponly=True, samesite="lax",
                        secure=os.getenv("COOKIE_SECURE", "true") != "false", path="/api")
    return {"ok": True}


def _verification(db, user_id: str) -> str:
    """Stores a hashed single-use token and returns the link to send."""
    token = secrets.token_urlsafe(32)
    db.execute(users.update().where(users.c.id == user_id).values(
        verify_hash=_digest(token), verify_expires=datetime.now(timezone.utc) + timedelta(hours=24)))
    return f"{os.getenv('APP_URL', 'http://localhost:5173')}/#verify={token}"


def _start_session(db, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(sessions.delete().where(sessions.c.expires_at <= datetime.now(timezone.utc)))
    db.execute(sessions.insert().values(
        token_hash=_digest(token), user_id=user_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    return token


def _limit(email: str, maximum: int = 5) -> None:
    now = time.monotonic()
    if len(_attempts) > 10_000:  # bound memory against many distinct emails
        for key in [k for k, v in _attempts.items() if not v or now - v[-1] >= 60]:
            del _attempts[key]
    recent = [t for t in _attempts.get(email, []) if now - t < 60]
    if len(recent) >= maximum:
        raise _fail(429, "LIMIT", "Too many attempts. Wait a minute.")
    _attempts[email] = [*recent, now]


@router.post("/register", status_code=201)
def register(body: Credentials, response: Response, tasks: BackgroundTasks):
    if not _engine():
        raise _fail(404, "AUTH_DISABLED", "Accounts are not enabled.")
    email = body.email.lower()
    _limit(email)
    if _smtp_incomplete():
        raise _fail(503, "EMAIL_MISCONFIGURED", "Registration is unavailable: email is not set up.")
    user_id = uuid.uuid4().hex
    try:
        with _engine().begin() as db:
            db.execute(users.insert().values(
                id=user_id, email=email, password_hash=_hash(body.password, os.urandom(16))))
            if os.getenv("SMTP_HOST"):  # Verification needs a way to send email.
                db.execute(users.update().where(users.c.id == user_id).values(verified=False))
                tasks.add_task(send_email, email, _verification(db, user_id), "Verify your email")
                return {"ok": True, "verify": True}
            token = _start_session(db, user_id)
        return _cookie(response, token)
    except sa.exc.IntegrityError:
        raise _fail(409, "EMAIL_TAKEN", "That email is already registered.") from None


@router.post("/login")
def login(body: Credentials, response: Response, tasks: BackgroundTasks):
    if not _engine():
        raise _fail(404, "AUTH_DISABLED", "Accounts are not enabled.")
    email = body.email.lower()
    _limit(email)
    with _engine().begin() as db:
        row = db.execute(sa.select(users).where(users.c.email == email)).first()
        stored = row.password_hash if row else _hash("x", b"0" * 16)
        salt = bytes.fromhex(stored.split(":")[0])
        if not hmac.compare_digest(_hash(body.password, salt), stored) or not row:
            raise _fail(401, "BAD_CREDENTIALS", "Email or password is wrong.")
        if not row.verified:  # Correct password: resend the link.
            tasks.add_task(send_email, email, _verification(db, row.id), "Verify your email")
            return {"ok": True, "verify": True}
        token = _start_session(db, row.id)
    return _cookie(response, token)


@router.get("/me")
def me(user: str | None = Depends(current_user)):
    return {"required": user is not None}


@router.post("/logout")
def logout(request: Request, response: Response, user: str | None = Depends(current_user)):
    if user:
        with _engine().begin() as db:
            db.execute(sessions.delete().where(
                sessions.c.token_hash == _digest(request.cookies.get(COOKIE, ""))))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class Reset(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    password: str = Field(min_length=8, max_length=128)


def send_email(to: str, link: str, subject: str = "Reset your Code Court password") -> None:
    """SMTP with STARTTLS. Without SMTP_HOST nothing is sent and the link is never logged."""
    if not os.getenv("SMTP_HOST"):
        return
    try:
        _deliver(to, link, subject)
    except Exception as exc:  # never log the address or link
        log_event("email_error", error_category=type(exc).__name__)


def _smtp_incomplete() -> bool:
    names = ("SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "APP_URL")
    return bool(os.getenv("SMTP_HOST")) and not all(os.getenv(n) for n in names)


def _deliver(to: str, link: str, subject: str) -> None:
    message = EmailMessage()
    message["From"], message["To"] = os.environ["SMTP_FROM"], to
    message["Subject"] = subject
    message.set_content(f"This link works once and expires soon:\n{link}")
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    context = ssl.create_default_context()  # verify the server certificate
    client = (smtplib.SMTP_SSL(host, port, timeout=15, context=context) if port == 465
              else smtplib.SMTP(host, port, timeout=15))
    with client as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


@router.post("/forgot")
def forgot(body: Email, tasks: BackgroundTasks):
    email = body.email.lower()
    _limit("forgot:" + email, 3)
    if _engine():
        with _engine().begin() as db:
            user_id = db.scalar(sa.select(users.c.id).where(users.c.email == email))
            if user_id:
                token = secrets.token_urlsafe(32)
                db.execute(resets.delete().where(resets.c.user_id == user_id))
                db.execute(resets.insert().values(
                    token_hash=_digest(token), user_id=user_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=30)))
                base = os.getenv("APP_URL", "http://localhost:5173")
                tasks.add_task(send_email, email, f"{base}/#reset={token}")
    return {"ok": True}  # Same answer whether or not the account exists.


@router.post("/reset")
def reset_password(body: Reset):
    engine = _engine()
    invalid = _fail(400, "BAD_TOKEN", "This reset link is invalid or has expired.")
    if not engine:
        raise invalid
    digest = _digest(body.token)
    with engine.begin() as db:
        user_id = db.scalar(sa.select(resets.c.user_id).where(
            resets.c.token_hash == digest, resets.c.expires_at > datetime.now(timezone.utc)))
        # The delete makes the token single-use even for concurrent requests.
        if not user_id or not db.execute(resets.delete().where(resets.c.token_hash == digest)).rowcount:
            raise invalid
        db.execute(users.update().where(users.c.id == user_id).values(
            password_hash=_hash(body.password, os.urandom(16)), verified=True))
        db.execute(sessions.delete().where(sessions.c.user_id == user_id))
    return {"ok": True}


class Verify(BaseModel):
    token: str = Field(min_length=20, max_length=100)


@router.post("/verify")
def verify_email(body: Verify):
    if _engine():
        with _engine().begin() as db:
            done = db.execute(users.update().where(
                users.c.verify_hash == _digest(body.token),
                users.c.verify_expires > datetime.now(timezone.utc),
            ).values(verified=True, verify_hash=None, verify_expires=None)).rowcount
        if done:
            return {"ok": True}
    raise _fail(400, "BAD_TOKEN", "This verification link is invalid or has expired.")
