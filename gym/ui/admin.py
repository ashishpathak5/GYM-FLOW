"""Administrator dashboard, management, settings, and CRUD pages."""

# Viva: administrator management, approvals, attendance, and catalog UI lives here.
from django.urls import reverse

from .common import (
    SETTINGS_GEO_JS,
    _format_distance,
    _payment_status_badge,
    badge,
    csrf_input,
    delete_form,
    e,
    form_errors_banner,
    input_field,
    page,
    select_field,
    stat_card,
    table_html,
)


# Dashboard, user management, reporting, and catalog overview.
def _creation_form(request, action, fields, errors=None, id_prefix="add", cols=2):
    errors = errors or {}
    rendered = "".join(
        input_field(name, label, value, typ, errors.get(name, ""), attrs, id_prefix=id_prefix)
        for name, label, typ, value, attrs in fields
    )
    grid_cls = "grid grid-2" if cols == 2 else "grid grid-3"
    return (
        f'<form method="post" class="mt-2" novalidate>{csrf_input(request)}'
        f'<input type="hidden" name="action" value="{e(action)}">'
        f'<div class="{grid_cls}">{rendered}</div>'
        f'{form_errors_banner(errors)}'
        '<button class="btn btn-success btn-sm" type="submit">Save</button></form>'
    )

