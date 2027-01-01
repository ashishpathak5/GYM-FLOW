"""Shared escaped HTML layout and reusable UI components."""

# Shared layout, CSRF, escaping, and reusable form helpers.
from html import escape

from django.contrib import messages
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.urls import reverse

from .. import db, validators


# --- Browser helpers for GPS forms and the 60-second OTP countdown ---
STYLESHEET_URL = "/static/css/style.css"

# If GPS permission is denied, the form shows the message in this callback.
GEOFENCE_JS = (
    "<script>"
    "(function(){"
    'var f=document.getElementById("geofence-form");'
    "if(!f)return;"
    'f.addEventListener("submit",function(ev){'
    'var lat=f.querySelector("input[name=\'latitude\']");'
    'var lng=f.querySelector("input[name=\'longitude\']");'
    'var msg=document.getElementById("geo-status");'
    "if(lat.value&&lng.value)return;"
    "ev.preventDefault();"
    'if(!navigator.geolocation){if(msg)msg.textContent="Geolocation is not supported by this browser.";return;}'
    'if(msg)msg.textContent="Acquiring GPS location...";'
    "navigator.geolocation.getCurrentPosition("
    "function(p){lat.value=p.coords.latitude.toFixed(6);lng.value=p.coords.longitude.toFixed(6);f.submit();},"
    'function(){if(msg)msg.textContent="Location access denied or unavailable. Enable GPS and try again.";},'
    "{enableHighAccuracy:true,timeout:10000,maximumAge:0}"
    ");});"
    "})();"
    "</script>"
)

SETTINGS_GEO_JS = (
    "<script>"
    "(function(){"
    'var b=document.getElementById("use-current-location");'
    "if(!b)return;"
    'b.addEventListener("click",function(){'
    'var lat=document.getElementById("set_gym_latitude");'
    'var lng=document.getElementById("set_gym_longitude");'
    'var msg=document.getElementById("settings-geo-status");'
    'if(!navigator.geolocation){if(msg)msg.textContent="Geolocation is not supported by this browser.";return;}'
    'if(msg)msg.textContent="Acquiring GPS location...";'
    "navigator.geolocation.getCurrentPosition("
    "function(p){"
    "if(lat)lat.value=p.coords.latitude.toFixed(6);"
    "if(lng)lng.value=p.coords.longitude.toFixed(6);"
    'if(msg)msg.textContent="Location captured. Click Save gym settings.";'
    "},"
    'function(){if(msg)msg.textContent="Location access denied or unavailable. Enable GPS or enter coordinates manually.";},'
    "{enableHighAccuracy:true,timeout:10000,maximumAge:0}"
    ");});"
    "})();"
    "</script>"
)

OTP_TIMER_JS = (
    "<script>"
    "(function(){"
    'var b=document.getElementById("otp-resend-btn");'
    'var t=document.getElementById("otp-countdown-text");'
    'var s=document.getElementById("otp-countdown");'
    "if(!b||!t)return;"
    'var rem=parseInt(t.getAttribute("data-remaining"),10);'
    "if(isNaN(rem)||rem<=0){b.disabled=false;return;}"
    'function fmt(n){var m=Math.floor(n/60),r=n%60;return(m<10?"0":"")+m+":"+(r<10?"0":"")+r;}'
    "function tick(){"
    "if(rem<=0){"
    "clearInterval(iv);"
    "b.disabled=false;"
    'b.textContent="Resend Verification Code";'
    't.textContent="Didn\\u2019t receive the code? You can request a new one now.";'
    "return;}"
    "var lbl=fmt(rem);"
    "if(s)s.textContent=lbl;"
    'b.textContent="Resend Code ("+lbl+")";'
    "rem-=1;}"
    "tick();"
    "var iv=setInterval(tick,1000);"
    "})();"
    "</script>"
)

# --- Escaping, CSRF tokens, and common form controls ---
def e(value):
    if value is None:
        value = ""
    return escape(str(value), quote=True)

def csrf_input(request):
    return f'<input type="hidden" name="csrfmiddlewaretoken" value="{e(get_token(request))}">'

def badge(text, variant="secondary"):
    return f'<span class="badge badge-{e(variant)}">{e(text)}</span>'

def stat_card(label, value, hint="", small_value=False):
    if small_value:
        value_cls = "stat-value stat-value-sm"
    else:
        value_cls = "stat-value"

    if hint:
        hint_html = f'<div class="small muted">{e(hint)}</div>'
    else:
        hint_html = ""
    return (
        f'<article class="card stat-card">'
        f'<div class="stat-label">{e(label)}</div>'
        f'<div class="{value_cls}">{e(value)}</div>'
        f"{hint_html}</article>"
    )

