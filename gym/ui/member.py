"""Member dashboard, membership, payment, and attendance pages."""

# Member-facing profile, billing, coaching, and GPS pages.
from datetime import timedelta

from django.urls import reverse

from .. import db, validators
from .common import (
    GEOFENCE_JS,
    _geofence_attendance_card,
    _payment_status_badge,
    badge,
    checkbox_card,
    csrf_input,
    e,
    form_errors_banner,
    input_field,
    page,
    select_field,
    stat_card,
    table_html,
)



# --- Member dashboard and 7-day expiry warning banner ---
def member_dashboard_page(request, data, values=None, errors=None):
    values, errors = values or {}, errors or {}
    member = data["member"]
    current = data["current_payment"]
    expired_payment = data["latest_expired_payment"]
    gym_settings = data["gym_settings"]
    today = data["today"]

    # Calculate the BMI value and category shown on the dashboard.
    bmi_val, bmi_cat, _ = validators.calculate_bmi(member.height, member.weight)
    if bmi_val is not None:
        bmi_card_value = f"{bmi_val} ({bmi_cat})"
    else:
        bmi_card_value = "N/A"

    # Show a renewal reminder during the final seven days of a membership.
    banners = []
    if current and current.expiry_date <= today + timedelta(days=7):  # Change expiry warning banner window (days) here.
        days_left = (current.expiry_date - today).days
        if days_left == 0:
            when = "today"
        elif days_left == 1:
            when = "in 1 day"
        else:
            when = f"in {days_left} days"
        banners.append(
            f'<div class="alert alert-warning"><strong>Renewal reminder:</strong> '
            f'Your {e(current.plan.name)} membership expires {e(when)} ({e(current.expiry_date)}). '
            "Submit a renewal payment below to stay active.</div>"
        )
    elif expired_payment:
        banners.append(
            f'<div class="alert alert-danger"><strong>Membership expired:</strong> '
            f'Your {e(expired_payment.plan.name)} plan expired on {e(expired_payment.expiry_date)}. '
            "Trainer requests and GPS attendance are locked until a new payment is approved.</div>"
        )

    # Keep selected exercises visible if another field fails validation.
    raw_selected = values.get("exercises")
    if isinstance(raw_selected, (list, tuple, set)):
        selected_exercise_ids = {str(x) for x in raw_selected}
    else:
        selected_exercise_ids = {str(ex.pk) for ex in member.selected_exercises}

    trainer_options = [("", "Keep current trainer / update exercises only")]
    trainer_options.extend(
        (t.pk, f"{t.user.get_full_name() or t.user.username} ({t.specialization})")
        for t in data["trainers"]
    )
    exercise_choices = "".join(
        checkbox_card(
            "exercises", ex.pk, ex.name, ex.category,
            checked=str(ex.pk) in selected_exercise_ids,
            element_id=f"member-exercise-{ex.pk}",
        )
        for ex in data["exercises"]
    ) or '<p class="muted mb-0">No exercises are available yet.</p>'

    latest_request = data["latest_request"]
    if member.pending_trainer:
        req_state = f'{badge("Pending", "warning")} {e(member.pending_trainer)}'
    elif latest_request:
        req_state = f'{badge(latest_request.get_status_display(), "info")} {e(latest_request.trainer)}'
    else:
        req_state = '<span class="muted">No pending request</span>'
    cancel_form = ""
    if member.pending_trainer:
        cancel_form = (
            f'<form method="post" class="mb-2">{csrf_input(request)}'
            '<input type="hidden" name="action" value="cancel_trainer_request">'
            '<button class="btn btn-outline btn-sm" type="submit">Cancel pending request</button></form>'
        )

    # Members can submit eSewa or Khalti payments; cash is handled by Admin.
    esewa_id = gym_settings.esewa_id or "Not configured — contact Admin"
    khalti_id = gym_settings.khalti_id or "Not configured — contact Admin"
    plan_options = [("", "Select a membership plan")]
    plan_options.extend(
        (p.pk, f"{p.name} — NPR {p.price} ({p.duration_days} days)")
        for p in data["plans"]
    )
    payment_method_options = [
        ("eSewa", "eSewa"),
        ("Khalti", "Khalti"),
    ]
    pay_form = (
        '<div class="wallet-box mb-2">'
        '<div class="small strong mb-1">Gym Online Payment Wallet IDs</div>'
        f'<div class="small"><strong>eSewa ID:</strong> <code>{e(esewa_id)}</code></div>'
        f'<div class="small"><strong>Khalti ID:</strong> <code>{e(khalti_id)}</code></div>'
        '<div class="small muted mt-1">1) Pay the exact plan amount via your eSewa/Khalti app. '
        "2) Enter your Transaction Reference ID below. 3) Membership activates after Admin verification.</div>"
        "</div>"
        f'<form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="pay">'
        f'{select_field("plan_id", "Membership plan", plan_options, values.get("plan_id", ""), errors.get("plan_id", ""), True, id_prefix="pay")}'
        f'{select_field("payment_method", "Online payment method", payment_method_options, values.get("payment_method", "eSewa"), errors.get("payment_method", ""), True, id_prefix="pay")}'
        + input_field("transaction_ref", "Transaction reference ID", values.get("transaction_ref", ""), "text", errors.get("transaction_ref", ""), 'placeholder="e.g. ESW-2026-12345" required', id_prefix="pay")
        + '<button class="btn btn-primary btn-block" type="submit">Submit Payment for Verification</button>'
        "</form>"
        '<p class="form-hint mt-2 mb-0"><strong>Paying by cash?</strong> '
        "Pay at the gym desk and the Admin will activate your membership immediately.</p>"
    )

    # Prepare the active membership summary or its empty state.
    if current:
        current_plan_html = (
            f'<div class="subcard mb-2"><div class="row-between"><strong>{e(current.plan.name)}</strong>'
            f'{badge("Active", "success")}</div>'
            f'<div class="small muted mt-1">NPR {e(current.amount)} · Valid through {e(current.expiry_date)}</div>'
            f'<a class="btn btn-outline-primary btn-sm mt-2" href="{e(reverse("invoice", args=[current.pk]))}">View current invoice</a></div>'
        )
    else:
        current_plan_html = (
            '<div class="subcard muted mb-2">No active approved membership yet.</div>'
        )

    payment_rows = []
    for pay in data["payments"]:
        if pay.remarks:
            remarks_div = f'<div class="small muted">{e(pay.remarks)}</div>'
        else:
            remarks_div = ""
        payment_rows.append(
            f'<tr><td>{e(pay.paid_date)}</td><td>{e(pay.plan.name)}</td>'
            f'<td class="nowrap">NPR {e(pay.amount)}</td><td>{e(pay.payment_method)}</td>'
            f'<td><code>{e(pay.transaction_ref or "—")}</code></td>'
            f'<td>{_payment_status_badge(pay.status)}{remarks_div}</td>'
            f'<td class="text-end"><a class="btn btn-outline-primary btn-sm" '
            f'href="{e(reverse("invoice", args=[pay.pk]))}">Invoice</a></td></tr>'
        )
    payments_table = table_html(
        [("Date", ""), ("Plan", ""), ("Amount", ""), ("Method", ""), ("Ref ID", ""), ("Status", ""), ("", "text-end")],
        payment_rows,
        "No payments submitted yet.",
    )

    diet_html = e(member.diet_note or "Your trainer has not added diet notes yet.").replace("\n", "<br>")
    selected_badges = "".join(
        badge(ex.name, "primary") for ex in member.selected_exercises
    ) or '<span class="muted small">No exercises selected yet.</span>'

    profile_inputs = "".join([
        input_field("phone", "Nepali mobile number", values.get("phone", member.phone), "tel", errors.get("phone", ""), 'required', id_prefix="prof"),
        input_field("dob", "Date of birth", values.get("dob", member.dob.isoformat()), "date", errors.get("dob", ""), "required", id_prefix="prof"),
        input_field("height", "Height (cm)", values.get("height", member.height), "number", errors.get("height", ""), 'min="50" max="249.99" step="0.01" required', id_prefix="prof"),
        input_field("weight", "Weight (kg)", values.get("weight", member.weight), "number", errors.get("weight", ""), 'min="30" max="400" step="0.01" required', id_prefix="prof"),
    ])

    account_fields = (
        "phone", "dob", "height", "weight",
        "old_password", "new_password1", "new_password2",
    )
    account_open = ""
    if any(field in errors for field in account_fields):
        account_open = " open"
    attendance_card = _geofence_attendance_card(
        request,
        reverse("member_attendance"),
        data["current_attendance"],
        data["attendance_records"],
        gym_settings,
        can_check_in=current is not None,
        blocked_reason="An active, approved membership is required to check in with GPS.",
    )

    current_att = data["current_attendance"]
    if current_att:
        att_card_value = "Inside gym"
        att_card_hint = f'Since {current_att.check_in_time.strftime("%H:%M")}'
    else:
        att_card_value = "Checked out"
        att_card_hint = "GPS geofence ready"

    if errors.get("exercises"):
        exercise_err = f'<div class="field-error">{e(errors["exercises"])}</div>'
    else:
        exercise_err = ""

    if current:
        membership_label = "Membership active"
        membership_variant = "success"
        membership_plan = current.plan.name
        membership_hint = f"Expires {current.expiry_date}"
    else:
        membership_label = "No active membership"
        membership_variant = "secondary"
        membership_plan = "Inactive"
        membership_hint = "Submit payment below"

    if member.pending_trainer:
        trainer_hint = "Request pending"
    else:
        trainer_hint = "Assigned coach"

    content = (
        '<header class="page-header">'
        f'<div><p class="eyebrow">Member workspace</p>'
        f'<h1 class="page-title">Welcome back, {e(request.user.first_name or request.user.username)}</h1>'
        '<p class="subtitle">Track your membership, BMI, GPS attendance, workouts, and payments.</p></div>'
        f'{badge(membership_label, membership_variant)}'
        "</header>"
        f'{"".join(banners)}{form_errors_banner(errors)}'
        '<section class="grid grid-4 mb-3">'
        f'{stat_card("Membership plan", membership_plan, membership_hint, small_value=True)}'
        f'{stat_card("Body Mass Index", bmi_card_value, f"{member.height} cm · {member.weight} kg", small_value=True)}'
        f'{stat_card("Trainer", str(member.assigned_trainer or "Not assigned"), trainer_hint, small_value=True)}'
        f'{stat_card("Attendance", att_card_value, att_card_hint, small_value=True)}'
        "</section>"
        '<div class="grid grid-split-7-5 mb-3">'
        '<section id="trainer" class="card">'
        '<p class="eyebrow">Training profile</p>'
        '<h2 class="section-title">Trainer and workout preferences</h2>'
        '<p class="small muted">Active paid members can request a trainer and choose exercises.</p>'
        '<div class="grid grid-2 mb-2">'
        f'<div class="subcard"><div class="small muted">Assigned trainer</div><strong>{e(member.assigned_trainer or "Not assigned")}</strong></div>'
        f'<div class="subcard"><div class="small muted">Request status</div><div class="mt-1">{req_state}</div></div>'
        f"</div>{cancel_form}"
        f'<form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="request_trainer">'
        f'{select_field("trainer", "Request or change trainer", trainer_options, values.get("trainer", ""), errors.get("trainer", ""), id_prefix="tr")}'
        '<fieldset class="fieldset-clean"><legend class="form-label">Select exercises</legend>'
        f'<div class="checkbox-grid">{exercise_choices}</div>{exercise_err}</fieldset>'
        '<button class="btn btn-primary" type="submit">Save workout preferences</button></form></section>'
        f"{attendance_card}</div>"
        '<section id="workout" class="card mb-3">'
        '<p class="eyebrow">Coaching plan</p>'
        '<h2 class="section-title">Workout plan and diet notes</h2>'
        '<div class="grid grid-2">'
        f'<div class="subcard"><h3 class="small strong mb-2">Selected exercises</h3><div class="row-inline">{selected_badges}</div></div>'
        f'<div class="subcard"><h3 class="small strong mb-2">Diet and coaching notes</h3><p class="small muted mb-0">{diet_html}</p></div>'
        "</div></section>"
        '<div class="grid grid-split-5-7 mb-3">'
        '<section id="membership" class="card">'
        '<p class="eyebrow">Online checkout</p>'
        '<h2 class="section-title">Membership & payment</h2>'
        f"{current_plan_html}{pay_form}</section>"
        '<section id="payments" class="card">'
        '<p class="eyebrow">Billing</p>'
        '<h2 class="section-title">Payment history</h2>'
        f"{payments_table}</section></div>"
        f'<details id="account" class="card"{account_open}><summary>Profile & password settings</summary>'
        '<div class="grid grid-2 mt-2">'
        f'<div><h3 class="section-title">Update profile</h3><form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="update_profile">'
        f'<div class="grid grid-2">{profile_inputs}</div>'
        '<button class="btn btn-outline-primary" type="submit">Save profile</button></form></div>'
        f'<div><h3 class="section-title">Change password</h3><form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="change_password">'
        + input_field("old_password", "Current password", input_type="password", error=errors.get("old_password", ""), attrs='autocomplete="current-password" required', id_prefix="pw")
        + input_field("new_password1", "New password", input_type="password", error=errors.get("new_password1", ""), attrs='autocomplete="new-password" required', id_prefix="pw")
        + input_field("new_password2", "Confirm new password", input_type="password", error=errors.get("new_password2", ""), attrs='autocomplete="new-password" required', id_prefix="pw")
        + '<button class="btn btn-outline" type="submit">Update password</button></form></div>'
        "</div></details>"
    )
    return page(request, "Member dashboard", content, active_nav="overview", extra_body_end=GEOFENCE_JS)


