"""Raw SQLite data access layer for Gym Flow (zero Django ORM)."""

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import sqlite3
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.utils import timezone

_INITIALIZED_PATHS = set()

_DECIMAL_FIELDS = (
    "price",
    "amount",
    "height",
    "weight",
    "check_in_latitude",
    "check_in_longitude",
    "check_out_latitude",
    "check_out_longitude",
)
_DATE_FIELDS = ("date", "dob", "paid_date", "expiry_date")
_TIME_FIELDS = ("check_in_time", "check_out_time")
_DATETIME_FIELDS = (
    "issued_at",
    "locked_until",
    "verified_at",
    "created_at",
    "updated_at",
    "last_login",
    "date_joined",
)


# === CONNECTION & SCHEMA MANAGEMENT ===
def _db_path():
    return str(settings.DATABASES["default"]["NAME"])


@contextmanager
def connection():
    """Open a SQLite connection with Row factory and foreign-key checks enabled."""
    database_name = _db_path()
    conn = sqlite3.connect(
        database_name,
        timeout=30,
        uri=database_name.startswith("file:"),
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction():
    """Execute a group of SQLite statements atomically inside one transaction."""
    with connection() as conn:
        with conn:
            yield conn


_ALLOWED_MIGRATION_COLUMNS = {
    ("gym_payment", "status"): "VARCHAR(16) NOT NULL DEFAULT 'approved'",
    ("gym_payment", "transaction_ref"): "VARCHAR(100) NULL",
    ("gym_payment", "verified_by"): "INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL",
    ("gym_payment", "verified_at"): "DATETIME NULL",
    ("gym_payment", "remarks"): "TEXT NOT NULL DEFAULT ''",
    ("gym_attendance", "check_in_distance_m"): "REAL NULL",
    ("gym_attendance", "check_out_distance_m"): "REAL NULL",
    ("gym_attendance", "marked_by"): "INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL",
    ("gym_attendance", "verification_method"): "VARCHAR(20) NOT NULL DEFAULT 'gps'",
}


def _ensure_column(conn, table, column, definition):
    """Safely add an allowlisted column to an existing SQLite table if missing."""
    expected_def = _ALLOWED_MIGRATION_COLUMNS.get((table, column))
    if expected_def is None or definition != expected_def:
        raise ValueError(f"Disallowed schema migration column: {table}.{column}")
    existing = {
        row["name"]
        for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    }
    if column not in existing:
        conn.execute(f'ALTER TABLE "{table}" ADD COLUMN {column} {expected_def}')


def ensure_db():
    """Ensure the active SQLite database has all required tables and upgraded columns."""
    path = _db_path()
    if path in _INITIALIZED_PATHS:
        return
    init_db()


def init_db():
    """Create all Gym Flow tables and safely upgrade any existing db.sqlite3 schema."""
    statements = (
        """CREATE TABLE IF NOT EXISTS auth_user (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            password VARCHAR(128) NOT NULL,
            last_login DATETIME NULL,
            is_superuser BOOL NOT NULL DEFAULT 0,
            username VARCHAR(150) NOT NULL UNIQUE,
            last_name VARCHAR(150) NOT NULL DEFAULT '',
            email VARCHAR(254) NOT NULL DEFAULT '',
            is_staff BOOL NOT NULL DEFAULT 0,
            is_active BOOL NOT NULL DEFAULT 1,
            date_joined DATETIME NOT NULL,
            first_name VARCHAR(150) NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE IF NOT EXISTS gym_adminprofile (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE REFERENCES auth_user(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS gym_trainerprofile (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone VARCHAR(20) NOT NULL,
            specialization VARCHAR(120) NOT NULL,
            user_id INTEGER NOT NULL UNIQUE REFERENCES auth_user(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS gym_memberprofile (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone VARCHAR(20) NOT NULL,
            dob DATE NOT NULL,
            height DECIMAL NOT NULL,
            weight DECIMAL NOT NULL,
            diet_note TEXT NOT NULL DEFAULT '',
            user_id INTEGER NOT NULL UNIQUE REFERENCES auth_user(id) ON DELETE CASCADE,
            assigned_trainer_id INTEGER NULL REFERENCES gym_trainerprofile(id) ON DELETE SET NULL,
            pending_trainer_id INTEGER NULL REFERENCES gym_trainerprofile(id) ON DELETE SET NULL
        )""",
        """CREATE TABLE IF NOT EXISTS gym_passwordresetchallenge (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            otp_hash VARCHAR(128) NOT NULL DEFAULT '',
            issued_at DATETIME NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK(failed_attempts >= 0),
            locked_until DATETIME NULL,
            verified_at DATETIME NULL,
            user_id INTEGER NOT NULL UNIQUE REFERENCES auth_user(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS gym_trainerrequest (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            status VARCHAR(10) NOT NULL DEFAULT 'pending',
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            member_id INTEGER NOT NULL REFERENCES gym_memberprofile(id) ON DELETE CASCADE,
            trainer_id INTEGER NOT NULL REFERENCES gym_trainerprofile(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS gym_exercise (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(100) NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            category VARCHAR(80) NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE IF NOT EXISTS gym_memberprofile_selected_exercises (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memberprofile_id INTEGER NOT NULL REFERENCES gym_memberprofile(id) ON DELETE CASCADE,
            exercise_id INTEGER NOT NULL REFERENCES gym_exercise(id) ON DELETE CASCADE,
            UNIQUE(memberprofile_id, exercise_id)
        )""",
        """CREATE TABLE IF NOT EXISTS gym_equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(100) NOT NULL UNIQUE,
            quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
            condition VARCHAR(120) NOT NULL DEFAULT 'Good'
        )""",
        """CREATE TABLE IF NOT EXISTS gym_membershipplan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(50) NOT NULL UNIQUE,
            duration_days INTEGER NOT NULL CHECK(duration_days >= 1),
            price DECIMAL NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS gym_payment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            amount DECIMAL NOT NULL,
            payment_method VARCHAR(10) NOT NULL,
            paid_date DATE NOT NULL,
            expiry_date DATE NOT NULL,
            is_active BOOL NOT NULL DEFAULT 0,
            member_id INTEGER NOT NULL REFERENCES gym_memberprofile(id) ON DELETE CASCADE,
            plan_id INTEGER NOT NULL REFERENCES gym_membershipplan(id),
            status VARCHAR(16) NOT NULL DEFAULT 'pending',
            transaction_ref VARCHAR(100) NULL,
            verified_by INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL,
            verified_at DATETIME NULL,
            remarks TEXT NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE IF NOT EXISTS gym_attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date DATE NOT NULL,
            check_in_time TIME NOT NULL,
            user_id INTEGER NOT NULL REFERENCES auth_user(id) ON DELETE CASCADE,
            check_out_time TIME NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'INSIDE_GYM',
            check_in_latitude DECIMAL NULL,
            check_in_longitude DECIMAL NULL,
            check_out_latitude DECIMAL NULL,
            check_out_longitude DECIMAL NULL,
            check_in_distance_m REAL NULL,
            check_out_distance_m REAL NULL,
            marked_by INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL,
            verification_method VARCHAR(20) NOT NULL DEFAULT 'gps'
        )""",
        """CREATE TABLE IF NOT EXISTS gym_settings (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            gym_name VARCHAR(120) NOT NULL DEFAULT 'Gym Flow',
            gym_latitude REAL NOT NULL DEFAULT 27.7172,
            gym_longitude REAL NOT NULL DEFAULT 85.3240,
            allowed_radius_meters INTEGER NOT NULL DEFAULT 150 CHECK(allowed_radius_meters > 0),
            esewa_id VARCHAR(60) NOT NULL DEFAULT '',
            khalti_id VARCHAR(60) NOT NULL DEFAULT '',
            updated_at DATETIME NOT NULL
        )""",
    )
    now_iso = timezone.now().isoformat()
    with transaction() as conn:
        for statement in statements:
            conn.execute(statement)

        # Safe column upgrades for pre-existing databases.
        _ensure_column(conn, "gym_payment", "status", "VARCHAR(16) NOT NULL DEFAULT 'approved'")
        _ensure_column(conn, "gym_payment", "transaction_ref", "VARCHAR(100) NULL")
        _ensure_column(
            conn,
            "gym_payment",
            "verified_by",
            "INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL",
        )
        _ensure_column(conn, "gym_payment", "verified_at", "DATETIME NULL")
        _ensure_column(conn, "gym_payment", "remarks", "TEXT NOT NULL DEFAULT ''")

        _ensure_column(conn, "gym_attendance", "check_in_distance_m", "REAL NULL")
        _ensure_column(conn, "gym_attendance", "check_out_distance_m", "REAL NULL")
        _ensure_column(
            conn,
            "gym_attendance",
            "marked_by",
            "INTEGER NULL REFERENCES auth_user(id) ON DELETE SET NULL",
        )
        _ensure_column(
            conn,
            "gym_attendance",
            "verification_method",
            "VARCHAR(20) NOT NULL DEFAULT 'gps'",
        )

        # Ensure unique exercise selections even on migrated tables.
        conn.execute(
            "DELETE FROM gym_memberprofile_selected_exercises "
            "WHERE id NOT IN ("
            "SELECT MIN(id) FROM gym_memberprofile_selected_exercises "
            "GROUP BY memberprofile_id, exercise_id)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS gym_member_exercise_unique_idx "
            "ON gym_memberprofile_selected_exercises(memberprofile_id, exercise_id)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS gym_payment_transaction_ref_unique_idx "
            "ON gym_payment(transaction_ref COLLATE NOCASE) "
            "WHERE transaction_ref IS NOT NULL AND transaction_ref <> ''"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS gym_payment_member_status_idx "
            "ON gym_payment(member_id, status, is_active, expiry_date)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS gym_attendance_user_date_checkout_idx "
            "ON gym_attendance(user_id, date, check_out_time)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS gym_memberprofile_assigned_trainer_idx "
            "ON gym_memberprofile(assigned_trainer_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS gym_memberprofile_pending_trainer_idx "
            "ON gym_memberprofile(pending_trainer_id)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO gym_settings("
            "id, gym_name, gym_latitude, gym_longitude, allowed_radius_meters, "
            "esewa_id, khalti_id, updated_at"
            ") VALUES (1, 'Gym Flow', 27.7172, 85.3240, 150, '', '', ?)",
            (now_iso,),
        )
    _INITIALIZED_PATHS.add(_db_path())


# ---------------------------------------------------------------------------
# Serialization and lightweight record classes
# ---------------------------------------------------------------------------


def _value(val):
    if val is None:
        return None
    if isinstance(val, (date, datetime, time)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return str(val)
    return val


def parse_date(val):
    if isinstance(val, str) and val:
        try:
            return date.fromisoformat(val)
        except ValueError:
            return val
    return val


def parse_time(val):
    if isinstance(val, str) and val:
        try:
            return time.fromisoformat(val)
        except ValueError:
            return val
    return val


def parse_datetime(val):
    if isinstance(val, str) and val:
        try:
            parsed = datetime.fromisoformat(val)
        except ValueError:
            return val
        if settings.USE_TZ and timezone.is_naive(parsed):
            return timezone.make_aware(parsed, timezone.get_default_timezone())
        return parsed
    if isinstance(val, datetime) and settings.USE_TZ and timezone.is_naive(val):
        return timezone.make_aware(val, timezone.get_default_timezone())
    return val


class UserRecord(SimpleNamespace):
    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_username(self):
        return self.username

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)


class AttendanceRecord(SimpleNamespace):
    def get_status_display(self):
        return {
            "INSIDE_GYM": "Currently inside gym",
            "CHECKED_OUT": "Checked out",
            "ABSENT": "Absent",
        }.get(self.status, self.status)

    def get_method_display(self):
        return {
            "gps": "GPS",
            "admin_override": "Admin Override",
        }.get(getattr(self, "verification_method", "gps"), "GPS")


class RequestRecord(SimpleNamespace):
    def get_status_display(self):
        return {
            "pending": "Pending",
            "approved": "Approved",
            "rejected": "Rejected",
            "cancelled": "Cancelled",
        }.get(self.status, self.status)


class PaymentRecord(SimpleNamespace):
    def get_status_display(self):
        return {
            "pending": "Pending Verification",
            "approved": "Approved",
            "rejected": "Rejected",
        }.get(getattr(self, "status", "pending"), getattr(self, "status", "pending"))


class ProfileRecord(SimpleNamespace):
    def __str__(self):
        return self.user.get_full_name() or self.user.username


class PlanRecord(SimpleNamespace):
    def __str__(self):
        return f"{self.name} — NPR {self.price}"


def _record(row, cls=SimpleNamespace):
    if row is None:
        return None
    values = dict(row) if isinstance(row, sqlite3.Row) else dict(vars(row))
    for key in _DATE_FIELDS:
        if key in values:
            values[key] = parse_date(values[key])
    for key in _TIME_FIELDS:
        if key in values:
            values[key] = parse_time(values[key])
    for key in _DATETIME_FIELDS:
        if key in values:
            values[key] = parse_datetime(values[key])
    for key in _DECIMAL_FIELDS:
        if key in values and values[key] is not None:
            values[key] = Decimal(str(values[key]))
    record = cls(**values)
    if hasattr(record, "id"):
        record.pk = record.id
    return record


def _one(sql, params=(), cls=SimpleNamespace):
    with connection() as conn:
        row = conn.execute(sql, tuple(_value(v) for v in params)).fetchone()
    return _record(row, cls) if row else None


def _all(sql, params=(), cls=SimpleNamespace):
    with connection() as conn:
        rows = conn.execute(sql, tuple(_value(v) for v in params)).fetchall()
    return [_record(row, cls) for row in rows]


def _execute(sql, params=()):
    with transaction() as conn:
        cursor = conn.execute(sql, tuple(_value(v) for v in params))
        return cursor.lastrowid, cursor.rowcount


def _build_user(uid, username, first_name="", last_name="", email="", password="",
                is_active=True, is_staff=False, is_superuser=False):
    return UserRecord(
        id=uid,
        pk=uid,
        username=username,
        first_name=first_name,
        last_name=last_name,
        email=email,
        password=password,
        is_active=bool(is_active),
        is_staff=bool(is_staff),
        is_superuser=bool(is_superuser),
    )


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def get_settings():
    """Return the singleton gym_settings record (creating default row if missing)."""
    row = _one("SELECT * FROM gym_settings WHERE id = 1")
    if row is None:
        init_db()
        row = _one("SELECT * FROM gym_settings WHERE id = 1")
    return row


def update_settings(values, now):
    """Persist updated gym location, geofence radius, and payment wallet IDs."""
    return _execute(
        "UPDATE gym_settings SET gym_name=?, gym_latitude=?, gym_longitude=?, "
        "allowed_radius_meters=?, esewa_id=?, khalti_id=?, updated_at=? WHERE id = 1",
        (
            values["gym_name"],
            float(values["gym_latitude"]),
            float(values["gym_longitude"]),
            int(values["allowed_radius_meters"]),
            values["esewa_id"],
            values["khalti_id"],
            _value(now),
        ),
    )


# ---------------------------------------------------------------------------
# Users, authentication, and roles
# ---------------------------------------------------------------------------


def get_user(user_id):
    row = _one("SELECT * FROM auth_user WHERE id = ? AND is_active = 1", (user_id,))
    if row is None:
        return None
    user = UserRecord(**vars(row))
    user.is_superuser = bool(user.is_superuser)
    user.is_staff = bool(user.is_staff)
    user.is_active = bool(user.is_active)
    admin = _one("SELECT id, user_id FROM gym_adminprofile WHERE user_id = ?", (user.id,))
    trainer = get_trainer_by_user_id(user.id, attach_user=False)
    member = get_member_by_user_id(user.id, attach_user=False)
    if admin is not None:
        user.admin_profile = admin
    if trainer is not None:
        trainer.user = user
        user.trainer_profile = trainer
    if member is not None:
        member.user = user
        user.member_profile = member
    return user


def get_admin_profile_by_user_id(user_id):
    return _one("SELECT id, user_id FROM gym_adminprofile WHERE user_id = ?", (user_id,))


def authenticate_user(identifier, raw_password):
    """Authenticate by username or email (case-insensitive) against hashed password."""
    ident = str(identifier or "").strip()
    if not ident or not raw_password:
        return None
    column = "email" if "@" in ident else "username"
    row = _one(
        f"SELECT id, password FROM auth_user WHERE {column} = ? COLLATE NOCASE "
        "AND is_active = 1 ORDER BY id LIMIT 1",
        (ident,),
    )
    if row is None or not check_password(raw_password, row.password):
        return None
    return get_user(row.id)


def user_role(user):
    """Resolve user role from attached profiles first, falling back to SQLite."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    if getattr(user, "is_superuser", False) or hasattr(user, "admin_profile"):
        return "admin"
    if hasattr(user, "trainer_profile"):
        return "trainer"
    if hasattr(user, "member_profile"):
        return "member"
    if has_admin_profile(user.id):
        return "admin"
    if has_trainer_profile(user.id):
        return "trainer"
    if has_member_profile(user.id):
        return "member"
    return None


def has_admin_profile(user_id):
    return _one("SELECT 1 AS found FROM gym_adminprofile WHERE user_id = ?", (user_id,)) is not None


def has_trainer_profile(user_id):
    return _one("SELECT 1 AS found FROM gym_trainerprofile WHERE user_id = ?", (user_id,)) is not None


def has_member_profile(user_id):
    return _one("SELECT 1 AS found FROM gym_memberprofile WHERE user_id = ?", (user_id,)) is not None


def user_exists(field, value, exclude_id=None):
    if field not in {"username", "email"}:
        raise ValueError("Unsupported unique user field.")
    sql = f"SELECT 1 FROM auth_user WHERE {field} = ? COLLATE NOCASE"
    params = [value]
    if exclude_id is not None:
        sql += " AND id <> ?"
        params.append(exclude_id)
    return _one(sql, params) is not None


def username_suggestions(username, limit=4):
    suggestions = []
    for suffix in ("123", "_gym", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
        suggestion = f"{username[:150 - len(suffix)]}{suffix}"
        if not user_exists("username", suggestion):
            suggestions.append(suggestion)
        if len(suggestions) == limit:
            break
    return suggestions


def matching_users_for_recovery(email, role=None):
    profile_tables = {
        "admin": "gym_adminprofile",
        "trainer": "gym_trainerprofile",
        "member": "gym_memberprofile",
    }
    table = profile_tables.get(role)
    if table is not None:
        return _all(
            "SELECT u.id, u.username, u.email, u.is_active FROM auth_user u "
            f"JOIN {table} p ON p.user_id = u.id "
            "WHERE u.email = ? COLLATE NOCASE ORDER BY u.id LIMIT 2",
            (email,),
        )
    return _all(
        "SELECT id, username, email, is_active FROM auth_user "
        "WHERE email = ? COLLATE NOCASE ORDER BY id LIMIT 2",
        (email,),
    )


def update_last_login(user_id, last_login):
    _execute("UPDATE auth_user SET last_login = ? WHERE id = ?", (last_login, user_id))


def update_user_password(user_id, encoded_password):
    return _execute("UPDATE auth_user SET password = ? WHERE id = ?", (encoded_password, user_id))


def create_user_profile(user_data, role, profile_data):
    """Create auth_user and role profile atomically in a single SQLite transaction."""
    now = timezone.now().isoformat()
    # Transaction: register auth_user + matching role profile together so neither is orphaned.
    with transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO auth_user(password, username, first_name, last_name, email, "
            "is_staff, is_active, is_superuser, date_joined) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (
                user_data["password"],
                user_data["username"],
                user_data["first_name"],
                user_data["last_name"],
                user_data["email"],
                1 if role == "admin" else 0,
                1 if role == "admin" else 0,
                now,
            ),
        )
        user_id = cursor.lastrowid
        if role == "member":
            conn.execute(
                "INSERT INTO gym_memberprofile(phone, dob, height, weight, diet_note, user_id) "
                "VALUES (?, ?, ?, ?, '', ?)",
                (
                    profile_data["phone"],
                    _value(profile_data["dob"]),
                    _value(profile_data["height"]),
                    _value(profile_data["weight"]),
                    user_id,
                ),
            )
        elif role == "trainer":
            conn.execute(
                "INSERT INTO gym_trainerprofile(phone, specialization, user_id) VALUES (?, ?, ?)",
                (profile_data["phone"], profile_data["specialization"], user_id),
            )
        elif role == "admin":
            conn.execute("INSERT INTO gym_adminprofile(user_id) VALUES (?)", (user_id,))
        else:
            raise ValueError("Unsupported role.")
        return user_id


def admin_delete_user(profile_id, role):
    """Delete a member or trainer account and clean up all dependent rows atomically."""
    table = {"member": "gym_memberprofile", "trainer": "gym_trainerprofile"}[role]
    # Transaction: unlink audit FKs and remove dependent profile records before deleting auth_user.
    with transaction() as conn:
        row = conn.execute(f"SELECT user_id FROM {table} WHERE id = ?", (profile_id,)).fetchone()
        if row is None:
            return False
        user_id = row["user_id"]
        if role == "member":
            conn.execute(
                "DELETE FROM gym_memberprofile_selected_exercises WHERE memberprofile_id = ?",
                (profile_id,),
            )
            conn.execute("DELETE FROM gym_trainerrequest WHERE member_id = ?", (profile_id,))
            conn.execute("DELETE FROM gym_payment WHERE member_id = ?", (profile_id,))
            conn.execute("DELETE FROM gym_memberprofile WHERE id = ?", (profile_id,))
        else:
            conn.execute(
                "UPDATE gym_memberprofile SET assigned_trainer_id = NULL "
                "WHERE assigned_trainer_id = ?",
                (profile_id,),
            )
            conn.execute(
                "UPDATE gym_memberprofile SET pending_trainer_id = NULL "
                "WHERE pending_trainer_id = ?",
                (profile_id,),
            )
            conn.execute("DELETE FROM gym_trainerrequest WHERE trainer_id = ?", (profile_id,))
            conn.execute("DELETE FROM gym_trainerprofile WHERE id = ?", (profile_id,))
        # Clear audit foreign keys before deleting auth_user.
        conn.execute("UPDATE gym_payment SET verified_by = NULL WHERE verified_by = ?", (user_id,))
        conn.execute("UPDATE gym_attendance SET marked_by = NULL WHERE marked_by = ?", (user_id,))
        conn.execute("DELETE FROM gym_attendance WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM gym_passwordresetchallenge WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM gym_adminprofile WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM auth_user WHERE id = ?", (user_id,))
    return True


# ---------------------------------------------------------------------------
# Profiles (Member & Trainer)
# ---------------------------------------------------------------------------


def _fetch_profile(kind, where_sql, params, attach_user=True):
    if kind == "member":
        sql = (
            "SELECT mp.*, u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
            "u.password, u.is_active, u.is_staff, u.is_superuser, "
            "atp.id AS assigned_id, atp.phone AS assigned_phone, "
            "atp.specialization AS assigned_specialization, "
            "au.id AS assigned_user_id, au.username AS assigned_username, "
            "au.first_name AS assigned_first_name, au.last_name AS assigned_last_name, "
            "au.email AS assigned_email, "
            "ptp.id AS pending_id, pu.id AS pending_user_id, pu.username AS pending_username, "
            "pu.first_name AS pending_first_name, pu.last_name AS pending_last_name, "
            "pu.email AS pending_email "
            "FROM gym_memberprofile mp "
            "JOIN auth_user u ON u.id = mp.user_id "
            "LEFT JOIN gym_trainerprofile atp ON atp.id = mp.assigned_trainer_id "
            "LEFT JOIN auth_user au ON au.id = atp.user_id "
            "LEFT JOIN gym_trainerprofile ptp ON ptp.id = mp.pending_trainer_id "
            "LEFT JOIN auth_user pu ON pu.id = ptp.user_id "
            f"WHERE {where_sql} LIMIT 1"
        )
    else:
        sql = (
            "SELECT tp.*, u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
            "u.password, u.is_active, u.is_staff, u.is_superuser "
            "FROM gym_trainerprofile tp "
            "JOIN auth_user u ON u.id = tp.user_id "
            f"WHERE {where_sql} LIMIT 1"
        )
    row = _one(sql, params)
    if row is None:
        return None
    user = _build_user(
        row.uid,
        row.username,
        row.first_name,
        row.last_name,
        row.email,
        row.password,
        row.is_active,
        row.is_staff,
        row.is_superuser,
    )
    if kind == "trainer":
        trainer = ProfileRecord(
            id=row.id,
            pk=row.id,
            user_id=row.user_id,
            phone=row.phone,
            specialization=row.specialization,
            user=user,
        )
        if attach_user:
            user.trainer_profile = trainer
        return trainer

    assigned_trainer = None
    if row.assigned_id is not None:
        assigned_user = _build_user(
            row.assigned_user_id,
            row.assigned_username,
            row.assigned_first_name,
            row.assigned_last_name,
            row.assigned_email,
        )
        assigned_trainer = ProfileRecord(
            id=row.assigned_id,
            pk=row.assigned_id,
            user_id=row.assigned_user_id,
            phone=row.assigned_phone,
            specialization=row.assigned_specialization,
            user=assigned_user,
        )
    pending_trainer = None
    if row.pending_id is not None:
        pending_user = _build_user(
            row.pending_user_id,
            row.pending_username,
            row.pending_first_name,
            row.pending_last_name,
            row.pending_email,
        )
        pending_trainer = ProfileRecord(
            id=row.pending_id,
            pk=row.pending_id,
            user_id=row.pending_user_id,
            user=pending_user,
        )
    member = ProfileRecord(
        id=row.id,
        pk=row.id,
        user_id=row.user_id,
        phone=row.phone,
        dob=parse_date(row.dob),
        height=Decimal(str(row.height)),
        weight=Decimal(str(row.weight)),
        diet_note=row.diet_note,
        assigned_trainer_id=row.assigned_trainer_id,
        pending_trainer_id=row.pending_trainer_id,
        assigned_trainer=assigned_trainer,
        pending_trainer=pending_trainer,
        selected_exercises=related_exercises(row.id),
        user=user,
    )
    if attach_user:
        user.member_profile = member
    return member


def get_trainer(trainer_id):
    return _fetch_profile("trainer", "tp.id = ?", (trainer_id,))


def get_trainer_by_user_id(user_id, attach_user=True):
    return _fetch_profile("trainer", "tp.user_id = ?", (user_id,), attach_user=attach_user)


def get_member(member_id):
    return _fetch_profile("member", "mp.id = ?", (member_id,))


def get_member_by_user_id(user_id, attach_user=True):
    return _fetch_profile("member", "mp.user_id = ?", (user_id,), attach_user=attach_user)


def list_trainers():
    rows = _all(
        "SELECT tp.*, u.id AS uid, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_trainerprofile tp JOIN auth_user u ON u.id = tp.user_id "
        "ORDER BY u.last_name, u.first_name, u.username"
    )
    return [
        ProfileRecord(
            id=row.id,
            pk=row.id,
            user_id=row.user_id,
            phone=row.phone,
            specialization=row.specialization,
            user=_build_user(row.uid, row.username, row.first_name, row.last_name, row.email),
        )
        for row in rows
    ]


def list_members(today=None):
    """List all members with assigned trainer and latest approved membership status."""
    rows = _all(
        "SELECT mp.*, u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "atp.id AS trainer_id, tu.id AS trainer_user_id, tu.username AS trainer_username, "
        "tu.first_name AS trainer_first_name, tu.last_name AS trainer_last_name, "
        "tu.email AS trainer_email "
        "FROM gym_memberprofile mp "
        "JOIN auth_user u ON u.id = mp.user_id "
        "LEFT JOIN gym_trainerprofile atp ON atp.id = mp.assigned_trainer_id "
        "LEFT JOIN auth_user tu ON tu.id = atp.user_id "
        "ORDER BY u.last_name, u.first_name, u.username"
    )
    active_by_member = {}
    if today is not None:
        active_rows = _all(
            "SELECT p.member_id, p.expiry_date, pl.name AS plan_name "
            "FROM gym_payment p JOIN gym_membershipplan pl ON pl.id = p.plan_id "
            "WHERE p.status = 'approved' AND p.is_active = 1 AND p.expiry_date >= ?",
            (today,),
        )
        for active in active_rows:
            active_by_member[active.member_id] = active

    members = []
    for row in rows:
        trainer = None
        if row.trainer_id is not None:
            trainer = ProfileRecord(
                id=row.trainer_id,
                pk=row.trainer_id,
                user_id=row.trainer_user_id,
                user=_build_user(
                    row.trainer_user_id,
                    row.trainer_username,
                    row.trainer_first_name,
                    row.trainer_last_name,
                    row.trainer_email,
                ),
            )
        active = active_by_member.get(row.id)
        members.append(
            ProfileRecord(
                id=row.id,
                pk=row.id,
                user_id=row.uid,
                phone=row.phone,
                dob=parse_date(row.dob),
                height=Decimal(str(row.height)),
                weight=Decimal(str(row.weight)),
                diet_note=row.diet_note,
                assigned_trainer_id=row.assigned_trainer_id,
                assigned_trainer=trainer,
                active_plan_name=active.plan_name if active else None,
                active_expiry_date=active.expiry_date if active else None,
                user=_build_user(row.uid, row.username, row.first_name, row.last_name, row.email),
            )
        )
    return members


def update_member_profile(member_id, phone, dob, height, weight, trainer_id=None):
    return _execute(
        "UPDATE gym_memberprofile SET phone=?, dob=?, height=?, weight=?, "
        "assigned_trainer_id=? WHERE id=?",
        (phone, _value(dob), _value(height), _value(weight), trainer_id, member_id),
    )


def update_member_admin(member_id, user_id, first_name, last_name, email,
                        phone, dob, height, weight, trainer_id):
    # Transaction: update auth_user and gym_memberprofile together.
    with transaction() as conn:
        conn.execute(
            "UPDATE auth_user SET first_name=?, last_name=?, email=? WHERE id=?",
            (first_name, last_name, email, user_id),
        )
        conn.execute(
            "UPDATE gym_memberprofile SET phone=?, dob=?, height=?, weight=?, "
            "assigned_trainer_id=? WHERE id=?",
            (phone, _value(dob), _value(height), _value(weight), trainer_id, member_id),
        )


def update_trainer_admin(trainer_id, user_id, first_name, last_name, email,
                         phone, specialization):
    # Transaction: update auth_user and gym_trainerprofile together.
    with transaction() as conn:
        conn.execute(
            "UPDATE auth_user SET first_name=?, last_name=?, email=? WHERE id=?",
            (first_name, last_name, email, user_id),
        )
        conn.execute(
            "UPDATE gym_trainerprofile SET phone=?, specialization=? WHERE id=?",
            (phone, specialization, trainer_id),
        )


def get_record_by_id(table, object_id):
    allowed = {
        "gym_memberprofile",
        "gym_trainerprofile",
        "gym_exercise",
        "gym_equipment",
        "gym_membershipplan",
        "gym_adminprofile",
    }
    if table not in allowed:
        raise ValueError("Unsupported table.")
    return _one(f"SELECT * FROM {table} WHERE id = ?", (object_id,))


# ---------------------------------------------------------------------------
# Catalog (Plans, Exercises, Equipment)
# ---------------------------------------------------------------------------


_CATALOG_META = {
    "plan": ("gym_membershipplan", "duration_days", ("name", "duration_days", "price"), PlanRecord),
    "exercise": ("gym_exercise", "name", ("name", "category", "description"), SimpleNamespace),
    "equipment": ("gym_equipment", "name", ("name", "quantity", "condition"), SimpleNamespace),
}


def related_exercises(member_id):
    return _all(
        "SELECT e.* FROM gym_exercise e "
        "JOIN gym_memberprofile_selected_exercises se ON se.exercise_id = e.id "
        "WHERE se.memberprofile_id = ? ORDER BY e.name",
        (member_id,),
    )


def list_exercises():
    return catalog_list("exercise")


def list_equipment():
    return catalog_list("equipment")


def list_plans():
    return catalog_list("plan")


def get_plan(plan_id):
    return catalog_get("plan", plan_id)


def catalog_list(kind):
    table, order, _, cls = _CATALOG_META[kind]
    return _all(f"SELECT * FROM {table} ORDER BY {order}", cls=cls)


def catalog_get(kind, object_id):
    table, _, _, cls = _CATALOG_META[kind]
    return _one(f"SELECT * FROM {table} WHERE id = ?", (object_id,), cls)


def catalog_name_exists(kind, name, exclude_id=None):
    table = _CATALOG_META[kind][0]
    sql = f"SELECT 1 FROM {table} WHERE name = ? COLLATE NOCASE"
    params = [name]
    if exclude_id is not None:
        sql += " AND id <> ?"
        params.append(exclude_id)
    return _one(sql, params) is not None


def catalog_save(kind, values, object_id=None):
    table, _, fields, _ = _CATALOG_META[kind]
    params = tuple(_value(values[field]) for field in fields)
    if object_id is None:
        placeholders = ",".join("?" for _ in fields)
        return _execute(
            f"INSERT INTO {table}({','.join(fields)}) VALUES({placeholders})",
            params,
        )[0]
    assignments = ",".join(f"{field}=?" for field in fields)
    return _execute(f"UPDATE {table} SET {assignments} WHERE id=?", (*params, object_id))[1]


def catalog_delete(kind, object_id):
    table = _CATALOG_META[kind][0]
    if kind == "exercise":
        # Transaction: remove selected-exercise links before deleting the exercise row.
        with transaction() as conn:
            conn.execute(
                "DELETE FROM gym_memberprofile_selected_exercises WHERE exercise_id = ?",
                (object_id,),
            )
            return conn.execute(f"DELETE FROM {table} WHERE id = ?", (object_id,)).rowcount
    return _execute(f"DELETE FROM {table} WHERE id = ?", (object_id,))[1]


# ---------------------------------------------------------------------------
# Payments & Invoices
# ---------------------------------------------------------------------------


def transaction_ref_exists(ref):
    if not ref:
        return False
    return _one(
        "SELECT 1 AS found FROM gym_payment WHERE transaction_ref = ? COLLATE NOCASE LIMIT 1",
        (ref.strip(),),
    ) is not None


def active_subscription(member_id, today):
    return _one(
        "SELECT p.*, pl.name AS plan_name, pl.duration_days, pl.price AS plan_price "
        "FROM gym_payment p JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "WHERE p.member_id = ? AND p.status = 'approved' AND p.is_active = 1 "
        "AND p.expiry_date >= ? ORDER BY p.expiry_date DESC, p.id DESC LIMIT 1",
        (member_id, today),
        PaymentRecord,
    )


def active_membership_exists(user_id, today):
    return _one(
        "SELECT 1 AS found FROM gym_memberprofile m "
        "JOIN gym_payment p ON p.member_id = m.id "
        "WHERE m.user_id = ? AND p.status = 'approved' AND p.is_active = 1 "
        "AND p.expiry_date >= ? LIMIT 1",
        (user_id, today),
    ) is not None


def _hydrate_payment_row(row):
    plan = PlanRecord(
        id=row.plan_id,
        pk=row.plan_id,
        name=row.plan_name,
        duration_days=row.duration_days,
        price=Decimal(str(row.plan_price)),
    )
    row.plan = plan
    if hasattr(row, "uid"):
        member_user = _build_user(
            row.uid,
            row.username,
            row.first_name,
            row.last_name,
            row.email,
        )
        row.member = ProfileRecord(
            id=row.mp_id,
            pk=row.mp_id,
            user_id=row.uid,
            phone=getattr(row, "member_phone", ""),
            user=member_user,
        )
    return row


def plans_payments_for_member(member_id, today):
    payments = _all(
        "SELECT p.*, pl.name AS plan_name, pl.duration_days, pl.price AS plan_price "
        "FROM gym_payment p JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "WHERE p.member_id = ? ORDER BY p.paid_date DESC, p.id DESC LIMIT 20",
        (member_id,),
        PaymentRecord,
    )
    for payment in payments:
        _hydrate_payment_row(payment)
    current = next(
        (
            p
            for p in payments
            if p.status == "approved" and p.is_active and p.expiry_date >= today
        ),
        None,
    )
    latest_expired = None
    if current is None:
        latest_expired = next(
            (
                p
                for p in payments
                if p.status == "approved" and p.expiry_date < today
            ),
            None,
        )
    return current, latest_expired, payments


def create_online_payment(member_id, plan, method, transaction_ref, today):
    """Create a pending eSewa/Khalti payment awaiting Admin verification."""
    tentative_expiry = today + timedelta(days=plan.duration_days)
    return _execute(
        "INSERT INTO gym_payment("
        "amount, payment_method, paid_date, expiry_date, is_active, member_id, plan_id, "
        "status, transaction_ref, verified_by, verified_at, remarks"
        ") VALUES (?, ?, ?, ?, 0, ?, ?, 'pending', ?, NULL, NULL, '')",
        (
            str(plan.price),
            method,
            _value(today),
            _value(tentative_expiry),
            member_id,
            plan.id,
            transaction_ref.strip(),
        ),
    )[0]


def collect_cash_payment(member_id, plan, admin_user_id, today, now, remarks=""):
    """Record an Admin-verified cash payment and activate membership immediately."""
    expiry_date = today + timedelta(days=plan.duration_days)
    # Transaction: deactivate any prior active plan and insert an immediately approved cash payment.
    with transaction() as conn:
        conn.execute(
            "UPDATE gym_payment SET is_active = 0 WHERE member_id = ? AND is_active = 1",
            (member_id,),
        )
        cursor = conn.execute(
            "INSERT INTO gym_payment("
            "amount, payment_method, paid_date, expiry_date, is_active, member_id, plan_id, "
            "status, transaction_ref, verified_by, verified_at, remarks"
            ") VALUES (?, 'Cash', ?, ?, 1, ?, ?, 'approved', NULL, ?, ?, ?)",
            (
                str(plan.price),
                _value(today),
                _value(expiry_date),
                member_id,
                plan.id,
                admin_user_id,
                _value(now),
                remarks.strip(),
            ),
        )
        return cursor.lastrowid


def review_payment(payment_id, decision, admin_user_id, today, now, remarks=""):
    """Approve or reject a pending eSewa/Khalti payment inside a single transaction."""
    if decision not in {"approved", "rejected"}:
        return False, "invalid_decision"
    # Transaction: verify pending state, deactivate old plan on approve, and record admin decision.
    with transaction() as conn:
        row = conn.execute(
            "SELECT p.id, p.member_id, p.status, pl.duration_days "
            "FROM gym_payment p JOIN gym_membershipplan pl ON pl.id = p.plan_id "
            "WHERE p.id = ?",
            (payment_id,),
        ).fetchone()
        if row is None:
            return False, "not_found"
        if row["status"] != "pending":
            return False, "already_processed"
        if decision == "approved":
            expiry_date = today + timedelta(days=row["duration_days"])
            conn.execute(
                "UPDATE gym_payment SET is_active = 0 WHERE member_id = ? AND is_active = 1",
                (row["member_id"],),
            )
            conn.execute(
                "UPDATE gym_payment SET status = 'approved', is_active = 1, "
                "paid_date = ?, expiry_date = ?, verified_by = ?, verified_at = ?, remarks = ? "
                "WHERE id = ? AND status = 'pending'",
                (
                    _value(today),
                    _value(expiry_date),
                    admin_user_id,
                    _value(now),
                    remarks.strip(),
                    payment_id,
                ),
            )
        else:
            conn.execute(
                "UPDATE gym_payment SET status = 'rejected', is_active = 0, "
                "verified_by = ?, verified_at = ?, remarks = ? "
                "WHERE id = ? AND status = 'pending'",
                (admin_user_id, _value(now), remarks.strip(), payment_id),
            )
        return True, decision


def list_pending_payments():
    rows = _all(
        "SELECT p.*, m.id AS mp_id, m.phone AS member_phone, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "pl.name AS plan_name, pl.duration_days, pl.price AS plan_price "
        "FROM gym_payment p "
        "JOIN gym_memberprofile m ON m.id = p.member_id "
        "JOIN auth_user u ON u.id = m.user_id "
        "JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "WHERE p.status = 'pending' ORDER BY p.paid_date ASC, p.id ASC",
        cls=PaymentRecord,
    )
    return [_hydrate_payment_row(row) for row in rows]


def list_all_payments(limit=100):
    rows = _all(
        "SELECT p.*, m.id AS mp_id, m.phone AS member_phone, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "pl.name AS plan_name, pl.duration_days, pl.price AS plan_price, "
        "vu.username AS verified_by_username, vu.first_name AS verified_by_first_name, "
        "vu.last_name AS verified_by_last_name "
        "FROM gym_payment p "
        "JOIN gym_memberprofile m ON m.id = p.member_id "
        "JOIN auth_user u ON u.id = m.user_id "
        "JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "LEFT JOIN auth_user vu ON vu.id = p.verified_by "
        "ORDER BY p.id DESC LIMIT ?",
        (int(limit),),
        cls=PaymentRecord,
    )
    for row in rows:
        _hydrate_payment_row(row)
        full = f"{row.verified_by_first_name or ''} {row.verified_by_last_name or ''}".strip()
        row.verified_by_name = full or row.verified_by_username or ""
    return rows


def pending_payment_count():
    row = _one("SELECT COUNT(*) AS count FROM gym_payment WHERE status = 'pending'")
    return int(row.count) if row else 0


def total_approved_revenue():
    row = _one("SELECT COALESCE(SUM(amount), 0) AS total FROM gym_payment WHERE status = 'approved'")
    return Decimal(str(row.total)).quantize(Decimal("0.01")) if row else Decimal("0.00")


def get_payment_invoice(payment_id, member_id=None):
    sql = (
        "SELECT p.*, m.id AS mp_id, m.phone AS member_phone, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "pl.name AS plan_name, pl.duration_days, pl.price AS plan_price, "
        "vu.username AS verified_by_username, vu.first_name AS verified_by_first_name, "
        "vu.last_name AS verified_by_last_name "
        "FROM gym_payment p "
        "JOIN gym_memberprofile m ON m.id = p.member_id "
        "JOIN auth_user u ON u.id = m.user_id "
        "JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "LEFT JOIN auth_user vu ON vu.id = p.verified_by "
        "WHERE p.id = ?"
    )
    params = [payment_id]
    if member_id is not None:
        sql += " AND p.member_id = ?"
        params.append(member_id)
    row = _one(sql, params, PaymentRecord)
    if row is None:
        return None
    _hydrate_payment_row(row)
    full = f"{row.verified_by_first_name or ''} {row.verified_by_last_name or ''}".strip()
    row.verified_by_name = full or row.verified_by_username or ""
    return row


def payment_invoice_for_user(payment_id, user, role):
    """Return invoice if caller is Admin or the owning Member."""
    if role == "admin":
        return get_payment_invoice(payment_id)
    if role == "member":
        member = get_member_by_user_id(user.id)
        if member is None:
            return None
        return get_payment_invoice(payment_id, member.id)
    return None


# ---------------------------------------------------------------------------
# Trainer requests, exercises, and diet notes
# ---------------------------------------------------------------------------


def save_member_trainer_request(member, trainer_id, exercise_ids, now):
    # Transaction: replace selected exercises and queue a new pending trainer request.
    with transaction() as conn:
        if exercise_ids:
            placeholders = ",".join("?" for _ in exercise_ids)
            count = conn.execute(
                f"SELECT COUNT(*) FROM gym_exercise WHERE id IN ({placeholders})",
                tuple(exercise_ids),
            ).fetchone()[0]
            if count != len(set(exercise_ids)):
                return False, "invalid_exercises"
        conn.execute(
            "DELETE FROM gym_memberprofile_selected_exercises WHERE memberprofile_id = ?",
            (member.id,),
        )
        conn.executemany(
            "INSERT INTO gym_memberprofile_selected_exercises(memberprofile_id, exercise_id) "
            "VALUES (?, ?)",
            [(member.id, ex_id) for ex_id in sorted(set(exercise_ids))],
        )
        if trainer_id is None:
            return True, "exercises"
        trainer = conn.execute(
            "SELECT id FROM gym_trainerprofile WHERE id = ?",
            (trainer_id,),
        ).fetchone()
        if trainer is None:
            return False, "invalid_trainer"
        conn.execute(
            "UPDATE gym_trainerrequest SET status = 'cancelled', updated_at = ? "
            "WHERE member_id = ? AND status = 'pending'",
            (_value(now), member.id),
        )
        if trainer_id == member.assigned_trainer_id:
            conn.execute(
                "UPDATE gym_memberprofile SET pending_trainer_id = NULL WHERE id = ?",
                (member.id,),
            )
            return True, "already_assigned"
        conn.execute(
            "INSERT INTO gym_trainerrequest(member_id, trainer_id, status, created_at, updated_at) "
            "VALUES (?, ?, 'pending', ?, ?)",
            (member.id, trainer_id, _value(now), _value(now)),
        )
        conn.execute(
            "UPDATE gym_memberprofile SET pending_trainer_id = ? WHERE id = ?",
            (trainer_id, member.id),
        )
    return True, "requested"


def cancel_trainer_request(member_id, now):
    # Transaction: mark pending trainer requests cancelled and clear member's pending pointer.
    with transaction() as conn:
        changed = conn.execute(
            "UPDATE gym_trainerrequest SET status = 'cancelled', updated_at = ? "
            "WHERE member_id = ? AND status = 'pending'",
            (_value(now), member_id),
        ).rowcount
        conn.execute(
            "UPDATE gym_memberprofile SET pending_trainer_id = NULL WHERE id = ?",
            (member_id,),
        )
        return changed


def latest_trainer_request(member_id):
    row = _one(
        "SELECT tr.*, tp.id AS trainer_pk, tp.user_id AS trainer_user_id, "
        "tp.phone, tp.specialization, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_trainerrequest tr "
        "JOIN gym_trainerprofile tp ON tp.id = tr.trainer_id "
        "JOIN auth_user u ON u.id = tp.user_id "
        "WHERE tr.member_id = ? ORDER BY tr.created_at DESC, tr.id DESC LIMIT 1",
        (member_id,),
        RequestRecord,
    )
    if row is None:
        return None
    trainer_user = _build_user(
        row.trainer_user_id,
        row.username,
        row.first_name,
        row.last_name,
        row.email,
    )
    row.trainer = ProfileRecord(
        id=row.trainer_pk,
        pk=row.trainer_pk,
        user_id=row.trainer_user_id,
        phone=row.phone,
        specialization=row.specialization,
        user=trainer_user,
    )
    return row


def process_trainer_requests(trainer_id, decision, member_ids, now):
    # Transaction: apply trainer approve/reject decision to both request history and member assignment.
    with transaction() as conn:
        sql = (
            "SELECT DISTINCT tr.member_id FROM gym_trainerrequest tr "
            "JOIN gym_memberprofile mp ON mp.id = tr.member_id "
            "WHERE tr.trainer_id = ? AND tr.status = 'pending' AND mp.pending_trainer_id = ?"
        )
        params = [trainer_id, trainer_id]
        if member_ids is not None:
            if not member_ids:
                return 0
            placeholders = ",".join("?" for _ in member_ids)
            sql += f" AND tr.member_id IN ({placeholders})"
            params.extend(member_ids)
        ids = [row[0] for row in conn.execute(sql, params).fetchall()]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE gym_trainerrequest SET status = ?, updated_at = ? "
            f"WHERE trainer_id = ? AND status = 'pending' AND member_id IN ({placeholders})",
            [decision, _value(now), trainer_id, *ids],
        )
        if decision == "approved":
            conn.execute(
                f"UPDATE gym_memberprofile SET assigned_trainer_id = ?, pending_trainer_id = NULL "
                f"WHERE pending_trainer_id = ? AND id IN ({placeholders})",
                [trainer_id, trainer_id, *ids],
            )
        else:
            conn.execute(
                f"UPDATE gym_memberprofile SET pending_trainer_id = NULL "
                f"WHERE pending_trainer_id = ? AND id IN ({placeholders})",
                [trainer_id, *ids],
            )
        return len(ids)


def update_diet_and_exercises(member_id, exercise_ids, diet_note):
    # Transaction: replace assigned exercises and save diet note atomically.
    with transaction() as conn:
        if exercise_ids:
            placeholders = ",".join("?" for _ in exercise_ids)
            count = conn.execute(
                f"SELECT COUNT(*) FROM gym_exercise WHERE id IN ({placeholders})",
                tuple(exercise_ids),
            ).fetchone()[0]
            if count != len(set(exercise_ids)):
                return False
        conn.execute(
            "DELETE FROM gym_memberprofile_selected_exercises WHERE memberprofile_id = ?",
            (member_id,),
        )
        conn.executemany(
            "INSERT INTO gym_memberprofile_selected_exercises(memberprofile_id, exercise_id) "
            "VALUES (?, ?)",
            [(member_id, ex_id) for ex_id in sorted(set(exercise_ids))],
        )
        conn.execute(
            "UPDATE gym_memberprofile SET diet_note = ? WHERE id = ?",
            (diet_note, member_id),
        )
    return True


def member_is_active_assigned_to(member_id, trainer_id, today):
    return _one(
        "SELECT 1 AS found FROM gym_memberprofile m "
        "JOIN gym_payment p ON p.member_id = m.id "
        "WHERE m.id = ? AND m.assigned_trainer_id = ? "
        "AND p.status = 'approved' AND p.is_active = 1 AND p.expiry_date >= ? LIMIT 1",
        (member_id, trainer_id, today),
    ) is not None


def trainer_pending_requests(trainer_id):
    rows = _all(
        "SELECT DISTINCT m.id AS member_id, m.phone, u.id AS uid, u.username, "
        "u.first_name, u.last_name, u.email "
        "FROM gym_memberprofile m JOIN auth_user u ON u.id = m.user_id "
        "JOIN gym_trainerrequest r ON r.member_id = m.id "
        "WHERE m.pending_trainer_id = ? AND r.trainer_id = ? AND r.status = 'pending' "
        "ORDER BY u.last_name, u.first_name, u.username",
        (trainer_id, trainer_id),
    )
    return [
        ProfileRecord(
            id=row.member_id,
            pk=row.member_id,
            phone=row.phone,
            user=_build_user(row.uid, row.username, row.first_name, row.last_name, row.email),
        )
        for row in rows
    ]


def assigned_members_for_trainer(trainer_id, today):
    rows = _all(
        "SELECT DISTINCT m.id AS member_id, m.phone, m.dob, m.height, m.weight, m.diet_note, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_memberprofile m JOIN auth_user u ON u.id = m.user_id "
        "JOIN gym_payment p ON p.member_id = m.id "
        "WHERE m.assigned_trainer_id = ? AND p.status = 'approved' "
        "AND p.is_active = 1 AND p.expiry_date >= ? "
        "ORDER BY u.last_name, u.first_name, u.username",
        (trainer_id, today),
    )
    result = []
    for row in rows:
        user = _build_user(row.uid, row.username, row.first_name, row.last_name, row.email)
        user.todays_attendance = attendance_for_user(row.uid, limit=1, today=today)
        result.append(
            ProfileRecord(
                id=row.member_id,
                pk=row.member_id,
                user_id=row.uid,
                user=user,
                phone=row.phone,
                dob=parse_date(row.dob),
                height=Decimal(str(row.height)),
                weight=Decimal(str(row.weight)),
                diet_note=row.diet_note,
                selected_exercises=related_exercises(row.member_id),
            )
        )
    return result


# ---------------------------------------------------------------------------
# Attendance (Geofence GPS & Admin Override)
# ---------------------------------------------------------------------------


def check_in_session(user_id, today, now_time, latitude=None, longitude=None,
                     distance_m=None, marked_by=None, verification_method="gps"):
    """Open an attendance session atomically if none is currently open today."""
    # Transaction: block duplicate open session on the same day before inserting check-in.
    with transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM gym_attendance "
            "WHERE user_id = ? AND date = ? AND status = 'INSIDE_GYM' LIMIT 1",
            (user_id, _value(today)),
        ).fetchone()
        if existing is not None:
            return "already_inside"
        conn.execute(
            "INSERT INTO gym_attendance("
            "user_id, date, check_in_time, status, check_in_latitude, check_in_longitude, "
            "check_in_distance_m, marked_by, verification_method"
            ") VALUES (?, ?, ?, 'INSIDE_GYM', ?, ?, ?, ?, ?)",
            (
                user_id,
                _value(today),
                _value(now_time.replace(tzinfo=None) if hasattr(now_time, "tzinfo") else now_time),
                _value(latitude),
                _value(longitude),
                float(distance_m) if distance_m is not None else None,
                marked_by,
                verification_method,
            ),
        )
        return "checked_in"


def check_out_session(user_id, today, now_time, latitude=None, longitude=None,
                      distance_m=None, marked_by=None, verification_method="gps"):
    """Close the user's open attendance session for today atomically."""
    # Transaction: close only the latest open INSIDE_GYM session for today.
    with transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM gym_attendance "
            "WHERE user_id = ? AND date = ? AND status = 'INSIDE_GYM' "
            "ORDER BY check_in_time DESC, id DESC LIMIT 1",
            (user_id, _value(today)),
        ).fetchone()
        if existing is None:
            return "not_inside"
        conn.execute(
            "UPDATE gym_attendance SET check_out_time = ?, status = 'CHECKED_OUT', "
            "check_out_latitude = ?, check_out_longitude = ?, check_out_distance_m = ?, "
            "marked_by = ?, verification_method = ? WHERE id = ?",
            (
                _value(now_time.replace(tzinfo=None) if hasattr(now_time, "tzinfo") else now_time),
                _value(latitude),
                _value(longitude),
                float(distance_m) if distance_m is not None else None,
                marked_by,
                verification_method,
                existing["id"],
            ),
        )
        return "checked_out"