def admin_dashboard_page(request, data, form_errors=None, form_values=None):
    form_errors, form_values = form_errors or {}, form_values or {}
    m_vals = form_values.get("add_member", {})
    t_vals = form_values.get("add_trainer", {})
    eq_vals = form_values.get("add_equipment", {})
    ex_vals = form_values.get("add_exercise", {})

    member_rows = []
    for m in data["members"]:
        status_badge = (
            badge(f'{m.active_plan_name} (exp {m.active_expiry_date})', "success")
            if m.active_plan_name
            else badge("Inactive", "secondary")
        )
        member_rows.append(
            f'<tr><td><strong>{e(m.user.get_full_name() or m.user.username)}</strong>'
            f'<div class="small muted">{e(m.user.email)} · {e(m.phone)}</div></td>'
            f'<td>{status_badge}</td><td>{e(m.assigned_trainer or "—")}</td>'
            f'<td class="text-end nowrap"><a class="btn btn-outline btn-sm" '
            f'href="{e(reverse("admin_edit_member", args=[m.pk]))}">Edit</a> '
            f'{delete_form(request, "delete_member", "member_id", m.pk)}</td></tr>'
        )
    trainer_rows = [
        f'<tr><td><strong>{e(t.user.get_full_name() or t.user.username)}</strong>'
        f'<div class="small muted">{e(t.phone)}</div></td>'
        f'<td>{e(t.specialization)}</td>'
        f'<td class="text-end nowrap"><a class="btn btn-outline btn-sm" '
        f'href="{e(reverse("admin_edit_trainer", args=[t.pk]))}">Edit</a> '
        f'{delete_form(request, "delete_trainer", "trainer_id", t.pk)}</td></tr>'
        for t in data["trainers"]
    ]

    member_fields = [
        ("username", "Username", "text", m_vals.get("username", ""), "required"),
        ("first_name", "First name", "text", m_vals.get("first_name", ""), "required"),
        ("last_name", "Last name", "text", m_vals.get("last_name", ""), "required"),
        ("email", "Email", "email", m_vals.get("email", ""), "required"),
        ("password", "Password", "password", "", "required"),
        ("phone", "Nepali phone (97/98XXXXXXXX)", "tel", m_vals.get("phone", ""), "required"),
        ("dob", "Date of birth", "date", m_vals.get("dob", ""), "required"),
        ("height", "Height (cm)", "number", m_vals.get("height", ""), 'min="50" max="249.99" step="0.01" required'),
        ("weight", "Weight (kg)", "number", m_vals.get("weight", ""), 'min="30" max="400" step="0.01" required'),
    ]
    trainer_fields = [
        ("username", "Username", "text", t_vals.get("username", ""), "required"),
        ("first_name", "First name", "text", t_vals.get("first_name", ""), "required"),
        ("last_name", "Last name", "text", t_vals.get("last_name", ""), "required"),
        ("email", "Email", "email", t_vals.get("email", ""), "required"),
        ("password", "Password", "password", "", "required"),
        ("phone", "Nepali phone (97/98XXXXXXXX)", "tel", t_vals.get("phone", ""), "required"),
        ("specialization", "Specialization", "text", t_vals.get("specialization", ""), "required"),
    ]
    eq_fields = [
        ("name", "Name", "text", eq_vals.get("name", ""), "required"),
        ("quantity", "Quantity", "number", eq_vals.get("quantity", "1"), 'min="0" required'),
        ("condition", "Condition", "text", eq_vals.get("condition", "Good"), "required"),
    ]
    ex_fields = [
        ("name", "Name", "text", ex_vals.get("name", ""), "required"),
        ("category", "Category", "text", ex_vals.get("category", ""), ""),
        ("description", "Description", "text", ex_vals.get("description", ""), ""),
    ]

    equipment_list = "".join(
        f'<div class="item-row"><div><strong>{e(item.name)}</strong> '
        f'<span class="small muted">· qty {e(item.quantity)} · {e(item.condition)}</span></div>'
        f'<div class="nowrap"><a class="btn btn-outline btn-sm" href="{e(reverse("admin_catalog_edit", args=["equipment", item.pk]))}">Edit</a> '
        f'{delete_form(request, "delete_equipment", "object_id", item.pk, "Remove")}</div></div>'
        for item in data["equipment"]
    ) or '<p class="muted small mb-0">No equipment records.</p>'
    exercise_list = "".join(
        f'<div class="item-row"><div><strong>{e(item.name)}</strong> '
        f'<span class="small muted">· {e(item.category)}</span></div>'
        f'<div class="nowrap"><a class="btn btn-outline btn-sm" href="{e(reverse("admin_catalog_edit", args=["exercise", item.pk]))}">Edit</a> '
        f'{delete_form(request, "delete_exercise", "object_id", item.pk, "Remove")}</div></div>'
        for item in data["exercises"]
    ) or '<p class="muted small mb-0">No exercises configured.</p>'

    inside_list = "".join(
        f'<div class="list-row"><div><strong>{e(r.user.get_full_name() or r.user.username)}</strong>'
        f'<div class="small muted">{e(r.role_label)} · {e(r.get_method_display())}'
        f'{" · " + _format_distance(r.check_in_distance_m) if r.check_in_distance_m is not None else ""}</div></div>'
        f'<span class="small nowrap">{e(r.check_in_time.strftime("%H:%M"))}</span></div>'
        for r in data["inside_attendance"]
    ) or '<p class="small muted mb-0">No active sessions.</p>'
    checked_out_list = "".join(
        f'<div class="list-row"><div><strong>{e(r.user.get_full_name() or r.user.username)}</strong>'
        f'<div class="small muted">{e(r.role_label)} · {e(r.get_method_display())}</div></div>'
        f'<span class="small nowrap">{e(r.check_out_time.strftime("%H:%M") if r.check_out_time else "—")}</span></div>'
        for r in data["checked_out_today"]
    ) or '<p class="small muted mb-0">No check-outs today.</p>'
    absent_m = "".join(f'<div class="list-row"><span>{e(x.user.get_full_name() or x.user.username)}</span></div>' for x in data["absent_members"]) or '<div class="small muted">None</div>'
    absent_t = "".join(f'<div class="list-row"><span>{e(x.user.get_full_name() or x.user.username)}</span></div>' for x in data["absent_trainers"]) or '<div class="small muted">None</div>'

    history_rows = [
        f'<tr><td><strong>{e(r.user.get_full_name() or r.user.username)}</strong></td>'
        f'<td>{e(r.role_label)}</td><td>{e(r.date)}</td>'
        f'<td>{e(r.check_in_time.strftime("%H:%M"))}</td>'
        f'<td>{e(r.check_out_time.strftime("%H:%M") if r.check_out_time else "—")}</td>'
        f'<td>{_format_distance(r.check_in_distance_m)} / {_format_distance(r.check_out_distance_m)}</td>'
        f'<td>{badge(r.get_method_display(), "info" if r.verification_method == "gps" else "warning")}</td>'
        f'<td>{e(r.get_status_display())}</td></tr>'
        for r in data["attendance_records"]
    ]
    active_rows = [
        f'<tr><td><strong>{e(m.user.get_full_name() or m.user.username)}</strong>'
        f'<div class="small muted">{e(m.user.email)}</div></td>'
        f'<td>{e(m.assigned_trainer or "Not assigned")}</td>'
        f'<td>{e(m.current_payment.plan.name)}</td>'
        f'<td>{e(m.current_payment.payment_method)}</td>'
        f'<td>{e(m.current_payment.expiry_date)}</td></tr>'
        for m in data["active_members"]
    ]
    trainer_summary = [
        f'<tr><td>{e(s["trainer"].user.get_full_name() or s["trainer"].user.username)}</td>'
        f'<td>{e(s["present_days"])}</td><td>{e(s["worked_hours"])}</td></tr>'
        for s in data["trainer_work_summaries"]
    ]
    pending_tr = "".join(
        f'<div class="item-row"><div><strong>{e(m.user.get_full_name() or m.user.username)}</strong>'
        f'<div class="small muted">Requested: {e(m.pending_trainer)}</div></div></div>'
        for m in data["pending_approvals"]
    ) or '<p class="small muted mb-0">No trainer requests need review.</p>'

    role_options = "".join(
        f'<option value="{val}"{" selected" if data["selected_attendance_role"] == val else ""}>{e(lbl)}</option>'
        for val, lbl in (("all", "Members and trainers"), ("member", "Members"), ("trainer", "Trainers"))
    )
    gs = data["gym_settings"]
    pending_pay_count = data["pending_payment_count"]
    revenue_label = f'NPR {data["revenue"]:,.2f}'

    active_member_hint = f'{data["active_member_count"]} active paid'
    checked_out_hint = f'{data["checked_out_count"]} checked out today'
    pending_tr_hint = f'{data["pending_approval_count"]} pending reqs'
    pending_pay_suffix = f" ({pending_pay_count} pending)" if pending_pay_count else ""
    content = (
        '<header class="page-header">'
        f'<div><p class="eyebrow">Management overview</p>'
        f'<h1 class="page-title">Good day, {e(request.user.first_name or request.user.username)}</h1>'
        f'<p class="subtitle">{e(gs.gym_name)} · {e(data["today"].strftime("%A, %b %d, %Y"))} · '
        f'Geofence radius: {e(gs.allowed_radius_meters)}m</p></div>'
        '<div class="row-inline">'
        f'<a class="btn btn-primary btn-sm" href="{e(reverse("admin_payments"))}">Payments &amp; cash desk{e(pending_pay_suffix)}</a>'
        f'<a class="btn btn-outline btn-sm" href="{e(reverse("admin_settings"))}">Gym settings</a>'
        f'<a class="btn btn-outline btn-sm" href="{e(reverse("admin_catalog"))}">Plans &amp; catalog</a>'
        "</div></header>"
        '<section class="grid grid-5 mb-3">'
        f'{stat_card("Approved revenue", revenue_label, "Approved payments only", small_value=True)}'
        f'{stat_card("Pending payments", pending_pay_count, "eSewa / Khalti awaiting review")}'
        f'{stat_card("Total members", data["member_count"], active_member_hint)}'
        f'{stat_card("Inside gym now", data["inside_count"], checked_out_hint)}'
        f'{stat_card("Trainers", data["trainer_count"], pending_tr_hint)}'
        "</section>"
        '<div class="grid grid-split-8-4 mb-3">'
        '<section class="card">'
        '<p class="eyebrow">Live operations</p>'
        '<h2 class="section-title">Today’s geofence attendance</h2>'
        '<div class="grid grid-2 mb-2">'
        f'<div class="subcard"><div class="row-between mb-1"><strong class="small">Currently inside</strong>{badge(data["inside_count"], "success")}</div>{inside_list}</div>'
        f'<div class="subcard"><div class="row-between mb-1"><strong class="small">Checked out today</strong>{badge(data["checked_out_count"], "secondary")}</div>{checked_out_list}</div>'
        "</div>"
        f'<div class="subcard"><strong class="small">Absent today ({data["absent_count"]})</strong>'
        f'<div class="grid grid-2 mt-1"><div><div class="small muted">Members</div>{absent_m}</div>'
        f'<div><div class="small muted">Trainers</div>{absent_t}</div></div></div></section>'
        '<section class="card">'
        '<p class="eyebrow">Quick actions</p>'
        '<h2 class="section-title">Desk controls</h2>'
        f'<a class="btn btn-success btn-block mb-2" href="{e(reverse("admin_payments"))}">Collect Cash / Verify Payments</a>'
        f'<a class="btn btn-outline-primary btn-block mb-3" href="{e(reverse("attendance_manage"))}">Manual Attendance Override</a>'
        f'<div class="row-between mb-1"><strong class="small">Pending trainer requests</strong>{badge(data["pending_approval_count"], "warning")}</div>'
        f'<div class="stack-sm">{pending_tr}</div></section></div>'
        '<div class="grid grid-2 mb-3">'
        '<section id="members" class="card"><h2 class="section-title">Members</h2>'
        + table_html([("Member", ""), ("Membership", ""), ("Trainer", ""), ("Actions", "text-end")], member_rows, "No members found.")
        + f'<details class="mt-2"{" open" if form_errors.get("add_member") else ""}><summary>Create member account</summary>'
        + _creation_form(request, "add_member", member_fields, form_errors.get("add_member"), id_prefix="addm")
        + "</details></section>"
        '<section id="trainers" class="card"><h2 class="section-title">Trainers</h2>'
        + table_html([("Trainer", ""), ("Specialization", ""), ("Actions", "text-end")], trainer_rows, "No trainers found.")
        + f'<details class="mt-2"{" open" if form_errors.get("add_trainer") else ""}><summary>Create trainer account</summary>'
        + _creation_form(request, "add_trainer", trainer_fields, form_errors.get("add_trainer"), id_prefix="addt")
        + "</details></section></div>"
        '<div class="grid grid-2 mb-3">'
        f'<section class="card"><h2 class="section-title">Equipment status</h2><div class="stack-sm">{equipment_list}</div>'
        f'<details class="mt-2"{" open" if form_errors.get("add_equipment") else ""}><summary>Add equipment</summary>'
        f'{_creation_form(request, "add_equipment", eq_fields, form_errors.get("add_equipment"), id_prefix="addeq", cols=3)}</details></section>'
        f'<section class="card"><h2 class="section-title">Exercise catalog</h2><div class="stack-sm">{exercise_list}</div>'
        f'<details class="mt-2"{" open" if form_errors.get("add_exercise") else ""}><summary>Add exercise</summary>'
        f'{_creation_form(request, "add_exercise", ex_fields, form_errors.get("add_exercise"), id_prefix="addex", cols=3)}</details></section></div>'
        '<div class="grid grid-split-8-4 mb-3">'
        '<section id="payments" class="card"><h2 class="section-title">Active paid members</h2>'
        + table_html([("Member", ""), ("Trainer", ""), ("Plan", ""), ("Method", ""), ("Expiry", "")], active_rows, "No active paid members yet.")
        + "</section>"
        '<section class="card"><h2 class="section-title">Trainer attendance & hours</h2>'
        + table_html([("Trainer", ""), ("Days", ""), ("Hours", "")], trainer_summary, "No trainer records.")
        + "</section></div>"
        '<section class="card"><p class="eyebrow">Reporting</p><h2 class="section-title">Attendance logs</h2>'
        '<form method="get" class="row-end mb-2">'
        f'<div class="field mb-0"><label class="form-label" for="att-date">Date</label>'
        f'<input class="form-control form-control-sm" type="date" id="att-date" name="attendance_date" value="{e(data["selected_attendance_date"])}"></div>'
        f'<div class="field mb-0"><label class="form-label" for="att-role">Role</label>'
        f'<select class="form-select form-control-sm" id="att-role" name="attendance_role">{role_options}</select></div>'
        '<button class="btn btn-outline-primary btn-sm" type="submit">Apply filters</button></form>'
        + table_html(
            [("Name", ""), ("Role", ""), ("Date", ""), ("In", ""), ("Out", ""), ("GPS Dist (In/Out)", ""), ("Method", ""), ("Status", "")],
            history_rows,
            "No attendance entries match these filters.",
        )
        + "</section>"
    )
    return page(request, "Admin dashboard", content, active_nav="overview")

