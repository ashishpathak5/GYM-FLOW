# Gym Flow

Gym Flow is a core-Python and SQLite (`sqlite3`) gym membership management system running on Django's HTTP, routing, session, CSRF, password-hashing, and SMTP email utilities — with **zero** Django templates, **zero** Django Forms, **zero** Django Admin, and **zero** Django ORM in application logic.

## Architecture

- `gym/db.py` — Built-in `sqlite3` connection manager (`row_factory = sqlite3.Row`, `PRAGMA foreign_keys = ON`, parameterized `?` queries, explicit `with conn:` transactions), `init_db()` schema creation and safe column upgrades for existing `db.sqlite3`.
- `gym/validators.py` — Single source of truth for server-side validation (strict Nepali mobile numbers `97`/`98` with optional `+977`/`977` normalization, email, password strength, DOB 14–100, positive biometrics, coordinates, catalog fields, settings, transaction reference IDs, member online payment methods, and BMI calculator).
- `gym/geo.py` — Pure-Python Haversine distance calculator (`math` module, no external API).
- `gym/ui/` — Pure-Python, `html.escape()`-sanitized HTML page builders split by role; `common.py` contains shared layouts and helpers, with manual CSRF injection (`get_token(request)`).
- `gym/middleware.py` — `RawAuthenticationMiddleware` (raw SQL session lookup) and `RoleSessionTimeoutMiddleware` (60-minute Trainer timeout, 30-minute Member/Admin timeout).
- `gym/views.py` — Role-isolated workflows using standard HTML `<form method="POST">` + PRG redirects.
- `gym/urls.py` — URL routing for public auth, Member, Trainer, and Admin portals (including Payments, Gym Settings, Override Desk, and custom Catalog CRUD).
- `static/css/style.css` — Self-contained responsive stylesheet with `@media print` invoice rules (no external CDN required).
- `gym/tests.py` — Automated test suite using an isolated temporary SQLite database.

## Key Features

1. **Role-Specific Authentication & Email OTP Reset**: Separate `/login/member/`, `/login/trainer/`, `/login/admin/` portals (username or email), public member registration, strict RBAC, POST-only logout, 6-digit hashed Email OTP reset (10-min expiry, 60-sec cooldown, 5-attempt 10-min lockout), and 60-min Trainer inactivity logout.
2. **Strict Nepali Phone Validation**: Enforced everywhere a phone number is entered or updated; normalized to 10 digits starting with `97` or `98`.
3. **Geofence GPS Attendance**: Active paid Members and Trainers check in/out directly from their dashboards using a minimal inline `navigator.geolocation.getCurrentPosition` snippet populating hidden `latitude`/`longitude` inputs before standard POST. Distance is computed server-side via Haversine distance against Admin-configured coordinates and radius (`150m` default). Admins can view live logs and perform manual override check-in/out at `/attendance/manage/`.
4. **Workable Payment System (No External API)**:
   - **Members**: Online `eSewa` and `Khalti` **only** (no Cash option in UI or server-side). Displays Gym wallet IDs from `gym_settings`, requires unique `transaction_ref`, creates a `pending` payment (`is_active=0`).
   - **Admins**: Direct Cash collection (`/dashboard/admin/payments/`) immediately activates the plan (`status='approved'`, `is_active=1`) and deactivates prior active plans atomically. Pending eSewa/Khalti queue supports Approve/Reject with remarks. Total revenue counts approved payments only.
5. **Trainer Requests, Exercises, Diet Notes & BMI**: Active members request/cancel trainers and select exercises. Trainers approve/reject individually or in bulk (`Approve All`, `Reject All`, `Approve Selected`), assign exercises/diet notes, and see member BMI/health category.
6. **Custom Admin CRUD & Expiry Alerts**: Full CRUD for Members, Trainers, Plans, Exercises, Equipment, and Gym Settings. Member dashboard shows expiry warnings within 7 days or when expired.

## Run Locally

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py seed_gymflow
python manage.py runserver
```

Demo accounts created by `seed_gymflow`:

| Role | Username | Password |
|---|---|---|
| Administrator | `admin` | `GymFlowAdmin123!` |
| Trainer | `trainer1` / `trainer2` | `TrainerDemo123!` |
| Member | `member1` / `member2` | `MemberDemo123!` |

Copy `.env.example` to `.env` and fill in your Gmail App Password settings to enable Email OTP delivery. Change demo passwords and set `DJANGO_DEBUG=False` and `DJANGO_SECRET_KEY` before production deployment.

## Tests

```powershell
python manage.py check
python manage.py test
```
