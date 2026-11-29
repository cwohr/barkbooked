"""BarkBooked - Flask app (Step 12: refinements from professor and peer feedback)."""
import calendar
import difflib
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import quote_plus

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "barkbooked.db")

app = Flask(__name__)
# The secret key signs the login session cookie. For real deployment, set a
# long random value in the SECRET_KEY environment variable instead of this fallback.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")

# ---- booking rules (change these numbers to change how booking behaves) ----
SLOT_STEP_MINUTES = 15      # start times are offered every 15 minutes (9:00, 9:15, 9:30...)
BOOKING_DAYS_AHEAD = 14     # clients can request times up to this many days out
MAX_OPEN_REQUESTS = 3       # one client can have this many unanswered requests at once
DT_FORMAT = "%Y-%m-%d %H:%M:%S"   # how date+time is stored in the database
CALENDAR_FIRST_WEEKDAY = 0  # which day the calendar's weeks start on: 0 = Monday, 6 = Sunday
NOTES_MAX_LENGTH = 5000     # longest session note the trainer can save
UPCOMING_DAYS = 7           # the Dashboard's "Coming Up" list shows this many days after today

# What a session worked on. The trainer ticks any that apply when writing notes,
# and each dog's history page counts them. Stored as one comma-separated text column,
# so none of these names may contain a comma.
NOTE_CATEGORIES = [
    "Basic Cues", "Loose-Leash Walking", "Recall", "Leash Reactivity", "Dog Reactivity",
    "Stranger Reactivity", "Fear/Anxiety", "Separation Anxiety", "Resource Guarding",
    "Jumping", "Mouthing/Nipping", "Barking", "House Training", "Crate Training",
]


# ---------------------------------------------------------------- database ---
def get_db():
    """One database connection per request, reused until the request ends."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row            # rows behave like dicts
        g.db.execute("PRAGMA foreign_keys = ON")  # SQLite needs this per connection
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# The three appointment types for the original version: (name, minutes, once_per_dog, order).
# Rates are left empty on purpose until the trainer sets real ones.
APPOINTMENT_TYPE_SEEDS = [
    ("Basic Manners Lesson", 60, 0, 1),
    ("Behavioral Lesson", 60, 0, 2),
    ("Behavioral Initial Consultation", 90, 1, 3),
]


def seed_appointment_types(db):
    """Fill the appointment_types table, but ONLY when it's empty, so anything the
    trainer changes later is never overwritten by these defaults."""
    if db.execute("SELECT COUNT(*) FROM appointment_types").fetchone()[0] == 0:
        db.executemany("INSERT INTO appointment_types (name, minutes, once_per_dog, sort_order) "
                       "VALUES (?, ?, ?, ?)", APPOINTMENT_TYPE_SEEDS)


def migrate_db():
    """Upgrade an existing database file to the current schema (safe to repeat).
    Step 4 added clients.invite_code; Step 5 added the day-override tables;
    Step 6 added appointment_types and sessions.type_id; Step 11 added client addresses."""
    if not os.path.exists(DATABASE):
        return
    with sqlite3.connect(DATABASE) as db:
        columns = [row[1] for row in db.execute("PRAGMA table_info(clients)")]
        if columns and "invite_code" not in columns:
            db.execute("ALTER TABLE clients ADD COLUMN invite_code TEXT")
        # schema.sql only uses CREATE ... IF NOT EXISTS, so running it again is safe
        # and adds any tables introduced since this database was first created
        # (Step 5 added day_overrides and day_override_windows).
        with open(os.path.join(BASE_DIR, "schema.sql")) as f:
            db.executescript(f.read())
        # Step 6 added sessions.type_id; databases made earlier don't have it yet.
        session_columns = [row[1] for row in db.execute("PRAGMA table_info(sessions)")]
        if session_columns and "type_id" not in session_columns:
            db.execute("ALTER TABLE sessions ADD COLUMN type_id INTEGER "
                       "REFERENCES appointment_types(id)")
        # Step 11 added the client's home address and arrival notes (in-home visits).
        for column in ("address", "arrival_notes"):
            if columns and column not in columns:
                db.execute(f"ALTER TABLE clients ADD COLUMN {column} TEXT")
        seed_appointment_types(db)


def init_db():
    """Create tables from schema.sql (safe to run more than once)."""
    migrate_db()  # upgrade an old database first so the schema below still fits
    with sqlite3.connect(DATABASE) as db:
        with open(os.path.join(BASE_DIR, "schema.sql")) as f:
            db.executescript(f.read())
        seed_appointment_types(db)


migrate_db()  # also runs every time the app starts, so existing data is upgraded automatically


def create_trainer(email, full_name, password):
    """Insert the trainer login. The password is hashed, never stored as text."""
    with sqlite3.connect(DATABASE) as db:
        db.execute(
            "INSERT INTO users (email, password_hash, role, full_name) "
            "VALUES (?, ?, 'trainer', ?)",   # ? placeholders prevent SQL injection
            (email, generate_password_hash(password), full_name),
        )


# -------------------------------------------------------------------- auth ---
def home_endpoint(role):
    """Which page is 'home' for each kind of user."""
    return "dashboard" if role == "trainer" else "client_home"


def login_required(role):
    """Decorator: only let a logged-in user with this role view the page."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = session.get("user")
            if not user:
                return redirect(url_for("login"))
            if user["role"] != role:
                # Logged in, but this page belongs to the other role:
                # send them to their own home page instead.
                return redirect(url_for(home_endpoint(user["role"])))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def csrf_token():
    """Token placed in every form so other sites can't submit it for the user."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(32)
    return session["csrf"]


def csrf_ok():
    """True only if the form's hidden token matches the one in the session.
    (Both being missing counts as a failure, not a match.)"""
    expected = session.get("csrf")
    sent = request.form.get("csrf", "")
    return bool(expected) and secrets.compare_digest(expected, sent)


def check_csrf():
    """Stop the request with a 400 error if the token doesn't match."""
    if not csrf_ok():
        abort(400, "Session expired. Please go back, refresh, and try again.")


# Make csrf_token() available inside templates.
app.jinja_env.globals["csrf_token"] = csrf_token

# The two looks, both taken from the Dev Assignment 2 mood boards. The key is what
# goes in <html data-theme="..."> (see style.css); the first one is the default.
THEMES = {
    "pack": {"name": "Pack Energy", "about": "Friendly and energetic: orange, blue, and purple on warm cream.",
             "swatches": ["#F86F03", "#4F7FFF", "#7C4DFF", "#FFF8F1"]},
    "calm": {"name": "Clean Command", "about": "Calm and professional: navy and sage on off-white.",
             "swatches": ["#1E2761", "#84B59F", "#F2F2F2", "#2A2A2A"]},
}
DEFAULT_THEME = "pack"


def current_theme():
    """The look the trainer picked in Settings (it applies to clients' pages too)."""
    try:
        row = get_db().execute("SELECT value FROM settings WHERE key = 'theme'").fetchone()
    except sqlite3.Error:      # e.g. the database isn't set up yet: just use the default
        return DEFAULT_THEME
    return row["value"] if row and row["value"] in THEMES else DEFAULT_THEME


# Step 12 (peer feedback): dark mode. Unlike the look, which the trainer picks for everyone,
# dark mode is each person's own choice on their own device (bright white screens are hard
# on some eyes), so it's saved in a browser cookie, not the database. It works with both looks.
MODES = ("light", "dark")


def current_mode():
    mode = request.cookies.get("mode", "light")
    return mode if mode in MODES else "light"


@app.context_processor
def inject_theme():
    return {"theme": current_theme(), "display_mode": current_mode()}


@app.route("/display-mode", methods=["POST"])
def set_mode():
    """Turn dark mode on or off for this browser, then go back to the same page."""
    check_csrf()
    mode = request.form.get("mode", "light")
    back = request.form.get("next", "")
    # Only go back to a page on this site ("/clients"), never "//other-site.com".
    if not back.startswith("/") or back.startswith("//") or "\\" in back:
        back = url_for("index")
    response = redirect(back)
    response.set_cookie("mode", mode if mode in MODES else "light",
                        max_age=60 * 60 * 24 * 365, samesite="Lax", httponly=True)
    return response


@app.template_filter("fmt_time")
def fmt_time(value):
    """'2026-10-06 14:00:00' -> '2:00 PM'"""
    return datetime.fromisoformat(value).strftime("%I:%M %p").lstrip("0")


@app.template_filter("fmt_datetime")
def fmt_datetime(value):
    """'2026-10-06 14:00:00' -> 'Tue Oct 6, 2:00 PM'"""
    d = datetime.fromisoformat(value)
    return f"{d.strftime('%a %b')} {d.day}, {d.strftime('%I:%M %p').lstrip('0')}"


@app.template_filter("fmt_date")
def fmt_date(value):
    """'2026-01-03' -> '01/03/2026'  (American month/day/year, for DISPLAY only).
    The database and the date-picker keep the standard year-month-day form;
    anything that isn't a valid date is shown as-is instead of crashing."""
    if not value:
        return ""
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%m/%d/%Y")
    except ValueError:
        return value


@app.template_filter("fmt_phone")
def fmt_phone(value):
    """'410123-1234' or '4101231234' -> '(410) 123-1234'.
    Only changes how it's DISPLAYED; the saved value stays exactly as typed.
    Anything that isn't a 10-digit US number (or 11 digits starting with 1)
    is shown as typed, so international numbers and extensions aren't mangled."""
    if not value:
        return ""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return value


@app.template_filter("initials")
def initials(name):
    """'Bob Belcher' -> 'BB', 'Cher' -> 'C'  (for the colored avatar circles)"""
    parts = [p for p in (name or "").split() if p[0].isalnum()]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


@app.template_filter("fmt_hm")
def fmt_hm(value):
    """'14:00' -> '2:00 PM'  (availability times are stored as 24-hour HH:MM)"""
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0")