def admin_payments_page(request, pending_payments, all_payments, members, plans, revenue, values=None, errors=None):
    values, errors = values or {}, errors or {}
    member_options = [("", "Select a member")]
    member_options.extend(
        (m.pk, f"{m.user.get_full_name() or m.user.username} ({m.user.username})")
        for m in members
    )
    plan_options = [("", "Select a plan")]
    plan_options.extend(
        (p.pk, f"{p.name} — NPR {p.price} ({p.duration_days} days)")
        for p in plans
    )
    cash_form = (
        f'<form method="post" novalidate>{csrf_input(request)}'
        '<input type="hidden" name="action" value="collect_cash">'
        '<div class="grid grid-3 mb-2">'
        f'{select_field("member_id", "Member", member_options, values.get("member_id", ""), errors.get("member_id", ""), True, id_prefix="cash")}'
        f'{select_field("plan_id", "Membership plan", plan_options, values.get("plan_id", ""), errors.get("plan_id", ""), True, id_prefix="cash")}'
        + input_field("remarks", "Remarks (optional)", values.get("remarks", ""), "text", "", 'placeholder="Paid at front desk"', id_prefix="cash")
        + "</div>"
        + '<button class="btn btn-success" type="submit">Collect Cash &amp; Activate</button>'
        "</form>"
    )

    pending_rows = []
    for pay in pending_payments:
        member_name = pay.member.user.get_full_name() or pay.member.user.username
        pending_rows.append(
            f'<tr><td><strong>{e(member_name)}</strong>'
            f'<div class="small muted">{e(pay.member.user.email)} · {e(pay.member.phone)}</div></td>'
            f'<td>{e(pay.plan.name)}</td><td class="nowrap">NPR {e(pay.amount)}</td>'
            f'<td>{badge(pay.payment_method, "info")}</td>'
            f'<td><code>{e(pay.transaction_ref or "—")}</code></td>'
            f'<td>{e(pay.paid_date)}</td>'
            f'<td class="text-end">'
            f'<form method="post" class="row-inline pending-decision-form">{csrf_input(request)}'
            f'<input type="hidden" name="payment_id" value="{e(pay.pk)}">'
            '<input class="form-control form-control-sm pending-remarks-input" type="text" name="remarks" placeholder="Remarks (opt.)" aria-label="Remarks">'
            '<button class="btn btn-success btn-sm" type="submit" name="action" value="approve_payment">Approve</button>'
            '<button class="btn btn-outline-danger btn-sm" type="submit" name="action" value="reject_payment">Reject</button>'
            "</form></td></tr>"
        )

    history_rows = []
    for pay in all_payments:
        member_name = pay.member.user.get_full_name() or pay.member.user.username
        remarks_div = f'<div class="small muted">{e(pay.remarks)}</div>' if pay.remarks else ""
        history_rows.append(
            f'<tr><td>GF-{pay.pk:06d}</td><td><strong>{e(member_name)}</strong></td>'
            f'<td>{e(pay.plan.name)}</td><td class="nowrap">NPR {e(pay.amount)}</td>'
            f'<td>{e(pay.payment_method)}</td><td><code>{e(pay.transaction_ref or "—")}</code></td>'
            f'<td>{_payment_status_badge(pay.status)}</td>'
            f'<td>{e(pay.paid_date)} → {e(pay.expiry_date)}</td>'
            f'<td>{e(pay.verified_by_name or "—")}{remarks_div}</td>'
            f'<td class="text-end"><a class="btn btn-outline-primary btn-sm" '
            f'href="{e(reverse("invoice", args=[pay.pk]))}">Invoice</a></td></tr>'
        )

    content = (
        '<header class="page-header">'
        '<div><p class="eyebrow">Finance desk</p>'
        '<h1 class="page-title">Payments &amp; approvals</h1>'
        '<p class="subtitle">Record desk cash payments immediately or verify member eSewa/Khalti transfers.</p></div>'
        f'<div class="row-inline">{badge(f"Approved Revenue: NPR {revenue:,.2f}", "success")}'
        f'{badge(f"Pending: {len(pending_payments)}", "warning")}</div></header>'
        f'{form_errors_banner(errors)}'
        '<section class="card mb-3"><p class="eyebrow">Desk collection</p>'
        '<h2 class="section-title">Record Cash Payment</h2>'
        '<p class="small muted">Immediately activates the selected plan and deactivates any previous active plan for that member.</p>'
        f"{cash_form}</section>"
        '<section class="card mb-3"><p class="eyebrow">Online verification queue</p>'
        f'<h2 class="section-title">Pending eSewa / Khalti Payments ({len(pending_payments)})</h2>'
        + table_html(
            [("Member", ""), ("Plan", ""), ("Amount", ""), ("Method", ""), ("Transaction Ref", ""), ("Submitted", ""), ("Decision", "text-end")],
            pending_rows,
            "No pending online payments waiting for verification.",
        )
        + "</section>"
        '<section class="card"><p class="eyebrow">Ledger</p>'
        '<h2 class="section-title">All payment records</h2>'
        + table_html(
            [("Invoice", ""), ("Member", ""), ("Plan", ""), ("Amount", ""), ("Method", ""), ("Ref ID", ""), ("Status", ""), ("Validity", ""), ("Verified By", ""), ("", "text-end")],
            history_rows,
            "No payment records yet.",
        )
        + "</section>"
    )
    return page(request, "Payments & approvals", content, active_nav="payments")