def input_field(name, label, value="", input_type="text", error="", attrs="", id_prefix="id"):
    safe_name = e(name)
    input_id = e(f"{id_prefix}_{name}")
    if attrs:
        safe_attrs = f" {attrs}"
    else:
        safe_attrs = ""

    if input_type == "password":
        value_attr = ""
    else:
        value_attr = f' value="{e(value)}"'

    if error:
        error_html = f'<div class="field-error">{e(error)}</div>'
    else:
        error_html = ""
    return (
        f'<div class="field"><label class="form-label" for="{input_id}">{e(label)}</label>'
        f'<input class="form-control" id="{input_id}" name="{safe_name}" '
        f'type="{e(input_type)}"{value_attr}{safe_attrs}>{error_html}</div>'
    )

def textarea_field(name, label, value="", error="", rows=3, id_prefix="id"):
    input_id = e(f"{id_prefix}_{name}")
    if error:
        error_html = f'<div class="field-error">{e(error)}</div>'
    else:
        error_html = ""
    return (
        f'<div class="field"><label class="form-label" for="{input_id}">{e(label)}</label>'
        f'<textarea class="form-control" id="{input_id}" name="{e(name)}" '
        f'rows="{int(rows)}">{e(value)}</textarea>{error_html}</div>'
    )

def select_field(name, label, options, selected="", error="", required=False, id_prefix="id"):
    input_id = e(f"{id_prefix}_{name}")
    option_rows = []
    for value, text in options:
        if str(value) == str(selected):
            selected_attr = " selected"
        else:
            selected_attr = ""
        option_rows.append(
            f'<option value="{e(value)}"{selected_attr}>{e(text)}</option>'
        )
    choices = "".join(option_rows)

    if required:
        required_attr = " required"
    else:
        required_attr = ""

    if error:
        error_html = f'<div class="field-error">{e(error)}</div>'
    else:
        error_html = ""
    return (
        f'<div class="field"><label class="form-label" for="{input_id}">{e(label)}</label>'
        f'<select class="form-select" id="{input_id}" name="{e(name)}"{required_attr}>'
        f"{choices}</select>{error_html}</div>"
    )

def checkbox_card(name, value, label, subtitle="", checked=False, element_id=None):
    if checked:
        checked_attr = " checked"
    else:
        checked_attr = ""
    input_id = e(element_id or f"{name}-{value}")
    if subtitle:
        subtitle_html = f'<span class="small muted"> — {e(subtitle)}</span>'
    else:
        subtitle_html = ""
    return (
        f'<label class="checkbox-card" for="{input_id}">'
        f'<input type="checkbox" name="{e(name)}" value="{e(value)}" '
        f'id="{input_id}"{checked_attr}>'
        f"<span><strong>{e(label)}</strong>{subtitle_html}</span></label>"
    )

def delete_form(request, action, id_field, object_id, label="Delete", url=""):
    if url:
        action_attr = f' action="{e(url)}"'
    else:
        action_attr = ""
    return (
        f'<form method="post"{action_attr} class="inline-form">{csrf_input(request)}'
        f'<input type="hidden" name="action" value="{e(action)}">'
        f'<input type="hidden" name="{e(id_field)}" value="{e(object_id)}">'
        f'<button class="btn btn-outline-danger btn-sm" type="submit">{e(label)}</button></form>'
    )

def form_errors_banner(errors):
    return "".join(
        f'<div class="alert alert-danger">{e(message)}</div>'
        for message in (errors or {}).get("_all", [])
    )

def table_html(headers, rows_html, empty_message="No records found."):
    headings = []
    for text, css_class in headers:
        if css_class:
            headings.append(f'<th class="{e(css_class)}">{e(text)}</th>')
        else:
            headings.append(f"<th>{e(text)}</th>")
    head = "".join(headings)
    body = (
        "".join(rows_html)
        if rows_html
        else f'<tr><td colspan="{len(headers)}" class="text-center muted">{e(empty_message)}</td></tr>'
    )
    return f'<div class="table-wrap"><table class="table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'

# --- Payment, BMI, and attendance display blocks ---
def _payment_status_badge(status):
    mapping = {
        "approved": ("Approved", "success"),
        "pending": ("Pending", "warning"),
        "rejected": ("Rejected", "danger"),
    }
    label, variant = mapping.get(status, (status, "secondary"))
    return badge(label, variant)

def _bmi_badge(height_cm, weight_kg):
    bmi, category, variant = validators.calculate_bmi(height_cm, weight_kg)
    if bmi is None:
        return badge("N/A", "secondary")
    return f'<strong>{e(bmi)}</strong> {badge(category, variant)}'

def _format_distance(distance_m):
    if distance_m is None:
        return "—"
    return f"{round(float(distance_m))}m"

