from django.contrib.auth.models import User as DjangoUser
from django.urls import reverse
from scorebrowser.models import Chart, ChartUnlock, UnlockEvent, UnlockGroup, UnlockTask, Version
from scorebrowser.tests import PPRXTestCase
from scorebrowser.tests.helpers import create_chart, create_song, create_unlock_group, create_user


class UnlockAdminTests(PPRXTestCase):
    def setUp(self):
        super().setUp()
        django_user = DjangoUser.objects.create_user(
            username="staff_admin",
            email="staff@example.com",
            is_staff=True,
        )
        self.staff_user = create_user(django_user=django_user)
        self.client.force_login(django_user)

    def test_manage_unlocks_renders_when_expected_groups_are_missing(self):
        self.assertEqual(UnlockGroup.objects.count(), 0)

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["groupActions"], [])
        self.assertEqual(response.context["gpPackActions"], [])
        self.assertEqual(response.context["specialLinks"], [])

    def test_manage_unlocks_renders_renamed_group_and_uses_current_version(self):
        renamed_group = create_unlock_group(name="Extra Savior Renamed", ordering=10)
        old_version = Version.objects.get(id=19)
        newer_version = Version.objects.create(name="WORLD 2")

        UnlockEvent.objects.create(
            version=old_version,
            group=renamed_group,
            name="Old Event",
            ordering=10,
        )
        current_event = UnlockEvent.objects.create(
            version=newer_version,
            group=renamed_group,
            name="Current Event",
            ordering=20,
        )

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([e.id for e in response.context["events"]], [current_event.id])
        self.assertContains(response, "Extra Savior Renamed")
        self.assertContains(response, "Current Event")
        self.assertNotContains(response, "Old Event")

    def test_manage_unlocks_displays_only_hidden_charts_in_grid(self):
        version = Version.objects.get(id=20)
        hidden_song = create_song(id="hidden_song", version=version, title="Hidden Song")
        visible_song = create_song(id="visible_song", version=version, title="Visible Song")
        hidden_chart = create_chart(song=hidden_song, difficulty_id=3, rating=15, hidden=True)
        visible_chart = create_chart(song=visible_song, difficulty_id=3, rating=12, hidden=False)

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hidden Song")
        self.assertContains(response, f'name="{hidden_chart.id}"')
        self.assertNotContains(response, "Visible Song")
        self.assertNotContains(response, f'name="{visible_chart.id}"')

    def test_manage_unlocks_renders_formaction_controls_and_special_links(self):
        version = Version.objects.get(id=20)
        gl_group = create_unlock_group(name="Golden League", ordering=10)
        gp_group = create_unlock_group(name="Grand Prix advance play", ordering=20)
        es_group = create_unlock_group(name="Extra Savior", ordering=30)
        tl_group = create_unlock_group(name="Time-limited events", ordering=40)

        gl_event = UnlockEvent.objects.create(version=version, group=gl_group, name="Golden League Plus", ordering=10)
        gp_event = UnlockEvent.objects.create(version=version, group=gp_group, name="GP Packs", ordering=20)
        UnlockEvent.objects.create(version=version, group=tl_group, name="Limited Event", ordering=30)
        UnlockTask.objects.create(event=gp_event, name="Secret GP Task", ordering=10)

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'formaction="{reverse("default_charts")}"')
        self.assertContains(response, f'formaction="{reverse("add_extra_savior", args=[es_group.id])}"')
        self.assertContains(response, f'formaction="{reverse("add_event", args=[tl_group.id])}"')
        self.assertContains(response, f'formaction="{reverse("add_galaxy_brave", args=[tl_group.id])}"')
        self.assertContains(response, f'formaction="{reverse("add_gp_pack", args=[gp_event.id])}"')
        self.assertContains(response, f'formaction="{reverse("add_task_post")}"')
        self.assertContains(response, reverse("manage_golden_league", args=[gl_event.id]))
        self.assertContains(response, "Golden League Plus")
        self.assertContains(response, "GP Packs")
        self.assertNotContains(response, "Secret GP Task")

    def test_default_charts_unhides_checked_charts(self):
        version = Version.objects.get(id=20)
        song = create_song(id="def_song", version=version, title="Default Song")
        chart = create_chart(song=song, difficulty_id=2, rating=11, hidden=True)

        response = self.client.post(reverse("default_charts"), {str(chart.id): "on"})

        self.assertRedirects(response, reverse("manage_unlocks"))
        chart.refresh_from_db()
        self.assertFalse(chart.hidden)

    def test_add_gp_pack_creates_task_and_unhides_charts(self):
        version = Version.objects.get(id=20)
        gp_group = create_unlock_group(name="Grand Prix advance play", ordering=20)
        gp_event = UnlockEvent.objects.create(version=version, group=gp_group, name="GP Packs", ordering=10)
        song = create_song(id="gp_song", version=version, title="GP Song")
        chart = create_chart(song=song, difficulty_id=3, rating=14, hidden=True)

        response = self.client.post(
            reverse("add_gp_pack", args=[gp_event.id]),
            {"name": "Pack Vol. 1", str(chart.id): "on"},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        task = UnlockTask.objects.get(event=gp_event, name="Pack Vol. 1")
        self.assertTrue(ChartUnlock.objects.filter(task=task, chart=chart).exists())
        chart.refresh_from_db()
        self.assertFalse(chart.hidden)

    def test_add_task_post_creates_task_for_selected_event(self):
        version = Version.objects.get(id=20)
        tl_group = create_unlock_group(name="Time-limited events", ordering=40)
        event = UnlockEvent.objects.create(version=version, group=tl_group, name="Limited Event", ordering=10)
        song = create_song(id="tl_song", version=version, title="TL Song")
        chart = create_chart(song=song, difficulty_id=4, rating=17, hidden=True)

        response = self.client.post(
            reverse("add_task_post"),
            {"event_id": str(event.id), "name": "Task 1", str(chart.id): "on"},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        task = UnlockTask.objects.get(event=event, name="Task 1")
        self.assertTrue(ChartUnlock.objects.filter(task=task, chart=chart).exists())
        chart.refresh_from_db()
        self.assertFalse(chart.hidden)

    def test_add_event_creates_unlock_event_for_current_version(self):
        newer_version = Version.objects.create(name="WORLD 2")
        group = create_unlock_group(name="Time-limited events", ordering=40)

        response = self.client.post(
            reverse("add_event", args=[group.id]),
            {"name": "New Limited Event"},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        event = UnlockEvent.objects.get(name="New Limited Event")
        self.assertEqual(event.version_id, newer_version.id)
        self.assertEqual(event.group_id, group.id)

    def test_add_extra_savior_creates_unlock_event_for_current_version(self):
        newer_version = Version.objects.create(name="WORLD 2")
        group = create_unlock_group(name="Extra Savior", ordering=30)
        song = create_song(id="es_song", version=newer_version, title="ES Song")
        chart = create_chart(song=song, difficulty_id=3, rating=15, hidden=True)

        response = self.client.post(
            reverse("add_extra_savior", args=[group.id]),
            {"name": "ES Folder", str(chart.id): "on"},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        event = UnlockEvent.objects.get(name="ES Folder")
        self.assertEqual(event.version_id, newer_version.id)
        self.assertEqual(event.group_id, group.id)

    def test_add_galaxy_brave_creates_unlock_event_for_current_version(self):
        newer_version = Version.objects.create(name="WORLD 2")
        group = create_unlock_group(name="Time-limited events", ordering=40)
        song = create_song(id="gb_song", version=newer_version, title="GB Song")
        create_chart(song=song, difficulty_id=3, rating=16, hidden=True)

        response = self.client.post(
            reverse("add_galaxy_brave", args=[group.id]),
            {"name": "Test Boss", "song": song.id},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        event = UnlockEvent.objects.get(name="GALAXY BRAVE: TEST BOSS")
        self.assertEqual(event.version_id, newer_version.id)
        self.assertEqual(event.group_id, group.id)

    def test_add_galaxy_brave_accepts_checked_charts_from_grid(self):
        newer_version = Version.objects.create(name="WORLD 2")
        group = create_unlock_group(name="Time-limited events", ordering=40)
        song = create_song(id="gb_grid_song", version=newer_version, title="GB Grid Song")
        chart = create_chart(song=song, difficulty_id=3, rating=16, hidden=True)

        response = self.client.post(
            reverse("add_galaxy_brave", args=[group.id]),
            {"name": "Grid Boss", str(chart.id): "on"},
        )

        self.assertRedirects(response, reverse("manage_unlocks"))
        event = UnlockEvent.objects.get(name="GALAXY BRAVE: GRID BOSS")
        self.assertTrue(event.progressive)
        task = UnlockTask.objects.get(event=event)
        self.assertTrue(ChartUnlock.objects.filter(task=task, chart=chart).exists())
        chart.refresh_from_db()
        self.assertFalse(Chart.objects.get(id=chart.id).hidden)