def attendance_for_user(user_id, limit=None, today=None):
    sql = "SELECT * FROM gym_attendance WHERE user_id = ?"
    params = [user_id]
    if today is not None:
        sql += " AND date = ?"
        params.append(today)
    sql += " ORDER BY date DESC, check_in_time DESC, id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    return _all(sql, params, AttendanceRecord)


def open_attendance_for_user(user_id, today):
    return _one(
        "SELECT * FROM gym_attendance WHERE user_id = ? AND date = ? "
        "AND status = 'INSIDE_GYM' ORDER BY check_in_time DESC, id DESC LIMIT 1",
        (user_id, today),
        AttendanceRecord,
    )


def auto_checkout_stale_sessions(now):
    """Close open sessions after one hour or at local midnight in a single transaction."""
    local_now = timezone.localtime(now) if timezone.is_aware(now) else now
    now_naive = local_now.replace(tzinfo=None)
    closed = 0
    # Transaction: close all stale open sessions after 1 hour or local midnight in one batch.
    with transaction() as conn:
        rows = conn.execute(
            "SELECT id, date, check_in_time FROM gym_attendance "
            "WHERE status = 'INSIDE_GYM' AND check_out_time IS NULL AND date <= ?",
            (_value(now_naive.date()),),
        ).fetchall()
        for row in rows:
            session_date = parse_date(row["date"])
            check_in_t = parse_time(row["check_in_time"])
            check_in_at = datetime.combine(session_date, check_in_t)
            end_of_day = datetime.combine(session_date, time.max)
            cutoff = min(check_in_at + timedelta(hours=1), end_of_day)
            if now_naive >= cutoff:
                conn.execute(
                    "UPDATE gym_attendance SET check_out_time = ?, status = 'CHECKED_OUT' "
                    "WHERE id = ?",
                    (_value(cutoff.time()), row["id"]),
                )
                closed += 1
    return closed


