"""`_run_async` tidak boleh meninggalkan koneksi Postgres.

Insiden prod 2026-12-29: `worker` memegang 68 dari 100 koneksi, semuanya idle, sampai Postgres
menolak semua klien (`too many clients already`). Penyebabnya `reset_engines()` sesudah tiap task:
cache dibuang tanpa `dispose()`, jadi koneksi baru lepas kalau garbage collector kebetulan jalan."""

from __future__ import annotations

import asyncio
import gc
from collections.abc import Coroutine, Iterator
from typing import Any

import pytest
from cti_core.config import get_settings
from cti_core.db.engine import async_session, get_sync_engine, reset_engines, sync_session
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool

_COUNT = text(
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE backend_type = 'client backend' AND datname = current_database()"
)


@pytest.fixture
def monitor(_migrated_schema: None) -> Iterator[Connection]:
    # Di sini, bukan di atas file: `celery_app` membaca Settings saat di-import. Sebelum hitungan
    # awal, karena import pertamanya membuka satu koneksi sync (`build_beat_schedule`).
    import cti_worker.celery_app  # noqa: F401

    # Engine sisa test lain terikat ke loop pytest; `_run_async` memakai loop baru.
    reset_engines()
    engine = create_engine(
        get_settings().database.sync_url, poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    # Tanpa GC, koneksi yang cuma "dilupakan" tetap terbuka, jadi hasilnya deterministik.
    gc.collect()
    gc.disable()
    try:
        with engine.connect() as conn:
            yield conn
    finally:
        gc.enable()
        reset_engines()
        gc.collect()


def _run_async(coro: Coroutine[Any, Any, None]) -> None:
    from cti_worker.tasks import periodic

    periodic._run_async(coro)


async def _query() -> None:
    async with async_session() as session:
        await session.execute(text("SELECT 1"))


async def _query_then_fail() -> None:
    await _query()
    raise ValueError("task gagal")


def _sync_query() -> None:
    with sync_session() as session:
        session.execute(text("SELECT 1"))


def _wait_count(conn: Connection, at_most: int) -> int:
    """Backend Postgres butuh sesaat untuk keluar sesudah klien menutup socket."""
    for _ in range(20):
        n = int(conn.execute(_COUNT).scalar_one())
        if n <= at_most:
            break
        asyncio.run(asyncio.sleep(0.1))
    return n


def test_run_async_closes_its_connections(monitor: Connection) -> None:
    before = int(monitor.execute(_COUNT).scalar_one())
    for _ in range(8):
        _run_async(_query())
    assert _wait_count(monitor, before) <= before


def test_run_async_closes_its_connections_when_the_task_fails(monitor: Connection) -> None:
    before = int(monitor.execute(_COUNT).scalar_one())
    for _ in range(8):
        with pytest.raises(ValueError, match="task gagal"):
            _run_async(_query_then_fail())
    assert _wait_count(monitor, before) <= before


def test_run_async_keeps_the_sync_pool(monitor: Connection) -> None:
    """Pool sync tidak terikat event loop: satu koneksi dipakai ulang, bukan dibuang tiap task."""
    before = int(monitor.execute(_COUNT).scalar_one())
    _sync_query()
    engine = get_sync_engine()
    for _ in range(8):
        _run_async(_query())
        _sync_query()
    assert get_sync_engine() is engine
    assert _wait_count(monitor, before + 1) <= before + 1
