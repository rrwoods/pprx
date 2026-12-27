import pprxweb.settings as app_settings
from pprxweb.settings import get_current_version_id
from scorebrowser.models import Version
from scorebrowser.tests import PPRXTestCase


class CurrentVersionTests(PPRXTestCase):
    def test_resolves_latest_version_id_and_caches_it(self):
        with self.assertNumQueries(1):
            self.assertEqual(get_current_version_id(), 20)

        with self.assertNumQueries(0):
            self.assertEqual(get_current_version_id(), 20)

    def test_resolves_newly_added_version_after_cache_reset(self):
        self.assertEqual(get_current_version_id(), 20)
        newer = Version.objects.create(name="WORLD 2")
        app_settings._CURRENT_VERSION_ID = None
        self.assertEqual(get_current_version_id(), newer.id)
