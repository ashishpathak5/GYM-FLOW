"""Raw-SQL session authentication and role inactivity timeouts for Gym Flow."""

import time

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect

from . import db


# Trainer sessions last one hour without activity.
TRAINER_TIMEOUT_SECONDS = 3600
# Members and admins use Django's default 30-minute session age.
DEFAULT_TIMEOUT_SECONDS = settings.SESSION_COOKIE_AGE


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
        # Load the user's ID from the session and resolve the raw-SQL user record.
        db.ensure_db()
        user_id = request.session.get("user_id")
        if type(user_id) is int:
            request.user = db.get_user(user_id)
        else:
            request.user = None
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
            if role == "trainer":
                timeout = TRAINER_TIMEOUT_SECONDS
            else:
                timeout = DEFAULT_TIMEOUT_SECONDS

            # Compare the saved activity time with this role's timeout.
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
                # Preserve the warning through the redirect, then remove the role cookie.
                messages.warning(request, self.warning_message)
                response = redirect(login_url_name)
                self._clear_role_cookie(response)
                return response
            request.session[self.session_key] = now
            request.session.set_expiry(timeout)
        else:
            # If the browser dropped sessionid, use the longer-lived role cookie once.
            expired_role = request.COOKIES.get(self.role_cookie)
            login_url_name = self.login_urls.get(expired_role)
            if (
                login_url_name is not None
                and request.path.startswith(self.protected_prefixes)
            ):
                messages.warning(request, self.warning_message)
                response = redirect(login_url_name)
                # Clearing the cookie prevents this warning redirect from repeating.
                self._clear_role_cookie(response)
                return response

        response = self.get_response(request)
        if request.session.get("user_id"):
            now = time.time()
            role = request.session.get("role", "member")
            if role == "trainer":
                timeout = TRAINER_TIMEOUT_SECONDS
            else:
                timeout = DEFAULT_TIMEOUT_SECONDS
            request.session[self.session_key] = now
            request.session.set_expiry(timeout)
            # Remember the role longer than the session so expiry can be explained.
            response.set_cookie(
                self.role_cookie,
                role,
                max_age=max(24 * 60 * 60, timeout + 1),
                secure=request.is_secure(),
                httponly=True,
                samesite="Lax",
                path=settings.SESSION_COOKIE_PATH,
            )
        elif was_authenticated:
            # Manual logout must not leave behind an expiry marker.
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