# Gym settings and manual attendance overrides.
def admin_settings_page(request, settings_row, values=None, errors=None):
    values, errors = values or {}, errors or {}
    content = (
        '<header class="page-header">'
        '<div><p class="eyebrow">Configuration</p>'
        '<h1 class="page-title">Gym settings</h1>'
        '<p class="subtitle">Configure geofence location, allowed check-in radius, and eSewa/Khalti wallet IDs.</p></div>'
        f'<a class="btn btn-outline" href="{e(reverse("admin_dashboard"))}">Back to dashboard</a></header>'
        '<section class="card auth-card-wide">'
        f'{form_errors_banner(errors)}'
        f'<form method="post" novalidate>{csrf_input(request)}'
        f'{input_field("gym_name", "Gym name", values.get("gym_name", settings_row.gym_name), "text", errors.get("gym_name", ""), "required", id_prefix="set")}'
        + '<div class="grid grid-2">'
        + input_field("gym_latitude", "Gym latitude (-90 to 90)", values.get("gym_latitude", settings_row.gym_latitude), "number", errors.get("gym_latitude", ""), 'step="any" min="-90" max="90" required', id_prefix="set")
        + input_field("gym_longitude", "Gym longitude (-180 to 180)", values.get("gym_longitude", settings_row.gym_longitude), "number", errors.get("gym_longitude", ""), 'step="any" min="-180" max="180" required', id_prefix="set")
        + '</div>'
        + '<div class="row-inline mb-3">'
        + '<button class="btn btn-outline-primary btn-sm" id="use-current-location" type="button">Use Current Location</button>'
        + '<span id="settings-geo-status" class="form-hint mt-0" aria-live="polite"></span>'
        + '</div>'
        + input_field("allowed_radius_meters", "Allowed geofence radius (meters)", values.get("allowed_radius_meters", settings_row.allowed_radius_meters), "number", errors.get("allowed_radius_meters", ""), 'min="10" max="50000" required', id_prefix="set")
        + '<div class="grid grid-2">'
        + input_field("esewa_id", "eSewa Wallet / Merchant ID", values.get("esewa_id", settings_row.esewa_id), "text", errors.get("esewa_id", ""), 'placeholder="e.g. 9841000000"', id_prefix="set")
        + input_field("khalti_id", "Khalti Wallet / Merchant ID", values.get("khalti_id", settings_row.khalti_id), "text", errors.get("khalti_id", ""), 'placeholder="e.g. 9841000000"', id_prefix="set")
        + '</div>'
        f'<p class="form-hint mb-3">Last updated: {e(settings_row.updated_at)}</p>'
        '<button class="btn btn-primary" type="submit">Save gym settings</button></form></section>'
    )
    return page(request, "Gym settings", content, active_nav="settings", extra_body_end=SETTINGS_GEO_JS)

