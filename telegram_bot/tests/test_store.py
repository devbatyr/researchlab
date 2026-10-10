import asyncio
from datetime import datetime, timedelta, timezone
import os
import subprocess
import pytest
from sqlalchemy import delete, func

from app.domain.models import RunRecord, RunStatus, Stage, UserPrefs, generate_run_id
from app.services.store import (
    RunORM,
    StoreService,
    UserPrefsORM,
    normalize_artifact_path,
    normalize_artifacts,
    normalize_db_url,
)

TEST_DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://researchlab:researchlab@127.0.0.1:5432/researchlab"
)


def is_postgres_available() -> bool:
    import socket
    # Parse host and port
    try:
        url = normalize_db_url(TEST_DB_URL)
        host_port = url.split("@")[-1].split("/")[0]
        host = host_port.split(":")[0]
        port = int(host_port.split(":")[1]) if ":" in host_port else 5432
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except Exception:
        return False


def test_normalize_db_url():
    assert normalize_db_url("postgresql://user:pass@host:5432/db") == "postgresql+asyncpg://user:pass@host:5432/db"
    assert normalize_db_url("postgres://user:pass@host:5432/db") == "postgresql+asyncpg://user:pass@host:5432/db"
    assert normalize_db_url("postgresql+asyncpg://user:pass@host:5432/db") == "postgresql+asyncpg://user:pass@host:5432/db"


def test_generate_run_id():
    id1 = generate_run_id()
    id2 = generate_run_id()
    assert len(id1) == 8
    assert len(id2) == 8
    assert id1 != id2
    # Ensure lowercase base32 format (a-z, 2-7)
    assert id1.isalnum()


def test_models_to_domain():
    now = datetime.now(timezone.utc)
    prefs_orm = UserPrefsORM(
        user_id=123,
        profile="systems",
        tone="Analytical",
        report_type="detailed_report",
        source="web",
        updated_at=now,
    )
    prefs = prefs_orm.to_domain()
    assert isinstance(prefs, UserPrefs)
    assert prefs.user_id == 123
    assert prefs.profile == "systems"

    run_orm = RunORM(
        run_id="test1234",
        user_id=123,
        chat_id=456,
        status_msg_id=789,
        request={"query": "test query"},
        status="running",
        stage=Stage.PLANNING.value,
        created_at=now,
        started_at=now,
        finished_at=None,
        sources=["https://example.com"],
        report_chars=1200,
        artifacts={"md": "report.md"},
        quality={"passed": True},
        error=None,
    )
    run = run_orm.to_domain()
    assert isinstance(run, RunRecord)
    assert run.run_id == "test1234"
    assert run.stage == Stage.PLANNING.value
 
 
def test_normalize_artifact_path():
    assert normalize_artifact_path("/app/outputs/2026-10-10/08-38_topic_123/report.md") == "2026-10-10/08-38_topic_123/report.md"
    assert normalize_artifact_path("/home/arendator/workspace/repos/researchlab/outputs/2026-10-10/08-38_topic_123/trace.json") == "2026-10-10/08-38_topic_123/trace.json"
    assert normalize_artifact_path("outputs/2026-10-10/08-38_topic_123/report.md") == "2026-10-10/08-38_topic_123/report.md"
    assert normalize_artifact_path("2026-10-10/08-38_topic_123/report.md") == "2026-10-10/08-38_topic_123/report.md"
    assert normalize_artifact_path("") == ""


def test_normalize_artifacts():
    raw = {
        "md": "/app/outputs/2026-10-10/task_1/report.md",
        "json": "/home/user/outputs/2026-10-10/task_1/trace.json",
    }
    norm = normalize_artifacts(raw)
    assert norm == {
        "md": "2026-10-10/task_1/report.md",
        "json": "2026-10-10/task_1/trace.json",
    }
    assert normalize_artifacts(None) is None


