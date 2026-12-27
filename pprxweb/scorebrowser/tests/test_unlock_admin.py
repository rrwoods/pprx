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

    def test_manage_unlocks_renders_event_controls_and_task_link(self):
        version = Version.objects.get(id=20)
        group = create_unlock_group(name="Time-limited events", ordering=10)
        event = UnlockEvent.objects.create(version=version, group=group, name="Spring Event", ordering=10)

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("manage_unlock_event", args=[event.id]))
        self.assertContains(response, reverse("rename_unlock_event", args=[event.id]))
        self.assertContains(response, reverse("delete_unlock_event", args=[event.id]))

    def test_manage_unlock_event_displays_tasks_and_chart_context(self):
        version = Version.objects.get(id=20)
        group = create_unlock_group(name="Time-limited events", ordering=10)
        event = UnlockEvent.objects.create(version=version, group=group, name="Summer Event", ordering=10)
        task1 = UnlockTask.objects.create(event=event, name="First Task", ordering=10)
        task2 = UnlockTask.objects.create(event=event, name="Second Task", ordering=20)
        song = create_song(id="ev_song", version=version, title="Event Song")
        chart = create_chart(song=song, difficulty_id=3, rating=15, hidden=False)
        ChartUnlock.objects.create(task=task1, chart=chart)

        response = self.client.get(reverse("manage_unlock_event", args=[event.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Summer Event")
        self.assertContains(response, "First Task")
        self.assertContains(response, "Second Task")
        self.assertContains(response, "Event Song")
        self.assertContains(response, reverse("rename_unlock_task", args=[task1.id]))
        self.assertContains(response, reverse("delete_task", args=[task2.id]))

    def test_manage_unlock_event_rejects_non_staff_and_anonymous(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Protected Event", ordering=10)

        non_staff = DjangoUser.objects.create_user(username="regular", email="reg@example.com", is_staff=False)
        self.client.force_login(non_staff)
        response = self.client.get(reverse("manage_unlock_event", args=[event.id]))
        self.assertRedirects(response, reverse("forbidden"), target_status_code=403)

        self.client.logout()
        response = self.client.get(reverse("manage_unlock_event", args=[event.id]))
        self.assertRedirects(response, reverse("forbidden"), target_status_code=403)

    def test_rename_unlock_event_strips_whitespace_and_persists(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Old Event Name", ordering=10)

        response = self.client.post(
            reverse("rename_unlock_event", args=[event.id]),
            {"name": "  New Event Name  "},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "New Event Name")
        event.refresh_from_db()
        self.assertEqual(event.name, "New Event Name")

    def test_rename_unlock_event_rejects_blank_name(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Keep Me", ordering=10)

        response = self.client.post(
            reverse("rename_unlock_event", args=[event.id]),
            {"name": "   \t  "},
        )

        self.assertEqual(response.status_code, 400)
        event.refresh_from_db()
        self.assertEqual(event.name, "Keep Me")

    def test_rename_unlock_task_strips_whitespace_and_rejects_blank(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Event", ordering=10)
        task = UnlockTask.objects.create(event=event, name="Old Task Name", ordering=10)

        ok_response = self.client.post(
            reverse("rename_unlock_task", args=[task.id]),
            {"name": "  Updated Task  "},
        )
        self.assertEqual(ok_response.status_code, 200)
        self.assertEqual(ok_response.json()["name"], "Updated Task")
        task.refresh_from_db()
        self.assertEqual(task.name, "Updated Task")

        bad_response = self.client.post(
            reverse("rename_unlock_task", args=[task.id]),
            {"name": ""},
        )
        self.assertEqual(bad_response.status_code, 400)
        task.refresh_from_db()
        self.assertEqual(task.name, "Updated Task")

    def test_rename_endpoints_require_post_and_staff(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Event", ordering=10)
        task = UnlockTask.objects.create(event=event, name="Task", ordering=10)

        self.assertEqual(self.client.get(reverse("rename_unlock_event", args=[event.id])).status_code, 405)
        self.assertEqual(self.client.get(reverse("rename_unlock_task", args=[task.id])).status_code, 405)

        non_staff = DjangoUser.objects.create_user(username="nonstaff2", email="ns2@example.com", is_staff=False)
        self.client.force_login(non_staff)
        self.assertEqual(
            self.client.post(reverse("rename_unlock_event", args=[event.id]), {"name": "Hacked"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse("rename_unlock_task", args=[task.id]), {"name": "Hacked"}).status_code,
            403,
        )

        self.client.logout()
        self.assertEqual(
            self.client.post(reverse("rename_unlock_event", args=[event.id]), {"name": "Hacked"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse("rename_unlock_task", args=[task.id]), {"name": "Hacked"}).status_code,
            403,
        )
        event.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(event.name, "Event")
        self.assertEqual(task.name, "Task")

    def test_delete_task_make_default_leaves_charts_visible(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Event", ordering=10)
        task = UnlockTask.objects.create(event=event, name="Task", ordering=10)
        song = create_song(id="dt_song", version=version, title="DT Song")
        chart = create_chart(song=song, difficulty_id=3, rating=14, hidden=False)
        ChartUnlock.objects.create(task=task, chart=chart)

        response = self.client.post(reverse("delete_task", args=[task.id]))

        self.assertRedirects(response, reverse("manage_unlock_event", args=[event.id]))
        self.assertFalse(UnlockTask.objects.filter(id=task.id).exists())
        chart.refresh_from_db()
        self.assertFalse(chart.hidden)

    def test_delete_task_rehide_only_hides_orphaned_charts(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Event", ordering=10)
        task1 = UnlockTask.objects.create(event=event, name="Task 1", ordering=10)
        task2 = UnlockTask.objects.create(event=event, name="Task 2", ordering=20)
        song = create_song(id="rh_song", version=version, title="RH Song")
        orphan_chart = create_chart(song=song, difficulty_id=3, rating=14, hidden=False)
        shared_chart = create_chart(song=song, difficulty_id=4, rating=17, hidden=False)
        ChartUnlock.objects.create(task=task1, chart=orphan_chart)
        ChartUnlock.objects.create(task=task1, chart=shared_chart)
        ChartUnlock.objects.create(task=task2, chart=shared_chart)

        response = self.client.post(reverse("delete_task", args=[task1.id]), {"rehide": "1"})

        self.assertRedirects(response, reverse("manage_unlock_event", args=[event.id]))
        self.assertFalse(UnlockTask.objects.filter(id=task1.id).exists())
        orphan_chart.refresh_from_db()
        shared_chart.refresh_from_db()
        self.assertTrue(orphan_chart.hidden)
        self.assertFalse(shared_chart.hidden)

    def test_delete_unlock_event_make_default_and_rehide(self):
        version = Version.objects.get(id=20)
        event_default = UnlockEvent.objects.create(version=version, name="Defaulted Event", ordering=10)
        task_default = UnlockTask.objects.create(event=event_default, name="T1", ordering=10)
        song1 = create_song(id="ed_song1", version=version, title="ED Song 1")
        chart1 = create_chart(song=song1, difficulty_id=3, rating=13, hidden=False)
        ChartUnlock.objects.create(task=task_default, chart=chart1)

        resp1 = self.client.post(reverse("delete_unlock_event", args=[event_default.id]))
        self.assertRedirects(resp1, reverse("manage_unlocks"))
        self.assertFalse(UnlockEvent.objects.filter(id=event_default.id).exists())
        chart1.refresh_from_db()
        self.assertFalse(chart1.hidden)

        event_rehide = UnlockEvent.objects.create(version=version, name="Rehide Event", ordering=20)
        task_rehide = UnlockTask.objects.create(event=event_rehide, name="T2", ordering=10)
        other_event = UnlockEvent.objects.create(version=version, name="Other Event", ordering=30)
        other_task = UnlockTask.objects.create(event=other_event, name="Other Task", ordering=10)
        song2 = create_song(id="ed_song2", version=version, title="ED Song 2")
        orphan_chart = create_chart(song=song2, difficulty_id=3, rating=15, hidden=False)
        shared_chart = create_chart(song=song2, difficulty_id=4, rating=18, hidden=False)
        ChartUnlock.objects.create(task=task_rehide, chart=orphan_chart)
        ChartUnlock.objects.create(task=task_rehide, chart=shared_chart)
        ChartUnlock.objects.create(task=other_task, chart=shared_chart)

        resp2 = self.client.post(reverse("delete_unlock_event", args=[event_rehide.id]), {"rehide": "1"})
        self.assertRedirects(resp2, reverse("manage_unlocks"))
        self.assertFalse(UnlockEvent.objects.filter(id=event_rehide.id).exists())
        self.assertFalse(UnlockTask.objects.filter(id=task_rehide.id).exists())
        orphan_chart.refresh_from_db()
        shared_chart.refresh_from_db()
        self.assertTrue(orphan_chart.hidden)
        self.assertFalse(shared_chart.hidden)

    def test_delete_endpoints_require_post_and_staff(self):
        version = Version.objects.get(id=20)
        event = UnlockEvent.objects.create(version=version, name="Event", ordering=10)
        task = UnlockTask.objects.create(event=event, name="Task", ordering=10)

        self.assertEqual(self.client.get(reverse("delete_unlock_event", args=[event.id])).status_code, 405)
        self.assertEqual(self.client.get(reverse("delete_task", args=[task.id])).status_code, 405)

        non_staff = DjangoUser.objects.create_user(username="nonstaff3", email="ns3@example.com", is_staff=False)
        self.client.force_login(non_staff)
        self.assertEqual(self.client.post(reverse("delete_unlock_event", args=[event.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("delete_task", args=[task.id])).status_code, 403)

        self.client.logout()
        self.assertEqual(self.client.post(reverse("delete_unlock_event", args=[event.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("delete_task", args=[task.id])).status_code, 403)
        self.assertTrue(UnlockEvent.objects.filter(id=event.id).exists())
        self.assertTrue(UnlockTask.objects.filter(id=task.id).exists())

    def test_admin_and_manage_unlocks_reject_anonymous_without_500(self):
        self.client.logout()
        for url_name in ("admin", "manage_unlocks"):
            response = self.client.get(reverse(url_name))
            self.assertRedirects(response, reverse("forbidden"), target_status_code=403)

    def test_search_visible_charts_requires_staff_and_handles_empty_query(self):
        version = Version.objects.get(id=20)
        song = create_song(id="vis_auth", version=version, title="Visible Song")
        create_chart(song=song, difficulty_id=3, rating=14, hidden=False)

        response = self.client.get(reverse("search_visible_charts"), {"q": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"songs": [], "truncated": False})

        non_staff = DjangoUser.objects.create_user(username="nonstaff_search", email="nss@example.com", is_staff=False)
        self.client.force_login(non_staff)
        self.assertEqual(
            self.client.get(reverse("search_visible_charts"), {"q": "Visible"}).status_code,
            403,
        )

        self.client.logout()
        self.assertEqual(
            self.client.get(reverse("search_visible_charts"), {"q": "Visible"}).status_code,
            403,
        )

    def test_search_visible_charts_returns_only_non_hidden_charts_grouped_and_sorted(self):
        version = Version.objects.get(id=20)
        song_z = create_song(id="s_z", version=version, title="Zeta Track")
        song_a = create_song(id="s_a", version=version, title="alpha Track")
        song_hidden = create_song(id="s_h", version=version, title="Hidden Track")

        z_esp = create_chart(song=song_z, difficulty_id=3, rating=15, hidden=False)
        a_bsp = create_chart(song=song_a, difficulty_id=1, rating=7, hidden=False)
        a_csp_hidden = create_chart(song=song_a, difficulty_id=4, rating=18, hidden=True)
        create_chart(song=song_hidden, difficulty_id=3, rating=14, hidden=True)

        response = self.client.get(reverse("search_visible_charts"), {"q": "track"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "songs": [
                    {
                        "song_id": song_a.id,
                        "title": "alpha Track",
                        "charts": [None, a_bsp.id, None, None, None],
                    },
                    {
                        "song_id": song_z.id,
                        "title": "Zeta Track",
                        "charts": [None, None, None, z_esp.id, None],
                    },
                ],
                "truncated": False,
            },
        )
        self.assertNotIn(a_csp_hidden.id, response.json()["songs"][0]["charts"])

    def test_search_visible_charts_matches_alternate_title_fields_multi_term(self):
        version = Version.objects.get(id=20)
        song = create_song(
            id="alt_song",
            version=version,
            title="紅焔",
            romanized_title="Kouen",
            searchable_title="scarlet flame",
            alternate_title="crimson blaze 24",
        )
        chart = create_chart(song=song, difficulty_id=3, rating=16, hidden=False)

        for query in ("kouen", "SCARLET 24", "crimson flame"):
            response = self.client.get(reverse("search_visible_charts"), {"q": query})
            self.assertEqual(response.status_code, 200)
            songs = response.json()["songs"]
            self.assertEqual([s["song_id"] for s in songs], [song.id], msg=f"query={query!r}")
            self.assertEqual(songs[0]["charts"][3], chart.id)

    def test_search_visible_charts_caps_results_and_marks_truncated(self):
        version = Version.objects.get(id=20)
        for i in range(30):
            song = create_song(id=f"cap_{i:02d}", version=version, title=f"Common Song {i:02d}")
            create_chart(song=song, difficulty_id=3, rating=12, hidden=False)

        response = self.client.get(reverse("search_visible_charts"), {"q": "common song"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["songs"]), 25)
        self.assertTrue(data["truncated"])
        self.assertEqual(data["songs"][0]["title"], "Common Song 00")
        self.assertEqual(data["songs"][-1]["title"], "Common Song 24")

    def test_manage_unlocks_renders_visible_chart_search_even_without_hidden_charts(self):
        version = Version.objects.get(id=20)
        visible_song = create_song(id="only_vis", version=version, title="Only Visible Song")
        visible_chart = create_chart(song=visible_song, difficulty_id=3, rating=13, hidden=False)

        response = self.client.get(reverse("manage_unlocks"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="add-task"')
        self.assertContains(response, 'id="visible-chart-search"')
        self.assertContains(response, f'data-search-url="{reverse("search_visible_charts")}"')
        self.assertNotContains(response, "Only Visible Song")
        self.assertNotContains(response, f'name="{visible_chart.id}"')

    def test_unlock_actions_attach_non_hidden_charts(self):
        version = Version.objects.get(id=20)
        gp_group = create_unlock_group(name="Grand Prix advance play", ordering=10)
        es_group = create_unlock_group(name="Extra Savior", ordering=20)
        tl_group = create_unlock_group(name="Time-limited events", ordering=30)
        gp_event = UnlockEvent.objects.create(version=version, group=gp_group, name="GP Packs", ordering=10)
        tl_event = UnlockEvent.objects.create(version=version, group=tl_group, name="Limited Event", ordering=20)

        song = create_song(id="vis_attach", version=version, title="Already Visible Song")
        chart = create_chart(song=song, difficulty_id=3, rating=15, hidden=False)

        r_task = self.client.post(
            reverse("add_task_post"),
            {"event_id": str(tl_event.id), "name": "Visible Task", str(chart.id): "on"},
        )
        self.assertRedirects(r_task, reverse("manage_unlocks"))
        self.assertTrue(
            ChartUnlock.objects.filter(task__event=tl_event, task__name="Visible Task", chart=chart).exists()
        )

        r_gp = self.client.post(
            reverse("add_gp_pack", args=[gp_event.id]),
            {"name": "Visible GP Pack", str(chart.id): "on"},
        )
        self.assertRedirects(r_gp, reverse("manage_unlocks"))
        self.assertTrue(
            ChartUnlock.objects.filter(task__event=gp_event, task__name="Visible GP Pack", chart=chart).exists()
        )

        r_es = self.client.post(
            reverse("add_extra_savior", args=[es_group.id]),
            {"name": "Visible ES Folder", str(chart.id): "on"},
        )
        self.assertRedirects(r_es, reverse("manage_unlocks"))
        self.assertTrue(
            ChartUnlock.objects.filter(
                task__event__name="Visible ES Folder", chart=chart, extra=True
            ).exists()
        )

        r_gb = self.client.post(
            reverse("add_galaxy_brave", args=[tl_group.id]),
            {"name": "Visible Boss", str(chart.id): "on"},
        )
        self.assertRedirects(r_gb, reverse("manage_unlocks"))
        self.assertTrue(
            ChartUnlock.objects.filter(
                task__event__name="GALAXY BRAVE: VISIBLE BOSS", chart=chart
            ).exists()
        )

        chart.refresh_from_db()
        self.assertFalse(chart.hidden)