@app.template_filter("fmt_short")
def fmt_short(value):
    """'09:00' -> '9a', '13:30' -> '1:30p'  (tight format for the calendar cells)"""
    t = datetime.strptime(value, "%H:%M")
    hour = t.hour % 12 or 12
    suffix = "a" if t.hour < 12 else "p"
    return f"{hour}{suffix}" if t.minute == 0 else f"{hour}:{t.minute:02d}{suffix}"


# ----------------------------------------------------------- form helpers ---
def validate_client(form):
    """Clean up the submitted client form. Returns (values, list_of_errors)."""
    values = {
        "full_name": form.get("full_name", "").strip(),
        "email": form.get("email", "").strip(),
        "phone": form.get("phone", "").strip(),
        "address": " ".join(form.get("address", "").split()),
        "arrival_notes": form.get("arrival_notes", "").strip(),
    }
    errors = []
    if not values["full_name"]:
        errors.append("Client name is required.")
    elif len(values["full_name"]) > 120:
        errors.append("Client name is too long (120 characters max).")
    if values["email"] and ("@" not in values["email"] or len(values["email"]) > 255):
        errors.append("Please enter a valid email address.")
    if len(values["phone"]) > 40:
        errors.append("Phone number is too long.")
    if len(values["address"]) > 200:
        errors.append("Address is too long (200 characters max).")
    if len(values["arrival_notes"]) > 500:
        errors.append("Arrival notes are too long (500 characters max).")
    return values, errors


def maps_url(address):
    """A Google Maps search link for an address (opens directions on a phone)."""
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(address or "")


app.jinja_env.globals["maps_url"] = maps_url


def validate_dog(form):
    """Clean up the submitted dog form. Returns (values, list_of_errors)."""
    values = {
        "name": form.get("name", "").strip(),
        "breed": form.get("breed", "").strip(),
        "birth_date": form.get("birth_date", "").strip(),
    }
    errors = []
    if not values["name"]:
        errors.append("Dog's name is required.")
    elif len(values["name"]) > 80:
        errors.append("Dog's name is too long (80 characters max).")
    if len(values["breed"]) > 80:
        errors.append("Breed is too long (80 characters max).")
    if values["birth_date"]:
        try:
            if date.fromisoformat(values["birth_date"]) > date.today():
                errors.append("Birth date can't be in the future.")
        except ValueError:
            errors.append("Birth date must be a valid date.")
    return values, errors


def get_client_or_404(client_id):
    client = get_db().execute(
        "SELECT * FROM clients WHERE id = ?", (client_id,)
    ).fetchone()
    if client is None:
        abort(404)
    return client


def get_dog_or_404(client_id, dog_id):
    # Match BOTH ids so a dog can only be opened through its own client.
    dog = get_db().execute(
        "SELECT * FROM dogs WHERE id = ? AND client_id = ?", (dog_id, client_id)
    ).fetchone()
    if dog is None:
        abort(404)
    return dog


# ----------------------------------------------------------- booking helpers ---
def get_my_client(db):
    """The client record that belongs to the logged-in client login."""
    client = db.execute("SELECT * FROM clients WHERE user_id = ?",
                        (session["user"]["id"],)).fetchone()
    if client is None:
        abort(403)  # a client login with no client record shouldn't exist
    return client


def load_weekly(db):
    """The weekly schedule as {day_of_week: [(start, end), ...]} (0 = Sunday)."""
    weekly = {d: [] for d in range(7)}
    for r in db.execute("SELECT day_of_week, start_time, end_time FROM availability "
                        "ORDER BY start_time"):
        weekly[r["day_of_week"]].append((r["start_time"], r["end_time"]))
    return weekly


def load_overrides(db, first_day, last_day):
    """Per-date changes between two dates, as
    {'2026-10-12': {'mode': 'custom', 'windows': [(start, end), ...]}, ...}"""
    found = {}
    for r in db.execute("SELECT day, mode FROM day_overrides WHERE day BETWEEN ? AND ?",
                        (first_day.isoformat(), last_day.isoformat())):
        found[r["day"]] = {"mode": r["mode"], "windows": []}
    for r in db.execute("SELECT day, start_time, end_time FROM day_override_windows "
                        "WHERE day BETWEEN ? AND ? ORDER BY start_time",
                        (first_day.isoformat(), last_day.isoformat())):
        if r["day"] in found:
            found[r["day"]]["windows"].append((r["start_time"], r["end_time"]))
    return found


def day_availability(day, weekly, overrides):
    """What applies on one date? Returns (mode, windows):
         'weekly' - no change for this date, so use the weekly schedule
         'closed' - the trainer closed this date
         'custom' - the trainer set special hours for this date
    This is the single source of truth: the calendar, the day page, AND the
    client booking page all call it, so they can never disagree."""
    override = overrides.get(day.isoformat())
    if override is None:
        # Python: Monday=0 ... Sunday=6.  Our database: Sunday=0 ... Saturday=6.
        return "weekly", weekly[(day.weekday() + 1) % 7]
    if override["mode"] == "closed":
        return "closed", []
    return "custom", override["windows"]


def round_up_to_step(moment, step):
    """Move a time forward to the next multiple of `step` minutes (9:07 -> 9:15).
    A time already on a boundary is left alone."""
    minutes_since_midnight = moment.hour * 60 + moment.minute
    return moment + timedelta(minutes=(-minutes_since_midnight) % step)


def load_appointment_types(db):
    return db.execute("SELECT id, name, minutes, once_per_dog FROM appointment_types "
                      "ORDER BY sort_order, id").fetchall()


def dogs_allowed_for_type(db, dogs, appt_type):
    """Which of these dogs can still book this appointment type?
    A once-per-dog type (the Initial Consultation) is off the table for any dog
    that already has one requested, confirmed, or completed. Declined and
    cancelled ones don't count, so the dog can try again."""
    if not appt_type["once_per_dog"]:
        return list(dogs)
    used = {r["dog_id"] for r in db.execute(
        "SELECT DISTINCT dog_id FROM sessions WHERE type_id = ? AND dog_id IS NOT NULL "
        "AND status IN ('requested', 'confirmed', 'completed')", (appt_type["id"],))}
    return [d for d in dogs if d["id"] not in used]