def attendance_targets(today, query=""):
    """List all members, trainers, and admins with today's latest attendance record."""
    params = [today]
    filter_sql = ""
    if query:
        escaped_query = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped_query}%"
        filter_sql = (
            "AND (u.username LIKE ? ESCAPE '\\' OR u.first_name LIKE ? ESCAPE '\\' "
            "OR u.last_name LIKE ? ESCAPE '\\' OR u.email LIKE ? ESCAPE '\\' "
            "OR COALESCE(mp.phone, tp.phone, '') LIKE ? ESCAPE '\\' "
            "OR COALESCE(tp.specialization, '') LIKE ? ESCAPE '\\')"
        )
        params.extend([like] * 6)
    sql = (
        "SELECT u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "mp.id AS member_id, mp.phone AS member_phone, "
        "tp.id AS trainer_id, tp.phone AS trainer_phone, tp.specialization, "
        "ap.id AS admin_id, "
        "a.id AS attendance_id, a.check_in_time, a.check_out_time, a.status, "
        "a.check_in_distance_m, a.check_out_distance_m, a.verification_method "
        "FROM auth_user u "
        "LEFT JOIN gym_memberprofile mp ON mp.user_id = u.id "
        "LEFT JOIN gym_trainerprofile tp ON tp.user_id = u.id "
        "LEFT JOIN gym_adminprofile ap ON ap.user_id = u.id "
        "LEFT JOIN gym_attendance a ON a.user_id = u.id AND a.date = ? "
        "WHERE (mp.id IS NOT NULL OR tp.id IS NOT NULL OR ap.id IS NOT NULL) "
        f"{filter_sql} "
        "ORDER BY u.last_name, u.first_name, u.username, a.check_in_time DESC, a.id DESC"
    )
    raw = _all(sql, params)
    targets = []
    seen = set()
    for row in raw:
        if row.uid in seen:
            continue
        seen.add(row.uid)
        user = _build_user(row.uid, row.username, row.first_name, row.last_name, row.email)
        if row.member_id is not None:
            profile = ProfileRecord(id=row.member_id, pk=row.member_id, phone=row.member_phone, user=user)
            target_type, role_label = "member", "Member"
        elif row.trainer_id is not None:
            profile = ProfileRecord(
                id=row.trainer_id,
                pk=row.trainer_id,
                phone=row.trainer_phone,
                specialization=row.specialization,
                user=user,
            )
            target_type, role_label = "trainer", "Trainer"
        else:
            profile = ProfileRecord(id=row.admin_id, pk=row.admin_id, user=user)
            target_type, role_label = "admin", "Admin"
        attendance = None
        if row.attendance_id is not None:
            attendance = AttendanceRecord(
                id=row.attendance_id,
                pk=row.attendance_id,
                check_in_time=parse_time(row.check_in_time),
                check_out_time=parse_time(row.check_out_time),
                status=row.status,
                check_in_distance_m=row.check_in_distance_m,
                check_out_distance_m=row.check_out_distance_m,
                verification_method=row.verification_method,
            )
        targets.append(
            {
                "profile": profile,
                "target_type": target_type,
                "role_label": role_label,
                "attendance": attendance,
            }
        )
    return targets


