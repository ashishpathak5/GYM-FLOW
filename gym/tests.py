"""Comprehensive automated tests for Gym Flow using an isolated SQLite database."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
import os
from pathlib import Path
import re
import smtplib
import sqlite3
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core import mail
from django.core.management import call_command
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gymflow.settings import _load_dotenv

from . import db, geo, validators
from .middleware import RoleSessionTimeoutMiddleware
from .views import (
    PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY,
    PASSWORD_RESET_ROLE_SESSION_KEY,
    PASSWORD_RESET_SESSION_KEY,
)


def valid_registration_data(**overrides):
    data = {
        "username": "newmember",
        "first_name": "New",
        "last_name": "Member",
        "email": "newmember@example.test",
        "password": "StrongPassword123!",
        "phone": "9841234567",
        "dob": "2001-01-01",
        "height": "165",
        "weight": "60",
    }
    data.update(overrides)
    return data


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="smtp.gmail.com",
    EMAIL_PORT=587,
    EMAIL_USE_TLS=True,
    EMAIL_USE_SSL=False,
    EMAIL_TIMEOUT=10,
    EMAIL_HOST_USER="gymflow@example.test",
    EMAIL_HOST_PASSWORD="test-only-password",
    DEFAULT_FROM_EMAIL="gymflow@example.test",
)
class IsolatedSQLiteTestCase(SimpleTestCase):
    """Base test case providing a brand-new isolated SQLite DB per test."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_gymflow.sqlite3"
        self._db_override = override_settings(
            DATABASES={
                "default": {
                    "ENGINE": "django.db.backends.sqlite3",
                    "NAME": str(self.db_path),
                }
            }
        )
        self._db_override.enable()
        db._INITIALIZED_PATHS.clear()
        db.init_db()

        self.today = timezone.localdate()
        self.admin_user_id = db.create_user_profile(
            {
                "username": "admin",
                "first_name": "Gym",
                "last_name": "Admin",
                "email": "admin@example.test",
                "password": make_password("AdminPassword123!"),
            },
            "admin",
            {},
        )
        self.admin = db.get_user(self.admin_user_id)

        self.trainer_user_id = db.create_user_profile(
            {
                "username": "trainer",
                "first_name": "Asha",
                "last_name": "Trainer",
                "email": "trainer@example.test",
                "password": make_password("TrainerPassword123!"),
            },
            "trainer",
            {"phone": "9800000001", "specialization": "Strength"},
        )
        self.trainer_user = db.get_user(self.trainer_user_id)
        self.trainer = self.trainer_user.trainer_profile

        self.member_user_id = db.create_user_profile(
            {
                "username": "member",
                "first_name": "Mina",
                "last_name": "Member",
                "email": "member@example.test",
                "password": make_password("MemberPassword123!"),
            },
            "member",
            {
                "phone": "9811111111",
                "dob": date(2000, 1, 1),
                "height": Decimal("170.00"),
                "weight": Decimal("65.00"),
            },
        )
        self.member_user = db.get_user(self.member_user_id)
        self.member = self.member_user.member_profile

        self.exercise_id = db.catalog_save(
            "exercise",
            {"name": "Squat", "category": "Strength", "description": "Lower body"},
        )
        self.plan_id = db.catalog_save(
            "plan",
            {"name": "1 Month", "duration_days": 30, "price": Decimal("2500.00")},
        )
        self.plan = db.get_plan(self.plan_id)

        db.update_settings(
            {
                "gym_name": "Gym Flow Test",
                "gym_latitude": 27.7172,
                "gym_longitude": 85.3240,
                "allowed_radius_meters": 150,
                "esewa_id": "9841000001",
                "khalti_id": "9841000002",
            },
            timezone.now(),
        )

    def tearDown(self):
        self._db_override.disable()
        db._INITIALIZED_PATHS.clear()
        self._tmpdir.cleanup()
        super().tearDown()

    def _login_as(self, user, role):
        session = self.client.session
        session.flush()
        session["user_id"] = user.id
        session["role"] = role
        session["gymflow_last_activity"] = timezone.now().timestamp()
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def _save_session(self, session):
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def _create_member(self, username, email=None, phone="9822222222", height="170.00", weight="65.00"):
        uid = db.create_user_profile(
            {
                "username": username,
                "first_name": username.title(),
                "last_name": "User",
                "email": email or f"{username}@example.test",
                "password": make_password("MemberPassword123!"),
            },
            "member",
            {
                "phone": phone,
                "dob": date(2000, 5, 10),
                "height": Decimal(height),
                "weight": Decimal(weight),
            },
        )
        return db.get_user(uid)

    def _create_trainer(self, username, email=None, phone="9800000099", specialization="Cardio"):
        uid = db.create_user_profile(
            {
                "username": username,
                "first_name": username.title(),
                "last_name": "Coach",
                "email": email or f"{username}@example.test",
                "password": make_password("TrainerPassword123!"),
            },
            "trainer",
            {"phone": phone, "specialization": specialization},
        )
        return db.get_user(uid)

    def _activate_membership(self, member_id, plan=None, days_offset=0):
        plan = plan or self.plan
        paid = self.today + timedelta(days=days_offset)
        return db.collect_cash_payment(member_id, plan, self.admin.id, paid, timezone.now(), "Test cash")


