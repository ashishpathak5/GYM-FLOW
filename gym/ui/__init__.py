"""Public page-builder API for Gym Flow."""

from .admin import (
    admin_dashboard_page,
    admin_payments_page,
    admin_settings_page,
    attendance_override_page,
    catalog_index_page,
    catalog_page,
    edit_profile_page,
)
from .auth import login_page, recovery_page, registration_page
from .member import invoice_page, member_dashboard_page
from .trainer import trainer_dashboard_page

__all__ = [
    "admin_dashboard_page",
    "admin_payments_page",
    "admin_settings_page",
    "attendance_override_page",
    "catalog_index_page",
    "catalog_page",
    "edit_profile_page",
    "invoice_page",
    "login_page",
    "member_dashboard_page",
    "recovery_page",
    "registration_page",
    "trainer_dashboard_page",
]
