"""Single source of truth for server-side validation and health calculations."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re
from types import SimpleNamespace

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

# === CORE VALIDATION CONSTANTS & ID PARSING ===
# Nepali phone validation rule (must start with 97 or 98, 10 digits).
NEPALI_PHONE_ERROR = (
    "Enter a valid Nepali mobile number (10 digits starting with 97 or 98)."
)
_NEPALI_PHONE_RE = re.compile(r"^(?:97|98)[0-9]{8}$")
_TXN_REF_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")

# Member registration age limits (minimum 15, maximum 100 years).
MEMBER_MIN_AGE = 15
MEMBER_MAX_AGE = 100

# BMI category thresholds and labels (Underweight, Normal, Overweight, Obese).
BMI_UNDERWEIGHT_MAX = 18.5
BMI_NORMAL_MAX = 25.0
BMI_OVERWEIGHT_MAX = 30.0
BMI_UNDERWEIGHT_LABEL = "Underweight"
BMI_NORMAL_LABEL = "Normal"
BMI_OVERWEIGHT_LABEL = "Overweight"
BMI_OBESE_LABEL = "Obese"


# Safely parses positive integer IDs submitted from forms/query params.
def parse_positive_int_id(raw_value):
    """Return an int > 0 if raw_value is strictly ASCII digits, else None."""
    text = str(raw_value or "").strip()
    if not text or not text.isascii() or not text.isdecimal():
        return None
    value = int(text)
    return value if value > 0 else None


# === AUTHENTICATION & ACCOUNT FIELD VALIDATORS ===
# Normalizes optional +977/977 prefix, spaces, and hyphens down to 10 digits.
def validate_nepali_phone(raw_value):
    """Validate and normalize a Nepali mobile number to 10 digits (97/98XXXXXXXX)."""
    text = str(raw_value or "").strip()
    if not text:
        return None, NEPALI_PHONE_ERROR
    # Remove spaces and hyphens before checking the number.
    cleaned = text.replace(" ", "").replace("-", "")
    if cleaned.startswith("+977"):
        # Strip the international prefix when it is written with a plus sign.
        cleaned = cleaned[4:]
    elif cleaned.startswith("977") and len(cleaned) == 13:
        # Strip the same prefix when it is written without a plus sign.
        cleaned = cleaned[3:]
    # Accept only ten digits beginning with the configured Nepali prefixes.
    if not _NEPALI_PHONE_RE.fullmatch(cleaned):
        return None, NEPALI_PHONE_ERROR
    return cleaned, None


def validate_email_address(raw_value):
    """Validate an email address string without surrounding whitespace."""
    if not isinstance(raw_value, str):
        return False
    email = raw_value.strip()
    if not email or raw_value != email or len(email) > 254:
        return False
    try:
        validate_email(email)
    except ValidationError:
        return False
    return True


def validate_admin_recovery_email(raw_value):
    """Normalize and validate the email used for Admin password recovery."""
    email = str(raw_value or "").strip().lower()
    if not email:
        return None, "Admin recovery email is required."
    if not validate_email_address(email):
        return None, "Enter a valid email address."
    return email, None


_PASSWORD_FIELD_LABELS = {
    "username": "username",
    "first_name": "first name",
    "last_name": "last name",
    "email": "email address",
}


def _adapt_user_for_password_validation(user):
    """Give raw-SQL UserRecord objects the _meta interface Django's similarity validator expects."""
    if user is None or hasattr(user, "_meta"):
        return user
    meta = SimpleNamespace(
        get_field=lambda name: SimpleNamespace(
            verbose_name=_PASSWORD_FIELD_LABELS.get(name, name)
        )
    )
    return SimpleNamespace(
        username=getattr(user, "username", ""),
        first_name=getattr(user, "first_name", ""),
        last_name=getattr(user, "last_name", ""),
        email=getattr(user, "email", ""),
        _meta=meta,
    )


# Delegates password strength checks (min length lives in gymflow/settings.py -> AUTH_PASSWORD_VALIDATORS).
def validate_password_strength(password, user=None):
    """Return a combined validation error message string, or None when valid."""
    if not password:
        return "This field is required."
    try:
        validate_password(password, user=_adapt_user_for_password_validation(user))  # Change password minimum length in settings.py -> MinimumLengthValidator (or add a len() check here).
    except ValidationError as error:
        return " ".join(error.messages)
    return None


