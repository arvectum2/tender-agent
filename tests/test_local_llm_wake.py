import errno
import io
import json
from email.message import Message
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from src.modules.daily_tender_run import manager_synthesis
from src.shared.llm import local_wake as w
from src.tender_research.rag.llm import LocalChatLlmClient
from src.tender_research.rag.search_types import RagSearchHit


class Response:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        if self.error:
            raise self.error
        return json.dumps(self.payload).encode()


@pytest.fixture
def clock(monkeypatch):
    times = [0]
    delays = []
    monkeypatch.setattr(w.time, "monotonic", lambda: times[0])

    def sleep(n):
        delays.append(n)
        times[0] += n

    monkeypatch.setattr(w.time, "sleep", sleep)
    return times, delays


def request(url=w.ENDPOINT):
    return Request(url, data=b"{}", method="POST")


def fake_open(monkeypatch, outcomes):
    calls = []
    iterator = iter(outcomes)

    def op(req, timeout):
        calls.append((req.full_url, req.data, timeout))
        result = next(iterator)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(w, "_direct_open", op)
    return calls


def test_wake_reconnect_after_direct_and_wrapped_refusal(monkeypatch, clock):
    response = Response({})
    calls = fake_open(
        monkeypatch,
        [
            ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
            URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused")),
            response,
        ],
    )
    assert w.open_completion(request(), model=w.MODEL, timeout=180) is response
    assert clock[1] == [10, 20]
    assert len(calls) == 3 and len({(u, b) for u, b, _ in calls}) == 1
    assert all(t == 180 for _, _, t in calls)


def test_persistent_failure_stops_after_four_attempts(monkeypatch, clock):
    calls = fake_open(
        monkeypatch,
        [ConnectionRefusedError(errno.ECONNREFUSED, "refused") for _ in range(4)],
    )
    with pytest.raises(w.LocalWakeRecoveryExhausted):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert len(calls) == 4 and clock[1] == [10, 20, 40]


def test_elapsed_budget_caps_reconnect(monkeypatch, clock):
    calls = []

    def slow(req, timeout):
        calls.append(timeout)
        clock[0][0] += min(175, timeout)
        raise ConnectionRefusedError(errno.ECONNREFUSED, "refused")

    monkeypatch.setattr(w, "_direct_open", slow)
    with pytest.raises(w.LocalWakeRecoveryExhausted):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert calls == [180, 85]
    assert clock[1] == [10]


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timeout"),
        ConnectionResetError(errno.ECONNRESET, "reset"),
        HTTPError(w.ENDPOINT, 503, "busy", {}, None),
        URLError("unknown"),
    ],
)
def test_no_retry_for_other_errors(monkeypatch, clock, error):
    calls = fake_open(monkeypatch, [error])
    with pytest.raises(type(error)):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert len(calls) == 1 and not clock[1]


@pytest.mark.parametrize(
    "url,model",
    [
        ("https://example.invalid/v1/chat/completions", w.MODEL),
        ("http://127.0.0.1:8088/v1/chat/completions", w.MODEL),
        (w.ENDPOINT, "other-model"),
    ],
)
def test_no_retry_for_other_origins_or_models(monkeypatch, clock, url, model):
    calls = []

    def original(req, timeout):
        calls.append(req.full_url)
        raise RemoteDisconnected()

    monkeypatch.setattr(w.urllib.request, "urlopen", original)
    with pytest.raises(RemoteDisconnected):
        w.open_completion(request(url), model=model, timeout=180)
    assert calls == [url] and not clock[1]


def test_response_body_failure_not_replayed(monkeypatch, clock):
    calls = fake_open(monkeypatch, [Response(error=RemoteDisconnected())])
    with (
        pytest.raises(RemoteDisconnected),
        w.open_completion(request(), model=w.MODEL, timeout=180) as r,
    ):
        r.read()
    assert len(calls) == 1 and not clock[1]


def test_direct_opener_disables_proxy_and_redirect(monkeypatch):
    seen = []

    class Opener:
        def open(self, req, timeout):
            return req

    def build(*handlers):
        seen.extend(handlers)
        return Opener()

    monkeypatch.setattr(w.urllib.request, "build_opener", build)
    req = request()
    assert w._direct_open(req, 10) is req
    assert seen[0].proxies == {}
    assert (
        seen[1].redirect_request(None, None, 302, "", {}, "https://example.invalid")
        is None
    )


def test_rag_recovers_single_inference(monkeypatch, clock):
    calls = fake_open(
        monkeypatch,
        [
            ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
            Response(
                {
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": "Test chunk_id=chunk-1"},
                        }
                    ]
                }
            ),
        ],
    )
    hit = RagSearchHit(
        chunk_id="chunk-1",
        score=1,
        registry_number="123",
        tender_id="t",
        tender_title="Synthetic",
        customer_name=None,
        document_id="d",
        file_name="synthetic.txt",
        chunk_index=0,
        preview="Test",
        text="Test",
    )
    result = LocalChatLlmClient(
        base_url=w.ENDPOINT.rsplit("/", 2)[0], model_name=w.MODEL
    ).generate_answer("Test?", [hit], registry_number="123")
    assert result.error is None and len(calls) == 2 and clock[1] == [10]


