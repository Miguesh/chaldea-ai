import hashlib
import io
import json
from pathlib import Path

import pytest
from anyio import run
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import SpoilerPreference
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import (
    ArtworkCatalog,
    GalleryRelease,
    normalize_gallery_record,
)
from chaldea_ai.infrastructure.showcase_image import FigureLayout, process
from chaldea_ai.interfaces.web import create_web_app
from scripts import stage_showcase_art
from scripts.stage_showcase_art import stage


def test_local_atlas_illustrations_render_on_loopback_with_spoiler_controls(tmp_path: Path) -> None:
    data = tmp_path / "data"
    root = data / "atlas" / "NA"
    revision = root / "abc123"
    revision.mkdir(parents=True)
    runtime = create_runtime(tmp_path / "atlas.sqlite3", atlas_root=root)
    runtime.database.initialize()
    spoilers = runtime.accounts.create("Fixture", Region.NA, spoilers=SpoilerPreference.SHOW)
    base = "https://static.atlasacademy.io/NA/CharaGraph/fixture/"
    equip = "https://static.atlasacademy.io/NA/EquipFaces/fixture.png"
    record = normalize_gallery_record(
        Region.NA,
        {
            "id": 1,
            "collectionNo": 1,
            "name": "Fixture",
            "className": "saber",
            "rarity": 3,
            "type": "normal",
            "extraAssets": {
                "charaGraph": {
                    "ascension": {
                        "1": base + "base.png",
                        "2": base + "later.png",
                        "3": base + "outside.png",
                    }
                }
            },
        },
    )
    assert record
    runtime.atlas_exports.gallery.install(
        GalleryRelease(Region.NA, "abc123", "fixture", 1, True), (record,)
    )
    art = io.BytesIO()
    Image.new("RGB", (20, 35), (38, 72, 94)).save(art, format="PNG")
    content = art.getvalue()
    (revision / "card.png").write_bytes(content)
    (revision / "exports").mkdir()
    (revision / "exports" / "nice_equip.json").write_text(
        json.dumps([{"id": 42, "extraAssets": {"equipFace": {"equip": {"42": equip}}}}])
    )
    (tmp_path / "outside.png").write_bytes(content)
    (revision / "media-inventory.json").write_text(
        json.dumps(
            {
                "region": "NA",
                "revision": "abc123",
                "assets": [
                    {"url": url, "path": path, "bytes": len(content)}
                    for url, path in (
                        (base + "base.png", "atlas/NA/abc123/card.png"),
                        (base + "later.png", "atlas/NA/abc123/card.png"),
                        (base + "outside.png", "../outside.png"),
                        (equip, "atlas/NA/abc123/card.png"),
                    )
                ],
            }
        )
    )
    app = create_web_app(runtime)
    record_url = "/api/v1/gallery/NA/servants/1"

    async def verify() -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("127.0.0.1", 8000)),
            base_url="http://127.0.0.1",
        ) as client:
            assert (await client.get(record_url)).json()["local_previews"] is True
            for kind in ("portrait", "card"):
                response = await client.get(f"{record_url}/art/{kind}/ascension-1")
                assert response.status_code == 200 and response.content == content
                assert response.headers["content-type"] == "image/png"
                assert response.headers["cache-control"] == "no-store"
            assert (await client.get(record_url + "/art/card/ascension-2")).content == content
            assert (await client.get("/api/v1/gallery/NA/essences/42/art")).content == content
            assert (await client.get("/api/v1/gallery/NA/essences/43/art")).status_code == 404
            later = await client.get(
                record_url + "/art/card/ascension-2", params={"account_id": str(spoilers.id)}
            )
            assert later.content == content
            outside = await client.get(
                record_url + "/art/card/ascension-3", params={"account_id": str(spoilers.id)}
            )
            assert outside.status_code == 404
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("192.0.2.4", 8000)),
            base_url="http://127.0.0.1",
        ) as client:
            assert (await client.get(record_url)).json()["local_previews"] is False
            assert (await client.get(record_url + "/art/card/ascension-1")).status_code == 404
            assert (await client.get("/api/v1/gallery/NA/essences/42/art")).status_code == 404

    run(verify)


