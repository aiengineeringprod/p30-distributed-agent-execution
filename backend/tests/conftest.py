import os

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.config import Settings
from app.contracts import Principal
from app.db import create_engine, schema_statements

OPERATOR_KEY = "op-learning-lab-" + "x" * 32
VIEWER_KEY = "view-learning-lab-" + "y" * 32
PARTNER_KEY = "op-partner-team-" + "z" * 32
AUTH_KEYS = {
    OPERATOR_KEY: Principal(tenant_id="learning-lab", caller_id="engineer-a", role="operator"),
    VIEWER_KEY: Principal(tenant_id="learning-lab", caller_id="auditor-a", role="viewer"),
    PARTNER_KEY: Principal(tenant_id="partner-team", caller_id="engineer-b", role="operator"),
}
TEST_DB = os.getenv("TEST_DATABASE_URL", "")
TRUNCATE_SQL = (
    "TRUNCATE audit_events, recovery_events, external_deliveries, effects, task_steps, "
    "task_events, tasks, workers RESTART IDENTITY CASCADE"
)


def pytest_collection_modifyitems(config, items):
    if TEST_DB:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        if "db" in item.keywords or "kill" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=TEST_DB or "postgresql+asyncpg://unused@localhost/unused",
        auth_keys=AUTH_KEYS,
        lease_seconds=2.0,
        heartbeat_seconds=0.3,
        dead_after_seconds=1.0,
        sweep_interval_seconds=0.3,
        poll_interval_seconds=0.05,
        backoff_base_seconds=0.05,
        backoff_cap_seconds=0.2,
        worker_id="test-worker",
        worker_role="executor",
    )


@pytest_asyncio.fixture
async def engine(settings):
    eng = create_engine(settings.database_url)
    async with eng.begin() as conn:
        for statement in schema_statements():
            await conn.execute(text(statement))
        await conn.execute(text(TRUNCATE_SQL))
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def client(settings, engine):
    from app.main import create_app
    from app.store import Store

    app = create_app(settings)
    app.state.settings = settings
    app.state.engine = engine
    app.state.store = Store(engine)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
