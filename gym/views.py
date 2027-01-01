"""Core-Python views and role-isolated workflows for Gym Flow (zero ORM/templates/forms)."""

from datetime import date, timedelta
from functools import wraps
import logging
import math
import secrets
import smtplib
import sqlite3
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import BadHeaderError, send_mail
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils import timezone

from . import db, geo, validators
from .middleware import TRAINER_TIMEOUT_SECONDS
from .ui import (
    admin_dashboard_page,
    admin_payments_page,
    admin_settings_page,
    attendance_override_page,
    catalog_index_page,
    catalog_page,
    edit_profile_page,
    invoice_page,
    login_page,
    member_dashboard_page,
    recovery_page,
    registration_page,
    trainer_dashboard_page,
)

logger = logging.getLogger(__name__)

# === AUTHENTICATION & OTP CONFIGURATION ===
PASSWORD_RESET_OTP_LIFETIME = timedelta(minutes=10)  # Change OTP validity & reset-window minutes here.
PASSWORD_RESET_OTP_MAX_ATTEMPTS = 5  # Change max failed OTP tries before lockout here.
PASSWORD_RESET_OTP_LOCKOUT = timedelta(minutes=10)  # Change OTP lockout duration (minutes) here.
PASSWORD_RESET_OTP_RESEND_COOLDOWN = timedelta(seconds=60)  # Change OTP resend wait time (seconds) here.
PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY = "password_reset_pending_user_id"
PASSWORD_RESET_SESSION_KEY = "password_reset_challenge_id"
PASSWORD_RESET_ROLE_SESSION_KEY = "password_reset_role"

ACTIVE_SUBSCRIPTION_REQUIRED_MESSAGE = (
    "Active membership subscription required to request a trainer or workout plan."
)
ATTENDANCE_PLAN_REQUIRED_MESSAGE = (
    "Attendance denied: An active, approved membership is required to check in."
)
ROLE_LOGIN_URLS = {
    "admin": "login_admin",
    "trainer": "login_trainer",
    "member": "login_member",
}
ROLE_DASHBOARD_URLS = {
    "admin": "admin_dashboard",
    "trainer": "trainer_dashboard",
    "member": "member_dashboard",
}


# --- Shared date, session, and role access helpers ---


def _today():
    return timezone.localdate()


def _establish_session(request, user_id, role):
    """Rotate session and persist raw-SQL authenticated identity."""
    request.session.flush()
    request.session["user_id"] = user_id
    request.session["role"] = role
    request.session["gymflow_last_activity"] = time.time()
    if role == "trainer":
        timeout = TRAINER_TIMEOUT_SECONDS
    else:
        timeout = settings.SESSION_COOKIE_AGE
    request.session.set_expiry(timeout)


def _role_dashboard_name(user):
    return ROLE_DASHBOARD_URLS.get(db.user_role(user), "login_member")


def role_required(expected_role):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(ROLE_LOGIN_URLS.get(expected_role, "login_member"))
            if db.user_role(request.user) != expected_role:
                return HttpResponseForbidden(
                    "You do not have permission to access this page."
                )
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def _handle_password_change(request):
    """Validate and update the current authenticated user's password."""
    old_password = request.POST.get("old_password", "")
    new_password = request.POST.get("new_password1", "")
    confirmation = request.POST.get("new_password2", "")
    errors = {}
    if not old_password:
        errors["old_password"] = "This field is required."
    elif not request.user.check_password(old_password):
        errors["old_password"] = "Your old password was entered incorrectly."
    if not new_password:
        errors["new_password1"] = "This field is required."
    if not confirmation:
        errors["new_password2"] = "This field is required."
    elif new_password and new_password != confirmation:
        errors["new_password2"] = "The two password fields did not match."
    if new_password and not errors.get("new_password1") and not errors.get("new_password2"):
        pw_err = validators.validate_password_strength(new_password, user=request.user)
        if pw_err:
            errors["new_password1"] = pw_err
    if errors:
        return False, errors
    db.update_user_password(request.user.id, make_password(new_password))
    return True, {}


def _create_user_account(data, role):
    user_data = dict(data)
    user_data["password"] = make_password(data["password"])
    if role == "member":
        profile_keys = ("phone", "dob", "height", "weight")
    else:
        profile_keys = ("phone", "specialization")
    profile_data = {key: data[key] for key in profile_keys}
    return db.create_user_profile(user_data, role, profile_data)


# --- Shared Member and Trainer geofence attendance handler ---
# Shared handler for Member (/dashboard/member/attendance/) and Trainer (/dashboard/trainer/attendance/) GPS check-in/out.
def _handle_geofence_attendance(request, role, redirect_name):
    """Validate GPS coordinates against gym geofence and record check-in/out."""
    if request.method != "POST":
        return HttpResponseForbidden("Attendance must be submitted using the form.")
    db.auto_checkout_stale_sessions(timezone.localtime())
    today = _today()
    action = request.POST.get("action", "")
    if action not in {"check_in", "check_out"}:
        messages.error(request, "Select a valid attendance action.")
        return redirect(redirect_name)

    if role == "member" and action == "check_in":
        if not db.active_membership_exists(request.user.id, today):
            messages.error(request, ATTENDANCE_PLAN_REQUIRED_MESSAGE)
            return redirect(redirect_name)

    lat, lng, coord_err = validators.validate_coordinates(
        request.POST.get("latitude", ""),
        request.POST.get("longitude", ""),
    )
    if coord_err:
        messages.error(request, coord_err)
        return redirect(redirect_name)

    gym_settings = db.get_settings()
    if gym_settings.gym_latitude is None or gym_settings.gym_longitude is None:
        messages.error(request, "Gym GPS location is not configured yet. Please contact the Admin.")
        return redirect(redirect_name)

    # Compare the GPS point with the gym location before recording attendance.
    distance_m = geo.haversine_distance(
        lat,
        lng,
        gym_settings.gym_latitude,
        gym_settings.gym_longitude,
    )
    allowed_radius = int(gym_settings.allowed_radius_meters)
    # Reject check-ins outside the configured radius and explain the distance.
    if distance_m > allowed_radius:
        messages.error(
            request,
            f"Attendance denied: You are {round(distance_m)}m away from the gym "
            f"(allowed radius: {allowed_radius}m).",
        )
        return redirect(redirect_name)

    now_time = timezone.localtime().time()
    if action == "check_in":
        result = db.check_in_session(
            request.user.id,
            today,
            now_time,
            latitude=lat,
            longitude=lng,
            distance_m=round(distance_m, 2),
            marked_by=request.user.id,
            verification_method="gps",
        )
        if result == "already_inside":
            messages.info(request, "You already have an open check-in session today.")
        else:
            messages.success(
                request,
                f"Check-in recorded successfully ({round(distance_m)}m from gym).",
            )
    else:
        result = db.check_out_session(
            request.user.id,
            today,
            now_time,
            latitude=lat,
            longitude=lng,
            distance_m=round(distance_m, 2),
            marked_by=request.user.id,
            verification_method="gps",
        )
        if result == "not_inside":
            messages.error(request, "You do not have an open session to check out.")
        else:
            messages.success(
                request,
                f"Check-out recorded successfully ({round(distance_m)}m from gym).",
            )
    return redirect(redirect_name)


