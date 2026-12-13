import csv

from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext

from crm import reports

from .base import CrmTestCase


class SafeCellTests(SimpleTestCase):
    def test_formulas_are_defused_and_phones_left_alone(self):
        for text in ("=1+1", "+cmd|x", "-2+3", "@SUM(A1)", "\tx"):
            self.assertEqual(reports.safe(text), f"'{text}")
        for text in ("+91 90000 12345", "Kaveri", "", "2026-12-13"):
            self.assertEqual(reports.safe(text), text)


class DownloadTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.viewer)

    def read(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        text = b"".join(response.streaming_content).decode()
        self.assertTrue(text.startswith("﻿"))
        return list(csv.reader(text[1:].splitlines()))

    def test_download_matches_the_filtered_list(self):
        self.contact(name="=HYPERLINK(1)", phone="+91 90000 12345")
        self.contact(name="Dr Suresh Das", college=self.other)
        rows = self.read("/contacts/download/?q=kaveri")
        self.assertEqual(rows[0][:3], ["College code", "College", "Name"])
        self.assertEqual([r[:3] for r in rows[1:]], [["KI01", "Kaveri Institute", "'=HYPERLINK(1)"]])
        self.assertIn("+91 90000 12345", rows[1])

    def test_every_area_downloads(self):
        self.mou(), self.event(), self.engagement(event=self.event()), self.enquiry(), self.followup(), self.contact()
        self.event(kind="workshop")
        for slug in ("colleges", "contacts", "mous", "engagements", "events", "workshops", "enquiries", "followups"):
            with self.subTest(slug):
                rows = self.read(f"/{slug}/download/?view=all")
                self.assertGreater(len(rows), 1)
                self.assertEqual({len(r) for r in rows}, {len(rows[0])})

    def test_download_queries_do_not_grow_with_rows(self):
        counts = []
        for size in (1, 10):
            for _ in range(size):
                self.engagement(event=self.event())
            with CaptureQueriesContext(connection) as queries:
                self.read("/engagements/download/")
            counts.append(len(queries))
        self.assertEqual(*counts)

    def test_no_role_no_download(self):
        self.client.force_login(self.roleless)
        for url in ("/contacts/download/", f"/reports/download/?start={self.ago(30)}&end={self.today}"):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.screen("/reports/", status=403)


class ReportTests(CrmTestCase):
    def setUp(self):
        self.client.force_login(self.manager)

    def tables(self, **period):
        return {table["title"]: table["rows"] for table in self.screen("/reports/", period)["tables"]}

    def test_figures(self):
        self.mou()
        self.mou(reference="MOU-2", expires_on=self.ahead(10))
        self.mou(reference="MOU-3", expires_on=self.ago(1))
        self.engagement(applied=50)
        self.engagement(status="cancelled")
        self.engagement(starts_on=self.ago(500))
        shared = self.event(days=-5, status="completed", registered=100, attended=80)
        self.guest(shared)
        self.event(days=5)
        self.followup(due_on=self.ago(1))
        self.followup(status="done", outcome="x")
        self.enquiry(assigned_to=self.coordinator)
        tables = self.tables()
        self.assertEqual(tables["Partnerships"], [["Prospect", 1], ["In discussion", 0], ["Partner", 1], ["Paused", 0]])
        self.assertEqual([n for _, n in tables["MoUs"]], [2, 1, 1, 0])
        self.assertEqual(tables["Student programmes"], [["Internship", 1, 50, 20, 5], ["Total", 1, 50, 20, 5]])
        self.assertEqual(tables["Events and workshops"][0], ["Hackathon", 1, 2, 130, 100])
        self.assertEqual(tables["Team"], [["Coordinator", 0, 1, 1, 1, 1], ["Manager", 1, 0, 0, 0, 0]])

    def test_period_is_respected_and_checked(self):
        self.engagement()
        self.assertEqual(self.tables(start=self.ago(10), end=self.today)["Student programmes"], [])
        junk = "Choose two real dates."
        for start, end, message in (
            (self.today, self.ago(1), "The first date must come before the last."), ("junk", self.today, junk),
            ("", "", junk), ("0001-01-01", self.today, junk), (self.today, "9999-12-31", junk),
        ):
            with self.subTest(f"{start} {end}"):
                page = self.screen("/reports/", {"start": start, "end": end}, 422)
                self.assertEqual((page["errors"], page["tables"]), ([message], []))
                self.assertEqual(self.client.get(page["download"], {"start": start, "end": end}).status_code, 404)

    def test_report_downloads(self):
        address = self.screen("/reports/")["download"]
        response = self.client.get(address, {"start": self.ago(30), "end": self.today})
        self.assertIn("Student programmes", b"".join(response.streaming_content).decode())