# ---------------------------------------------------------------------------
# Password reset OTP challenge
# ---------------------------------------------------------------------------


def get_password_challenge(user_id):
    return _one("SELECT * FROM gym_passwordresetchallenge WHERE user_id = ?", (user_id,))


def save_password_challenge(user_id, fields):
    """Create or update a user's OTP reset challenge atomically."""
    allowed = {"otp_hash", "issued_at", "failed_attempts", "locked_until", "verified_at"}
    clean_fields = {key: value for key, value in fields.items() if key in allowed}
    # Transaction: upsert the user's single OTP reset challenge row safely.
    with transaction() as conn:
        row = conn.execute(
            "SELECT id FROM gym_passwordresetchallenge WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            values = {
                "otp_hash": "",
                "issued_at": None,
                "failed_attempts": 0,
                "locked_until": None,
                "verified_at": None,
            }
            values.update(clean_fields)
            return conn.execute(
                "INSERT INTO gym_passwordresetchallenge("
                "user_id, otp_hash, issued_at, failed_attempts, locked_until, verified_at"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    values["otp_hash"],
                    _value(values["issued_at"]),
                    values["failed_attempts"],
                    _value(values["locked_until"]),
                    _value(values["verified_at"]),
                ),
            ).lastrowid
        if clean_fields:
            assignments = ",".join(f"{key} = ?" for key in clean_fields)
            conn.execute(
                f"UPDATE gym_passwordresetchallenge SET {assignments} WHERE user_id = ?",
                (*(_value(v) for v in clean_fields.values()), user_id),
            )
        return row["id"]