def test_reviewed_media_stages_locally_and_uses_versioned_cache(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    reference = source / "artwork.json"
    image = Image.new("RGBA", (600, 500))
    ImageDraw.Draw(image).ellipse((25, 40, 424, 439), fill=(80, 190, 224, 230))
    image.save(source / "test.png")
    content = (source / "test.png").read_bytes()
    asset = {
        "region": "NA",
        "catalogId": "704000",
        "kind": "figure",
        "variant": "ascension-4",
        "file": "test.png",
        "credit": "Synthetic artwork for transport testing",
        "rights_reference": "local test fixture",
    }
    output = tmp_path / "dist" / "approved-media"
    reference.write_text(json.dumps({"version": 1, "rights_confirmed": False, "assets": [asset]}))
    with pytest.raises(ValueError):
        stage(reference, output)
    assert not output.exists()

    reference.write_text(json.dumps({"version": 1, "rights_confirmed": True, "assets": [asset]}))
    stage(reference, output)
    app = create_web_app(create_runtime(tmp_path / "local.sqlite3"), frontend=output.parent)

    async def verify() -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            listing = await client.get("/approved-media/manifest.json")
            assert listing.headers["cache-control"] == "no-store"
            assert "rights_reference" not in listing.text
            entry = listing.json()["assets"][0]
            url = entry["url"]
            assert entry["dimensions"] == [400, 400]
            artwork = await client.get(url)
            assert url == f"/approved-media/{hashlib.sha256(artwork.content).hexdigest()}.webp"
            with Image.open(io.BytesIO(artwork.content)) as derivative:
                assert derivative.size == (400, 400)
                assert derivative.getpixel((0, 0)) == (0, 0, 0, 0)
            assert (await client.get(entry["thumbnailUrl"])).status_code == 200
            original = source / ".artwork-originals" / f"{hashlib.sha256(content).hexdigest()}.png"
            assert original.read_bytes() == content
            assert artwork.headers["cache-control"] == "private, max-age=86400, immutable"
            reference.write_text(json.dumps({"version": 1, "rights_confirmed": True, "assets": []}))
            stage(reference, output)
            assert (await client.get(url)).status_code == 404

    run(verify)


def test_sheet_requires_reviewed_bounds_and_separates_expression() -> None:
    image = Image.new("RGBA", (220, 120))
    draw = ImageDraw.Draw(image)
    draw.ellipse((20, 20, 69, 99), fill=(15, 170, 180, 255))
    draw.ellipse((160, 20, 178, 37), fill=(255, 174, 100, 255))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    layout = FigureLayout.model_validate(
        {
            "figure": [0, 0, 100, 120],
            "expressions": [{"id": "sample", "box": [150, 0, 190, 50]}],
        }
    )
    result = process(buffer.getvalue(), figure=True, layout=layout)
    assert result.source_size == (220, 120)
    assert result.output_size == (50, 80)
    assert result.bounds == (20, 20, 70, 100)
    assert result.transparent
    with Image.open(io.BytesIO(result.expressions["sample"])) as expression:
        assert expression.size == (40, 50)
    with Image.open(io.BytesIO(result.main)) as rendered:
        assert rendered.getpixel((25, 40)) == (15, 170, 180, 255)
    layout.expressions[0].box = (50, 0, 110, 80)
    with pytest.raises(ValueError, match="overlap"):
        process(buffer.getvalue(), figure=True, layout=layout)


def test_automatic_layout_rejects_ambiguous_alpha_components() -> None:
    image = Image.new("RGBA", (180, 120))
    draw = ImageDraw.Draw(image)
    draw.ellipse((4, 10, 82, 109), fill=(15, 170, 180, 255))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    result = process(buffer.getvalue(), figure=True, auto_layout=True)
    assert result.bounds == (4, 10, 83, 110) and result.confidence == "single-subject"
    draw.ellipse((100, 22, 165, 89), fill=(241, 200, 54, 255))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    with pytest.raises(ValueError, match="ambiguous elements"):
        process(buffer.getvalue(), figure=True, auto_layout=True)


def test_gallery_paginates_and_respects_region_and_appearance_policy(tmp_path: Path) -> None:
    runtime = create_runtime(tmp_path / "account.sqlite3")
    runtime.database.initialize()
    profile = runtime.accounts.create("Gallery test", Region.NA)
    catalog = ArtworkCatalog(tmp_path / "account.sqlite3.artwork.sqlite3")
    for region in Region:
        url = f"https://static.atlasacademy.io/{region}/reference.png"
        example = {
            "id": 704000,
            "collectionNo": 309,
            "name": "Morgan",
            "className": "berserker",
            "type": "normal",
            "rarity": 5,
            "extraAssets": {
                "charaGraph": {"ascension": {"1": url, "4": url}, "story": {"1": url}},
                "charaFigureMulti": {"2": {"costume": {"704030": url}}},
                "faces": {"ascension": {"1": "https://static.atlasacademy.io/CN/elsewhere.png"}},
            },
        }
        record = normalize_gallery_record(region, example)
        other = normalize_gallery_record(
            region, dict(example, id=504500, name="Altria Caster", className="caster", rarity=4)
        )
        assert record is not None and other is not None
        assert {(item.family, item.variant, item.part) for item in record[1]} == {
            ("charaGraph", "ascension-1", ""),
            ("charaGraph", "ascension-4", ""),
            ("charaFigureMulti", "costume-704030", "2"),
        }
        assert normalize_gallery_record(region, dict(example, type="enemy")) is None
        catalog.install(GalleryRelease(region, "fixture", "local", 0, True), [record, other])
    app = create_web_app(runtime)

    async def verify() -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://127.0.0.1/api/v1"
        ) as client:
            page = (await client.get("/gallery/NA/servants?limit=1")).json()
            assert page["total"] == 2 and len(page["items"]) == 1
            assert page["classes"] == ["berserker", "caster"]
            filtered = (
                await client.get("/gallery/NA/servants?class_name=caster&rarity=4&sort=name")
            ).json()
            assert [row["catalog_id"] for row in filtered["items"]] == [504500]
            assert (await client.get("/gallery/NA/servants?ownership=owned")).status_code == 422
            unowned = await client.get(
                f"/gallery/NA/servants?ownership=unowned&account_id={profile.id}"
            )
            assert unowned.json()["total"] == 2
            match = (await client.get("/gallery/NA/servants?name=MoRGan")).json()
            assert match["items"][0]["catalog_id"] == 704000
            assert (await client.get("/gallery/JP/servants")).status_code == 404
            na = (await client.get("/gallery/NA/servants/704000")).json()
            assert [item["variant"] for item in na["assets"]] == ["ascension-1", "ascension-4"]
            jp_profile = runtime.accounts.create("JP fixture", Region.JP)
            jp = await client.get(f"/gallery/JP/servants/704000?account_id={jp_profile.id}")
            assert [item["variant"] for item in jp.json()["assets"]] == ["ascension-1"]
            await client.patch(
                f"/accounts/{profile.id}",
                json={"spoilers": "show"},
                headers={"X-Chaldea-Request": "1"},
            )
            result = await client.get(f"/gallery/JP/servants/704000?account_id={profile.id}")
            assert result.status_code == 200
            assert {art["variant"] for art in result.json()["assets"]} == {
                "ascension-1",
                "ascension-4",
                "costume-704030",
            }

    run(verify)


