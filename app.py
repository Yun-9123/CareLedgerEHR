"""CareLedger EHR: a lightweight Flask and SQLite coursework demo."""
import logging
import os
import re
import secrets
import smtplib
import ssl
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "instance"
UPLOADS = DATA / "uploads"
PROFILE_UPLOADS = DATA / "doctor-photos"
DB_FILE = DATA / "ehr.sqlite3"
PATIENT_DB_FILE = DATA / "patients.sqlite3"
ALLOWED_IMAGES = {"png", "jpg", "jpeg", "gif", "webp"}
load_dotenv(ROOT / ".env")
DATA.mkdir(exist_ok=True)
UPLOADS.mkdir(exist_ok=True)
PROFILE_UPLOADS.mkdir(exist_ok=True)

app = Flask(__name__)


class ResetTokenLogFilter(logging.Filter):
    token_path = re.compile(r"(/reset/)[A-Za-z0-9_-]+")

    def filter(self, record):
        def redact(value):
            return self.token_path.sub(r"\1[redacted]", value) if isinstance(value, str) else value

        record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(value) for value in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact(value) for key, value in record.args.items()}
        return True


reset_token_log_filter = ResetTokenLogFilter()
app.logger.addFilter(reset_token_log_filter)
logging.getLogger("werkzeug").addFilter(reset_token_log_filter)


def load_secret_key():
    secret_key = os.environ.get("SECRET_KEY")
    if (
        secret_key is None
        or not secret_key.strip()
        or secret_key.strip() == "local-demo-change-this-key"
    ):
        raise RuntimeError(
            "Invalid SECRET_KEY configuration: set a non-empty, secure value in the "
            "local .env file or deployment environment."
        )
    return secret_key


