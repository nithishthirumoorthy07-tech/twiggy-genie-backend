import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Use isolated in-memory/temp SQLite DB for tests
TEST_DB = ROOT / "backend" / "tests" / "test_twiggy.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["ORDER_SIMULATOR_ENABLED"] = "false"
os.environ["GEMINI_API_KEY"] = ""
os.environ["JWT_SECRET_KEY"] = "test-secret-key-twiggy-genie-2026-deterministic"

import pytest
from fastapi.testclient import TestClient

from backend.app.database.base import Base
from backend.app.database.session import SessionLocal, engine
from backend.app.main import app
from backend.app.services.dataset_importer import import_dataset


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        import_dataset(db)
    finally:
        db.close()
    yield
    engine.dispose()
    if TEST_DB.exists():
        TEST_DB.unlink()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def make_eval_token(client: TestClient, diet="veg", allergens=None, city="Salem", budget=500):
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["token"]
    assert token
    return token