def test_remote_import_checks_source_and_approval_before_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_url = "https://static.atlasacademy.io/NA/CharaGraph/fixture.png"
    catalog = ArtworkCatalog(tmp_path / "registry.sqlite3")
    record = normalize_gallery_record(
        Region.NA,
        {
            "id": 800100,
            "collectionNo": 1,
            "name": "Mash Kyrielight",
            "className": "shielder",
            "type": "heroine",
            "rarity": 4,
            "extraAssets": {"charaGraph": {"ascension": {"4": source_url}}},
        },
    )
    assert record is not None
    catalog.install(GalleryRelease(Region.NA, "fixture", "local test", 0, True), [record])
    image = io.BytesIO()
    Image.new("RGB", (20, 30), (60, 80, 100)).save(image, "PNG")
    requests: list[str] = []

    def stub_download(url: str) -> bytes:
        requests.append(url)
        return image.getvalue()

    monkeypatch.setattr(stage_showcase_art, "_download_approved", stub_download)
    manifest_path = tmp_path / "artwork.json"
    output = tmp_path / "published"
    asset = {
        "region": "NA",
        "catalogId": "800100",
        "kind": "card",
        "variant": "ascension-4",
        "source_url": source_url,
        "credit": "Original swatch generated by the unit test",
        "rights_reference": "Test generates the raster from a solid color",
        "released_confirmed": False,
    }

    def manifest() -> None:
        manifest_path.write_text(
            json.dumps({"version": 2, "rights_confirmed": True, "assets": [asset]})
        )

    manifest()
    with pytest.raises(ValueError, match="released"):
        stage(manifest_path, output, registry=catalog, allow_remote=True)
    asset["released_confirmed"] = True
    asset["source_url"] = source_url + "?unverified"
    manifest()
    with pytest.raises(ValueError, match="Atlas HTTPS"):
        stage(manifest_path, output, registry=catalog, allow_remote=True)
    asset["source_url"] = source_url
    manifest()
    with pytest.raises(ValueError, match="enable an exact"):
        stage(manifest_path, output, registry=catalog)
    assert not requests
    stage(manifest_path, output, registry=catalog, allow_remote=True)
    assert requests == [source_url]
    audited = json.loads((tmp_path / ".artwork-originals/registry.json").read_text())["assets"][0]
    assert audited["source_url"] == source_url
    assert audited["provider_revision"] == "fixture"
    assert audited["collection_number"] == 1
    assert audited["family"] == "charaGraph"
    assert audited["source_dimensions"] == [20, 30]