app.config.update(
    SECRET_KEY=load_secret_key(),
    PUBLIC_BASE_URL=(os.environ.get("APP_BASE_URL") or "http://127.0.0.1:5000").rstrip("/"),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


@contextmanager
def database():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def patient_database():
    conn = sqlite3.connect(PATIENT_DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


PATIENT_COLUMNS = (
    "id", "doctor_id", "first_name", "last_name", "dob", "sex", "email", "phone",
    "address", "town_city", "country", "blood_type", "weight", "height", "medical_history", "medications",
    "allergies", "immunization_status", "lab_results", "radiology_image", "vital_bp",
    "vital_pulse", "vital_temperature", "notes", "insurance_provider", "insurance_id",
    "consent", "created_at", "updated_at",
)


def migrate_patient_data():
    """Copy existing patient records out of the combined auth database."""
    with database() as source:
        found = source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='patients'").fetchone()
        if not found:
            return
        source_columns = {row[1] for row in source.execute("PRAGMA table_info(patients)")}
        rows = source.execute("SELECT * FROM patients").fetchall()
        if rows:
            marks = ",".join(["?"] * len(PATIENT_COLUMNS))
            columns = ",".join(PATIENT_COLUMNS)
            with patient_database() as target:
                target.executemany(
                    f"INSERT OR REPLACE INTO patients({columns}) VALUES({marks})",
                    [tuple(row[name] if name in source_columns else "" for name in PATIENT_COLUMNS)
                     for row in rows],
                )
                copied_ids = {row[0] for row in target.execute("SELECT id FROM patients")}
                if not all(row["id"] in copied_ids for row in rows):
                    raise RuntimeError("Patient database migration did not copy every record.")
        source.execute("DROP TABLE patients")


def init_db():
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            specialty TEXT NOT NULL,
            practice_region TEXT NOT NULL DEFAULT '',
            qualifications TEXT NOT NULL DEFAULT '',
            profile_image TEXT NOT NULL DEFAULT '',
            verified INTEGER NOT NULL DEFAULT 0,
            verify_token TEXT,
            verification_code TEXT,
            verification_expires TEXT,
            reset_token TEXT,
            reset_expires TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        cols = {row[1] for row in db.execute("PRAGMA table_info(doctors)")}
        for name in ("verification_code", "verification_expires", "practice_region", "qualifications", "profile_image"):
            if name not in cols:
                db.execute(f"ALTER TABLE doctors ADD COLUMN {name} TEXT")
        db.execute("UPDATE doctors SET practice_region='' WHERE practice_region IS NULL")
        db.execute("UPDATE doctors SET qualifications='' WHERE qualifications IS NULL")
        db.execute("UPDATE doctors SET profile_image='' WHERE profile_image IS NULL")
    with patient_database() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            first_name TEXT NOT NULL, last_name TEXT NOT NULL, dob TEXT NOT NULL,
            sex TEXT NOT NULL, email TEXT DEFAULT '', phone TEXT DEFAULT '', address TEXT DEFAULT '',
            town_city TEXT DEFAULT '', country TEXT DEFAULT '', blood_type TEXT DEFAULT '', weight REAL, height REAL,
            medical_history TEXT DEFAULT '', medications TEXT DEFAULT '', allergies TEXT DEFAULT '',
            immunization_status TEXT DEFAULT '', lab_results TEXT DEFAULT '', radiology_image TEXT DEFAULT '',
            vital_bp TEXT DEFAULT '', vital_pulse INTEGER, vital_temperature REAL,
            notes TEXT DEFAULT '', insurance_provider TEXT DEFAULT '', insurance_id TEXT DEFAULT '',
            consent INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS patients_doctor_name ON patients(doctor_id,last_name,first_name);
        """)
        cols = {row[1] for row in db.execute("PRAGMA table_info(patients)")}
        if "insurance_provider" not in cols:
            db.execute("ALTER TABLE patients ADD COLUMN insurance_provider TEXT DEFAULT ''")
        if "town_city" not in cols:
            db.execute("ALTER TABLE patients ADD COLUMN town_city TEXT DEFAULT ''")
        if "country" not in cols:
            db.execute("ALTER TABLE patients ADD COLUMN country TEXT DEFAULT ''")
    migrate_patient_data()
    with patient_database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER NOT NULL,
            patient_id INTEGER REFERENCES patients(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            starts_at TEXT NOT NULL,
            ends_at TEXT NOT NULL,
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS appointments_doctor_time ON appointments(doctor_id,starts_at)")


init_db()


@app.before_request
def load_doctor():
    g.doctor = None
    doctor_id = session.get("doctor_id")
    if doctor_id:
        with database() as db:
            g.doctor = db.execute("SELECT * FROM doctors WHERE id=?", (doctor_id,)).fetchone()
        if g.doctor is None:
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.doctor is None:
            flash("Please sign in to access your patient workspace.", "info")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def strong_password(value):
    return bool(len(value) >= 10 and re.search(r"[a-z]", value) and
                re.search(r"[A-Z]", value) and re.search(r"\d", value) and
                re.search(r"[^A-Za-z0-9]", value))


def send_email(recipient, subject, body, *, gmail_only=False, sensitive=False):
    host = os.environ.get("MAIL_SERVER", "smtp.gmail.com")
    sender = os.environ.get("MAIL_FROM")
    if gmail_only and host.casefold() != "smtp.gmail.com":
        app.logger.error("Password-reset email delivery requires Gmail SMTP.")
        return False
    if not sender:
        if sensitive:
            app.logger.error("Sensitive email delivery is not configured.")
        return False
    try:
        message = EmailMessage()
        message["Subject"], message["From"], message["To"] = subject, sender, recipient
        message.set_content(body)
        port = int(os.environ.get("MAIL_PORT", "587"))
        use_ssl = os.environ.get("MAIL_USE_SSL", "0") == "1"
        use_tls = os.environ.get("MAIL_USE_TLS", "1") == "1"
        username = os.environ.get("MAIL_USERNAME")
        password = os.environ.get("MAIL_PASSWORD")
        is_gmail = host.casefold() == "smtp.gmail.com"
        if is_gmail and (port != 587 or use_ssl or not use_tls):
            app.logger.error("Gmail SMTP requires port 587 with STARTTLS enabled and SSL disabled.")
            return False
        if is_gmail and (not username or not password):
            app.logger.error("Gmail SMTP requires MAIL_USERNAME and a Google App Password in MAIL_PASSWORD.")
            return False
        if use_ssl:
            with smtplib.SMTP_SSL(
                host, port, timeout=15, context=ssl.create_default_context()
            ) as smtp:
                if username:
                    smtp.login(username, password or "")
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as smtp:
                smtp.ehlo()
                if use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if username:
                    smtp.login(username, password or "")
                smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        if sensitive:
            app.logger.error("Sensitive email delivery failed.")
        else:
            app.logger.error("Email delivery failed: %s", exc)
        return False


def fresh_code():
    return f"{secrets.randbelow(1_000_000):06d}"


def invalidate_verification_code(doctor_id, code):
    with database() as db:
        db.execute(
            """UPDATE doctors SET verification_code=NULL,verification_expires=NULL
               WHERE id=? AND verification_code=? AND verified=0""",
            (doctor_id, code),
        )


def issue_code(email):
    code = fresh_code()
    expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
    with database() as db:
        doctor = db.execute(
            "SELECT id,email FROM doctors WHERE email=? COLLATE NOCASE AND verified=0",
            (email,),
        ).fetchone()
        if not doctor:
            return False
        updated = db.execute(
            "UPDATE doctors SET verification_code=?,verification_expires=? WHERE id=? AND verified=0",
            (code, expires, doctor["id"]),
        )
        if updated.rowcount != 1:
            return False
    sent = send_email(
        doctor["email"],
        "Your CareLedger confirmation code",
        f"Your CareLedger email confirmation code is: {code}\n\nEnter it in the app within 10 minutes. If you did not create this account, ignore this email.",
        sensitive=True,
    )
    if not sent:
        invalidate_verification_code(doctor["id"], code)
    return sent


def find_owned_patient(patient_id):
    with patient_database() as db:
        patient = db.execute("SELECT * FROM patients WHERE id=? AND doctor_id=?",
                             (patient_id, g.doctor["id"])).fetchone()
    if patient is None:
        abort(404)
    return patient


def age_for(dob):
    born = date.fromisoformat(dob)
    today = date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/about", strict_slashes=False)
def about():
    return render_template("about.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    session.pop("demo_verification", None)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        specialty = request.form.get("specialty", "").strip()
        practice_region = request.form.get("practice_region", "").strip()
        qualifications = request.form.get("qualifications", "").strip()
        password = request.form.get("password", "")
        required = {
            "Full name": name, "Email address": email, "Username": username,
            "Specialty": specialty, "Practice region": practice_region,
        }
        missing = [label for label, value in required.items() if not value]
        if missing:
            flash("Please complete: " + ", ".join(missing) + ".", "error")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Enter a valid email address.", "error")
        elif not strong_password(password):
            flash("Use 10+ characters with uppercase, lowercase, a number, and a symbol.", "error")
        elif password != request.form.get("confirm", ""):
            flash("The passwords do not match.", "error")
        else:
            code = fresh_code()
            expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
            try:
                with database() as db:
                    inserted = db.execute("""INSERT INTO doctors(name,email,username,password_hash,specialty,practice_region,qualifications,
                                verification_code,verification_expires) VALUES(?,?,?,?,?,?,?,?,?)""",
                               (name, email, username,
                                generate_password_hash(password, method="pbkdf2:sha256"),
                                specialty, practice_region, qualifications, code, expires))
                    doctor_id = inserted.lastrowid
                sent = send_email(
                    email,
                    "Your CareLedger confirmation code",
                    f"Your CareLedger email confirmation code is: {code}\n\nEnter it in the app within 10 minutes. If you did not create this account, ignore this email.",
                    sensitive=True,
                )
                if sent:
                    flash("Account created. A confirmation code was sent to your email address.", "success")
                else:
                    invalidate_verification_code(doctor_id, code)
                    flash("Account created, but the confirmation email could not be sent. Please try again later.", "error")
                return redirect(url_for("verify_email", email=email))
            except sqlite3.IntegrityError:
                with database() as db:
                    existing = db.execute("SELECT email,verified FROM doctors WHERE email=? COLLATE NOCASE", (email,)).fetchone()
                if existing and not existing["verified"]:
                    sent = issue_code(existing["email"])
                    if sent:
                        flash("A new confirmation code was sent to the registered email address.", "info")
                    else:
                        flash("We could not send a confirmation email. Please try again later.", "error")
                    return redirect(url_for("verify_email", email=existing["email"]))
                flash("That email or username is already registered.", "error")
    return render_template("register.html")


@app.route("/verify-email", methods=["GET", "POST"])
def verify_email():
    email = request.values.get("email", "").strip().lower()
    session.pop("demo_verification", None)
    if request.method == "POST":
        action = request.form.get("action", "verify")
        resend = None
        with database() as db:
            doctor = db.execute("SELECT * FROM doctors WHERE email=? COLLATE NOCASE", (email,)).fetchone()
            if not doctor:
                flash("We could not find that account. Check the email and try again.", "error")
            elif doctor["verified"]:
                flash("That email is already confirmed. Please sign in.", "info")
                return redirect(url_for("login"))
            elif action == "resend":
                code = fresh_code()
                expiry = (datetime.utcnow() + timedelta(minutes=10)).isoformat()
                db.execute("UPDATE doctors SET verification_code=?,verification_expires=? WHERE id=?",
                           (code, expiry, doctor["id"]))
                resend = (doctor["id"], doctor["email"], code)
            else:
                code = request.form.get("code", "").strip()
                expiry = doctor["verification_expires"]
                try:
                    valid_time = bool(expiry and datetime.fromisoformat(expiry) >= datetime.utcnow())
                except ValueError:
                    valid_time = False
                if code and secrets.compare_digest(code, doctor["verification_code"] or "") and valid_time:
                    db.execute("UPDATE doctors SET verified=1,verification_code=NULL,verification_expires=NULL WHERE id=?",
                               (doctor["id"],))
                    flash("Email confirmed. You can now sign in.", "success")
                    return redirect(url_for("login"))
                flash("That code is incorrect or expired. Request a new one and try again.", "error")
        if resend:
            doctor_id, registered_email, code = resend
            sent = send_email(
                registered_email,
                "Your CareLedger confirmation code",
                f"Your CareLedger email confirmation code is: {code}\n\nEnter it in the app within 10 minutes.",
                sensitive=True,
            )
            if not sent:
                invalidate_verification_code(doctor_id, code)
                flash("We could not send a confirmation email. Please try again later.", "error")
            else:
                flash("A fresh confirmation code was sent to your email address.", "success")
    return render_template("verify_email.html", email=email)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        identity = request.form.get("identity", "").strip()
        with database() as db:
            doctor = db.execute("SELECT * FROM doctors WHERE username=? COLLATE NOCASE OR email=? COLLATE NOCASE",
                                (identity, identity)).fetchone()
        region = request.form.get("practice_region", "").strip()
        if not doctor or not check_password_hash(doctor["password_hash"], request.form.get("password", "")):
            flash("The username/email or password is incorrect.", "error")
        elif not doctor["verified"]:
            flash("Confirm your email before signing in.", "info")
            return redirect(url_for("verify_email", email=doctor["email"]))
        elif not region:
            flash("Enter your registered practice region.", "error")
        elif doctor["practice_region"].strip() and region.casefold() != doctor["practice_region"].strip().casefold():
            flash("That practice region does not match this doctor account.", "error")
        else:
            # Older accounts have no saved region; record the region on their first successful sign-in.
            if not doctor["practice_region"].strip():
                with database() as db:
                    db.execute("UPDATE doctors SET practice_region=? WHERE id=?", (region, doctor["id"]))
            session.clear()
            session["doctor_id"] = doctor["id"]
            return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        reset_request = None
        with database() as db:
            doctor = db.execute("SELECT id,email FROM doctors WHERE email=? COLLATE NOCASE", (email,)).fetchone()
            if doctor:
                token = secrets.token_urlsafe(32)
                expiry = (datetime.utcnow() + timedelta(hours=1)).isoformat()
                db.execute("UPDATE doctors SET reset_token=?,reset_expires=? WHERE id=?",
                           (token, expiry, doctor["id"]))
                reset_request = (doctor["id"], doctor["email"], token)
        if reset_request:
            doctor_id, registered_email, token = reset_request
            reset_url = (
                f"{app.config['PUBLIC_BASE_URL']}"
                f"{url_for('reset_password', token=token)}"
            )
            sent = send_email(
                registered_email,
                "Reset your CareLedger password",
                f"Reset your password using this link:\n\n{reset_url}\n\nThe link expires in one hour.",
                gmail_only=True,
                sensitive=True,
            )
            if not sent:
                with database() as db:
                    db.execute(
                        """UPDATE doctors SET reset_token=NULL,reset_expires=NULL
                           WHERE id=? AND reset_token=?""",
                        (doctor_id, token),
                    )
        flash(
            "If an account exists for the provided email address, password-reset instructions "
            "will be sent to the registered email inbox.",
            "success",
        )
    return render_template("forgot.html")


@app.route("/reset/<token>", methods=["GET", "POST"])
def reset_password(token):
    with database() as db:
        doctor = db.execute("SELECT * FROM doctors WHERE reset_token=?", (token,)).fetchone()
    try:
        valid = bool(doctor and doctor["reset_expires"] and
                     datetime.fromisoformat(doctor["reset_expires"]) >= datetime.utcnow())
    except ValueError:
        valid = False
    if not valid:
        flash("That password reset link is invalid or expired.", "error")
        return redirect(url_for("forgot_password"))
    if request.method == "POST":
        password = request.form.get("password", "")
        if not strong_password(password):
            flash("Use 10+ characters with uppercase, lowercase, a number, and a symbol.", "error")
        elif password != request.form.get("confirm", ""):
            flash("The passwords do not match.", "error")
        else:
            with database() as db:
                db.execute("UPDATE doctors SET password_hash=?,reset_token=NULL,reset_expires=NULL WHERE id=?",
                           (generate_password_hash(password, method="pbkdf2:sha256"), doctor["id"]))
            flash("Password updated. Sign in to continue.", "success")
            return redirect(url_for("login"))
    return render_template("reset.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("home"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def doctor_profile():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        specialty = request.form.get("specialty", "").strip()
        region = request.form.get("practice_region", "").strip()
        qualifications = request.form.get("qualifications", "").strip()
        if not all((name, specialty, region)):
            flash("Name, specialty, and practice region are required.", "error")
        else:
            photo = request.files.get("profile_image")
            current_photo = g.doctor["profile_image"] or ""
            new_photo = current_photo
            if photo and photo.filename:
                safe_name = secure_filename(photo.filename)
                if "." not in safe_name or safe_name.rsplit(".", 1)[1].lower() not in ALLOWED_IMAGES:
                    flash("Choose a PNG, JPG, GIF, or WEBP profile picture.", "error")
                    return redirect(url_for("doctor_profile"))
                extension = safe_name.rsplit(".", 1)[1].lower()
                new_photo = f"{secrets.token_hex(16)}.{extension}"
                photo.save(PROFILE_UPLOADS / new_photo)
            with database() as db:
                db.execute("UPDATE doctors SET name=?,specialty=?,practice_region=?,qualifications=?,profile_image=? WHERE id=?",
                           (name, specialty, region, qualifications, new_photo, g.doctor["id"]))
            if current_photo and current_photo != new_photo:
                (PROFILE_UPLOADS / current_photo).unlink(missing_ok=True)
            flash("Profile updated.", "success")
            return redirect(url_for("doctor_profile"))
    with patient_database() as db:
        patient_count = db.execute("SELECT COUNT(*) FROM patients WHERE doctor_id=?",
                                   (g.doctor["id"],)).fetchone()[0]
    return render_template("profile.html", patient_count=patient_count)


@app.route("/doctor-photos/<path:filename>")
@login_required
def doctor_photo(filename):
    if filename != (g.doctor["profile_image"] or ""):
        abort(404)
    return send_from_directory(PROFILE_UPLOADS, filename)


@app.route("/dashboard")
@login_required
def dashboard():
    query = request.args.get("q", "").strip()
    pattern = f"%{query}%"
    with patient_database() as db:
        patients = db.execute("""SELECT * FROM patients WHERE doctor_id=? AND
            (?='' OR first_name LIKE ? OR last_name LIKE ? OR email LIKE ? OR phone LIKE ?)
            ORDER BY last_name,first_name""",
                              (g.doctor["id"], query, pattern, pattern, pattern, pattern)).fetchall()
    return render_template("dashboard.html", patients=patients, query=query)


@app.route("/calendar")
@login_required
def calendar():
    with patient_database() as db:
        patients = db.execute("SELECT id,first_name,last_name FROM patients WHERE doctor_id=? ORDER BY last_name,first_name",
                              (g.doctor["id"],)).fetchall()
    return render_template("calendar.html", patients=patients)


@app.route("/api/appointments")
@login_required
def appointment_feed():
    start_day = request.args.get("start", "")[:10]
    end_day = request.args.get("end", "")[:10]
    sql = """SELECT a.*, p.first_name, p.last_name FROM appointments a
             LEFT JOIN patients p ON p.id=a.patient_id AND p.doctor_id=a.doctor_id
             WHERE a.doctor_id=?"""
    params = [g.doctor["id"]]
    if start_day and end_day:
        sql += " AND substr(a.starts_at,1,10)>=? AND substr(a.starts_at,1,10)<?"
        params.extend((start_day, end_day))
    sql += " ORDER BY a.starts_at"
    with patient_database() as db:
        rows = db.execute(sql, params).fetchall()
    return jsonify([{
        "id": row["id"],
        "title": (f"{row['first_name']} {row['last_name']} · " if row["first_name"] else "") + row["title"],
        "start": row["starts_at"], "end": row["ends_at"],
        "extendedProps": {"patient": (f"{row['first_name']} {row['last_name']}" if row["first_name"] else "No patient linked"),
                          "notes": row["notes"] or "No additional notes."},
    } for row in rows])


@app.route("/appointments/new", methods=["POST"])
@login_required
def new_appointment():
    title = request.form.get("title", "").strip()
    starts_at = request.form.get("starts_at", "").strip()
    try:
        start = datetime.fromisoformat(starts_at)
    except ValueError:
        start = None
    try:
        duration = int(request.form.get("duration", "30"))
    except ValueError:
        duration = 0
    if not title or start is None or duration < 5 or duration > 480:
        flash("Enter an appointment name, date, time, and a duration from 5 to 480 minutes.", "error")
        return redirect(url_for("calendar"))
    patient_raw = request.form.get("patient_id", "").strip()
    patient_id = None
    if patient_raw:
        try:
            patient_id = int(patient_raw)
        except ValueError:
            flash("Choose a valid patient.", "error")
            return redirect(url_for("calendar"))
        with patient_database() as db:
            owned = db.execute("SELECT 1 FROM patients WHERE id=? AND doctor_id=?",
                               (patient_id, g.doctor["id"])).fetchone()
        if not owned:
            abort(404)
    ends_at = (start + timedelta(minutes=duration)).isoformat(timespec="minutes")
    with patient_database() as db:
        db.execute("INSERT INTO appointments(doctor_id,patient_id,title,starts_at,ends_at,notes) VALUES(?,?,?,?,?,?)",
                   (g.doctor["id"], patient_id, title, start.isoformat(timespec="minutes"), ends_at,
                    request.form.get("notes", "").strip()))
    flash("Appointment added to your calendar.", "success")
    return redirect(url_for("calendar"))


def patient_values(form, old_image=""):
    first, last = form.get("first_name", "").strip(), form.get("last_name", "").strip()
    dob = form.get("dob", "").strip()
    if not first or not last:
        raise ValueError("First and last name are required.")
    try:
        birth_date = date.fromisoformat(dob)
    except ValueError:
        raise ValueError("Enter a valid date of birth.")
    if birth_date > date.today():
        raise ValueError("Date of birth cannot be in the future.")
    sex = form.get("sex", "")
    if sex not in {"Female", "Male", "Intersex", "Prefer not to say"}:
        raise ValueError("Choose a valid sex entry.")
    def number(name, cast):
        value = form.get(name, "").strip()
        if not value:
            return None
        try:
            return cast(value)
        except ValueError:
            raise ValueError("Weight, height, pulse, and temperature must be numeric.")
    image_name = old_image
    image = request.files.get("radiology_image")
    if image and image.filename:
        filename = secure_filename(image.filename)
        if "." not in filename or filename.rsplit(".", 1)[1].lower() not in ALLOWED_IMAGES:
            raise ValueError("Upload a PNG, JPG, GIF, or WEBP image.")
        ext = filename.rsplit(".", 1)[1].lower()
        image_name = f"{secrets.token_hex(16)}.{ext}"
        image.save(UPLOADS / image_name)
    return {
        "first_name": first, "last_name": last, "dob": dob, "sex": sex,
        "email": form.get("email", "").strip(), "phone": form.get("phone", "").strip(),
        "address": form.get("address", "").strip(),
        "town_city": form.get("town_city", "").strip(),
        "country": form.get("country", "").strip(),
        "blood_type": form.get("blood_type", ""),
        "weight": number("weight", float), "height": number("height", float),
        "medical_history": form.get("medical_history", "").strip(),
        "medications": form.get("medications", "").strip(), "allergies": form.get("allergies", "").strip(),
        "immunization_status": form.get("immunization_status", "").strip(),
        "lab_results": form.get("lab_results", "").strip(), "radiology_image": image_name,
        "vital_bp": form.get("vital_bp", "").strip(), "vital_pulse": number("vital_pulse", int),
        "vital_temperature": number("vital_temperature", float),
        "notes": form.get("notes", "").strip(),
        "insurance_provider": form.get("insurance_provider", "").strip(),
        "insurance_id": form.get("insurance_id", "").strip(),
        "consent": 1 if form.get("consent") == "on" else 0,
    }


@app.route("/patients/new", methods=["GET", "POST"])
@login_required
def new_patient():
    if request.method == "POST":
        try:
            values = patient_values(request.form)
            columns = ",".join(values)
            marks = ",".join(["?"] * (len(values) + 1))
            with patient_database() as db:
                db.execute(f"INSERT INTO patients(doctor_id,{columns}) VALUES({marks})",
                           [g.doctor["id"], *values.values()])
            flash("Patient record created.", "success")
            return redirect(url_for("dashboard"))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("patient_form.html", patient=None, title="Add patient")


@app.route("/patients/<int:patient_id>")
@login_required
def patient_detail(patient_id):
    patient = find_owned_patient(patient_id)
    return render_template("patient_detail.html", patient=patient, patient_age=age_for(patient["dob"]))


@app.route("/patients/<int:patient_id>/edit", methods=["GET", "POST"])
@login_required
def edit_patient(patient_id):
    patient = find_owned_patient(patient_id)
    if request.method == "POST":
        try:
            values = patient_values(request.form, patient["radiology_image"])
            assignments = ",".join(f"{column}=?" for column in values)
            with patient_database() as db:
                db.execute(f"UPDATE patients SET {assignments},updated_at=CURRENT_TIMESTAMP WHERE id=? AND doctor_id=?",
                           [*values.values(), patient_id, g.doctor["id"]])
            flash("Patient record updated.", "success")
            return redirect(url_for("patient_detail", patient_id=patient_id))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("patient_form.html", patient=patient, title="Edit patient")


@app.route("/patients/<int:patient_id>/delete", methods=["POST"])
@login_required
def delete_patient(patient_id):
    patient = find_owned_patient(patient_id)
    if patient["radiology_image"]:
        (UPLOADS / patient["radiology_image"]).unlink(missing_ok=True)
    with patient_database() as db:
        db.execute("DELETE FROM patients WHERE id=? AND doctor_id=?", (patient_id, g.doctor["id"]))
    flash("Patient record deleted.", "success")
    return redirect(url_for("dashboard"))


@app.route("/uploads/<path:filename>")
@login_required
def patient_upload(filename):
    with patient_database() as db:
        owned = db.execute("SELECT 1 FROM patients WHERE doctor_id=? AND radiology_image=?",
                           (g.doctor["id"], filename)).fetchone()
    if not owned:
        abort(404)
    return send_from_directory(UPLOADS, filename)


@app.errorhandler(413)
def upload_too_large(_error):
    flash("Image must be no larger than 5 MB.", "error")
    return redirect(request.referrer or url_for("dashboard"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
