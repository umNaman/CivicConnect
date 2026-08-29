# Smart Civic Portal — Week 2 Prototype

Responsive e-governance prototype for the YuvaIntern Week 2 task.

## Technology used
- HTML5
- CSS3
- JavaScript
- React
- Python with Flask
- SQLite
- Git / GitHub for version control
- Canva or Figma can be used for additional wireframes if required

## Main prototype flows
- Citizen service home page
- Report a civic issue
- Generate and track a complaint ID
- Appointment booking demo
- Tax and utility payment demo receipt
- Emergency contact screen
- Admin and inspector dashboard
- Complaint status update flow

## Run locally
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Then open `http://127.0.0.1:8000`.

## Important prototype scope
This is a student prototype. It does not connect to a real municipal system, payment gateway or emergency service. The payment and appointment flows are simulated. Complaint data is stored locally in SQLite.
