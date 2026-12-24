"""Exercise the real HTTP encoder and decoder without connecting to any provider."""

import asyncio
import json
import socket
import ssl
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.ai import compatible
from app.ai.center import validate_candidate
from app.ai.center_ledger import Reply, RequestSpec

URL = "https://models.example.com:8443/compatible-mode/v1"
KEY = "fake-credential"
PROBE = RequestSpec("pilot/model:1", "v1", "probe", "不得发出的虚构业务资料")


def response(content="OK", usage=None):
    return json.dumps(
        {
            "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": usage if usage is not None else {"prompt_tokens": 10, "completion_tokens": 3},
        }
    ).encode()


@pytest.fixture
def wire(monkeypatch):
    """Replace only name resolution and the socket. Preserve HTTPX, SNI and TLS settings."""
    state = SimpleNamespace(
        ips=["1.1.1.1"],
        lookups=[],
        opened=[],
        tls=[],
        sent=bytearray(),
        status=200,
        payload=response(),
        headers="",
        delay=0,
    )

    def resolve(name, port, **_):
        state.lookups.append((name, port))
        return [
            (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
            for ip in state.ips
        ]

    class Stream:
        def __init__(self):
            header = (
                f"HTTP/1.1 {state.status} Response\r\n{state.headers}"
                f"Content-Length: {len(state.payload)}\r\nConnection: close\r\n\r\n"
            )
            self.buffer = header.encode() + state.payload

        async def start_tls(self, ssl_context, server_hostname, **_):
            assert ssl_context.verify_mode == ssl.CERT_REQUIRED and ssl_context.check_hostname
            state.tls.append(server_hostname)
            return self

        async def write(self, data, **_):
            assert state.tls
            state.sent.extend(data)

        async def read(self, size, **_):
            if state.delay:
                await asyncio.sleep(state.delay)
            data, self.buffer = self.buffer[:size], self.buffer[size:]
            return data

        def get_extra_info(self, name):
            return None

        async def aclose(self):
            pass

    async def connect(self, host, port, **_):
        state.opened.append((host, port))
        return Stream()

    monkeypatch.setenv("HTTPS_PROXY", "http://untrusted.example.com:8080")
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr("httpcore._backends.anyio.AnyIOBackend.connect_tcp", connect)
    return state


def test_url_and_credentials_rejected_before_dns(wire):
    assert compatible.normalize_url("https://EXAMPLE.com:443/") == "https://example.com"
    assert compatible.normalize_url(URL + "/chat/completions/") == URL
    for invalid in [
        "http://example.com",
        "https://user@models.example.com",
        "https://127.0.0.1",
        "https://[::1]",
        "https://169.254.169.254",
        "https://localhost",
        "https://101.1",
        "https://service.internal",
        "https://example.com:0",
        "https://example.com:22",
        "https://example.com:65536",
        URL + "?",
        URL + "#",
        URL + "/..",
        URL + "//",
        URL + "/%2f",
        URL + "/\\",
        URL + "/secret",
        URL + "/sk-example",
        URL + "\r\n",
        URL + "?" + KEY,
        URL + "/chat/completions/chat/completions",
    ]:
        with pytest.raises(ValueError) as err:
            compatible.prepare(invalid, KEY, PROBE)
        assert KEY not in str(err.value)
    for invalid in ("", "short", "a-secret key", "a-secret\n", "invalid-字符", "k" * 4097):
        with pytest.raises(ValueError):
            compatible.prepare(URL, invalid, PROBE)
    for spec in (
        replace(PROBE, input_limit=1),
        replace(PROBE, output_limit=1025),
        replace(PROBE, timeout_seconds=30),
        replace(PROBE, task="not-a-task"),
        replace(PROBE, task="requirements", source="租" * 3000),
    ):
        with pytest.raises(ValueError):
            compatible.prepare(URL, KEY, spec)
    assert not wire.lookups and not wire.opened


def test_private_or_mixed_answers_never_reach_network(wire):
    wire.ips = []
    with pytest.raises(ValueError):
        compatible.prepare(URL, KEY, PROBE)
    for ip in [
        "127.0.0.1",
        "10.1.2.3",
        "192.168.0.1",
        "172.16.0.1",
        "169.254.169.254",
        "100.64.1.1",
        "168.63.129.16",
        "224.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "fc00::1",
        "fe80::1",
        "64:ff9b::7f00:1",
        "ff00::1",
    ]:
        wire.ips = ["1.1.1.1", ip]
        with pytest.raises(ValueError):
            compatible.prepare(URL, KEY, PROBE)
    assert not wire.opened


def test_probe_is_single_use_and_pins_validated_ip(wire):
    dispatch = compatible.prepare(URL, KEY, PROBE)
    assert wire.lookups == [("models.example.com", 8443)]
    assert not wire.opened
    wire.ips = ["127.0.0.1"]
    assert dispatch() == Reply("OK", 10, 3)
    with pytest.raises(compatible.ProviderError):
        dispatch()
    assert len(wire.lookups) == 1
    assert wire.opened == [("1.1.1.1", 8443)]
    assert wire.tls == ["models.example.com"]
    headers, body = wire.sent.split(b"\r\n\r\n", 1)
    assert headers.startswith(b"POST /compatible-mode/v1/chat/completions HTTP/1.1")
    assert b"Host: models.example.com:8443\r\n" in headers
    assert f"Authorization: Bearer {KEY}".encode() in headers
    assert KEY.encode() not in body and PROBE.source.encode() not in body
    data = json.loads(body)
    assert data["max_tokens"] == 1024 and data["stream"] is False and data["model"] == PROBE.model


def test_flash_uses_json_only_for_business_tasks(wire):
    flash = replace(PROBE, model="deepseek-flash")
    uri = "https://api.deepseek.com"
    compatible.prepare(uri, KEY, flash)()
    payload = json.loads(wire.sent.split(b"\r\n\r\n", 1)[1])
    assert payload["thinking"] == {"type": "disabled"} and "response_format" not in payload
    wire.sent.clear()
    compatible.prepare(uri, KEY, replace(flash, task="requirements", source="仅虚构数据"))()
    body = json.loads(wire.sent.split(b"\r\n\r\n", 1)[1])
    assert body["response_format"] == {"type": "json_object"} and body["max_tokens"] == 1024
    assert body["temperature"] == 0
    assert "thinking" not in json.loads(compatible._payload("gateway.example.com", flash))


def test_flash_synthetic_dns_is_scoped_and_public_only(wire, monkeypatch):
    wire.ips = ["198.18.0.164"]
    calls = []
    answers = [{"type": 1, "data": "1.1.1.1"}]

    def get(url, **kw):
        calls.append(url)
        assert url == "https://dns.google/resolve?name=api.deepseek.com&type=A"
        assert kw["headers"] == {"Accept": "application/dns-json"}
        assert not kw["follow_redirects"] and not kw["trust_env"]
        return httpx.Response(200, json={"Status": 0, "Answer": answers}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.delenv("EP_DEEPSEEK_PUBLIC_DNS", raising=False)
    with pytest.raises(ValueError):
        compatible.prepare("https://api.deepseek.com", KEY, PROBE)
    monkeypatch.setenv("EP_DEEPSEEK_PUBLIC_DNS", "1")
    for uri in (URL, "https://api.deepseek.com:8443", "https://api.deepseek.com.example.org"):
        with pytest.raises(ValueError):
            compatible.prepare(uri, KEY, PROBE)
    assert not calls
    compatible.prepare("https://api.deepseek.com", KEY, PROBE)()
    assert len(calls) == 1 and wire.opened == [("1.1.1.1", 443)] and wire.tls == ["api.deepseek.com"]
    answers.append({"type": 1, "data": "127.0.0.1"})
    with pytest.raises(ValueError):
        compatible.prepare("https://api.deepseek.com", KEY, PROBE)
    assert len(calls) == 2
    wire.ips.append("10.0.0.1")
    with pytest.raises(ValueError):
        compatible.prepare("https://api.deepseek.com", KEY, PROBE)
    assert len(calls) == 2


def test_official_cap_and_public_ipv6(wire):
    wire.ips = ["2606:4700:4700::1111"]
    compatible.prepare("https://api.openai.com/v1/chat/completions", KEY, PROBE)()
    assert wire.opened == [("2606:4700:4700::1111", 443)]
    assert wire.tls == ["api.openai.com"]
    payload = json.loads(wire.sent.split(b"\r\n\r\n", 1)[1])
    assert "max_tokens" not in payload and payload["max_completion_tokens"] == 1024


@pytest.mark.parametrize("task", ["requirements", "advisor", "viewing", "follow_up", "handover"])
def test_task_payload_and_supported_candidate(wire, task):
    source = "预算三千左右"
    draft = (
        {"changes": {"target": 3000}, "evidence": {"target": source}, "questions": []}
        if task == "requirements"
        else {"suggestion": "确认预算上限", "evidence": [source]}
    )
    wire.payload = response("\x60\x60\x60json\n" + json.dumps(draft) + "\n\x60\x60\x60")
    reply = compatible.prepare(URL, KEY, replace(PROBE, task=task, source=source))()
    data = json.loads(wire.sent.split(b"\r\n\r\n", 1)[1])
    assert data["messages"][0]["role"] == "system"
    assert data["messages"][1] == {"role": "user", "content": source}
    assert validate_candidate(task, reply.content, source)["evidence"] == draft["evidence"]


def test_missing_usage_or_private_echo_never_returns_content(wire):
    for usage in (
        {},
        {"prompt_tokens": True, "completion_tokens": 1},
        {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 6},
    ):
        wire.payload = response(usage=usage)
        assert compatible.prepare(URL, KEY, PROBE)() == Reply("", -1, -1)
    for text in ("", KEY, json.dumps({"value": KEY}).replace("f", r"\u0066")):
        wire.payload = response(text)
        assert compatible.prepare(URL, KEY, PROBE)() == Reply("", 10, 3)


def test_no_redirect_or_billing_retry_and_errors_redacted(wire):
    wire.headers = "Location: https://other.example.com\r\n"
    wire.payload = KEY.encode()
    for status in (301, 307, 400, 401, 403, 404, 429, 500, 200):
        wire.status = status
        attempts = len(wire.opened)
        with pytest.raises(compatible.ProviderError) as err:
            compatible.prepare(URL, KEY, PROBE)()
        assert KEY not in str(err.value)
        assert len(wire.opened) == attempts + 1 and wire.opened[-1] == ("1.1.1.1", 8443)


def test_response_limit_and_total_deadline(wire):
    wire.payload = b"x" * (128 * 1024 + 1)
    with pytest.raises(compatible.ProviderError, match="响应过大"):
        compatible.prepare(URL, KEY, PROBE)()
    wire.delay = 3
    with pytest.raises(TimeoutError):
        compatible.prepare(URL, KEY, replace(PROBE, timeout_seconds=0.2))()


def _test_tls(directory, hostname):
    """A throwaway CA and server certificate for a DNS name only, never an IP."""
    now = datetime.now(UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Temporary test root")])
    builder = (
        x509.CertificateBuilder()
        .issuer_name(issuer)
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
    )
    root = (
        builder.subject_name(issuer)
        .serial_number(1)
        .public_key(ca_key.public_key())
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        builder.subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, hostname)]))
        .serial_number(2)
        .public_key(leaf_key.public_key())
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    cert_path = directory / "temporary.pem"
    cert_path.write_bytes(
        leaf_key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + leaf.public_bytes(pem)
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert_path)
    return server, ssl.create_default_context(cadata=root.public_bytes(pem).decode())


