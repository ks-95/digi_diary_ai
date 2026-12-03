from contextlib import asynccontextmanager
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from utils.settings import settings


class Base(DeclarativeBase):
    pass


if settings.DB_CONNECTION.startswith("sqlite"):
    _sync_url = settings.DB_CONNECTION.replace("sqlite+aiosqlite://", "sqlite://")
    _sync_engine = create_engine(
        _sync_url,
        echo=False,
        connect_args={"check_same_thread": False},
    )
    _SyncSessionLocal = sessionmaker(
        bind=_sync_engine,
        class_=Session,
        expire_on_commit=False,
    )

    class _SyncConnShim:
        def __init__(self, conn):
            self._conn = conn

        async def run_sync(self, fn, *args, **kwargs):
            return fn(self._conn, *args, **kwargs)

        async def execute(self, *args, **kwargs):
            return self._conn.execute(*args, **kwargs)

    class _AsyncEngineShim:
        def __init__(self, sync_eng):
            self._sync_eng = sync_eng

        @asynccontextmanager
        async def begin(self):
            with self._sync_eng.begin() as conn:
                yield _SyncConnShim(conn)

        @asynccontextmanager
        async def connect(self):
            with self._sync_eng.connect() as conn:
                yield _SyncConnShim(conn)

        async def dispose(self):
            self._sync_eng.dispose()

    class SyncAsyncSessionAdapter:
        """Async-compatible adapter over SQLAlchemy sync Session for local SQLite."""

        def __init__(self, session: Session):
            self._session = session

        def add(self, instance):
            self._session.add(instance)

        def add_all(self, instances):
            self._session.add_all(instances)

        async def execute(self, *args, **kwargs):
            return self._session.execute(*args, **kwargs)

        async def scalar(self, *args, **kwargs):
            return self._session.scalar(*args, **kwargs)

        async def get(self, *args, **kwargs):
            return self._session.get(*args, **kwargs)

        async def commit(self):
            self._session.commit()

        async def rollback(self):
            self._session.rollback()

        async def flush(self):
            self._session.flush()

        async def refresh(self, instance):
            self._session.refresh(instance)

        async def delete(self, instance):
            self._session.delete(instance)

        async def close(self):
            self._session.close()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            if exc_type is not None:
                self._session.rollback()
            self._session.close()

    engine = _AsyncEngineShim(_sync_engine)

    def AsyncSessionLocal():
        return SyncAsyncSessionAdapter(_SyncSessionLocal())

    async def get_db():
        db = AsyncSessionLocal()
        try:
            yield db
        finally:
            await db.close()

else:
    connect_args = {"timeout": 10.0, "command_timeout": 60.0}
    if settings.DB_SSL:
        connect_args["ssl"] = "require"

    engine = create_async_engine(
        settings.DB_CONNECTION,
        echo=False,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_recycle=1800,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def get_db():
        async with AsyncSessionLocal() as session:
            try:
                yield session
            finally:
                await session.close()
