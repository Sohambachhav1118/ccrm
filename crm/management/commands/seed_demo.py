"""Demo data. Every college, person and agreement here is invented."""
import random
from datetime import datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm import pulse
from crm.models import TRACKED, AuditLog, College, Contact, Enquiry, Event, EventGuest, FollowUp, MoU, StudentEngagement

DEMO_PASSWORD = "ccrm-demo-2026"
STAFF = (
    ("admin", "Meera", "Raghavan", None),
    ("manager", "Arjun", "Nair", "Manager"),
    ("coordinator", "Divya", "Selvam", "Coordinator"),
    ("coordinator2", "Farhan", "Qureshi", "Coordinator"),
    ("viewer", "Leela", "Thomas", "Viewer"),
)
NAMES = (
    "Kaveri Valley Institute of Technology", "Blue Hills Engineering College", "Marudham College of Arts and Science",
    "Deccan Lakeside University", "Palar School of Management", "Coromandel Polytechnic College",
    "Sahyadri Institute of Computing", "Godavari Women's College", "Vembanad Technical University",
    "Nandi Ridge College of Engineering", "Chilika Institute of Science", "Tungabhadra Business School",
    "Silent Valley Arts College", "Malwa Plains Institute of Technology", "Konkan Coast Engineering College",
    "Aravali School of Design and Computing", "Periyar Riverside College", "Hoysala Institute of Technology",
    "Satpura College of Engineering", "Krishna Delta University", "Yercaud Hill Polytechnic",
    "Narmada Institute of Management", "Pulicat Bay College", "Anamalai Foothills Engineering College",
)
PLACES = (
    ("Tiruchirappalli", "Tamil Nadu"), ("Coimbatore", "Tamil Nadu"), ("Madurai", "Tamil Nadu"),
    ("Hyderabad", "Telangana"), ("Vellore", "Tamil Nadu"), ("Chennai", "Tamil Nadu"), ("Pune", "Maharashtra"),
    ("Rajahmundry", "Andhra Pradesh"), ("Kochi", "Kerala"), ("Bengaluru", "Karnataka"), ("Bhubaneswar", "Odisha"),
    ("Hubballi", "Karnataka"),
)
KINDS = {"Arts": "arts_science", "Women": "arts_science", "Management": "management", "Business": "management",
         "Polytechnic": "polytechnic", "University": "university"}
FIRST = ("Anitha", "Suresh", "Kavya", "Ramesh", "Priya", "Joseph", "Lakshmi", "Imran", "Deepa", "Vikram", "Nisha",
         "Gopal", "Revathi", "Sanjay", "Fathima", "Harish")
LAST = ("Krishnan", "Menon", "Reddy", "Iyer", "Patil", "Das", "Joshi", "Pillai", "Rao", "Mathew", "Naidu", "Khan")
POSTS = (("Principal", "Administration"), ("Placement officer", "Training and placement"),
         ("Head of department", "Computer science"), ("Dean of industry relations", "Corporate relations"))
WORKSHOPS = (("Hands-on machine learning", "Python, scikit-learn"), ("Parallel computing basics", "MPI, OpenMP"),
             ("Chip design with open tools", "Verilog, OpenROAD"), ("Building data pipelines", "SQL, Airflow"),
             ("First steps in quantum computing", "Qiskit, linear algebra"))
EVENTS = (("Campus recruitment drive", "campus_drive"), ("Careers in high-performance computing", "guest_lecture"),
          ("24-hour AI hackathon", "hackathon"), ("Industry readiness seminar", "seminar"),
          ("Data centre visit", "industry_visit"))
PROGRAMMES = (("Summer internship", "internship"), ("Graduate placement", "placement"),
              ("Final-year industry projects", "project"), ("AI engineer training", "training"),
              ("Alumni mentoring circle", "mentoring"))
ENQUIRIES = ("Can we host the next AI workshop?", "Internship places for third-year students",
             "Request for a guest lecturer in March", "Certificate copies for last batch",
             "Lab equipment under the MoU", "Dates for the campus drive")
FOLLOWUPS = (("Share the workshop syllabus", "email"), ("Confirm the hall and projector", "call"),
             ("Collect the student shortlist", "email"), ("Meet the new principal", "visit"),
             ("Send the internship offer letters", "task"), ("Review this term's programme", "meeting"))
OUTCOMES = ("Agreed dates and sent a written summary.", "They will confirm with the department by Friday.",
            "Shortlist received, 34 students.", "Good meeting. They want a second workshop.")