def password_challenge_by_id(challenge_id):
    return _one(
        "SELECT c.*, u.email, u.username, u.is_active "
        "FROM gym_passwordresetchallenge c JOIN auth_user u ON u.id = c.user_id "
        "WHERE c.id = ?",
        (challenge_id,),
    )


def consume_verified_password_reset(challenge_id, user_id, encoded_password, now, lifetime):
    """Atomically verify reset window expiry, update password, and clear the challenge."""
    # Transaction: re-check verified timestamp, swap password hash, and clear OTP row so it cannot be reused.
    with transaction() as conn:
        fresh = conn.execute(
            "SELECT verified_at FROM gym_passwordresetchallenge WHERE id = ? AND user_id = ?",
            (challenge_id, user_id),
        ).fetchone()
        if fresh is None or not fresh["verified_at"]:
            return False
        verified_at = parse_datetime(fresh["verified_at"])
        age = now - verified_at
        if age < timedelta(0) or age >= lifetime:
            return False
        conn.execute(
            "UPDATE auth_user SET password = ? WHERE id = ?",
            (encoded_password, user_id),
        )
        conn.execute(
            "UPDATE gym_passwordresetchallenge SET otp_hash = '', issued_at = NULL, "
            "failed_attempts = 0, locked_until = NULL, verified_at = NULL WHERE id = ?",
            (challenge_id,),
        )
        return True


