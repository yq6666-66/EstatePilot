"""Waiting for PostgreSQL capacity must not claim a worker thread or run the handler."""

import asyncio
from types import SimpleNamespace

import pytest

from app.main import admit


def test_waiter_cancellation_and_handler_failure_return_slots():
    async def scenario():
        slots = asyncio.BoundedSemaphore(1)
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(db_slots=slots)),
            url=SimpleNamespace(path="/api/v1/customers"),
        )
        entered = 0
        busy, finish = asyncio.Event(), asyncio.Event()

        async def action(_):
            nonlocal entered
            entered += 1
            busy.set()
            await finish.wait()
            raise RuntimeError("request aborted")

        first = asyncio.create_task(admit(request, action))
        await busy.wait()
        pending = asyncio.create_task(admit(request, action))
        await asyncio.sleep(0)
        assert entered == 1 and slots.locked()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        finish.set()
        with pytest.raises(RuntimeError):
            await first
        assert not slots.locked() and entered == 1

    asyncio.run(scenario())
