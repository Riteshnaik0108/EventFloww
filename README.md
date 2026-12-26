# EventFlow (Phases 1-5)

Built so far: dashboard, events (categories, posters, sub-events), registration (individual + group),
QR tickets, check-in scanner, budget & expenses, vendors, **volunteers** and **event scheduling**.

## Run it
Mac / Linux:  `bash run.sh`      Windows: double-click `run.bat`
Then open http://127.0.0.1:8000/

(Already have a virtual environment with Django, Pillow and reportlab?
`source venv/bin/activate` then `python manage.py runserver`.)

## Demo logins
| Role | Username | Password |
|---|---|---|
| Super Admin | `admin` | `admin12345` |
| Event Manager | `manager` or `priya` | `demo12345` |
| Volunteer | `volunteer` (booked on shifts, can scan tickets), `anjali`, `rahul`, `sana`, `kabir`, `tara`, `neil`, `meera` | `demo12345` |
| Participant | `guest1` ... `guest30` | `demo12345` |

These are demo passwords. Change them before putting the site anywhere public.

## Keep your own data (upgrading from Phase 4)
1. Copy your old `db.sqlite3` and `media/` folder into this folder (replace the ones here).
2. Run `python manage.py migrate` (adds the volunteer and schedule tables, keeps everything else).
3. Optional demo volunteers, shifts, speakers and agendas: `python manage.py seed_demo`
   (it only adds them when no shifts / speakers exist yet).

## Good to know
- Volunteers can only scan tickets at events where they are booked on a shift.
- Rooms and speakers cannot be double-booked; a volunteer cannot hold two overlapping shifts.
- Every event has an agenda page and a downloadable calendar file (.ics).

## Useful commands
- Run all tests: `python manage.py test`
- Reset demo data: delete `db.sqlite3` and `media/`, then `python manage.py migrate`, `python manage.py seed_demo`, `python manage.py createsuperuser`
