from io import StringIO

from django.core.management import call_command

from crm import pulse
from crm.models import College

from .base import CrmTestCase


class PulseTests(CrmTestCase):
    def points(self):
        self.college.refresh_from_db()
        return {f["key"]: f["points"] for f in self.college.pulse_factors}

    def step(self):
        self.college.refresh_from_db()
        return pulse.next_step(self.college)

    def test_weights_add_up_to_100(self):
        self.assertEqual(sum(f["max"] for f in pulse.assess(self.college)), 100)

    def test_partner_with_nothing_recorded(self):
        self.assertEqual(
            self.points(), {"contact": 0, "agreement": 0, "students": 0, "promises": 15, "response": 10}
        )

    def test_well_kept_partner_scores_100_and_needs_nothing(self):
        self.mou()
        self.engagement()
        self.followup(status="done", outcome="Agreed")
        self.college.refresh_from_db()
        self.assertEqual(self.college.pulse, 100)
        self.assertIsNone(self.step())

    def test_contact_points_fall_with_time(self):
        done = self.followup(status="done", outcome="Agreed")
        for days, expected in ((30, 30), (31, 20), (60, 20), (61, 10), (120, 10), (121, 0)):
            done.completed_on = self.ago(days)
            done.save()
            self.assertEqual(self.points()["contact"], expected, f"{days} days")

    def test_agreement_points_follow_the_dates(self):
        mou = self.mou()
        for left, expected in ((91, 25), (90, 12), (0, 12), (-1, 0)):
            mou.expires_on = self.ahead(left)
            mou.save()
            self.assertEqual(self.points()["agreement"], expected, f"{left} days left")

    def test_unsigned_and_future_mous_do_not_count(self):
        self.mou(status="draft", signed_on=None)
        self.mou(reference="MOU-2", starts_on=self.ahead(5))
        self.assertEqual(self.points()["agreement"], 0)

    def test_overdue_followups_cost_points_and_are_the_suggestion(self):
        first = self.followup(due_on=self.ago(3))
        self.assertEqual(self.points()["promises"], 7)
        self.followup(due_on=self.ago(1))
        self.assertEqual(self.points()["promises"], 0)
        promises = next(f for f in self.college.pulse_factors if f["key"] == "promises")
        self.assertEqual(promises["action"]["open_followup"], first.pk)

    def test_slow_enquiry_costs_points_until_closed(self):
        enquiry = self.enquiry(received_on=self.ago(8))
        self.assertEqual(self.points()["response"], 0)
        enquiry.status, enquiry.resolution = "closed", "Answered"
        enquiry.save()
        self.assertEqual(self.points()["response"], 10)

    def test_a_planned_renewal_is_not_suggested_again(self):
        mou = self.mou(expires_on=self.ahead(20))
        agreement = next(f for f in pulse.assess(self.college) if f["key"] == "agreement")
        self.assertEqual(agreement["action"]["subject"], "Renew MOU-1")
        self.followup(mou=mou, subject="Ring about renewing")
        agreement = next(f for f in pulse.assess(self.college) if f["key"] == "agreement")
        self.assertIsNone(agreement["action"])

    def test_only_partners_are_scored(self):
        self.other.refresh_from_db()
        self.assertIsNone(self.other.pulse)
        self.college.stage = "paused"
        self.college.save()
        self.college.refresh_from_db()
        self.assertIsNone(self.college.pulse)

    def test_nightly_command_corrects_stale_scores(self):
        College.objects.filter(pk=self.college.pk).update(pulse=99)
        call_command("refresh_pulse", stdout=StringIO())
        self.college.refresh_from_db()
        self.assertEqual(self.college.pulse, 25)

    def test_opening_a_college_refreshes_yesterdays_score(self):
        College.objects.filter(pk=self.college.pk).update(pulse=99, pulse_on=self.ago(1))
        self.client.force_login(self.viewer)
        self.assertEqual(self.screen(self.college.get_absolute_url())["pulse"]["score"], 25)
