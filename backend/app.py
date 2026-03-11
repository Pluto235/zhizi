from __future__ import annotations

import logging
import os
import random
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from werkzeug.exceptions import HTTPException

from backend.auth.pam_auth import PamAuthenticator
from backend.data.sophon_lines import SOPHON_LINES
from backend.logging_utils import configure_logging
from backend.services.dashboard import DashboardService


@dataclass
class ProtonConfig:
    host: str = os.getenv("PROTON_HOST", "0.0.0.0")
    port: int = int(os.getenv("PROTON_PORT", "8765"))
    secret_key: str | None = os.getenv("PROTON_SECRET_KEY")
    refresh_seconds: int = int(os.getenv("PROTON_REFRESH_SECONDS", "3"))
    snapshot_cache_seconds: int = int(os.getenv("PROTON_SNAPSHOT_CACHE_SECONDS", "2"))
    title: str = "Sophon Proton"
    pam_service: str = os.getenv("PROTON_PAM_SERVICE", "sshd")
    session_cookie_secure: bool = os.getenv("PROTON_SESSION_COOKIE_SECURE", "0") == "1"
    session_lifetime_minutes: int = int(os.getenv("PROTON_SESSION_LIFETIME_MINUTES", "720"))
    login_rate_limit_attempts: int = int(os.getenv("PROTON_LOGIN_RATE_LIMIT_ATTEMPTS", "8"))
    login_rate_limit_window_seconds: int = int(os.getenv("PROTON_LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300"))


class LoginAttemptLimiter:
    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self._max_attempts = max(1, max_attempts)
        self._window_seconds = max(10, window_seconds)
        self._lock = Lock()
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def is_limited(self, key: str) -> bool:
        with self._lock:
            attempts = self._prune(key)
            return len(attempts) >= self._max_attempts

    def record_failure(self, key: str) -> None:
        with self._lock:
            attempts = self._prune(key)
            attempts.append(monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def _prune(self, key: str) -> deque[float]:
        now = monotonic()
        attempts = self._attempts.setdefault(key, deque())
        while attempts and now - attempts[0] > self._window_seconds:
            attempts.popleft()
        if not attempts:
            self._attempts[key] = deque()
        return self._attempts[key]


class ProtonUser(UserMixin):
    def __init__(self, username: str, full_name: str = "") -> None:
        self.id = username
        self.full_name = full_name or username


def create_app(config: ProtonConfig | None = None) -> Flask:
    config = config or ProtonConfig()
    logger = configure_logging()
    service = DashboardService(cache_ttl_seconds=config.snapshot_cache_seconds)
    authenticator = PamAuthenticator(service=config.pam_service)
    attempt_limiter = LoginAttemptLimiter(
        max_attempts=config.login_rate_limit_attempts,
        window_seconds=config.login_rate_limit_window_seconds,
    )

    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    app.config["SECRET_KEY"] = config.secret_key or service.secret_key
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = config.session_cookie_secure
    app.config["REMEMBER_COOKIE_HTTPONLY"] = True
    app.config["REMEMBER_COOKIE_SAMESITE"] = "Lax"
    app.config["REMEMBER_COOKIE_SECURE"] = config.session_cookie_secure
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=config.session_lifetime_minutes)
    app.config["PROTON_CONFIG"] = config
    app.config["PROTON_LOGGER"] = logger
    app.extensions["proton_service"] = service
    app.extensions["proton_authenticator"] = authenticator
    app.extensions["proton_login_limiter"] = attempt_limiter

    login_manager = LoginManager()
    login_manager.login_view = "login"
    login_manager.session_protection = "strong"
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> ProtonUser:
        return ProtonUser(user_id)

    def ensure_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = token_urlsafe(24)
            session["_csrf_token"] = token
        return token

    def validate_csrf() -> None:
        sent_token = request.form.get("csrf_token", "")
        if not sent_token or sent_token != session.get("_csrf_token"):
            abort(400)

    def login_attempt_key() -> str:
        remote_addr = request.remote_addr or "-"
        username = request.form.get("username", "").strip().lower()
        return f"{remote_addr}:{username}"

    @app.context_processor
    def inject_template_helpers() -> dict[str, str]:
        return {"csrf_token": ensure_csrf_token()}

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))
        error = None
        if request.method == "POST":
            validate_csrf()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            limiter = app.extensions["proton_login_limiter"]
            attempt_key = login_attempt_key()
            if limiter.is_limited(attempt_key):
                app.config["PROTON_LOGGER"].warning("Login rate limited for %s", attempt_key)
                return render_template("login.html", error="登录尝试过多，请稍后再试。", config=config), 429
            try:
                authenticated = app.extensions["proton_authenticator"].authenticate(username, password)
            except Exception:
                app.config["PROTON_LOGGER"].exception("PAM authentication failed unexpectedly for user %s", username)
                authenticated = None
            if authenticated is None:
                limiter.record_failure(attempt_key)
                error = "用户名或密码错误。"
            else:
                limiter.clear(attempt_key)
                session.permanent = True
                ensure_csrf_token()
                login_user(ProtonUser(authenticated.username, authenticated.full_name))
                app.config["PROTON_LOGGER"].info("User %s logged in", authenticated.username)
                return redirect(url_for("dashboard"))
        return render_template(
            "login.html",
            error=error,
            config=config,
            tagline=random.choice(SOPHON_LINES),
        )

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        validate_csrf()
        app.config["PROTON_LOGGER"].info("User %s logged out", current_user.id)
        logout_user()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def dashboard():
        return render_template(
            "dashboard.html",
            config=config,
            current_user=current_user,
            tagline=random.choice(SOPHON_LINES),
        )

    @app.route("/api/dashboard")
    @login_required
    def dashboard_api():
        try:
            return jsonify(app.extensions["proton_service"].get_snapshot())
        except Exception:
            app.config["PROTON_LOGGER"].exception("Dashboard snapshot generation failed")
            return jsonify({"error": "dashboard temporarily unavailable"}), 503

    @app.route("/healthz")
    def healthz():
        service = app.extensions["proton_service"]
        cache_snapshot = getattr(service, "_snapshot_cache", None)
        return jsonify(
            {
                "status": "ok",
                "service": "sophon-proton",
                "cache_available": cache_snapshot is not None,
                "refresh_seconds": config.refresh_seconds,
                "snapshot_cache_seconds": config.snapshot_cache_seconds,
            }
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        if isinstance(error, HTTPException):
            return error
        logging.getLogger("proton").exception("Unhandled application error")
        return render_template("login.html", error="服务暂时不可用。", config=config), 500

    return app
