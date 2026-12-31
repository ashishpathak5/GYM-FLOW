"""Login, signup, and account-recovery page builders."""

# Viva: all public account and password recovery pages are built here.
from django.urls import reverse

from .common import OTP_TIMER_JS, csrf_input, e, form_errors_banner, input_field, page


# Login and password recovery.
def login_page(request, role, identifier="", error=""):
    role_title = role.title()
    tabs = "".join(
        f'<a class="role-tab{" active" if r == role else ""}" href="{e(reverse("login_" + r))}">'
        f"{r.title()}</a>"
        for r in ("member", "trainer", "admin")
    )
    error_html = f'<div class="alert alert-danger mb-2">{e(error)}</div>' if error else ""
    register_link = '<a href="/register/">Create member account</a>' if role == "member" else '<a href="/login/member/">Member sign in</a>'
    content = (
        '<div class="auth-center"><section class="card card-lg auth-card">'
        f'<div class="role-tabs">{tabs}</div>'
        '<p class="eyebrow">Gym Flow access</p>'
        f'<h1 class="page-title">{e(role_title)} sign in</h1>'
        '<p class="subtitle mb-3">Sign in with your username or registered email.</p>'
        f'{error_html}<form method="post" action="{e(reverse("login_" + role))}">'
        f"{csrf_input(request)}"
        + input_field("identifier", "Username or email", identifier, attrs='autocomplete="username" required')
        + input_field("password", "Password", input_type="password", attrs='autocomplete="current-password" required')
        + '<button class="btn btn-primary btn-lg btn-block" type="submit">Sign in</button></form>'
        + f'<div class="row-between mt-3 small"><a href="/forgot-password/?role={e(role)}">Forgot password?</a>{register_link}</div>'
        + "</section></div>"
    )
    return page(request, f"{role_title} sign in", content)

def recovery_page(request, mode, values=None, errors=None, email="", role=None, remaining_seconds=0):
    values, errors = values or {}, errors or {}
    valid_role = role if role in {"member", "trainer", "admin"} else None
    login_href = reverse(f"login_{valid_role}") if valid_role else reverse("login_member")
    forgot_href = f"/forgot-password/?role={e(valid_role)}" if valid_role else "/forgot-password/"
    hidden_role = f'<input type="hidden" name="role" value="{e(valid_role)}">' if valid_role else ""
    extra_js = ""
    if mode == "forgot":
        title, heading, intro, action, button = (
            "Forgot password",
            "Forgot your password?",
            "Enter the email address registered to your account. We will send you a 6-digit verification code.",
            "forgot_password",
            "Send Verification Code",
        )
        fields = hidden_role + input_field(
            "email", "Email", values.get("email", ""), "email",
            errors.get("email", ""), 'autocomplete="email" required',
        )
        extra = f'<p class="text-center small mt-3 mb-0"><a href="{e(login_href)}">Back to sign in</a></p>'
    elif mode == "verify":
        title, heading, intro, action, button = (
            "Verify reset code",
            "Verify your code",
            f"Enter the 6-digit code sent to {email}. It expires 10 minutes after generation.",
            "verify_otp",
            "Verify Code",
        )
        fields = input_field(
            "otp", "Verification code", values.get("otp", ""), "text",
            errors.get("otp", ""),
            'inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" required',
        )
        rem = max(0, int(remaining_seconds))
        mmss = f"{rem // 60:02d}:{rem % 60:02d}"
        if rem > 0:
            timer_html = (
                f'<p class="small muted text-center mt-2 mb-1" id="otp-countdown-text" '
                f'data-remaining="{rem}" aria-live="polite">'
                f'You can request a new code in <strong id="otp-countdown">{mmss}</strong></p>'
            )
            resend_btn = (
                f'<button class="btn btn-outline btn-block" id="otp-resend-btn" '
                f'type="submit" disabled>Resend Code ({mmss})</button>'
            )
        else:
            timer_html = (
                '<p class="small muted text-center mt-2 mb-1" id="otp-countdown-text" '
                'data-remaining="0" aria-live="polite">'
                'Didn’t receive the code? You can request a new one now.</p>'
            )
            resend_btn = (
                '<button class="btn btn-outline btn-block" id="otp-resend-btn" '
                'type="submit">Resend Verification Code</button>'
            )
        extra = (
            f'{timer_html}'
            f'<form method="post" action="{e(reverse("verify_otp"))}" class="mt-2">{csrf_input(request)}'
            '<input type="hidden" name="action" value="resend">'
            f'{resend_btn}</form>'
            f'<p class="text-center small mt-3 mb-0"><a href="{forgot_href}">Use a different email</a></p>'
        )
        extra_js = OTP_TIMER_JS
    else:
        title, heading, intro, action, button = (
            "Choose a new password",
            "Choose a new password",
            "Your verification code is confirmed. Choose a strong new password for your account.",
            "reset_password",
            "Save New Password",
        )
        fields = input_field(
            "new_password", "New password", input_type="password",
            error=errors.get("new_password", ""), attrs='autocomplete="new-password" required',
        )
        fields += input_field(
            "confirm_password", "Confirm new password", input_type="password",
            error=errors.get("confirm_password", ""), attrs='autocomplete="new-password" required',
        )
        extra = ""
    content = (
        '<div class="auth-center"><section class="card card-lg auth-card">'
        '<p class="eyebrow">Account recovery</p>'
        f'<h1 class="page-title">{e(heading)}</h1>'
        f'<p class="subtitle mb-3">{e(intro)}</p>'
        f'{form_errors_banner(errors)}'
        f'<form method="post" action="{e(reverse(action))}" novalidate>{csrf_input(request)}'
        f'{fields}<button class="btn btn-primary btn-lg btn-block" type="submit">{e(button)}</button></form>'
        f"{extra}</section></div>"
    )
    return page(request, title, content, extra_body_end=extra_js)


