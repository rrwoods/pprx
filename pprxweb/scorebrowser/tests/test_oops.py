import json
from django.contrib.auth.models import User as DjangoUser
from django.urls import reverse
from scorebrowser.models import UserScore
from scorebrowser.tests import PPRXTestCase
from scorebrowser.tests.helpers import create_chart, create_song, create_user, create_user_score


class MarkScoreOopsTests(PPRXTestCase):
    def _create_logged_in_user(self):
        django_user = DjangoUser.objects.create_user(
            username=f"dj_{DjangoUser.objects.count() + 1}",
            email="user@example.com",
        )
        user = create_user(django_user=django_user, webhooked=True)
        self.client.force_login(django_user)
        return user

    def test_mark_current_score_as_oops_without_prior_score(self):
        user = self._create_logged_in_user()
        chart = create_chart(song=create_song(), rating=14)
        oops_score = create_user_score(
            user=user,
            chart=chart,
            score=990000,
            clear_type=4,
            flare_gauge=8,
            timestamp=2000000,
            current=True,
        )

        response = self.client.post(
            reverse("mark_score_oops"),
            data=json.dumps({"chart_id": chart.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        oops_score.refresh_from_db()
        self.assertTrue(oops_score.oops)
        self.assertIsNone(oops_score.current)
        self.assertEqual(
            response.json(),
            {
                "score": 0,
                "clear_type": 0,
                "quality": None,
                "flare_gauge": None,
                "timestamp": 0,
            },
        )

    def test_mark_current_score_as_oops_restores_most_recent_non_oops_score(self):
        user = self._create_logged_in_user()
        chart = create_chart(song=create_song(), rating=14)
        older_score = create_user_score(
            user=user,
            chart=chart,
            score=910000,
            clear_type=1,
            quality=12.5,
            flare_gauge=2,
            timestamp=1000000,
            current=None,
        )
        prior_score = create_user_score(
            user=user,
            chart=chart,
            score=950000,
            clear_type=2,
            quality=14.25,
            flare_gauge=5,
            timestamp=1500000,
            current=None,
        )
        earlier_oops = create_user_score(
            user=user,
            chart=chart,
            score=980000,
            clear_type=3,
            quality=15.0,
            flare_gauge=7,
            timestamp=1800000,
            current=None,
            oops=True,
        )
        current_score = create_user_score(
            user=user,
            chart=chart,
            score=995000,
            clear_type=4,
            quality=16.5,
            flare_gauge=9,
            timestamp=2000000,
            current=True,
        )

        response = self.client.post(
            reverse("mark_score_oops"),
            data=json.dumps({"chart_id": chart.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        current_score.refresh_from_db()
        prior_score.refresh_from_db()
        older_score.refresh_from_db()
        earlier_oops.refresh_from_db()

        self.assertTrue(current_score.oops)
        self.assertIsNone(current_score.current)
        self.assertTrue(prior_score.current)
        self.assertFalse(prior_score.oops)
        self.assertIsNone(older_score.current)
        self.assertIsNone(earlier_oops.current)
        self.assertEqual(
            response.json(),
            {
                "score": 950000,
                "clear_type": 2,
                "quality": 14.25,
                "flare_gauge": 5,
                "timestamp": 1500000,
            },
        )

    def test_unauthenticated_request_is_forbidden(self):
        owner = create_user(with_django_user=True)
        chart = create_chart(song=create_song(), rating=14)
        score = create_user_score(user=owner, chart=chart, score=990000, clear_type=4, current=True)

        response = self.client.post(
            reverse("mark_score_oops"),
            data=json.dumps({"chart_id": chart.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        score.refresh_from_db()
        self.assertFalse(score.oops)
        self.assertTrue(score.current)

    def test_cannot_mark_another_users_score_as_oops(self):
        other_user = create_user(with_django_user=True)
        chart = create_chart(song=create_song(), rating=14)
        other_score = create_user_score(user=other_user, chart=chart, score=990000, clear_type=4, current=True)

        self._create_logged_in_user()
        response = self.client.post(
            reverse("mark_score_oops"),
            data=json.dumps({"chart_id": chart.id, "user_id": other_user.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        other_score.refresh_from_db()
        self.assertFalse(other_score.oops)
        self.assertTrue(other_score.current)