# --- Public navigation, login, registration, and logout views ---
# Root URL (/) — sends authenticated users to their dashboard, otherwise member login.
def home(request):
    if request.user.is_authenticated:
        target = _role_dashboard_name(request.user)
        if target != "login_member":
            return redirect(target)
    return redirect("login_member")


def legacy_login_redirect(_request):
    return redirect("login_member")


# Handles /login/member/, /login/trainer/, and /login/admin/ using username or email.
def _role_login(request, role):
    dashboard_name = ROLE_DASHBOARD_URLS[role]
    identifier = request.POST.get("identifier", "").strip()
    error = ""
    if request.method == "POST":
        user = db.authenticate_user(identifier, request.POST.get("password", ""))
        if user is not None and db.user_role(user) == role:
            _establish_session(request, user.id, role)
            db.update_last_login(user.id, timezone.now())
            return redirect(dashboard_name)
        error = f"Invalid credentials or this account is not registered as a {role}."
    elif request.user.is_authenticated and db.user_role(request.user) == role:
        return redirect(dashboard_name)
    return login_page(request, role, identifier, error)


def member_login_view(request):
    return _role_login(request, "member")


def trainer_login_view(request):
    return _role_login(request, "trainer")


def admin_login_view(request):
    return _role_login(request, "admin")


# Handles public member signup at /register/ and logs the new member in.
def register_view(request):
    values = request.POST.dict() if request.method == "POST" else {}
    errors = {}
    suggestions = []
    if request.method == "POST":
        data, errors = validators.validate_user_fields(request.POST, db.user_exists)
        profile, profile_errors = validators.validate_member_profile_fields(request.POST, _today())
        errors.update(profile_errors)
        data.update(profile)
        if errors.get("username") == "That username is already taken.":
            suggestions = db.username_suggestions(data["username"])
        if not errors:
            try:
                user_id = _create_user_account(data, "member")
            except sqlite3.IntegrityError:
                errors["_all"] = ["That username or email is already registered. Please try another."]
            else:
                _establish_session(request, user_id, "member")
                messages.success(request, "Your member account is ready. Welcome to Gym Flow!")
                return redirect("member_dashboard")
    return registration_page(request, values, errors, suggestions)


# POST-only logout at /logout/ — clears session and redirects to member login.
def logout_view(request):
    if not request.user.is_authenticated:
        return redirect(settings.LOGIN_URL)
    if request.method != "POST":
        return HttpResponseForbidden("Sign out must be submitted using the form.")
    request.session.flush()
    messages.success(request, "You have been signed out.")
    return redirect("login_member")


# --- Password-reset email helpers ---


def _recovery_email_configuration_is_valid(recipient):
    if not all(
        isinstance(value, str) and value.strip()
        for value in (
            settings.EMAIL_HOST,
            settings.EMAIL_HOST_USER,
            settings.EMAIL_HOST_PASSWORD,
        )
    ):
        return False
    if (
        not isinstance(settings.EMAIL_PORT, int)
        or not 1 <= settings.EMAIL_PORT <= 65535
        or not isinstance(settings.EMAIL_TIMEOUT, int)
        or settings.EMAIL_TIMEOUT <= 0
        or not isinstance(settings.EMAIL_USE_TLS, bool)
        or not isinstance(settings.EMAIL_USE_SSL, bool)
        or (settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL)
    ):
        return False
    return (
        validators.validate_email_address(settings.EMAIL_HOST_USER)
        and validators.validate_email_address(settings.DEFAULT_FROM_EMAIL)
        and validators.validate_email_address(recipient)
    )


def _clear_password_reset_challenge(user_id):
    db.save_password_challenge(
        user_id,
        {
            "otp_hash": "",
            "issued_at": None,
            "failed_attempts": 0,
            "locked_until": None,
            "verified_at": None,
        },
    )


def _normalize_reset_role(raw_role):
    role = str(raw_role or "").strip().lower()
    return role if role in ROLE_LOGIN_URLS else None


def _otp_resend_remaining_seconds(challenge, now):
    """Return integer seconds (0..60) left before another OTP may be emailed."""
    if challenge is None or challenge.issued_at is None:
        return 0
    elapsed = (now - challenge.issued_at).total_seconds()
    cooldown = PASSWORD_RESET_OTP_RESEND_COOLDOWN.total_seconds()
    if elapsed < 0:
        return int(cooldown)
    return max(0, math.ceil(cooldown - elapsed))


def _otp_wait_message(remaining_seconds):
    suffix = "" if remaining_seconds == 1 else "s"
    return f"Please wait {remaining_seconds} second{suffix} before requesting a new verification code."