# Validates ISO DOB strings for registration, member profile edit, and admin member forms.
def validate_member_dob(raw_value, today):
    """Validate an ISO date of birth for a member aged 15 through 100."""
    text = str(raw_value or "").strip()
    if not text:
        return None, "This field is required."
    # Parse the submitted ISO date before checking its age.
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None, "Enter a valid date of birth for a member aged 15 through 100."
    # Reject birthdays that have not happened yet.
    if parsed > today:
        return None, "Date of birth cannot be in the future."
    # Subtract one when this year's birthday has not happened yet.
    age = today.year - parsed.year - ((today.month, today.day) < (parsed.month, parsed.day))
    if not MEMBER_MIN_AGE <= age <= MEMBER_MAX_AGE:
        return None, "Members must be between 15 and 100 years old."
    return parsed, None


def validate_decimal_range(raw_value, minimum, maximum, max_decimal_places=2, label="value"):
    """Parse and range-check a finite Decimal."""
    text = str(raw_value or "").strip()
    if not text:
        return None, "This field is required."
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None, f"Enter a valid numeric {label}."
    if not number.is_finite():
        return None, f"Enter a valid numeric {label}."
    if number.as_tuple().exponent < -max_decimal_places:
        return None, f"Enter a {label} with at most {max_decimal_places} decimal places."
    if not Decimal(str(minimum)) <= number <= Decimal(str(maximum)):
        return None, f"Enter a value between {minimum} and {maximum}."
    return number, None


# === BIOMETRICS, COORDINATES & NUMERIC HELPERS ===
# Validates member height (cm) and weight (kg) across registration and profile forms.
def validate_biometrics(raw_height, raw_weight):
    """Validate member height (cm) and weight (kg) as positive decimals in safe ranges."""
    values = {}
    errors = {}
    height, err = validate_decimal_range(raw_height, Decimal("50"), Decimal("249.99"), 2, "height")  # Change height min/max (cm) here.
    if err:
        errors["height"] = err
    else:
        values["height"] = height
    weight, err = validate_decimal_range(raw_weight, Decimal("30"), Decimal("400"), 2, "weight")  # Change weight min/max (kg) here.
    if err:
        errors["weight"] = err
    else:
        values["weight"] = weight
    return values, errors


# Validates GPS latitude/longitude for geofence attendance and Admin Gym Settings.
def validate_coordinates(raw_latitude, raw_longitude):
    """Validate latitude (-90..90) and longitude (-180..180)."""
    lat_text = str(raw_latitude or "").strip()
    lng_text = str(raw_longitude or "").strip()
    if not lat_text or not lng_text:
        return None, None, "Valid GPS coordinates are required. Please allow location access and try again."
    try:
        latitude = Decimal(lat_text)
        longitude = Decimal(lng_text)
    except InvalidOperation:
        return None, None, "Valid latitude and longitude coordinates are required."
    if (
        not latitude.is_finite()
        or not longitude.is_finite()
        or not Decimal("-90") <= latitude <= Decimal("90")  # Change latitude bounds here (WGS84 standard is -90 to 90).
        or not Decimal("-180") <= longitude <= Decimal("180")  # Change longitude bounds here (WGS84 standard is -180 to 180).
    ):
        return None, None, "Coordinates must be valid latitude (-90 to 90) and longitude (-180 to 180)."
    return (
        latitude.quantize(Decimal("0.000001")),
        longitude.quantize(Decimal("0.000001")),
        None,
    )


def validate_whole_number(raw_value, minimum=0, maximum=32767, label="whole number"):
    """Validate an integer string strictly within [minimum, maximum]."""
    text = str(raw_value or "").strip()
    if not text:
        return None, "This field is required."
    try:
        number = int(text)
    except ValueError:
        return None, f"Enter a valid {label}."
    if number < minimum or number > maximum:
        if minimum == 1:
            return None, f"Enter a positive whole number between {minimum} and {maximum}."
        return None, f"Enter a non-negative whole number between {minimum} and {maximum}."
    return number, None


