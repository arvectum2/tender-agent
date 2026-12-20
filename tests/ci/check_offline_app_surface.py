"""CI-only smoke of the image's assembled app; not imported by pytest."""

import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import sysconfig
import tempfile

PRIVATE_REFERENCE = "/api/internal/workspace/procurement-reference"
APP_ROOT = Path("/app")
VENV = Path("/opt/venv")
SAFE_ENV = {
    "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "AI_CORP_DATABASE_URL": "sqlite+pysqlite:///:memory:",
    "AI_CORP_ALLOWED_HOSTS": "ci.invalid",
    "AI_CORP_DEBUG": "false",
    "AI_CORP_PILOT_AUTH_ENABLED": "false",
    "AI_CORP_TENDER_PILOT_BASIC_AUTH_ENABLED": "false",
    "AI_CORP_SAAS_FOUNDATION_ENABLED": "false",
    "AI_CORP_SAAS_COMPANY_DISCOVERY_ENABLED": "false",
    "AI_CORP_SAAS_COMPANY_SCHEDULE_ENABLED": "false",
    "AI_CORP_RAG_ASYNC_INGEST_ENABLED": "false",
    "AI_CORP_RAG_USE_LLM": "false",
    "AI_CORP_HERMES_ENABLED": "false",
    "ARVECTUM_REDIS_ENABLED": "false",
    "ARVECTUM_ELECTRICAL_ONTOLOGY_SHADOW_ENABLED": "false",
    "ARVECTUM_ELECTRICAL_ONTOLOGY_SHADOW_KILL_SWITCH": "true",
}
AUDIT_DENY = {
    "socket.bind", "socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto", "socket.sendmsg",
    "sqlite3.connect", "sqlite3.connect/handle", "subprocess.Popen", "os.system",
    "os.exec", "os.posix_spawn", "os.fork", "os.forkpty", "pty.spawn",
}


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def require_isolated_image():
    require(
        sys.platform == "linux" and os.geteuid() == 10001 and Path(sys.prefix) == VENV
        and sys.version_info[:3] == (3, 15, 3) and sys.flags.isolated
        and sys.flags.no_site and sys.flags.dont_write_bytecode,
        "expected isolated runtime image interpreter",
    )
    require(os.statvfs("/").f_flag & os.ST_RDONLY, "CI image root is not read-only")
    netdev = Path("/proc/net/dev").read_text(encoding="ascii").splitlines()[2:]
    names = {line.split(":", 1)[0].strip() for line in netdev if ":" in line}
    require(names == {"lo"}, "expected network-none namespace")


class Guard:
    def __init__(self):
        self.attempts = []

    def reject(self, label):
        self.attempts.append(label)
        raise PermissionError("offline app surface attempted " + label)

    def audit(self, event, args):
        if event in AUDIT_DENY or (event == "socket.__new__" and args[1] != socket.AF_UNIX):
            self.reject(event)

    def denied(self, label):
        def call(*_args, **_kwargs):
            self.reject(label)
        return call


class CloseCanary:
    def __init__(self):
        self.closes = 0

    def close(self):
        self.closes += 1


def exercise_app(app, redis_client, client_factory, guard):
    """Probe precisely two GETs; prove main's real teardown with an inert local canary."""
    routes = [route for route in app.routes if getattr(route, "path", None) == PRIVATE_REFERENCE]
    require(len(routes) == 1 and routes[0].methods == {"GET"}
            and routes[0].include_in_schema is False, "private route wiring changed")
    require(redis_client._client_instance is None, "Redis already initialized in fresh CI process")
    closed = CloseCanary()
    redis_client._client_instance = closed
    try:
        with client_factory(app, base_url="http://ci.invalid", follow_redirects=False) as client:
            require(closed.closes == 0 and redis_client._client_instance is closed, "incorrect lifespan entry")
            health = client.get("/health")
            require(health.status_code == 200 and health.json() == {"status": "ok"}, "public health changed")
            schema = client.get("/openapi.json")
            require(schema.status_code == 200, "OpenAPI unavailable")
            body = schema.json()
            require(isinstance(body.get("openapi"), str) and body["openapi"].startswith("3.1.")
                    and "get" in body["paths"]["/health"] and PRIVATE_REFERENCE not in body["paths"],
                    "OpenAPI surface changed")
            require(closed.closes == 0 and redis_client._client_instance is closed, "premature teardown")
        require(closed.closes == 1 and redis_client._client_instance is None,
                "app lifespan did not close exactly the inert process-local Redis canary")
        require(not guard.attempts, "forbidden operation attempted during import or lifespan")
        return hashlib.sha256(schema.content).hexdigest()
    finally:
        if redis_client._client_instance is closed:
            redis_client._client_instance = None


def main():
    require_isolated_image()
    with tempfile.TemporaryDirectory(prefix="ta-offline-surface-", dir="/tmp") as temporary:
        root = Path(temporary)
        for part in ("work", "home", "data", "cache"):
            (root / part).mkdir(mode=0o700)
        os.chdir(root / "work")
        os.environ.clear()
        os.environ.update({
            **SAFE_ENV, "HOME": str(root / "home"), "XDG_CACHE_HOME": str(root / "cache"),
            "TMPDIR": str(root), "AI_CORP_ARVECTUM_DATA_DIR": str(root / "data"),
        })
        require(not any(Path.cwd().iterdir()), "CI working directory is not blank")

        guard = Guard()
        sys.addaudithook(guard.audit)  # Before site-local or application imports.
        paths = sysconfig.get_paths()
        for package_dir in sorted({Path(paths[key]).resolve() for key in ("purelib", "platlib")}):
            require(package_dir.is_dir() and package_dir.is_relative_to(VENV), "non-venv packages")
            sys.path.append(str(package_dir))
        sys.path.insert(0, str(APP_ROOT))

        import psycopg
        from fastapi.testclient import TestClient
        from redis import Redis
        from redis.asyncio import Redis as AsyncRedis
        from sqlalchemy.engine import Engine
        from sqlalchemy.pool import Pool

        Engine.connect = guard.denied("sqlalchemy.Engine.connect")
        Pool.connect = guard.denied("sqlalchemy.Pool.connect")
        psycopg.connect = guard.denied("psycopg.connect")
        psycopg.Connection.connect = guard.denied("psycopg.Connection.connect")
        psycopg.AsyncConnection.connect = guard.denied("psycopg.AsyncConnection.connect")
        Redis.__init__ = guard.denied("redis.Redis")
        AsyncRedis.__init__ = guard.denied("redis.asyncio.Redis")

        from src import main as application
        from src.shared.redis import client as redis_client

        require(Path(application.__file__).resolve() == APP_ROOT / "src/main.py", "wrong app source")
        require(not guard.attempts, "forbidden operation attempted during app import")
        schema_sha = exercise_app(application.app, redis_client, TestClient, guard)
        os.chdir(APP_ROOT)
    print(json.dumps({
        "status": "TA_OFFLINE_APPLICATION_SURFACE_PASS",
        "openapi_sha256": schema_sha, "redis_canary_closes": 1, "production_admission": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
