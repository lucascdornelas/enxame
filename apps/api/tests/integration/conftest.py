"""Fixtures for the tests that talk to a real Postgres and a real Redis.

Scoped to this directory rather than added to the root ``conftest.py``: the unit suite has
no engine to dispose, and the fixture below is async, which only an async test can consume.
"""

import pytest

from enxame.api.routes import agents as agent_routes
from enxame.db.base import dispose_engine


@pytest.fixture(autouse=True)
def reachable_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every model these tests store is reachable, without asking a vendor.

    ``create_agent`` and ``patch_agent`` probe the provider before writing a provider/model
    pair, which is what stops a catalogue entry a key cannot reach from becoming an agent that
    404s inside a worker. This suite exists for what only a real Postgres and a real Redis can
    answer — it runs on ``ANTHROPIC_API_KEY=x``, so the call would fail, and a suite that
    depended on a vendor being up would be a suite whose red nobody trusts.

    What the probe *does* is asserted in ``tests/unit/test_api_agent_routes.py``, where the
    same seam is driven both ways.
    """

    async def reaches(provider: str, model: str) -> None:
        return None

    monkeypatch.setattr(agent_routes, "probe_model", reaches)


@pytest.fixture(autouse=True)
async def fresh_engine():
    """Give every test its own connection pool, and close it before its loop ends.

    ``db.base`` caches the engine in a module global, which is right for a server — one
    process, one loop, one pool — and wrong for a suite where pytest-asyncio builds a new
    event loop per test. The pool would survive into the second test still holding asyncpg
    connections bound to the first test's loop, and the failure surfaces as
    ``RuntimeError: Event loop is closed`` raised from a transport, naming nothing that
    would lead a reader back to here.

    Disposed after the test rather than before, because the disposal is I/O that has to run
    on the loop that opened the connections; a fixture that cleaned up on the way in would
    be closing them from the wrong one.
    """
    yield
    await dispose_engine()