# === FORM-LEVEL VALIDATORS (USERS, PROFILES, CATALOG, SETTINGS) ===
# Validates username, name, email, uniqueness, and optional password fields.
def validate_user_fields(post, user_exists_fn, exclude_user_id=None, require_password=True, keep_username=None):
    """Validate auth_user fields for registration, admin creation, or profile edits."""
    raw_username = post.get("username", "").strip()
    values = {
        "username": raw_username if raw_username or keep_username is None else keep_username,
        "first_name": post.get("first_name", "").strip(),
        "last_name": post.get("last_name", "").strip(),
        "email": post.get("email", "").strip(),
        "password": post.get("password", ""),
    }
    errors = {}
    for key in ("username", "first_name", "last_name", "email"):
        if not values[key]:
            errors[key] = "This field is required."
    for key in ("username", "first_name", "last_name"):
        if len(values[key]) > 150:
            errors[key] = "Ensure this value has at most 150 characters."
    if values["email"] and not validate_email_address(values["email"]):
        errors["email"] = "Enter a valid email address."
    if values["username"] and user_exists_fn("username", values["username"], exclude_user_id):
        errors["username"] = "That username is already taken."
    if values["email"] and not errors.get("email") and user_exists_fn("email", values["email"], exclude_user_id):
        errors["email"] = "An account with that email already exists."
    if require_password:
        pw_error = validate_password_strength(values["password"])
        if pw_error:
            errors["password"] = pw_error
    return values, errors


def validate_member_profile_fields(post, today):
    """Validate phone (Nepali), DOB, height, and weight for a member."""
    values = {
        "phone": post.get("phone", "").strip(),
        "dob": post.get("dob", "").strip(),
        "height": post.get("height", "").strip(),
        "weight": post.get("weight", "").strip(),
    }
    errors = {}
    normalized_phone, phone_err = validate_nepali_phone(values["phone"])
    if phone_err:
        errors["phone"] = phone_err
    else:
        values["phone"] = normalized_phone

    parsed_dob, dob_err = validate_member_dob(values["dob"], today)
    if dob_err:
        errors["dob"] = dob_err
    else:
        values["dob"] = parsed_dob

    bio_values, bio_errors = validate_biometrics(values["height"], values["weight"])
    values.update(bio_values)
    errors.update(bio_errors)
    return values, errors


def validate_trainer_profile_fields(post):
    """Validate phone (Nepali) and specialization for a trainer."""
    values = {
        "phone": post.get("phone", "").strip(),
        "specialization": post.get("specialization", "").strip(),
    }
    errors = {}
    normalized_phone, phone_err = validate_nepali_phone(values["phone"])
    if phone_err:
        errors["phone"] = phone_err
    else:
        values["phone"] = normalized_phone

    if not values["specialization"]:
        errors["specialization"] = "This field is required."
    elif len(values["specialization"]) > 120:
        errors["specialization"] = "Ensure this value has at most 120 characters."
    return values, errors


# Validates plan, exercise, or equipment forms on /dashboard/admin/catalog/<kind>/.
def validate_catalog_fields(kind, post, name_exists_fn, exclude_id=None):
    """Validate plan, exercise, or equipment fields for custom admin CRUD."""
    values = {
        key: post.get(key, "").strip()
        for key in (
            "name", "category", "description", "condition",
            "duration_days", "price", "quantity",
        )
    }
    errors = {}
    if kind == "plan":
        if not values["name"]:
            errors["name"] = "This field is required."
        elif len(values["name"]) > 50:
            errors["name"] = "Ensure this value has at most 50 characters."
        duration, err = validate_whole_number(values["duration_days"], 1, 3650, "whole number of days")
        if err:
            errors["duration_days"] = err
        else:
            values["duration_days"] = duration
        price, err = validate_decimal_range(values["price"], Decimal("0"), Decimal("9999999.99"), 2, "price")
        if err:
            errors["price"] = "Enter a non-negative price with at most two decimal places."
        else:
            values["price"] = price.quantize(Decimal("0.01"))
        fields = ("name", "duration_days", "price")
    elif kind == "exercise":
        if not values["name"]:
            errors["name"] = "This field is required."
        elif len(values["name"]) > 100:
            errors["name"] = "Ensure this value has at most 100 characters."
        if len(values["category"]) > 80:
            errors["category"] = "Ensure this value has at most 80 characters."
        if len(values["description"]) > 1000:
            errors["description"] = "Ensure this value has at most 1000 characters."
        fields = ("name", "category", "description")
    else:
        if not values["name"]:
            errors["name"] = "This field is required."
        elif len(values["name"]) > 100:
            errors["name"] = "Ensure this value has at most 100 characters."
        if not values["condition"]:
            errors["condition"] = "This field is required."
        elif len(values["condition"]) > 120:
            errors["condition"] = "Ensure this value has at most 120 characters."
        quantity, err = validate_whole_number(values["quantity"], 0, 100000, "non-negative whole number")
        if err:
            errors["quantity"] = err
        else:
            values["quantity"] = quantity
        fields = ("name", "quantity", "condition")

    if values["name"] and not errors.get("name") and name_exists_fn(kind, values["name"], exclude_id):
        errors["name"] = "A record with that name already exists."

    if errors:
        return values, errors
    return {field: values[field] for field in fields}, errors


