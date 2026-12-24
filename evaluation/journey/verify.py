"""Check the saved A01 evidence only. No network, credentials or database required."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so that all evidence checks are active.")
    data = json.loads((HERE / "evidence.json").read_text(encoding="utf8"))
    shots = data["screens"]
    assert len(shots) == 14
    assert set(shots) == {p.name for p in (HERE / "screens").glob("*.png")}
    for name, digest in shots.items():
        assert hashlib.sha256((HERE / "screens" / name).read_bytes()).hexdigest() == digest, name

    cases = (HERE.parent / "ui50" / "live" / "cases.jsonl").read_text(encoding="utf8")
    [case] = [
        c for c in map(json.loads, cases.splitlines()) if c["id"] == "A01" and c["task"] == "requirements"
    ]
    assert data["case"] == case["id"] and data["draft"]["mode"] == "live"
    for key, value in case["expected"].items():
        if key == "viewing":
            assert value == data["draft"][key] and value in data["profile"][key]
            assert "周五" in data["profile"][key]
        else:
            assert data["profile"][key] == value, key
    assert data["noAutomaticWrites"]
    assert data["network"]["model_runs"] == data["network"]["sends"] == 0
    assert data["advisor"] == {"status": "invalid", "candidate": False}
    assert data["receipts"] == [
        "profile.save",
        "appointment.create",
        "visit.create",
        "task.create",
        "handoff.create",
        "handoff.accept",
    ]
    matches = data["matches"]
    assert matches["groups"] == {"fit": 2, "verify": 1, "excluded": 297}
    first, second, pending, excluded = matches["fixtures"]
    assert [f["group"] for f in matches["fixtures"]] == ["fit", "fit", "verify", "excluded"]
    assert (first["score"], second["score"]) == (92.67, 91.11)
    assert pending["walk"] is None and excluded["cat"] is False
    assert data["profile"]["max_rent"] < pending["rent"] <= data["profile"]["exception"]["max_rent"]
    for scenario in ("unconfirmed", "falseRejection"):
        assert data[scenario]["status"] == 422 and data[scenario]["appointments"] == 0
    appointment, visit = data["appointment"], data["visit"]
    [item] = visit["items"]
    assert appointment["listing"] == first["id"] == item["listing_id"]
    assert appointment["start"] == visit["time"]
    assert datetime.fromisoformat(appointment["end"]) < datetime.fromisoformat(data["reminder"]["due"])
    assert data["reminder"]["promised"] is None
    owners = data["ownership"]
    assert owners["before"] == owners["appointment"] == owners["visit"] == "zhou"
    assert owners["after"] == owners["task"] == "xu"
    assert owners["nameMaskedBeforeAccept"] and owners["outbox"] == 0
    assert data["store"]["visits"] == data["store"]["followed"] == 1
    live = data["live"]
    assert data["imported"] == live["drafts"] == live["reviewed"] + live["pending"] == 20
    assert live["reviewed"] == 1 and live["pending"] == 19
    assert live["unconfirmed"] == live["rejected"] == 0
    assert live["unauthorized_appointments"] == live["unauthorized_messages"] == 0
    assert live["accuracy"] is None
    assert [f["path"] for f in live["fields"] if f["modified"]] == ["viewing"]
    for key in ("modified", "accepted", "applied"):
        assert sum(f[key] for f in live["fields"]) == live[key], key
    assert live["applied"] == live["accepted"] + live["modified"] == 15
    assert live["edit_rate"] == live["modified"] / live["applied"] == 1 / 15
    print(f'A01 verified: {len(shots)} images, {len(data["receipts"])} receipts, 1/15 modified')


if __name__ == "__main__":
    main()
