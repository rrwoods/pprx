import json
from django.contrib.auth.models import User as DjangoUser
from django.urls import reverse
from scorebrowser.models import UnlockEvent, UnlockGroup, Version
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
        self.assertEqual(json.loads(response.context["unlockData"]), [])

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
        unlock_data = json.loads(response.context["unlockData"])
        self.assertEqual(len(unlock_data), 1)
        self.assertEqual(unlock_data[0]["name"], "Extra Savior Renamed")
        self.assertEqual(
            [e["id"] for e in unlock_data[0]["events"]],
            [current_event.id],
        )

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
