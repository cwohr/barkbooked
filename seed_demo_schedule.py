"""Fill this month's calendar with realistic demo sessions for recording the walkthrough video.

Run from the project folder (the one with app.py), with your virtual environment active,
AFTER  python seed_demo_data.py  (it uses those fictional demo clients and dogs):

    python seed_demo_schedule.py            # adds sessions from the 1st to the end of this month
                                            #   (or 14 days ahead, whichever is later)
    python seed_demo_schedule.py --remove   # deletes exactly the sessions this script added

It reads YOUR schedule from the database and follows it the same way the booking page does:
  - only on days that are open: the weekly hours, unless you closed or customized that date
  - only inside the open hours (custom hours on custom days), on 15-minute start times
  - never overlapping a session that's already there (including your own test bookings),
    with at least 30 minutes between sessions for driving
What it creates, relative to the moment you run it:
  - past sessions: most are Completed with notes; some from the last week are Confirmed
    with no notes yet, so the Dashboard's "Needs Notes" list has something in it
  - upcoming sessions: mostly Confirmed; a few Requested (within the 14-day booking
    window, at most 3 open requests per client) so "Pending Requests" has some to accept
  - Behavioral Initial Consultations only for dogs that haven't had one, before their lessons
It also moves any earlier demo history (from seed_demo_data.py) that landed on a closed day
or outside your hours to the nearest open time before it, so the calendar never shows a
session on a day you weren't working.
Only the fictional demo clients (emails ending in @example.com) get sessions.
"""
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta

import app as A   # reuse the app's own database location and scheduling rules

SETTING_KEY = "demo_schedule_ids"   # remembers which sessions this script made, for --remove
TRAVEL_GAP = timedelta(minutes=30)  # in-home trainer: leave time to drive between clients
NEEDS_NOTES_SHARE = 0.45            # about this share of the LAST WEEK's sessions are left without notes
REQUEST_SHARE = 0.35                # about this share of upcoming sessions (inside the window) stay pending

# Notes the trainer might write, by appointment type: (categories, notes).
NOTES = {
    "Basic Manners Lesson": [
        ("Basic Cues,Loose-Leash Walking", "Sit and down solid indoors. Started loose-leash walking in the driveway; pulls when a squirrel shows up. Homework: 2 short walks a day, stop when the leash goes tight."),
        ("Recall", "Recall at 20 ft in the backyard, 8 of 10. Added the long line. Owner to practice with high-value treats only."),
        ("Jumping,Basic Cues", "Four-on-the-floor greetings at the door with family. Still jumps on guests. Practiced with a helper ringing the doorbell."),
        ("House Training,Crate Training", "Two accidents this week, both after play. Set a timer for potty breaks after play and naps. Crate is going well at night."),
        ("Basic Cues", "Introduced 'place' on a mat. Holds it for 30 seconds with the owner in the room. Next: add distance."),
        ("Mouthing/Nipping", "Mouthy during play with the kids. Taught a trade for a tug toy and a 'game over' cue. Kids did great."),
    ],
    "Behavioral Lesson": [
        ("Leash Reactivity", "Threshold around 30 ft. Practiced engage-disengage on a quiet street. One bark, recovered in under 5 seconds."),
        ("Leash Reactivity,Dog Reactivity", "Walked past a fenced barking dog with a U-turn and treats. Good recovery. Owner's timing is improving."),
        ("Fear/Anxiety", "Startles at loud trucks. Counter-conditioning with sounds at low volume. Dog took treats the whole time, a good sign."),
        ("Resource Guarding", "Trading reliably for low-value items. Added a medium-value chew. Keep management in place for meals."),
        ("Separation Anxiety", "Owner can leave for 4 minutes before whining starts. Built up to 5 minutes with a frozen Kong. Keep departures boring."),
        ("Stranger Reactivity", "I was a 'stranger' at the curb. Dog approached for treats after 3 minutes. No lunging today."),
    ],
    "Behavioral Initial Consultation": [
        ("Leash Reactivity,Fear/Anxiety", "Intake: reacts to dogs and bikes on walks. Reviewed history, equipment, and triggers. Plan: front-clip harness, start engage-disengage, avoid busy times."),
        ("Resource Guarding", "Intake: growls when approached at the food bowl. No bites. Management plan: feed in a separate room, start a trade-up game."),
        ("Separation Anxiety", "Intake: barks and scratches the door when left alone. Neighbor complaints. Plan: short departures, a safe space, and a camera to watch progress."),
        ("Barking,Stranger Reactivity", "Intake: barks at people passing the window. Plan: block the view, reward quiet, and practice a 'thanks' cue."),
    ],
}

REQUEST_NOTES = ["Can we work on walking past the neighbor's dog?", "He's been jumping on guests again.",
                 "Any time after 3 works best.", "Follow-up from last week.", "She's been pulling hard on walks.",
                 "Can we practice the doorbell routine?", ""]


