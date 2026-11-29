"""One-time setup: creates the database tables and your trainer login.
Run:  python init_db.py
"""
from getpass import getpass

from app import create_trainer, init_db

init_db()
print("Database tables created.")

email = input("Trainer email: ").strip()
name = input("Trainer full name: ").strip()
password = getpass("Password (typing is hidden): ")

create_trainer(email, name, password)
print(f"Trainer account created for {email}. You can now run the app.")
