"""PostgreSQL 连接池与查询封装。

只读接入 TeslaMate 数据库。使用 psycopg2，连接在多个 HTTP 工作线程间复用。

注意：TeslaMate 的 timestamp without time zone 列存的是 UTC，psycopg 会返回
naive datetime，序列化时统一按 UTC 处理（见 src/jsonutil.py），不会出现 8 小时漂移。
"""

import queue
import threading

import psycopg2
from psycopg2.extras import RealDictCursor

from . import config

QUERY_TIMEOUT = "30s"


class ConnectionPool:
    def __init__(self, max_size: int = 6) -> None:
        self._max_size = max_size
        self._idle = queue.LifoQueue()
        self._size = 0
        self._lock = threading.Lock()
        self._closed = False

    # -- 连接管理 ---------------------------------------------------------
    def _new_connection(self):
        conn = psycopg2.connect(
            host=config.db.host,
            port=config.db.port,
            user=config.db.user,
            password=config.db.password,
            dbname=config.db.database,
            sslmode="require" if config.db.ssl else "disable",
            connect_timeout=15,
            application_name="tesla-dashboard",
            options="-c statement_timeout=30000",
            cursor_factory=RealDictCursor,
        )
        conn.autocommit = True
        return conn

    def _acquire(self):
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                break
            if not conn.closed:
                return conn
            with self._lock:
                self._size -= 1

        with self._lock:
            if self._closed:
                raise RuntimeError("连接池已关闭")
            if self._size < self._max_size:
                self._size += 1
                try:
                    return self._new_connection()
                except BaseException:
                    self._size -= 1
                    raise

        # 连接数已达上限，等待其他线程归还
        try:
            conn = self._idle.get(timeout=15)
        except queue.Empty as exc:
            raise RuntimeError("等待数据库连接超时") from exc
        if conn.closed:
            with self._lock:
                self._size -= 1
            return self._acquire()
        return conn

    def _release(self, conn) -> None:
        if self._closed or conn.closed:
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                self._size -= 1
            return
        self._idle.put(conn)

    def _discard(self, conn) -> None:
        try:
            conn.close()
        except Exception:
            pass
        with self._lock:
            self._size -= 1

    # -- 对外接口 ---------------------------------------------------------
    def query(self, sql: str, params=None):
        conn = self._acquire()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        except BaseException:
            self._discard(conn)
            raise
        self._release(conn)
        return rows

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                break
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                self._size -= 1


pool = ConnectionPool()


def query(sql: str, params=None):
    return pool.query(sql, params)


def ping():
    rows = query("select version() as version, now() as now")
    return rows[0]


def close_pool() -> None:
    pool.close()