def to_dt(day, hhmm):
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def overlaps(start, end, busy):
    """True if [start, end) plus the travel gap on both sides touches any busy range."""
    return any(start < b_end + TRAVEL_GAP and end + TRAVEL_GAP > b_start for b_start, b_end in busy)


def add_schedule(db, now=None, rng=None):
    """Create the demo sessions. Returns the list of new session ids."""
    now = now or datetime.now()
    rng = rng or random.Random(480)          # fixed seed: the same calendar every time you run it
    today = now.date()
    first = today.replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    # Near the end of a month, keep going so the next two weeks still have sessions and requests.
    last = max(last, today + timedelta(days=A.BOOKING_DAYS_AHEAD))

    types = {r["name"]: r for r in db.execute("SELECT id, name, minutes FROM appointment_types")}
    dogs = db.execute("SELECT d.id, d.name, d.client_id FROM dogs d JOIN clients c ON c.id = d.client_id "
                      "WHERE lower(c.email) LIKE ? ORDER BY d.id", ("%" + A_DOMAIN,)).fetchall()
    if not dogs or not types:
        print("No demo dogs found. Run  python seed_demo_data.py  first.")
        return []
    # Dogs that already had (or have booked) their one-time consultation.
    consult = types.get("Behavioral Initial Consultation")
    had_consult = {r[0] for r in db.execute(
        "SELECT dog_id FROM sessions WHERE type_id = ? AND status IN ('requested','confirmed','completed')",
        (consult["id"],))} if consult else set()
    open_requests = {r[0]: r[1] for r in db.execute(
        "SELECT client_id, COUNT(*) FROM sessions WHERE status = 'requested' GROUP BY client_id")}
    last_seen = {}                            # dog id -> last date it got a session (spread them out)

    weekly = A.load_weekly(db)
    overrides = A.load_overrides(db, first, last)
    window_end = today + timedelta(days=A.BOOKING_DAYS_AHEAD)
    created = []

    day = first
    while day <= last:
        _mode, windows = A.day_availability(day, weekly, overrides)
        if not windows or rng.random() < 0.15:     # closed day, or a random quiet day
            day += timedelta(days=1)
            continue
        busy = [(datetime.fromisoformat(r[0]), datetime.fromisoformat(r[1])) for r in db.execute(
            "SELECT starts_at, ends_at FROM sessions WHERE date(starts_at) = ? "
            "AND status IN ('requested','confirmed','completed')", (day.isoformat(),))]

        for _ in range(rng.choice([1, 2, 2, 3])):
            # Pick a dog that hasn't been seen in the last 6 days, if possible.
            fresh = [d for d in dogs if (day - last_seen.get(d["id"], date.min)).days > 6]
            dog = rng.choice(fresh or dogs)
            if consult and dog["id"] not in had_consult and rng.random() < 0.35:
                appt = consult
            elif dog["id"] in had_consult and rng.random() < 0.6:
                appt = types["Behavioral Lesson"]
            else:
                appt = types["Basic Manners Lesson"]
            length = timedelta(minutes=appt["minutes"])

            # Every 15-minute start that fits inside an open window and doesn't clash.
            starts = []
            for w_start, w_end in windows:
                s = A.round_up_to_step(to_dt(day, w_start), A.SLOT_STEP_MINUTES)
                while s + length <= to_dt(day, w_end):
                    if not overlaps(s, s + length, busy):
                        starts.append(s)
                    s += timedelta(minutes=A.SLOT_STEP_MINUTES)
            if not starts:
                break
            tidy = [s for s in starts if s.minute in (0, 30)]   # people mostly book :00 or :30
            start = rng.choice(tidy or starts)
            end = start + length

            note = None
            request_note = None
            if start <= now:
                recent = (today - day).days <= 6
                status = "confirmed" if recent and rng.random() < NEEDS_NOTES_SHARE else "completed"
                if status == "completed":
                    note = rng.choice(NOTES[appt["name"]])
            elif start.date() < window_end and rng.random() < REQUEST_SHARE \
                    and open_requests.get(dog["client_id"], 0) < A.MAX_OPEN_REQUESTS:
                status = "requested"
                request_note = rng.choice(REQUEST_NOTES) or None
                open_requests[dog["client_id"]] = open_requests.get(dog["client_id"], 0) + 1
            else:
                status = "confirmed"

            cur = db.execute(
                "INSERT INTO sessions (client_id, dog_id, type_id, starts_at, ends_at, status, request_note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (dog["client_id"], dog["id"], appt["id"], start.strftime(A.DT_FORMAT),
                 end.strftime(A.DT_FORMAT), status, request_note))
            if note:
                db.execute("INSERT INTO session_notes (session_id, categories, notes) VALUES (?, ?, ?)",
                           (cur.lastrowid, *note))
            created.append(cur.lastrowid)
            busy.append((start, end))
            last_seen[dog["id"]] = day
            if appt is consult:
                had_consult.add(dog["id"])
        day += timedelta(days=1)
    return created


A_DOMAIN = "@example.com"