def to_int(value):
    """int() that returns None instead of raising when the text isn't a number."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_open_slots(db, minutes, now=None, step=SLOT_STEP_MINUTES):
    """Build the booking grid for ONE appointment length over the next BOOKING_DAYS_AHEAD days.

    1. Take each date's hours: the weekly schedule, unless the trainer closed or
       customized that specific date on the Calendar.
    2. Offer a start time every `step` minutes (default 15), as long as the whole
       appointment (`minutes` long) still fits inside the window.
    3. Skip start times that have already passed.
    4. Mark a slot 'taken' if a requested or confirmed session overlaps it.

    Returns a list of days, each like:
      {"iso": "2026-10-12", "label": "Mon Oct 12",
       "slots": [{"value", "start", "end", "time_label", "end_label", "taken"}]}
    Days with no slots are left out. The booking route uses this same function to
    double-check a submitted time, so the page and the check can't disagree.
    """
    now = now or datetime.now()
    length = timedelta(minutes=minutes)
    stride = timedelta(minutes=step)
    weekly = load_weekly(db)
    overrides = load_overrides(db, now.date(),
                               now.date() + timedelta(days=BOOKING_DAYS_AHEAD))
    busy = [(datetime.fromisoformat(r["starts_at"]), datetime.fromisoformat(r["ends_at"]))
            for r in db.execute(
                "SELECT starts_at, ends_at FROM sessions "
                "WHERE status IN ('requested', 'confirmed', 'completed') AND ends_at > ?",
                (now.strftime(DT_FORMAT),))]

    days = []
    for offset in range(BOOKING_DAYS_AHEAD):
        day = now.date() + timedelta(days=offset)
        _mode, day_windows = day_availability(day, weekly, overrides)

        slots = []
        for w_start, w_end in day_windows:
            window_start = datetime.combine(day, datetime.strptime(w_start, "%H:%M").time())
            window_end = datetime.combine(day, datetime.strptime(w_end, "%H:%M").time())
            # Start on a clean boundary (a window opening at 9:07 first offers 9:15).
            start = round_up_to_step(window_start, step)
            while start + length <= window_end:
                end = start + length
                if start > now:
                    slots.append({
                        "value": start.strftime("%Y-%m-%dT%H:%M"),
                        "start": start,
                        "end": end,
                        "time_label": start.strftime("%I:%M %p").lstrip("0"),
                        "end_label": end.strftime("%I:%M %p").lstrip("0"),
                        # Two time ranges overlap when each starts before the other ends.
                        "taken": any(start < b_end and end > b_start for b_start, b_end in busy),
                    })
                start += stride
        if slots:
            days.append({"iso": day.isoformat(),
                         "label": f"{day.strftime('%a %b')} {day.day}", "slots": slots})
    return days


def get_trainer_contact(db):
    """Who to contact, shown to clients. The name comes from the trainer's account;
    the phone and email are only what the trainer chose to enter in Settings."""
    trainer = db.execute("SELECT full_name FROM users WHERE role = 'trainer' "
                         "ORDER BY id LIMIT 1").fetchone()
    saved = {r["key"]: r["value"] for r in db.execute(
        "SELECT key, value FROM settings WHERE key IN ('contact_phone', 'contact_email')")}
    phone = saved.get("contact_phone", "")
    return {
        "name": trainer["full_name"] if trainer else "your trainer",
        "phone": phone,
        # tel: links want digits only (plus a leading + for international numbers)
        "phone_digits": "".join(ch for ch in phone if ch.isdigit() or ch == "+"),
        "email": saved.get("contact_email", ""),
    }


# --------------------------------------------------------- invite codes ---
# No 0/O or 1/I so a code read aloud or copied by hand isn't misread.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def make_invite_code():
    """Random one-time code like 'K7M2-Q9XD' (cryptographically random)."""
    chars = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f"{chars[:4]}-{chars[4:]}"


def normalize_invite_code(raw):
    """Accept 'k7m2q9xd', 'K7M2 Q9XD', etc. and return 'K7M2-Q9XD' (or '')."""
    cleaned = "".join(ch for ch in raw.upper() if ch.isalnum())
    return f"{cleaned[:4]}-{cleaned[4:]}" if len(cleaned) == 8 else ""


# ------------------------------------------------------------------ routes ---
@app.route("/")
def index():
    user = session.get("user")
    return redirect(url_for(home_endpoint(user["role"])) if user else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not csrf_ok():
            error = "Session expired. Please try again."
        else:
            user = get_db().execute(
                "SELECT id, password_hash, role, full_name FROM users "
                "WHERE lower(email) = ?",
                (email.lower(),),
            ).fetchone()

            if user and check_password_hash(user["password_hash"], password):
                session.clear()  # start a fresh session on login
                session["user"] = {"id": user["id"], "name": user["full_name"],
                                   "role": user["role"]}
                return redirect(url_for(home_endpoint(user["role"])))
            error = "Invalid email or password."  # same message for both cases, on purpose
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required("trainer")
def dashboard():
    db = get_db()
    # Today's confirmed sessions (and any already marked completed)
    today = db.execute(
        """SELECT s.id, s.starts_at, s.status, c.full_name AS client, d.name AS dog,
                  t.name AS type, n.id IS NOT NULL AS has_notes, c.address
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
        LEFT JOIN session_notes n ON n.session_id = s.id
            WHERE s.status IN ('confirmed', 'completed')
              AND date(s.starts_at) = date('now', 'localtime')
         ORDER BY s.starts_at"""
    ).fetchall()

    # Sessions that have already ended but still have no notes written
    needs_notes = db.execute(
        """SELECT s.id, s.starts_at, c.full_name AS client, d.name AS dog, t.name AS type
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.status = 'confirmed'
              AND s.ends_at <= datetime('now', 'localtime')
              AND NOT EXISTS (SELECT 1 FROM session_notes n WHERE n.session_id = s.id)
         ORDER BY s.starts_at"""
    ).fetchall()

    # Requests waiting on the trainer to accept or decline
    pending = db.execute(
        """SELECT s.id, s.starts_at, s.request_note, c.full_name AS client, d.name AS dog,
                  t.name AS type, c.address
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.status = 'requested'
         ORDER BY s.starts_at"""
    ).fetchall()

    # Step 12: confirmed sessions after today, so the trainer can see the week ahead
    upcoming = db.execute(
        """SELECT s.id, s.starts_at, s.status, c.full_name AS client, d.name AS dog,
                  t.name AS type, c.address
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.status = 'confirmed'
              AND date(s.starts_at) > date('now', 'localtime')
              AND date(s.starts_at) <= date('now', 'localtime', ?)
         ORDER BY s.starts_at""", (f"+{UPCOMING_DAYS} days",)
    ).fetchall()
    # Group them by day for the "Coming Up" list: [(day label, iso, [sessions]), ...]
    upcoming_days = []
    for s in upcoming:
        d = datetime.fromisoformat(s["starts_at"]).date()
        if not upcoming_days or upcoming_days[-1][1] != d.isoformat():
            label = "Tomorrow" if d == date.today() + timedelta(days=1) else f"{d.strftime('%A, %b')} {d.day}"
            upcoming_days.append((label, d.isoformat(), []))
        upcoming_days[-1][2].append(s)

    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    return render_template("dashboard.html", user=session["user"],
                           today=today, pending=pending, needs_notes=needs_notes,
                           upcoming=upcoming, upcoming_days=upcoming_days, upcoming_span=UPCOMING_DAYS,
                           greeting=greeting, first_name=session["user"]["name"].split()[0],
                           today_label=f"{date.today().strftime('%A, %B')} {date.today().day}")


# ---- clients ----------------------------------------------------------------
@app.route("/clients")
@login_required("trainer")
def clients():
    # GROUP_CONCAT joins each client's dog names into one text column.
    rows = get_db().execute(
        """SELECT c.id, c.full_name, c.email, c.phone, c.address,
                  GROUP_CONCAT(d.name, ', ') AS dogs
             FROM clients c
        LEFT JOIN dogs d ON d.client_id = c.id
         GROUP BY c.id
         ORDER BY c.full_name COLLATE NOCASE"""
    ).fetchall()
    return render_template("clients.html", clients=rows,
                           duplicates=find_possible_duplicates(get_db()))


@app.route("/clients/new", methods=["GET", "POST"])
@login_required("trainer")
def client_new():
    form = {"full_name": "", "email": "", "phone": "", "address": "", "arrival_notes": ""}
    errors = []
    if request.method == "POST":
        check_csrf()
        form, errors = validate_client(request.form)
        if not errors:
            db = get_db()
            cur = db.execute(
                "INSERT INTO clients (full_name, email, phone, address, arrival_notes) "
                "VALUES (?, ?, ?, ?, ?)",
                (form["full_name"], form["email"] or None, form["phone"] or None,
                 form["address"] or None, form["arrival_notes"] or None),
            )
            db.commit()  # nothing is saved to the database file until commit()
            flash("Client added. Now add their dog.")
            return redirect(url_for("client_detail", client_id=cur.lastrowid))
    return render_template("client_form.html", form=form, errors=errors, client=None)


@app.route("/clients/<int:client_id>")
@login_required("trainer")
def client_detail(client_id):
    client = get_client_or_404(client_id)
    # Each dog comes with how many sessions have notes, for its History link.
    dogs = get_db().execute(
        """SELECT d.*, COUNT(n.id) AS note_count
             FROM dogs d
        LEFT JOIN sessions s      ON s.dog_id = d.id
        LEFT JOIN session_notes n ON n.session_id = s.id
            WHERE d.client_id = ?
         GROUP BY d.id
         ORDER BY d.name COLLATE NOCASE""",
        (client_id,),
    ).fetchall()
    login = get_db().execute("SELECT email FROM users WHERE id = ?",
                             (client["user_id"],)).fetchone() if client["user_id"] else None
    return render_template("client_detail.html", client=client, dogs=dogs, login=login,
                           reset_url=url_for("reset_password", _external=True),
                           counts=client_footprint(get_db(), client_id),
                           register_url=url_for("register", _external=True))


@app.route("/clients/<int:client_id>/edit", methods=["GET", "POST"])
@login_required("trainer")
def client_edit(client_id):
    client = get_client_or_404(client_id)
    form = {"full_name": client["full_name"], "email": client["email"] or "",
            "phone": client["phone"] or "", "address": client["address"] or "",
            "arrival_notes": client["arrival_notes"] or ""}
    errors = []
    if request.method == "POST":
        check_csrf()
        form, errors = validate_client(request.form)
        if not errors:
            db = get_db()
            db.execute(
                "UPDATE clients SET full_name = ?, email = ?, phone = ?, address = ?, "
                "arrival_notes = ? WHERE id = ?",
                (form["full_name"], form["email"] or None, form["phone"] or None,
                 form["address"] or None, form["arrival_notes"] or None, client_id),
            )
            db.commit()
            flash("Client updated.")
            return redirect(url_for("client_detail", client_id=client_id))
    return render_template("client_form.html", form=form, errors=errors, client=client)


# ---- dogs -------------------------------------------------------------------
@app.route("/clients/<int:client_id>/dogs/new", methods=["GET", "POST"])
@login_required("trainer")
def dog_new(client_id):
    client = get_client_or_404(client_id)
    form, errors = {"name": "", "breed": "", "birth_date": ""}, []
    if request.method == "POST":
        check_csrf()
        form, errors = validate_dog(request.form)
        if not errors:
            db = get_db()
            db.execute(
                "INSERT INTO dogs (client_id, name, breed, birth_date) VALUES (?, ?, ?, ?)",
                (client_id, form["name"], form["breed"] or None,
                 form["birth_date"] or None),
            )
            db.commit()
            flash(f"{form['name']} added.")
            return redirect(url_for("client_detail", client_id=client_id))
    return render_template("dog_form.html", form=form, errors=errors,
                           client=client, dog=None)


@app.route("/clients/<int:client_id>/dogs/<int:dog_id>/edit", methods=["GET", "POST"])
@login_required("trainer")
def dog_edit(client_id, dog_id):
    client = get_client_or_404(client_id)
    dog = get_dog_or_404(client_id, dog_id)
    form = {"name": dog["name"], "breed": dog["breed"] or "",
            "birth_date": dog["birth_date"] or ""}
    errors = []
    if request.method == "POST":
        check_csrf()
        form, errors = validate_dog(request.form)
        if not errors:
            db = get_db()
            db.execute(
                "UPDATE dogs SET name = ?, breed = ?, birth_date = ? WHERE id = ?",
                (form["name"], form["breed"] or None, form["birth_date"] or None,
                 dog_id),
            )
            db.commit()
            flash(f"{form['name']} updated.")
            return redirect(url_for("client_detail", client_id=client_id))
    return render_template("dog_form.html", form=form, errors=errors,
                           client=client, dog=dog)


# ---- availability ------------------------------------------------------------
# Days are stored as numbers: 0 = Sunday ... 6 = Saturday (matches schema.sql).
# DAY_ORDER controls the order they're *shown* (Monday first).
DAY_NAMES = {0: "Sunday", 1: "Monday", 2: "Tuesday", 3: "Wednesday",
             4: "Thursday", 5: "Friday", 6: "Saturday"}
DAY_ORDER = [1, 2, 3, 4, 5, 6, 0]


def validate_window(form, db):
    """Check a submitted availability window.
    Returns (values_for_redisplay, clean_tuple_or_None, errors)."""
    values = {
        "day_of_week": form.get("day_of_week", "").strip(),
        "start_time": form.get("start_time", "").strip(),
        "end_time": form.get("end_time", "").strip(),
    }
    errors = []

    try:
        day = int(values["day_of_week"])
        if day not in DAY_NAMES:
            raise ValueError
    except ValueError:
        day = None
        errors.append("Choose a day of the week.")

    # strptime() both checks the format and gives us values we can compare.
    start = end = None
    try:
        start = datetime.strptime(values["start_time"], "%H:%M")
    except ValueError:
        errors.append("Enter a valid start time.")
    try:
        end = datetime.strptime(values["end_time"], "%H:%M")
    except ValueError:
        errors.append("Enter a valid end time.")

    if start and end and end <= start:
        errors.append("End time must be after the start time.")

    if not errors:
        start_s, end_s = start.strftime("%H:%M"), end.strftime("%H:%M")
        # Two windows overlap when each one starts before the other ends.
        # (Back-to-back windows like 9-12 and 12-3 are fine.)
        existing = db.execute(
            "SELECT start_time, end_time FROM availability WHERE day_of_week = ?",
            (day,),
        ).fetchall()
        for row in existing:
            if start_s < row["end_time"] and end_s > row["start_time"]:
                errors.append(
                    f"That overlaps an existing window on {DAY_NAMES[day]} "
                    f"({fmt_hm(row['start_time'])} - {fmt_hm(row['end_time'])})."
                )
                break
        if not errors:
            return values, (day, start_s, end_s), errors
    return values, None, errors


@app.route("/availability", methods=["GET", "POST"])
@login_required("trainer")
def availability():
    db = get_db()
    form = {"day_of_week": "1", "start_time": "09:00", "end_time": "17:00"}
    errors = []

    if request.method == "POST":
        check_csrf()
        form, clean, errors = validate_window(request.form, db)
        if not errors:
            db.execute(
                "INSERT INTO availability (day_of_week, start_time, end_time) "
                "VALUES (?, ?, ?)", clean)
            db.commit()
            flash(f"Added {DAY_NAMES[clean[0]]}: "
                  f"{fmt_hm(clean[1])} - {fmt_hm(clean[2])}.")
            return redirect(url_for("availability"))

    rows = db.execute(
        "SELECT id, day_of_week, start_time, end_time FROM availability "
        "ORDER BY day_of_week, start_time"
    ).fetchall()
    # Group the windows by day so the template can show one card per weekday.
    by_day = {d: [] for d in DAY_NAMES}
    for row in rows:
        by_day[row["day_of_week"]].append(row)
    week = [(d, DAY_NAMES[d], by_day[d]) for d in DAY_ORDER]

    return render_template("availability.html", form=form, errors=errors, week=week,
                           day_choices=[(d, DAY_NAMES[d]) for d in DAY_ORDER],
                           contact=get_trainer_contact(db), themes=THEMES)


@app.route("/settings/contact", methods=["POST"])
@login_required("trainer")
def settings_contact():
    """Save the phone/email clients see when they need to change a confirmed appointment."""
    check_csrf()
    values = {"contact_phone": request.form.get("phone", "").strip(),
              "contact_email": request.form.get("email", "").strip()}
    problems = []
    if len(values["contact_phone"]) > 40:
        problems.append("That phone number is too long.")
    if values["contact_email"] and ("@" not in values["contact_email"]
                                    or len(values["contact_email"]) > 255):
        problems.append("Please enter a valid email address.")
    if problems:
        for problem in problems:
            flash(problem, "error")      # the "error" category makes it show in red
        return redirect(url_for("availability"))

    db = get_db()
    for key, value in values.items():
        if value:
            db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        else:   # a blank box means "don't show this one"
            db.execute("DELETE FROM settings WHERE key = ?", (key,))
    db.commit()
    flash("Contact info saved.")
    return redirect(url_for("availability"))


@app.route("/settings/password", methods=["POST"])
@login_required("trainer")
def settings_password():
    """The logged-in trainer changes their own password (they must know the current one).
    Forgot it entirely? That's what reset_trainer_password.py is for."""
    check_csrf()
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (session["user"]["id"],)).fetchone()
    current = request.form.get("current", "")
    new = request.form.get("new", "")
    if not user or not check_password_hash(user["password_hash"], current):
        flash("Your current password isn't right, so nothing was changed.", "error")
    elif len(new) < 8:
        flash("The new password must be at least 8 characters.", "error")
    elif new != request.form.get("confirm", ""):
        flash("The two new passwords don't match.", "error")
    else:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                   (generate_password_hash(new), user["id"]))
        db.commit()
        flash("Password changed.")
    return redirect(url_for("availability"))


