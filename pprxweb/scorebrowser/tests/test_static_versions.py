import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


REPO_ROOT = settings.BASE_DIR.parent
SCRIPT = REPO_ROOT / 'scripts' / 'check_static_versions.py'


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


def _init_repo(root: Path) -> None:
    _git(root, 'init', '-b', 'main')
    _git(root, 'config', 'user.email', 'test@example.com')
    _git(root, 'config', 'user.name', 'Test User')


def _commit_all(root: Path, message: str) -> None:
    _git(root, 'add', '-A')
    _git(root, 'commit', '-m', message)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8', newline='\n')


def _run_check(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


class StaticVersionsCheckTests(SimpleTestCase):
    def test_valid_version_and_static_refs_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores.js', 'console.log(1)\n')
            _write(
                root / 'pprxweb' / 'scorebrowser' / 'templates' / 'scorebrowser' / 'scores.html',
                '<script src="{% static \'scores.js\' %}"></script>\n',
            )

            result = _run_check(root)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_or_invalid_version_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores.js', '')
            _write(
                root / 'pprxweb' / 'scorebrowser' / 'templates' / 'scorebrowser' / 'scores.html',
                '<script src="{% static \'scores.js\' %}"></script>\n',
            )

            missing = _run_check(root)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn('VERSION', missing.stderr)

            _write(root / 'pprxweb' / 'VERSION', '2.4\n')
            malformed = _run_check(root)
            self.assertNotEqual(malformed.returncode, 0)
            self.assertIn('VERSION', malformed.stderr)

    def test_missing_template_static_references_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'exists.js', '')
            _write(
                root / 'pprxweb' / 'scorebrowser' / 'templates' / 'scorebrowser' / 'page.html',
                '\n'.join([
                    '<script src="{% static \'exists.js\' %}"></script>',
                    '<script src="{% static \'missing.js\' %}"></script>',
                    '<link rel="stylesheet" href="{% static \'missing.css\' %}">',
                    '<img src="{% static "missing.png" %}">',
                    '<div data-x="{% static \'missing.json\' %}"></div>',
                ]) + '\n',
            )

            result = _run_check(root)
            self.assertNotEqual(result.returncode, 0)
            for asset in ('missing.js', 'missing.css', 'missing.png', 'missing.json'):
                self.assertIn(asset, result.stderr)
            self.assertNotIn('exists.js', result.stderr)

    def test_staged_requires_strictly_newer_version_for_js_css_json(self):
        for filename in ('scores.js', 'styles.css', 'ranks.json'):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _init_repo(root)
                _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
                _write(root / 'pprxweb' / 'scorebrowser' / 'static' / filename, 'v1\n')
                _commit_all(root, 'initial')

                _write(root / 'pprxweb' / 'scorebrowser' / 'static' / filename, 'v2\n')
                _git(root, 'add', f'pprxweb/scorebrowser/static/{filename}')

                unbumped = _run_check(root, '--staged')
                self.assertNotEqual(unbumped.returncode, 0)
                self.assertIn('VERSION', unbumped.stderr)

                _write(root / 'pprxweb' / 'VERSION', '2.3.9\n')
                _git(root, 'add', 'pprxweb/VERSION')
                downgraded = _run_check(root, '--staged')
                self.assertNotEqual(downgraded.returncode, 0)

                _write(root / 'pprxweb' / 'VERSION', '2.4.1\n')
                _git(root, 'add', 'pprxweb/VERSION')
                bumped = _run_check(root, '--staged')
                self.assertEqual(bumped.returncode, 0, bumped.stderr)

    def test_base_allows_image_and_non_static_changes_without_bump(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'icon.png', 'png1\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'views.py', 'x = 1\n')
            _commit_all(root, 'initial')

            _git(root, 'checkout', '-b', 'feature')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'icon.png', 'png2\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'views.py', 'x = 2\n')
            _commit_all(root, 'update icon and view')

            result = _run_check(root, '--base', 'main')
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_base_bootstrap_passes_when_version_file_newly_introduced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores-2.2.15.js', 'v1\n')
            _commit_all(root, 'initial without VERSION')

            _git(root, 'checkout', '-b', 'feature')
            (root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores-2.2.15.js').unlink()
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores.js', 'v1\n')
            _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
            _commit_all(root, 'introduce VERSION and unversion static')

            result = _run_check(root, '--base', 'main')
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_base_requires_bump_when_js_changed_on_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            _write(root / 'pprxweb' / 'VERSION', '2.4.0\n')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores.js', 'v1\n')
            _commit_all(root, 'initial')

            _git(root, 'checkout', '-b', 'feature')
            _write(root / 'pprxweb' / 'scorebrowser' / 'static' / 'scores.js', 'v2\n')
            _commit_all(root, 'edit scores.js without bump')

            unbumped = _run_check(root, '--base', 'main')
            self.assertNotEqual(unbumped.returncode, 0)

            _write(root / 'pprxweb' / 'VERSION', '2.5.0\n')
            _commit_all(root, 'bump version')

            bumped = _run_check(root, '--base', 'main')
            self.assertEqual(bumped.returncode, 0, bumped.stderr)

    def test_repo_passes_static_versions_check(self):
        result = _run_check(REPO_ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
