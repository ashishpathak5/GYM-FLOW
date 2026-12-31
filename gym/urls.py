"""URL routing for all Gym Flow portals, payments, geofence attendance, and custom Admin CRUD."""

from django.urls import path

from . import views

urlpatterns = [
    # === PUBLIC, AUTHENTICATION & OTP RESET ===
    path("", views.home, name="home"),
    path("login/", views.legacy_login_redirect, name="login"),
    path("login/member/", views.member_login_view, name="login_member"),
    path("login/trainer/", views.trainer_login_view, name="login_trainer"),
    path("login/admin/", views.admin_login_view, name="login_admin"),
    path("register/", views.register_view, name="register"),
    path("forgot-password/", views.forgot_password_view, name="forgot_password"),
    path("verify-otp/", views.verify_otp_view, name="verify_otp"),
    path("reset-password/", views.reset_password_view, name="reset_password"),
    path("logout/", views.logout_view, name="logout"),

    # === MEMBER PORTAL & INVOICES ===
    path("dashboard/member/", views.member_dashboard, name="member_dashboard"),
    path(
        "dashboard/member/attendance/",
        views.member_attendance_view,
        name="member_attendance",
    ),
    # Accessible by the owning Member or Admin only.
    path(
        "dashboard/member/invoice/<int:payment_id>/",
        views.invoice_view,
        name="invoice",
    ),

    # === TRAINER PORTAL ===
    path("dashboard/trainer/", views.trainer_dashboard, name="trainer_dashboard"),
    path(
        "dashboard/trainer/attendance/",
        views.trainer_attendance_view,
        name="trainer_attendance",
    ),

    # === ADMIN PORTAL, PAYMENTS, SETTINGS & CUSTOM CRUD ===
    path("dashboard/admin/", views.admin_dashboard, name="admin_dashboard"),
    path("dashboard/admin/payments/", views.admin_payments, name="admin_payments"),
    path("dashboard/admin/settings/", views.admin_settings, name="admin_settings"),
    path("dashboard/admin/catalog/", views.admin_catalog, name="admin_catalog"),
    path(
        "dashboard/admin/catalog/<str:kind>/",
        views.admin_catalog_kind,
        name="admin_catalog_kind",
    ),
    path(
        "dashboard/admin/catalog/<str:kind>/<int:object_id>/edit/",
        views.admin_catalog_edit,
        name="admin_catalog_edit",
    ),
    path(
        "dashboard/admin/member/<int:member_id>/edit/",
        views.admin_edit_member,
        name="admin_edit_member",
    ),
    path(
        "dashboard/admin/trainer/<int:trainer_id>/edit/",
        views.admin_edit_trainer,
        name="admin_edit_trainer",
    ),

    # === ADMIN MANUAL ATTENDANCE OVERRIDE ===
    path("attendance/manage/", views.attendance_manage, name="attendance_manage"),
]
