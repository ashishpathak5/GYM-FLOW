"""Populate Gym Flow with repeatable sample data using raw sqlite3."""

from datetime import date
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.utils import timezone

from gym import db


class Command(BaseCommand):
    help = "Initialize SQLite schema and create repeatable demo settings, catalog, and accounts."

    def handle(self, *args, **options):
        db.init_db()
        plans = [
            ("1 Month", 30, Decimal("2500.00")),
            ("3 Months", 90, Decimal("6500.00")),
            ("6 Months", 180, Decimal("12000.00")),
        ]
        exercises = [
            ("Treadmill", "Cardio", "Steady-state or interval running."),
            ("Squat", "Strength", "Lower-body compound movement."),
            ("Bench Press", "Strength", "Chest and upper-body strength exercise."),
            ("Plank", "Core", "Isometric core stability exercise."),
            ("Cycling", "Cardio", "Low-impact cardiovascular training."),
        ]
        equipment = [
            ("Treadmill", 4, "Good"),
            ("Dumbbell set", 12, "Good"),
            ("Bench", 5, "Good"),
            ("Exercise bike", 3, "Good"),
        ]
        trainers = [
            ("trainer1", "Asha", "Sharma", "9800000001", "Strength training"),
            ("trainer2", "Rohan", "Thapa", "9800000002", "Fitness and cardio"),
        ]
        members = [
            ("member1", "Mina", "Gurung", "9811111111", date(2004, 5, 15)),
            ("member2", "Suman", "Karki", "9822222222", date(2003, 9, 20)),
        ]

        with db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO gym_settings("
                "id, gym_name, gym_latitude, gym_longitude, allowed_radius_meters, "
                "esewa_id, khalti_id, updated_at"
                ") VALUES (1, 'Gym Flow', 27.7172, 85.3240, 150, '9841000001', '9841000002', ?)",
                (timezone.now().isoformat(),),
            )
            conn.execute(
                "UPDATE gym_settings SET esewa_id = '9841000001' WHERE id = 1 AND esewa_id = ''"
            )
            conn.execute(
                "UPDATE gym_settings SET khalti_id = '9841000002' WHERE id = 1 AND khalti_id = ''"
            )
            for name, duration, price in plans:
                conn.execute(
                    "INSERT INTO gym_membershipplan(name, duration_days, price) VALUES (?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "duration_days = excluded.duration_days, price = excluded.price",
                    (name, duration, str(price)),
                )
            for name, category, description in exercises:
                conn.execute(
                    "INSERT INTO gym_exercise(name, category, description) VALUES (?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "category = excluded.category, description = excluded.description",
                    (name, category, description),
                )
            for name, quantity, condition in equipment:
                conn.execute(
                    "INSERT INTO gym_equipment(name, quantity, condition) VALUES (?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "quantity = excluded.quantity, condition = excluded.condition",
                    (name, quantity, condition),
                )

            admin_id = self._get_or_create_user(
                conn, "admin", "admin@gymflow.local", "Admin", "User",
                "GymFlowAdmin123!",
            )
            conn.execute(
                "UPDATE auth_user SET is_staff = 1, is_superuser = 1 WHERE id = ?",
                (admin_id,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO gym_adminprofile(user_id) VALUES (?)",
                (admin_id,),
            )

            for username, first, last, phone, specialization in trainers:
                user_id = self._get_or_create_user(
                    conn, username, f"{username}@gymflow.local", first, last,
                    "TrainerDemo123!",
                )
                conn.execute(
                    "INSERT INTO gym_trainerprofile(user_id, phone, specialization) VALUES (?, ?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET "
                    "phone = excluded.phone, specialization = excluded.specialization",
                    (user_id, phone, specialization),
                )
            for username, first, last, phone, birth_date in members:
                user_id = self._get_or_create_user(
                    conn, username, f"{username}@gymflow.local", first, last,
                    "MemberDemo123!",
                )
                conn.execute(
                    "INSERT INTO gym_memberprofile(user_id, phone, dob, height, weight, diet_note) "
                    "VALUES (?, ?, ?, ?, ?, '') ON CONFLICT(user_id) DO UPDATE SET "
                    "phone = excluded.phone, dob = excluded.dob, "
                    "height = excluded.height, weight = excluded.weight",
                    (user_id, phone, birth_date.isoformat(), "165.00", "60.00"),
                )

        self.stdout.write(self.style.SUCCESS("Gym Flow demo data is ready."))
        self.stdout.write("Admin login: admin / GymFlowAdmin123!")
        self.stdout.write("Trainer logins: trainer1 or trainer2 / TrainerDemo123!")
        self.stdout.write("Member logins: member1 or member2 / MemberDemo123!")
        self.stdout.write("Demo passwords must be changed before production deployment.")

    @staticmethod
    def _get_or_create_user(conn, username, email, first_name, last_name, password):
        row = conn.execute(
            "SELECT id FROM auth_user WHERE username = ?",
            (username,),
        ).fetchone()
        if row is None:
            return conn.execute(
                "INSERT INTO auth_user(password, username, email, first_name, last_name, "
                "date_joined, is_staff, is_active, is_superuser) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, 1, 0)",
                (
                    make_password(password),
                    username,
                    email,
                    first_name,
                    last_name,
                    timezone.now().isoformat(),
                ),
            ).lastrowid
        user_id = row["id"]
        conn.execute(
            "UPDATE auth_user SET email = ?, first_name = ?, last_name = ? WHERE id = ?",
            (email, first_name, last_name, user_id),
        )
        return user_id