# Member account registration.
def registration_page(request, values=None, errors=None, suggestions=()):
    values, errors = values or {}, errors or {}
    definitions = [
        ("username", "Username", "text", "required"),
        ("first_name", "First name", "text", "required"),
        ("last_name", "Last name", "text", "required"),
        ("email", "Email", "email", "required"),
        ("password", "Password", "password", "required"),
        ("phone", "Mobile number (97/98XXXXXXXX)", "tel", 'placeholder="9841234567" required'),
        ("dob", "Date of birth", "date", "required"),
        ("height", "Height (cm)", "number", 'min="50" max="249.99" step="0.01" required'),
        ("weight", "Weight (kg)", "number", 'min="30" max="400" step="0.01" required'),
    ]
    fields = "".join(
        input_field(name, label, values.get(name, ""), typ, errors.get(name, ""), attrs, id_prefix="reg")
        for name, label, typ, attrs in definitions
    )
    suggestion_html = ""
    if suggestions:
        chips = " ".join(f"<code>{e(s)}</code>" for s in suggestions)
        suggestion_html = f'<div class="form-hint mb-2">Available username suggestions: {chips}</div>'
    content = (
        '<div class="auth-center"><section class="card card-lg auth-card-wide">'
        '<p class="eyebrow">Start your fitness journey</p>'
        '<h1 class="page-title">Create a member account</h1>'
        '<p class="subtitle mb-3">All fields are required. You can subscribe to a plan via eSewa, Khalti, or Cash at the desk after signing in.</p>'
        f'{form_errors_banner(errors)}'
        f'<form method="post" action="/register/" novalidate>{csrf_input(request)}'
        f'<div class="grid grid-2">{fields}</div>'
        f"{suggestion_html}"
        '<div class="row-inline mt-3">'
        '<button class="btn btn-success btn-lg" type="submit">Create account</button>'
        '<a class="btn btn-outline btn-lg" href="/login/member/">I already have an account</a>'
        "</div></form></section></div>"
    )
    return page(request, "Create account", content)
