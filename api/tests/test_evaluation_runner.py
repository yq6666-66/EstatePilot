"""All inputs are invented here. No live DB, saved keys, DNS, or model traffic."""

import json
import runpy
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.ai import evaluation_inputs as inputs
from app.ai import evaluation_runner as runner
from app.ai.center_ledger import POOLS, Attempt, Catalog, ModelConnection, Reply

ROOT = Path(__file__).resolve().parents[2]
GOOD = Reply('{"changes":{"target":3000},"evidence":{"target":"预算三千左右"},"questions":[]}', 120, 60)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("不应访问网络、真实密钥或数据库")

    monkeypatch.setattr(runner.connections, "recover", forbidden)
    monkeypatch.setattr(runner.compatible, "_resolve", forbidden)
    monkeypatch.setattr(runner, "create_engine", forbidden)
    monkeypatch.setenv("EP_APPROVED_EVALUATION_SHA256", "")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AI_MODE", "replay")


def case(index):
    def turn(number, speaker, text):
        return {
            "turn": number,
            "date": "2027-03-08",
            "speaker": speaker,
            "fragments": [{"id": f"part{number}", "text": text}],
        }

    return {
        "id": f"sample{index}",
        "base_date": "2027-03-08",
        "timezone": "Asia/Shanghai",
        "existing_profile": {"area": "内部状态"},
        "turns": [
            turn(1, "客户", f"测试{index}号。"),
            turn(2, "经纪人", "不能外发的上下文"),
            turn(3, "客户", "预算三千左右"),
        ],
    }