def _attendance_list(records, empty_text):
    rows = []
    for record in records:
        if record.check_out_time:
            end = record.check_out_time.strftime("%H:%M")
        else:
            end = "now"

        dist_parts = []
        if getattr(record, "check_in_distance_m", None) is not None:
            dist_parts.append(f"in: {_format_distance(record.check_in_distance_m)}")
        if getattr(record, "check_out_distance_m", None) is not None:
            dist_parts.append(f"out: {_format_distance(record.check_out_distance_m)}")
        dist_text = " · ".join(dist_parts)
        if getattr(record, "verification_method", "gps") == "gps":
            method_variant = "info"
        else:
            method_variant = "warning"
        meta = f'{e(record.get_status_display())}'
        if dist_text:
            meta += f" · {e(dist_text)}"
        rows.append(
            f'<li class="list-row"><div><strong>{e(record.date)}</strong> '
            f'{badge(record.get_method_display(), method_variant)}'
            f'<div class="small muted">{meta}</div></div>'
            f'<span class="small nowrap">{e(record.check_in_time.strftime("%H:%M"))}–{e(end)}</span></li>'
        )
    inner = "".join(rows) or f'<li class="small muted">{e(empty_text)}</li>'
    return f'<ul class="list-clean">{inner}</ul>'


# --- Shared geofence attendance card ---
def _geofence_attendance_card(request, action_url, current_session, records, gym_settings, can_check_in=True, blocked_reason=""):
    if gym_settings:
        gym_name = gym_settings.gym_name
        radius = gym_settings.allowed_radius_meters
    else:
        gym_name = "Gym Flow"
        radius = 150

    if current_session:
        if current_session.check_in_distance_m is not None:
            dist_suffix = (
                f" ({_format_distance(current_session.check_in_distance_m)} from gym)"
            )
        else:
            dist_suffix = ""
        status_html = (
            f'<div class="alert alert-success mb-2"><strong>Checked in</strong> since '
            f'{e(current_session.check_in_time.strftime("%H:%M"))}{e(dist_suffix)}.</div>'
        )
        form_html = (
            f'<form id="geofence-form" method="post" action="{e(action_url)}">{csrf_input(request)}'
            '<input type="hidden" name="action" value="check_out">'
            '<input type="hidden" name="latitude" value="">'
            '<input type="hidden" name="longitude" value="">'
            '<button class="btn btn-danger btn-block" type="submit">Check Out (GPS)</button>'
            '<p id="geo-status" class="form-hint mb-0"></p></form>'
        )
    elif not can_check_in:
        status_html = f'<div class="alert alert-warning mb-2">{e(blocked_reason)}</div>'
        form_html = '<button class="btn btn-outline btn-block btn-disabled" type="button" disabled>Check In Locked (Active Plan Required)</button>'
    else:
        status_html = '<div class="subcard muted mb-2">You are currently checked out.</div>'
        form_html = (
            f'<form id="geofence-form" method="post" action="{e(action_url)}">{csrf_input(request)}'
            '<input type="hidden" name="action" value="check_in">'
            '<input type="hidden" name="latitude" value="">'
            '<input type="hidden" name="longitude" value="">'
            '<button class="btn btn-success btn-block" type="submit">Check In (GPS)</button>'
            '<p id="geo-status" class="form-hint mb-0"></p></form>'
        )
    return (
        '<section id="attendance" class="card">'
        '<div class="row-between mb-1"><p class="eyebrow mb-0">Geofence check-in</p>'
        f'{badge(f"Radius: {radius}m", "info")}</div>'
        '<h2 class="section-title">Gym attendance</h2>'
        f'<p class="small muted mb-2">Must be within <strong>{e(radius)}m</strong> of {e(gym_name)}. '
        "Sessions auto-close after 1 hour or at midnight.</p>"
        f"{status_html}{form_html}"
        f'<hr class="hr"><h3 class="small strong mb-1">Recent sessions</h3>'
        f'{_attendance_list(records, "No attendance recorded yet.")}</section>'
    )


