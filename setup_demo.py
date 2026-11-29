"""One command to try BarkBooked with demo data (for reviewers and quick testing).

Run from the project folder (the one with app.py), with your virtual environment active:

    python setup_demo.py

It creates a fresh barkbooked.db with:
  - a demo trainer login
  - weekly hours (Monday to Friday 9 AM to 5 PM, Saturday 9 AM to 1 PM) and trainer contact info
  - the fictional demo clients and dogs from seed_demo_data.py
  - this month's demo schedule from seed_demo_schedule.py (past sessions with notes,
    upcoming confirmed sessions, and pending requests)
  - one demo client login (Bob Belcher), so the client side can be tried too

All names, emails (@example.com), and phone numbers (555-01xx) are fictional.
It stops without changing anything if barkbooked.db already exists, so it never
touches a real trainer's data.
"""
import os
import sqlite3
import sys

from werkzeug.security import generate_password_hash

import app as A
import seed_demo_data
import seed_demo_schedule

TRAINER_EMAIL = "trainer@example.com"
TRAINER_NAME = "Charles Wohr"
CLIENT_EMAIL = "bob.belcher@example.com"
DEMO_PASSWORD = "barkbooked-demo"

# (day_of_week, start, end): 0 = Sunday ... 6 = Saturday
WEEKLY_HOURS = [(d, "09:00", "17:00") for d in range(1, 6)] + [(6, "09:00", "13:00")]


def main():
    if os.path.exists(A.DATABASE):
        print("barkbooked.db already exists, so nothing was changed.")
        print("To start over with demo data, delete barkbooked.db and run this again.")
        sys.exit(1)

    A.init_db()
    A.create_trainer(TRAINER_EMAIL, TRAINER_NAME, DEMO_PASSWORD)

    with sqlite3.connect(A.DATABASE) as db:
        db.executemany("INSERT INTO availability (day_of_week, start_time, end_time) "
                       "VALUES (?, ?, ?)", WEEKLY_HOURS)
        db.executemany("INSERT INTO settings (key, value) VALUES (?, ?)",
                       [("contact_phone", "(401) 555-0100"), ("contact_email", TRAINER_EMAIL)])

    seed_demo_data.seed()
    seed_demo_schedule.main()

    # Register Bob Belcher's client login the same way the sign-up page does.
    with sqlite3.connect(A.DATABASE) as db:
        client = db.execute("SELECT id, full_name FROM clients WHERE lower(email) = ?",
                            (CLIENT_EMAIL,)).fetchone()
        cur = db.execute("INSERT INTO users (email, password_hash, role, full_name) "
                         "VALUES (?, ?, 'client', ?)",
                         (CLIENT_EMAIL, generate_password_hash(DEMO_PASSWORD), client[1]))
        db.execute("UPDATE clients SET user_id = ?, invite_code = NULL WHERE id = ?",
                   (cur.lastrowid, client[0]))

    print()
    print("Demo ready. Start the app with:  flask --app app run")
    print("Then open http://127.0.0.1:5000 and log in with either account:")
    print(f"  Trainer:  {TRAINER_EMAIL}   password: {DEMO_PASSWORD}")
    print(f"  Client:   {CLIENT_EMAIL}   password: {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