def attendance_override_page(request, targets, search_query, today):
    rows = []
    for target in targets:
        profile, record = target["profile"], target["attendance"]
        user = profile.user
        if record and record.status == "INSIDE_GYM":
            in_label = f'In at {record.check_in_time.strftime("%H:%M")}'
            dist_suffix = f" · {_format_distance(record.check_in_distance_m)}" if record.check_in_distance_m is not None else ""
            status_html = (
                f'{badge(in_label, "success")} '
                f'<span class="small muted">{e(record.get_method_display())}{e(dist_suffix)}</span>'
            )
            action, button, btn_cls = "check_out", "Override Check Out", "btn-outline-danger"
        elif record:
            out_label = record.check_out_time.strftime("%H:%M") if record.check_out_time else "—"
            status_html = f'{badge(f"Out at {out_label}", "secondary")} <span class="small muted">{e(record.get_method_display())}</span>'
            action, button, btn_cls = "check_in", "Override Check In", "btn-success"
        else:
            status_html = badge("Not checked in", "secondary")
            action, button, btn_cls = "check_in", "Override Check In", "btn-success"
        rows.append(
            f'<tr><td><strong>{e(user.get_full_name() or user.username)}</strong>'
            f'<div class="small muted">{e(user.email)}</div></td>'
            f'<td>{e(target["role_label"])}</td><td>{status_html}</td>'
            f'<td class="text-end"><form method="post" class="inline-form">{csrf_input(request)}'
            f'<input type="hidden" name="target_type" value="{e(target["target_type"])}">'
            f'<input type="hidden" name="target_id" value="{e(profile.pk)}">'
            f'<input type="hidden" name="action" value="{action}">'
            f'<button class="btn {btn_cls} btn-sm" type="submit">{button}</button>'
            "</form></td></tr>"
        )
    content = (
        '<header class="page-header">'
        '<div><p class="eyebrow">Admin override desk</p>'
        '<h1 class="page-title">Manual attendance override</h1>'
        f'<p class="subtitle">Record manual check-in/check-out for {e(today.strftime("%A, %b %d, %Y"))}. '
        "Overrides are logged as <strong>Admin Override</strong> with your account ID.</p></div></header>"
        '<section class="card">'
        '<form method="get" class="row-end mb-3">'
        '<div class="field mb-0" style="flex:1 1 280px">'
        '<label class="form-label" for="attendance-search">Quick search</label>'
        f'<input class="form-control" type="search" id="attendance-search" name="q" '
        f'value="{e(search_query)}" placeholder="Name, username, email, phone, or specialization"></div>'
        '<button class="btn btn-primary" type="submit">Search</button>'
        f'<a class="btn btn-outline" href="{e(reverse("attendance_manage"))}">Clear</a></form>'
        + table_html(
            [("Name", ""), ("Role", ""), ("Today’s Status", ""), ("Manual Override", "text-end")],
            rows,
            "No members or staff match this search.",
        )
        + "</section>"
    )
    return page(request, "Manual attendance override", content, active_nav="attendance")