class Command(BaseCommand):
    help = "Load demo data: staff accounts for each role and linked records for every area."

    def add_arguments(self, parser):
        parser.add_argument("--colleges", type=int, default=len(NAMES), help="Use 5000 to try the app at volume.")
        parser.add_argument("--reset", action="store_true", help="Delete every existing CCRM record first.")

    @transaction.atomic
    def handle(self, *args, colleges, reset, **options):
        if not settings.DEBUG:
            raise CommandError("Demo accounts share a published password. Refusing to load them outside debug mode.")
        if colleges < 1:
            raise CommandError("--colleges must be 1 or more.")
        if College.objects.exists():
            if not reset:
                raise CommandError("There are already colleges here. Use --reset to delete them and start again.")
            for model in (AuditLog, *reversed(TRACKED)):
                # _raw_delete skips the signals that would log and rescore every deletion.
                rows = model.objects.all()
                rows._raw_delete(rows.db)

        self.random = random.Random(7)
        self.today = timezone.localdate()
        self.staff = self.make_staff()
        self.make_records(colleges)
        for college in College.objects.filter(stage="partner").iterator(chunk_size=500):
            pulse.refresh(college)
        self.stdout.write(self.style.SUCCESS(
            f"Loaded {colleges} colleges and {len(STAFF)} staff accounts. "
            f"Sign in as {', '.join(s[0] for s in STAFF)}. The shared password is in the README."
        ))

    def make_staff(self):
        staff = {}
        for username, first, last, role in STAFF:
            user, created = get_user_model().objects.get_or_create(
                username=username,
                defaults={"first_name": first, "last_name": last, "email": f"{username}@example.com",
                          "is_staff": role is None, "is_superuser": role is None},
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save()
                if role:
                    user.groups.add(Group.objects.get(name=role))
            staff[username] = user
        return staff

    def day(self, low, high):
        return self.today + timedelta(days=self.random.randint(low, high))

    def make_records(self, total):
        pick, chance = self.random.choice, self.random.random
        owners = [self.staff[name] for name in ("manager", "coordinator", "coordinator2")]
        colleges, moods = [], []
        for n in range(total):
            base = NAMES[n % len(NAMES)]
            city, state = PLACES[n % len(PLACES)] if n < len(NAMES) else pick(PLACES)
            # Two thirds partners. The mood decides how well each relationship is looked after.
            stage = "partner" if n % 3 != 2 else pick(["prospect", "in_discussion", "in_discussion", "paused"])
            moods.append(("cared_for", "steady", "steady", "neglected")[n % 4])
            colleges.append(College(
                name=base if n < len(NAMES) else f"{base}, {city} {n}",
                code="".join(w[0] for w in base.split() if w[0].isupper())[:5] + f"{n + 1:02d}",
                kind=next((kind for word, kind in KINDS.items() if word in base), "engineering"),
                city=city, state=state, website=f"https://college{n + 1}.example.com", stage=stage,
                student_strength=self.random.randrange(800, 9000, 50), owner=owners[n % 3],
            ))
        College.objects.bulk_create(colleges, batch_size=500)

        contacts, mous, events, engagements, enquiries = [], [], [], [], []
        for n, (college, mood) in enumerate(zip(colleges, moods)):
            partner = college.stage == "partner"
            for i, (post, department) in enumerate(self.random.sample(POSTS, pick([2, 3]))):
                first, last = pick(FIRST), pick(LAST)
                contacts.append(Contact(
                    college=college, name=f"Dr {first} {last}" if post != "Placement officer" else f"{first} {last}",
                    designation=post, department=department, is_primary=i == 0,
                    email=f"{first}.{last}@college{n + 1}.example.com".lower(),
                    phone=f"+91 90000 {self.random.randint(10000, 99999)}",
                ))
            if partner:
                left = {"cared_for": (200, 700), "steady": (20, 300), "neglected": (-120, 60)}[mood]
                ends = self.day(*left)
                starts = ends - timedelta(days=1095)
                mous.append(MoU(
                    college=college, reference=f"MOU-{starts.year}-{n + 1:03d}", status="signed",
                    title=pick(["Skills and placement partnership", "Centre of excellence", "Internship agreement"]),
                    signed_on=starts - timedelta(days=12), starts_on=starts, expires_on=ends,
                    scope="Two workshops a year, internship places and a shared project lab.",
                ))
            elif college.stage == "in_discussion":
                mous.append(MoU(
                    college=college, reference=f"MOU-{self.today.year}-{n + 1:03d}", title="First partnership agreement",
                    status=pick(["draft", "in_review"]), starts_on=self.today + timedelta(days=30),
                    expires_on=self.today + timedelta(days=30 + 1095),
                ))
            past = {"cared_for": 4, "steady": 2, "neglected": 1}[mood] if partner else 0
            for i in range(past):
                first_day = {"cared_for": -25, "steady": -70, "neglected": -220}[mood]
                events.append(self.event(college, self.day(first_day - 40 - i * 60, first_day - i * 60), done=True))
            if partner and mood != "neglected" or chance() < 0.3:
                events.append(self.event(college, self.day(2, 45), done=False))
            for i in range(past):
                began = self.day(-330, -20) if mood != "neglected" else self.day(-600, -380)
                if mood == "cared_for" and i == 0:
                    began = self.day(-50, -3)
                title, kind = pick(PROGRAMMES)
                joined = self.random.randint(12, 90)
                running = began > self.today - timedelta(days=60)
                engagements.append(StudentEngagement(
                    college=college, title=f"{title} {began.year}", kind=kind, starts_on=began,
                    ends_on=began + timedelta(days=60), status="running" if running else "completed",
                    applied=joined + self.random.randint(5, 120), participated=joined,
                    selected=0 if running or mood == "steady" and chance() < 0.4 else self.random.randint(2, joined // 2),
                ))
            for i in range(pick([0, 1, 2])):
                is_open = i == 0 and chance() < (0.25 if mood == "cared_for" else 0.7)
                received = self.day(-18 if mood == "neglected" else -6, 0) if is_open else self.day(-150, -20)
                enquiries.append(Enquiry(
                    college=college, subject=pick(ENQUIRIES), priority=pick(["high", "normal", "normal", "low"]),
                    channel=pick(["email", "phone", "visit", "website"]), assigned_to=pick(owners),
                    status=pick(["new", "in_progress"]) if is_open else "closed", received_on=received,
                    closed_on=None if is_open else received + timedelta(days=self.random.randint(1, 9)),
                    resolution="" if is_open else "Answered by email and agreed with the placement office.",
                ))
        for model, rows in ((Contact, contacts), (MoU, mous), (Event, events), (StudentEngagement, engagements)):
            model.objects.bulk_create(rows, batch_size=500)
        EventGuest.objects.bulk_create(self.guests(colleges, moods, events), batch_size=500)
        primary = {c.college_id: c for c in contacts if c.is_primary}
        for enquiry in enquiries:
            enquiry.contact = primary[enquiry.college_id]
        Enquiry.objects.bulk_create(enquiries, batch_size=500)

        followups = []
        for college, mood in zip(colleges, moods):
            last = {"cared_for": (-24, -2), "steady": (-80, -20), "neglected": (-260, -125)}[mood]
            for i in range(3 if mood == "cared_for" else 2):
                when = self.day(*last) - timedelta(days=40 * i)
                followups.append(self.followup(college, primary, when, outcome=pick(OUTCOMES)))
            late = {"cared_for": 0, "steady": chance() < 0.3, "neglected": pick([1, 2])}[mood]
            followups += [self.followup(college, primary, self.day(-15, -1)) for _ in range(int(late))]
            if mood == "cared_for" or chance() < 0.4:
                followups.append(self.followup(college, primary, self.day(0, 20)))
        FollowUp.objects.bulk_create(followups, batch_size=500)

    def guests(self, colleges, moods, events):
        """Every fourth event is shared. Neglected colleges stay out, or the planner would hide their silence."""
        joiners = [c for c, mood in zip(colleges, moods) if mood == "cared_for" and c.stage == "partner"]
        for event in events[::4]:
            others = [c for c in joiners if c.pk != event.college_id]
            for college in self.random.sample(others, min(2, len(others))):
                registered = self.random.randint(10, 60)
                yield EventGuest(
                    event=event, college=college, registered=registered,
                    attended=int(registered * 0.8) if event.status == "completed" else 0,
                )

    def event(self, college, on, done):
        if self.random.random() < 0.5:
            title, skills = self.random.choice(WORKSHOPS)
            kind = "workshop"
        else:
            (title, kind), skills = self.random.choice(EVENTS), ""
        starts = timezone.make_aware(datetime.combine(on, time(self.random.choice([9, 10, 14]))))
        registered = self.random.randint(40, 180)
        return Event(
            college=college, title=title, kind=kind, skills=skills, starts_at=starts,
            ends_at=starts + timedelta(hours=self.random.choice([2, 3, 6])),
            status="completed" if done else self.random.choice(["planned", "confirmed"]),
            mode=self.random.choice(["campus", "campus", "online"]), venue="Main auditorium",
            speaker=f"{self.random.choice(FIRST)} {self.random.choice(LAST)}", registered=registered,
            attended=int(registered * self.random.uniform(0.6, 0.95)) if done else 0,
        )

    def followup(self, college, primary, when, outcome=""):
        subject, kind = self.random.choice(FOLLOWUPS)
        return FollowUp(
            college=college, subject=subject, kind=kind, due_on=when, contact=primary[college.pk],
            assigned_to=self.random.choice([self.staff["manager"], self.staff["coordinator"], self.staff["coordinator2"]]),
            status="done" if outcome else "open", outcome=outcome, completed_on=when if outcome else None,
        )
