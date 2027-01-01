"""Trainer dashboard, coaching, and attendance page builders."""

# Trainer request, coaching, and GPS attendance pages.
from django.urls import reverse

from .common import (
    GEOFENCE_JS,
    _bmi_badge,
    _geofence_attendance_card,
    badge,
    checkbox_card,
    csrf_input,
    e,
    form_errors_banner,
    input_field,
    page,
    stat_card,
    table_html,
    textarea_field,
)


# --- Trainer dashboard and assigned-member cards ---
def trainer_dashboard_page(request, data, values=None, errors=None):
    values, errors = values or {}, errors or {}
    trainer = data["trainer"]
    pending = data["pending_requests"]
    members = data["assigned_members"]
    exercises = data["exercises"]
    current = data["current_trainer_session"]
    gym_settings = data["gym_settings"]

    pending_rows = []
    for member in pending:
        display_name = member.user.get_full_name() or member.user.username
        pending_rows.append(
            f'<tr><td><input type="checkbox" form="pending-bulk-form" '
            f'name="selected_members" value="{e(member.pk)}" aria-label="Select {e(display_name)}"></td>'
            f'<td><strong>{e(display_name)}</strong></td>'
            f'<td class="small muted">{e(member.user.email)}<br>{e(member.phone)}</td>'
            f'<td class="nowrap text-end">'
            f'<form method="post" class="inline-form">{csrf_input(request)}'
            '<input type="hidden" name="action" value="approve_request">'
            f'<input type="hidden" name="member_id" value="{e(member.pk)}">'
            '<button class="btn btn-success btn-sm" type="submit">Approve</button></form> '
            f'<form method="post" class="inline-form">{csrf_input(request)}'
            '<input type="hidden" name="action" value="reject_request">'
            f'<input type="hidden" name="member_id" value="{e(member.pk)}">'
            '<button class="btn btn-outline-danger btn-sm" type="submit">Reject</button></form>'
            "</td></tr>"
        )
    if pending_rows:
        pending_html = (
            f'<form id="pending-bulk-form" method="post">{csrf_input(request)}</form>'
            '<div class="row-inline mb-2">'
            '<button class="btn btn-success btn-sm" form="pending-bulk-form" name="action" value="approve_all">Approve All</button>'
            '<button class="btn btn-outline-danger btn-sm" form="pending-bulk-form" name="action" value="reject_all">Reject All</button>'
            '<button class="btn btn-primary btn-sm" form="pending-bulk-form" name="action" value="approve_selected">Approve Selected</button>'
            "</div>"
            + table_html(
                [("Pick", ""), ("Member", ""), ("Contact", ""), ("Actions", "text-end")],
                pending_rows,
            )
        )
    else:
        pending_html = '<p class="muted mb-0">No member requests are waiting for review.</p>'

    member_cards = []
    for member in members:
        latest = getattr(member.user, "todays_attendance", [])
        inside = bool(latest and latest[0].status == "INSIDE_GYM")
        if inside:
            attendance_label = "Currently checked in"
            attendance_variant = "success"
        else:
            attendance_label = "Currently checked out"
            attendance_variant = "secondary"
        selected_ids = {ex.pk for ex in member.selected_exercises}
        choices = "".join(
            checkbox_card(
                "exercises", ex.pk, ex.name, ex.category,
                checked=ex.pk in selected_ids,
                element_id=f"ex-{member.pk}-{ex.pk}",
            )
            for ex in exercises
        ) or '<p class="muted small">No exercises are available.</p>'
        display_name = member.user.get_full_name() or member.user.username
        ex_names = ", ".join(e(x.name) for x in member.selected_exercises) or "Not set"
        member_cards.append(
            '<article class="subcard">'
            f'<div class="row-between"><div><h3 class="section-title mb-0">{e(display_name)}</h3>'
            f'<div class="small muted">{e(member.phone)} · {e(member.user.email)}</div></div>'
            f'{badge(attendance_label, attendance_variant)}</div>'
            f'<div class="small mt-2 mb-2">{e(member.height)} cm · {e(member.weight)} kg · BMI: {_bmi_badge(member.height, member.weight)}</div>'
            f'<p class="small mb-1"><strong>Exercises:</strong> {ex_names}</p>'
            f'<p class="small mb-2"><strong>Diet note:</strong> {e(member.diet_note or "No note yet")}</p>'
            '<details><summary>Update workout and diet plan</summary>'
            f'<form method="post" class="mt-2">{csrf_input(request)}'
            '<input type="hidden" name="action" value="save_workout">'
            f'<input type="hidden" name="member_id" value="{e(member.pk)}">'
            '<fieldset class="fieldset-clean"><legend class="form-label">Exercises</legend>'
            f'<div class="checkbox-grid">{choices}</div></fieldset>'
            f'{textarea_field("diet_note", "Diet and coaching notes", member.diet_note, id_prefix=f"diet_{member.pk}")}'
            '<button class="btn btn-success btn-sm" type="submit">Save coaching plan</button></form></details></article>'
        )
    if not member_cards:
        member_cards.append('<p class="muted mb-0">No active assigned members yet.</p>')

    attendance_card = _geofence_attendance_card(
        request,
        reverse("trainer_attendance"),
        current,
        data["trainer_attendance_records"],
        gym_settings,
        can_check_in=True,
    )
    account_fields = (
        "first_name", "last_name", "email", "phone", "specialization",
        "old_password", "new_password1", "new_password2",
    )
    account_open = ""
    if any(field in errors for field in account_fields):
        account_open = " open"

    if current:
        current_status = f'Inside since {current.check_in_time.strftime("%H:%M")}'
    else:
        current_status = "Checked out"
    content = (
        '<header class="page-header">'
        f'<div><p class="eyebrow">Trainer workspace</p>'
        f'<h1 class="page-title">Welcome, {e(trainer.user.first_name or trainer.user.username)}</h1>'
        f'<p class="subtitle">{e(trainer.specialization)} · {e(trainer.phone)}</p></div>'
        f'{badge(data["today"].strftime("%A, %b %d"), "primary")}</header>'
        f'{form_errors_banner(errors)}'
        '<section class="grid grid-3 mb-3">'
        f'{stat_card("Assigned members", len(members), "Active paid members")}'
        f'{stat_card("Pending requests", len(pending), "Awaiting your review")}'
        f'{stat_card("Your attendance", current_status, "GPS geofence check-in", small_value=True)}'
        "</section>"
        '<div class="grid grid-split-7-5 mb-3">'
        '<section id="requests" class="card">'
        '<p class="eyebrow">Member onboarding</p>'
        '<h2 class="section-title">Pending requests</h2>'
        f"{pending_html}</section>"
        f"{attendance_card}</div>"
        '<section id="members" class="card mb-3">'
        '<p class="eyebrow">Coaching</p>'
        '<h2 class="section-title">Assigned members, BMI & diet notes</h2>'
        '<p class="small muted mb-2">Only members with an approved, non-expired membership are listed here.</p>'
        f'<div class="grid grid-2">{"".join(member_cards)}</div></section>'
        f'<details id="account" class="card"{account_open}><summary>Trainer profile & password</summary>'
        '<div class="grid grid-2 mt-2">'
        f'<div><h3 class="section-title">Update profile</h3><form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="update_profile">'
        '<div class="grid grid-2">'
        f'{input_field("first_name", "First name", values.get("first_name", trainer.user.first_name), "text", errors.get("first_name", ""), "required", id_prefix="trp")}'
        f'{input_field("last_name", "Last name", values.get("last_name", trainer.user.last_name), "text", errors.get("last_name", ""), "required", id_prefix="trp")}'
        f'{input_field("email", "Email", values.get("email", trainer.user.email), "email", errors.get("email", ""), "required", id_prefix="trp")}'
        f'{input_field("phone", "Nepali mobile number", values.get("phone", trainer.phone), "tel", errors.get("phone", ""), "required", id_prefix="trp")}'
        '</div>'
        f'{input_field("specialization", "Specialization", values.get("specialization", trainer.specialization), "text", errors.get("specialization", ""), "required", id_prefix="trp")}'
        '<button class="btn btn-outline-primary" type="submit">Save profile</button></form></div>'
        f'<div><h3 class="section-title">Change password</h3><form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="change_password">'
        + input_field("old_password", "Current password", input_type="password", error=errors.get("old_password", ""), attrs='autocomplete="current-password" required', id_prefix="tpw")
        + input_field("new_password1", "New password", input_type="password", error=errors.get("new_password1", ""), attrs='autocomplete="new-password" required', id_prefix="tpw")
        + input_field("new_password2", "Confirm new password", input_type="password", error=errors.get("new_password2", ""), attrs='autocomplete="new-password" required', id_prefix="tpw")
        + '<button class="btn btn-outline" type="submit">Update password</button></form></div>'
        "</div></details>"
    )
    return page(request, "Trainer dashboard", content, active_nav="overview", extra_body_end=GEOFENCE_JS)