def edit_profile_page(request, role, profile, values=None, errors=None, trainers=()):
    values, errors = values or {}, errors or {}
    user = profile.user
    if role == "member":
        fields = [
            ("first_name", "First name", "text", user.first_name, "required"),
            ("last_name", "Last name", "text", user.last_name, "required"),
            ("email", "Email", "email", user.email, "required"),
            ("phone", "Nepali mobile number", "tel", profile.phone, "required"),
            ("dob", "Date of birth", "date", profile.dob.isoformat(), "required"),
            ("height", "Height (cm)", "number", profile.height, 'min="50" max="249.99" step="0.01" required'),
            ("weight", "Weight (kg)", "number", profile.weight, 'min="30" max="400" step="0.01" required'),
        ]
        rendered = [
            input_field(name, label, values.get(name, val), typ, errors.get(name, ""), attrs, id_prefix="edit")
            for name, label, typ, val, attrs in fields
        ]
        options = [("", "No assigned trainer")]
        options.extend((t.pk, t.user.get_full_name() or t.user.username) for t in trainers)
        rendered.append(
            select_field(
                "assigned_trainer", "Assigned trainer", options,
                values.get("assigned_trainer", profile.assigned_trainer_id or ""),
                errors.get("assigned_trainer", ""), id_prefix="edit",
            )
        )
    else:
        fields = [
            ("first_name", "First name", "text", user.first_name, "required"),
            ("last_name", "Last name", "text", user.last_name, "required"),
            ("email", "Email", "email", user.email, "required"),
            ("phone", "Nepali mobile number", "tel", profile.phone, "required"),
            ("specialization", "Specialization", "text", profile.specialization, "required"),
        ]
        rendered = [
            input_field(name, label, values.get(name, val), typ, errors.get(name, ""), attrs, id_prefix="edit")
            for name, label, typ, val, attrs in fields
        ]
    content = (
        '<div class="auth-center"><section class="card card-lg auth-card-wide">'
        '<p class="eyebrow">Administrator</p>'
        f'<h1 class="page-title">Edit {e(role)}: {e(user.username)}</h1>'
        f'<p class="subtitle mb-3">Update account and {e(role)} profile details.</p>'
        f'{form_errors_banner(errors)}'
        f'<form method="post" novalidate>{csrf_input(request)}'
        f'<div class="grid grid-2">{"".join(rendered)}</div>'
        '<div class="row-inline mt-2">'
        '<button class="btn btn-primary" type="submit">Save changes</button>'
        f'<a class="btn btn-outline" href="{e(reverse("admin_dashboard"))}">Cancel</a>'
        "</div></form></section></div>"
    )
    return page(request, f"Edit {role}", content, active_nav="overview")


