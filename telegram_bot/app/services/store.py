import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    desc,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ..domain.models import RunRecord, UserPrefs

logger = logging.getLogger("researchlab-store")


def normalize_db_url(url: str) -> str:
    """Ensure PostgreSQL URL uses the asyncpg driver."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    return url


class Base(DeclarativeBase):
    pass


class UserPrefsORM(Base):
    __tablename__ = "user_prefs"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    profile: Mapped[str] = mapped_column(Text, nullable=False)
    tone: Mapped[str] = mapped_column(Text, nullable=False)
    report_type: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )

    def to_domain(self) -> UserPrefs:
        return UserPrefs(
            user_id=self.user_id,
            profile=self.profile,
            tone=self.tone,
            report_type=self.report_type,
            source=self.source,
            updated_at=self.updated_at,
        )


class RunORM(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status_msg_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    request: Mapped[Dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stage: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sources: Mapped[Optional[List[str]]] = mapped_column(JSONB, nullable=True)
    report_chars: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    artifacts: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    quality: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("runs_user_created", "user_id", desc("created_at")),
        Index(
            "runs_status",
            "status",
            postgresql_where=Column("status").in_(["queued", "running"]),
        ),
    )

    def to_domain(self) -> RunRecord:
        return RunRecord(
            run_id=self.run_id,
            user_id=self.user_id,
            chat_id=self.chat_id,
            status_msg_id=self.status_msg_id,
            request=self.request,
            status=self.status,
            stage=self.stage,
            created_at=self.created_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            sources=self.sources,
            report_chars=self.report_chars,
            artifacts=self.artifacts,
            quality=self.quality,
            error=self.error,
        )


def normalize_artifact_path(path: str) -> str:
    """Normalize artifact path to be strictly relative to outputs/."""
    if not path:
        return path
    p_str = str(path).replace("\\", "/")
    if "/outputs/" in p_str:
        return p_str.split("/outputs/", 1)[1].lstrip("/")
    if p_str.startswith("outputs/"):
        return p_str[len("outputs/"):].lstrip("/")
    m = re.search(r"(\d{4}-\d{2}-\d{2}/.+)$", p_str)
    if m:
        return m.group(1).lstrip("/")
    return p_str.lstrip("/")


def normalize_artifacts(artifacts: Optional[Dict[str, str]]) -> Optional[Dict[str, str]]:
    if not artifacts:
        return artifacts
    return {ext: normalize_artifact_path(p) for ext, p in artifacts.items()}


class StoreService:
    def __init__(self, database_url: str) -> None:
        self.raw_url = database_url
        self.url = normalize_db_url(database_url)
        self.engine: AsyncEngine = create_async_engine(
            self.url,
            pool_size=5,
            max_overflow=5,
            pool_pre_ping=True,
            pool_recycle=3600,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )

    async def get_user_prefs(self, user_id: int) -> Optional[UserPrefs]:
        async with self.session_factory() as session:
            stmt = select(UserPrefsORM).where(UserPrefsORM.user_id == user_id)
            res = await session.execute(stmt)
            obj = res.scalar_one_or_none()
            return obj.to_domain() if obj else None

    async def save_user_prefs(
        self,
        user_id: int,
        profile: str,
        tone: str,
        report_type: str,
        source: str,
    ) -> UserPrefs:
        now = datetime.now(timezone.utc)
        async with self.session_factory() as session:
            stmt = (
                pg_insert(UserPrefsORM)
                .values(
                    user_id=user_id,
                    profile=profile,
                    tone=tone,
                    report_type=report_type,
                    source=source,
                    updated_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[UserPrefsORM.user_id],
                    set_={
                        "profile": profile,
                        "tone": tone,
                        "report_type": report_type,
                        "source": source,
                        "updated_at": now,
                    },
                )
                .returning(UserPrefsORM)
            )
            res = await session.execute(stmt)
            obj = res.scalar_one()
            await session.commit()
            return obj.to_domain()

    async def create_run(self, run: RunRecord) -> RunRecord:
        now = datetime.now(timezone.utc)
        created_at = run.created_at or now
        norm_artifacts = normalize_artifacts(run.artifacts)
        async with self.session_factory() as session:
            obj = RunORM(
                run_id=run.run_id,
                user_id=run.user_id,
                chat_id=run.chat_id,
                status_msg_id=run.status_msg_id,
                request=run.request,
                status=run.status,
                stage=run.stage,
                created_at=created_at,
                started_at=run.started_at,
                finished_at=run.finished_at,
                sources=run.sources,
                report_chars=run.report_chars,
                artifacts=norm_artifacts,
                quality=run.quality,
                error=run.error,
            )
            session.add(obj)
            await session.commit()
            await session.refresh(obj)
            return obj.to_domain()

    async def update_run(self, run_id: str, **fields: Any) -> Optional[RunRecord]:
        if "artifacts" in fields and fields["artifacts"]:
            fields["artifacts"] = normalize_artifacts(fields["artifacts"])
        async with self.session_factory() as session:
            stmt = (
                update(RunORM)
                .where(RunORM.run_id == run_id)
                .values(**fields)
                .returning(RunORM)
            )
            res = await session.execute(stmt)
            obj = res.scalar_one_or_none()
            await session.commit()
            return obj.to_domain() if obj else None

    async def get_run(self, run_id: str) -> Optional[RunRecord]:
        async with self.session_factory() as session:
            stmt = select(RunORM).where(RunORM.run_id == run_id)
            res = await session.execute(stmt)
            obj = res.scalar_one_or_none()
            return obj.to_domain() if obj else None

    async def list_runs(
        self,
        user_id: Optional[int] = None,
        limit: int = 20,
    ) -> List[RunRecord]:
        async with self.session_factory() as session:
            stmt = select(RunORM)
            if user_id is not None:
                stmt = stmt.where(RunORM.user_id == user_id)
            stmt = stmt.order_by(desc(RunORM.created_at)).limit(limit)
            res = await session.execute(stmt)
            return [obj.to_domain() for obj in res.scalars().all()]

    async def mark_interrupted(self, user_id: Optional[int] = None) -> List[RunRecord]:
        now = datetime.now(timezone.utc)
        async with self.session_factory() as session:
            # First find which ones are queued or running
            stmt_find = select(RunORM).where(RunORM.status.in_(["queued", "running"]))
            if user_id is not None:
                stmt_find = stmt_find.where(RunORM.user_id == user_id)
            res = await session.execute(stmt_find)
            runs_to_interrupt = res.scalars().all()
            if not runs_to_interrupt:
                return []

            run_ids = [r.run_id for r in runs_to_interrupt]
            stmt_update = (
                update(RunORM)
                .where(RunORM.run_id.in_(run_ids))
                .values(
                    status="interrupted",
                    error="⚠️ Бот перезапускался, прогон прерван",
                    finished_at=now,
                )
                .returning(RunORM)
            )
            res_upd = await session.execute(stmt_update)
            updated_runs = res_upd.scalars().all()
            await session.commit()
            return [r.to_domain() for r in updated_runs]

    async def get_duration_medians(self) -> Dict[str, float]:
        async with self.session_factory() as session:
            # Group by request->>'report_type'
            report_type_expr = func.jsonb_extract_path_text(RunORM.request, "report_type")
            duration_expr = func.extract("epoch", RunORM.finished_at - RunORM.started_at)

            stmt = (
                select(
                    report_type_expr.label("report_type"),
                    func.percentile_cont(0.5).within_group(duration_expr).label("median_duration"),
                )
                .where(
                    RunORM.status.in_(["ok", "completed"]),
                    RunORM.started_at.is_not(None),
                    RunORM.finished_at.is_not(None),
                    RunORM.finished_at > RunORM.started_at,
                )
                .group_by(report_type_expr)
            )
            res = await session.execute(stmt)
            rows = res.all()
            return {
                row.report_type: float(row.median_duration)
                for row in rows
                if row.report_type and row.median_duration is not None
            }

    async def close(self) -> None:
        await self.engine.dispose()
