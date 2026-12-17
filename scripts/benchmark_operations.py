"""Measure the local synthetic operation in the application and through the API."""

import asyncio
import os
import platform
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from httpx import ASGITransport, AsyncClient

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import ServantStat
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.planning_data import demo_planning_data
from chaldea_ai.infrastructure.synthetic import DEMO_SERVANT_ID
from chaldea_ai.interfaces.web import create_web_app

_COPIES = 12
_REPETITIONS = 7


async def measure(database: Path) -> None:
    runtime = create_runtime(database)
    runtime.database.initialize()
    seed = runtime.accounts.load_catalog(runtime.demo_catalog, Region.NA)
    profile = runtime.accounts.create("Synthetic benchmark", Region.NA)
    runtime.accounts.edit_profile(profile.id, cost_limit=30)
    for _ in range(_COPIES):
        servant = runtime.accounts.add_servant(
            profile.id, DEMO_SERVANT_ID, seed.snapshot.snapshot_id, level=30
        )
        runtime.accounts.edit_servant(profile.id, servant.id, {ServantStat.NP_LEVEL: 1})

    planning = demo_planning_data()
    service_seconds: list[float] = []
    api_seconds: list[float] = []
    async with AsyncClient(
        transport=ASGITransport(app=create_web_app(runtime)), base_url="http://127.0.0.1"
    ) as client:
        for repetition in range(_REPETITIONS + 1):
            start = perf_counter()
            report = runtime.planning.rank(
                profile.id, planning, "demo-field", top=5, max_teams=1_000, state_budget=25_000
            )
            service_elapsed = perf_counter() - start
            assert report.search_complete and report.ranks[0].replay.completed

            start = perf_counter()
            response = await client.post(
                f"/api/v1/accounts/{profile.id}/operations/demo",
                headers={"X-Chaldea-Request": "1"},
                json={},
            )
            response.raise_for_status()
            payload = response.json()
            api_elapsed = perf_counter() - start
            assert payload["search_complete"] and payload["ranks"][0]["replay"]["completed"]
            assert payload["teams_evaluated"] == report.teams_evaluated
            if repetition:
                service_seconds.append(service_elapsed)
                api_seconds.append(api_elapsed)

    print(f"Host {platform.system()} {platform.machine()}, {os.cpu_count()} logical CPUs")
    print(f"Python {platform.python_version()}, {_REPETITIONS} measured repetitions")
    print(
        f"Copies {_COPIES}, teams evaluated {report.teams_evaluated}, "
        f"states expanded {report.states_expanded}"
    )
    print(f"Median application search and replay {median(service_seconds) * 1_000:.2f} ms")
    print(f"Median ASGI request and response {median(api_seconds) * 1_000:.2f} ms")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="chaldea-operations-benchmark-") as directory:
        asyncio.run(measure(Path(directory) / "benchmark.sqlite3"))