@app.route("/settings/theme", methods=["POST"])
@login_required("trainer")
def settings_theme():
    """Save which of the two looks the whole app uses."""
    check_csrf()
    choice = request.form.get("theme", "")
    if choice not in THEMES:
        flash("Pick one of the two looks.", "error")
        return redirect(url_for("availability"))
    db = get_db()
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('theme', ?)", (choice,))
    db.commit()
    flash(f"Look changed to {THEMES[choice]['name']}.")
    return redirect(url_for("availability"))


@app.route("/availability/<int:window_id>/delete", methods=["POST"])
@login_required("trainer")
def availability_delete(window_id):
    check_csrf()
    db = get_db()
    cur = db.execute("DELETE FROM availability WHERE id = ?", (window_id,))
    db.commit()
    if cur.rowcount == 0:      # nothing matched that id
        abort(404)
    flash("Availability window removed.")
    return redirect(url_for("availability"))


# ---- delete + merge clients ----------------------------------------------------
# Real life: a client registers twice (typo in the name, a second email), or the trainer
# makes a mistake and wants to start over. Both actions change a lot at once, so each one
# runs inside a single transaction: either everything happens, or nothing does.

def client_footprint(db, client_id):
    """How much belongs to a client, for the 'are you sure?' messages."""
    one = lambda sql: db.execute(sql, (client_id,)).fetchone()[0]
    return {
        "dogs": one("SELECT COUNT(*) FROM dogs WHERE client_id = ?"),
        "sessions": one("SELECT COUNT(*) FROM sessions WHERE client_id = ?"),
        "notes": one("SELECT COUNT(*) FROM session_notes n JOIN sessions s ON s.id = n.session_id "
                     "WHERE s.client_id = ?"),
    }


def plural(n, word):
    """plural(1, 'dog') -> '1 dog', plural(3, 'dog') -> '3 dogs'"""
    return f"{n} {word}{'' if n == 1 else 's'}"


app.jinja_env.globals["plural"] = plural
app.jinja_env.globals["fmt_phone"] = fmt_phone


@app.route("/clients/<int:client_id>/delete", methods=["POST"])
@login_required("trainer")
def client_delete(client_id):
    """Permanently remove a client with their dogs, sessions, notes, and login."""
    check_csrf()
    client = get_client_or_404(client_id)
    db = get_db()
    # Deleting the client also deletes its dogs and sessions (ON DELETE CASCADE in
    # schema.sql), and each session's notes go with it. The login is a separate row.
    db.execute("DELETE FROM clients WHERE id = ?", (client_id,))
    if client["user_id"]:
        db.execute("DELETE FROM users WHERE id = ? AND role = 'client'", (client["user_id"],))
    db.commit()
    flash(f"{client['full_name']} was deleted.")
    return redirect(url_for("clients"))


def digits_only(text):
    return "".join(ch for ch in (text or "") if ch.isdigit())[-10:]


def duplicate_reasons(a, b):
    """Why two clients might be the same person (empty list = no reason to think so)."""
    reasons = []
    if a["phone"] and b["phone"] and len(digits_only(a["phone"])) >= 7 \
            and digits_only(a["phone"]) == digits_only(b["phone"]):
        reasons.append("same phone")
    if a["email"] and b["email"]:
        if a["email"].lower() == b["email"].lower():
            reasons.append("same email")
        elif a["email"].split("@")[0].lower() == b["email"].split("@")[0].lower():
            reasons.append("similar email")
    if a["address"] and b["address"] and \
            " ".join(a["address"].lower().split()) == " ".join(b["address"].lower().split()):
        reasons.append("same address")
    # difflib scores how alike two strings are (1.0 = identical); catches typos like Belcher/Belchr.
    # Step 12: the FIRST names must be alike too, so family members who share a last name
    # (Tina and Linda Belcher) aren't flagged, but Linda/Lynda still is.
    name_a, name_b = a["full_name"].lower(), b["full_name"].lower()
    first_a, first_b = (name_a.split() or [""])[0], (name_b.split() or [""])[0]
    if difflib.SequenceMatcher(None, name_a, name_b).ratio() >= 0.8 and \
            difflib.SequenceMatcher(None, first_a, first_b).ratio() >= 0.75:
        reasons.append("similar name")
    # Step 12: family members share a home, so "same address" on its own isn't a sign of a
    # duplicate (the Belchers all live at 12 Ocean Ave). It only adds weight to other matches.
    if reasons == ["same address"]:
        return []
    return reasons


def find_possible_duplicates(db):
    """Every client that looks like it has a duplicate, for the Clients page.
    Returns [{"client", "matches": [(other client, reasons), ...], "score"}, ...], sorted so
    the client with the MOST possible duplicates is on top (then the strongest matches).
    Compares every pair once; fine for a single trainer's client list."""
    rows = db.execute("SELECT * FROM clients ORDER BY full_name COLLATE NOCASE").fetchall()
    found = {c["id"]: {"client": c, "matches": [], "score": 0} for c in rows}
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            reasons = duplicate_reasons(a, b)
            if reasons:
                for me, other in ((a, b), (b, a)):
                    found[me["id"]]["matches"].append((other, reasons))
                    found[me["id"]]["score"] += len(reasons)
    groups = [g for g in found.values() if g["matches"]]
    for g in groups:
        g["matches"].sort(key=lambda pair: (-len(pair[1]), pair[0]["full_name"].lower()))
    groups.sort(key=lambda g: (-len(g["matches"]), -g["score"], g["client"]["full_name"].lower()))
    return groups


