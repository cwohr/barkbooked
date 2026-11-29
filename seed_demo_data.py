"""Demo data for BarkBooked: 20 fictional clients (plus two deliberate duplicates of Linda, with dogs) for testing and for recording a video.

Run from the project folder (the one with app.py), with your virtual environment active:

    python seed_demo_data.py            # adds the demo clients, their dogs, and some past
                                        #   sessions with notes (Step 8) for a few of the dogs
    python seed_demo_data.py --remove   # deletes them again (asks you to type YES first)

Everything here is fictional and can't reach a real person:
  - emails all end in @example.com, a domain reserved for examples that cannot receive mail
  - phone numbers all end in 555-01xx, the range reserved for fictional use
  - home addresses are all in Seymour's Bay, a made-up town
The names are inspired by TV characters; the dogs, breeds, and birthdays are made up.
Running the add command twice is safe: clients that already exist are skipped, and a dog
that already has past sessions doesn't get the sample history again. Demo clients added
before Step 11 get their home address filled in (only if it's still blank).
"""
import sqlite3
import sys
from datetime import datetime, timedelta

import app as A   # reuse the app's own database location

DEMO_DOMAIN = "@example.com"

# (client name, email, phone exactly as a person might type it, [(dog name, breed, birth date), ...])
# The phones are typed in a mix of styles on purpose: the app's phone formatting
# should show every one of them as (401) 555-0101.
DEMO_CLIENTS = [
    ("Bob Belcher",        "bob.belcher@example.com",       "(401) 555-0101", [("Burger",      "English Bulldog",          "2019-03-14")]),
    ("Linda Belcher",      "linda.belcher@example.com",     "(401) 555-0102", [("Chardonnay",  "Golden Retriever",         "2021-06-02"),
                                                                                ("Merlot",      "Labrador Retriever",       "2023-01-20")]),
    ("Tina Belcher",       "tina.belcher@example.com",      "401-555-0103",   [("Pony",        "Greyhound",                "2022-09-09")]),
    ("Gene Belcher",       "gene.belcher@example.com",      "401-555-0104",   [("Beefsquatch", "Great Pyrenees",           "2020-11-30")]),
    ("Louise Belcher",     "louise.belcher@example.com",    "4015550105",     [("Kuchi",       "Chihuahua",                "2018-07-04"),
                                                                                ("Bunny",       "Jack Russell Terrier",     "2024-02-10")]),
    ("Teddy Marsh",        "teddy.marsh@example.com",       "(401) 555-0106", [("Rufus",       "Beagle",                   "2016-05-21")]),
    ("Mort Delaney",       "mort.delaney@example.com",      "401.555.0107",   [("Casper",      "Standard Poodle",          "2017-10-31")]),
    ("Tammy Larsen",       "tammy.larsen@example.com",      "(401) 555-0108", [("Cupcake",     "Pomeranian",               "2023-08-18")]),
    ("Zeke Barnes",        "zeke.barnes@example.com",       "401-555-0109",   [("Tank",        "Pit Bull Terrier mix",     "2021-04-12"),
                                                                                ("Tiny",        "Dachshund",                "2022-12-25")]),
    ("Rudy Wallace",       "rudy.wallace@example.com",      "4015550110",     [("Nugget",      "Mixed breed",              "2015-02-08")]),
    ("Gayle Carter",       "gayle.carter@example.com",      "(401) 555-0111", [("Biscuit",     "Cocker Spaniel",           "2019-09-27")]),
    ("Jimmy Pesto",        "jimmy.pesto@example.com",       "(508) 555-0112", [("Marco",       "Italian Greyhound",        "2018-06-15"),
                                                                                ("Polo",        "Cane Corso",               "2020-01-09"),
                                                                                ("Gnocchi",     "Havanese",                 "2024-05-05")]),
    ("Jimmy Pesto Jr.",    "jimmy.pesto.jr@example.com",    "508-555-0113",   [("Dusty",       "Australian Shepherd",      "2022-03-03")]),
    ("Andy Pesto",         "andy.pesto@example.com",        "(617) 555-0114", [("Waffles",     "Pembroke Welsh Corgi",     "2021-07-19")]),
    ("Ollie Pesto",        "ollie.pesto@example.com",       "617-555-0115",   [("Pancake",     "Pembroke Welsh Corgi",     "2021-07-19")]),
    ("Calvin Fischoeder",  "calvin.fischoeder@example.com", "(212) 555-0116", [("Mr. Fluffington", "Shih Tzu",             "2014-11-11")]),
    ("Felix Fischoeder",   "felix.fischoeder@example.com",  "310-555-0117",   [("Trixie",      "Whippet",                  "2020-05-30")]),
    ("Hugo Habercore",     "hugo.habercore@example.com",    "(720) 555-0118", [("Frodo",       "Bernese Mountain Dog",     "2019-12-12")]),
    ("Jocelyn Pesto",      "jocelyn.pesto@example.com",     "512-555-0119",   [("Duchess",     "Maltese",                  "2017-03-23")]),
    # A deliberate duplicate for showing Merge (Step 10): Linda registered again with a typo,
    # a different email, the same phone, and her dog's name misspelled.
    ("Linda Belchr",       "linda.b@example.com",           "401 555 0102",   [("Chardonay",   "Golden Retriever",         None)]),
    # A second duplicate (Step 12) so the merge list has something to sort: Linda signed up
    # a THIRD time with a different spelling, so she now has two possible duplicates.
    ("Lynda Belcher",      "lyndabelcher@example.com",      "401.555.0102",   [("Merlot",      "Labrador Retriever",       None)]),
    ("Gretchen Bright",    "gretchen.bright@example.com",   "(404) 555-0120", [("Sparkle",     "Labradoodle",              "2022-10-05"),
                                                                                ("Glitter",     "Labradoodle",              "2022-10-05")]),
]


