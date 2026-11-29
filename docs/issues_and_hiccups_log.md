# BarkBooked: Design and Build Log

A running list of real-world problems found while building, what was done about each, and what moved to version 2.

## Real-world issues (found by thinking like a trainer)

| Date | Issue | What we did | Status |
|---|---|---|---|
| Oct 14 | Clients sign up twice (misspelled name, second email), so their dogs and history get split across two profiles. | **Merge Clients** (Step 10). It suggests likely duplicates (same phone, similar name or email), lets the trainer pick which name, email, phone and login to keep, and combines a dog entered twice so its notes end up in one history. | Built |
| Oct 14 | Sometimes the trainer just makes a mistake and needs to delete a profile and start over. | **Delete Client** (Step 10). It's in a red box on the client page, says exactly what will be deleted (dogs, sessions, notes, login), and asks first. It also points to Merge when the profile is really a duplicate. | Built |
| Oct 14 | A registered client forgets their password (Charles hit this himself while testing: he couldn't remember the test client's login). | **Reset codes** (Step 10). The trainer clicks Create Reset Code on the client page, gives the client the code, and the client sets a new password at /reset. The email stays the same, and the code works once. | Built |
| Oct 14 | The trainer forgets their own password, and there's no email to send a reset link to. | **Reset command** (Step 10): run `python reset_trainer_password.py` on the computer the app lives on. Having access to that computer (or the server, once it's online) is the proof of identity, the same approach Django uses. Settings also has a **Change Password** box for when you know the current one. | Built |
| Oct 14 | Self-serve "Forgot password?" by email, without involving the trainer. | Needs an email service, the same one reminders would use. | Version 2 |
| Oct 20 | Every session is an in-home visit, but clients had no address, so the trainer couldn't see where to drive. | **Home address and arrival notes** (Step 11). Added to Add/Edit Client and shown on the client page, each session page (with an Open in Maps link and the client's phone), today's sessions on the Dashboard, pending requests, and the calendar day page. Clients see the address on My Sessions and on the booking form, so they can flag a wrong one. Merge lets the trainer pick which address to keep and suggests "same address" duplicates. | Built |
| Oct 20 | Clients can't change their own address (they have to tell the trainer). | Kept trainer-only on purpose for the MVP, so the address on file is the one the trainer checked. | Version 2 |
| Oct 14 | Same dog entered twice under ONE client. | Not handled yet; merge only combines dogs across two clients. | Idea for later |

## Refine phase: changes from feedback (Step 12, Nov 17)

| Who | Feedback | What we did | Status |
|---|---|---|---|
| Prof. Hopkins | Sort possible duplicates so the entry with the most duplicates is on top. | The Clients page now has a **Possible duplicates** box, with the client who has the most possible duplicates first. On the Merge screen, suggestions are sorted strongest match first, with a "3 matches" count. | Built |
| Prof. Hopkins | Validate the invite code first, then confirm the email (already filled in) and set a password + confirm. | **Sign-up is now two screens.** Screen 1 asks only for the code. Screen 2 greets the client by name, fills in the email the trainer has on file, and asks for password + confirm. | Built |
| James | The date and the pending-requests note blur together under the greeting; make the notification stand out. | The date is its own label above the greeting, and pending requests are a bold white alert with the count and a Review button. The Pending tile gets an outline, and Pending Requests moved to the top of the page. | Built |
| Briana | Replace the second color scheme with a dark mode (bright white screens hurt with astigmatism). | **Added dark mode** instead of replacing Clean Command, because Antonio and Prof. Hopkins both liked the blue look. Each person turns it on for their own screen (clients too), and it works with either look. | Built |
| Briana | A thin line and the banner's corners showed on the right side. | Removed the glossy strip along the top of the Dashboard banner and moved the paw inside the corners. Couldn't reproduce the exact screen-share view. | Fixed (best guess) |
| Antonio | Resource articles/videos for clients by behavior topic. | Good idea that fits the session-note categories (Recall, Leash Reactivity...). Not enough time before Dec 4. | Version 2 |
| Antonio | Travel buffer between in-home sessions matters. | Still planned for version 2 (it's only in the demo schedule script). | Version 2 |
| Prof. Hopkins | Use the two looks to tell trainer and client screenshots apart in the case study. | Case-study idea, no code change needed. | For the case study |

Also finished the two leftover MVP items: a **Coming Up** list (next 7 days of confirmed sessions) on the Dashboard, and **Accept/Decline right on the calendar day page**.

## Build hiccups and decisions

- **Session notes (Step 8):** the session_notes table had sat unused since the start. "Completed" sessions would have vanished from the calendar and dashboard, because those pages only looked for "Confirmed", so they were updated. Past demo sessions can't be booked through the app, so the demo script creates them directly.
- **Styling (Step 9):** the first pass was too safe ("pretty boring"). The second leaned into the mood board's bold color blocking. The bright orange failed contrast for white button text, so buttons use a deeper orange. The board's cream read pink on screen. The emoji paw looked different on every computer, so it became an SVG.
- **Accessibility:** an automated WCAG scan caught light gray text that looked fine but failed contrast, plus a missing heading and an unlabeled table column on the login page. All fixed, with 0 violations now.
- **Terminal confusion:** a running app "freezes" the VS Code terminal (Ctrl+C stops it). Running commands from the wrong folder (BarkBooked instead of barkbooked_flask) made venv activation fail.
- **Merge design choice:** a merge can't be undone, so nothing changes until a confirm step, and everything happens in one database transaction: either all of it happens, or none of it does.
- **Addresses (Step 11):** the clients table never had an address, a big gap for an in-home business that the build plan missed. Existing databases get the two new columns automatically when the app starts, and the demo script fills in made-up addresses (Seymour's Bay) without overwriting any you typed. Arrival notes (gate codes, parking) became their own field because a trainer needs them at the door, not buried in a session note.
- **Duplicate check was too eager (Step 12):** sorting the duplicates made a problem obvious. Family members who share a house (all the Belchers live at 12 Ocean Ave) showed up as "duplicates", and Tina/Linda Belcher matched as "similar name" because their last names are the same. Now "same address" alone isn't enough, and "similar name" also needs similar first names. Linda/Lynda still matches.
- **Name clash (Step 12):** the dark mode setting was first called `mode`, which the calendar day page already used for "closed / custom / weekly", so the day page lost dark mode. An automated check caught it and the setting was renamed.