def test_real_tls_sni_host_bearer_and_chat_body(monkeypatch):
    hostname = "models.example.com"
    captured = {}

    class LocalModel(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            captured["path"] = self.path
            captured["host"] = self.headers["host"]
            captured["auth"] = self.headers["authorization"]
            captured["body"] = json.loads(self.rfile.read(int(self.headers["content-length"])))
            payload = response()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with TemporaryDirectory() as directory, HTTPServer(("127.0.0.1", 0), LocalModel) as local:
        server, trust = _test_tls(Path(directory), hostname)
        server.set_servername_callback(lambda _, name, __: captured.update(sni=name))
        local.socket = server.wrap_socket(local.socket, server_side=True)
        local.timeout = 5
        monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, verify=trust))
        monkeypatch.setattr(compatible, "_resolve", lambda *_: "127.0.0.1")
        thread = Thread(target=local.handle_request, daemon=True)
        thread.start()
        authority = f"{hostname}:{local.server_port}"
        try:
            assert compatible.prepare("https://" + authority + "/v1", KEY, PROBE)() == Reply("OK", 10, 3)
        finally:
            thread.join(timeout=6)
        assert not thread.is_alive()
    assert captured["sni"] == hostname
    assert captured["host"] == authority
    assert captured["auth"] == "Bearer " + KEY
    assert captured["path"] == "/v1/chat/completions"
    assert captured["body"]["model"] == PROBE.model
    assert captured["body"]["messages"] == [{"role": "user", "content": "这是虚构连接测试。请仅回复 OK。"}]