# Home addresses for the in-home visits (Step 11), by email. Seymour's Bay is a made-up town.
# Linda's duplicate profile has the same address, so Merge also suggests "same address".
DEMO_ADDRESSES = {
    "bob.belcher@example.com":       ("12 Ocean Ave, Seymour's Bay, RI 02900", "Restaurant is downstairs. Use the side door on the left."),
    "linda.belcher@example.com":     ("12 Ocean Ave, Seymour's Bay, RI 02900", "Side door on the left. Two dogs, Merlot jumps."),
    "linda.b@example.com":           ("12 Ocean Ave, Seymour's Bay, RI 02900", None),
    "lyndabelcher@example.com":      ("12 Ocean Ave, Seymour's Bay, RI 02900", None),
    "tina.belcher@example.com":      ("12 Ocean Ave, Seymour's Bay, RI 02900", None),
    "gene.belcher@example.com":      ("12 Ocean Ave, Seymour's Bay, RI 02900", None),
    "louise.belcher@example.com":    ("12 Ocean Ave, Seymour's Bay, RI 02900", "Kuchi barks at the door bell, please text instead."),
    "teddy.marsh@example.com":       ("48 Wharf St, Seymour's Bay, RI 02900", "Truck in the driveway, park on the street."),
    "mort.delaney@example.com":      ("14 Ocean Ave, Seymour's Bay, RI 02900", "Next door to the restaurant, front entrance."),
    "tammy.larsen@example.com":      ("305 Harbor View Dr, Seymour's Bay, RI 02900", None),
    "zeke.barnes@example.com":       ("77 Kings Head Rd, Seymour's Bay, RI 02900", "Gate code 4417. Tank stays behind the baby gate until we start."),
    "rudy.wallace@example.com":      ("9 Lighthouse Ln, Apt 2B, Seymour's Bay, RI 02900", "Buzz 2B. Elevator is slow."),
    "gayle.carter@example.com":      ("221 Boardwalk Way, Seymour's Bay, RI 02900", None),
    "jimmy.pesto@example.com":       ("1 Pesto Pl, Seymour's Bay, RI 02900", "Circular drive, ring the bell at the big double doors."),
    "jimmy.pesto.jr@example.com":    ("1 Pesto Pl, Seymour's Bay, RI 02900", None),
    "andy.pesto@example.com":        ("1 Pesto Pl, Seymour's Bay, RI 02900", None),
    "ollie.pesto@example.com":       ("1 Pesto Pl, Seymour's Bay, RI 02900", None),
    "calvin.fischoeder@example.com": ("500 Wonder Wharf Rd, Seymour's Bay, RI 02900", "Park by the carousel. The office is upstairs."),
    "felix.fischoeder@example.com":  ("502 Wonder Wharf Rd, Seymour's Bay, RI 02900", None),
    "hugo.habercore@example.com":    ("63 Inspector Ct, Seymour's Bay, RI 02900", None),
    "jocelyn.pesto@example.com":     ("88 Seagull Cir, Seymour's Bay, RI 02900", None),
    "gretchen.bright@example.com":   ("140 Dune Rd, Seymour's Bay, RI 02900", "Blue house, back porch entrance."),
}


