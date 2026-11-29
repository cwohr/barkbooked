"""Forgot the trainer password? Set a new one from the computer the app runs on.

Run from the project folder (the one with app.py), with your virtual environment active:

    python reset_trainer_password.py

Why this works without email: only someone who can open this folder on this computer
(or log in to the server, once the app is online) can run it, so having that access
is the proof of who you are. Big frameworks do the same thing (Django's
"changepassword" command, for example).
"""
import sqlite3
from getpass import getpass

from werkzeug.security import generate_password_hash

import app as A   # reuse the app's own database location


def trainers(db):
    return db.execute("SELECT id, email, full_name FROM users WHERE role = 'trainer' ORDER BY id").fetchall()


def set_password(db, user_id, password):
    db.execute("UPDATE users SET password_hash = ? WHERE id = ? AND role = 'trainer'",
               (generate_password_hash(password), user_id))
    db.commit()


def main():
    db = sqlite3.connect(A.DATABASE)
    try:
        found = trainers(db)
        if not found:
            print("No trainer account found. Run  python init_db.py  to create one.")
            return
        trainer = found[0]
        if len(found) > 1:   # only one trainer today, but don't guess if that ever changes
            for i, t in enumerate(found, 1):
                print(f"  {i}. {t[2]} ({t[1]})")
            choice = input("Which trainer? Type the number: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(found):
                print("Cancelled. Nothing was changed.")
                return
            trainer = found[int(choice) - 1]
        print(f"Setting a new password for {trainer[2]} ({trainer[1]}).")
        password = getpass("New password, 8+ characters (typing is hidden): ")
        if len(password) < 8:
            print("Too short. Nothing was changed.")
            return
        if getpass("Type it again: ") != password:
            print("The two passwords didn't match. Nothing was changed.")
            return
        set_password(db, trainer[0], password)
        print(f"Done. Log in as {trainer[1]} with your new password.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