def load_merge_pair(db, client_id, other_id):
    """The client being merged away (source) and the one being kept (target), or 404."""
    if client_id == other_id:
        abort(404)
    source = get_client_or_404(client_id)
    target = get_client_or_404(other_id)
    dogs = lambda cid: db.execute("SELECT * FROM dogs WHERE client_id = ? ORDER BY name COLLATE NOCASE",
                                  (cid,)).fetchall()
    login = lambda c: db.execute("SELECT email FROM users WHERE id = ?",
                                 (c["user_id"],)).fetchone() if c["user_id"] else None
    return source, target, dogs(client_id), dogs(other_id), login(source), login(target)


@app.route("/clients/<int:client_id>/merge")
@login_required("trainer")
def client_merge(client_id):
    """Step 1: pick which client to merge this one into (likely duplicates listed first).
    Step 2 (?into=ID): choose what to keep, then confirm."""
    db = get_db()
    other_id = to_int(request.args.get("into"))
    if other_id is None:
        source = get_client_or_404(client_id)
        others = db.execute("SELECT * FROM clients WHERE id != ? ORDER BY full_name COLLATE NOCASE",
                            (client_id,)).fetchall()
        suggestions = [(c, r) for c in others if (r := duplicate_reasons(source, c))]
        # Step 12 (professor feedback): strongest match first, i.e. the client that matches
        # on the most things (same phone + same email + similar name beats similar name alone).
        suggestions.sort(key=lambda pair: (-len(pair[1]), pair[0]["full_name"].lower()))
        return render_template("client_merge_pick.html", client=source, others=others,
                               suggestions=suggestions)

    source, target, source_dogs, target_dogs, source_login, target_login = \
        load_merge_pair(db, client_id, other_id)
    # Suggest "same dog" when a dog's name matches (or nearly matches) one the kept client has.
    dog_guess = {}
    for d in source_dogs:
        best = max(target_dogs, default=None, key=lambda t: difflib.SequenceMatcher(
            None, d["name"].lower(), t["name"].lower()).ratio())
        if best and difflib.SequenceMatcher(None, d["name"].lower(), best["name"].lower()).ratio() >= 0.8:
            dog_guess[d["id"]] = best["id"]
    return render_template("client_merge.html", source=source, target=target,
                           source_dogs=source_dogs, target_dogs=target_dogs,
                           source_login=source_login, target_login=target_login,
                           source_counts=client_footprint(db, source["id"]),
                           target_counts=client_footprint(db, target["id"]), dog_guess=dog_guess)


@app.route("/clients/<int:client_id>/merge/<int:other_id>", methods=["POST"])
@login_required("trainer")
def client_merge_do(client_id, other_id):
    """Move everything from the source client into the target client, then remove the source."""
    check_csrf()
    db = get_db()
    source, target, source_dogs, target_dogs, source_login, target_login = \
        load_merge_pair(db, client_id, other_id)
    form = request.form

    # Contact details: each field comes from whichever client the trainer picked.
    kept = {}
    for field in ("full_name", "email", "phone", "address", "arrival_notes"):
        pick = form.get(field)
        if pick not in ("source", "target"):
            abort(400, "Choose which details to keep.")
        kept[field] = (source if pick == "source" else target)[field]

    # Logins: if both have one, only the chosen one survives.
    login_pick = form.get("login", "target")
    if source["user_id"] and target["user_id"]:
        if login_pick not in ("source", "target"):
            abort(400, "Choose which login to keep.")
        keep_user = source["user_id"] if login_pick == "source" else target["user_id"]
        drop_user = target["user_id"] if login_pick == "source" else source["user_id"]
    else:
        keep_user, drop_user = source["user_id"] or target["user_id"], None

    # Dogs: "new" moves the dog over as its own dog; a target dog's id means "same dog".
    target_dog_ids = {d["id"] for d in target_dogs}
    plan = {}
    for d in source_dogs:
        choice = form.get(f"dog_{d['id']}", "new")
        if choice != "new" and to_int(choice) not in target_dog_ids:
            abort(400, "Choose what to do with each dog.")
        plan[d["id"]] = None if choice == "new" else to_int(choice)

    if db.in_transaction:
        db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        for d in source_dogs:
            same_as = plan[d["id"]]
            if same_as is None:
                db.execute("UPDATE dogs SET client_id = ? WHERE id = ?", (target["id"], d["id"]))
            else:
                # Same dog listed twice: its sessions (and their notes) now point at the kept dog,
                # any breed/birthday the kept dog is missing is filled in, then the copy goes.
                db.execute("UPDATE sessions SET dog_id = ? WHERE dog_id = ?", (same_as, d["id"]))
                db.execute("UPDATE dogs SET breed = COALESCE(breed, ?), birth_date = COALESCE(birth_date, ?) "
                           "WHERE id = ?", (d["breed"], d["birth_date"], same_as))
                db.execute("DELETE FROM dogs WHERE id = ?", (d["id"],))
        db.execute("UPDATE sessions SET client_id = ? WHERE client_id = ?", (target["id"], source["id"]))
        # Free the source's login link and invite code before the target takes them over.
        db.execute("UPDATE clients SET user_id = NULL, invite_code = NULL WHERE id = ?", (source["id"],))
        db.execute("DELETE FROM clients WHERE id = ?", (source["id"],))
        db.execute("UPDATE clients SET full_name = ?, email = ?, phone = ?, address = ?, "
                   "arrival_notes = ?, user_id = ?, "
                   "invite_code = CASE WHEN ? IS NULL THEN invite_code END WHERE id = ?",
                   (kept["full_name"], kept["email"], kept["phone"], kept["address"],
                    kept["arrival_notes"], keep_user, keep_user, target["id"]))
        if drop_user:
            db.execute("DELETE FROM users WHERE id = ? AND role = 'client'", (drop_user,))
        if keep_user:   # the login's display name follows the kept client name
            db.execute("UPDATE users SET full_name = ? WHERE id = ?", (kept["full_name"], keep_user))
        db.commit()
    except Exception:
        db.rollback()
        raise

    moved = sum(1 for v in plan.values() if v is None)
    combined = len(plan) - moved
    parts = [f"{source['full_name']} was merged into {kept['full_name']}"]
    if moved:
        parts.append(f"{plural(moved, 'dog')} moved")
    if combined:
        parts.append(f"{plural(combined, 'duplicate dog')} combined")
    flash(", ".join(parts) + ".")
    return redirect(url_for("client_detail", client_id=target["id"]))


# ---- client accounts ------------------------------------------------------------
@app.route("/clients/<int:client_id>/invite", methods=["POST"])
@login_required("trainer")
def client_invite(client_id):
    """Trainer creates (or replaces) the one-time invite code for a client."""
    check_csrf()
    client = get_client_or_404(client_id)
    if client["user_id"]:
        flash("This client already has an account.")
        return redirect(url_for("client_detail", client_id=client_id))

    db = get_db()
    for _ in range(5):  # the unique index makes a repeat code fail; just try again
        try:
            db.execute("UPDATE clients SET invite_code = ? WHERE id = ?",
                       (make_invite_code(), client_id))
            db.commit()
            break
        except sqlite3.IntegrityError:
            db.rollback()
    flash("Invite code created.")
    return redirect(url_for("client_detail", client_id=client_id))


@app.route("/clients/<int:client_id>/reset-code", methods=["POST"])
@login_required("trainer")
def client_reset_code(client_id):
    """A registered client forgot their password: the trainer makes a one-time reset code.
    It lives in the same invite_code column, but /register only accepts codes for clients
    WITHOUT a login and /reset only accepts codes for clients WITH one, so they can't mix."""
    check_csrf()
    client = get_client_or_404(client_id)
    if not client["user_id"]:
        flash("This client hasn't registered yet. Give them an invite code instead.")
        return redirect(url_for("client_detail", client_id=client_id))
    db = get_db()
    for _ in range(5):  # the unique index makes a repeat code fail; just try again
        try:
            db.execute("UPDATE clients SET invite_code = ? WHERE id = ?",
                       (make_invite_code(), client_id))
            db.commit()
            break
        except sqlite3.IntegrityError:
            db.rollback()
    flash("Reset code created. Give it to the client so they can set a new password.")
    return redirect(url_for("client_detail", client_id=client_id))


@app.route("/reset", methods=["GET", "POST"])
def reset_password():
    """A registered client sets a new password using the reset code from their trainer."""
    form = {"code": request.args.get("code", "")}
    errors = []
    if request.method == "POST":
        form["code"] = request.form.get("code", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if not csrf_ok():
            errors.append("Session expired. Please try again.")
        elif len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        elif password != confirm:
            errors.append("The two passwords don't match.")

        if not errors:
            db = get_db()
            code = normalize_invite_code(form["code"])
            row = db.execute(
                "SELECT c.id, u.id AS user_id, u.email FROM clients c JOIN users u ON u.id = c.user_id "
                "WHERE c.invite_code = ? AND u.role = 'client'", (code,)).fetchone() if code else None
            if row is None:
                errors.append("That reset code isn't valid or has already been used.")
            else:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                           (generate_password_hash(password), row["user_id"]))
                db.execute("UPDATE clients SET invite_code = NULL WHERE id = ?", (row["id"],))  # one use only
                db.commit()
                flash(f"Password updated. Log in with {row['email']}.")
                return redirect(url_for("login"))
    return render_template("reset.html", form=form, errors=errors)


def find_invite(db, raw_code):
    """The client an unused invite code belongs to, or None. A code only works for a
    client who doesn't have a login yet (reset codes for registered clients don't count)."""
    code = normalize_invite_code(raw_code or "")
    if not code:
        return None
    return db.execute("SELECT id, full_name, email FROM clients "
                      "WHERE invite_code = ? AND user_id IS NULL", (code,)).fetchone()


