import os
import sys
import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# Ensure tests never touch the workspace civic.db or production DATABASE_URL.
# Setting DATABASE_URL="" (rather than deleting it) prevents load_dotenv(override=False)
# in app.py from loading a local .env production URL during pytest.
if 'TEST_DATABASE_URL' in os.environ:
    os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
else:
    os.environ['DATABASE_URL'] = ''


@pytest.fixture()
def test_app(tmp_path, monkeypatch):
    db_file = tmp_path / 'test_civic.db'
    monkeypatch.setenv('DB_PATH', str(db_file))
    if 'TEST_DATABASE_URL' in os.environ:
        monkeypatch.setenv('DATABASE_URL', os.environ['TEST_DATABASE_URL'])
    else:
        monkeypatch.setenv('DATABASE_URL', '')

    import app as civic_app
    civic_app.DB_PATH = str(db_file)
    civic_app.app.config.update(
        TESTING=True,
        ENFORCE_CSRF_IN_TESTS=False,
        ENFORCE_RATE_LIMIT_IN_TESTS=False,
    )
    civic_app._AUTH_RATE_BUCKETS.clear()
    civic_app.init_schema()
    return civic_app


@pytest.fixture()
def client(test_app):
    return test_app.app.test_client()


@pytest.fixture()
def seeded_app(test_app):
    import seed as demo_seed
    demo_seed.seed_demo_data()
    return test_app


@pytest.fixture()
def seeded_client(seeded_app):
    return seeded_app.app.test_client()
