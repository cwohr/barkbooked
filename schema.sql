-- BarkBooked schema for SQLite (MVP: single trainer, "make it work for client #1").
-- If multi-tenant ever comes back, add a trainer_id column to clients,
-- availability, and sessions.
-- SQLite stores dates/times as text in "YYYY-MM-DD HH:MM:SS" format.

PRAGMA foreign_keys = ON;

-- Everyone who can log in (trainer now, clients later).
CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  email         TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,                 -- never store plain passwords
  role          TEXT NOT NULL CHECK (role IN ('trainer','client')),
  full_name     TEXT NOT NULL,
  created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

-- A client (the dog's owner). user_id links to a login once they register.
CREATE TABLE IF NOT EXISTS clients (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  full_name  TEXT NOT NULL,
  email      TEXT,
  phone      TEXT,
  invite_code TEXT,                 -- one-time code the trainer gives a client so they can register
  address    TEXT,                  -- home address: every session is an in-home visit
  arrival_notes TEXT,               -- gate code, parking, where to knock
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_invite ON clients(invite_code);

CREATE TABLE IF NOT EXISTS dogs (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  breed      TEXT,
  birth_date TEXT
);

-- Weekly open windows the trainer sets (0 = Sunday ... 6 = Saturday).
CREATE TABLE IF NOT EXISTS availability (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
  start_time  TEXT NOT NULL,                   -- "HH:MM"
  end_time    TEXT NOT NULL
);

-- The request -> confirm flow lives in the status column.
CREATE TABLE IF NOT EXISTS sessions (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id    INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  dog_id       INTEGER REFERENCES dogs(id) ON DELETE SET NULL,
  type_id      INTEGER REFERENCES appointment_types(id),   -- which kind of appointment
  starts_at    TEXT NOT NULL,
  ends_at      TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'requested'
               CHECK (status IN ('requested','confirmed','declined','cancelled','completed')),
  request_note TEXT,
  created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

-- The trainer's notes on what happened in a session (Step 8). Trainer-only.
CREATE TABLE IF NOT EXISTS session_notes (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  categories TEXT,                             -- e.g. "Leash Reactivity,Recall"
  notes      TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- One notes row per session; saving again updates it instead of adding another.
CREATE UNIQUE INDEX IF NOT EXISTS idx_session_notes_session ON session_notes(session_id);

-- One row per date the trainer has changed from the weekly schedule.
--   mode 'closed' = no availability that day
--   mode 'custom' = use the windows in day_override_windows instead of the weekly hours
-- A date with NO row simply follows the weekly schedule (the availability table).
CREATE TABLE IF NOT EXISTS day_overrides (
  day  TEXT PRIMARY KEY,                       -- "YYYY-MM-DD"
  mode TEXT NOT NULL CHECK (mode IN ('closed', 'custom'))
);

CREATE TABLE IF NOT EXISTS day_override_windows (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  day        TEXT NOT NULL REFERENCES day_overrides(day) ON DELETE CASCADE,
  start_time TEXT NOT NULL,                    -- "HH:MM"
  end_time   TEXT NOT NULL
);

-- The kinds of appointment a client can request. Stored as DATA (not hard-coded),
-- so adding a fourth type later is just a new row, not a code change.
CREATE TABLE IF NOT EXISTS appointment_types (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL UNIQUE,
  minutes      INTEGER NOT NULL CHECK (minutes > 0),     -- how long it runs
  once_per_dog INTEGER NOT NULL DEFAULT 0,               -- 1 = a dog can only ever book this once
  rate_cents   INTEGER,                                  -- price in cents; NULL until the trainer sets it
  sort_order   INTEGER NOT NULL DEFAULT 0
);

-- Trainer-editable settings (key/value). Right now: contact_phone and contact_email,
-- shown to clients so they know how to reach the trainer. More keys can be added later
-- (business name, etc.) without changing the table.
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
