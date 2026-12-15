"""配置读取。

极简 .env 解析（不引入额外依赖）。已存在的环境变量优先级更高，
方便用系统环境变量临时覆盖。
"""

import os
import re
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

_ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    for line in text.splitlines():
        match = _ENV_LINE.match(line)
        if not match:
            continue
        value = match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if os.environ.get(match.group(1)) is None:
            os.environ[match.group(1)] = value


def _int(value, fallback: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def _bool(value) -> bool:
    return str(value or "").strip().lower() in ("true", "1")


DbConfig = namedtuple("DbConfig", "host port user password database ssl label")
AppConfig = namedtuple("AppConfig", "port host tz cache_ttl")


def _build():
    _load_env(ENV_FILE)

    env = os.environ
    host = env.get("PG_HOST") or "127.0.0.1"
    port = _int(env.get("PG_PORT"), 5432)
    database = env.get("PG_DB") or "teslamate"
    db = DbConfig(
        host=host,
        port=port,
        user=env.get("PG_USER") or "teslamate",
        password=env.get("PG_PASSWORD") or "",
        database=database,
        ssl=_bool(env.get("PG_SSL")),
        label="{}:{}/{}".format(host, port, database),
    )
    app = AppConfig(
        port=_int(env.get("APP_PORT"), 3000),
        host=env.get("APP_HOST") or "0.0.0.0",
        tz=env.get("APP_TZ") or "Asia/Shanghai",
        cache_ttl=_int(env.get("CACHE_TTL"), 20),
    )
    return db, app


db, app = _build()
