"""Project rules: dependencies, Docker exclusions, and no leftover debug output."""
import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE_FOR_IMPORT = {'telethon': 'telethon', 'PIL': 'pillow', 'fontTools': 'fonttools', 'rlottie_python': 'rlottie-python',
                      'edge_tts': 'edge-tts', 'gtts': 'gtts', 'tzdata': 'tzdata',
                      'fal_client': 'fal-client'}


def _requirements():
    names = set()
    for line in (ROOT / 'requirements.txt').read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            names.add(line.split('==')[0].strip().lower())
    return names


def _third_party_imports():
    found = set()
    files = list((ROOT / 'bot').rglob('*.py')) + [ROOT / 'q.py', ROOT / 'gen_session.py']
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name.split('.')[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split('.')[0]]
            else:
                continue
            for name in names:
                if name in sys.stdlib_module_names or name == 'bot':
                    continue
                found.add(name)
    return found


def test_every_third_party_import_is_in_requirements():
    requirements = _requirements()
    missing = []
    for name in _third_party_imports():
        package = PACKAGE_FOR_IMPORT.get(name, name).lower()
        if package not in requirements:
            missing.append(name)
    assert not missing, f'imported but not in requirements.txt: {missing}'


def test_no_font_download_dependency_and_no_numpy():
    requirements = _requirements()
    assert 'brotli' not in requirements   # only needed for WOFF2 downloads, which are gone
    assert 'fonttools' in requirements    # used to read DejaVu's character map
    assert 'numpy' not in requirements


def test_tests_are_excluded_from_the_docker_image():
    ignored = (ROOT / '.dockerignore').read_text().split()
    assert 'tests/' in ignored


def test_new_settings_are_documented_in_readme():
    readme = (ROOT / 'README.md').read_text()
    for name in ('SAVED_LOGS', 'QUOTE_CONCURRENCY'):
        assert name in readme, name


def test_dockerfile_installs_the_fonts_at_build_time():
    dockerfile = (ROOT / 'Dockerfile').read_text()
    assert 'fonts-dejavu-core' in dockerfile and 'fonts-noto-core' in dockerfile
    assert 'curl' not in dockerfile and 'wget' not in dockerfile


def test_render_blueprint_matches_free_plan():
    """Free Render plans have no persistent disk, so the Blueprint must not ask for one."""
    import yaml
    service = yaml.safe_load((ROOT / 'render.yaml').read_text())['services'][0]
    assert service['plan'] == 'free'
    assert 'disk' not in service
    assert service['healthCheckPath'] == '/'


def test_concurrent_downloads_of_one_file_are_safe(tmp_path, monkeypatch):
    """Two quotes can fetch the same emoji at once: every write must land intact, with no stray .part files."""
    import threading
    from bot.web import net
    payload = b'PNGDATA' * 1000
    monkeypatch.setattr(net, '_download', lambda url, level=None: payload)
    dest = str(tmp_path / 'emoji.png')
    results = []
    threads = [threading.Thread(target=lambda: results.append(net.fetch_url('http://x', dest))) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(results)
    assert open(dest, 'rb').read() == payload
    assert [p.name for p in tmp_path.iterdir()] == ['emoji.png']


def test_cancelled_ffmpeg_is_killed(monkeypatch):
    """.stop cancels a sticker render: its ffmpeg child must be killed, not left running."""
    import asyncio
    from bot.quotes import webm

    class Proc:
        killed = False
        returncode = None

        async def wait(self):
            await asyncio.Event().wait()   # never finishes on its own

        def kill(self):
            self.killed = True

    proc = Proc()

    async def fake_exec(*args, **kwargs):
        return proc

    monkeypatch.setattr(webm.asyncio, 'create_subprocess_exec', fake_exec)

    async def scenario():
        task = asyncio.ensure_future(webm.run_ffmpeg(['-version'], 60))
        await asyncio.sleep(0.01)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())
    assert proc.killed
