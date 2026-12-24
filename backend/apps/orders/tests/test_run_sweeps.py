from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase


class RunSweepsCommandTests(TestCase):
    def test_once_runs_sweeps_and_purge(self):
        with mock.patch("apps.orders.management.commands.run_sweeps.run_sweeps_once") as sweeps, \
             mock.patch("apps.orders.management.commands.run_sweeps.call_command") as purge:
            call_command("run_sweeps", "--once", stdout=StringIO())
        sweeps.assert_called_once()
        purge.assert_called_once_with("purge_old_personal_data")

    def test_purge_failure_does_not_crash_the_sweeper(self):
        with mock.patch("apps.orders.management.commands.run_sweeps.run_sweeps_once"), \
             mock.patch("apps.orders.management.commands.run_sweeps.call_command", side_effect=RuntimeError("db down")), \
             self.assertLogs("apps.orders.management.commands.run_sweeps", level="ERROR"):
            call_command("run_sweeps", "--once", stdout=StringIO())