def open_slot_near(db, start, minutes, skip_id=None, days_back=21):
    """The closest open start time ON OR BEFORE `start` (same time of day if it fits, else
    the nearest one that does) that's inside the open hours and clashes with nothing.
    Searches back up to `days_back` days. Returns a datetime, or None."""
    length = timedelta(minutes=minutes)
    weekly = A.load_weekly(db)
    overrides = A.load_overrides(db, start.date() - timedelta(days=days_back), start.date())
    for back in range(days_back + 1):
        day = start.date() - timedelta(days=back)
        _mode, windows = A.day_availability(day, weekly, overrides)
        busy = [(datetime.fromisoformat(r[0]), datetime.fromisoformat(r[1])) for r in db.execute(
            "SELECT starts_at, ends_at FROM sessions WHERE date(starts_at) = ? AND id IS NOT ? "
            "AND status IN ('requested','confirmed','completed')", (day.isoformat(), skip_id))]
        options = []
        for w_start, w_end in windows:
            s = A.round_up_to_step(to_dt(day, w_start), A.SLOT_STEP_MINUTES)
            while s + length <= to_dt(day, w_end):
                if not overlaps(s, s + length, busy) and (back or s <= start):
                    options.append(s)
                s += timedelta(minutes=A.SLOT_STEP_MINUTES)
        if options:   # prefer the time of day closest to the original
            wanted = start.hour * 60 + start.minute
            return min(options, key=lambda s: abs(s.hour * 60 + s.minute - wanted))
    return None


def tidy_demo_history(db, skip_ids=()):
    """Move demo sessions that sit outside the open hours to the nearest open time before.
    Returns how many were moved."""
    weekly = A.load_weekly(db)
    moved = 0
    rows = db.execute(
        "SELECT s.id, s.starts_at, s.ends_at FROM sessions s JOIN clients c ON c.id = s.client_id "
        "WHERE lower(c.email) LIKE ? AND s.status IN ('confirmed','completed')", ("%" + A_DOMAIN,)).fetchall()
    for r in rows:
        if r["id"] in skip_ids:
            continue
        start, end = datetime.fromisoformat(r["starts_at"]), datetime.fromisoformat(r["ends_at"])
        _mode, windows = A.day_availability(start.date(), weekly, A.load_overrides(db, start.date(), start.date()))
        if any(to_dt(start.date(), a) <= start and end <= to_dt(start.date(), b) for a, b in windows):
            continue                                  # already inside the open hours
        new_start = open_slot_near(db, start, int((end - start).total_seconds() // 60), skip_id=r["id"])
        if new_start:
            db.execute("UPDATE sessions SET starts_at = ?, ends_at = ? WHERE id = ?",
                       (new_start.strftime(A.DT_FORMAT), (new_start + (end - start)).strftime(A.DT_FORMAT), r["id"]))
            moved += 1
    return moved


def main():
    db = sqlite3.connect(A.DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")   # so removing a session also removes its notes
    try:
        saved = db.execute("SELECT value FROM settings WHERE key = ?", (SETTING_KEY,)).fetchone()
        if "--remove" in sys.argv:
            if not saved:
                print("No demo schedule found. Nothing to remove.")
                return
            ids = [int(x) for x in saved["value"].split(",") if x]
            db.executemany("DELETE FROM sessions WHERE id = ?", [(i,) for i in ids])
            db.execute("DELETE FROM settings WHERE key = ?", (SETTING_KEY,))
            db.commit()
            print(f"Removed {len(ids)} demo sessions. Everything else is untouched.")
            return
        if saved:
            print("The demo schedule is already in. To redo it, run:  python seed_demo_schedule.py --remove")
            print("then run this again.")
            return
        moved = tidy_demo_history(db)
        if moved:
            print(f"Moved {moved} earlier demo sessions off closed days / outside your hours.")
        ids = add_schedule(db)
        if not ids:
            print("No sessions added. Check that your weekly hours are set in Settings and that")
            print("there are open days left this month, then run this again.")
        if ids:
            db.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (SETTING_KEY, ",".join(map(str, ids))))
            db.commit()
            counts = {r[0]: r[1] for r in db.execute(
                f"SELECT status, COUNT(*) FROM sessions WHERE id IN ({','.join('?' * len(ids))}) GROUP BY status", ids)}
            needs = db.execute(
                f"SELECT COUNT(*) FROM sessions s WHERE s.id IN ({','.join('?' * len(ids))}) AND s.status = 'confirmed' "
                "AND s.ends_at <= ? AND NOT EXISTS (SELECT 1 FROM session_notes n WHERE n.session_id = s.id)",
                (*ids, datetime.now().strftime(A.DT_FORMAT))).fetchone()[0]
            print(f"Added {len(ids)} demo sessions:")
            print(f"  {counts.get('completed', 0)} completed with notes")
            print(f"  {needs} past sessions still needing notes")
            print(f"  {counts.get('confirmed', 0) - needs} upcoming confirmed")
            print(f"  {counts.get('requested', 0)} pending requests to accept or decline")
            print("Remove them any time with:  python seed_demo_schedule.py --remove")
    finally:
        db.close()


if __name__ == "__main__":
    main()