# ---------------------------------------------------------------------------
# Dashboard payload builders
# ---------------------------------------------------------------------------


def member_dashboard_payload(user_id, today):
    member = get_member_by_user_id(user_id)
    if member is None:
        return None
    current, latest_expired, payments = plans_payments_for_member(member.id, today)
    return {
        "member": member,
        "plans": list_plans(),
        "payments": payments,
        "current_payment": current,
        "latest_expired_payment": latest_expired,
        "latest_request": latest_trainer_request(member.id),
        "trainers": list_trainers(),
        "exercises": list_exercises(),
        "attendance_records": attendance_for_user(user_id, limit=10),
        "current_attendance": open_attendance_for_user(user_id, today),
        "gym_settings": get_settings(),
        "today": today,
    }


def trainer_dashboard_payload(user_id, today):
    trainer = get_trainer_by_user_id(user_id)
    if trainer is None:
        return None
    return {
        "trainer": trainer,
        "pending_requests": trainer_pending_requests(trainer.id),
        "assigned_members": assigned_members_for_trainer(trainer.id, today),
        "exercises": list_exercises(),
        "today": today,
        "current_trainer_session": open_attendance_for_user(user_id, today),
        "trainer_attendance_records": attendance_for_user(user_id, limit=10),
        "gym_settings": get_settings(),
    }


