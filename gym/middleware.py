"""Raw-SQL session authentication and role inactivity timeouts for Gym Flow."""

import time

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect

from . import db


class AnonymousUser:
    is_authenticated = False
    is_anonymous = True
    is_staff = False
    is_superuser = False

    def get_username(self):
        return ""

    def get_full_name(self):
        return ""


# === RAW-SQL AUTHENTICATION ===
# Replaces Django's ORM auth middleware so request.user is loaded via gym.db.
class RawAuthenticationMiddleware:
    """Resolve authenticated users from auth_user exclusively through gym.db."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        db.ensure_db()
        user_id = request.session.get("user_id")
        request.user = db.get_user(user_id) if type(user_id) is int else None
        if request.user is None:
            request.user = AnonymousUser()
            request.session.pop("user_id", None)
            request.session.pop("role", None)
        else:
            request.session["user_id"] = request.user.id
            request.session["role"] = db.user_role(request.user)
        return self.get_response(request)


# === SESSION INACTIVITY TIMEOUTS ===
# Logs out idle users and redirects them to their role's login page.
class RoleSessionTimeoutMiddleware:
    """Enforce 60-minute Trainer and 30-minute Member/Admin inactivity timeouts."""

    session_key = "gymflow_last_activity"
    role_cookie = "gymflow_expired_session_role"
    warning_message = "Session expired due to inactivity. Please log in again."
    login_urls = {
        "admin": "login_admin",
        "trainer": "login_trainer",
        "member": "login_member",
    }
    protected_prefixes = ("/dashboard/", "/attendance/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        was_authenticated = request.user.is_authenticated
        if was_authenticated:
            now = time.time()
            role = request.session.get("role")
            timeout = 3600 if role == "trainer" else settings.SESSION_COOKIE_AGE  # Change Trainer timeout (seconds, 3600 = 60 min) here; Member/Admin use settings.SESSION_COOKIE_AGE.
            last_activity = request.session.get(self.session_key)
            try:
                expired = (
                    last_activity is not None
                    and now - float(last_activity) >= timeout
                )
            except (TypeError, ValueError):
                expired = True

            if expired:
                login_url_name = self.login_urls.get(role, "login_member")
                request.session.flush()
                messages.warning(request, self.warning_message)
                response = redirect(login_url_name)
                self._clear_role_cookie(response)
                return response
            request.session[self.session_key] = now
            request.session.set_expiry(timeout)
        else:
            expired_role = request.COOKIES.get(self.role_cookie)
            login_url_name = self.login_urls.get(expired_role)
            if (
                login_url_name is not None
                and request.path.startswith(self.protected_prefixes)
            ):
                messages.warning(request, self.warning_message)
                response = redirect(login_url_name)
                self._clear_role_cookie(response)
                return response

        response = self.get_response(request)
        if request.session.get("user_id"):
            now = time.time()
            role = request.session.get("role", "member")
            timeout = 3600 if role == "trainer" else settings.SESSION_COOKIE_AGE  # Keep in sync with the timeout value above.
            request.session[self.session_key] = now
            request.session.set_expiry(timeout)
            response.set_cookie(
                self.role_cookie,
                role,
                max_age=2 * timeout,
                secure=request.is_secure(),
                httponly=True,
                samesite="Lax",
                path=settings.SESSION_COOKIE_PATH,
            )
        elif was_authenticated:
            self._clear_role_cookie(response)
        return response

    @classmethod
    def _clear_role_cookie(cls, response):
        response.delete_cookie(
            cls.role_cookie,
            path=settings.SESSION_COOKIE_PATH,
            domain=settings.SESSION_COOKIE_DOMAIN,
            samesite="Lax",
        )