class SchemaAndSeedTests(IsolatedSQLiteTestCase):
    def test_init_db_creates_exact_schema_idempotently(self):
        expected_tables = {
            "auth_user",
            "gym_adminprofile",
            "gym_trainerprofile",
            "gym_memberprofile",
            "gym_passwordresetchallenge",
            "gym_trainerrequest",
            "gym_exercise",
            "gym_memberprofile_selected_exercises",
            "gym_equipment",
            "gym_membershipplan",
            "gym_payment",
            "gym_attendance",
            "gym_settings",
        }
        db.init_db()
        db.init_db()
        with db.connection() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
        self.assertEqual(tables, expected_tables)

    def test_init_db_safely_migrates_legacy_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_path = Path(tmp) / "legacy.sqlite3"
            conn = sqlite3.connect(legacy_path)
            conn.executescript(
                """
                CREATE TABLE auth_user (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    password VARCHAR(128) NOT NULL, last_login DATETIME NULL,
                    is_superuser BOOL NOT NULL DEFAULT 0, username VARCHAR(150) NOT NULL UNIQUE,
                    last_name VARCHAR(150) NOT NULL DEFAULT '', email VARCHAR(254) NOT NULL DEFAULT '',
                    is_staff BOOL NOT NULL DEFAULT 0, is_active BOOL NOT NULL DEFAULT 1,
                    date_joined DATETIME NOT NULL, first_name VARCHAR(150) NOT NULL DEFAULT ''
                );
                CREATE TABLE gym_memberprofile (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, phone VARCHAR(20) NOT NULL,
                    dob DATE NOT NULL, height DECIMAL NOT NULL, weight DECIMAL NOT NULL,
                    diet_note TEXT NOT NULL DEFAULT '',
                    user_id INTEGER NOT NULL UNIQUE REFERENCES auth_user(id),
                    assigned_trainer_id INTEGER NULL, pending_trainer_id INTEGER NULL
                );
                CREATE TABLE gym_exercise (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(100) NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '', category VARCHAR(80) NOT NULL DEFAULT ''
                );
                CREATE TABLE gym_memberprofile_selected_exercises (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memberprofile_id INTEGER NOT NULL, exercise_id INTEGER NOT NULL
                );
                CREATE TABLE gym_membershipplan (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(20) NOT NULL UNIQUE,
                    duration_days INTEGER NOT NULL, price DECIMAL NOT NULL
                );
                CREATE TABLE gym_payment (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, amount DECIMAL NOT NULL,
                    payment_method VARCHAR(10) NOT NULL, paid_date DATE NOT NULL,
                    expiry_date DATE NOT NULL, is_active BOOL NOT NULL DEFAULT 1,
                    member_id INTEGER NOT NULL, plan_id INTEGER NOT NULL
                );
                CREATE TABLE gym_attendance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, date DATE NOT NULL,
                    check_in_time TIME NOT NULL, user_id INTEGER NOT NULL,
                    check_out_time TIME NULL, status VARCHAR(16) NOT NULL DEFAULT 'INSIDE_GYM',
                    check_in_latitude DECIMAL NULL, check_in_longitude DECIMAL NULL,
                    check_out_latitude DECIMAL NULL, check_out_longitude DECIMAL NULL
                );
                INSERT INTO auth_user(password, username, date_joined) VALUES ('x', 'legacy', '2026-01-01');
                INSERT INTO gym_memberprofile(phone, dob, height, weight, user_id) VALUES ('9841234567', '2000-01-01', 170, 65, 1);
                INSERT INTO gym_exercise(name) VALUES ('Pushup');
                INSERT INTO gym_memberprofile_selected_exercises(memberprofile_id, exercise_id) VALUES (1, 1), (1, 1);
                INSERT INTO gym_membershipplan(name, duration_days, price) VALUES ('1 Month', 30, 2500);
                INSERT INTO gym_payment(amount, payment_method, paid_date, expiry_date, is_active, member_id, plan_id)
                    VALUES (2500, 'Cash', '2026-01-01', '2026-01-31', 1, 1, 1);
                """
            )
            conn.commit()
            conn.close()

            with override_settings(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(legacy_path)}}):
                db._INITIALIZED_PATHS.clear()
                db.init_db()
                with db.connection() as c:
                    pay_cols = {r["name"] for r in c.execute("PRAGMA table_info('gym_payment')")}
                    att_cols = {r["name"] for r in c.execute("PRAGMA table_info('gym_attendance')")}
                    dup_count = c.execute("SELECT COUNT(*) FROM gym_memberprofile_selected_exercises").fetchone()[0]
                    legacy_status = c.execute("SELECT status FROM gym_payment WHERE id = 1").fetchone()[0]
                    settings_row = c.execute("SELECT allowed_radius_meters FROM gym_settings WHERE id = 1").fetchone()
            self.assertTrue({"status", "transaction_ref", "verified_by", "verified_at", "remarks"}.issubset(pay_cols))
            self.assertTrue({"check_in_distance_m", "check_out_distance_m", "marked_by", "verification_method"}.issubset(att_cols))
            self.assertEqual(dup_count, 1)
            self.assertEqual(legacy_status, "approved")
            self.assertEqual(settings_row[0], 150)

    def test_seed_command_is_repeatable(self):
        call_command("seed_gymflow")
        call_command("seed_gymflow")
        self.assertEqual(db.user_role(db.authenticate_user("admin", "AdminPassword123!")), "admin")
        self.assertEqual(db.user_role(db.authenticate_user("trainer1", "TrainerDemo123!")), "trainer")
        self.assertEqual(db.user_role(db.authenticate_user("member1", "MemberDemo123!")), "member")
        with db.connection() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM auth_user WHERE username IN (?, ?, ?, ?, ?)",
                ("admin", "trainer1", "trainer2", "member1", "member2"),
            ).fetchone()[0]
        self.assertEqual(cnt, 5)

    def test_dotenv_loader_preserves_process_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("GYMFLOW_TEST_ENV=file\nGYMFLOW_TEST_QUOTED='hello world'\n", encoding="utf-8")
            with patch.dict(os.environ, {"GYMFLOW_TEST_ENV": "process"}, clear=False):
                _load_dotenv(env_path)
                self.assertEqual(os.environ["GYMFLOW_TEST_ENV"], "process")
                self.assertEqual(os.environ["GYMFLOW_TEST_QUOTED"], "hello world")