def _join_role_label(row):
    if getattr(row, "is_member", 0):
        return "Member"
    if getattr(row, "is_trainer", 0):
        return "Trainer"
    return "Admin"


def admin_dashboard_data(today, selected_date, selected_role):
    """Aggregate admin KPIs, live geofence attendance, pending approvals, and catalog."""
    todays = _all(
        "SELECT a.*, u.username, u.first_name, u.last_name, u.email, "
        "EXISTS(SELECT 1 FROM gym_memberprofile mp WHERE mp.user_id = u.id) AS is_member, "
        "EXISTS(SELECT 1 FROM gym_trainerprofile tp WHERE tp.user_id = u.id) AS is_trainer "
        "FROM gym_attendance a "
        "JOIN auth_user u ON u.id = a.user_id "
        "WHERE a.date = ? AND a.id = ("
        "SELECT a2.id FROM gym_attendance a2 WHERE a2.user_id = a.user_id AND a2.date = ? "
        "ORDER BY a2.check_in_time DESC, a2.id DESC LIMIT 1"
        ") ORDER BY a.check_in_time DESC, a.id DESC",
        (today, today),
        AttendanceRecord,
    )
    inside, checked_out = [], []
    for record in todays:
        record.user = _build_user(
            record.user_id, record.username, record.first_name, record.last_name, record.email
        )
        record.role_label = _join_role_label(record)
        if record.status == "INSIDE_GYM":
            inside.append(record)
        elif record.status == "CHECKED_OUT":
            checked_out.append(record)

    absent_member_rows = _all(
        "SELECT mp.id AS profile_id, u.id AS uid, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_memberprofile mp JOIN auth_user u ON u.id = mp.user_id "
        "WHERE NOT EXISTS(SELECT 1 FROM gym_attendance a WHERE a.user_id = u.id AND a.date = ?) "
        "ORDER BY u.last_name, u.first_name, u.username",
        (today,),
    )
    absent_trainer_rows = _all(
        "SELECT tp.id AS profile_id, tp.phone, tp.specialization, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_trainerprofile tp JOIN auth_user u ON u.id = tp.user_id "
        "WHERE NOT EXISTS(SELECT 1 FROM gym_attendance a WHERE a.user_id = u.id AND a.date = ?) "
        "ORDER BY u.last_name, u.first_name, u.username",
        (today,),
    )
    absent_members = [
        ProfileRecord(
            id=r.profile_id,
            pk=r.profile_id,
            user_id=r.uid,
            user=_build_user(r.uid, r.username, r.first_name, r.last_name, r.email),
        )
        for r in absent_member_rows
    ]
    absent_trainers = [
        ProfileRecord(
            id=r.profile_id,
            pk=r.profile_id,
            user_id=r.uid,
            phone=r.phone,
            specialization=r.specialization,
            user=_build_user(r.uid, r.username, r.first_name, r.last_name, r.email),
        )
        for r in absent_trainer_rows
    ]

    history_sql = (
        "SELECT a.*, u.username, u.first_name, u.last_name, u.email, "
        "EXISTS(SELECT 1 FROM gym_memberprofile mp WHERE mp.user_id = u.id) AS is_member, "
        "EXISTS(SELECT 1 FROM gym_trainerprofile tp WHERE tp.user_id = u.id) AS is_trainer, "
        "mu.username AS marked_by_username "
        "FROM gym_attendance a "
        "JOIN auth_user u ON u.id = a.user_id "
        "LEFT JOIN auth_user mu ON mu.id = a.marked_by "
        "WHERE a.date = ?"
    )
    params = [selected_date]
    if selected_role == "member":
        history_sql += " AND EXISTS(SELECT 1 FROM gym_memberprofile mp WHERE mp.user_id = u.id)"
    elif selected_role == "trainer":
        history_sql += " AND EXISTS(SELECT 1 FROM gym_trainerprofile tp WHERE tp.user_id = u.id)"
    history_sql += " ORDER BY a.check_in_time DESC, u.username"
    history = _all(history_sql, params, AttendanceRecord)
    for record in history:
        record.user = _build_user(
            record.user_id, record.username, record.first_name, record.last_name, record.email
        )
        record.role_label = _join_role_label(record)

    now_local = timezone.localtime().time().replace(tzinfo=None)
    trainer_rows = _all(
        "SELECT tp.id AS trainer_id, u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "a.date, a.check_in_time, a.check_out_time, a.status "
        "FROM gym_trainerprofile tp JOIN auth_user u ON u.id = tp.user_id "
        "LEFT JOIN gym_attendance a ON a.user_id = u.id "
        "ORDER BY u.last_name, u.first_name, u.username"
    )
    summaries = {}
    for row in trainer_rows:
        summary = summaries.setdefault(
            row.trainer_id,
            {
                "trainer": ProfileRecord(
                    id=row.trainer_id,
                    pk=row.trainer_id,
                    user=_build_user(row.uid, row.username, row.first_name, row.last_name, row.email),
                ),
                "dates": set(),
                "seconds": 0,
            },
        )
        if row.date is None:
            continue
        session_date = parse_date(row.date)
        summary["dates"].add(session_date)
        checkin = parse_time(row.check_in_time)
        checkout = parse_time(row.check_out_time)
        if checkout is None and row.status == "INSIDE_GYM":
            checkout = now_local
        if checkout is not None and checkin is not None:
            summary["seconds"] += max(
                0,
                int(
                    (
                        datetime.combine(session_date, checkout)
                        - datetime.combine(session_date, checkin)
                    ).total_seconds()
                ),
            )
    trainer_work_summaries = [
        {
            "trainer": s["trainer"],
            "present_days": len(s["dates"]),
            "worked_hours": round(s["seconds"] / 3600, 2),
        }
        for s in summaries.values()
    ]

    active_rows = _all(
        "SELECT DISTINCT mp.id AS member_id, mp.phone, mp.dob, mp.height, mp.weight, mp.diet_note, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email, "
        "atp.id AS trainer_id, tu.id AS trainer_user_id, tu.username AS trainer_username, "
        "tu.first_name AS trainer_first_name, tu.last_name AS trainer_last_name, "
        "tu.email AS trainer_email, "
        "p.id AS payment_id, p.paid_date, p.expiry_date, p.amount, p.payment_method, "
        "pl.id AS plan_id, pl.name AS plan_name, pl.duration_days, pl.price AS plan_price "
        "FROM gym_memberprofile mp "
        "JOIN auth_user u ON u.id = mp.user_id "
        "JOIN gym_payment p ON p.member_id = mp.id AND p.status = 'approved' "
        "AND p.is_active = 1 AND p.expiry_date >= ? "
        "JOIN gym_membershipplan pl ON pl.id = p.plan_id "
        "LEFT JOIN gym_trainerprofile atp ON atp.id = mp.assigned_trainer_id "
        "LEFT JOIN auth_user tu ON tu.id = atp.user_id "
        "ORDER BY u.last_name, u.first_name, u.username",
        (today,),
    )
    active_members = []
    for r in active_rows:
        trainer = None
        if r.trainer_id is not None:
            trainer = ProfileRecord(
                id=r.trainer_id,
                pk=r.trainer_id,
                user_id=r.trainer_user_id,
                user=_build_user(
                    r.trainer_user_id,
                    r.trainer_username,
                    r.trainer_first_name,
                    r.trainer_last_name,
                    r.trainer_email,
                ),
            )
        plan = PlanRecord(
            id=r.plan_id,
            pk=r.plan_id,
            name=r.plan_name,
            duration_days=r.duration_days,
            price=Decimal(str(r.plan_price)),
        )
        payment = PaymentRecord(
            id=r.payment_id,
            pk=r.payment_id,
            paid_date=parse_date(r.paid_date),
            expiry_date=parse_date(r.expiry_date),
            amount=Decimal(str(r.amount)),
            payment_method=r.payment_method,
            plan=plan,
        )
        active_members.append(
            ProfileRecord(
                id=r.member_id,
                pk=r.member_id,
                user_id=r.uid,
                phone=r.phone,
                dob=parse_date(r.dob),
                height=Decimal(str(r.height)),
                weight=Decimal(str(r.weight)),
                diet_note=r.diet_note,
                user=_build_user(r.uid, r.username, r.first_name, r.last_name, r.email),
                assigned_trainer=trainer,
                current_payment=payment,
            )
        )

    pending_trainer_rows = _all(
        "SELECT mp.id AS profile_id, tp.id AS trainer_id, tu.id AS trainer_user_id, "
        "tu.username AS trainer_username, tu.first_name AS trainer_first_name, "
        "tu.last_name AS trainer_last_name, "
        "u.id AS uid, u.username, u.first_name, u.last_name, u.email "
        "FROM gym_memberprofile mp "
        "JOIN auth_user u ON u.id = mp.user_id "
        "LEFT JOIN gym_trainerprofile tp ON tp.id = mp.pending_trainer_id "
        "LEFT JOIN auth_user tu ON tu.id = tp.user_id "
        "WHERE mp.pending_trainer_id IS NOT NULL "
        "ORDER BY u.last_name, u.first_name, u.username"
    )
    pending_approvals = [
        ProfileRecord(
            id=r.profile_id,
            pk=r.profile_id,
            user_id=r.uid,
            user=_build_user(r.uid, r.username, r.first_name, r.last_name, r.email),
            pending_trainer=ProfileRecord(
                id=r.trainer_id,
                pk=r.trainer_id,
                user_id=r.trainer_user_id,
                user=_build_user(
                    r.trainer_user_id,
                    r.trainer_username,
                    r.trainer_first_name,
                    r.trainer_last_name,
                ),
            )
            if r.trainer_id
            else None,
        )
        for r in pending_trainer_rows
    ]

    equipment = list_equipment()
    exercises = list_exercises()
    members = list_members(today=today)
    trainers = list_trainers()

    return {
        "today": today,
        "revenue": total_approved_revenue(),
        "pending_payment_count": pending_payment_count(),
        "active_members": active_members,
        "active_member_count": len(active_members),
        "inside_count": len(inside),
        "checked_out_count": len(checked_out),
        "absent_count": len(absent_members) + len(absent_trainers),
        "pending_approvals": pending_approvals,
        "pending_approval_count": len(pending_approvals),
        "trainers": trainers,
        "members": members,
        "equipment": equipment,
        "exercises": exercises,
        "equipment_count": len(equipment),
        "inside_attendance": inside,
        "checked_out_today": checked_out,
        "absent_members": absent_members,
        "absent_trainers": absent_trainers,
        "attendance_records": history,
        "selected_attendance_date": selected_date.isoformat(),
        "selected_attendance_role": selected_role,
        "trainer_work_summaries": trainer_work_summaries,
        "member_count": len(members),
        "trainer_count": len(trainers),
        "gym_settings": get_settings(),
    }
