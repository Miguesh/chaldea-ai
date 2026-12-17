from pathlib import Path

from anyio import run
from httpx import ASGITransport, AsyncClient

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.interfaces.web import create_web_app

_LOCAL = "http://127.0.0.1"
_WRITE = {"X-Chaldea-Request": "1"}


def test_local_api_roster_materials_and_backup(tmp_path: Path) -> None:
    async def journey() -> None:
        path = tmp_path / "console.sqlite3"
        app = create_web_app(create_runtime(path))
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=_LOCAL + "/api/v1"
        ) as client:
            assert (await client.get("/system")).json()["database"] == "uninitialized"
            denied = await client.post("/system/initialize", json={})
            assert denied.status_code == 403 and not path.exists()
            denied = await client.post(
                "/system/initialize", headers={**_WRITE, "Origin": "http://localhost"}, json={}
            )
            assert denied.status_code == 403 and not path.exists()
            assert (
                await client.post("/system/initialize", headers=_WRITE, json={})
            ).status_code == 200
            assert (
                await client.post("/catalog/NA/demo", headers=_WRITE, json={})
            ).status_code == 200
            assert (
                await client.post("/catalog/JP/demo", headers=_WRITE, json={})
            ).status_code == 200
            matches = await client.get(
                "/catalog/NA/entries",
                params={"snapshot": "synthetic-v1", "kind": "servant", "name": "Servant"},
            )
            assert matches.json()["items"][0]["reference"]["region"] == "NA"
            created = await client.post(
                "/accounts", headers=_WRITE, json={"name": "Synthetic Master", "region": "NA"}
            )
            assert created.status_code == 201
            account = created.json()["id"]
            other = (
                await client.post(
                    "/accounts", headers=_WRITE, json={"name": "JP Account", "region": "JP"}
                )
            ).json()["id"]
            base = f"/accounts/{account}"
            seed = {"catalog_id": "demo-servant-001", "snapshot_id": "synthetic-v1"}
            first = (await client.post(f"{base}/servants", headers=_WRITE, json=seed)).json()
            second = (await client.post(f"{base}/servants", headers=_WRITE, json=seed)).json()
            assert first["id"] != second["id"]
            assert first["level"]["status"] == "unknown"
            edit = {
                "stats": {"level": 30, "np_level": 1},
                "expected_updated_at": first["updated_at"],
            }
            response = await client.patch(
                f"{base}/servants/{first['id']}", headers=_WRITE, json=edit
            )
            assert response.status_code == 200
            assert response.json()["level"]["status"] == "confirmed"
            assert (
                await client.patch(f"{base}/servants/{first['id']}", headers=_WRITE, json=edit)
            ).status_code == 409
            assert (
                await client.delete(f"/accounts/{other}/servants/{second['id']}", headers=_WRITE)
            ).status_code == 404
            assert (
                await client.patch(base, headers=_WRITE, json={"team_cost": 30})
            ).status_code == 200
            requirements = await client.post(
                f"{base}/development",
                headers=_WRITE,
                json={"servant_id": first["id"], "track": "level", "target": 32},
            )
            assert {
                item["id"]: item["quantity"]
                for item in requirements.json()[0]["progress"]["materials"]
            } == {
                "demo-stone": 3,
                "demo-seed": 1,
            }
            plan = await client.post(f"{base}/operations/demo", headers=_WRITE, json={})
            assert plan.status_code == 200
            assert plan.json()["ranks"][0]["replay"]["completed"]
            assert plan.json()["enemy_hp_by_wave"] == [[90, 90], [100], [120]]
            backup = await client.get(f"{base}/backup")
            assert backup.headers["cache-control"] == "no-store"
            assert backup.json()["schema_version"] == 1
            assert (
                await client.delete(f"{base}/servants/{second['id']}", headers=_WRITE)
            ).status_code == 204

        restored = create_web_app(create_runtime(tmp_path / "restored.sqlite3"))
        async with AsyncClient(
            transport=ASGITransport(app=restored), base_url=_LOCAL + "/api/v1"
        ) as client:
            await client.post("/system/initialize", headers=_WRITE, json={})
            imported = await client.post(
                "/accounts/restore",
                headers={**_WRITE, "Content-Type": "application/json"},
                content=backup.content,
            )
            assert imported.status_code == 201
            persisted = (await client.get(base)).json()
            assert [entry["id"] for entry in persisted["account"]["servants"]] == [
                first["id"],
                second["id"],
            ]
            assert persisted["account"]["servants"][1]["level"]["status"] == "unknown"

    run(journey)


def test_local_transport_refuses_untrusted_hosts_and_invalid_payloads(tmp_path: Path) -> None:
    async def verify() -> None:
        app = create_web_app(create_runtime(tmp_path / "console.sqlite3"))
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=_LOCAL + "/api/v1"
        ) as client:
            assert (await client.get("/system", headers={"Host": "other.local"})).status_code == 400
            assert (
                await client.get("/system", headers={"Sec-Fetch-Site": "cross-site"})
            ).status_code == 403
            invalid = await client.post(
                "/accounts", headers=_WRITE, json={"name": "Hidden", "region": "EU"}
            )
            assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid-input"
            assert "Hidden" not in invalid.text
            too_large = await client.post(
                "/accounts", headers={**_WRITE, "Content-Length": "8000001"}, json={}
            )
            assert too_large.status_code == 413
            streamed = await client.post(
                "/accounts", headers={**_WRITE, "Transfer-Encoding": "chunked"}, json={}
            )
            assert streamed.status_code == 411
            assert (
                await client.post("/accounts", headers=_WRITE, data={"name": "name"})
            ).status_code == 415

    run(verify)
