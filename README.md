# BarkBooked

**Booking and client management for independent, in-home dog trainers.**

BarkBooked replaces the texts, spreadsheets, and paper notes a solo dog trainer juggles. Clients request sessions from the trainer's real open hours, and the trainer accepts or declines each request, keeps training notes for every dog, and sees the whole week at a glance. It was designed by a former independent dog trainer for the way in-home trainers actually work: every session happens at the client's house, so addresses and arrival notes are part of every schedule view.

Senior project by **Charles Wohr** for GIT 480 (Senior Project), Arizona State University, Fall 2026.

![Trainer Dashboard with pending requests, today's sessions, and Coming Up](docs/screenshots/1_dashboard.png)

## Who it's for

- **The trainer** runs the business: clients and dogs, weekly hours, the calendar, requests, and session notes.
- **Clients** (dog owners) get an invite code from their trainer, create a login, and request sessions for their own dogs.

## Features

### For the trainer
- **Dashboard** with today's date, a "requests waiting on you" alert, four summary tiles, Pending Requests (Accept or Decline right there), Today's Sessions, Coming Up for the next 7 days, and Needs Notes.
- **Clients and dogs:** add, edit, and delete, with each client's home address, arrival notes (gate codes, parking), and an Open in Maps link.
- **Possible duplicates and Merge:** BarkBooked spots clients who probably signed up twice (same phone, similar name or email), lists the client with the most possible duplicates first, and merges two profiles field by field. Nothing changes until the trainer confirms, and the merge runs in one database transaction.
- **Weekly hours and calendar:** set open hours for each day of the week, then close or customize any single date. The month calendar shows booked and requested counts, and each day page has Accept and Decline buttons.
- **Session notes:** focus areas (such as Recall or Leash Reactivity) and notes for every session, plus a full training history for each dog.
- **Invite codes and reset codes:** single-use codes the trainer gives a client to sign up or to reset a forgotten password.
- **Two looks:** Pack Energy (orange, the default) and Clean Command (navy and sage), chosen in Settings.

### For clients
- **Two-step sign-up:** enter the invite code first; then the client is welcomed by name, sees the email the trainer has on file already filled in, and sets a password.
- **Book a Session:** pick an appointment type, a dog, a day, and a time. Only real open times are offered, in 15-minute steps, up to 14 days ahead.
- **My Sessions:** upcoming sessions, the trainer's contact info, and the home address on file.
- A pending request can be cancelled by the client; a confirmed one shows how to reach the trainer instead.

### For everyone
- **Dark mode**, turned on per person and per screen, in both looks.
- **Phone-friendly** layout.
- **Accessible:** 80 automated axe scans (10 pages, both looks, light and dark, desktop and phone widths) against WCAG 2.2 AA, with 0 violations.

### Booking rules built in
- Three appointment types: Basic Manners Lesson (60 min), Behavioral Lesson (60 min), and Behavioral Initial Consultation (90 min, once per dog).
- Booking is request-and-confirm: a client's request holds the time until the trainer accepts or declines.
- No double booking, and at most 3 open requests per client.

## Screenshots

| | |
|---|---|
| ![Dashboard in dark mode](docs/screenshots/2_dashboard_dark.png) | ![Clients page with the Possible duplicates box](docs/screenshots/3_clients_duplicates.png) |
| Dashboard in dark mode | Clients, with possible duplicates sorted most first |
| ![Merge screen with suggestions sorted by strongest match](docs/screenshots/4_merge_sorted.png) | ![Calendar day page with Accept and Decline](docs/screenshots/5_day_accept_decline.png) |
| Merge, strongest match first | Calendar day with Accept and Decline |
| ![Client sign-up, step 2](docs/screenshots/6_signup_step2.png) | ![Clean Command look in dark mode](docs/screenshots/8_clean_command_dark.png) |
| Client sign-up, step 2 | Clean Command look in dark mode |

<img src="docs/screenshots/7_phone.png" alt="Dashboard at phone width" width="300">

## Try it on your computer

You need **Python 3.10 or newer**. Everything else installs with one command.

1. Download the code: click the green **Code** button on this page, choose **Download ZIP**, and unzip it. (Or clone it with Git.)
2. Open a terminal in the unzipped folder (the one with `app.py`).
3. Create and turn on a virtual environment, then install Flask:

   **Windows (PowerShell)**
   ```
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

   **macOS or Linux**
   ```
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

4. Load the demo data (fictional clients, dogs, a month of sessions, and two logins):
   ```
   python setup_demo.py
   ```
5. Start the app:
   ```
   flask --app app run
   ```
6. Open **http://127.0.0.1:5000** in your browser.

### Demo logins

| Role | Email | Password |
|---|---|---|
| Trainer | `trainer@example.com` | `barkbooked-demo` |
| Client (Bob Belcher) | `bob.belcher@example.com` | `barkbooked-demo` |

To stop the app, click in the terminal and press **Ctrl+C**. To start over with fresh demo data, delete `barkbooked.db` and run `python setup_demo.py` again.

All demo people are fictional: their emails end in `@example.com`, phone numbers are in the reserved 555-01xx range, and addresses are in a made-up town.

### Setting it up for a real trainer instead

Skip step 4 and run `python init_db.py`. It creates the database and asks for the trainer's email, name, and password. Then log in, set weekly hours under **Settings**, and add clients.

### Other commands

| Command | What it does |
|---|---|
| `python seed_demo_data.py` | Adds only the demo clients and dogs (`--remove` deletes them again) |
| `python seed_demo_schedule.py` | Adds demo sessions around the trainer's real hours (`--remove` deletes exactly those) |
| `python reset_trainer_password.py` | Sets a new trainer password from the computer the app runs on |

## How it's built

- **Back end:** Python 3 and Flask 3, with server-rendered Jinja templates
- **Database:** SQLite, with the schema in `schema.sql` and automatic upgrades for older databases when the app starts
- **Front end:** HTML, CSS custom properties for the two looks and dark mode, and a small amount of plain JavaScript (confirmation dialogs)
- **Security:** hashed passwords (Werkzeug), CSRF tokens on every form, parameterized SQL queries, role-checked pages (trainer or client), and single-use invite and reset codes
- **Accessibility:** tested with axe against WCAG 2.2 AA

```
app.py                     the whole Flask app: routes, booking rules, duplicates, merge
schema.sql                 database tables
templates/                 22 Jinja page templates
static/css/style.css       both looks, dark mode, phone layout
static/js/confirm.js       "Are you sure?" dialogs before anything is deleted
setup_demo.py              one-command demo setup
init_db.py                 setup for a real trainer
seed_demo_data.py          fictional clients and dogs
seed_demo_schedule.py      fictional sessions that follow the trainer's hours
reset_trainer_password.py  trainer password reset
docs/                      screenshots and the design and build log
```

## Design process

BarkBooked was built in phases (Brainstorm, Identify, Define, Ideate, Prototype, Test, Refine, and Implementation), and changes came straight from testing feedback: sorted duplicates, a two-step sign-up, a clearer Dashboard alert, and dark mode. The [design and build log](docs/issues_and_hiccups_log.md) records every real-world issue found, what was done about it, and what moved to version 2.

## Version 2 ideas

- Email and text reminders, and a self-serve "Forgot password?" link (both need an email service)
- Prices and online payment for each appointment type
- Behavior resources (articles and videos) for clients, matched to their dog's focus areas
- A driving-time buffer between in-home sessions
- Clients updating their own address
- Trainer-side booking for clients who book by text, and intake forms (behavior questionnaire and waivers)
- More than one trainer per business

## Author

**Charles Wohr**, Graphic Information Technology, Arizona State University