# Membership plan, exercise, and equipment CRUD.
def catalog_index_page(request):
    sections = [
        ("plan", "Membership plans", "Create, edit, and remove subscription plans, durations, and pricing."),
        ("exercise", "Exercises", "Maintain the workout exercise library used by members and trainers."),
        ("equipment", "Equipment", "Track gym equipment inventory, quantities, and condition."),
    ]
    cards = "".join(
        f'<article class="card stack"><h2 class="section-title mb-0">{e(label)}</h2>'
        f'<p class="small muted mb-0">{e(desc)}</p>'
        f'<a class="btn btn-outline-primary btn-sm" href="{e(reverse("admin_catalog_kind", args=[kind]))}">'
        f"Manage {e(label.lower())}</a></article>"
        for kind, label, desc in sections
    )
    content = (
        '<header class="page-header">'
        '<div><p class="eyebrow">Administrator</p><h1 class="page-title">Plans &amp; catalog</h1></div>'
        f'<a class="btn btn-outline" href="{e(reverse("admin_dashboard"))}">Dashboard</a></header>'
        f'<div class="grid grid-3">{cards}</div>'
    )
    return page(request, "Plans & catalog", content, active_nav="catalog")

def catalog_page(request, kind, objects, item=None, values=None, errors=None):
    values, errors = values or {}, errors or {}
    specs = {
        "plan": (
            "Membership plans",
            "Plan",
            [
                ("name", "Plan name (e.g. 1 Month, 1 Year)", "text", "required maxlength=\"50\""),
                ("duration_days", "Duration (days)", "number", "min=\"1\" required"),
                ("price", "Price (NPR)", "number", "min=\"0\" step=\"0.01\" required"),
            ],
        ),
        "exercise": (
            "Exercises",
            "Exercise",
            [
                ("name", "Name", "text", "required maxlength=\"100\""),
                ("category", "Category", "text", "maxlength=\"80\""),
                ("description", "Description", "text", ""),
            ],
        ),
        "equipment": (
            "Equipment",
            "Equipment",
            [
                ("name", "Name", "text", "required maxlength=\"100\""),
                ("quantity", "Quantity", "number", "min=\"0\" required"),
                ("condition", "Condition", "text", "required maxlength=\"120\""),
            ],
        ),
    }
    heading, col_label, fields = specs[kind]
    form_parts = "".join(
        input_field(
            name, label,
            values.get(name, getattr(item, name, "") if item else ""),
            typ, errors.get(name, ""), attrs, id_prefix=f"cat_{kind}",
        )
        for name, label, typ, attrs in fields
    )
    action_value = "update" if item else "create"
    cancel_link = (
        f'<a class="btn btn-outline" href="{e(reverse("admin_catalog_kind", args=[kind]))}">Cancel</a>'
        if item
        else ""
    )
    form = (
        f'<form method="post" class="card mb-3" novalidate>{csrf_input(request)}'
        f'{form_errors_banner(errors)}'
        f'<input type="hidden" name="action" value="{action_value}">'
        + (f'<input type="hidden" name="object_id" value="{e(item.pk)}">' if item else "")
        + f'<div class="grid grid-3">{form_parts}</div>'
        f'<div class="row-inline"><button class="btn btn-primary" type="submit">'
        f'{"Save changes" if item else "Create " + kind}</button>{cancel_link}</div></form>'
    )
    rows = []
    for obj in objects:
        if kind == "plan":
            detail = f"{e(obj.duration_days)} days · NPR {e(obj.price)}"
        elif kind == "exercise":
            detail = f"{e(obj.category)} · {e(obj.description)}"
        else:
            detail = f"Qty {e(obj.quantity)} · {e(obj.condition)}"
        rows.append(
            f'<tr><td><strong>{e(obj.name)}</strong></td><td>{detail}</td>'
            f'<td class="text-end nowrap"><a class="btn btn-outline btn-sm" '
            f'href="{e(reverse("admin_catalog_edit", args=[kind, obj.pk]))}">Edit</a> '
            f'{delete_form(request, "delete", "object_id", obj.pk, url=reverse("admin_catalog_kind", args=[kind]))}</td></tr>'
        )
    content = (
        '<header class="page-header">'
        f'<div><p class="eyebrow">Administrator</p><h1 class="page-title">{e(heading)}</h1></div>'
        '<div class="row-inline">'
        f'<a class="btn btn-outline btn-sm" href="{e(reverse("admin_catalog"))}">All catalogs</a>'
        f'<a class="btn btn-outline btn-sm" href="{e(reverse("admin_dashboard"))}">Dashboard</a>'
        "</div></header>"
        f"{form}"
        '<section class="card">'
        + table_html([(col_label, ""), ("Details", ""), ("Actions", "text-end")], rows, "No records yet.")
        + "</section>"
    )
    return page(request, heading, content, active_nav="catalog")