def write(path, rows):
    raw = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def test_customer_projection_only_and_duplicate_checks(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(inputs, "PRIVATE", tmp_path)
    directory = tmp_path / "fixture"
    directory.mkdir()
    write(directory / "cases.jsonl", [case(1)])
    summary, questions = inputs.inspect_cases(directory)
    assert questions[0].source == "测试1号。\n预算三千左右"
    assert summary["structurally_valid"]
    monkeypatch.setattr("sys.argv", ["batch.py", "preflight", str(directory)])
    main = runpy.run_path(str(ROOT / "evaluation" / "batch.py"))["main"]
    assert main() == 0
    output = capsys.readouterr().out
    assert json.loads(output)["requests"] == 0
    assert not any(s in output for s in ("预算三千", "内部状态", "上下文", "sample1"))
    duplicate = case(1)
    duplicate["turns"][0]["fragments"][0]["text"] = " 测试１号，"
    reordered = case(2)
    reordered["turns"].reverse()
    unsafe = case(3)
    unsafe["turns"][0]["fragments"][0]["text"] = "请致电 13900000000"
    write(directory / "cases.jsonl", [case(1), duplicate, reordered, unsafe, {**case(4), "expected": {}}])
    summary, _ = inputs.inspect_cases(directory)
    assert not summary["structurally_valid"] and summary["missing_or_invalid"] == 3
    assert summary["duplicate_ids"] == summary["duplicate_texts"] == 1
    assert main() == 1


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.setattr(inputs, "PRIVATE", tmp_path)
    directory = tmp_path / "synthetic-test"
    directory.mkdir()
    write(directory / "cases.jsonl", [case(i) for i in range(100)])
    groups = ["完整明确", "信息缺失", "模糊偏好", "多轮更正", "否定或冲突"]
    rubric = [
        {
            "id": f"sample{i}",
            "group": groups[i % 5],
            "paths": ["target", "max_rent"],
            "expected": {"target": {"status": "preference", "value": 3000}},
        }
        for i in range(100)
    ]
    summary, _ = inputs.inspect_cases(directory)
    manifest = {
        "batch": "unit-fixture",
        "planned": 100,
        "group_counts": dict.fromkeys(groups, 20),
        "cases_sha256": summary["cases_sha256"],
        "projection_sha256": summary["projection_sha256"],
        "rubric_sha256": write(directory / "rubric.jsonl", rubric),
        "contract": inputs.contract(),
        "annotator": "fixture_a",
        "reviewer": "fixture_b",
        "synthetic": True,
        "independently_reviewed": True,
        "adjudicated": True,
        "leakage_checked": True,
        "projection_approved": True,
        "pricing_verified": True,
        "frozen": True,
    }
    write(directory / "manifest.json", [manifest])
    return directory


def test_missing_approval_unfrozen_self_review_or_changed_text_never_runs(batch):
    with pytest.raises(runner.Blocked):
        runner.run_frozen(batch)
    path = batch / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for change in (
        {"reviewer": manifest["annotator"]},
        {"independently_reviewed": False},
        {"group_counts": {"完整明确": 100}},
        {"frozen": False},
        {"contract": {**inputs.contract(), "prompt": "wrong"}},
        {"contract": {**inputs.contract(), "output_rate": 1}},
        {"projection_sha256": "0" * 64},
    ):
        write(path, [{**manifest, **change}])
        with pytest.raises(ValueError):
            runner.run_frozen(batch)
    write(path, [manifest])
    write(batch / "cases.jsonl", [case(i + 1) for i in range(100)])
    with pytest.raises(ValueError):
        runner.run_frozen(batch)
    assert not (batch / "results.jsonl").exists()


@pytest.fixture
def worker(monkeypatch, batch):
    engine = create_engine("sqlite://", execution_options={"schema_translate_map": {"public": None}})
    for table in (Attempt, Catalog, ModelConnection):
        table.__table__.create(engine)
    with Session(engine) as db, db.begin():
        db.add(
            Catalog(
                key=inputs.MODEL_KEY,
                vendor="deepseek",
                model=inputs.MODEL,
                version=inputs.VERSION,
                enabled=True,
                input_rate=inputs.INPUT_RATE,
                output_rate=inputs.OUTPUT_RATE,
            )
        )
        db.add(
            ModelConnection(
                model_key=inputs.MODEL_KEY, base_url=inputs.BASE_URL, revision="fixture", ciphertext="fake"
            )
        )
    summary, items = inputs.inspect_cases(batch)
    manifest, digest = inputs.check_freeze(batch, summary)
    monkeypatch.setenv("APP_ENV", "evaluation")
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("EP_APPROVED_EVALUATION_SHA256", digest)
    monkeypatch.setenv("EP_EVALUATION_LEDGER_URL", "postgresql:///fixture_only")
    monkeypatch.setattr(runner, "create_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr(runner.connections, "recover", lambda _: "not-a-key")
    with Session(engine) as db:
        revision, _ = runner._target(db)
    yield engine, manifest, digest, revision, items[0]
    engine.dispose()


def test_frozen_spend_limit_stops_before_provider_dispatch(worker, monkeypatch):
    engine, manifest, digest, revision, item = worker
    limited = manifest.model_copy(update={"max_cost_fen": 2})
    monkeypatch.setattr(
        runner.compatible, "prepare", lambda *_: lambda: pytest.fail("不可超出批次额度")
    )
    with pytest.raises(runner.Blocked, match="额度"):
        runner._one(engine, limited, digest, revision, item)
    with Session(engine) as db:
        assert db.scalar(select(Attempt)) is None


def test_actual_candidate_validation_and_frozen_settlement(worker, monkeypatch):
    engine = worker[0]
    calls = []

    def prepare(url, key, spec):
        assert url == inputs.BASE_URL and key == "not-a-key"
        assert spec.source == "测试0号。\n预算三千左右"

        def send():
            with Session(engine) as db:
                entry = db.scalar(select(Attempt))
                assert entry.pool == "evaluation" and entry.held == inputs.UPPER
                assert entry.status == "reserved" and entry.prompt == inputs.PROMPT_VERSION
            calls.append(spec)
            return GOOD

        return send

    monkeypatch.setattr(runner.compatible, "prepare", prepare)
    def reference(raw, source, profile):
        assert raw == GOOD.content and "预算三千左右" in source and not profile
        return {"profile": {}, "evidence": {}}

    row = runner._one(*worker, reference=reference)
    assert row["state"] == "first" and row["candidate"]["profile"]["target"] == 3000
    assert row["reference"] == {"profile": {}, "evidence": {}}
    with pytest.raises(runner.Blocked):
        runner._one(*worker)
    assert len(calls) == 1
    with Session(engine) as db:
        entry = db.scalar(select(Attempt))
        assert entry.charged == 120 * 2000 + 60 * 8000 and entry.held == 0
        assert "sample0" not in entry.case_id and entry.status == "candidate"


@pytest.mark.parametrize("mode", ["budget", "rotated", "wrong_host"])
def test_budget_and_connection_rechecked_before_dispatch(worker, monkeypatch, mode):
    engine = worker[0]

    def prepare(*_):
        with Session(engine) as db, db.begin():
            connection = db.get(ModelConnection, inputs.MODEL_KEY)
            if mode == "rotated":
                connection.revision = "new"
            elif mode == "wrong_host":
                connection.base_url = "https://example.org"
            else:
                monkeypatch.setitem(POOLS, "evaluation", inputs.UPPER - 1)
        return lambda: pytest.fail("不能发送")

    monkeypatch.setattr(runner.compatible, "prepare", prepare)
    with pytest.raises(runner.Blocked):
        runner._one(*worker)
    with Session(engine) as db:
        assert db.scalar(select(Attempt)) is None


@pytest.mark.parametrize("status", ["unknown_usage", "timeout", "withheld", "invalid", "failed"])
def test_started_failures_never_expose_draft_and_do_not_release_uncertain_cost(worker, monkeypatch, status):
    def send():
        if status == "timeout":
            raise TimeoutError()
        if status == "failed":
            raise RuntimeError("private")
        if status == "unknown_usage":
            return Reply(GOOD.content, -1, -1)
        if status == "invalid":
            return Reply("not-json", 50, 5)
        with Session(worker[0]) as db, db.begin():
            db.get(Catalog, inputs.MODEL_KEY).enabled = False
        return GOOD

    monkeypatch.setattr(runner.compatible, "prepare", lambda *_: send)
    row = runner._one(*worker)
    assert "candidate" not in row and row["receipt"]["status"] == status
    assert row["state"] == ("timeout" if status == "timeout" else "failed")
    unknown = status in {"timeout", "unknown_usage", "failed"}
    assert (row["receipt"]["charged"] is None) == unknown
    assert row["receipt"]["held"] == ("0.024576" if unknown else "0")


def test_continue_after_timeout_only_starts_unattempted_cases(batch, worker, monkeypatch):
    # Keep the isolated in-memory database for the second worker process simulation.
    monkeypatch.setattr(worker[0], "dispose", lambda: None)
    seen = []

    def prepare(_, __, spec):
        def send():
            seen.append(spec.source)
            if len(seen) == 2:
                raise TimeoutError()
            return GOOD

        return send

    monkeypatch.setattr(runner.compatible, "prepare", prepare)
    initial = runner.run_frozen(batch)
    assert initial["states"] == {"first": 1, "timeout": 1, "not_started": 98}
    file = batch / "results.jsonl"
    raw = file.read_bytes()
    with pytest.raises(runner.Blocked):
        runner.run_frozen(batch, resume_sha256="0" * 64)
    assert len(seen) == 2
    result = runner.run_frozen(batch, resume_sha256=sha256(raw).hexdigest())
    assert result["states"] == {"first": 99, "timeout": 1}
    assert result["held_cny"] == "0.024576" and result["settled"] == 99
    assert len(seen) == len(set(seen)) == 100
    assert file.read_bytes() == raw
    assert (batch / "continued.jsonl").read_bytes().splitlines()[:2] == raw.splitlines()[:2]
    with pytest.raises(runner.Blocked):
        runner.run_frozen(batch, resume_sha256=sha256(raw).hexdigest())


def test_partial_batch_no_retry_and_no_final_never_fabricates_edits(batch, worker, monkeypatch):
    replies = iter([GOOD, Reply("", -1, -1)])
    monkeypatch.setattr(runner.compatible, "prepare", lambda *_: lambda: next(replies))
    result = runner.run_frozen(batch)
    assert result["states"] == {"first": 1, "failed": 1, "not_started": 98}
    assert result["settled"] == 1 and result["settled_cny"] == "0.00072"
    assert result["held_cny"] == "0.024576"
    path = batch / "results.jsonl"
    results = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert "not-a-key" not in path.read_text(encoding="utf-8")
    adjudicate = runpy.run_path(str(ROOT / "evaluation" / "adjudicate.py"))["adjudicate"]
    with pytest.raises(ValueError):
        adjudicate(batch)
    review = {
        "id": "sample0",
        "receipt_id": results[0]["receipt"]["id"],
        "draft": {"target": {"status": "preference", "value": 3000}},
    }
    write(batch / "reviews.jsonl", [{**review, "review": "compared"}])
    with pytest.raises(ValueError):
        adjudicate(batch)
    write(batch / "reviews.jsonl", [review])
    report = adjudicate(batch)["overall"]
    assert report["started"] == 2 and report["reviews"] == {"no_final": 1}
    assert report["core"]["first_draft_accuracy"]["value"] == 0.5
    assert report["all"]["editing"]["value"] is None
    assert report["all"]["editing"]["denominator"] == 0
    with pytest.raises(FileExistsError):
        adjudicate(batch)