def test_manager_reconnect_and_exhaustion_not_schema_fallback(monkeypatch, clock):
    value = {"recommendation": "NEEDS_REVIEW", "rationale": "Synthetic"}
    calls = fake_open(
        monkeypatch,
        [
            ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
            Response({"choices": [{"message": {"content": json.dumps(value)}}]}),
        ],
    )
    kwargs = {
        "base_url": w.ENDPOINT.rsplit("/", 2)[0],
        "model": w.MODEL,
        "timeout_seconds": 180,
        "prompt": {"messages": []},
    }
    assert manager_synthesis._request_json(**kwargs) == value
    assert len(calls) == 2 and clock[1] == [10]
    calls = fake_open(
        monkeypatch,
        [ConnectionRefusedError(errno.ECONNREFUSED, "refused") for _ in range(4)],
    )
    with pytest.raises(w.LocalWakeRecoveryExhausted):
        manager_synthesis._request_json(**kwargs)
    assert len(calls) == 4


def loading_error(payload=None):
    headers = Message()
    headers["Content-Type"] = "application/json; charset=utf-8"
    if payload is None:
        payload = {
            "error": {
                "message": "Loading model",
                "type": "unavailable_error",
                "code": 503,
            }
        }
    return HTTPError(
        w.ENDPOINT,
        503,
        "Service unavailable",
        headers,
        io.BytesIO(json.dumps(payload).encode()),
    )


def test_loading_model_is_retried_during_launchd_recovery(monkeypatch, clock):
    response = Response({})
    calls = fake_open(
        monkeypatch,
        [
            ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
            loading_error(),
            loading_error(),
            response,
        ],
    )
    assert w.open_completion(request(), model=w.MODEL, timeout=180) is response
    assert clock[1] == [10, 20, 40] and len(calls) == 4


def test_other_json_503_not_retried(monkeypatch, clock):
    error = loading_error(
        {"error": {"message": "Busy", "type": "unavailable_error", "code": 503}}
    )
    calls = fake_open(monkeypatch, [error])
    with pytest.raises(HTTPError) as e:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert json.loads(e.value.read())["error"]["message"] == "Busy"
    assert len(calls) == 1 and not clock[1]


def test_loading_response_exhaustion_is_not_success(monkeypatch, clock):
    calls = fake_open(monkeypatch, [loading_error() for _ in range(4)])
    with pytest.raises(w.LocalWakeRecoveryExhausted):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert len(calls) == 4 and clock[1] == [10, 20, 40]


def test_oversleep_never_starts_request_outside_reconnect_window(monkeypatch, clock):
    calls = fake_open(
        monkeypatch,
        [ConnectionRefusedError(errno.ECONNREFUSED, "refused"), Response({})],
    )

    def oversleep(delay):
        clock[1].append(delay)
        clock[0][0] += 91

    monkeypatch.setattr(w.time, "sleep", oversleep)
    with pytest.raises(w.LocalWakeRecoveryExhausted):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert len(calls) == 1 and clock[1] == [10]


@pytest.mark.parametrize(
    "failure", [TimeoutError("read timeout"), RemoteDisconnected()]
)
def test_error_body_read_failure_preserves_http_status(monkeypatch, clock, failure):
    error = loading_error()
    body = error.fp

    def fail(*args):
        raise failure

    monkeypatch.setattr(error, "read", fail)
    calls = fake_open(monkeypatch, [error])
    with pytest.raises(HTTPError) as caught:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert caught.value.code == 503 and caught.value.url == w.ENDPOINT
    assert body.closed and len(calls) == 1 and not clock[1]


@pytest.mark.parametrize("variant", ["short", "duplicate", "oversize"])
def test_ambiguous_loading_body_never_retries(monkeypatch, clock, variant):
    error = loading_error()
    raw = error.read()
    error.close()
    headers = Message()
    headers["Content-Type"] = "application/json"
    if variant == "short":
        headers["Content-Length"] = str(len(raw) + 3)
    elif variant == "duplicate":
        raw = b'{"error":{"message":"Busy","message":"Loading model","type":"unavailable_error","code":503}}'
    else:
        raw += b" " * 4097
    body = io.BytesIO(raw)
    error = HTTPError(w.ENDPOINT, 503, "busy", headers, body)
    calls = fake_open(monkeypatch, [error])
    with pytest.raises(HTTPError) as caught:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert caught.value.code == 503
    assert caught.value.read() == raw[:4097]
    assert body.closed and len(calls) == 1 and not clock[1]
    if variant != "duplicate":
        assert caught.value.__notes__


