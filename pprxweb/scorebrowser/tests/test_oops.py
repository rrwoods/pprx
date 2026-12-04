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


class OopsPageAndSearchTests(PPRXTestCase):
    def _create_logged_in_user(self, romanized_titles=False):
        django_user = DjangoUser.objects.create_user(
            username=f"dj_{DjangoUser.objects.count() + 1}",
            email="user@example.com",
        )
        user = create_user(
            django_user=django_user,
            webhooked=True,
            romanized_titles=romanized_titles,
        )
        self.client.force_login(django_user)
        return user

    def test_oops_page_requires_login(self):
        response = self.client.get(reverse("oops_scores"))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('oops_scores')}",
            fetch_redirect_response=False,
        )

    def test_oops_page_requires_linked_user(self):
        django_user = DjangoUser.objects.create_user(username="unlinked", email="user@example.com")
        self.client.force_login(django_user)
        response = self.client.get(reverse("oops_scores"))
        self.assertRedirects(response, reverse("link_sanbai"), fetch_redirect_response=False)

    def test_unlocks_page_links_to_oops_page(self):
        self._create_logged_in_user()
        response = self.client.get(reverse("unlocks"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("oops_scores"))

    def test_oops_page_renders_candidates_with_prior_score_and_history(self):
        user = self._create_logged_in_user()
        song = create_song(title="CARTOON HEROES")
        chart = create_chart(song=song, rating=16)
        create_user_score(
            user=user,
            chart=chart,
            score=996330,
            clear_type=4,
            timestamp=1000,
            current=None,
        )
        create_user_score(
            user=user,
            chart=chart,
            score=999530,
            clear_type=4,
            timestamp=2000,
            current=True,
        )
        oopsed_song = create_song(title="Valkyrie dimension")
        oopsed_chart = create_chart(song=oopsed_song, rating=18)
        create_user_score(
            user=user,
            chart=oopsed_chart,
            score=987400,
            clear_type=3,
            timestamp=1500,
            current=None,
            oops=True,
        )

        response = self.client.get(reverse("oops_scores"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["initial_candidates"],
            [
                {
                    "chart_id": chart.id,
                    "song_title": "CARTOON HEROES",
                    "difficulty": chart.difficulty.name,
                    "rating": 16,
                    "score": 999530,
                    "timestamp": 2000,
                    "prior_score": 996330,
                }
            ],
        )
        self.assertEqual(len(response.context["oops_history"]), 1)
        self.assertEqual(response.context["oops_history"][0]["song_title"], "Valkyrie dimension")
        self.assertEqual(response.context["oops_history"][0]["score"], 987400)

    def test_oops_search_requires_auth(self):
        response = self.client.get(reverse("oops_search"), {"q": "MAX"})
        self.assertEqual(response.status_code, 403)

    def test_oops_search_filters_by_title_and_scopes_to_user(self):
        user = self._create_logged_in_user()
        other_user = create_user(with_django_user=True)

        max_song = create_song(title="MAX 300")
        other_song = create_song(title="Sector")
        max_chart = create_chart(song=max_song, rating=15)
        sector_chart = create_chart(song=other_song, rating=16)

        create_user_score(user=user, chart=max_chart, score=999590, clear_type=4, timestamp=2000, current=True)
        create_user_score(user=user, chart=sector_chart, score=999570, clear_type=4, timestamp=2100, current=True)
        create_user_score(user=other_user, chart=max_chart, score=999990, clear_type=5, timestamp=2200, current=True)

        response = self.client.get(reverse("oops_search"), {"q": "max"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["scores"]), 1)
        self.assertEqual(payload["scores"][0]["chart_id"], max_chart.id)
        self.assertEqual(payload["scores"][0]["score"], 999590)

    def test_oops_search_matches_alternative_title_fields(self):
        user = self._create_logged_in_user()
        romanized_song = create_song(
            title="スカーレット警察のゲットーパトロール24時",
            romanized_title="Scarlet Police on Ghetto Patrol in 24 Hours",
        )
        searchable_song = create_song(title="IX", searchable_title="9")
        alternate_song = create_song(title="黒髪乱れし修羅となりて", alternate_title="Ebony And Ivory")

        c1 = create_chart(song=romanized_song, rating=15)
        c2 = create_chart(song=searchable_song, rating=18)
        c3 = create_chart(song=alternate_song, rating=16)

        create_user_score(user=user, chart=c1, score=990000, clear_type=4, timestamp=1000, current=True)
        create_user_score(user=user, chart=c2, score=980000, clear_type=4, timestamp=2000, current=True)
        create_user_score(user=user, chart=c3, score=970000, clear_type=4, timestamp=3000, current=True)

        r1 = self.client.get(reverse("oops_search"), {"q": "scarlet"}).json()
        r1_multi = self.client.get(reverse("oops_search"), {"q": "scarlet 24"}).json()
        r2 = self.client.get(reverse("oops_search"), {"q": "9"}).json()
        r3 = self.client.get(reverse("oops_search"), {"q": "ebony"}).json()

        self.assertEqual([s["chart_id"] for s in r1["scores"]], [c1.id])
        self.assertEqual([s["chart_id"] for s in r1_multi["scores"]], [c1.id])
        self.assertEqual([s["chart_id"] for s in r2["scores"]], [c2.id])
        self.assertEqual([s["chart_id"] for s in r3["scores"]], [c3.id])