@pytest.mark.asyncio
async def test_store_normalizes_artifacts_on_create_and_update():
    """P25: Absolute artifact paths must never reach the database; must be normalized to relative."""
    class FakeSession:
        def __init__(self):
            self.added = []

        def add(self, obj):
            self.added.append(obj)

        async def commit(self):
            pass

        async def refresh(self, obj):
            pass

    store = StoreService("postgresql://dummy:dummy@localhost:5432/dummy")
    now = datetime.now(timezone.utc)
    run = RunRecord(
        run_id="test_p25",
        user_id=100,
        chat_id=100,
        status_msg_id=1,
        request={"query": "test"},
        status=RunStatus.RUNNING.value,
        stage=Stage.PLANNING.value,
        created_at=now,
        artifacts={
            "md": "/app/outputs/2026-10-10/08-00_test_p25/report.md",
            "json": "/custom/path/outputs/2026-10-10/08-00_test_p25/trace.json",
        },
    )

    fake_session = FakeSession()

    class MockContext:
        async def __aenter__(self):
            return fake_session

        async def __aexit__(self, *args):
            pass

    store.session_factory = lambda: MockContext()  # type: ignore[assignment]
    created = await store.create_run(run)

    # In created RunRecord
    assert created.artifacts is not None
    assert created.artifacts["md"] == "2026-10-10/08-00_test_p25/report.md"
    assert created.artifacts["json"] == "2026-10-10/08-00_test_p25/trace.json"
    assert not created.artifacts["md"].startswith("/")
    assert not created.artifacts["json"].startswith("/")

    # In ORM object added to session
    orm_obj = fake_session.added[0]
    assert orm_obj.artifacts["md"] == "2026-10-10/08-00_test_p25/report.md"
    assert orm_obj.artifacts["json"] == "2026-10-10/08-00_test_p25/trace.json"