def test_partial_body_diagnostic_retained(monkeypatch, clock):
    from http.client import IncompleteRead

    error = loading_error()
    body = error.fp

    def fail(*args):
        raise IncompleteRead(b"partial", 50)

    monkeypatch.setattr(error, "read", fail)
    calls = fake_open(monkeypatch, [error])
    with pytest.raises(HTTPError) as caught:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert caught.value.read() == b"partial"
    assert caught.value.code == 503 and caught.value.__notes__
    assert body.closed and len(calls) == 1


@pytest.mark.parametrize(
    "variant", ["overlong", "non_ascii_equal", "zero_padded_equal"]
)
def test_malformed_or_unbounded_content_length_preserves_http_error(
    monkeypatch, clock, variant
):
    error = loading_error()
    raw = error.read()
    error.close()
    headers = Message()
    headers["Content-Type"] = "application/json"
    length = str(len(raw))
    headers["Content-Length"] = {
        "overlong": "9" * 5000,
        "non_ascii_equal": length.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")),
        "zero_padded_equal": "0" * 64 + length,
    }[variant]
    body = io.BytesIO(raw)
    calls = fake_open(monkeypatch, [HTTPError(w.ENDPOINT, 503, "busy", headers, body)])
    with pytest.raises(HTTPError) as caught:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert caught.value.code == 503
    assert caught.value.read() == raw
    assert len(calls) == 1 and body.closed and not clock[1]


def test_deep_json_preserves_http_error_without_reconnect(monkeypatch, clock):
    import sys

    raw = b"[" * 1500 + b"0" + b"]" * 1500
    assert len(raw) < 4096
    headers = Message()
    headers["Content-Type"] = "application/json"
    headers["Content-Length"] = str(len(raw))
    body = io.BytesIO(raw)
    calls = fake_open(monkeypatch, [HTTPError(w.ENDPOINT, 503, "busy", headers, body)])
    previous_limit = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(1000)
        with pytest.raises(HTTPError) as caught:
            w.open_completion(request(), model=w.MODEL, timeout=180)
    finally:
        sys.setrecursionlimit(previous_limit)
    assert caught.value.code == 503
    assert caught.value.read() == raw
    assert len(calls) == 1 and body.closed and not clock[1]


def test_json_decoder_recursion_error_retains_original_status(monkeypatch, clock):
    raw = b"[" * 1500 + b"0" + b"]" * 1500
    headers = Message()
    headers["Content-Type"] = "application/json"
    headers["Content-Length"] = str(len(raw))
    body = io.BytesIO(raw)
    calls = fake_open(monkeypatch, [HTTPError(w.ENDPOINT, 503, "busy", headers, body)])

    def decoder_failure(*args, **kwargs):
        raise RecursionError("synthetic decoder nesting limit")

    monkeypatch.setattr(w.json, "loads", decoder_failure)
    with pytest.raises(HTTPError) as caught:
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert caught.value.code == 503
    assert caught.value.read() == raw
    assert len(calls) == 1 and body.closed and not clock[1]


@pytest.mark.parametrize("wrapped", [False, True])
def test_accepted_post_disconnect_is_never_replayed(monkeypatch, clock, wrapped):
    accepted = []
    error = RemoteDisconnected("response lost after request accepted")

    def transport(req, timeout):
        accepted.append(req.data)
        if len(accepted) == 1:
            raise URLError(error) if wrapped else error
        return Response({})

    monkeypatch.setattr(w, "_direct_open", transport)
    with pytest.raises(URLError if wrapped else RemoteDisconnected):
        w.open_completion(request(), model=w.MODEL, timeout=180)
    assert accepted == [b"{}"]
    assert not clock[1]


@pytest.mark.parametrize(
    "failure", ["wrapped_disconnect", "timeout", "body_timeout", "bad_json", "http_500"]
)
def test_manager_never_replays_ambiguous_inference(monkeypatch, clock, failure):
    value = {"recommendation": "NEEDS_REVIEW", "rationale": "fixture"}
    errors = {
        "wrapped_disconnect": URLError(RemoteDisconnected("accepted")),
        "timeout": TimeoutError("accepted"),
        "body_timeout": Response(error=TimeoutError("accepted")),
        "bad_json": Response({"choices": [{"message": {"content": "not JSON"}}]}),
        "http_500": HTTPError(w.ENDPOINT, 500, "unknown outcome", {}, io.BytesIO(b"")),
    }
    calls = fake_open(
        monkeypatch,
        [
            errors[failure],
            Response({"choices": [{"message": {"content": json.dumps(value)}}]}),
        ],
    )
    with pytest.raises((RuntimeError, OSError)):
        manager_synthesis._request_json(
            base_url=w.ENDPOINT.rsplit("/", 2)[0],
            model=w.MODEL,
            timeout_seconds=180,
            prompt={"messages": []},
        )
    assert len(calls) == 1 and not clock[1]