# Validates /dashboard/admin/settings/ (gym name, coords, geofence radius, wallet IDs).
def validate_settings_fields(post):
    """Validate gym settings including GPS coordinates, radius, and payment IDs."""
    values = {
        "gym_name": post.get("gym_name", "").strip(),
        "gym_latitude": post.get("gym_latitude", "").strip(),
        "gym_longitude": post.get("gym_longitude", "").strip(),
        "allowed_radius_meters": post.get("allowed_radius_meters", "").strip(),
        "esewa_id": post.get("esewa_id", "").strip(),
        "khalti_id": post.get("khalti_id", "").strip(),
    }
    errors = {}
    if not values["gym_name"]:
        errors["gym_name"] = "This field is required."
    elif len(values["gym_name"]) > 120:
        errors["gym_name"] = "Ensure this value has at most 120 characters."

    lat, lng, coord_err = validate_coordinates(values["gym_latitude"], values["gym_longitude"])
    if coord_err:
        errors["gym_latitude"] = coord_err
    else:
        values["gym_latitude"] = float(lat)
        values["gym_longitude"] = float(lng)

    radius, rad_err = validate_whole_number(values["allowed_radius_meters"], 10, 50000, "radius in meters")
    if rad_err:
        errors["allowed_radius_meters"] = "Enter a whole number between 10 and 50000 meters."
    else:
        values["allowed_radius_meters"] = radius

    for key, label in (("esewa_id", "eSewa ID"), ("khalti_id", "Khalti ID")):
        if len(values[key]) > 60:
            errors[key] = f"Ensure the {label} has at most 60 characters."
    return values, errors


# === PAYMENTS & BMI CALCULATOR ===
# Enforces eSewa/Khalti-only self-service payments (blocks Cash for members).
def validate_member_payment_method(raw_value):
    """Allow only online methods (eSewa / Khalti) for member self-service payments."""
    normalized = str(raw_value or "").strip().lower()
    if normalized == "cash":
        return None, "Cash payments can only be recorded by the Admin at the gym desk."
    if normalized == "esewa":
        return "eSewa", None
    if normalized == "khalti":
        return "Khalti", None
    return None, "Choose a valid online payment method (eSewa or Khalti)."


def validate_transaction_ref(raw_value):
    """Validate an eSewa/Khalti transaction reference ID."""
    cleaned = str(raw_value or "").strip()
    if not cleaned:
        return None, "Transaction reference ID is required for online payments."
    if len(cleaned) < 3 or len(cleaned) > 100:
        return None, "Transaction reference ID must be between 3 and 100 characters."
    if not _TXN_REF_RE.fullmatch(cleaned):
        return None, "Transaction reference ID may contain only letters, numbers, and . _ : / - characters."
    return cleaned, None


# Computes BMI (kg/m²) and health category shown on Member and Trainer dashboards.
def calculate_bmi(height_cm, weight_kg):
    """Compute BMI and health category from height (cm) and weight (kg)."""
    try:
        h_cm = float(height_cm)
        w_kg = float(weight_kg)
    except (TypeError, ValueError):
        return None, "Unknown", "secondary"
    if h_cm <= 0 or w_kg <= 0:
        return None, "Unknown", "secondary"
    # Convert centimeters to meters before calculating BMI in kg/m².
    height_m = h_cm / 100.0
    # Divide weight by squared height and round the result to one decimal place.
    bmi = round(w_kg / (height_m * height_m), 1)
    # Return the matching category label and UI color.
    if bmi < BMI_UNDERWEIGHT_MAX:
        return bmi, BMI_UNDERWEIGHT_LABEL, "info"
    if bmi < BMI_NORMAL_MAX:
        return bmi, BMI_NORMAL_LABEL, "success"
    if bmi < BMI_OVERWEIGHT_MAX:
        return bmi, BMI_OVERWEIGHT_LABEL, "warning"
    return bmi, BMI_OBESE_LABEL, "danger"