class AuthRBACAndSessionTests(IsolatedSQLiteTestCase):
    def test_role_login_username_and_email_and_isolation(self):
        for role, user, pw, dashboard in (
            ("member", self.member_user, "MemberPassword123!", "/dashboard/member/"),
            ("trainer", self.trainer_user, "TrainerPassword123!", "/dashboard/trainer/"),
            ("admin", self.admin, "AdminPassword123!", "/dashboard/admin/"),
        ):
            with self.subTest(role=role, mode="username"):
                resp = self.client.post(f"/login/{role}/", {"identifier": user.username, "password": pw})
                self.assertRedirects(resp, dashboard)
                self.assertEqual(self.client.get("/logout/").status_code, 403)
                self.client.post("/logout/")
            with self.subTest(role=role, mode="email"):
                resp = self.client.post(f"/login/{role}/", {"identifier": user.email.upper(), "password": pw})
                self.assertRedirects(resp, dashboard)
                self.client.post("/logout/")
        self.assertRedirects(self.client.get("/login/"), "/login/member/")

        wrong_role = self.client.post(
            "/login/trainer/",
            {"identifier": self.member_user.email, "password": "MemberPassword123!"},
        )
        self.assertContains(wrong_role, "not registered as a trainer")
        self.assertNotIn("user_id", self.client.session)

    def test_rbac_blocks_cross_role_access(self):
        self._login_as(self.member_user, "member")
        self.assertEqual(self.client.get("/dashboard/trainer/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin/payments/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin/settings/").status_code, 403)
        self.assertEqual(self.client.get("/attendance/manage/").status_code, 403)

        self._login_as(self.trainer_user, "trainer")
        self.assertEqual(self.client.get("/dashboard/member/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/admin/payments/").status_code, 403)
        self.assertEqual(self.client.get("/attendance/manage/").status_code, 403)

        self.assertEqual(self.client.get("/django-admin/").status_code, 404)

    def test_unauthenticated_redirects_to_role_specific_login(self):
        self.assertRedirects(self.client.get("/dashboard/admin/"), "/login/admin/")
        self.assertRedirects(self.client.get("/dashboard/trainer/"), "/login/trainer/")
        self.assertRedirects(self.client.get("/dashboard/member/"), "/login/member/")

    def test_admin_can_update_recovery_email_with_validation_and_escaping(self):
        self._login_as(self.admin, "admin")
        original_settings = db.get_settings()
        response = self.client.post(
            "/dashboard/admin/settings/",
            {
                "action": "update_admin_email",
                "admin_email": "  admin&recovery@gmail.com  ",
            },
            follow=True,
        )
        self.assertEqual(response.redirect_chain[0][0], "/dashboard/admin/settings/")
        self.assertContains(response, "Admin recovery email updated successfully.")
        self.assertContains(response, 'name="action" value="update_admin_email"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, "Admin Account Email (Password Recovery)")
        self.assertContains(
            response,
            'id="admin-recovery-email" name="admin_email" type="email" '
            'value="admin&amp;recovery@gmail.com" required',
        )
        self.assertEqual(
            db.get_user(self.admin.id).email,
            "admin&recovery@gmail.com",
        )
        updated_settings = db.get_settings()
        self.assertEqual(updated_settings.gym_latitude, original_settings.gym_latitude)
        self.assertEqual(updated_settings.gym_longitude, original_settings.gym_longitude)
        self.assertEqual(
            updated_settings.allowed_radius_meters,
            original_settings.allowed_radius_meters,
        )
        self.assertEqual(updated_settings.esewa_id, original_settings.esewa_id)
        self.assertEqual(updated_settings.khalti_id, original_settings.khalti_id)

    def test_admin_recovery_email_rejects_invalid_and_duplicate_addresses(self):
        other_admin_id = db.create_user_profile(
            {
                "username": "otheradmin",
                "first_name": "Other",
                "last_name": "Admin",
                "email": "otheradmin@example.test",
                "password": make_password("OtherAdminPassword123!"),
            },
            "admin",
            {},
        )
        other_admin = db.get_user(other_admin_id)
        for submitted_email, expected_error in (
            ("", "Admin recovery email is required."),
            ("not-an-email", "Enter a valid email address."),
            (self.member_user.email, "An account with that email already exists."),
            (other_admin.email, "An account with that email already exists."),
        ):
            with self.subTest(email=submitted_email):
                self.client.cookies.clear()
                self._login_as(self.admin, "admin")
                original_email = db.get_user(self.admin.id).email
                response = self.client.post(
                    "/dashboard/admin/settings/",
                    {
                        "action": "update_admin_email",
                        "admin_email": submitted_email,
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, expected_error)
                self.assertEqual(db.get_user(self.admin.id).email, original_email)

    def test_member_and_trainer_cannot_update_admin_recovery_email(self):
        original_email = db.get_user(self.admin.id).email
        for user, role in (
            (self.member_user, "member"),
            (self.trainer_user, "trainer"),
        ):
            with self.subTest(role=role):
                self.client.cookies.clear()
                self._login_as(user, role)
                response = self.client.post(
                    "/dashboard/admin/settings/",
                    {
                        "action": "update_admin_email",
                        "admin_email": "attacker@gmail.com",
                    },
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(db.get_user(self.admin.id).email, original_email)

    def test_server_side_inactivity_expiry_warns_all_roles(self):
        warning = "Session expired due to inactivity. Please log in again."
        for user, role, dashboard_url, login_url, timeout in (
            (self.admin, "admin", "/dashboard/admin/", "/login/admin/", settings.SESSION_COOKIE_AGE),
            (self.member_user, "member", "/dashboard/member/", "/login/member/", settings.SESSION_COOKIE_AGE),
            (self.trainer_user, "trainer", "/dashboard/trainer/", "/login/trainer/", 3600),
        ):
            with self.subTest(role=role):
                self.client.cookies.clear()
                self._login_as(user, role)
                session = self.client.session
                session["gymflow_last_activity"] = timezone.now().timestamp() - timeout - 1
                self._save_session(session)
                redirect_response = self.client.get(dashboard_url)
                self.assertRedirects(
                    redirect_response, login_url, fetch_redirect_response=False
                )
                expired_cookie = redirect_response.cookies[
                    RoleSessionTimeoutMiddleware.role_cookie
                ]
                self.assertEqual(expired_cookie["max-age"], 0)
                self.assertContains(self.client.get(login_url), warning)

    def test_browser_dropped_session_cookie_expiry_warns_for_all_roles_and_routes(self):
        warning = "Session expired due to inactivity. Please log in again."
        routes = (
            "/dashboard/admin/",
            "/dashboard/member/",
            "/dashboard/trainer/",
            "/attendance/manage/",
        )
        for role in ("admin", "member", "trainer"):
            login_url = f"/login/{role}/"
            for path in routes:
                with self.subTest(role=role, path=path):
                    self.client.cookies.clear()
                    self.client.cookies[RoleSessionTimeoutMiddleware.role_cookie] = role
                    self.client.cookies.pop(settings.SESSION_COOKIE_NAME, None)

                    redirect_response = self.client.get(path)
                    self.assertRedirects(
                        redirect_response, login_url, fetch_redirect_response=False
                    )
                    expired_cookie = redirect_response.cookies[
                        RoleSessionTimeoutMiddleware.role_cookie
                    ]
                    self.assertEqual(expired_cookie["max-age"], 0)

                    login_response = self.client.get(login_url)
                    self.assertContains(login_response, warning)

    def test_expiry_role_cookie_attributes_and_longer_lifetime(self):
        for user, role, timeout in (
            (self.admin, "admin", settings.SESSION_COOKIE_AGE),
            (self.member_user, "member", settings.SESSION_COOKIE_AGE),
            (self.trainer_user, "trainer", 3600),
        ):
            with self.subTest(role=role):
                self.client.cookies.clear()
                self._login_as(user, role)
                response = self.client.get(f"/dashboard/{role}/")
                cookie = response.cookies[RoleSessionTimeoutMiddleware.role_cookie]
                self.assertEqual(cookie.value, role)
                self.assertTrue(cookie["httponly"])
                self.assertEqual(cookie["samesite"], "Lax")
                self.assertGreater(int(cookie["max-age"]), timeout)

    def test_post_logout_clears_expiry_cookie_without_warning_for_all_roles(self):
        warning = "Session expired due to inactivity. Please log in again."
        for user, role in (
            (self.admin, "admin"),
            (self.member_user, "member"),
            (self.trainer_user, "trainer"),
        ):
            with self.subTest(role=role):
                self.client.cookies.clear()
                self._login_as(user, role)
                self.client.get(f"/dashboard/{role}/")

                logout_response = self.client.post("/logout/")
                self.assertRedirects(
                    logout_response, "/login/member/", fetch_redirect_response=False
                )
                expired_cookie = logout_response.cookies[
                    RoleSessionTimeoutMiddleware.role_cookie
                ]
                self.assertEqual(expired_cookie["max-age"], 0)
                login_response = self.client.get("/login/member/")
                self.assertNotContains(login_response, warning)

    def test_production_timeout_values_remain_active_for_all_roles(self):
        for user, role, timeout in (
            (self.admin, "admin", settings.SESSION_COOKIE_AGE),
            (self.member_user, "member", settings.SESSION_COOKIE_AGE),
            (self.trainer_user, "trainer", 3600),
        ):
            with self.subTest(role=role):
                self.client.cookies.clear()
                self._login_as(user, role)
                session = self.client.session
                session["gymflow_last_activity"] = timezone.now().timestamp() - 20
                self._save_session(session)
                response = self.client.get(f"/dashboard/{role}/")
                self.assertEqual(response.status_code, 200)
                self.assertGreaterEqual(
                    self.client.session.get_expiry_age(), timeout - 2
                )
                self.assertLessEqual(self.client.session.get_expiry_age(), timeout)

    def test_registration_duplicates_suggestions_and_age_bounds(self):
        dup = self.client.post("/register/", valid_registration_data(username="MEMBER"))
        self.assertContains(dup, "That username is already taken.")
        self.assertContains(dup, "Available username suggestions:")
        self.assertContains(dup, "MEMBER123")

        dup_email = self.client.post(
            "/register/", valid_registration_data(username="other", email="MEMBER@EXAMPLE.TEST")
        )
        self.assertContains(dup_email, "An account with that email already exists.")

        for bad_age in (14, 101):
            dob = self.today.replace(year=self.today.year - bad_age)
            resp = self.client.post(
                "/register/",
                valid_registration_data(username=f"u{bad_age}", email=f"u{bad_age}@example.test", dob=dob.isoformat()),
            )
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "15 and 100 years old")

        future = (self.today + timedelta(days=1)).isoformat()
        resp = self.client.post(
            "/register/",
            valid_registration_data(username="fut", email="fut@example.test", dob=future),
        )
        self.assertContains(resp, "cannot be in the future")

        ok_resp = self.client.post("/register/", valid_registration_data())
        self.assertRedirects(ok_resp, "/dashboard/member/")
        self.assertIsNotNone(db.authenticate_user("newmember", "StrongPassword123!"))


class NepaliPhoneValidationTests(IsolatedSQLiteTestCase):
    def test_validator_normalizes_valid_and_rejects_invalid_numbers(self):
        valid_cases = {
            "9841234567": "9841234567",
            "9749497453": "9749497453",
            "+9779841234567": "9841234567",
            "+977 98-4123-4567": "9841234567",
            "9779712345678": "9712345678",
            "977-98-1234-5678": "9812345678",
            "9771234567": "9771234567",
        }
        for raw, expected in valid_cases.items():
            with self.subTest(valid=raw):
                cleaned, err = validators.validate_nepali_phone(raw)
                self.assertIsNone(err)
                self.assertEqual(cleaned, expected)

        invalid_cases = (
            "", "9612345678", "9912345678", "1234567890", "981234567",
            "98123456789", "+19841234567", "98412abcde", "9779612345678",
        )
        for raw in invalid_cases:
            with self.subTest(invalid=raw):
                cleaned, err = validators.validate_nepali_phone(raw)
                self.assertIsNone(cleaned)
                self.assertEqual(err, validators.NEPALI_PHONE_ERROR)

    def test_nepali_phone_enforced_across_all_forms(self):
        # 1. Registration normalizes +977 format
        resp = self.client.post("/register/", valid_registration_data(phone="+977 98-4123-4567"))
        self.assertRedirects(resp, "/dashboard/member/")
        self.assertEqual(db.get_member_by_user_id(self.client.session["user_id"]).phone, "9841234567")
        self.client.post("/logout/")

        # Registration rejects 96 prefix
        bad = self.client.post(
            "/register/",
            valid_registration_data(username="badp", email="badp@example.test", phone="9612345678"),
        )
        self.assertContains(bad, validators.NEPALI_PHONE_ERROR)

        # 2. Member profile edit
        self._login_as(self.member_user, "member")
        bad_m = self.client.post(
            "/dashboard/member/",
            {"action": "update_profile", "phone": "1234567890", "dob": "2000-01-01", "height": "170", "weight": "65"},
        )
        self.assertContains(bad_m, validators.NEPALI_PHONE_ERROR)
        ok_m = self.client.post(
            "/dashboard/member/",
            {"action": "update_profile", "phone": "+977-9741-234567", "dob": "2000-01-01", "height": "170", "weight": "65"},
        )
        self.assertRedirects(ok_m, "/dashboard/member/")
        self.assertEqual(db.get_member(self.member.id).phone, "9741234567")

        # 3. Trainer profile edit
        self._login_as(self.trainer_user, "trainer")
        bad_t = self.client.post(
            "/dashboard/trainer/",
            {"action": "update_profile", "first_name": "Asha", "last_name": "T", "email": "trainer@example.test", "phone": "9600000000", "specialization": "HIIT"},
        )
        self.assertContains(bad_t, validators.NEPALI_PHONE_ERROR)
        ok_t = self.client.post(
            "/dashboard/trainer/",
            {"action": "update_profile", "first_name": "Asha", "last_name": "T", "email": "trainer@example.test", "phone": "977 9801234567", "specialization": "HIIT"},
        )
        self.assertRedirects(ok_t, "/dashboard/trainer/")
        self.assertEqual(db.get_trainer(self.trainer.id).phone, "9801234567")

        # 4. Admin add/edit Member & Trainer
        self._login_as(self.admin, "admin")
        bad_am = self.client.post(
            "/dashboard/admin/",
            {"action": "add_member", **valid_registration_data(username="adm_bad", email="ab@e.test", phone="9500000000")},
        )
        self.assertContains(bad_am, validators.NEPALI_PHONE_ERROR)
        bad_et = self.client.post(
            f"/dashboard/admin/trainer/{self.trainer.id}/edit/",
            {"first_name": "Asha", "last_name": "T", "email": "trainer@example.test", "phone": "98123", "specialization": "HIIT"},
        )
        self.assertContains(bad_et, validators.NEPALI_PHONE_ERROR)


class GeofenceAttendanceTests(IsolatedSQLiteTestCase):
    def test_haversine_distance_accuracy(self):
        self.assertAlmostEqual(geo.haversine_distance(27.7172, 85.3240, 27.7172, 85.3240), 0.0, places=2)
        dist = geo.haversine_distance(27.7172, 85.3240, 27.7182, 85.3240)
        self.assertTrue(105 < dist < 115, f"Unexpected distance: {dist}")

    def test_active_member_and_trainer_geofence_check_in_out_and_duplicate(self):
        self._activate_membership(self.member.id)
        self._login_as(self.member_user, "member")

        # Inside radius (~55m away)
        resp = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_in", "latitude": "27.7177", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(resp, "Check-in recorded successfully")
        session = db.open_attendance_for_user(self.member_user.id, self.today)
        self.assertIsNotNone(session)
        self.assertEqual(session.verification_method, "gps")
        self.assertTrue(50 < session.check_in_distance_m < 65)

        # Duplicate check-in prevented
        dup = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_in", "latitude": "27.7172", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(dup, "already have an open check-in session")
        self.assertEqual(len(db.attendance_for_user(self.member_user.id)), 1)

        # Outside radius check-out denied (~389m away)
        far_out = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_out", "latitude": "27.7207", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(far_out, "Attendance denied: You are")
        self.assertContains(far_out, "allowed radius: 150m")
        self.assertIsNotNone(db.open_attendance_for_user(self.member_user.id, self.today))

        # Inside radius check-out succeeds
        ok_out = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_out", "latitude": "27.7172", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(ok_out, "Check-out recorded successfully")
        self.assertIsNone(db.open_attendance_for_user(self.member_user.id, self.today))

        # Trainer GPS check-in & check-out
        self._login_as(self.trainer_user, "trainer")
        t_in = self.client.post(
            "/dashboard/trainer/attendance/",
            {"action": "check_in", "latitude": "27.7173", "longitude": "85.3241"},
            follow=True,
        )
        self.assertContains(t_in, "Check-in recorded successfully")
        self.assertIsNotNone(db.open_attendance_for_user(self.trainer_user.id, self.today))

    def test_unpaid_pending_expired_member_blocked_from_gps_checkin(self):
        self._login_as(self.member_user, "member")
        # Unpaid
        r1 = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_in", "latitude": "27.7172", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(r1, "active, approved membership is required")

        # Pending online payment
        db.create_online_payment(self.member.id, self.plan, "eSewa", "ESW-PEND-1", self.today)
        r2 = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_in", "latitude": "27.7172", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(r2, "active, approved membership is required")

        # Expired approved payment
        self._activate_membership(self.member.id, days_offset=-40)
        r3 = self.client.post(
            "/dashboard/member/attendance/",
            {"action": "check_in", "latitude": "27.7172", "longitude": "85.3240"},
            follow=True,
        )
        self.assertContains(r3, "active, approved membership is required")
        self.assertEqual(db.attendance_for_user(self.member_user.id), [])

    def test_invalid_coordinates_rejected(self):
        self._activate_membership(self.member.id)
        self._login_as(self.member_user, "member")
        for coords in ({}, {"latitude": "91", "longitude": "85"}, {"latitude": "NaN", "longitude": "85"}):
            with self.subTest(coords=coords):
                resp = self.client.post(
                    "/dashboard/member/attendance/",
                    {"action": "check_in", **coords},
                    follow=True,
                )
                self.assertIn("coordinates", resp.content.decode().lower())
                self.assertEqual(db.attendance_for_user(self.member_user.id), [])

    def test_admin_manual_override_and_stale_auto_checkout(self):
        self._login_as(self.admin, "admin")
        resp = self.client.post(
            "/attendance/manage/",
            {"action": "check_in", "target_type": "member", "target_id": self.member.id},
            follow=True,
        )
        self.assertContains(resp, "Manual override check-in recorded")
        rec = db.open_attendance_for_user(self.member_user.id, self.today)
        self.assertEqual(rec.verification_method, "admin_override")
        self.assertEqual(rec.marked_by, self.admin.id)

        out = self.client.post(
            "/attendance/manage/",
            {"action": "check_out", "target_type": "member", "target_id": self.member.id},
            follow=True,
        )
        self.assertContains(out, "Manual override check-out recorded")
        self.assertIsNone(db.open_attendance_for_user(self.member_user.id, self.today))

        # Stale session auto-closes after 1 hour & yesterday caps at midnight
        yesterday = self.today - timedelta(days=1)
        db.check_in_session(self.member_user.id, yesterday, time(23, 30), marked_by=self.admin.id, verification_method="admin_override")
        db.check_in_session(self.trainer_user.id, self.today, time(8, 0), marked_by=self.admin.id, verification_method="admin_override")
        now = timezone.make_aware(datetime.combine(self.today, time(10, 0)))
        self.assertEqual(db.auto_checkout_stale_sessions(now), 2)
        m_att = db.attendance_for_user(self.member_user.id, today=yesterday)[0]
        t_att = db.attendance_for_user(self.trainer_user.id, today=self.today)[0]
        self.assertEqual(m_att.check_out_time, time(23, 59, 59, 999999))
        self.assertEqual(t_att.check_out_time, time(9, 0))


class PaymentWorkflowTests(IsolatedSQLiteTestCase):
    def test_member_ui_omits_cash_and_rejects_cash_post(self):
        self._login_as(self.member_user, "member")
        page = self.client.get("/dashboard/member/")
        self.assertContains(page, "9841000001")
        self.assertContains(page, "9841000002")
        self.assertContains(page, "Paying by cash?")
        self.assertNotContains(page, 'value="Cash"')
        self.assertNotContains(page, 'value="cash"')

        for cash_val in ("cash", "Cash", "CASH"):
            with self.subTest(method=cash_val):
                resp = self.client.post(
                    "/dashboard/member/",
                    {"action": "pay", "plan_id": self.plan.id, "payment_method": cash_val, "transaction_ref": f"REF-{cash_val}"},
                )
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, "Cash payments can only be recorded by the Admin")
        self.assertEqual(db.list_all_payments(), [])

    def test_online_payment_pending_duplicate_ref_approve_and_reject(self):
        self._login_as(self.member_user, "member")
        resp = self.client.post(
            "/dashboard/member/",
            {"action": "pay", "plan_id": self.plan.id, "payment_method": "eSewa", "transaction_ref": "ESW-99001"},
            follow=True,
        )
        self.assertContains(resp, "submitted for verification")
        self.assertFalse(db.active_membership_exists(self.member_user.id, self.today))
        self.assertEqual(db.total_approved_revenue(), Decimal("0.00"))
        self.assertEqual(db.pending_payment_count(), 1)

        # Duplicate transaction_ref (case-insensitive) blocked
        dup = self.client.post(
            "/dashboard/member/",
            {"action": "pay", "plan_id": self.plan.id, "payment_method": "Khalti", "transaction_ref": "esw-99001"},
        )
        self.assertContains(dup, "already been submitted")

        # Second pending payment to reject
        self.client.post(
            "/dashboard/member/",
            {"action": "pay", "plan_id": self.plan.id, "payment_method": "Khalti", "transaction_ref": "KHL-BAD-1"},
        )
        pending = db.list_pending_payments()
        self.assertEqual(len(pending), 2)
        p_approve = next(p for p in pending if p.transaction_ref == "ESW-99001")
        p_reject = next(p for p in pending if p.transaction_ref == "KHL-BAD-1")

        # Admin dashboard displays pending payment badge
        self._login_as(self.admin, "admin")
        adm_dash = self.client.get("/dashboard/admin/")
        self.assertContains(adm_dash, "2 pending")

        # Reject second payment -> stays inactive, excluded from revenue
        self.client.post(
            "/dashboard/admin/payments/",
            {"action": "reject_payment", "payment_id": p_reject.id, "remarks": "Invalid ref"},
        )
        self.assertEqual(db.get_payment_invoice(p_reject.id).status, "rejected")
        self.assertEqual(db.total_approved_revenue(), Decimal("0.00"))

        # Approve first payment -> activates membership, counts in revenue
        self.client.post(
            "/dashboard/admin/payments/",
            {"action": "approve_payment", "payment_id": p_approve.id, "remarks": "Verified"},
        )
        self.assertTrue(db.active_membership_exists(self.member_user.id, self.today))
        self.assertEqual(db.total_approved_revenue(), Decimal("2500.00"))

        # Double approve handled gracefully
        dup_app = self.client.post(
            "/dashboard/admin/payments/",
            {"action": "approve_payment", "payment_id": p_approve.id},
            follow=True,
        )
        self.assertContains(dup_app, "already been processed")

    def test_admin_cash_collection_replaces_previous_plan_and_invoice_permissions(self):
        plan_3m_id = db.catalog_save("plan", {"name": "3 Months", "duration_days": 90, "price": Decimal("6500.00")})
        other_member_user = self._create_member("other", "other@example.test")

        self._login_as(self.admin, "admin")
        self.client.post(
            "/dashboard/admin/payments/",
            {"action": "collect_cash", "member_id": self.member.id, "plan_id": self.plan.id, "remarks": "First"},
        )
        self.client.post(
            "/dashboard/admin/payments/",
            {"action": "collect_cash", "member_id": self.member.id, "plan_id": plan_3m_id, "remarks": "Upgrade"},
        )
        payments = db.list_all_payments()
        self.assertEqual(len(payments), 2)
        active_payments = [p for p in payments if p.is_active]
        self.assertEqual(len(active_payments), 1)
        self.assertEqual(active_payments[0].plan_id, plan_3m_id)
        self.assertEqual(active_payments[0].status, "approved")
        self.assertIsNone(active_payments[0].transaction_ref)
        self.assertEqual(active_payments[0].verified_by, self.admin.id)
        self.assertEqual(db.total_approved_revenue(), Decimal("9000.00"))

        inv_url = f"/dashboard/member/invoice/{active_payments[0].id}/"
        # Admin can view
        self.assertContains(self.client.get(inv_url), "Payment Invoice")
        # Owning member can view
        self._login_as(self.member_user, "member")
        self.assertContains(self.client.get(inv_url), "Upgrade")
        # Another member cannot view
        self._login_as(other_member_user, "member")
        self.assertEqual(self.client.get(inv_url).status_code, 403)
        # Trainer cannot view
        self._login_as(self.trainer_user, "trainer")
        self.assertEqual(self.client.get(inv_url).status_code, 403)


class TrainerWorkflowBMICrudAndSecurityTests(IsolatedSQLiteTestCase):
    def test_trainer_requests_single_bulk_diet_notes_and_bmi(self):
        m2 = self._create_member("member2", "m2@example.test", height="160.00", weight="80.00")
        m3 = self._create_member("member3", "m3@example.test", height="175.00", weight="70.00")
        for mid in (self.member.id, m2.member_profile.id, m3.member_profile.id):
            self._activate_membership(mid)

        # Unpaid member cannot request
        unpaid = self._create_member("unpaid", "unpaid@example.test")
        self._login_as(unpaid, "member")
        resp = self.client.post(
            "/dashboard/member/",
            {"action": "request_trainer", "trainer": str(self.trainer.id), "exercises": [str(self.exercise_id)]},
            follow=True,
        )
        self.assertContains(resp, "Active membership subscription required")

        # Paid members request trainer
        for user in (self.member_user, m2, m3):
            self._login_as(user, "member")
            self.client.post(
                "/dashboard/member/",
                {"action": "request_trainer", "trainer": str(self.trainer.id), "exercises": [str(self.exercise_id)]},
            )

        self._login_as(self.trainer_user, "trainer")
        # Approve only member1
        self.client.post(
            "/dashboard/trainer/",
            {"action": "approve_selected", "selected_members": [str(self.member.id)]},
        )
        self.assertEqual(db.get_member(self.member.id).assigned_trainer_id, self.trainer.id)
        self.assertIsNone(db.get_member(m2.member_profile.id).assigned_trainer_id)

        # Reject remaining via reject_all
        self.client.post("/dashboard/trainer/", {"action": "reject_all"})
        self.assertIsNone(db.get_member(m2.member_profile.id).pending_trainer_id)
        self.assertIsNone(db.get_member(m3.member_profile.id).pending_trainer_id)

        # Save workout & diet note
        self.client.post(
            "/dashboard/trainer/",
            {
                "action": "save_workout",
                "member_id": str(self.member.id),
                "exercises": [str(self.exercise_id)],
                "diet_note": "High protein breakfast",
            },
        )
        trainer_page = self.client.get("/dashboard/trainer/")
        self.assertNotContains(trainer_page, "<select")
        self.assertContains(trainer_page, "22.5")
        self.assertContains(trainer_page, "Normal")
        self.assertContains(trainer_page, "High protein breakfast")

        # Verify member BMI & diet note
        self._login_as(self.member_user, "member")
        m_page = self.client.get("/dashboard/member/")
        self.assertContains(m_page, "22.5 (Normal)")
        self.assertContains(m_page, "High protein breakfast")

    def test_bmi_categories_and_expiry_banners(self):
        self.assertEqual(validators.calculate_bmi(170, 50)[:2], (17.3, "Underweight"))
        self.assertEqual(validators.calculate_bmi(170, 65)[:2], (22.5, "Normal"))
        self.assertEqual(validators.calculate_bmi(170, 80)[:2], (27.7, "Overweight"))
        self.assertEqual(validators.calculate_bmi(170, 95)[:2], (32.9, "Obese"))

        # Expiring within 7 days banner
        short_plan_id = db.catalog_save("plan", {"name": "Weekly", "duration_days": 5, "price": Decimal("500.00")})
        self._activate_membership(self.member.id, db.get_plan(short_plan_id))
        self._login_as(self.member_user, "member")
        self.assertContains(self.client.get("/dashboard/member/"), "Renewal reminder:")

        # Expired banner
        self._activate_membership(self.member.id, db.get_plan(short_plan_id), days_offset=-10)
        self.assertContains(self.client.get("/dashboard/member/"), "Membership expired:")

    def test_custom_admin_crud_settings_and_form_isolation(self):
        self._login_as(self.admin, "admin")
        # Custom Settings CRUD
        resp = self.client.post(
            "/dashboard/admin/settings/",
            {
                "gym_name": "Iron Peak Gym",
                "gym_latitude": "27.7000",
                "gym_longitude": "85.3100",
                "allowed_radius_meters": "200",
                "esewa_id": "9841999999",
                "khalti_id": "9841888888",
            },
        )
        self.assertRedirects(resp, "/dashboard/admin/settings/")
        gs = db.get_settings()
        self.assertEqual(gs.gym_name, "Iron Peak Gym")
        self.assertEqual(gs.allowed_radius_meters, 200)
        self.assertEqual(gs.esewa_id, "9841999999")

        # Catalog CRUD (Plan, Exercise, Equipment)
        self.client.post(
            "/dashboard/admin/catalog/plan/",
            {"action": "create", "name": "1 Year", "duration_days": "365", "price": "20000.00"},
        )
        self.assertTrue(db.catalog_name_exists("plan", "1 Year"))
        self.client.post(
            "/dashboard/admin/catalog/exercise/",
            {"action": "create", "name": "Deadlift", "category": "Strength", "description": "Hinge"},
        )
        ex = next(x for x in db.list_exercises() if x.name == "Deadlift")
        self.client.post(
            f"/dashboard/admin/catalog/exercise/{ex.id}/edit/",
            {"action": "update", "object_id": ex.id, "name": "Romanian Deadlift", "category": "Legs", "description": "Hinge"},
        )
        self.assertTrue(db.catalog_name_exists("exercise", "Romanian Deadlift"))
        self.client.post("/dashboard/admin/catalog/exercise/", {"action": "delete", "object_id": ex.id})
        self.assertFalse(db.catalog_name_exists("exercise", "Romanian Deadlift"))

        # Error isolation: failed add_equipment should not leak into add_exercise inputs
        bad_eq = self.client.post(
            "/dashboard/admin/",
            {"action": "add_equipment", "name": "LEAKED_NAME_TEST", "quantity": "-5", "condition": "Bad"},
        )
        self.assertEqual(bad_eq.content.decode().count("LEAKED_NAME_TEST"), 1)

        # Hard delete member cascades payments/requests/attendance
        self._activate_membership(self.member.id)
        db.check_in_session(self.member_user.id, self.today, time(9, 0), marked_by=self.admin.id, verification_method="admin_override")
        self.client.post("/dashboard/admin/", {"action": "delete_member", "member_id": self.member.id})
        self.assertIsNone(db.get_member(self.member.id))
        self.assertIsNone(db.get_user(self.member_user.id))

    def test_xss_escaping_and_minimal_javascript_constraint(self):
        uid = db.create_user_profile(
            {
                "username": "xssmember",
                "first_name": "<script>alert(1)</script>",
                "last_name": "Test",
                "email": "xss@example.test",
                "password": make_password("StrongPassword123!"),
            },
            "member",
            {"phone": "9841001122", "dob": date(2000, 1, 1), "height": Decimal("170"), "weight": Decimal("65")},
        )
        xss_user = db.get_user(uid)
        self._login_as(xss_user, "member")
        m_page = self.client.get("/dashboard/member/")
        self.assertContains(m_page, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(m_page, "<script>alert(1)</script>")
        # Only 1 tiny geolocation <script> tag allowed on member & trainer dashboards
        self.assertEqual(m_page.content.decode().count("<script"), 1)
        self.assertContains(m_page, "navigator.geolocation")

        self._login_as(self.trainer_user, "trainer")
        t_page = self.client.get("/dashboard/trainer/")
        self.assertEqual(t_page.content.decode().count("<script"), 1)
        self.assertContains(t_page, "navigator.geolocation")

        # Admin settings allows 1 tiny geolocation snippet for capturing gym coordinates
        self._login_as(self.admin, "admin")
        s_page = self.client.get("/dashboard/admin/settings/")
        self.assertEqual(s_page.content.decode().count("<script"), 1)
        self.assertContains(s_page, "Use Current Location")
        self.assertContains(s_page, "navigator.geolocation.getCurrentPosition")
        self.assertContains(s_page, "set_gym_latitude")
        self.assertContains(s_page, "set_gym_longitude")
        self.assertContains(s_page, "Location captured. Click Save gym settings.")

        # Zero <script> tags on remaining admin pages and public pages
        for url in ("/dashboard/admin/", "/dashboard/admin/payments/", "/dashboard/admin/catalog/", "/attendance/manage/"):
            with self.subTest(url=url):
                self.assertNotIn("<script", self.client.get(url).content.decode().lower())
        self.client.post("/logout/")
        for url in ("/login/member/", "/register/", "/forgot-password/"):
            with self.subTest(url=url):
                self.assertNotIn("<script", self.client.get(url).content.decode().lower())

        # 4th allowed <script> route: /verify-otp/ 60-second resend countdown timer only
        sess = self.client.session
        sess[PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY] = self.member_user.id
        self._save_session(sess)
        v_page = self.client.get(reverse("verify_otp"))
        self.assertEqual(v_page.content.decode().count("<script"), 1)
        self.assertContains(v_page, "otp-countdown-text")
        self.assertContains(v_page, "setInterval")


class PasswordResetOTPTests(IsolatedSQLiteTestCase):
    def _request_code(self, email=None):
        return self.client.post(reverse("forgot_password"), {"email": email or self.member_user.email})

    def _extract_code(self):
        match = re.search(r"verification code is ([0-9]{6})", mail.outbox[-1].body)
        self.assertIsNotNone(match)
        return match.group(1)

    def _verify_code(self, code):
        return self.client.post(reverse("verify_otp"), {"otp": code})

    def test_updated_admin_email_receives_otp_and_completes_password_reset(self):
        self._login_as(self.admin, "admin")
        new_email = "new.admin+recovery@gmail.com"
        update_response = self.client.post(
            "/dashboard/admin/settings/",
            {
                "action": "update_admin_email",
                "admin_email": new_email.upper(),
            },
            follow=True,
        )
        self.assertContains(update_response, "Admin recovery email updated successfully.")
        self.assertEqual(db.get_user(self.admin.id).email, new_email)
        self.client.post("/logout/")

        with patch("gym.views.secrets.randbelow", return_value=654321):
            request_response = self.client.post(
                reverse("forgot_password"),
                {"email": new_email, "role": "admin"},
            )
        self.assertRedirects(
            request_response,
            reverse("verify_otp"),
            fetch_redirect_response=False,
        )
        self.assertEqual(mail.outbox[-1].to, [new_email])
        self.assertEqual(
            self.client.session[PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY],
            self.admin.id,
        )

        verify_page = self.client.get(reverse("verify_otp"))
        self.assertContains(verify_page, "otp-countdown-text")
        remaining = re.search(
            r'data-remaining="([0-9]+)"',
            verify_page.content.decode(),
        )
        self.assertIsNotNone(remaining)
        self.assertGreaterEqual(int(remaining.group(1)), 1)
        self.assertLessEqual(int(remaining.group(1)), 60)

        code = self._extract_code()
        self.assertEqual(code, "654321")
        self.assertRedirects(self._verify_code(code), reverse("reset_password"))
        reset_response = self.client.post(
            reverse("reset_password"),
            {
                "new_password": "Violet!Trail94Canyon",
                "confirm_password": "Violet!Trail94Canyon",
            },
        )
        self.assertRedirects(reset_response, reverse("login_admin"))
        self.assertIsNotNone(db.authenticate_user("admin", "Violet!Trail94Canyon"))
        self.assertIsNone(db.authenticate_user("admin", "AdminPassword123!"))

    def test_full_otp_reset_flow_and_edge_cases(self):
        # Unregistered email
        self.assertContains(self._request_code("nobody@example.test"), "No account was found")
        self.assertEqual(mail.outbox, [])

        # Duplicate email
        self._create_member("dupemail", email=self.member_user.email.upper())
        self.assertContains(self._request_code(), "associated with multiple accounts")
        db.admin_delete_user(db.get_member_by_user_id(db._one("SELECT id FROM auth_user WHERE username='dupemail'").id).id, "member")

        # Missing email config
        with override_settings(EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="", DEFAULT_FROM_EMAIL=""):
            self.assertContains(self._request_code(), "not configured")

        # SMTP failure clears challenge
        with patch("gym.views.send_mail", side_effect=smtplib.SMTPAuthenticationError(535, b"bad auth")):
            resp = self._request_code()
        self.assertContains(resp, "Unable to send a password reset email")
        self.assertEqual(db.get_password_challenge(self.member_user.id).otp_hash, "")

        # Successful send + resend cooldown + old code invalidation
        t0 = timezone.now() - timedelta(seconds=90)
        with patch("gym.views.secrets.randbelow", side_effect=[111111, 222222]):
            with patch("gym.views.timezone.now", return_value=t0):
                self.assertRedirects(self._request_code(), reverse("verify_otp"), fetch_redirect_response=False)
                code1 = self._extract_code()
            challenge = db.get_password_challenge(self.member_user.id)
            self.assertTrue(check_password(code1, challenge.otp_hash))
            self.assertNotEqual(challenge.otp_hash, code1)
            with patch("gym.views.timezone.now", return_value=t0 + timedelta(seconds=59)):
                self.assertContains(self._request_code(), "Please wait 1 second before requesting a new verification code.")
            with patch("gym.views.timezone.now", return_value=t0 + timedelta(seconds=60)):
                self.assertRedirects(self._request_code(), reverse("verify_otp"), fetch_redirect_response=False)
                code2 = self._extract_code()

        self.assertNotEqual(code1, code2)
        self.assertContains(self._verify_code(code1), "invalid or expired")
        self.assertEqual(db.get_password_challenge(self.member_user.id).failed_attempts, 1)

        # Verify code2 and ensure reuse blocked
        self.assertRedirects(self._verify_code(code2), reverse("reset_password"))
        self.assertIn(PASSWORD_RESET_SESSION_KEY, self.client.session)

        # Mismatch & weak password rejected
        self.assertContains(
            self.client.post(reverse("reset_password"), {"new_password": "NewStrongPassword456!", "confirm_password": "Other"}),
            "passwords do not match",
        )
        self.assertContains(
            self.client.post(reverse("reset_password"), {"new_password": "short", "confirm_password": "short"}),
            "too short",
        )

        # Valid reset succeeds and clears challenge
        resp = self.client.post(
            reverse("reset_password"),
            {"new_password": "NewStrongPassword456!", "confirm_password": "NewStrongPassword456!"},
        )
        self.assertRedirects(resp, reverse("login_member"))
        self.assertIsNotNone(db.authenticate_user("member", "NewStrongPassword456!"))
        self.assertIsNone(db.authenticate_user("member", "MemberPassword123!"))
        cleared = db.get_password_challenge(self.member_user.id)
        self.assertEqual(cleared.otp_hash, "")
        self.assertIsNone(cleared.verified_at)

    def test_otp_expiry_and_five_attempt_lockout(self):
        issued = timezone.now() - timedelta(minutes=10)
        db.save_password_challenge(
            self.member_user.id,
            {"otp_hash": make_password("012345"), "issued_at": issued, "failed_attempts": 0},
        )
        sess = self.client.session
        sess[PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY] = self.member_user.id
        self._save_session(sess)
        with patch("gym.views.timezone.now", return_value=issued + timedelta(minutes=10)):
            self.assertContains(self._verify_code("012345"), "invalid or expired")

        # 5 wrong attempts trigger 10-min lockout
        self._request_code()
        good = self._extract_code()
        wrong = "000000" if good != "000000" else "000001"
        for _ in range(5):
            resp = self._verify_code(wrong)
        self.assertContains(resp, "wait 10 minutes")
        self.assertIsNotNone(db.get_password_challenge(self.member_user.id).locked_until)
        self.assertContains(self._request_code(), "Too many incorrect codes")

    def test_trainer_full_otp_reset_flow_role_scoped_and_similar_password(self):
        # Simulate a legacy member sharing the trainer's email (case-insensitive)
        self._create_member("sameemail", email=self.trainer_user.email.upper())

        # Trainer login page passes role=trainer into forgot-password flow
        login_page = self.client.get(reverse("login_trainer"))
        self.assertContains(login_page, 'href="/forgot-password/?role=trainer"')
        forgot_page = self.client.get("/forgot-password/?role=trainer")
        self.assertContains(forgot_page, 'name="role" value="trainer"')
        self.assertContains(forgot_page, f'href="{reverse("login_trainer")}"')

        # Role-scoped lookup sends OTP strictly to the Trainer account despite email collision
        resp = self.client.post(
            reverse("forgot_password"),
            {"email": self.trainer_user.email, "role": "trainer"},
        )
        self.assertRedirects(resp, reverse("verify_otp"), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.trainer_user.email])
        self.assertEqual(
            self.client.session[PASSWORD_RESET_PENDING_USER_ID_SESSION_KEY],
            self.trainer_user.id,
        )

        # Verify OTP page omits "Use a different email" and preserves trainer role in session
        verify_page = self.client.get(reverse("verify_otp"))
        self.assertNotContains(verify_page, "Use a different email")
        self.assertEqual(
            self.client.session[PASSWORD_RESET_ROLE_SESSION_KEY],
            "trainer",
        )

        code = self._extract_code()
        self.assertRedirects(self._verify_code(code), reverse("reset_password"))

        # Password similar to trainer name/username returns a clean validation error (no AttributeError 500)
        similar_resp = self.client.post(
            reverse("reset_password"),
            {"new_password": "ashatrainer", "confirm_password": "ashatrainer"},
        )
        self.assertEqual(similar_resp.status_code, 200)
        self.assertContains(similar_resp, "too similar")

        # Valid new password resets Trainer, redirects to /login/trainer/, and logs in
        ok_resp = self.client.post(
            reverse("reset_password"),
            {"new_password": "TrainerNewStrong99!", "confirm_password": "TrainerNewStrong99!"},
        )
        self.assertRedirects(ok_resp, reverse("login_trainer"))
        self.assertIsNotNone(db.authenticate_user("trainer", "TrainerNewStrong99!"))
        self.assertIsNone(db.authenticate_user("trainer", "TrainerPassword123!"))
        # Member with shared email remains untouched
        self.assertIsNotNone(db.authenticate_user("sameemail", "MemberPassword123!"))

        login_ok = self.client.post(
            reverse("login_trainer"),
            {"identifier": self.trainer_user.email, "password": "TrainerNewStrong99!"},
        )
        self.assertRedirects(login_ok, reverse("trainer_dashboard"))

    def test_otp_60s_resend_countdown_ui_and_server_lock(self):
        t0 = timezone.now()
        with patch("gym.views.secrets.randbelow", side_effect=[333333, 444444]):
            with patch("gym.views.timezone.now", return_value=t0):
                resp = self._request_code()
                self.assertRedirects(resp, reverse("verify_otp"), fetch_redirect_response=False)
                self.assertEqual(len(mail.outbox), 1)
                first_code = self._extract_code()

                # Immediately after request: countdown=60, Resend button disabled
                v0 = self.client.get(reverse("verify_otp"))
                self.assertContains(v0, 'data-remaining="60"')
                self.assertContains(v0, "01:00")
                self.assertContains(v0, "disabled>Resend Code (01:00)</button>")

            # Mid-countdown refresh resumes from exact server-calculated remaining seconds
            with patch("gym.views.timezone.now", return_value=t0 + timedelta(seconds=18)):
                v1 = self.client.get(reverse("verify_otp"))
                self.assertContains(v1, 'data-remaining="42"')
                self.assertContains(v1, "You can request a new code in")
                self.assertContains(v1, "00:42")
                self.assertContains(v1, "disabled>Resend Code (00:42)</button>")

                # Server strictly blocks bypassed resend POST before 60 seconds
                blocked = self.client.post(reverse("verify_otp"), {"action": "resend"}, follow=True)
                self.assertContains(blocked, "Please wait 42 seconds before requesting a new verification code.")
                self.assertEqual(len(mail.outbox), 1)

            # After 60s elapsed: button enabled, resend succeeds and resets timer to 60s
            with patch("gym.views.timezone.now", return_value=t0 + timedelta(seconds=60)):
                v2 = self.client.get(reverse("verify_otp"))
                self.assertContains(v2, 'data-remaining="0"')
                self.assertContains(v2, ">Resend Verification Code</button>")
                self.assertNotContains(v2, "disabled>Resend Code")

                ok_resend = self.client.post(reverse("verify_otp"), {"action": "resend"}, follow=True)
                self.assertContains(ok_resend, "new verification code has been sent")
                self.assertContains(ok_resend, 'data-remaining="60"')
                self.assertEqual(len(mail.outbox), 2)
                second_code = self._extract_code()
                self.assertNotEqual(first_code, second_code)


class SecurityHardeningTests(IsolatedSQLiteTestCase):
    def test_sql_injection_payloads_rejected_and_tables_intact(self):
        sqli_payloads = (
            "' OR '1'='1",
            "admin'--",
            "'; DROP TABLE auth_user;--",
        )
        for payload in sqli_payloads:
            with self.subTest(login_payload=payload):
                resp = self.client.post("/login/admin/", {"identifier": payload, "password": payload})
                self.assertContains(resp, "Invalid credentials")
                self.assertNotIn("user_id", self.client.session)

        # Search query on /attendance/manage/ safely binds LIKE parameters & escapes wildcards
        self._login_as(self.admin, "admin")
        for payload in sqli_payloads + ("%_%", "\\"):
            with self.subTest(search_payload=payload):
                resp = self.client.get("/attendance/manage/", {"q": payload})
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn("syntax error", resp.content.decode().lower())

        # Registration & payment transaction_ref stay safe and tables remain intact
        self.client.post("/logout/")
        reg = self.client.post(
            "/register/",
            valid_registration_data(username="sqliuser", first_name="'; DROP TABLE auth_user;--", email="sqli@example.test"),
        )
        self.assertRedirects(reg, "/dashboard/member/")
        pay = self.client.post(
            "/dashboard/member/",
            {"action": "pay", "plan_id": self.plan.id, "payment_method": "eSewa", "transaction_ref": "REF';--"},
        )
        self.assertContains(pay, "may contain only letters, numbers")
        self.assertIsNotNone(db.get_user(self.admin.id))
        self.assertIsNotNone(db.get_user(self.member_user.id))

    def test_xss_payloads_escaped_everywhere(self):
        payloads = ['"><script>alert(1)</script>', "<img src=x onerror=alert(1)>"]
        self._activate_membership(self.member.id)

        for raw in payloads:
            with self.subTest(payload=raw):
                self._login_as(self.admin, "admin")
                self.client.post(
                    f"/dashboard/admin/member/{self.member.id}/edit/",
                    {
                        "first_name": raw, "last_name": "Safe", "email": self.member_user.email,
                        "phone": "9841234567", "dob": "2000-01-01", "height": "170", "weight": "65",
                        "assigned_trainer": str(self.trainer.id),
                    },
                )
                self.client.post(
                    "/dashboard/admin/catalog/exercise/",
                    {"action": "create", "name": raw, "category": raw, "description": raw},
                )
                pid = db.collect_cash_payment(self.member.id, self.plan, self.admin.id, self.today, timezone.now(), raw)
                for url in ("/dashboard/admin/", "/dashboard/admin/payments/", "/dashboard/admin/catalog/exercise/"):
                    html = self.client.get(url).content.decode()
                    self.assertNotIn(raw, html)
                    self.assertNotIn("<img src=x onerror", html)

                self._login_as(self.trainer_user, "trainer")
                self.client.post(
                    "/dashboard/trainer/",
                    {"action": "save_workout", "member_id": str(self.member.id), "exercises": [str(self.exercise_id)], "diet_note": raw},
                )
                t_html = self.client.get("/dashboard/trainer/").content.decode()
                self.assertNotIn(raw, t_html)
                self.assertNotIn("<img src=x onerror", t_html)

                self._login_as(self.member_user, "member")
                m_html = self.client.get("/dashboard/member/").content.decode()
                inv_html = self.client.get(f"/dashboard/member/invoice/{pid}/").content.decode()
                self.assertNotIn(raw, m_html)
                self.assertNotIn(raw, inv_html)
                self.assertNotIn("<img src=x onerror", m_html)

    def test_csrf_enforced_and_headers_configured(self):
        csrf_client = Client(enforce_csrf_checks=True)
        resp = csrf_client.post("/login/member/", {"identifier": "member", "password": "MemberPassword123!"})
        self.assertEqual(resp.status_code, 403)

        page = self.client.get("/login/member/")
        self.assertEqual(page.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(page.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")

    def test_idor_payment_tampering_and_get_mutation_blocked(self):
        trainer2_user = self._create_trainer("trainer2", "trainer2@example.test", phone="9800000088")
        self._activate_membership(self.member.id)

        self._login_as(self.member_user, "member")
        self.client.post("/dashboard/member/", {"action": "request_trainer", "trainer": str(self.trainer.id)})

        self._login_as(trainer2_user, "trainer")
        self.client.post("/dashboard/trainer/", {"action": "approve_request", "member_id": str(self.member.id)})
        self.assertIsNone(db.get_member(self.member.id).assigned_trainer_id)

        self._login_as(self.trainer_user, "trainer")
        self.client.post("/dashboard/trainer/", {"action": "approve_request", "member_id": str(self.member.id)})
        self._login_as(trainer2_user, "trainer")
        tamper = self.client.post(
            "/dashboard/trainer/",
            {"action": "save_workout", "member_id": str(self.member.id), "diet_note": "Hacked!"},
        )
        self.assertEqual(tamper.status_code, 403)
        self.assertEqual(db.get_member(self.member.id).diet_note, "")

        self._login_as(self.member_user, "member")
        self.client.post(
            "/dashboard/member/",
            {
                "action": "pay", "plan_id": self.plan.id, "payment_method": "eSewa",
                "transaction_ref": "ESW-TAMPER-1", "amount": "1", "status": "approved", "is_active": "1",
            },
        )
        submitted = next(p for p in db.list_all_payments() if p.transaction_ref == "ESW-TAMPER-1")
        self.assertEqual(submitted.amount, Decimal("2500.00"))
        self.assertEqual(submitted.status, "pending")
        self.assertFalse(bool(submitted.is_active))

        self.assertEqual(self.client.get("/logout/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/member/attendance/").status_code, 403)
        self._login_as(self.trainer_user, "trainer")
        self.assertEqual(self.client.get("/dashboard/trainer/attendance/").status_code, 403)

    def test_session_fixation_rotation_and_csprng_otp(self):
        self.client.get("/login/member/")
        pre_session = self.client.session
        pre_session["attacker_marker"] = "stale"
        self._save_session(pre_session)
        old_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value

        self.client.post("/login/member/", {"identifier": "member", "password": "MemberPassword123!"})
        new_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertNotEqual(old_cookie, new_cookie)
        self.assertNotIn("attacker_marker", self.client.session)

        with patch("gym.views.secrets.randbelow", return_value=765432) as mocked_rng:
            self.client.post(reverse("forgot_password"), {"email": self.member_user.email})
            mocked_rng.assert_called_once_with(1_000_000)
        self.assertIn("765432", mail.outbox[-1].body)

        with self.assertRaises(ValueError):
            with db.connection() as conn:
                db._ensure_column(conn, "gym_payment", "evil; DROP TABLE auth_user", "TEXT")
