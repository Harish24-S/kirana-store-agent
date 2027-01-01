"""Bug f: SQLite must cope with several processes reading and writing at once."""
import sqlite3
import threading
import time

from common.db import get_conn


def test_wal_and_busy_timeout(db):
    with get_conn() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()["journal_mode"] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()["timeout"] == 5000


def test_a_second_writer_waits_and_readers_are_not_blocked(db):
    a = get_conn()
    a.execute("BEGIN IMMEDIATE")
    a.execute("UPDATE products SET stock = 99 WHERE id = 1")
    result = {}

    def second_writer():
        with get_conn() as conn:
            conn.execute("UPDATE products SET stock = stock + 1 WHERE id = 1")
        result["ok"] = True

    t = threading.Thread(target=second_writer)
    t.start()
    time.sleep(0.3)
    assert "ok" not in result  # waiting, not failed
    with get_conn() as conn:
        assert conn.execute("SELECT stock FROM products WHERE id = 1").fetchone()["stock"] == 5  # old value, no error
    a.commit()
    t.join(5)
    assert result == {"ok": True}
    with get_conn() as conn:
        assert conn.execute("SELECT stock FROM products WHERE id = 1").fetchone()["stock"] == 100


def test_many_connections_can_switch_a_new_file_to_wal_at_once(tmp_path, monkeypatch):
    """Switching to WAL ignores busy_timeout, so connections opening a non-WAL file together must not fail."""
    errors = []

    def open_it(barrier):
        try:
            barrier.wait()
            get_conn().close()
        except Exception as e:
            errors.append(repr(e))

    for n in range(30):
        path = tmp_path / f"{n}.db"
        raw = sqlite3.connect(path)
        raw.execute("CREATE TABLE t (x)")
        raw.commit()
        raw.close()
        monkeypatch.setenv("DB_PATH", str(path))
        barrier = threading.Barrier(8)
        threads = [threading.Thread(target=open_it, args=(barrier,)) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    assert errors == []
