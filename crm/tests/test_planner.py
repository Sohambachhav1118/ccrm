from datetime import date

from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext

from crm import planner
from crm.models import College

from .base import CrmTestCase


class WindowTests(SimpleTestCase):
    def test_covers_twelve_months_across_a_new_year(self):
        year = planner.Planner(date(2026, 2, 28))
        self.assertEqual((year.start, year.end), (date(2025, 6, 1), date(2026, 6, 1)))
        self.assertEqual(len(year.months), 12)
        self.assertEqual([m["first"] for m in year.months if m["now"]], [date(2026, 2, 1)])

    def test_places_dates_and_keeps_them_inside(self):
        year = planner.Planner(date(2026, 12, 13))
        self.assertEqual(year.place(year.start), "0.00")
        self.assertEqual(year.place(date(2020, 1, 1)), "0.00")
        self.assertEqual(year.place(date(2030, 1, 1)), "100.00")


class LaneTests(CrmTestCase):
    def lane(self):
        return planner.overview(planner.Planner(self.today), [self.college])[self.college.pk]

    def kinds(self):
        return [m["kind"] for m in self.lane()["marks"]]

    def done(self, days):
        return self.followup(status="done", outcome="x", due_on=self.ago(days), completed_on=self.ago(days))

    def test_each_record_gets_its_own_mark(self):
        self.done(40)
        self.event(days=-20, status="completed")
        self.followup(due_on=self.ago(3))
        self.followup(due_on=self.ahead(3))
        self.event(days=9)
        self.event(days=10, status="cancelled")
        self.assertEqual(self.kinds(), ["contact", "event", "late", "planned", "event-planned"])

    def test_silence_is_drawn_from_ninety_days(self):
        call = self.done(89)
        self.assertIsNone(self.lane()["quiet"])
        call.completed_on = self.ago(90)
        call.save()
        self.assertEqual(self.lane()["quiet"]["text"], "90 days quiet")
        self.assertIn("90 days quiet", self.lane()["summary"])

    def test_an_event_also_breaks_the_silence(self):
        self.done(200)
        self.event(days=-10, status="completed")
        self.assertIsNone(self.lane()["quiet"])

    def test_only_signed_mous_are_drawn(self):
        self.mou(expires_on=self.ago(5))
        self.mou(reference="MOU-2", status="draft", signed_on=None)
        (span,) = self.lane()["spans"]
        self.assertTrue(span["over"] and span["ends"])

    def test_queries_do_not_grow_with_colleges(self):
        with CaptureQueriesContext(connection) as queries:
            planner.overview(planner.Planner(self.today), list(College.objects.all()))
        self.assertLessEqual(len(queries), 6)
