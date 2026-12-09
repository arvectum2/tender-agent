"""Exercise the stock CLI, backlog, supervisor and actual worker offline.
Only settings, HTTP fetch and the free-space sample are synthetic; no runner,
admission, subprocess, progress, receipt or archive-reader substitution.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery.resumable import Store, js, put
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_official_transport import URL, response
from .test_runner import gov
from .test_soap_projection import archive, xml44

SOURCE = Path(__file__).resolve().parents[2]
SCRIPT = SOURCE / "scripts/run_soap_discovery_preview.py"
HOOK = """import os
import socket
import sys

def blocked(*a, **kw):
    raise AssertionError('network forbidden in CLI regression fixture')

socket.socket.connect = blocked
socket.socket.connect_ex = blocked
socket.create_connection = blocked
socket.getaddrinfo = blocked
try:
    from pathlib import Path
    from types import SimpleNamespace
    from src.modules.tender_operator_agent_demo import settings
    from src.modules.daily_tender_run.soap_discovery import official_transport
    base = Path(__file__).parent
    root = Path(os.environ['SOAP_TEST_ROOT'])
    real_statvfs = os.statvfs
    def space(path):
        if Path(path) == root:
            return SimpleNamespace(f_bavail=40*1024*1024*1024, f_frsize=1)
        return real_statvfs(path)
    os.statvfs = space
    def record(kind):
        with (base/'calls.jsonl').open('a') as f:
            f.write(__import__('json').dumps({'kind':kind,'pid':os.getpid(),'parent':os.getppid()})+'\\n')
    def synthetic_settings():
        record('settings')
        return settings.ZakupkiSoapSettings(enabled=True,token='synthetic-only-token',disable_proxy_for_eis=True,trust_env_proxy=False)
    def synthetic_fetch(url,headers,body,cap):
        record('POST' if body is not None else 'GET')
        if body is not None:
            assert b'getDocsByOrgRegionRequest' in body
            assert os.environ['SOAP_TEST_DAY'].encode() in body
            return (base/'response.xml').read_bytes(), 'text/xml'
        assert url == 'https://int.zakupki.gov.ru/example.zip'
        b=(base/'fixture.zip').read_bytes()
        assert len(b)<=cap
        return b,'application/zip'
    settings.get_zakupki_soap_settings=synthetic_settings
    official_transport.fetch=synthetic_fetch
    from src.modules.daily_tender_run.soap_discovery import soap_listing
    import ssl
    class ListingResponse:
        status=200
        def __init__(self,p):
            self.f=p.open('rb');self.headers={'Content-Length':str(p.stat().st_size)}
        def __enter__(self):return self
        def __exit__(self,*args):self.f.close()
        def read1(self,n):
            assert 0<n<=soap_listing.CHUNK
            return self.f.read(n)
    def listing_open(req,timeout):
        assert req.get_method()=='POST' and b'getDocsByOrgRegionRequest' in req.data
        assert os.environ['SOAP_TEST_DAY'].encode() in req.data
        record('POST');return ListingResponse(base/'response.xml')
    soap_listing.create_urllib_context=lambda url:(ssl.create_default_context(),None)
    soap_listing.build_opener=lambda *a,**kw:SimpleNamespace(open=listing_open)
except BaseException:
    # Python otherwise may silently ignore a sitecustomize import error.
    os._exit(79)
"""


# Python 3.15 runs sitecustomize before Py_IsInitialized() becomes true.
# Keep network denial immediate, but defer imports of native extensions until
# the actual stock parent script or worker module begins executing.
FIXTURE_SETUP = "fixture_setup.py"
STARTUP = """import os
import socket
import sys


def blocked(*a, **kw):
    raise AssertionError('network forbidden in CLI regression fixture')


socket.socket.connect = blocked
socket.socket.connect_ex = blocked
socket.create_connection = blocked
socket.getaddrinfo = blocked