@app.route("/register", methods=["GET", "POST"])
def register():
    """A client creates their login using the code their trainer gave them.
    Step 12 (professor feedback) splits this into two screens:
      1. Enter the invite code. Nothing else is asked until the code checks out.
      2. Welcome by name, with the email the trainer has on file already filled in
         (change it only if you want a different login), then password + confirm."""
    db = get_db()
    form = {"invite_code": request.args.get("code", "").strip(), "email": ""}
    errors = []
    client = None      # set once the code checks out; that switches the page to screen 2

    if request.method == "POST":
        step = request.form.get("step", "account")
        form["invite_code"] = request.form.get("invite_code", "").strip()

        if not csrf_ok():
            errors.append("Session expired. Please try again.")
        else:
            client = find_invite(db, form["invite_code"])
            if client is None:
                # Same message whether the code is wrong or already used.
                errors.append("That invite code isn't valid or has already been used.")

        if client is not None and step == "code":
            # Screen 1 passed: show screen 2 with their email filled in.
            form["invite_code"] = normalize_invite_code(form["invite_code"])
            form["email"] = (client["email"] or "").lower()
        elif client is not None:
            # Screen 2: create the account.
            form["invite_code"] = normalize_invite_code(form["invite_code"])
            form["email"] = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")
            if "@" not in form["email"] or len(form["email"]) > 255:
                errors.append("Please enter a valid email address.")
            if len(password) < 8:
                errors.append("Password must be at least 8 characters.")
            elif password != confirm:
                errors.append("The two passwords don't match.")
            if not errors and db.execute("SELECT 1 FROM users WHERE lower(email) = ?",
                                         (form["email"],)).fetchone():
                errors.append("That email is already registered. Try logging in instead.")
            if not errors:
                try:
                    # Role is always 'client' here, never taken from the form.
                    cur = db.execute(
                        "INSERT INTO users (email, password_hash, role, full_name) "
                        "VALUES (?, ?, 'client', ?)",
                        (form["email"], generate_password_hash(password), client["full_name"]))
                    # Link the new login to the client record and burn the code.
                    db.execute("UPDATE clients SET user_id = ?, invite_code = NULL "
                               "WHERE id = ?", (cur.lastrowid, client["id"]))
                    db.commit()
                except sqlite3.IntegrityError:
                    db.rollback()
                    errors.append("That email is already registered. Try logging in instead.")
                else:
                    flash("Account created. You can log in now.")
                    return redirect(url_for("login"))

    return render_template("register.html", form=form, errors=errors, client=client,
                           on_file=(client["email"] or "").lower() if client else "")


@app.route("/portal")
@login_required("client")
def client_home():
    """The client's own home page. Every query here is limited to THEIR records."""
    db = get_db()
    client = get_my_client(db)

    sessions = db.execute(
        """SELECT s.id, s.starts_at, s.status, d.name AS dog, t.name AS type
             FROM sessions s
        LEFT JOIN dogs d ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.client_id = ?
              AND s.status IN ('requested', 'confirmed', 'declined')
              AND s.starts_at >= datetime('now', 'localtime')
         ORDER BY s.starts_at""", (client["id"],)).fetchall()
    dogs = db.execute("SELECT * FROM dogs WHERE client_id = ? "
                      "ORDER BY name COLLATE NOCASE", (client["id"],)).fetchall()
    return render_template("client_home.html", client=client, sessions=sessions,
                           dogs=dogs, contact=get_trainer_contact(db))


@app.route("/book", methods=["GET", "POST"])
@login_required("client")
def book():
    """Client picks an appointment type, a day, and a time, then sends a REQUEST.
    The page builds up step by step: what you pick first decides what appears next
    (the type decides the length, and the length decides which times fit)."""
    db = get_db()
    client = get_my_client(db)
    types = load_appointment_types(db)
    type_by_id = {t["id"]: t for t in types}
    dogs = db.execute("SELECT id, name FROM dogs WHERE client_id = ? "
                      "ORDER BY name COLLATE NOCASE", (client["id"],)).fetchall()

    errors = []
    form = {"slot": "", "dog_id": "", "note": ""}
    type_arg = request.args.get("type", "")     # picking a type/day just reloads the page (GET)
    date_arg = request.args.get("date", "")

    if request.method == "POST":
        check_csrf()
        form = {"slot": request.form.get("slot", ""),
                "dog_id": request.form.get("dog_id", ""),
                "note": request.form.get("note", "").strip()}
        type_arg = request.form.get("type_id", "")
        date_arg = form["slot"][:10]            # so a failed submit re-opens the same day

        appt_type = type_by_id.get(to_int(type_arg))
        if appt_type is None:
            errors.append("Choose an appointment type.")

        # --- check the simple fields first ---
        dog_id = None
        if dogs:
            dog_id = to_int(form["dog_id"])
            dog_names = {d["id"]: d["name"] for d in dogs}   # only THIS client's dogs
            if dog_id not in dog_names:
                errors.append("Choose which dog this session is for.")
            elif appt_type and dog_id not in [d["id"] for d in dogs_allowed_for_type(db, dogs, appt_type)]:
                errors.append(f"{dog_names[dog_id]} has already booked a {appt_type['name']}. "
                              "It can only be booked once per dog.")
        if len(form["note"]) > 500:
            errors.append("Your note is too long (500 characters max).")
        if not form["slot"]:
            errors.append("Pick a time for your session.")

        if not errors:
            # Lock the database for writing so two people can't grab the same
            # slot at the same moment, then re-check everything on the server.
            # (Never trust the form: the page is just a convenience.)
            if db.in_transaction:
                db.commit()
            db.execute("BEGIN IMMEDIATE")

            waiting = db.execute(
                "SELECT COUNT(*) FROM sessions WHERE client_id = ? "
                "AND status = 'requested' AND ends_at > ?",
                (client["id"], datetime.now().strftime(DT_FORMAT))).fetchone()[0]
            repeat = bool(appt_type["once_per_dog"] and dog_id and db.execute(
                "SELECT 1 FROM sessions WHERE dog_id = ? AND type_id = ? "
                "AND status IN ('requested', 'confirmed', 'completed')",
                (dog_id, appt_type["id"])).fetchone())
            match = None
            for day in get_open_slots(db, appt_type["minutes"]):
                for slot in day["slots"]:
                    if slot["value"] == form["slot"] and not slot["taken"]:
                        match = (day["label"], slot)

            if waiting >= MAX_OPEN_REQUESTS:
                db.rollback()
                errors.append(f"You already have {MAX_OPEN_REQUESTS} requests waiting for a "
                              "response. Please wait for your trainer to reply before "
                              "requesting more.")
            elif repeat:
                db.rollback()
                errors.append(f"That dog has already booked a {appt_type['name']}. "
                              "It can only be booked once per dog.")
            elif match is None:
                db.rollback()
                errors.append("Sorry, that time isn't available any more. Please pick another.")
            else:
                label, slot = match
                db.execute(
                    "INSERT INTO sessions (client_id, dog_id, type_id, starts_at, ends_at, "
                    "status, request_note) VALUES (?, ?, ?, ?, ?, 'requested', ?)",
                    (client["id"], dog_id, appt_type["id"], slot["start"].strftime(DT_FORMAT),
                     slot["end"].strftime(DT_FORMAT), form["note"] or None))
                db.commit()
                flash(f"Request sent: {appt_type['name']} on {label}, {slot['time_label']}. "
                      "Your trainer will confirm it.")
                return redirect(url_for("client_home"))

    # ---- build what the page shows, based on what's been picked so far ----
    selected_type = type_by_id.get(to_int(type_arg))
    days, selected_day, usable_dogs = [], None, list(dogs)
    if selected_type:
        usable_dogs = dogs_allowed_for_type(db, dogs, selected_type)
        for day in get_open_slots(db, selected_type["minutes"]):
            open_slots = [s for s in day["slots"] if not s["taken"]]
            if open_slots:                       # only days with something to pick
                days.append({"iso": day["iso"], "label": day["label"], "slots": open_slots})
        selected_day = next((d for d in days if d["iso"] == date_arg), days[0] if days else None)
    if len(usable_dogs) == 1 and not form["dog_id"]:
        form["dog_id"] = str(usable_dogs[0]["id"])

    return render_template(
        "book.html", types=types, selected_type=selected_type, days=days,
        selected_day=selected_day, dogs=usable_dogs, has_dogs=bool(dogs),
        blocked_by_rule=bool(selected_type and dogs and not usable_dogs),
        form=form, errors=errors, days_ahead=BOOKING_DAYS_AHEAD, client=client)


# ---- request decisions: trainer accepts/declines, client cancels -------------------
# A session moves through these statuses (this step builds the arrows marked *):
#   requested --*accept--> confirmed        requested --*decline--> declined
#   requested --*client cancels--> cancelled
# Every change is a single UPDATE ... WHERE status = 'requested', so if the client and
# the trainer act at the same moment, only the FIRST one succeeds and the other is told why.

def already_handled_message(status):
    """What to tell someone whose action arrived after the request had already changed."""
    return {
        "cancelled": "The client already cancelled this request.",
        "confirmed": "That request is already confirmed.",
        "declined": "That request was already declined.",
    }.get(status, "That request can no longer be changed.")


def session_summary(db, session_id):
    return db.execute(
        """SELECT s.id, s.status, s.starts_at, s.ends_at, c.full_name AS client, t.name AS type
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.id = ?""", (session_id,)).fetchone()


def back_after_answer():
    """Where to go after Accept/Decline: back to the calendar day page if that's where
    the trainer clicked (the form sends back_day=YYYY-MM-DD), otherwise the Dashboard.
    Only a real date is accepted, so the form can't redirect to some other website."""
    try:
        day = date.fromisoformat(request.form.get("back_day", ""))
    except ValueError:
        return redirect(url_for("dashboard"))
    return redirect(url_for("calendar_day", day_str=day.isoformat()))