def fill_addresses(db):
    """Give demo clients their address, but never overwrite one already typed in. Returns how many."""
    filled = 0
    for email, (address, arrival) in DEMO_ADDRESSES.items():
        cur = db.execute("UPDATE clients SET address = ?, arrival_notes = COALESCE(arrival_notes, ?) "
                         "WHERE lower(email) = ? AND (address IS NULL OR address = '')",
                         (address, arrival, email))
        filled += cur.rowcount
    return filled


# Past sessions with trainer notes, so the dog history pages have something to show.
# (dog name, days ago, start "HH:MM", appointment type, categories, notes)
# notes=None means a confirmed session that's over but has NO notes yet: it shows up
# under "Needs Notes" on the Dashboard.
DEMO_HISTORY = [
    ("Tank", 28, "10:00", "Behavioral Initial Consultation", "Leash Reactivity,Dog Reactivity",
     "Reacts to dogs at about 40 ft (lunging, barking). Owner uses a retractable leash. "
     "Switched to a 6 ft leash and front-clip harness. Started engage-disengage at distance.\n"
     "Homework: 5 min of engage-disengage on quiet streets, daily."),
    ("Tank", 21, "10:00", "Behavioral Lesson", "Leash Reactivity,Loose-Leash Walking",
     "Threshold down to about 30 ft. Recovered in under 5 seconds after one bark. "
     "Owner's timing with treats much better. Added U-turns."),
    ("Tank", 14, "10:00", "Behavioral Lesson", "Leash Reactivity,Recall",
     "Walked past a neighbor's dog across the street with no reaction. Introduced "
     "a 'let's go' cue and started recall on a long line in the backyard."),
    ("Tank", 7, "10:00", "Behavioral Lesson", "Leash Reactivity",
     "Had a setback: off-leash dog ran up on him on Sunday. Back to 40 ft for this week. "
     "Owner was calm and used the U-turn well."),
    ("Burger", 20, "14:00", "Basic Manners Lesson", "Basic Cues,Jumping",
     "Sit and down solid in the kitchen. Jumps on guests at the door: started "
     "four-on-the-floor with a leash on at the door. Bob tends to repeat cues."),
    ("Burger", 6, "14:00", "Basic Manners Lesson", "Jumping,Loose-Leash Walking",
     "Jumping is much better with family, still happens with new people. "
     "Started loose-leash walking in the driveway."),
    ("Kuchi", 18, "11:00", "Behavioral Initial Consultation", "Resource Guarding,Fear/Anxiety",
     "Guards food bowl and stolen tissues (stiffening, growl, one air snap). No bites. "
     "Management plan: feed in a crate, no taking items from her. Started trade-up game."),
    ("Kuchi", 4, "11:00", "Behavioral Lesson", "Resource Guarding",
     "Trading reliably for low-value items. Louise practicing 'drop it' with chicken. "
     "Keep management in place for now."),
    ("Waffles", 1, "09:00", "Basic Manners Lesson", None, None),
    ("Chardonay", 10, "15:00", "Basic Manners Lesson", "Basic Cues,Jumping",
     "Booked under Linda's second account. Sit and wait at the door improving; still jumps on kids."),
]


