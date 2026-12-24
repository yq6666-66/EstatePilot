"""Closed offers only expose the receipt and fields permitted by current ownership."""

import pytest
import test_api
from sqlalchemy.orm import Session
from test_api import CID, book, call, do, login, task

from app.common import current_agent
from app.models import Account

site = test_api.site


def offer(site):
    payload = {"to_id": "xu", "summary": "请核实预约到场时间"}
    return do(site, "handoff.create", payload)["result"]["handoff_id"]


def receipt(site, hid):
    item = call(site, "/handoffs/" + hid)
    assert item == next(h for h in call(site, "/handoffs") if h["id"] == hid)
    assert item["summary"] == item["customer_id"] == ""
    assert item["appointments"] == item["tasks"] == []
    return item


@pytest.mark.parametrize("status", ["returned", "withdrawn", "expired"])
def test_closed_offer_does_not_restore_preview(site, status):
    do(site, "task.create", task())
    do(site, "appointment.create", book())
    hid = offer(site)
    reason = "请补充确认时间" if status == "returned" else ""
    if status == "returned":
        login(site, "xu")
        do(site, "handoff.return", {"handoff_id": hid, "reason": reason}, None, None)
    elif status == "withdrawn":
        do(site, "handoff.withdraw", {"handoff_id": hid}, None, None)
    else:
        do(site, "task.create", {**task(), "title": "补充核实"})

    login(site, "xu")
    recipient = receipt(site, hid)
    assert recipient["status"] == status and recipient["reason"] == reason
    assert recipient["customer_name"] == ""
    call(site, "/customers/" + CID, code=403)
    login(site)
    sender = receipt(site, hid)
    assert sender["customer_name"] == call(site, "/customers/" + CID)["name"]
    assert sender["reason"] == reason
    login(site, "manager")
    call(site, "/handoffs", code=403)
    call(site, "/handoffs/" + hid, code=403)


def test_return_reason_does_not_follow_customer_to_another_agent(site):
    hid = offer(site)
    login(site, "xu")
    reason = "请先核实时间"
    do(site, "handoff.return", {"handoff_id": hid, "reason": reason}, None, None)
    with Session(site.app.state.engine) as db:
        db.add(Account(id="third", name="其他经纪人", role="agent"))
        db.commit()
    login(site)
    payload = {"to_id": "third", "summary": "交由另一位同事处理"}
    new = do(site, "handoff.create", payload)["result"]["handoff_id"]
    site.app.dependency_overrides[current_agent] = lambda: Account(id="third", store="store01", role="agent")
    try:
        do(site, "handoff.accept", {"handoff_id": new}, None, None)
        call(site, "/handoffs/" + hid, code=403)
        assert [h["id"] for h in call(site, "/handoffs")] == [new]
    finally:
        del site.app.dependency_overrides[current_agent]
    assert receipt(site, hid)["reason"] == ""
    assert receipt(site, new)["customer_name"] == ""
    login(site, "xu")
    assert receipt(site, hid)["reason"] == reason
