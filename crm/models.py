from datetime import timedelta
from pathlib import PurePath
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

EXPIRY_WARNING_DAYS = 90

phone_validator = RegexValidator(r"^\+?[0-9][0-9 ()-]{6,18}$", "Enter a phone number, for example +91 98400 12345.")


def mou_path(mou, filename):
    """A random name, so that two files never collide and names cannot be guessed."""
    return f"mous/{uuid4().hex}{PurePath(filename).suffix.lower()}"


class Record(models.Model):
    """What every business record shares."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    area = ""

    class Meta:
        abstract = True

    def get_absolute_url(self):
        return reverse("detail", args=[self.area, self.pk])

    def check_same_college(self, *names):
        for name in names:
            linked = getattr(self, name)
            if linked and linked.college_id != self.college_id:
                raise ValidationError({name: "This belongs to a different college."})


class College(Record):
    class Kind(models.TextChoices):
        ENGINEERING = "engineering", "Engineering"
        ARTS_SCIENCE = "arts_science", "Arts and science"
        MANAGEMENT = "management", "Management"
        POLYTECHNIC = "polytechnic", "Polytechnic"
        UNIVERSITY = "university", "University"

    class Stage(models.TextChoices):
        PROSPECT = "prospect", "Prospect"
        IN_DISCUSSION = "in_discussion", "In discussion"
        PARTNER = "partner", "Partner"
        PAUSED = "paused", "Paused"

    area = "colleges"

    name = models.CharField(max_length=160)
    code = models.CharField(
        max_length=12, unique=True, help_text="Short unique code, for example KVT01.",
        validators=[RegexValidator(r"^[A-Z0-9-]+$", "Use capital letters, digits and hyphens.")],
    )
    kind = models.CharField("type", max_length=20, choices=Kind)
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=80)
    website = models.URLField(blank=True)
    student_strength = models.PositiveIntegerField("students enrolled", null=True, blank=True)
    stage = models.CharField("partnership stage", max_length=20, choices=Stage, default=Stage.PROSPECT)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True,
        related_name="colleges", verbose_name="relationship owner",
    )
    notes = models.TextField(blank=True)

    # Stored so that lists can sort by score without recalculating it. See pulse.py.
    pulse = models.PositiveSmallIntegerField(null=True, editable=False)
    pulse_factors = models.JSONField(default=list, editable=False)
    pulse_on = models.DateField(null=True, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        indexes = [
            models.Index(fields=["name", "id"]),
            models.Index(fields=["stage", "pulse"]),
        ]

    def __str__(self):
        return self.name

    @property
    def college(self):
        return self


class Contact(Record):
    area = "contacts"

    college = models.ForeignKey(College, models.PROTECT, related_name="contacts")
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=120)
    department = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True, validators=[phone_validator])
    is_primary = models.BooleanField(
        "primary contact", default=False, help_text="Replaces the college's current primary contact, if there is one."
    )
    is_active = models.BooleanField("still in post", default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name", "pk"]
        indexes = [models.Index(fields=["name", "id"])]
        constraints = [
            models.UniqueConstraint(
                fields=["college"], condition=Q(is_primary=True), name="one_primary_contact_per_college"
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if not self.email and not self.phone:
            raise ValidationError("Add an email address or a phone number.")
        if self.is_primary and not self.is_active:
            raise ValidationError({"is_primary": "Someone who has left cannot be the primary contact."})

    def save(self, *args, **kwargs):
        if self.is_primary:
            for other in Contact.objects.filter(college_id=self.college_id, is_primary=True).exclude(pk=self.pk):
                other.is_primary = False
                other.save()
        super().save(*args, **kwargs)


class MoU(Record):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_REVIEW = "in_review", "In review"
        SIGNED = "signed", "Signed"
        TERMINATED = "terminated", "Terminated"

    area = "mous"

    college = models.ForeignKey(College, models.PROTECT, related_name="mous")
    reference = models.CharField(max_length=40, unique=True, help_text="For example MOU-2026-014.")
    title = models.CharField(max_length=160)
    status = models.CharField(max_length=20, choices=Status, default=Status.DRAFT)
    signed_on = models.DateField(null=True, blank=True)
    starts_on = models.DateField()
    expires_on = models.DateField()
    document = models.FileField(
        "signed copy", upload_to=mou_path, max_length=200, blank=True, help_text="PDF, Word (.docx), PNG or JPEG, up to 10 MB."
    )
    document_name = models.CharField(max_length=200, blank=True, editable=False)
    document_url = models.URLField("document link", blank=True, help_text="If the signed copy is kept elsewhere.")
    scope = models.TextField(blank=True, help_text="What each side has agreed to do.")

    class Meta:
        verbose_name = "MoU"
        ordering = ["-expires_on", "-pk"]
        indexes = [models.Index(fields=["status", "expires_on"]), models.Index(fields=["expires_on", "id"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_on__gt=F("starts_on")), name="mou_expires_after_start",
                violation_error_message="The expiry date must be after the start date.",
            ),
            models.CheckConstraint(
                condition=~Q(status="signed") | Q(signed_on__isnull=False), name="signed_mou_has_date",
                violation_error_message="Add the date it was signed.",
            ),
        ]

    def __str__(self):
        return f"{self.reference} {self.title}"

    @property
    def days_left(self):
        return (self.expires_on - timezone.localdate()).days

    @property
    def standing(self):
        """The stored status, or what the dates say once it is signed."""
        if self.status != self.Status.SIGNED:
            return self.get_status_display()
        if self.days_left < 0:
            return "Expired"
        if self.starts_on > timezone.localdate():
            return "Not started"
        return "Expiring" if self.days_left <= EXPIRY_WARNING_DAYS else "Active"


class Event(Record):
    class Kind(models.TextChoices):
        WORKSHOP = "workshop", "Workshop"
        CAMPUS_DRIVE = "campus_drive", "Campus drive"
        GUEST_LECTURE = "guest_lecture", "Guest lecture"
        HACKATHON = "hackathon", "Hackathon"
        SEMINAR = "seminar", "Seminar"
        INDUSTRY_VISIT = "industry_visit", "Industry visit"

    class Mode(models.TextChoices):
        CAMPUS = "campus", "On campus"
        ONLINE = "online", "Online"
        OFFICE = "office", "At our office"

    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        CONFIRMED = "confirmed", "Confirmed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    college = models.ForeignKey(College, models.PROTECT, related_name="events")
    title = models.CharField(max_length=160)
    kind = models.CharField("type", max_length=20, choices=Kind)
    status = models.CharField(max_length=20, choices=Status, default=Status.PLANNED)
    starts_at = models.DateTimeField("starts")
    ends_at = models.DateTimeField("ends")
    mode = models.CharField("format", max_length=20, choices=Mode, default=Mode.CAMPUS)
    venue = models.CharField("venue or link", max_length=200, blank=True)
    speaker = models.CharField("speaker or trainer", max_length=120, blank=True)
    skills = models.CharField("skills covered", max_length=200, blank=True)
    registered = models.PositiveIntegerField("students registered", default=0)
    attended = models.PositiveIntegerField("students attended", default=0)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-starts_at", "-pk"]
        indexes = [models.Index(fields=["status", "starts_at"]), models.Index(fields=["-starts_at", "-id"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")), name="event_ends_after_start",
                violation_error_message="The end must be after the start.",
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def area(self):
        return "workshops" if self.kind == self.Kind.WORKSHOP else "events"

    def clean(self):
        if self.status == self.Status.COMPLETED and self.starts_at and self.starts_at > timezone.now():
            raise ValidationError({"status": "This has not started yet, so it cannot be completed."})


class EventGuest(Record):
    """Another college taking part in an event. The event itself belongs to the host college."""

    event = models.ForeignKey(Event, models.CASCADE, related_name="guests")
    college = models.ForeignKey(College, models.PROTECT, related_name="guest_events")
    registered = models.PositiveIntegerField("students registered", default=0)
    attended = models.PositiveIntegerField("students attended", default=0)

    class Meta:
        verbose_name = "college taking part"
        verbose_name_plural = "colleges taking part"
        ordering = ["college__name", "pk"]
        constraints = [models.UniqueConstraint(fields=["event", "college"], name="college_takes_part_once")]

    def __str__(self):
        return f"{self.college} at {self.event}"

    def get_absolute_url(self):
        return self.event.get_absolute_url()

    def clean(self):
        if self.event_id and self.college_id == self.event.college_id:
            raise ValidationError("This college is already the host.")


def takes_part(*colleges):
    """Events that any of these colleges hosts or joins. A subquery, so no event is listed twice."""
    return Q(college__in=colleges) | Q(pk__in=EventGuest.objects.filter(college__in=colleges).values("event_id"))


class StudentEngagement(Record):
    class Kind(models.TextChoices):
        INTERNSHIP = "internship", "Internship"
        PLACEMENT = "placement", "Placement"
        PROJECT = "project", "Industry project"
        TRAINING = "training", "Training programme"
        MENTORING = "mentoring", "Mentoring"

    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    area = "engagements"

    college = models.ForeignKey(College, models.PROTECT, related_name="engagements")
    title = models.CharField(max_length=160)
    kind = models.CharField("type", max_length=20, choices=Kind)
    status = models.CharField(max_length=20, choices=Status, default=Status.PLANNED)
    starts_on = models.DateField("starts")
    ends_on = models.DateField("ends", null=True, blank=True)
    applied = models.PositiveIntegerField("students applied", default=0)
    participated = models.PositiveIntegerField("students taking part", default=0)
    selected = models.PositiveIntegerField("students hired or certified", default=0)
    event = models.ForeignKey(
        Event, models.PROTECT, null=True, blank=True, related_name="engagements",
        verbose_name="came from event or workshop",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-starts_on", "-pk"]
        indexes = [models.Index(fields=["-starts_on", "-id"]), models.Index(fields=["status", "starts_on"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True) | Q(ends_on__gte=F("starts_on")), name="engagement_ends_after_start",
                violation_error_message="The end date cannot be before the start date.",
            ),
            models.CheckConstraint(
                condition=Q(selected__lte=F("participated")), name="selected_within_participants",
                violation_error_message="More students are hired or certified than took part.",
            ),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        if self.event and not Event.objects.filter(takes_part(self.college_id), pk=self.event_id).exists():
            raise ValidationError({"event": "This college did not take part in that event."})


class Enquiry(Record):
    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_PROGRESS = "in_progress", "In progress"
        CLOSED = "closed", "Closed"

    class Priority(models.TextChoices):
        HIGH = "high", "High"
        NORMAL = "normal", "Normal"
        LOW = "low", "Low"

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"
        VISIT = "visit", "In person"
        WEBSITE = "website", "Website"

    area = "enquiries"

    college = models.ForeignKey(College, models.PROTECT, related_name="enquiries")
    subject = models.CharField(max_length=160)
    details = models.TextField(blank=True)
    contact = models.ForeignKey(Contact, models.PROTECT, null=True, blank=True, related_name="enquiries")
    channel = models.CharField("came in by", max_length=20, choices=Channel, default=Channel.EMAIL)
    priority = models.CharField(max_length=20, choices=Priority, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status, default=Status.NEW)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True, related_name="enquiries"
    )
    received_on = models.DateField("received", default=timezone.localdate)
    closed_on = models.DateField("closed", null=True, blank=True, editable=False)
    resolution = models.TextField(blank=True, help_text="Needed to close the enquiry.")

    class Meta:
        verbose_name_plural = "enquiries"
        ordering = ["-received_on", "-pk"]
        indexes = [
            models.Index(fields=["status", "received_on"]),
            models.Index(fields=["-received_on", "-id"]),
            models.Index(fields=["assigned_to", "status"]),
        ]

    def __str__(self):
        return self.subject

    @property
    def days_open(self):
        return (timezone.localdate() - self.received_on).days

    def clean(self):
        self.check_same_college("contact")
        if self.received_on and self.received_on > timezone.localdate():
            raise ValidationError({"received_on": "This date is in the future."})
        if self.status == self.Status.CLOSED and not self.resolution.strip():
            raise ValidationError({"resolution": "Say how it was resolved before closing it."})

    def save(self, *args, **kwargs):
        if self.status != self.Status.CLOSED:
            self.closed_on = None
        elif not self.closed_on:
            self.closed_on = timezone.localdate()
        super().save(*args, **kwargs)


class FollowUp(Record):
    class Kind(models.TextChoices):
        CALL = "call", "Call"
        EMAIL = "email", "Email"
        MEETING = "meeting", "Meeting"
        VISIT = "visit", "Campus visit"
        TASK = "task", "Task"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    area = "followups"

    college = models.ForeignKey(College, models.PROTECT, related_name="followups")
    subject = models.CharField(max_length=160)
    kind = models.CharField("type", max_length=20, choices=Kind, default=Kind.CALL)
    due_on = models.DateField("due")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="followups")
    contact = models.ForeignKey(Contact, models.PROTECT, null=True, blank=True, related_name="followups")
    enquiry = models.ForeignKey(
        Enquiry, models.PROTECT, null=True, blank=True, related_name="followups", verbose_name="about enquiry"
    )
    mou = models.ForeignKey(
        MoU, models.PROTECT, null=True, blank=True, related_name="followups", verbose_name="about MoU"
    )
    status = models.CharField(max_length=20, choices=Status, default=Status.OPEN)
    outcome = models.TextField(blank=True, help_text="Needed to mark it done.")
    completed_on = models.DateField("completed", null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "follow-up"
        ordering = ["due_on", "pk"]
        indexes = [
            models.Index(fields=["status", "due_on"]),
            models.Index(fields=["due_on", "id"]),
            models.Index(fields=["assigned_to", "status", "due_on"]),
        ]

    def __str__(self):
        return self.subject

    @property
    def is_overdue(self):
        return self.status == self.Status.OPEN and self.due_on < timezone.localdate()

    @property
    def standing(self):
        if self.is_overdue:
            return "Overdue"
        if self.status == self.Status.OPEN and self.due_on == timezone.localdate():
            return "Due today"
        return self.get_status_display()

    def clean(self):
        self.check_same_college("contact", "enquiry", "mou")
        if self.status == self.Status.DONE and not self.outcome.strip():
            raise ValidationError({"outcome": "Say what came of it before marking it done."})

    def save(self, *args, **kwargs):
        if self.status != self.Status.DONE:
            self.completed_on = None
        elif not self.completed_on:
            self.completed_on = timezone.localdate()
        super().save(*args, **kwargs)


class AuditLog(models.Model):
    """One line per create, change or delete. Nothing in the app edits or removes these."""

    at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=10)
    model = models.CharField(max_length=40)
    object_id = models.PositiveBigIntegerField()
    object_label = models.CharField(max_length=200)
    changes = models.JSONField(default=list)

    class Meta:
        verbose_name = "audit entry"
        verbose_name_plural = "audit entries"
        ordering = ["-at", "-pk"]
        indexes = [
            models.Index(fields=["model", "object_id", "-at"]),
            models.Index(fields=["-at", "-id"]),
        ]

    def __str__(self):
        return f"{self.object_label} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise TypeError("Audit entries cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Audit entries cannot be deleted.")


TRACKED = (College, Contact, MoU, Event, EventGuest, StudentEngagement, Enquiry, FollowUp)


def expiring_mous(today):
    return Q(status=MoU.Status.SIGNED, expires_on__range=(today, today + timedelta(days=EXPIRY_WARNING_DAYS)))