# --- Sidebar navigation links ---
def _sidebar(request, active_nav=""):
    role = db.user_role(request.user)
    if role == "admin":
        pending_pay_count = db.pending_payment_count()
    else:
        pending_pay_count = 0
    if role == "admin":
        items = [
            ("admin_dashboard", "", "OV", "Overview", "overview", 0),
            ("admin_payments", "", "PY", "Payments", "payments", pending_pay_count),
            ("attendance_manage", "", "AT", "Attendance override", "attendance", 0),
            ("admin_catalog", "", "CA", "Plans & catalog", "catalog", 0),
            ("admin_settings", "", "ST", "Gym settings", "settings", 0),
        ]
    elif role == "trainer":
        items = [
            ("trainer_dashboard", "", "OV", "Overview", "overview", 0),
            ("trainer_dashboard", "#requests", "RQ", "Pending requests", "", 0),
            ("trainer_dashboard", "#members", "ME", "Assigned members", "", 0),
            ("trainer_dashboard", "#attendance", "AT", "GPS attendance", "", 0),
            ("trainer_dashboard", "#account", "AC", "Profile & password", "", 0),
        ]
    else:
        items = [
            ("member_dashboard", "", "OV", "Overview", "overview", 0),
            ("member_dashboard", "#attendance", "AT", "GPS attendance", "", 0),
            ("member_dashboard", "#membership", "MB", "Membership & pay", "", 0),
            ("member_dashboard", "#trainer", "TR", "Trainer & workouts", "", 0),
            ("member_dashboard", "#payments", "PY", "Payment history", "", 0),
            ("member_dashboard", "#account", "AC", "Profile & password", "", 0),
        ]
    links = []
    for name, anchor, code, label, key, count in items:
        if active_nav and key == active_nav:
            active_cls = " active"
        else:
            active_cls = ""

        if count > 0:
            count_html = f'<span class="sidebar-badge">{count}</span>'
        else:
            count_html = ""

        links.append(
            f'<a class="sidebar-link{active_cls}" href="{e(reverse(name))}{e(anchor)}">'
            f'<span class="sidebar-link-main"><span class="sidebar-symbol">{code}</span>'
            f'<span>{e(label)}</span></span>{count_html}</a>'
        )
    user = request.user
    display = user.get_full_name() or user.get_username()
    role_label = {"admin": "Administrator", "trainer": "Trainer", "member": "Member"}.get(role, "")
    return (
        '<aside class="app-sidebar">'
        '<a class="sidebar-brand" href="/"><span class="brand-mark">GYM</span> FLOW</a>'
        '<div class="sidebar-caption">Workspace</div>'
        f'<nav class="sidebar-nav" aria-label="Dashboard navigation">{"".join(links)}</nav>'
        f'<div class="sidebar-user"><div class="sidebar-user-name">{e(display)}</div>'
        f'<div class="sidebar-role">{e(role_label)} account</div>'
        f'<form method="post" action="{e(reverse("logout"))}">{csrf_input(request)}'
        '<button class="btn btn-outline-light btn-sm btn-block" type="submit">Sign out</button>'
        "</form></div></aside>"
    )

# --- Flash message banners ---
def _messages_html(request):
    items = []
    for msg in messages.get_messages(request):
        tag = msg.tags
        if tag == "error":
            css = "danger"
        elif tag in {"success", "warning", "info"}:
            css = tag
        else:
            css = "info"
        items.append(f'<div class="alert alert-{css}">{e(msg)}</div>')
    if not items:
        return ""
    return f'<div class="alerts" aria-live="polite">{"".join(items)}</div>'

# --- Authenticated and public page shells ---
def page(request, title, content, active_nav="", extra_body_end=""):
    if request.user.is_authenticated:
        role = db.user_role(request.user)
        role_label = {"admin": "Admin", "trainer": "Trainer", "member": "Member"}.get(role, "Workspace")
        user_name = request.user.get_full_name() or request.user.get_username()
        shell = (
            f'<div class="app-shell">{_sidebar(request, active_nav)}'
            '<div class="app-main">'
            '<header class="app-topbar">'
            f'<a class="app-topbar-brand" href="/">Gym Flow '
            f'<span class="app-topbar-sub">/ {e(role_label)} workspace</span></a>'
            f'<div class="row-inline">{badge(user_name, "primary")}'
            f'<form method="post" action="{e(reverse("logout"))}" class="inline-form mobile-only">'
            f'{csrf_input(request)}'
            '<button class="btn btn-outline btn-sm" type="submit">Logout</button>'
            "</form></div></header>"
            f'<main class="page-content">{_messages_html(request)}{content}</main>'
            '<footer class="app-footer">Gym Flow · Fitness and membership management</footer>'
            "</div></div>"
        )
    else:
        shell = (
            '<nav class="public-navbar"><div class="public-navbar-inner">'
            '<a class="brand" href="/"><span class="brand-mark">GYM</span> FLOW</a>'
            '<div class="public-nav-links">'
            '<a class="public-nav-link" href="/login/member/">Member</a>'
            '<a class="public-nav-link" href="/login/trainer/">Trainer</a>'
            '<a class="public-nav-link" href="/login/admin/">Admin</a>'
            '<a class="btn btn-success btn-sm" href="/register/">Join Gym Flow</a>'
            "</div></div></nav>"
            f'<main class="public-main">{_messages_html(request)}{content}</main>'
            '<footer class="app-footer">Gym Flow · Fitness and membership management</footer>'
        )
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="description" content="Gym Flow membership and fitness management">'
        f'<title>{e(title)} · Gym Flow</title>'
        f'<link rel="stylesheet" href="{STYLESHEET_URL}">'
        f"</head><body>{shell}{extra_body_end}</body></html>"
    )
    return HttpResponse(document)
