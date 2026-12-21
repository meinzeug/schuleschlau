import os
import tempfile

from cryptography.fernet import Fernet
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

test_url = os.getenv("TEST_DATABASE_URL", "")
if test_url and any(os.getenv(name) == "1" for name in ("PARENT_MULTICHILD_BROWSER", "PARENT_MULTICHILD_PDF_BROWSER", "PARENT_PREFS_CAS_BROWSER", "RECALL_MOBILE_BROWSER", "NOTIFICATION_LOCAL_BROWSER", "SCHULBUDDY_LOCAL_BROWSER", "AUTH_LOCAL_BROWSER")):
    raise RuntimeError("Browser checks require an automatically isolated SQLite database; unset TEST_DATABASE_URL.")
if test_url and os.getenv("BETA_LOCAL_BROWSER") == "1":
    raise RuntimeError("Beta browser checks require an automatically isolated SQLite database; unset TEST_DATABASE_URL.")
if test_url and (os.getenv("NOTEBOOK_LOCAL_BROWSER") == "1" or os.getenv("SYNTHETIC_PHOTO_MONTH") == "1"):
    raise RuntimeError(
        "Notebook browser checks require an automatically isolated SQLite database; unset TEST_DATABASE_URL."
    )
if test_url and os.getenv("LOGOUT_COOKIE_RACE_BROWSER") == "1":
    raise RuntimeError("Logout browser checks require an automatically isolated SQLite database; unset TEST_DATABASE_URL.")
if test_url and os.getenv("SITE_CAS_LEGACY_BROWSER") == "1":
    raise RuntimeError("Site CAS browser checks require an automatically isolated SQLite database; unset TEST_DATABASE_URL.")
if test_url and os.getenv("SHOP_LOCAL_BROWSER") == "1":
    raise RuntimeError("Shop browser checks require automatically isolated SQLite; unset TEST_DATABASE_URL.")
_directory = tempfile.mkdtemp(prefix="schulpilot-tests-")
if test_url:
    if not (make_url(test_url).database or "").endswith("_test"):
        raise RuntimeError("Integration tests require a dedicated database ending in _test")
_EXPECTED_TEST_DATABASE_URL = test_url or "sqlite:///" + _directory + "/test.sqlite"
os.environ["DATABASE_URL"] = _EXPECTED_TEST_DATABASE_URL
os.environ["DATA_DIR"] = _directory
os.environ["MASTER_KEY"] = Fernet.generate_key().decode()
os.environ["ENVIRONMENT"] = "test"
os.environ["PUBLIC_URL"] = "http://testserver"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from schulpilot import auth, families  # noqa: E402
from schulpilot.config import runtime_settings, settings  # noqa: E402
from schulpilot.db import DB, Base, Family, FamilyTrial, Installation, StoreConfiguration, engine, init_db  # noqa: E402
from schulpilot.main import app  # noqa: E402

HEADERS = {"X-Schulpilot-Request": "1", "X-Client-Platform": "native"}


def require_test_database(actual_engine, actual_settings, expected_url):
    """Refuse cached application state before any destructive test setup."""
    try:
        matches = make_url(actual_engine.url) == make_url(expected_url)
    except (ArgumentError, AttributeError, TypeError, ValueError):
        matches = False
    if not matches or getattr(actual_settings, "environment", None) != "test":
        raise RuntimeError("Destructive test setup requires the dedicated test database and test settings.")


@pytest.fixture(autouse=True)
def clean_database():
    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    old = dict(settings.__dict__)
    Base.metadata.drop_all(engine)
    init_db()
    with DB.begin() as db:
        db.get(Installation, 1).completed = True
    yield
    for key, value in old.items():
        object.__setattr__(settings, key, value)


@pytest.fixture
def api():
    with TestClient(app, headers=HEADERS, raise_server_exceptions=True) as client:
        yield client


@pytest.fixture
def mailbox(monkeypatch):
    messages = []

    def send(email, subject, text, route, token):
        messages.append({"email": email, "route": route, "token": token})

    for module in (auth, families):
        monkeypatch.setattr(module, "require_mail", lambda: None)
        monkeypatch.setattr(module, "send_link", send)
    return messages


def register(api, mailbox, email="parent@example.org", *, historical_pilot=True):
    response = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "secure-parent-pass-123",
            "display_name": "Test-Eltern",
            "family_name": "Testfamilie",
            "adult_consent": True,
        },
    )
    assert response.status_code == 201, response.text
    token = mailbox[-1]["token"]
    assert api.post("/api/auth/verify", json={"token": token}).status_code == 200
    login = api.post("/api/auth/login", json={"username": email, "password": "secure-parent-pass-123"})
    assert login.status_code == 200, login.text
    data = login.json()
    if historical_pilot:
        # Existing learning/privacy suites intentionally model pre-launch pilot
        # families. This DB seed is NOT evidence of current public-signup access.
        # Actual signup/commerce tests pass False or use the public route directly.
        with DB.begin() as db:
            shop = db.get(StoreConfiguration, 1)
            if not shop or not (shop.ever_enabled or shop.ever_trial_enabled):
                site = runtime_settings(db)
                for value in data["user"]["families"]:
                    family = db.get(Family, value["id"])
                    if family and not db.get(FamilyTrial, family.id):
                        family.commerce_required = False
                        family.plan = site.default_plan
                        family.child_limit = site.default_child_limit
                        family.call_limit = site.default_call_limit
                        family.budget_micros = site.default_budget_micros
    api.headers["Authorization"] = "Bearer " + data["token"]
    return data["user"]


def create_child(api, user, username="test-child"):
    response = api.post(
        f"/api/families/{user['families'][0]['id']}/children",
        json={
            "display_name": "Testkind",
            "username": username,
            "password": "secure-child-pass-123",
            "grade": 6,
            "subjects": ["Mathematik"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def household(api, mailbox):
    user = register(api, mailbox)
    child = create_child(api, user)
    return user, child