def describe(row):
    """'Andy Smith - Basic Manners Lesson on Fri Oct 9, 3:00 PM'"""
    kind = f" - {row['type']}" if row["type"] else ""
    return f"{row['client']}{kind} on {fmt_datetime(row['starts_at'])}"


@app.route("/sessions/<int:session_id>/accept", methods=["POST"])
@login_required("trainer")
def session_accept(session_id):
    check_csrf()
    db = get_db()
    if db.in_transaction:
        db.commit()
    db.execute("BEGIN IMMEDIATE")   # lock, so two accepts can't both pass the clash check
    row = session_summary(db, session_id)
    if row is None:
        db.rollback()
        abort(404)

    if row["status"] != "requested":
        db.rollback()
        flash(already_handled_message(row["status"]))
    elif row["starts_at"] <= datetime.now().strftime(DT_FORMAT):
        db.rollback()
        flash("That request is for a time that has already passed. You can decline it.")
    elif db.execute(
            "SELECT 1 FROM sessions WHERE status IN ('confirmed', 'completed') AND id != ? "
            "AND starts_at < ? AND ends_at > ?",
            (session_id, row["ends_at"], row["starts_at"])).fetchone():
        db.rollback()
        flash("That time overlaps a session you've already confirmed, so it wasn't accepted. "
              "Decline it, or ask the client to pick another time.")
    else:
        db.execute("UPDATE sessions SET status = 'confirmed' WHERE id = ?", (session_id,))
        db.commit()
        flash(f"Confirmed: {describe(row)}.")
    return back_after_answer()


@app.route("/sessions/<int:session_id>/decline", methods=["POST"])
@login_required("trainer")
def session_decline(session_id):
    check_csrf()
    db = get_db()
    cur = db.execute("UPDATE sessions SET status = 'declined' "
                     "WHERE id = ? AND status = 'requested'", (session_id,))
    db.commit()
    row = session_summary(db, session_id)
    if row is None:
        abort(404)
    if cur.rowcount == 1:
        flash(f"Declined: {describe(row)}.")
    else:
        flash(already_handled_message(row["status"]))
    return back_after_answer()


@app.route("/sessions/<int:session_id>/cancel", methods=["POST"])
@login_required("client")
def session_cancel(session_id):
    """A client withdraws their OWN request. Only requests can be cancelled here;
    once the trainer has confirmed, changing it means contacting the trainer."""
    check_csrf()
    db = get_db()
    client = get_my_client(db)
    # Matching client_id means a client can only ever touch their own sessions.
    cur = db.execute("UPDATE sessions SET status = 'cancelled' "
                     "WHERE id = ? AND client_id = ? AND status = 'requested'",
                     (session_id, client["id"]))
    db.commit()
    if cur.rowcount == 1:
        flash("Your request was cancelled.")
    else:
        row = db.execute("SELECT status FROM sessions WHERE id = ? AND client_id = ?",
                         (session_id, client["id"])).fetchone()
        if row is None:
            abort(404)    # doesn't exist, or belongs to someone else: same answer either way
        if row["status"] == "confirmed":
            flash("Your trainer has already confirmed this appointment. "
                  "Please contact them if you need to change it.")
        elif row["status"] == "cancelled":
            flash("That request was already cancelled.")
        else:
            flash("That request can't be cancelled.")
    return redirect(url_for("client_home"))


# ---- session notes: what happened in each session, and each dog's history ----------
# Notes are for the TRAINER only; clients never see them. Each session has at most one
# notes row (the unique index in schema.sql), which is updated in place on every save.
# Saving notes on a confirmed session that has already started also marks it 'completed':
#   confirmed --*notes saved after it starts--> completed

def split_categories(text):
    """'Recall,Jumping' -> ['Recall', 'Jumping']"""
    return [c for c in (text or "").split(",") if c]


app.jinja_env.filters["categories"] = split_categories


def validate_notes(form):
    """Clean up the submitted notes form. Returns (values, list_of_errors).
    Only categories from NOTE_CATEGORIES are kept, in that list's order."""
    picked = set(form.getlist("categories"))
    values = {"categories": [c for c in NOTE_CATEGORIES if c in picked],
              "notes": form.get("notes", "").strip()}
    errors = []
    if not values["notes"] and not values["categories"]:
        errors.append("Write a note or tick at least one thing you worked on.")
    if len(values["notes"]) > NOTES_MAX_LENGTH:
        errors.append(f"Notes are too long ({NOTES_MAX_LENGTH} characters max).")
    return values, errors


