# CareLedger EHR

A lightweight Flask, SQLite, and Bootstrap EHR demo for coursework. It includes doctor accounts, patient records, appointments, and image uploads.

## Run locally

Open a terminal in the `CareLedgerEHR` folder containing `app.py`.

On Windows PowerShell, run:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python generate_secret_key.py
python app.py
```

On macOS or Linux, run:

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
python3 generate_secret_key.py
python3 app.py
```

Open `http://127.0.0.1:5000` in your browser. The app creates its local database and upload folders when it starts.

Keep `.env` private; do not commit or share it. Registration confirmation and password-reset emails require valid Gmail SMTP settings in `.env`. The project owner manages the sender account and its credentials. Do not enter your own or another person's Gmail credentials. Without an authorized SMTP configuration, the app can start, but email confirmation and password recovery will not work.