def setup_at_main(frame, event, arg):
    if event != 'call' or frame.f_code.co_name != '<module>' or frame.f_globals.get('__name__') != '__main__':
        return
    sys.setprofile(None)
    try:
        if os.path.realpath(frame.f_code.co_filename) not in EXPECTED_MAINS:
            raise AssertionError('unexpected synthetic CLI entrypoint')
        filename = os.path.join(os.path.dirname(__file__), 'fixture_setup.py')
        with open(filename, 'rb') as f:
            code = compile(f.read(), filename, 'exec')
        exec(code, {'__file__': filename, '__name__': 'soap_test_fixture'})
    except BaseException:
        os._exit(79)


try:
    sys.setprofile(setup_at_main)
except BaseException:
    os._exit(79)
"""


def write_fixture_hook(hook, source=HOOK):
    worker = SOURCE / "src/modules/daily_tender_run/soap_discovery"
    expected = tuple(
        str(path.resolve())
        for path in (SCRIPT, worker / "runner.py", worker / "queue_runner.py")
    )
    put(
        hook / "sitecustomize.py",
        STARTUP.replace("EXPECTED_MAINS", repr(expected)).encode(),
    )
    put(hook / FIXTURE_SETUP, source.encode())


@pytest.fixture
def offline_cli(tmp_path):
    base = tmp_path.resolve()
    root = base / "store-root"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    Store.create(root / "store")
    put(root / "cycle.lock", b"")
    now = datetime.now(UTC)
    day = now.date() - timedelta(days=1)
    key = SliceKey("PRIZ", "77", day)
    raw = js(
        {
            "schema": 1,
            "first_day": day.isoformat(),
            "last_day": day.isoformat(),
            "regions": ["77"],
            "document_types": [key.document_type],
        }
    )
    put(root / "plan.json", raw)
    g = base / "governor.json"
    put(g, gov(checked_at_utc=now.isoformat()))
    hook = base / "hooks"
    hook.mkdir(mode=0o700)
    write_fixture_hook(hook)
    put(hook / "response.xml", response(URL))
    put(hook / "fixture.zip", archive([("notice.xml", xml44())]))
    for name in ("home", "tmp"):
        (base / name).mkdir(mode=0o700)
    env = {
        "PATH": os.defpath,
        "HOME": str(base / "home"),
        "TMPDIR": str(base / "tmp"),
        "PYTHONPATH": os.pathsep.join((str(hook), str(SOURCE))),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "SOAP_TEST_ROOT": str(root),
        "SOAP_TEST_DAY": day.isoformat(),
    }
    expected_pin = digest(raw)

    def invoke(pin=expected_pin, collect=True):
        args = [
            sys.executable,
            "-B",
            str(SCRIPT),
            "--store-root",
            str(root),
            "--plan-sha256",
            pin,
            "--governor",
            str(g),
            "--budget",
            "1",
        ]
        if collect:
            args.append("--collect")
        p = subprocess.Popen(
            args,
            env=env,
            cwd=base,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            stdout, stderr = p.communicate(timeout=40)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise
        assert p.returncode in (0, 20), (p.returncode, stderr)
        assert not stderr
        return p.returncode, json.loads(stdout), p.pid

    def calls():
        p = hook / "calls.jsonl"
        return (
            [json.loads(line) for line in p.read_text().splitlines()]
            if p.exists()
            else []
        )

    return root, key, g, invoke, calls


def test_stock_cli_commits_and_reuses_offline(offline_cli):
    root, key, _g, invoke, calls = offline_cli
    exitcode, result, pid = invoke()
    assert exitcode == 0 and result["status"] == "OBSERVED_SLICES_VERIFIED"
    assert result["cycle"]["attempts"] == 1 and not result["current_market_complete"]
    observed = calls()
    assert [x["kind"] for x in observed] == ["settings", "POST", "GET"]
    assert len({x["pid"] for x in observed}) == 1 and all(
        x["parent"] == pid and x["pid"] != pid for x in observed
    )
    store = Store(root / "store")
    e = store.existing(key, datetime.now(UTC), timedelta(days=2))
    assert e is not None and len(e.archives) == 1
    files = lambda: {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    before = files()
    exitcode, result, _pid = invoke()
    assert exitcode == 0 and result["cycle"] is None
    assert calls() == observed and files() == before
    exitcode, result, _pid = invoke(collect=False)
    assert (
        exitcode == 0
        and result["cycle"] is None
        and files() == before
        and calls() == observed
    )


@pytest.mark.parametrize("bad", ["pin", "hold"])
def test_stock_cli_denies_before_worker(offline_cli, bad):
    root, _key, g, invoke, calls = offline_cli
    if bad == "hold":
        g.write_bytes(gov("hold", checked_at_utc=datetime.now(UTC).isoformat()))
    exitcode, result, _pid = invoke(**({"pin": "0" * 64} if bad == "pin" else {}))
    assert (
        exitcode == 20
        and result["status"] == "HOLD"
        and not result["current_market_complete"]
    )
    assert calls() == [] and not list((root / "store/cells").iterdir())
    if bad == "hold":
        assert result["cycle"]["attempts"] == 0


@pytest.mark.parametrize(
    "scenario,reason",
    [
        ("auth", "LISTING_HTTP_AUTH"),
        ("rate", "LISTING_HTTP_RATE_LIMIT"),
        ("tls", "LISTING_TLS"),
        ("timeout", "LISTING_TIMEOUT"),
        ("network", "LISTING_NETWORK"),
        ("no_data", "LISTING_NO_DATA"),
        ("provider", "LISTING_PROVIDER_ERROR"),
        ("no_archive", "LISTING_NO_ARCHIVE"),
        ("fault", "LISTING_SOAP_FAULT"),
        ("malformed", "LISTING_RESPONSE_INVALID"),
        ("unknown", "LISTING_UNCLASSIFIED"),
        ("download", "DOWNLOAD_HTTP_AUTH"),
    ],
)
def test_stock_cli_failure_reason_without_raw_diagnostics(
    offline_cli, scenario, reason
):
    root, _key, _g, invoke, calls = offline_cli
    hook = root.parent / "hooks" / FIXTURE_SETUP
    secret = "SYNTHETIC_DIAGNOSTIC_SECRET_8a70"
    source = hook.read_text()
    extra = """
    import ssl
    from urllib.error import HTTPError, URLError
    os.environ['AI_CORP_ZAKUPKI_SOAP_DIAGNOSTICS_DIR']=str(base/'forbidden-raw-diagnostics')
    original_fetch=official_transport.fetch
    scenario=SCENARIO
    marker=SECRET
    def reject(*args, **kwargs):
        if scenario in ('auth','download'):
            raise HTTPError('https://int.zakupki.gov.ru/'+marker,403,marker,{},None)
        if scenario=='rate':
            raise HTTPError('https://int.zakupki.gov.ru/'+marker,429,marker,{},None)
        if scenario=='tls':
            raise URLError(ssl.SSLError(marker))
        if scenario=='timeout':
            raise URLError(TimeoutError(marker))
        if scenario=='network':
            raise URLError(marker)
        raise RuntimeError(marker)
    official_transport.create_urllib_context=lambda url:(ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),None)
    official_transport.build_opener=lambda *a,**kw:SimpleNamespace(open=reject)
    def failure_fetch(url,headers,body,cap):
        if scenario=='download' and body is not None:
            return synthetic_fetch(url,headers,body,cap)
        if scenario in ('auth','rate','tls','timeout','network','download'):
            record('POST' if body is not None else 'GET')
            return original_fetch(url,headers,body,cap)
        if scenario=='unknown':
            record('POST')
            raise RuntimeError(marker)
        return synthetic_fetch(url,headers,body,cap)
    official_transport.fetch=failure_fetch