def seed_history(db):
    """Add DEMO_HISTORY for any demo dog that has no sessions yet. Returns how many were added."""
    types = {r[1]: (r[0], r[2]) for r in db.execute("SELECT id, name, minutes FROM appointment_types")}
    has_sessions = {r[0] for r in db.execute("SELECT DISTINCT dog_id FROM sessions WHERE dog_id IS NOT NULL")}
    today = datetime.now().date()
    added = 0
    for dog_name, days_ago, start, type_name, categories, notes in DEMO_HISTORY:
        dog = db.execute("SELECT d.id, d.client_id FROM dogs d JOIN clients c ON c.id = d.client_id "
                         "WHERE d.name = ? AND lower(c.email) LIKE ?",
                         (dog_name, "%" + DEMO_DOMAIN)).fetchone()
        if dog is None or dog[0] in has_sessions or type_name not in types:
            continue
        type_id, minutes = types[type_name]
        starts = datetime.combine(today - timedelta(days=days_ago), datetime.strptime(start, "%H:%M").time())
        ends = starts + timedelta(minutes=minutes)
        status = "confirmed" if notes is None else "completed"
        cur = db.execute("INSERT INTO sessions (client_id, dog_id, type_id, starts_at, ends_at, status) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (dog[1], dog[0], type_id, starts.strftime(A.DT_FORMAT),
                          ends.strftime(A.DT_FORMAT), status))
        if notes is not None:
            db.execute("INSERT INTO session_notes (session_id, categories, notes) VALUES (?, ?, ?)",
                       (cur.lastrowid, categories, notes))
        added += 1
    return added


def seed():
    """Add the demo clients, their dogs, and sample history.
    Returns (clients_added, clients_skipped, sessions_added)."""
    added = skipped = 0
    db = sqlite3.connect(A.DATABASE)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        for name, email, phone, dogs in DEMO_CLIENTS:
            # Skip anyone who's already there, so running this twice doesn't duplicate people.
            if db.execute("SELECT 1 FROM clients WHERE lower(email) = ?", (email,)).fetchone():
                skipped += 1
                continue
            cur = db.execute("INSERT INTO clients (full_name, email, phone) VALUES (?, ?, ?)",
                             (name, email, phone))
            db.executemany("INSERT INTO dogs (client_id, name, breed, birth_date) VALUES (?, ?, ?, ?)",
                           [(cur.lastrowid, *dog) for dog in dogs])
            added += 1
        addresses_filled = fill_addresses(db)
        sessions_added = seed_history(db)
        db.commit()
    finally:
        db.close()
    return added, skipped, sessions_added, addresses_filled


def remove(ask=input):
    """Delete every client whose email ends in @example.com (plus their dogs, sessions,
    and any login they registered). Asks for a typed YES first. Returns how many were deleted."""
    db = sqlite3.connect(A.DATABASE)
    try:
        db.execute("PRAGMA foreign_keys = ON")   # lets deleting a client also remove their dogs/sessions
        found = db.execute("SELECT id, user_id FROM clients WHERE lower(email) LIKE ?",
                           ("%" + DEMO_DOMAIN,)).fetchall()
        if not found:
            print("No demo clients found. Nothing to remove.")
            return 0
        answer = ask(f"This permanently deletes {len(found)} demo clients with email addresses ending "
                     f"in {DEMO_DOMAIN}, plus their dogs and any sessions. Type YES to continue: ")
        if answer.strip() != "YES":
            print("Cancelled. Nothing was deleted.")
            return 0
        db.execute("DELETE FROM clients WHERE lower(email) LIKE ?", ("%" + DEMO_DOMAIN,))
        for _client_id, user_id in found:        # also remove any client logins that were registered
            if user_id:
                db.execute("DELETE FROM users WHERE id = ? AND role = 'client'", (user_id,))
        db.commit()
        return len(found)
    finally:
        db.close()


if __name__ == "__main__":
    if "--remove" in sys.argv:
        print(f"Removed {remove()} demo clients.")
    else:
        added, skipped, sessions_added, addresses_filled = seed()
        dogs = sum(len(c[3]) for c in DEMO_CLIENTS)
        print(f"Added {added} demo clients ({skipped} already existed). The full set has {dogs} dogs.")
        print(f"Added {sessions_added} past demo sessions with notes (for Tank, Burger, Kuchi, Waffles, and Chardonay).")
        print(f"Filled in {addresses_filled} demo home addresses.")
        print("Remove them any time with:  python seed_demo_data.py --remove")
