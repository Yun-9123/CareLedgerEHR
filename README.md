# CareLedger EHR

A lightweight Flask, SQLite, and Bootstrap EHR demo for coursework.

## Run locally

```bash
cd /Users/piousadjeiselase/Documents/Codex/CareLedgerEHR
python3 -m pip install -r requirements.txt
python3 app.py
```

Open `http://127.0.0.1:5000`. The databases and uploaded images are created in `instance/` the first time the app starts. Doctor accounts are stored in `instance/ehr.sqlite3`; patient EHRs and doctor-scoped appointments are stored separately in `instance/patients.sqlite3`. On upgrade, the app moves existing patient rows from the earlier combined database into the new patient database.

## Email confirmation and password reset

Doctor registration uses a six-digit email confirmation code that expires in 10 minutes. Without SMTP configuration, the local demo displays the code on screen. Configure `MAIL_SERVER`, `MAIL_PORT`, `MAIL_FROM`, and optionally `MAIL_USERNAME` / `MAIL_PASSWORD`. `MAIL_USE_TLS` defaults to `1`; set `MAIL_USE_SSL=1` for SSL SMTP. Set `SHOW_DEV_LINKS=0` to hide local demo codes and reset links when email delivery is configured.

## Secret key setup

Install dependencies, then make a private local copy of the example environment file:

```bash
python -m pip install -r requirements.txt
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
python generate_secret_key.py
```

On macOS or Linux:

```bash
cp .env.example .env
python generate_secret_key.py
```

The generator writes a key using `secrets.token_hex(32)` to `.env` and restricts access to the file where supported. `.env` is ignored by Git; do not commit or share it. Each group member should create their own `.env` with their own key. The Flask app loads `SECRET_KEY` from `.env` using `python-dotenv`; deployment environments can also provide `SECRET_KEY` directly. Passwords are hashed with PBKDF2 for compatibility with Python builds that do not include `hashlib.scrypt`.

## Features

- Static overview and about pages; logo always opens the home page.
- Doctor profile pages show a patient total, specialty, qualifications, and practice region; doctors can edit their profile and upload a profile picture.
- Each doctor has a private appointments calendar with month, week, and day views, patient linking, and appointment scheduling.
- Doctor registration records a required practice region; sign-in checks the submitted region against the account. Existing accounts without a saved region establish it on their first successful sign-in.
- Email-code confirmation, sign-out, password recovery, and password reset.
- Doctor-scoped patient list with search and create, view, edit, and delete operations.
- Patient demographics, age, weight, height, medical history, medications, allergies, immunization status, laboratory results, vital signs, image upload/display, notes, insurance provider and policy reference, consent checkbox, and billing details.
- Bootstrap layout and Flatpickr date picker.

## Important

This is a demonstration project, not production clinical software. Do not enter real patient information. Production use needs compliant hosting and storage, access controls, audit logging, backups, and a privacy/security review. Keep `instance/` and SMTP credentials private.
