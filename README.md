# CivicConnect

Community-driven civic engagement platform for residents, community representatives, and municipal authorities.

## Technology Stack
- **Frontend:** HTML5, CSS3, JavaScript (React 18 UMD), Leaflet.js
- **Backend:** Python 3, Flask 3.0.3, Gunicorn
- **Database:** SQLite (default for local development) and PostgreSQL / Neon (configured via `DATABASE_URL`)

## Implemented Workflows
- **Authentication & Onboarding:** Resident registration (`Name`, `Email`, `Password`) and sign-in with optional community onboarding, session CSRF protection, and auth rate limiting.
- **Communities:** Browse approved communities, join/switch/leave communities, request new communities (Authority approval), and participate in community discussions.
- **Civic Issues & Proposals:** Submit issues or community improvement proposals, track status and audit history, support/upvote, comment, and verify issue resolution (with `exact_location` restricted to the author, community representatives, and authorities).
- **Civic Initiatives:** Schedule initiatives from approved proposals, volunteer, and track participation hours.
- **Prototype Municipal Services:** Simulated appointment booking (`/api/appointments`) and service payment receipt recording (`/api/payments`).

## Important Prototype Scope
The appointment and payment endpoints are simulated prototype flows that store local records/receipts in the database. CivicConnect does **not** connect to a real payment gateway, municipal ERP, or emergency dispatch service.

## Local Setup

### 1. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
For running tests locally:
```bash
pip install -r requirements-dev.txt
```

### 2. Environment Configuration
By default (with no `DATABASE_URL` set), CivicConnect uses a local SQLite database (`civic.db`).

To connect to Neon PostgreSQL locally, create a gitignored `.env` file (never commit `.env`):
```env
DATABASE_URL=postgresql://<user>:<password>@<host>/<db>?sslmode=require
SECRET_KEY=<your-random-secret-key>
```
Shell and deployment platform (e.g., Render) environment variables always take precedence over `.env` (`load_dotenv(override=False)`).

### 3. Database CLI Commands
- **Initialize schema only (safe for clean production):**
  ```bash
  FLASK_APP=app.py flask init-db
  ```
- **Seed local demo data (local development only; blocked in production):**
  ```bash
  FLASK_APP=app.py flask seed-demo
  ```
- **Promote the first Authority account:**
  ```bash
  FLASK_APP=app.py flask promote-authority <user-email>
  ```

### 4. Run Locally
```bash
python app.py
```
Then open `http://127.0.0.1:8000`.

## Running Tests Safely
```bash
.venv/bin/pytest -v
```
`tests/conftest.py` explicitly sets `DATABASE_URL=""` and uses isolated temporary SQLite databases per test, so `pytest` will not read `.env` or touch Neon PostgreSQL unless `TEST_DATABASE_URL` is explicitly provided.