# --- Printable payment invoice ---
def invoice_page(request, payment, gym_settings):
    amount = f"{payment.amount:,.2f}"
    if db.user_role(request.user) == "admin":
        back_url = reverse("admin_payments")
    else:
        back_url = reverse("member_dashboard")

    if gym_settings:
        gym_name = gym_settings.gym_name
    else:
        gym_name = "Gym Flow"

    verified_info = ""
    if payment.verified_at:
        if payment.verified_by_name:
            ver_by = f" by {e(payment.verified_by_name)}"
        else:
            ver_by = ""
        verified_info = f'<div class="small muted">Verified {e(payment.verified_at.strftime("%Y-%m-%d %H:%M"))}{ver_by}</div>'

    if payment.transaction_ref:
        ref_html = f'<div class="small"><strong>Transaction Ref:</strong> <code>{e(payment.transaction_ref)}</code></div>'
    else:
        ref_html = '<div class="small muted">Desk cash receipt</div>'

    if payment.remarks:
        remarks_html = f'<p class="small mt-2 mb-0"><strong>Remarks:</strong> {e(payment.remarks)}</p>'
    else:
        remarks_html = ""
    content = (
        '<div class="row-between mb-3 no-print">'
        f'<a class="btn btn-outline" href="{e(back_url)}">Back</a>'
        '<span class="small muted">Use browser Print (Ctrl+P) to save or print this invoice.</span></div>'
        '<article class="card invoice-card">'
        '<div class="invoice-header">'
        f'<div><p class="eyebrow mb-0">{e(gym_name)}</p>'
        '<h1 class="page-title mb-0">Payment Invoice</h1>'
        f'<div class="mt-1">{_payment_status_badge(payment.status)}</div></div>'
        f'<div class="text-end"><div class="small muted">Invoice No.</div><strong>GF-{payment.pk:06d}</strong>'
        f'<div class="small muted mt-2">Payment Date</div><strong>{e(payment.paid_date)}</strong></div></div>'
        '<div class="grid grid-2 mb-3">'
        '<div><div class="small muted">Billed to</div>'
        f'<strong>{e(payment.member.user.get_full_name() or payment.member.user.username)}</strong>'
        f'<div class="small">{e(payment.member.user.email)}</div>'
        f'<div class="small">{e(payment.member.phone)}</div></div>'
        '<div class="text-end"><div class="small muted">Payment method</div>'
        f'<strong>{e(payment.payment_method)}</strong>{ref_html}{verified_info}</div></div>'
        '<div class="table-wrap"><table class="table table-bordered"><thead class="table-light">'
        '<tr><th>Membership Plan</th><th>Duration</th><th>Valid Through</th><th class="text-end">Amount (NPR)</th></tr></thead>'
        f'<tbody><tr><td>{e(payment.plan.name)}</td><td>{e(payment.plan.duration_days)} days</td>'
        f'<td>{e(payment.expiry_date)}</td><td class="text-end">{e(amount)}</td></tr></tbody>'
        f'<tfoot><tr><th colspan="3" class="text-end">Total</th>'
        f'<th class="text-end">NPR {e(amount)}</th></tr></tfoot></table></div>'
        f'{remarks_html}'
        f'<p class="small muted mt-3 mb-0">Thank you for training with {e(gym_name)}.</p></article>'
    )
    return page(request, f"Invoice GF-{payment.pk:06d}", content)
