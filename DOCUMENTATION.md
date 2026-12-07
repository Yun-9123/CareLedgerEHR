# CareLedger EHR — Project Documentation

## 1. Project overview

CareLedger EHR is a lightweight, server-rendered electronic health record demonstration built for coursework. It gives each doctor account a private workspace for patient records, appointments, and professional profile details. It demonstrates common web application patterns—authentication, form validation, relational data, file uploads, and calendar views—but is not certified or suitable for real clinical information.

## 2. Technology stack and why it was chosen

| Technology | Role | Why it fits this project |
|---|---|---|
| Python 3 | Application language | Readable and productive for a small coursework application; its standard library supplies SQLite, email, date/time, and security-related utilities. |
| Flask 3.x | Web framework | A small, flexible framework keeps routes and request handling easy to follow without requiring a large application structure. |
| SQLite | Persistent storage | File-based databases need no separate database server, making local setup simple. The app separates account data from patient/appointment data. |
| Jinja templates | HTML rendering | Flask’s built-in templating renders pages on the server and provides reusable layouts and dynamic page content. |
| Bootstrap 5.3.3 | Layout and components | Provides responsive grid, navigation, forms, buttons, alerts, and modal components with little custom JavaScript. Loaded from a CDN. |
| FullCalendar 6.1.15 | Appointment calendar | Supplies month, week, and day calendar views; appointment data comes from the app’s JSON endpoint. Loaded from a CDN. |
| Flatpickr | Date picker | Adds a consistent date input for patient date of birth. Loaded from a CDN. |
| Custom CSS and JavaScript | Branding and interactions | `static/style.css` and `static/responsive.css` provide CareLedger’s visual styling and mobile adjustments; `static/app.js` adds password visibility, password strength feedback, and date-picker behavior. |
| Werkzeug security helpers | Password handling and filenames | Flask’s Werkzeug dependency hashes and checks passwords and sanitizes uploaded filenames. |
| Python standard library | Supporting services | `sqlite3` stores data; `smtplib` and `email.message` support email; `secrets` generates verification/reset tokens; `datetime` handles expiry and scheduling. |

Only Flask is listed in `requirements.txt`; the other Python packages used directly are from the standard library or Flask’s Werkzeug dependency. Front-end libraries are currently included by CDN URLs in the shared template or calendar page, so a network connection is needed to load them in a browser.

## 3. Repository layout

- `app.py` — Flask application, database initialization, validation, authentication, email, uploads, and all HTTP routes.
- `templates/` — Jinja pages: `base.html` is the shared navigation/layout; the other files implement home/about, account flows, patient views, profile, and calendar.
- `static/style.css` — Main brand and component styles.
- `static/responsive.css` — Small-screen layout adjustments.
- `static/app.js` — Shared browser-side enhancements, including password controls and Flatpickr initialization.
- `requirements.txt` — Python dependency constraint (`Flask>=3.0,<4.0`).
- `instance/ehr.sqlite3` — Doctor account data. Created/initialized by the app.
- `instance/patients.sqlite3` — Patient records and appointments. Created/initialized by the app.
- `instance/uploads/` — Patient radiology image files.
- `instance/doctor-photos/` — Doctor profile image files.

The `instance/` directory contains local application data and should be kept private and excluded from source control.

## 4. Application architecture

The app uses a simple request/response flow. A browser submits a form or requests a page; a Flask route validates and processes the request; SQLite stores or retrieves data; then Flask returns a Jinja-rendered page, redirect, or JSON response. The shared `base.html` supplies navigation, flash messages, CSS/JS assets, and the footer.

Most authenticated routes use the `login_required` decorator. A `before_request` handler loads the current doctor from the session into Flask’s request-local `g.doctor`. Patient queries include the current doctor ID, and patient detail operations first verify ownership. Appointments are likewise filtered and created under the current doctor.

## 5. Data model

### Doctor accounts (`ehr.sqlite3`)

The `doctors` table stores a doctor’s name, unique email and username, password hash, specialty, practice region, qualifications, profile image filename, email-verification status/code/expiry, password-reset token/expiry, and account creation time. Email and username comparisons are case-insensitive. Passwords are stored as PBKDF2-SHA256 hashes via Werkzeug, not plaintext.

### Patients (`patients.sqlite3`)

The `patients` table stores the owning `doctor_id`; name, birth date, sex, contact and address details; blood type, height, and weight; medical history, medications, allergies, immunization status, lab results, and vital signs; radiology image filename; notes; insurance provider/reference; consent flag; and created/updated timestamps. An index supports doctor-scoped name sorting.

### Appointments (`patients.sqlite3`)

The `appointments` table stores `doctor_id`, optional `patient_id`, title/reason, start/end timestamps, notes, and creation time. The patient reference becomes null if its patient record is deleted. A doctor/time index supports calendar queries.

Separating account data from patient and appointment data keeps the two kinds of records in different SQLite files; it does not by itself provide encryption or a security boundary. On startup, `init_db()` creates missing tables and compatible columns. `migrate_patient_data()` moves legacy patient rows from the former combined account database into the patient database.

## 6. User-facing functions

### Public pages

- **Home (`/`)** — Product overview and links to registration and the about page.
- **About (`/about`)** — Describes the product concept and demo limitations.

### Account and access