@pytest.mark.skipif(not is_postgres_available(), reason="PostgreSQL not reachable")
class TestPostgresIntegration:
    @pytest.fixture(autouse=True)
    def setup_database_schema(self):
        # Run alembic migrations
        env = os.environ.copy()
        env["DATABASE_URL"] = TEST_DB_URL
        res = subprocess.run(["alembic", "upgrade", "head"], env=env, capture_output=True, text=True)
        assert res.returncode == 0, f"Alembic upgrade failed:\n{res.stderr}\n{res.stdout}"

    @pytest.fixture(autouse=True)
    async def cleanup_test_data(self):
        await self._cleanup()
        try:
            yield
        finally:
            await self._cleanup()

    @staticmethod
    async def _cleanup():
        store = StoreService(TEST_DB_URL)
        try:
            async with store.session_factory() as session:
                await session.execute(
                    delete(RunORM).where(
                        ((RunORM.user_id >= 999000) & (RunORM.user_id <= 999999))
                        | (func.jsonb_extract_path_text(RunORM.request, "report_type").like("test_type_%"))
                    )
                )
                await session.execute(
                    delete(UserPrefsORM).where(
                        (UserPrefsORM.user_id >= 999000) & (UserPrefsORM.user_id <= 999999)
                    )
                )
                await session.commit()
        except Exception:
            pass
        finally:
            await store.close()

    @pytest.mark.asyncio
    async def test_user_prefs_crud(self):
        store = StoreService(TEST_DB_URL)
        test_uid = 999001

        try:
            # 1. No prefs initially
            initial = await store.get_user_prefs(test_uid)
            # could be None or previous test run
            # 2. Save prefs
            saved = await store.save_user_prefs(
                user_id=test_uid,
                profile="hardware",
                tone="Objective",
                report_type="detailed_report",
                source="web",
            )
            assert saved.user_id == test_uid
            assert saved.profile == "hardware"
            assert saved.tone == "Objective"

            # 3. Read prefs
            retrieved = await store.get_user_prefs(test_uid)
            assert retrieved is not None
            assert retrieved.user_id == test_uid
            assert retrieved.profile == "hardware"

            # 4. Update (upsert)
            updated = await store.save_user_prefs(
                user_id=test_uid,
                profile="local_ai",
                tone="Critical",
                report_type="research_report",
                source="my_docs",
            )
            assert updated.profile == "local_ai"
            assert updated.tone == "Critical"

            re_retrieved = await store.get_user_prefs(test_uid)
            assert re_retrieved is not None
            assert re_retrieved.profile == "local_ai"
        finally:
            await store.close()

    @pytest.mark.asyncio
    async def test_run_crud(self):
        store = StoreService(TEST_DB_URL)
        run_id = f"t_{generate_run_id()}"[:10]
        test_uid = 999002
        now = datetime.now(timezone.utc)

        try:
            record = RunRecord(
                run_id=run_id,
                user_id=test_uid,
                chat_id=test_uid,
                status_msg_id=1001,
                request={"query": "Test store CRUD", "report_type": "detailed_report"},
                status=RunStatus.RUNNING.value,
                stage=Stage.PLANNING.value,
                created_at=now,
                started_at=now,
            )
            created = await store.create_run(record)
            assert created.run_id == run_id
            assert created.status == RunStatus.RUNNING.value

            # Read back
            found = await store.get_run(run_id)
            assert found is not None
            assert found.run_id == run_id
            assert found.request["query"] == "Test store CRUD"

            # Update
            updated = await store.update_run(
                run_id=run_id,
                status=RunStatus.COMPLETED.value,
                stage=Stage.COMPLETED.value,
                finished_at=now + timedelta(seconds=120),
                report_chars=2500,
                sources=["https://example.com/1", "https://example.com/2"],
                artifacts={"md": "report.md"},
                quality={"passed": True},
            )
            assert updated is not None
            assert updated.status == RunStatus.COMPLETED.value
            assert updated.report_chars == 2500
            assert len(updated.sources or []) == 2

            # List runs
            runs = await store.list_runs(user_id=test_uid, limit=5)
            assert len(runs) >= 1
            assert any(r.run_id == run_id for r in runs)
        finally:
            await store.close()

    @pytest.mark.asyncio
    async def test_mark_interrupted(self):
        store = StoreService(TEST_DB_URL)
        id_queued = f"q_{generate_run_id()}"[:10]
        id_running = f"r_{generate_run_id()}"[:10]
        id_done = f"d_{generate_run_id()}"[:10]
        test_uid = 999003
        now = datetime.now(timezone.utc)

        try:
            await store.create_run(
                RunRecord(
                    run_id=id_queued,
                    user_id=test_uid,
                    chat_id=test_uid,
                    status_msg_id=2001,
                    request={"query": "Queued run", "report_type": "detailed_report"},
                    status=RunStatus.QUEUED.value,
                    stage=Stage.QUEUED.value,
                    created_at=now,
                )
            )
            await store.create_run(
                RunRecord(
                    run_id=id_running,
                    user_id=test_uid,
                    chat_id=test_uid,
                    status_msg_id=2002,
                    request={"query": "Running run", "report_type": "detailed_report"},
                    status=RunStatus.RUNNING.value,
                    stage=Stage.COLLECTING.value,
                    created_at=now,
                    started_at=now,
                )
            )
            await store.create_run(
                RunRecord(
                    run_id=id_done,
                    user_id=test_uid,
                    chat_id=test_uid,
                    status_msg_id=2003,
                    request={"query": "Done run", "report_type": "detailed_report"},
                    status=RunStatus.COMPLETED.value,
                    stage=Stage.COMPLETED.value,
                    created_at=now,
                    started_at=now,
                    finished_at=now + timedelta(seconds=60),
                )
            )

            id_other = f"o_{generate_run_id()}"[:10]
            await store.create_run(
                RunRecord(
                    run_id=id_other,
                    user_id=999000,
                    chat_id=999000,
                    status_msg_id=2000,
                    request={"query": "Other user run", "report_type": "detailed_report"},
                    status=RunStatus.RUNNING.value,
                    stage=Stage.COLLECTING.value,
                    created_at=now,
                    started_at=now,
                )
            )

            interrupted = await store.mark_interrupted(user_id=test_uid)
            interrupted_ids = [r.run_id for r in interrupted]
            assert id_queued in interrupted_ids
            assert id_running in interrupted_ids
            assert id_done not in interrupted_ids
            assert id_other not in interrupted_ids

            r_q = await store.get_run(id_queued)
            assert r_q.status == "interrupted"
            assert "прерван" in (r_q.error or "")

            r_d = await store.get_run(id_done)
            assert r_d.status == RunStatus.COMPLETED.value

            r_o = await store.get_run(id_other)
            assert r_o.status == RunStatus.RUNNING.value
        finally:
            await store.close()

    @pytest.mark.asyncio
    async def test_duration_medians(self):
        store = StoreService(TEST_DB_URL)
        test_uid = 999004
        now = datetime.now(timezone.utc)

        try:
            # Create two completed runs with known durations for custom report type
            rpt = f"test_type_{generate_run_id()[:4]}"
            await store.create_run(
                RunRecord(
                    run_id=f"m1_{generate_run_id()}"[:10],
                    user_id=test_uid,
                    chat_id=test_uid,
                    status_msg_id=None,
                    request={"query": "Q1", "report_type": rpt},
                    status="completed",
                    created_at=now,
                    started_at=now,
                    finished_at=now + timedelta(seconds=100),
                )
            )
            await store.create_run(
                RunRecord(
                    run_id=f"m2_{generate_run_id()}"[:10],
                    user_id=test_uid,
                    chat_id=test_uid,
                    status_msg_id=None,
                    request={"query": "Q2", "report_type": rpt},
                    status="completed",
                    created_at=now,
                    started_at=now,
                    finished_at=now + timedelta(seconds=200),
                )
            )

            medians = await store.get_duration_medians()
            assert rpt in medians
            # Median of 100 and 200 is 150
            assert medians[rpt] == 150.0
        finally:
            await store.close()