""".replace("SCENARIO", repr(scenario)).replace("SECRET", repr(secret))
    marker = "    official_transport.fetch=synthetic_fetch\n"
    assert source.count(marker) == 1
    hook.write_text(source.replace(marker, extra))
    response_path = root.parent / "hooks/response.xml"
    payloads = {
        "no_data": "<noData>true</noData>",
        "provider": f"<errorInfo><code>{secret}</code><message>{secret}</message></errorInfo>",
        "no_archive": f"<message>{secret}</message>",
        "fault": f"<Fault><faultstring>{secret}</faultstring></Fault>",
    }
    if scenario in payloads:
        response_path.write_text(
            "<Envelope><Body><getDocsByOrgRegionResponse>"
            + payloads[scenario]
            + "</getDocsByOrgRegionResponse></Body></Envelope>"
        )
    elif scenario == "malformed":
        response_path.write_text("<Envelope>" + secret)
    exitcode, result, pid = invoke()
    assert (
        exitcode == 20
        and result["status"] == "HOLD"
        and result["cycle"]["child_outcome"] == "CHILD_HOLD"
    )
    assert (
        result["cycle"]["child_reason"] == reason and result["cycle"]["attempts"] == 1
    )
    assert not result["current_market_complete"] and secret not in json.dumps(result)
    observed = calls()
    assert [x["kind"] for x in observed] == (
        ["settings", "POST", "GET"] if scenario == "download" else ["settings", "POST"]
    )
    assert all(x["parent"] == pid and x["pid"] != pid for x in observed)
    assert not (root.parent / "hooks/forbidden-raw-diagnostics").exists()
    cell = next((root / "store/cells").iterdir())
    assert (cell / "intent.json").is_file() and not (cell / "commit.json").exists()
    assert (cell / "listing.json").exists() == (scenario == "download")
    assert (cell / "archive-001.intent").exists() == (scenario == "download")
    files = lambda: {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    before = files()
    assert all(
        secret.encode() not in p.read_bytes() for p in root.rglob("*") if p.is_file()
    )
    exitcode, result, _pid = invoke()
    assert (
        exitcode == 20
        and result["cycle"] is None
        and not result["next"]
        and calls() == observed
        and files() == before
    )


@pytest.mark.parametrize(
    "payload",
    [b"", b"<html>SYNTHETIC_D01_SECRET</html>", b"PKbroken-SYNTHETIC_D01_SECRET"],
)
def test_invalid_archive_stock_chain(offline_cli, payload):
    root, _key, _g, invoke, calls = offline_cli
    (root.parent / "hooks/fixture.zip").write_bytes(payload)
    code, result, pid = invoke()
    assert code == 20 and result["cycle"]["child_reason"] == "ARCHIVE_INVALID"
    assert result["cycle"]["attempts"] == 1 and not result["current_market_complete"]
    observed = calls()
    assert [x["kind"] for x in observed] == ["settings", "POST", "GET"]
    assert all(x["parent"] == pid and x["pid"] != pid for x in observed)
    cell = next((root / "store/cells").iterdir())
    assert (cell / "archive-001.intent").is_file() and not (
        cell / "commit.json"
    ).exists()
    files = lambda: {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }
    before = files()
    assert "SYNTHETIC_D01_SECRET" not in json.dumps(result)
    assert all(
        b"SYNTHETIC_D01_SECRET" not in p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    )
    code, result, _pid = invoke()
    assert code == 20 and result["cycle"] is None and not result["next"]
    assert calls() == observed and files() == before


def test_fixture_setup_runs_after_interpreter_initialization(offline_cli):
    root, _key, _g, invoke, calls = offline_cli
    fixture = root.parent / "hooks" / FIXTURE_SETUP
    original = fixture.read_text()
    marker = "    from pathlib import Path\n"
    probe = """    import ctypes
    assert ctypes.pythonapi.Py_IsInitialized() == 1
    try:
        socket.getaddrinfo('synthetic.invalid', 443)
    except AssertionError:
        pass
    else:
        raise AssertionError('network guard absent')
    with open(os.path.join(os.path.dirname(__file__), 'initialized.jsonl'), 'a') as f:
        f.write(str(os.getpid()) + chr(10))
"""
    assert original.count(marker) == 1
    fixture.write_text(original.replace(marker, probe + marker))
    code, _result, parent_pid = invoke()
    assert code == 0
    observed = calls()
    worker_pid = observed[0]["pid"]
    assert worker_pid != parent_pid
    assert [
        int(x) for x in (fixture.parent / "initialized.jsonl").read_text().splitlines()
    ] == [parent_pid, worker_pid]
    assert [x["kind"] for x in observed] == ["settings", "POST", "GET"]


def test_invalid_fixture_setup_fails_closed(offline_cli):
    root, _key, _g, invoke, calls = offline_cli
    fixture = root.parent / "hooks" / FIXTURE_SETUP
    fixture.write_text("raise RuntimeError('synthetic fixture failure')\n")
    with pytest.raises(AssertionError, match="79"):
        invoke()
    assert calls() == []
    assert not list((root / "store/cells").iterdir())