def get_session_or_404(db, session_id):
    row = db.execute(
        """SELECT s.*, c.full_name AS client, d.name AS dog, d.breed AS breed,
                  t.name AS type, c.address, c.arrival_notes, c.phone AS client_phone
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
            WHERE s.id = ?""", (session_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@app.route("/sessions/<int:session_id>", methods=["GET", "POST"])
@login_required("trainer")
def session_detail(session_id):
    db = get_db()
    s = get_session_or_404(db, session_id)
    note = db.execute("SELECT * FROM session_notes WHERE session_id = ?",
                      (session_id,)).fetchone()
    # Notes only make sense for a session that is actually happening.
    can_note = s["status"] in ("confirmed", "completed")
    started = s["starts_at"] <= datetime.now().strftime(DT_FORMAT)
    form = {"categories": split_categories(note["categories"]) if note else [],
            "notes": note["notes"] or "" if note else ""}
    errors = []

    if request.method == "POST":
        check_csrf()
        if not can_note:
            abort(400, "Notes can only be added to confirmed sessions.")
        form, errors = validate_notes(request.form)
        if not errors:
            db.execute(
                "INSERT INTO session_notes (session_id, categories, notes) VALUES (?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "categories = excluded.categories, notes = excluded.notes",
                (session_id, ",".join(form["categories"]), form["notes"] or None))
            message = "Notes saved."
            if s["status"] == "confirmed" and started:
                db.execute("UPDATE sessions SET status = 'completed' "
                           "WHERE id = ? AND status = 'confirmed'", (session_id,))
                message = "Notes saved. Session marked completed."
            db.commit()
            flash(message)
            return redirect(url_for("session_detail", session_id=session_id))

    return render_template("session_detail.html", s=s, note=note, form=form,
                           errors=errors, can_note=can_note, started=started,
                           categories=NOTE_CATEGORIES)


@app.route("/clients/<int:client_id>/dogs/<int:dog_id>/history")
@login_required("trainer")
def dog_history(client_id, dog_id):
    """Every confirmed or completed session for one dog, newest first, with its notes."""
    client = get_client_or_404(client_id)
    dog = get_dog_or_404(client_id, dog_id)
    db = get_db()
    sessions = db.execute(
        """SELECT s.id, s.starts_at, s.status, t.name AS type,
                  n.categories, n.notes, n.id IS NOT NULL AS has_notes
             FROM sessions s
        LEFT JOIN appointment_types t ON t.id = s.type_id
        LEFT JOIN session_notes n ON n.session_id = s.id
            WHERE s.dog_id = ? AND s.status IN ('confirmed', 'completed')
         ORDER BY s.starts_at DESC""", (dog_id,)).fetchall()
    now = datetime.now().strftime(DT_FORMAT)
    past = [s for s in sessions if s["starts_at"] <= now]
    upcoming = [s for s in sessions if s["starts_at"] > now][::-1]   # soonest first

    # How often each category came up, most common first (ties keep the list order).
    tally = {}
    for s in past:
        for c in split_categories(s["categories"]):
            tally[c] = tally.get(c, 0) + 1
    focus = sorted(tally.items(), key=lambda item: (-item[1], NOTE_CATEGORIES.index(item[0])))
    return render_template("dog_history.html", client=client, dog=dog, past=past,
                           upcoming=upcoming, focus=focus)


# ---- calendar: month view + changes to individual days -----------------------
DAY_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_day_or_404(day_str):
    """'2026-10-12' -> a date. Anything that isn't a real date in that exact format is a 404."""
    if not DAY_PATTERN.fullmatch(day_str):
        abort(404)
    try:
        return date.fromisoformat(day_str)
    except ValueError:      # e.g. 2026-02-30
        abort(404)


def pretty_day(day):
    return f"{day.strftime('%a %b')} {day.day}"


def editable_or_redirect(day):
    """Past days are read-only. Returns a redirect if this day can't be changed, else None."""
    if day < date.today():
        flash("Past days can't be changed.")
        return redirect(url_for("calendar_day", day_str=day.isoformat()))
    return None


def count_booked(db, day):
    """Requested + confirmed sessions on a date."""
    return db.execute(
        "SELECT COUNT(*) FROM sessions WHERE date(starts_at) = ? "
        "AND status IN ('requested', 'confirmed', 'completed')", (day.isoformat(),)).fetchone()[0]


def validate_custom_window(form, existing):
    """Check a custom-hours window for one date. Returns (values, clean_or_None, errors)."""
    values = {"start_time": form.get("start_time", "").strip(),
              "end_time": form.get("end_time", "").strip()}
    errors = []
    start = end = None
    try:
        start = datetime.strptime(values["start_time"], "%H:%M")
    except ValueError:
        errors.append("Enter a valid start time.")
    try:
        end = datetime.strptime(values["end_time"], "%H:%M")
    except ValueError:
        errors.append("Enter a valid end time.")
    if start and end and end <= start:
        errors.append("End time must be after the start time.")

    if not errors:
        start_s, end_s = start.strftime("%H:%M"), end.strftime("%H:%M")
        for row in existing:
            if start_s < row["end_time"] and end_s > row["start_time"]:
                errors.append("That overlaps an existing window "
                              f"({fmt_hm(row['start_time'])} - {fmt_hm(row['end_time'])}).")
                break
        if not errors:
            return values, (start_s, end_s), errors
    return values, None, errors


@app.route("/calendar")
@login_required("trainer")
def calendar_view():
    """Month grid showing what's actually open (and booked) on every date."""
    today = date.today()
    try:
        year, month = (int(part) for part in request.args.get("month", "").split("-"))
        first = date(year, month, 1)
    except ValueError:      # missing, garbled, or out of range: show the current month
        first = today.replace(day=1)

    weeks = calendar.Calendar(CALENDAR_FIRST_WEEKDAY).monthdatescalendar(first.year, first.month)
    range_start, range_end = weeks[0][0], weeks[-1][-1]

    db = get_db()
    weekly = load_weekly(db)
    overrides = load_overrides(db, range_start, range_end)

    # Count requested/confirmed sessions per date in ONE query for the whole grid.
    counts = {}
    for r in db.execute(
            # A completed session still counts as a booked ("confirmed") one on the grid.
            "SELECT date(starts_at) AS day, "
            "CASE status WHEN 'completed' THEN 'confirmed' ELSE status END AS status, "
            "COUNT(*) AS n FROM sessions "
            "WHERE date(starts_at) BETWEEN ? AND ? "
            "AND status IN ('requested', 'confirmed', 'completed') "
            "GROUP BY 1, 2",
            (range_start.isoformat(), range_end.isoformat())):
        counts.setdefault(r["day"], {})[r["status"]] = r["n"]

    grid = []
    for week in weeks:
        row = []
        for d in week:
            mode, windows = day_availability(d, weekly, overrides)
            c = counts.get(d.isoformat(), {})
            row.append({"iso": d.isoformat(), "num": d.day, "dow": d.strftime("%a"), "in_month": d.month == first.month,
                        "today": d == today, "past": d < today, "mode": mode,
                        "windows": windows, "confirmed": c.get("confirmed", 0),
                        "requested": c.get("requested", 0)})
        grid.append(row)

    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    headers = names[CALENDAR_FIRST_WEEKDAY:] + names[:CALENDAR_FIRST_WEEKDAY]
    prev_month = (first - timedelta(days=1)).replace(day=1)
    next_month = (first + timedelta(days=32)).replace(day=1)
    return render_template("calendar.html", grid=grid, headers=headers,
                           title=first.strftime("%B %Y"),
                           prev_month=prev_month.strftime("%Y-%m"),
                           next_month=next_month.strftime("%Y-%m"))


def render_day_page(day, form=None, errors=None):
    db = get_db()
    iso = day.isoformat()
    mode, windows = day_availability(day, load_weekly(db), load_overrides(db, day, day))
    # Custom windows need their ids so each one gets its own Remove button.
    custom_rows = db.execute(
        "SELECT id, start_time, end_time FROM day_override_windows WHERE day = ? "
        "ORDER BY start_time", (iso,)).fetchall() if mode == "custom" else []
    sessions = db.execute(
        """SELECT s.id, s.starts_at, s.ends_at, s.status, c.full_name AS client, d.name AS dog,
                  t.name AS type, n.id IS NOT NULL AS has_notes, c.address
             FROM sessions s
             JOIN clients c ON c.id = s.client_id
        LEFT JOIN dogs d    ON d.id = s.dog_id
        LEFT JOIN appointment_types t ON t.id = s.type_id
        LEFT JOIN session_notes n ON n.session_id = s.id
            WHERE date(s.starts_at) = ? AND s.status IN ('requested', 'confirmed', 'completed')
         ORDER BY s.starts_at""", (iso,)).fetchall()
    now = datetime.now().strftime(DT_FORMAT)
    return render_template(
        "calendar_day.html", day=day, iso=iso, pretty=pretty_day(day),
        heading=f"{day.strftime('%A, %B')} {day.day}, {day.year}",
        weekday_name=day.strftime("%A"), month_param=day.strftime("%Y-%m"),
        mode=mode, windows=windows, custom_rows=custom_rows, sessions=sessions, now=now,
        editable=day >= date.today(),
        form=form or {"start_time": "09:00", "end_time": "17:00"}, errors=errors or [])


@app.route("/calendar/<day_str>")
@login_required("trainer")
def calendar_day(day_str):
    return render_day_page(parse_day_or_404(day_str))


@app.route("/calendar/<day_str>/close", methods=["POST"])
@login_required("trainer")
def calendar_close(day_str):
    check_csrf()
    day = parse_day_or_404(day_str)
    blocked = editable_or_redirect(day)
    if blocked:
        return blocked
    db = get_db()
    iso = day.isoformat()
    db.execute("DELETE FROM day_override_windows WHERE day = ?", (iso,))
    db.execute("INSERT OR REPLACE INTO day_overrides (day, mode) VALUES (?, 'closed')", (iso,))
    db.commit()
    message = f"{pretty_day(day)} is now closed."
    booked = count_booked(db, day)
    if booked:
        # Closing a day only affects NEW requests; it never cancels anything.
        message += f" Note: {booked} session(s) already booked that day were not changed."
    flash(message)
    return redirect(url_for("calendar_day", day_str=iso))


@app.route("/calendar/<day_str>/customize", methods=["POST"])
@login_required("trainer")
def calendar_customize(day_str):
    """Switch one date to its own hours, starting from a copy of the weekly hours."""
    check_csrf()
    day = parse_day_or_404(day_str)
    blocked = editable_or_redirect(day)
    if blocked:
        return blocked
    db = get_db()
    iso = day.isoformat()
    current = db.execute("SELECT mode FROM day_overrides WHERE day = ?", (iso,)).fetchone()
    if current is None or current["mode"] != "custom":
        db.execute("DELETE FROM day_override_windows WHERE day = ?", (iso,))
        db.execute("INSERT OR REPLACE INTO day_overrides (day, mode) VALUES (?, 'custom')", (iso,))
        for start, end in load_weekly(db)[(day.weekday() + 1) % 7]:
            db.execute("INSERT INTO day_override_windows (day, start_time, end_time) "
                       "VALUES (?, ?, ?)", (iso, start, end))
        db.commit()
        flash(f"{pretty_day(day)} now has its own hours, starting from your weekly "
              "schedule. Your weekly schedule itself isn't changed.")
    return redirect(url_for("calendar_day", day_str=iso))


@app.route("/calendar/<day_str>/windows", methods=["POST"])
@login_required("trainer")
def calendar_window_add(day_str):
    check_csrf()
    day = parse_day_or_404(day_str)
    blocked = editable_or_redirect(day)
    if blocked:
        return blocked
    db = get_db()
    iso = day.isoformat()
    row = db.execute("SELECT mode FROM day_overrides WHERE day = ?", (iso,)).fetchone()
    if row is None or row["mode"] != "custom":
        flash("Choose \"Customize hours\" for this day first.")
        return redirect(url_for("calendar_day", day_str=iso))

    existing = db.execute("SELECT start_time, end_time FROM day_override_windows "
                          "WHERE day = ?", (iso,)).fetchall()
    form, clean, errors = validate_custom_window(request.form, existing)
    if errors:
        return render_day_page(day, form=form, errors=errors)
    db.execute("INSERT INTO day_override_windows (day, start_time, end_time) VALUES (?, ?, ?)",
               (iso, clean[0], clean[1]))
    db.commit()
    flash(f"Added {fmt_hm(clean[0])} - {fmt_hm(clean[1])} on {pretty_day(day)}.")
    return redirect(url_for("calendar_day", day_str=iso))


@app.route("/calendar/<day_str>/windows/<int:window_id>/delete", methods=["POST"])
@login_required("trainer")
def calendar_window_delete(day_str, window_id):
    check_csrf()
    day = parse_day_or_404(day_str)
    blocked = editable_or_redirect(day)
    if blocked:
        return blocked
    db = get_db()
    # Match the date too, so a window can only be removed through its own day's page.
    cur = db.execute("DELETE FROM day_override_windows WHERE id = ? AND day = ?",
                     (window_id, day.isoformat()))
    db.commit()
    if cur.rowcount == 0:
        abort(404)
    flash("Window removed.")
    return redirect(url_for("calendar_day", day_str=day.isoformat()))


@app.route("/calendar/<day_str>/reset", methods=["POST"])
@login_required("trainer")
def calendar_reset(day_str):
    """Drop all changes for this date so it follows the weekly schedule again."""
    check_csrf()
    day = parse_day_or_404(day_str)
    blocked = editable_or_redirect(day)
    if blocked:
        return blocked
    db = get_db()
    iso = day.isoformat()
    db.execute("DELETE FROM day_override_windows WHERE day = ?", (iso,))
    db.execute("DELETE FROM day_overrides WHERE day = ?", (iso,))
    db.commit()
    flash(f"{pretty_day(day)} is back on your weekly schedule.")
    return redirect(url_for("calendar_day", day_str=iso))


# ---- friendly error pages -----------------------------------------------------
# Without this, a wrong link or an expired form shows a bare white browser-style page
# with no navigation. This shows a branded page with a button back to the right home page.
FRIENDLY_ERRORS = {
    400: ("That didn't go through", "Your session may have expired. Please go back, refresh the page, and try again."),
    403: ("You don't have access to that page", "If you think that's a mistake, please contact your trainer."),
    404: ("We couldn't find that page", "The link may be old, or the page may have been removed."),
    405: ("That page can't be opened that way", "Please use the buttons inside BarkBooked instead of typing the address."),
}


@app.errorhandler(HTTPException)   # catches every standard error: 400, 403, 404, 405, 500...
def show_error_page(err):
    code = err.code or 500
    title, message = FRIENDLY_ERRORS.get(code, ("Something went wrong",
                                                "That's on our end. Please try again in a moment."))
    user = session.get("user")
    if user is None:
        home_url, home_label = url_for("login"), "Go to log in"
    elif user["role"] == "trainer":
        home_url, home_label = url_for("dashboard"), "Back to your dashboard"
    else:
        home_url, home_label = url_for("client_home"), "Back to my sessions"
    return render_template("error.html", code=code, title=title, message=message,
                           home_url=home_url, home_label=home_label), code


if __name__ == "__main__":
    app.run(debug=True)
