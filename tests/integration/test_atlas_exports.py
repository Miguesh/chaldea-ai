from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from chaldea_ai.application.contracts import Conflict
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.atlas_exports import EXPORTS, ExportChanges

CDN = "https://static.atlasacademy.io/NA/Items/"


def test_atlas_refresh_retains_snapshots_and_downloads_only_new_media(tmp_path: Path) -> None:
    root = tmp_path / "data" / "atlas" / "NA"
    runtime = create_runtime(tmp_path / "account.sqlite3", atlas_root=root)
    library = runtime.atlas_exports
    state = {"hash": "aaaaaa", "timestamp": 1}
    calls: list[str] = []
    conditional: list[str | None] = []
    image = BytesIO()
    Image.new("RGB", (3, 4), (8, 10, 23)).save(image, format="PNG")

    def source(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(path)
        if path == "/info":
            return httpx.Response(200, json={"NA": state})
        if request.url.host == "static.atlasacademy.io":
            return httpx.Response(
                404 if path.endswith("gone.png") else 200, content=image.getvalue()
            )
        dataset = Path(path).stem
        assert dataset in EXPORTS
        match dataset:
            case "nice_illustrator":
                etag = request.headers.get("if-none-match")
                conditional.append(etag)
                if etag == '"unchanged"':
                    return httpx.Response(304)
                return httpx.Response(200, json=[{"id": 1}], headers={"ETag": '"unchanged"'})
            case "nice_servant":
                return httpx.Response(
                    200,
                    json=[
                        dict(
                            id=1,
                            collectionNo=1,
                            className="saber",
                            rarity=3,
                            type="normal",
                            name="Fixture Servant"
                            if state["timestamp"] == 1
                            else "Updated Fixture Servant",
                        )
                    ],
                )
            case "nice_item":
                second = state["timestamp"] != 1
                return httpx.Response(
                    200,
                    json=[
                        dict(
                            id=1, name="Updated item" if second else "Item", icon=CDN + "known.png"
                        ),
                        dict(
                            id=3 if second else 2, icon=CDN + ("new.png" if second else "gone.png")
                        ),
                    ],
                )
            case "nice_event":
                return httpx.Response(200, json=[{"id": 1, "startedAt": 1}])
            case "asset_storage":
                return httpx.Response(200, json=[{"path": "fixture"}, {"path": "fixture"}])
            case _:
                return httpx.Response(200, json=[{"id": 1, "extraAssets": {}}])

    transport = httpx.MockTransport(source)
    assert library.status().revision is None
    first = library.refresh(transport=transport)
    assert first.outcome == "updated" and first.status.revision == "aaaaaa"
    assert len(first.status.datasets) == len(EXPORTS)
    assert first.status.media.pending == 2
    assert library.gallery.record(Region.NA, 1, spoilers=False).servant.name == "Fixture Servant"
    assert not runtime.database.path.exists()

    calls.clear()
    same = library.refresh(download_media=True, transport=transport)
    assert same.outcome == "current"
    assert sorted(calls) == ["/NA/Items/gone.png", "/NA/Items/known.png", "/info"]
    assert (same.status.media.available, same.status.media.unavailable) == (1, 1)

    next((root / "aaaaaa" / "media").glob("*.png")).unlink()
    assert library.refresh(transport=transport).status.media.pending == 1
    calls.clear()
    assert library.refresh(download_media=True, transport=transport).status.media.available == 1
    assert sorted(calls) == ["/NA/Items/known.png", "/info"]

    state.update(hash="bbbbbb", timestamp=2)
    calls.clear()
    next_release = library.refresh(download_media=True, transport=transport)
    assert next_release.status.revision == "bbbbbb"
    assert conditional == [None, '"unchanged"']
    items = next(
        dataset for dataset in next_release.status.datasets if dataset.dataset == "nice_item"
    )
    assert items.changes == ExportChanges(added=1, updated=1, removed=1)
    assert (next_release.status.media.available, next_release.status.media.pending) == (2, 0)
    assert [path for path in calls if path.startswith("/NA/Items/")] == ["/NA/Items/new.png"]
    assert (root / "aaaaaa" / "exports" / "nice_item.json").is_file()
    assert (
        library.gallery.record(Region.NA, 1, spoilers=False).servant.name
        == "Updated Fixture Servant"
    )

    changes = iter((3, 4))

    def moving_revision(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/info":
            return httpx.Response(200, json={"NA": {"hash": "cccccc", "timestamp": next(changes)}})
        return source(request)

    with pytest.raises(Conflict, match="changed revision"):
        library.refresh(transport=httpx.MockTransport(moving_revision))
    assert library.status().revision == "bbbbbb"
    assert not (root / "cccccc").exists()