def _issue_and_send_otp(request, user, role, now):
    """Generate a CSPRNG 6-digit OTP, store its hash, email it, and update session."""
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    db.save_password_challenge(
        user.id,
        {
            "otp_hash": "",
            "issued_at": now,
            "failed_attempts": 0,
            "locked_until": None,
            "verified_at": None,
        },
    )
    try:
        sent_count = send_mail(
            "Gym Flow Password Reset Verification Code",
            (
                f"Your Gym Flow password reset verification code is {otp_code}. "
                "It expires exactly 10 minutes after it was generated. "
                "If you did not request this, you can ignore this email."
            ),
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except (
        BadHeaderError,
        ImportError,
        ImproperlyConfigured,
        OSError,
        smtplib.SMTPException,
        ValueError,
    ) as error:
        logger.error("Password reset email delivery failed (%s).", type(error).__name__)
        _clear_password_reset_challenge(user.id)
        return False
    if sent_count != 1:
        logger.error("Password reset email backend did not send one email.")
        _clear_password_reset_challenge(user.id)
        return False

    db.save_password_challenge(user.id, {"otp_hash": make_password(otp_code)})
    resolved_role = role or db.user_role(db.get_user(user.id)) or "member"
    request.session[PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY] = user.id
    request.session[PASSWORD_RESET_ROLE_SESSION_KEY] = resolved_role
    return True


# --- Password reset and OTP views ---
# Step 1 (/forgot-password/) sends a hashed six-digit code by email.
def forgot_password_view(request):
    email = request.POST.get("email", "").strip()
    role = _normalize_reset_role(
        request.POST.get("role") if request.method == "POST" else request.GET.get("role")
    )
    if request.method == "POST":
        request.session.pop(PASSWORD_RESET_SESSION_KEY, None)
        request.session.pop(PASSWORD_RESET_ROLE_SESSION_KEY, None)
        if not email:
            return recovery_page(
                request, "forgot", {"email": email}, {"email": "This field is required."}, role=role
            )
        if not validators.validate_email_address(email):
            return recovery_page(
                request, "forgot", {"email": email}, {"email": "Enter a valid email address."}, role=role
            )
        users = db.matching_users_for_recovery(email, role=role)
        if not users:
            messages.error(
                request,
                "No account was found for that email address. Check the address or contact support.",
            )
            return recovery_page(request, "forgot", {"email": email}, role=role)
        if len(users) != 1:
            messages.error(
                request,
                "This email address is associated with multiple accounts. Please contact support.",
            )
            return recovery_page(request, "forgot", {"email": email}, role=role)
        user = users[0]
        if not user.is_active:
            messages.error(request, "This account cannot request a password reset. Please contact support.")
            return recovery_page(request, "forgot", {"email": email}, role=role)
        if not _recovery_email_configuration_is_valid(user.email):
            messages.error(request, "Password reset email is not configured. Please contact support.")
            return recovery_page(request, "forgot", {"email": email}, role=role)

        now = timezone.now()
        challenge = db.get_password_challenge(user.id)
        if challenge is not None and challenge.locked_until and challenge.locked_until > now:
            messages.error(request, "Too many incorrect codes. Please wait before requesting another.")
            return recovery_page(request, "forgot", {"email": email}, role=role)
        remaining = _otp_resend_remaining_seconds(challenge, now)
        # OTP 60-second resend cooldown check.
        if remaining > 0:
            messages.info(request, _otp_wait_message(remaining))
            return recovery_page(request, "forgot", {"email": email}, role=role)

        if not _issue_and_send_otp(request, user, role, now):
            messages.error(request, "Unable to send a password reset email right now. Please try again later.")
            return recovery_page(request, "forgot", {"email": email}, role=role)
        messages.success(request, "A verification code has been sent to your registered email address.")
        return redirect("verify_otp")
    return recovery_page(request, "forgot", {"email": email}, role=role)


# Step 2 checks the OTP, resend timer, expiry, and failed-attempt lockout.
def verify_otp_view(request):
    user_id = request.session.get(PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY)
    role = _normalize_reset_role(request.session.get(PASSWORD_RESET_ROLE_SESSION_KEY))
    if type(user_id) is not int:
        messages.error(request, "Request a password reset code before verifying it.")
        return redirect("forgot_password")
    user = db.get_user(user_id)
    if user is None:
        request.session.pop(PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY, None)
        request.session.pop(PASSWORD_RESET_ROLE_SESSION_KEY, None)
        messages.error(request, "The reset code is invalid or expired.")
        return redirect("forgot_password")

    now = timezone.now()
    challenge = db.get_password_challenge(user.id)
    remaining = _otp_resend_remaining_seconds(challenge, now)
    if request.method != "POST":
        return recovery_page(
            request, "verify", email=user.email, role=role, remaining_seconds=remaining
        )

    if request.POST.get("action") == "resend":
        if challenge is not None and challenge.locked_until and challenge.locked_until > now:
            messages.error(request, "Too many incorrect codes. Please wait before requesting another.")
            return redirect("verify_otp")
        if not _recovery_email_configuration_is_valid(user.email):
            messages.error(request, "Password reset email is not configured. Please contact support.")
            return redirect("verify_otp")
        # OTP 60-second resend cooldown check.
        if remaining > 0:
            messages.warning(request, _otp_wait_message(remaining))
            return redirect("verify_otp")
        if not _issue_and_send_otp(request, user, role, now):
            messages.error(request, "Unable to send a password reset email right now. Please try again later.")
            return redirect("verify_otp")
        messages.success(request, "A new verification code has been sent to your registered email address.")
        return redirect("verify_otp")

    otp = request.POST.get("otp", "").strip()
    if len(otp) != 6 or not otp.isascii() or not otp.isdecimal():
        return recovery_page(
            request, "verify", {"otp": otp}, {"otp": "Enter a valid six-digit code."},
            user.email, role=role, remaining_seconds=remaining,
        )

    errors = {}
    if challenge is None:
        errors["otp"] = "The reset code is invalid or expired."
    elif challenge.locked_until and challenge.locked_until > now:
        errors["_all"] = ["Too many incorrect codes. Please wait 10 minutes before trying again."]
    elif challenge.failed_attempts >= PASSWORD_RESET_OTP_MAX_ATTEMPTS:
        _clear_password_reset_challenge(user.id)
        errors["otp"] = "The code expired after too many attempts. Request a new code."
    elif challenge.verified_at is not None:
        errors["otp"] = "The reset code has already been used."
    else:
        code_age = now - challenge.issued_at if challenge.issued_at else None
        if (
            not challenge.otp_hash
            or code_age is None
            or code_age < timedelta(0)
            or code_age >= PASSWORD_RESET_OTP_LIFETIME
        ):
            _clear_password_reset_challenge(user.id)
            errors["otp"] = "The reset code is invalid or expired."
        elif not check_password(otp, challenge.otp_hash):
            failures = challenge.failed_attempts + 1
            lock_until = (
                now + PASSWORD_RESET_OTP_LOCKOUT
                if failures >= PASSWORD_RESET_OTP_MAX_ATTEMPTS
                else None
            )
            db.save_password_challenge(
                user.id,
                {"failed_attempts": failures, "locked_until": lock_until},
            )
            if lock_until:
                errors["_all"] = ["Too many incorrect codes. Please wait 10 minutes before trying again."]
            else:
                errors["otp"] = "The reset code is invalid or expired."
        else:
            db.save_password_challenge(
                user.id,
                {
                    "otp_hash": "",
                    "verified_at": now,
                    "failed_attempts": 0,
                    "locked_until": None,
                },
            )
            request.session.cycle_key()
            request.session[PASSWORD_RESET_SESSION_KEY] = challenge.id
            request.session[PASSWORD_RESET_ROLE_SESSION_KEY] = role or db.user_role(user) or "member"
            request.session.pop(PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY, None)
            messages.success(request, "Your verification code was confirmed.")
            return redirect("reset_password")
    return recovery_page(
        request, "verify", {"otp": otp}, errors,
        user.email, role=role, remaining_seconds=remaining,
    )


# Step 3 saves the new password during the verified reset window.
def reset_password_view(request):
    challenge_id = request.session.get(PASSWORD_RESET_SESSION_KEY)
    session_role = _normalize_reset_role(request.session.get(PASSWORD_RESET_ROLE_SESSION_KEY))
    if type(challenge_id) is not int:
        messages.error(request, "Verify a password reset code before continuing.")
        return redirect("forgot_password")
    challenge = db.password_challenge_by_id(challenge_id)
    now = timezone.now()
    age = now - challenge.verified_at if challenge and challenge.verified_at else None
    if (
        challenge is None
        or not challenge.is_active
        or age is None
        or age < timedelta(0)
        or age >= PASSWORD_RESET_OTP_LIFETIME
    ):
        request.session.pop(PASSWORD_RESET_SESSION_KEY, None)
        request.session.pop(PASSWORD_RESET_ROLE_SESSION_KEY, None)
        messages.error(request, "Your verified reset session expired. Request a new code.")
        return redirect("forgot_password")

    errors = {}
    if request.method == "POST":
        new_password = request.POST.get("new_password", "")
        confirm_password = request.POST.get("confirm_password", "")
        if not new_password:
            errors["new_password"] = "This field is required."
        if not confirm_password:
            errors["confirm_password"] = "This field is required."
        elif new_password and new_password != confirm_password:
            errors["confirm_password"] = "The passwords do not match."
        if not errors:
            user = db.get_user(challenge.user_id)
            pw_err = validators.validate_password_strength(new_password, user=user)
            if pw_err:
                errors["new_password"] = pw_err
        if not errors:
            consumed = db.consume_verified_password_reset(
                challenge_id,
                challenge.user_id,
                make_password(new_password),
                now,
                PASSWORD_RESET_OTP_LIFETIME,
            )
            if not consumed:
                request.session.pop(PASSWORD_RESET_SESSION_KEY, None)
                request.session.pop(PASSWORD_RESET_ROLE_SESSION_KEY, None)
                messages.error(request, "Your verified reset session expired. Request a new code.")
                return redirect("forgot_password")
            login_name = ROLE_LOGIN_URLS.get(
                session_role or db.user_role(db.get_user(challenge.user_id)),
                "login_member",
            )
            request.session.pop(PASSWORD_RESET_SESSION_KEY, None)
            request.session.pop(PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY, None)
            request.session.pop(PASSWORD_RESET_ROLE_SESSION_KEY, None)
            request.session.cycle_key()
            messages.success(request, "Your password has been reset. You can now sign in.")
            return redirect(login_name)
    return recovery_page(request, "reset", errors=errors, role=session_role)


# --- Member dashboard, profile, payment, and attendance views ---
# Handles Member GPS check-in/out POST at /dashboard/member/attendance/.
@role_required("member")
def member_attendance_view(request):
    return _handle_geofence_attendance(request, "member", "member_dashboard")


# Handles /dashboard/member/ (profile, trainer requests, exercises, eSewa/Khalti payment, password).
# Change expiry warning banner days in gym/ui/member.py -> member_dashboard_page (timedelta(days=7)).
@role_required("member")
def member_dashboard(request):
    today = _today()
    db.auto_checkout_stale_sessions(timezone.localtime())
    payload = db.member_dashboard_payload(request.user.id, today)
    if payload is None:
        return HttpResponseForbidden("Member profile not found.")
    member = payload["member"]
    values, errors = {}, {}

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "update_profile":
            values = request.POST.dict()
            profile, errors = validators.validate_member_profile_fields(request.POST, today)
            if not errors:
                db.update_member_profile(
                    member.id,
                    profile["phone"],
                    profile["dob"],
                    profile["height"],
                    profile["weight"],
                    member.assigned_trainer_id,
                )
                messages.success(request, "Your profile was updated.")
                return redirect("member_dashboard")
        elif action == "request_trainer":
            if not db.active_membership_exists(request.user.id, today):
                messages.error(request, ACTIVE_SUBSCRIPTION_REQUIRED_MESSAGE)
                return redirect("member_dashboard")
            values = request.POST.dict()
            exercise_values = request.POST.getlist("exercises")
            values["exercises"] = exercise_values
            trainer_value = request.POST.get("trainer", "").strip()
            trainer_id = None
            if trainer_value:
                parsed_tid = validators.parse_positive_int_id(trainer_value)
                if parsed_tid is None or db.get_trainer(parsed_tid) is None:
                    errors["trainer"] = "Select a valid trainer."
                else:
                    trainer_id = parsed_tid
            parsed_exercises = []
            for raw_ex in exercise_values:
                ex_id = validators.parse_positive_int_id(raw_ex)
                if ex_id is None:
                    errors["exercises"] = "One or more selected exercises are invalid."
                    break
                parsed_exercises.append(ex_id)
            if not errors:
                ok, result = db.save_member_trainer_request(
                    member, trainer_id, parsed_exercises, timezone.now()
                )
                if not ok:
                    errors["exercises"] = "One or more selected exercises are invalid."
                elif result == "already_assigned":
                    messages.info(request, "You are already assigned to that trainer.")
                    return redirect("member_dashboard")
                elif result == "requested":
                    messages.success(request, "Your trainer request was sent.")
                    return redirect("member_dashboard")
                else:
                    messages.success(request, "Your exercise selections were updated.")
                    return redirect("member_dashboard")
        elif action == "cancel_trainer_request":
            db.cancel_trainer_request(member.id, timezone.now())
            messages.success(request, "Your pending trainer request was cancelled.")
            return redirect("member_dashboard")
        elif action == "pay":
            values = request.POST.dict()
            plan_id = validators.parse_positive_int_id(request.POST.get("plan_id", ""))
            plan = db.get_plan(plan_id) if plan_id else None
            # Reject Cash here even if a member crafts a direct POST request.
            method, method_err = validators.validate_member_payment_method(
                request.POST.get("payment_method", "")
            )
            txn_ref, ref_err = validators.validate_transaction_ref(
                request.POST.get("transaction_ref", "")
            )
            if plan is None:
                errors["plan_id"] = "Choose a valid membership plan."
            if method_err:
                errors["payment_method"] = method_err
            if ref_err:
                errors["transaction_ref"] = ref_err
            elif db.transaction_ref_exists(txn_ref):
                errors["transaction_ref"] = (
                    "This transaction reference ID has already been submitted."
                )
            if not errors:
                try:
                    db.create_online_payment(member.id, plan, method, txn_ref, today)
                except sqlite3.IntegrityError:
                    errors["transaction_ref"] = (
                        "This transaction reference ID has already been submitted."
                    )
                else:
                    messages.success(
                        request,
                        f"{method} payment submitted for verification (Ref: {txn_ref}). "
                        "Your membership will activate once approved by the Admin.",
                    )
                    return redirect("member_dashboard")
        elif action == "change_password":
            ok, errors = _handle_password_change(request)
            if ok:
                messages.success(request, "Your password was changed.")
                return redirect("member_dashboard")
        else:
            messages.error(request, "That action is not available.")

    return member_dashboard_page(request, payload, values, errors)


# --- Trainer dashboard, coaching, and attendance views ---
# Handles Trainer GPS check-in/out POST at /dashboard/trainer/attendance/.
@role_required("trainer")
def trainer_attendance_view(request):
    return _handle_geofence_attendance(request, "trainer", "trainer_dashboard")


# Handles /dashboard/trainer/ (single/bulk requests, workouts & diet notes, profile, password).
@role_required("trainer")
def trainer_dashboard(request):
    today = _today()
    db.auto_checkout_stale_sessions(timezone.localtime())
    trainer = db.get_trainer_by_user_id(request.user.id)
    if trainer is None:
        return HttpResponseForbidden("Trainer profile not found.")
    values, errors = {}, {}

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action in {"approve_request", "reject_request"}:
            member_id = validators.parse_positive_int_id(request.POST.get("member_id", ""))
            decision = "approved" if action == "approve_request" else "rejected"
            processed = (
                db.process_trainer_requests(trainer.id, decision, [member_id], timezone.now())
                if member_id
                else 0
            )
            if not processed:
                messages.error(request, "That trainer request is no longer pending.")
            else:
                messages.success(
                    request,
                    "The member request was approved."
                    if decision == "approved"
                    else "The member request was rejected.",
                )
            return redirect("trainer_dashboard")
        if action in {"approve_all", "reject_all", "approve_selected"}:
            member_ids = None
            if action == "approve_selected":
                submitted = request.POST.getlist("selected_members")
                if "all" not in submitted:
                    parsed_ids = []
                    for raw in submitted:
                        pid = validators.parse_positive_int_id(raw)
                        if pid is None:
                            messages.error(request, "One or more selected members are invalid.")
                            return redirect("trainer_dashboard")
                        parsed_ids.append(pid)
                    if not parsed_ids:
                        messages.error(request, "Select at least one pending member.")
                        return redirect("trainer_dashboard")
                    member_ids = parsed_ids
            decision = "rejected" if action == "reject_all" else "approved"
            count = db.process_trainer_requests(trainer.id, decision, member_ids, timezone.now())
            if not count:
                messages.info(request, "There are no matching pending requests to process.")
            else:
                messages.success(
                    request,
                    f"{'Approved' if decision == 'approved' else 'Rejected'} {count} trainer request"
                    f"{'' if count == 1 else 's'}.",
                )
            return redirect("trainer_dashboard")
        if action == "save_workout":
            member_id = validators.parse_positive_int_id(request.POST.get("member_id", ""))
            if not member_id or not db.member_is_active_assigned_to(member_id, trainer.id, today):
                return HttpResponseForbidden("Member is not currently assigned to this trainer.")
            raw_exercises = request.POST.getlist("exercises")
            parsed_exercises = []
            for raw_ex in raw_exercises:
                ex_id = validators.parse_positive_int_id(raw_ex)
                if ex_id is None:
                    messages.error(request, "One or more selected exercises are invalid.")
                    return redirect("trainer_dashboard")
                parsed_exercises.append(ex_id)
            diet_note = request.POST.get("diet_note", "").strip()
            if len(diet_note) > 2000:
                messages.error(request, "Diet note must be at most 2000 characters.")
                return redirect("trainer_dashboard")
            if not db.update_diet_and_exercises(
                member_id, parsed_exercises, diet_note
            ):
                messages.error(request, "One or more selected exercises are invalid.")
            else:
                messages.success(request, "Workout and diet notes saved.")
            return redirect("trainer_dashboard")
        if action == "update_profile":
            values = request.POST.dict()
            user_data, errors = validators.validate_user_fields(
                request.POST,
                db.user_exists,
                exclude_user_id=trainer.user_id,
                require_password=False,
                keep_username=trainer.user.username,
            )
            profile_data, profile_errors = validators.validate_trainer_profile_fields(request.POST)
            errors.update(profile_errors)
            if not errors:
                db.update_trainer_admin(
                    trainer.id,
                    trainer.user_id,
                    user_data["first_name"],
                    user_data["last_name"],
                    user_data["email"],
                    profile_data["phone"],
                    profile_data["specialization"],
                )
                messages.success(request, "Your trainer profile was updated.")
                return redirect("trainer_dashboard")
        elif action == "change_password":
            ok, errors = _handle_password_change(request)
            if ok:
                messages.success(request, "Your password was changed.")
                return redirect("trainer_dashboard")
        else:
            messages.error(request, "That action is not available.")

    payload = db.trainer_dashboard_payload(request.user.id, today)
    if payload is None:
        return HttpResponseForbidden("Trainer profile not found.")
    return trainer_dashboard_page(request, payload, values, errors)


# --- Payment invoice view (owning Member or Admin only) ---
def invoice_view(request, payment_id):
    if not request.user.is_authenticated:
        return redirect("login_member")
    role = db.user_role(request.user)
    if role not in {"member", "admin"}:
        return HttpResponseForbidden("You do not have permission to view invoices.")
    payment = db.payment_invoice_for_user(payment_id, request.user, role)
    if payment is None:
        return HttpResponseForbidden("Invoice not found.")
    return invoice_page(request, payment, db.get_settings())


# --- Admin dashboard and account-management view ---
# Handles /dashboard/admin/ (KPIs, attendance logs, member/trainer/catalog quick-add & delete).
@role_required("admin")
def admin_dashboard(request):
    db.auto_checkout_stale_sessions(timezone.localtime())
    today = _today()
    form_errors, form_values = {}, {}

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action in {"add_member", "add_trainer"}:
            form_values[action] = request.POST.dict()
            data, errors = validators.validate_user_fields(request.POST, db.user_exists)
            if action == "add_member":
                profile, profile_errors = validators.validate_member_profile_fields(request.POST, today)
            else:
                profile, profile_errors = validators.validate_trainer_profile_fields(request.POST)
            errors.update(profile_errors)
            data.update(profile)
            if not errors:
                try:
                    _create_user_account(data, "member" if action == "add_member" else "trainer")
                except sqlite3.IntegrityError:
                    errors["_all"] = ["A record with that username or email already exists."]
            if errors:
                form_errors[action] = errors
            else:
                messages.success(request, "The new record was added successfully.")
                return redirect("admin_dashboard")
        elif action in {"add_equipment", "add_exercise"}:
            form_values[action] = request.POST.dict()
            kind = "equipment" if action == "add_equipment" else "exercise"
            data, errors = validators.validate_catalog_fields(kind, request.POST, db.catalog_name_exists)
            if not errors:
                try:
                    db.catalog_save(kind, data)
                except sqlite3.IntegrityError:
                    errors["_all"] = ["A record with that name already exists."]
            if errors:
                form_errors[action] = errors
            else:
                messages.success(request, "The new record was added successfully.")
                return redirect("admin_dashboard")
        elif action in {"delete_member", "delete_trainer"}:
            role = "member" if action == "delete_member" else "trainer"
            object_id = validators.parse_positive_int_id(request.POST.get(f"{role}_id", ""))
            deleted = db.admin_delete_user(object_id, role) if object_id else False
            if deleted:
                messages.success(
                    request,
                    "Member account and related records were permanently deleted."
                    if role == "member"
                    else "Trainer account and related requests were permanently deleted.",
                )
            else:
                messages.error(request, f"That {role} record could not be found.")
            return redirect("admin_dashboard")
        elif action in {"delete_equipment", "delete_exercise"}:
            kind = "equipment" if action == "delete_equipment" else "exercise"
            object_id = validators.parse_positive_int_id(request.POST.get("object_id", ""))
            deleted = db.catalog_delete(kind, object_id) if object_id else 0
            if deleted:
                messages.success(request, "The record was deleted.")
            else:
                messages.error(request, "That record could not be found.")
            return redirect("admin_dashboard")

    selected_date_value = request.GET.get("attendance_date", today.isoformat())
    try:
        selected_date = date.fromisoformat(selected_date_value)
    except ValueError:
        selected_date = today
        messages.error(request, "Enter a valid attendance date.")
    selected_role = request.GET.get("attendance_role", "all")
    if selected_role not in {"all", "member", "trainer"}:
        selected_role = "all"
        messages.error(request, "Select a valid attendance role.")

    context = db.admin_dashboard_data(today, selected_date, selected_role)
    return admin_dashboard_page(request, context, form_errors, form_values)


# --- Admin cash collection and online payment review ---
@role_required("admin")
def admin_payments(request):
    today = _today()
    values, errors = {}, {}

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "collect_cash":
            values = request.POST.dict()
            member_id = validators.parse_positive_int_id(request.POST.get("member_id", ""))
            plan_id = validators.parse_positive_int_id(request.POST.get("plan_id", ""))
            remarks = request.POST.get("remarks", "").strip()
            member = db.get_member(member_id) if member_id else None
            plan = db.get_plan(plan_id) if plan_id else None
            if member is None:
                errors["member_id"] = "Select a valid member."
            if plan is None:
                errors["plan_id"] = "Select a valid membership plan."
            if len(remarks) > 300:
                errors["_all"] = ["Remarks must be at most 300 characters."]
            if not errors:
                payment_id = db.collect_cash_payment(
                    member.id, plan, request.user.id, today, timezone.now(), remarks
                )
                messages.success(
                    request,
                    f"Cash payment GF-{payment_id:06d} recorded for {member.user.get_full_name() or member.user.username}. "
                    f"{plan.name} membership is now active!",
                )
                return redirect("admin_payments")
        elif action in {"approve_payment", "reject_payment"}:
            payment_id = validators.parse_positive_int_id(request.POST.get("payment_id", ""))
            remarks = request.POST.get("remarks", "").strip()[:300]
            decision = "approved" if action == "approve_payment" else "rejected"
            ok, result = (
                db.review_payment(payment_id, decision, request.user.id, today, timezone.now(), remarks)
                if payment_id
                else (False, "not_found")
            )
            if not ok:
                if result == "already_processed":
                    messages.info(request, "This payment has already been processed.")
                else:
                    messages.error(request, "Payment record not found.")
            elif decision == "approved":
                messages.success(request, f"Payment GF-{payment_id:06d} approved and membership activated.")
            else:
                messages.warning(request, f"Payment GF-{payment_id:06d} rejected.")
            return redirect("admin_payments")
        else:
            messages.error(request, "That payment action is not available.")

    return admin_payments_page(
        request,
        db.list_pending_payments(),
        db.list_all_payments(),
        db.list_members(today=today),
        db.list_plans(),
        db.total_approved_revenue(),
        values,
        errors,
    )


# --- Admin gym and geofence settings ---
# Handles /dashboard/admin/settings/ (gym name, GPS coordinates, allowed radius, wallet IDs).
@role_required("admin")
def admin_settings(request):
    settings_row = db.get_settings()
    values, errors = {}, {}
    if request.method == "POST":
        # Handle the email form alone so gym settings remain unchanged.
        if request.POST.get("action") == "update_admin_email":
            submitted_email = request.POST.get("admin_email", "")
            values = {"admin_email": submitted_email}
            email, email_error = validators.validate_admin_recovery_email(
                submitted_email
            )
            if email_error:
                errors["admin_email"] = email_error
                messages.error(request, email_error)
            elif db.user_exists("email", email, exclude_id=request.user.id):
                email_error = "An account with that email already exists."
                errors["admin_email"] = email_error
                messages.error(request, email_error)
            else:
                db.update_admin_email(request.user.id, email)
                messages.success(
                    request, "Admin recovery email updated successfully."
                )
                return redirect("admin_settings")
            return admin_settings_page(request, settings_row, values, errors)

        values = request.POST.dict()
        cleaned, errors = validators.validate_settings_fields(request.POST)
        if not errors:
            db.update_settings(cleaned, timezone.now())
            messages.success(request, "Gym settings saved successfully.")
            return redirect("admin_settings")
    return admin_settings_page(request, settings_row, values, errors)


# --- Admin manual attendance override ---
# Admin-only manual check-in/out override desk at /attendance/manage/.
@role_required("admin")
def attendance_manage(request):
    """Admin-only manual attendance override desk."""
    db.auto_checkout_stale_sessions(timezone.localtime())
    today = _today()
    search_query = request.GET.get("q", "").strip()

    if request.method == "POST":
        action = request.POST.get("action", "")
        target_type = request.POST.get("target_type", "")
        target_id = validators.parse_positive_int_id(request.POST.get("target_id", ""))
        if action not in {"check_in", "check_out"} or target_type not in {"member", "trainer", "admin"} or not target_id:
            messages.error(request, "Select a valid attendance action and person.")
            return redirect("attendance_manage")

        raw_lat = request.POST.get("latitude", "").strip()
        raw_lng = request.POST.get("longitude", "").strip()
        lat, lng, distance_m = None, None, None
        if raw_lat or raw_lng:
            lat, lng, coord_err = validators.validate_coordinates(raw_lat, raw_lng)
            if coord_err:
                messages.error(request, coord_err)
                return redirect("attendance_manage")
            gs = db.get_settings()
            if gs.gym_latitude is not None and gs.gym_longitude is not None:
                distance_m = round(
                    geo.haversine_distance(lat, lng, gs.gym_latitude, gs.gym_longitude), 2
                )

        table = {
            "member": "gym_memberprofile",
            "trainer": "gym_trainerprofile",
            "admin": "gym_adminprofile",
        }[target_type]
        profile = db.get_record_by_id(table, target_id)
        if profile is None:
            messages.error(request, "Select a valid attendance action and person.")
            return redirect("attendance_manage")
        target_user = db.get_user(profile.user_id)
        display = target_user.get_full_name() or target_user.username if target_user else "User"
        now_time = timezone.localtime().time()

        if action == "check_in":
            result = db.check_in_session(
                profile.user_id,
                today,
                now_time,
                latitude=lat,
                longitude=lng,
                distance_m=distance_m,
                marked_by=request.user.id,
                verification_method="admin_override",
            )
            if result == "already_inside":
                messages.info(request, f"{display} is already checked in.")
            else:
                messages.success(request, f"Manual override check-in recorded for {display}.")
        else:
            result = db.check_out_session(
                profile.user_id,
                today,
                now_time,
                latitude=lat,
                longitude=lng,
                distance_m=distance_m,
                marked_by=request.user.id,
                verification_method="admin_override",
            )
            if result == "not_inside":
                messages.error(request, f"{display} does not have an open session to check out.")
            else:
                messages.success(request, f"Manual override check-out recorded for {display}.")
        return redirect("attendance_manage")

    targets = db.attendance_targets(today, search_query)
    return attendance_override_page(request, targets, search_query, today)


# --- Admin catalog and profile editing ---
# Catalog landing page at /dashboard/admin/catalog/.
@role_required("admin")
def admin_catalog(request):
    return catalog_index_page(request)


# Handles create/update/delete for plans, exercises, or equipment at /dashboard/admin/catalog/<kind>/.
@role_required("admin")
def admin_catalog_kind(request, kind):
    if kind not in {"plan", "exercise", "equipment"}:
        return HttpResponseForbidden("Unknown catalog type.")
    values = request.POST.dict() if request.method == "POST" else {}
    errors, editing = {}, None
    if request.method == "POST":
        action = request.POST.get("action", "")
        object_id = validators.parse_positive_int_id(request.POST.get("object_id", ""))
        if action == "delete":
            if not object_id:
                return HttpResponseForbidden("Select a valid catalog record.")
            try:
                deleted = db.catalog_delete(kind, object_id)
            except sqlite3.IntegrityError:
                messages.error(request, "This record is in use by existing payments and cannot be deleted.")
                return redirect("admin_catalog_kind", kind=kind)
            if deleted:
                messages.success(request, "The record was deleted.")
            else:
                messages.error(request, "Catalog record not found.")
            return redirect("admin_catalog_kind", kind=kind)
        if action not in {"create", "update"}:
            return HttpResponseForbidden("Select a valid catalog action.")
        if action == "update":
            if not object_id:
                return HttpResponseForbidden("Select a valid catalog record.")
            editing = db.catalog_get(kind, object_id)
            if editing is None:
                return HttpResponseForbidden("Catalog record not found.")
        data, errors = validators.validate_catalog_fields(
            kind, request.POST, db.catalog_name_exists, editing.id if editing else None
        )
        if not errors:
            try:
                db.catalog_save(kind, data, editing.id if editing else None)
            except sqlite3.IntegrityError:
                errors["_all"] = ["A record with that name already exists."]
            else:
                messages.success(request, "The record was saved.")
                return redirect("admin_catalog_kind", kind=kind)
    return catalog_page(
        request, kind, db.catalog_list(kind), editing, values, errors
    )


# Edit form at /dashboard/admin/catalog/<kind>/<object_id>/edit/.
@role_required("admin")
def admin_catalog_edit(request, kind, object_id):
    if kind not in {"plan", "exercise", "equipment"}:
        return HttpResponseForbidden("Unknown catalog type.")
    item = db.catalog_get(kind, object_id)
    if item is None:
        return HttpResponseForbidden("Catalog record not found.")
    values, errors = {}, {}
    if request.method == "POST":
        values = request.POST.dict()
        data, errors = validators.validate_catalog_fields(
            kind, request.POST, db.catalog_name_exists, item.id
        )
        if not errors:
            try:
                db.catalog_save(kind, data, item.id)
            except sqlite3.IntegrityError:
                errors["_all"] = ["A record with that name already exists."]
            else:
                messages.success(request, "The record was saved.")
                return redirect("admin_catalog_kind", kind=kind)
    return catalog_page(
        request, kind, db.catalog_list(kind), item, values, errors
    )


# Admin edit member form at /dashboard/admin/member/<member_id>/edit/.
@role_required("admin")
def admin_edit_member(request, member_id):
    member = db.get_member(member_id)
    if member is None:
        return HttpResponseForbidden("Member not found.")
    values = request.POST.dict() if request.method == "POST" else {}
    errors = {}
    if request.method == "POST":
        data, errors = validators.validate_user_fields(
            request.POST,
            db.user_exists,
            exclude_user_id=member.user_id,
            require_password=False,
            keep_username=member.user.username,
        )
        profile, profile_errors = validators.validate_member_profile_fields(request.POST, _today())
        errors.update(profile_errors)
        trainer_value = request.POST.get("assigned_trainer", "").strip()
        trainer_id = None
        if trainer_value:
            parsed_tid = validators.parse_positive_int_id(trainer_value)
            if parsed_tid is None or db.get_trainer(parsed_tid) is None:
                errors["assigned_trainer"] = "Select a valid trainer."
            else:
                trainer_id = parsed_tid
        if not errors:
            db.update_member_admin(
                member.id,
                member.user_id,
                data["first_name"],
                data["last_name"],
                data["email"],
                profile["phone"],
                profile["dob"],
                profile["height"],
                profile["weight"],
                trainer_id,
            )
            messages.success(request, "Member details were updated.")
            return redirect("admin_dashboard")
    return edit_profile_page(
        request, "member", member, values, errors, db.list_trainers()
    )


# Admin edit trainer form at /dashboard/admin/trainer/<trainer_id>/edit/.
@role_required("admin")
def admin_edit_trainer(request, trainer_id):
    trainer = db.get_trainer(trainer_id)
    if trainer is None:
        return HttpResponseForbidden("Trainer not found.")
    values = request.POST.dict() if request.method == "POST" else {}
    errors = {}
    if request.method == "POST":
        data, errors = validators.validate_user_fields(
            request.POST,
            db.user_exists,
            exclude_user_id=trainer.user_id,
            require_password=False,
            keep_username=trainer.user.username,
        )
        profile, profile_errors = validators.validate_trainer_profile_fields(request.POST)
        errors.update(profile_errors)
        if not errors:
            db.update_trainer_admin(
                trainer.id,
                trainer.user_id,
                data["first_name"],
                data["last_name"],
                data["email"],
                profile["phone"],
                profile["specialization"],
            )
            messages.success(request, "Trainer details were updated.")
            return redirect("admin_dashboard")
    return edit_profile_page(request, "trainer", trainer, values, errors)
