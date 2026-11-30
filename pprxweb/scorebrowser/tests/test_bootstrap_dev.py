from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from scorebrowser.models import Difficulty, Song, User


class BootstrapDevCommandTests(TestCase):
    @override_settings(DEBUG=False)
    def test_refuses_when_debug_is_false(self):
        with self.assertRaisesMessage(CommandError, "DEBUG is True"):
            call_command("bootstrap_dev")

    @override_settings(DEBUG=True)
    @patch("scorebrowser.management.commands.bootstrap_dev.call_command")
    def test_refuses_when_database_is_not_empty(self, mock_call_command):
        Difficulty.objects.create(id=0, name="Beginner")
        with self.assertRaisesMessage(CommandError, "Database is not empty"):
            call_command("bootstrap_dev")
        mock_call_command.assert_called_once_with(
            "migrate", interactive=False, stdout=mock_call_command.call_args.kwargs["stdout"], stderr=mock_call_command.call_args.kwargs["stderr"]
        )

    @override_settings(DEBUG=True)
    @patch("scorebrowser.management.commands.bootstrap_dev.call_command")
    def test_runs_migrate_and_loaddata_on_empty_database(self, mock_call_command):
        Difficulty.objects.all().delete()
        Song.objects.all().delete()
        User.objects.all().delete()

        out = StringIO()
        call_command("bootstrap_dev", stdout=out)

        self.assertEqual(mock_call_command.call_count, 2)
        self.assertEqual(mock_call_command.call_args_list[0].args, ("migrate",))
        self.assertEqual(mock_call_command.call_args_list[1].args, ("loaddata", "basedata", "catalog"))
        self.assertIn("Bootstrapped development database", out.getvalue())