- **Register (`/register`)** — Creates a doctor account after required-field, email-format, password-strength, and password-confirmation checks.
- **Confirm email (`/verify-email`)** — Verifies a six-digit code that expires after 10 minutes; supports resending a code. In local demo mode, the code can be shown on screen.
- **Sign in (`/login`)** — Accepts username or email, password, and practice region. Verified accounts establish a session; older accounts without a saved region record it on first successful sign-in.
- **Forgot password (`/forgot-password`)** — Creates a reset link for a matching account; the response message does not reveal whether an email is registered.
- **Reset password (`/reset/<token>`)** — Validates a one-hour reset token and accepts a strong replacement password.
- **Sign out (`POST /logout`)** — Clears the session.

### Doctor profile

- **Profile (`/profile`)** — Displays professional details and the number of owned patient records; allows editing the name, specialty, region, qualifications, and profile picture.
- **Profile photo (`/doctor-photos/<filename>`)** — Serves the signed-in doctor’s own profile image only.

### Patients

- **Patient dashboard (`/dashboard`)** — Lists only the signed-in doctor’s records and supports search by first name, last name, email, or phone.
- **Create (`GET/POST /patients/new`)** — Validates and saves a patient record and optional radiology image.
- **View (`/patients/<id>`)** — Displays the patient’s demographics, calculated age, clinical details, vitals, notes, insurance details, and available image.
- **Edit (`GET/POST /patients/<id>/edit`)** — Updates the owned patient record and its fields.
- **Delete (`POST /patients/<id>/delete`)** — Deletes the owned patient and its stored radiology image.
- **Patient image (`/uploads/<filename>`)** — Serves an image only when it is attached to a patient owned by the signed-in doctor.

Patient fields include demographics, contact/address, blood type, weight, height, medical history, medications, allergies, immunization status, labs, blood pressure, pulse, temperature, notes, insurance, consent, and a radiology image.

### Appointments

- **Calendar (`/calendar`)** — Displays the current doctor’s calendar and offers a form to add an appointment, optionally linked to one of that doctor’s patients.
- **Appointment feed (`GET /api/appointments`)** — Returns JSON calendar events for the signed-in doctor, optionally limited by requested date range.
- **Create appointment (`POST /appointments/new`)** — Validates title, date/time, duration (5–480 minutes), and patient ownership before saving.

## 7. Important functions in `app.py`

- `database()` / `patient_database()` — Context managers that open the corresponding SQLite connection, return rows by column name, enable foreign keys, commit on success, roll back on error, and close the connection.
- `init_db()` — Creates account, patient, and appointment schemas; adds selected columns for existing databases; then invokes migration.
- `migrate_patient_data()` — Copies legacy patient rows into the patient database and removes the old table after a successful copy.
- `load_doctor()` — Loads the current account for each request from the session.
- `login_required(view)` — Redirects anonymous users to sign-in before executing protected routes.
- `strong_password(value)` — Requires at least 10 characters with lowercase, uppercase, a digit, and a symbol.
- `send_email(...)` — Sends messages over SMTP when configured; supports TLS or SSL and optional credentials. Returns false if not configured or delivery fails.
- `fresh_code()` / `issue_code(email)` — Generate a six-digit code and assign its expiry for account confirmation.
- `find_owned_patient(patient_id)` — Looks up a patient belonging to the signed-in doctor; returns 404 when not owned or not found.
- `age_for(dob)` — Computes age from an ISO-formatted birth date.
- `patient_values(form, old_image)` — Validates and normalizes patient form values, handles numeric fields and accepted image extensions, and returns values for database operations.
- `upload_too_large(error)` — Displays a friendly message when an upload exceeds the configured request limit.

## 8. Validation and security behavior

The app hashes passwords, compares verification codes with `secrets.compare_digest`, uses expiring verification and reset values, checks patient ownership in data queries, sanitizes uploaded filenames, generates random stored image names, limits request bodies to 5 MB, and marks session cookies HttpOnly and SameSite=Lax. Jinja autoescaping protects ordinary template output.

These measures are coursework-level examples, not a production security review. The app uses a development fallback secret key unless `SECRET_KEY` is configured, can expose verification codes/reset links in local demo mode, has no stated audit log or role system, and does not implement clinical-grade encryption, backups, monitoring, or deployment hardening. Do not put real health or identifying data into it.

## 9. Run locally

From the project directory:

```bash
python3 -m pip install -r requirements.txt
python3 app.py
```

Then open `http://127.0.0.1:5000`. The app creates its databases and upload directories under `instance/` when it starts.

### Optional environment configuration

- `SECRET_KEY` — Set a long, private, persistent value for signed sessions.
- `MAIL_SERVER`, `MAIL_PORT`, `MAIL_FROM` — SMTP server, port (defaults to 587), and sender.
- `MAIL_USERNAME`, `MAIL_PASSWORD` — Optional SMTP authentication.
- `MAIL_USE_TLS` — TLS defaults to enabled (`1`) unless SSL is selected.
- `MAIL_USE_SSL` — Set to `1` to use SSL SMTP.
- `SHOW_DEV_LINKS` — Defaults to `1`; set to `0` to hide local verification codes and reset links when email is configured.
- `FLASK_DEBUG` — Set to `1` to enable Flask debug mode for local development only.

## 10. Limitations and future considerations

CareLedger is explicitly a demonstration, not production clinical software. Do not use it for real patient data. Before any real-world use, it would need a security and privacy assessment, appropriate legal/compliance review, secure secret management, encrypted storage and transport, production-grade identity and access controls, audit logging, safe backup/recovery, and a properly hardened hosting environment.

The project currently uses server-rendered pages and SQLite to favor simplicity and local runnability. The styling and calendar libraries are CDN-loaded, so offline operation would require bundling those assets locally. The application is a single-file Flask app, which is approachable for coursework; as it grows, separating routes, data access, configuration, and services into modules would improve maintainability.
