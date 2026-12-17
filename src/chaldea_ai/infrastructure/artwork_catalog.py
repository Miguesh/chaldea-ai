"""Read-only gallery queries over an independent regional artwork registry."""

import json
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import TypeAdapter

from chaldea_ai.application.contracts import NotFound
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.gallery_facts import GalleryFacts, gallery_facts

ARTWORK_FAMILIES = (
    "charaGraph",
    "charaFigure",
    "faces",
    "narrowFigure",
    "commands",
    "status",
    "charaFigureForm",
    "charaFigureMulti",
    "charaFigureMultiCombine",
    "charaFigureMultiLimitUp",
)
ASSET_HOSTS = frozenset({"static.atlasacademy.io", "assets.atlasacademy.io"})
_DDL = (
    """CREATE TABLE IF NOT EXISTS artwork_release (
        region TEXT PRIMARY KEY, revision TEXT NOT NULL, source TEXT NOT NULL,
        source_bytes INTEGER NOT NULL, complete INTEGER NOT NULL, skipped INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS artwork_servant (
        region TEXT NOT NULL, catalog_id INTEGER NOT NULL, collection_number INTEGER NOT NULL,
        search_name TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (region, catalog_id)
    )""",
    """CREATE INDEX IF NOT EXISTS artwork_servant_order
        ON artwork_servant(region, collection_number, catalog_id)""",
    """CREATE TABLE IF NOT EXISTS artwork_reference (
        region TEXT NOT NULL, catalog_id INTEGER NOT NULL, family TEXT NOT NULL,
        variant TEXT NOT NULL, part TEXT NOT NULL, url TEXT NOT NULL,
        PRIMARY KEY (region, catalog_id, family, variant, part)
    )""",
)


@dataclass(frozen=True, slots=True)
class GalleryRelease:
    region: Region
    revision: str
    source: str
    source_bytes: int
    complete: bool
    skipped: int = 0


@dataclass(frozen=True, slots=True)
class GalleryServant:
    region: Region
    catalog_id: int
    collection_number: int
    name: str
    class_name: str
    rarity: int
    noble_phantasm: str | None = None
    skills: tuple[str, ...] = ()
    facts: GalleryFacts | None = None


@dataclass(frozen=True, slots=True)
class ArtworkReference:
    family: str
    variant: str
    part: str
    url: str
    rights_status: Literal["unverified"] = "unverified"
    availability: Literal["reference-only"] = "reference-only"


@dataclass(frozen=True, slots=True)
class GalleryPage:
    release: GalleryRelease | None
    items: tuple[GalleryServant, ...] = ()
    total: int = 0
    local_previews: bool = False
    classes: tuple[str, ...] = ()


type GallerySort = Literal["number", "name", "rarity"]
type GalleryOwnership = Literal["all", "owned", "unowned"]


@dataclass(frozen=True, slots=True)
class GalleryFilters:
    class_name: str = ""
    rarity: int | None = None
    ownership: GalleryOwnership = "all"
    owned: tuple[int, ...] = ()
    sort: GallerySort = "number"


@dataclass(frozen=True, slots=True)
class GalleryRecord:
    release: GalleryRelease
    servant: GalleryServant
    assets: tuple[ArtworkReference, ...]
    local_previews: bool = False


_servant = TypeAdapter(GalleryServant)


def is_atlas_raster_reference(url: str, region: Region) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    prefix = f"/GameData/{region}/" if parts.netloc == "assets.atlasacademy.io" else f"/{region}/"
    return (
        parts.scheme == "https"
        and parts.netloc in ASSET_HOSTS
        and parts.path.startswith(prefix)
        and parts.path.lower().endswith((".png", ".webp", ".jpg", ".jpeg", ".avif"))
        and not parts.query
        and not parts.fragment
    )


def registry_path(account_db: Path) -> Path:
    return account_db.with_name(account_db.name + ".artwork.sqlite3")


def _leaves(value: object, region: Region, part: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        if is_atlas_raster_reference(value, region):
            yield part, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _leaves(child, region, f"{part}/{key}" if part else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _leaves(child, region, f"{part}/{index}" if part else str(index))


def _variants(
    family: str, groups: dict[object, object], region: Region, part: str = ""
) -> Iterator[ArtworkReference]:
    for group, variants in groups.items():
        if not isinstance(variants, dict):
            continue
        if group in ("ascension", "costume"):
            for number, shape in variants.items():
                if isinstance(number, str) and number.isascii() and number.isdecimal():
                    yield from (
                        ArtworkReference(family, f"{group}-{number}", part_id, url)
                        for part_id, url in _leaves(shape, region, part)
                    )
        elif not part and isinstance(group, str) and group.isascii() and group.isdecimal():
            # Atlas puts figure form and multi-figure indices before the appearance bucket.
            yield from _variants(family, variants, region, group)


def normalize_gallery_record(
    region: Region, row: Mapping[str, object]
) -> tuple[GalleryServant, tuple[ArtworkReference, ...]] | None:
    number = row.get("collectionNo")
    if row.get("type") not in ("normal", "heroine") or type(number) is not int or number < 1:
        return None
    fields = {
        "region": region,
        "catalog_id": row.get("id"),
        "collection_number": number,
        "name": row.get("name"),
        "class_name": row.get("className"),
        "rarity": row.get("rarity"),
        "facts": gallery_facts(row),
    }
    # Use only the first catalog variant in the editorial summary.
    nps = row.get("noblePhantasms")
    if isinstance(nps, list) and nps and isinstance(nps[0], dict):
        fields["noble_phantasm"] = nps[0].get("name")
    skills = row.get("skills")
    icons: dict[int, str] = {}
    if isinstance(skills, list):
        by_slot: dict[int, str] = {}
        for skill in skills:
            if isinstance(skill, dict) and skill.get("num") in (1, 2, 3):
                name = skill.get("name")
                if isinstance(name, str):
                    by_slot.setdefault(skill["num"], name)
                    icon = skill.get("icon")
                    if isinstance(icon, str) and is_atlas_raster_reference(icon, region):
                        icons.setdefault(skill["num"], icon)
        fields["skills"] = tuple(by_slot[slot] for slot in sorted(by_slot))
    servant = _servant.validate_python(fields)
    extra = row.get("extraAssets")
    assets = [
        ArtworkReference("skillIcon", "ascension-1", str(slot), url) for slot, url in icons.items()
    ]
    if isinstance(extra, dict):
        for family in ARTWORK_FAMILIES:
            groups = extra.get(family)
            if isinstance(groups, dict):
                # Story and other internal buckets are outside the public gallery.
                assets.extend(_variants(family, groups, region))
    return servant, tuple(assets)


class ArtworkCatalog:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            yield db

    def install(
        self,
        release: GalleryRelease,
        records: Iterable[tuple[GalleryServant, tuple[ArtworkReference, ...]]],
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            for statement in _DDL:
                db.execute(statement)
            for table in ("artwork_reference", "artwork_servant", "artwork_release"):
                db.execute(f"DELETE FROM {table} WHERE region = ?", (release.region,))
            db.execute(
                "INSERT INTO artwork_release VALUES (?, ?, ?, ?, ?, ?)",
                (
                    release.region,
                    release.revision,
                    release.source,
                    release.source_bytes,
                    release.complete,
                    release.skipped,
                ),
            )
            for servant, assets in records:
                if servant.region != release.region:
                    raise ValueError("Gallery records must match the revision region.")
                db.execute(
                    "INSERT INTO artwork_servant VALUES (?, ?, ?, ?, ?)",
                    (
                        release.region,
                        servant.catalog_id,
                        servant.collection_number,
                        servant.name.casefold(),
                        json.dumps(asdict(servant), ensure_ascii=False),
                    ),
                )
                db.executemany(
                    "INSERT INTO artwork_reference VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        (release.region, servant.catalog_id, x.family, x.variant, x.part, x.url)
                        for x in assets
                    ),
                )

    @staticmethod
    def _release(db: sqlite3.Connection, region: Region) -> GalleryRelease | None:
        row = db.execute(
            """SELECT revision, source, source_bytes, complete, skipped
               FROM artwork_release WHERE region = ?""",
            (region,),
        ).fetchone()
        return GalleryRelease(region, row[0], row[1], row[2], bool(row[3]), row[4]) if row else None

    def page(
        self,
        region: Region,
        query: str,
        offset: int,
        limit: int,
        *,
        filters: GalleryFilters = GalleryFilters(),
    ) -> GalleryPage:
        if not self.path.is_file():
            return GalleryPage(None)
        with self._read() as db:
            release = self._release(db, region)
            order = {
                "number": "collection_number, catalog_id",
                "name": "search_name, collection_number, catalog_id",
                "rarity": "json_extract(body, '$.rarity') DESC, collection_number, catalog_id",
            }[filters.sort]
            terms = ["region = ?", "instr(search_name, ?)"]
            values: list[str | int] = [region, query.strip().casefold()]
            if filters.class_name:
                terms.append("lower(json_extract(body, '$.class_name')) = ?")
                values.append(filters.class_name.lower())
            if filters.rarity is not None:
                terms.append("json_extract(body, '$.rarity') = ?")
                values.append(filters.rarity)
            if filters.ownership != "all":
                operator = "IN" if filters.ownership == "owned" else "NOT IN"
                terms.append(f"catalog_id {operator} (SELECT value FROM json_each(?))")
                values.append(json.dumps(filters.owned))
            where = " AND ".join(terms)
            classes = tuple(
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT json_extract(body, '$.class_name') AS class_name "
                    "FROM artwork_servant WHERE region = ? ORDER BY class_name",
                    (region,),
                )
            )
            total = db.execute(
                f"SELECT COUNT(*) FROM artwork_servant WHERE {where}",
                values,
            ).fetchone()[0]
            rows = db.execute(
                f"SELECT body FROM artwork_servant WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*values, limit, offset),
            )
            items = tuple(replace(_servant.validate_json(row[0]), facts=None) for row in rows)
            return GalleryPage(release, items, total, classes=classes)

    def record(self, region: Region, catalog_id: int, *, spoilers: bool) -> GalleryRecord:
        if not self.path.is_file():
            raise NotFound("Install the regional artwork catalog first.")
        with self._read() as db:
            release = self._release(db, region)
            row = db.execute(
                "SELECT body FROM artwork_servant WHERE region = ? AND catalog_id = ?",
                (region, catalog_id),
            ).fetchone()
            if release is None or row is None:
                raise NotFound("This Servant is absent from the regional artwork catalog.")
            assets = db.execute(
                """SELECT family, variant, part, url FROM artwork_reference
                   WHERE region = ? AND catalog_id = ?
                     AND (? OR variant = 'ascension-1' OR (? AND variant LIKE 'ascension-%'))
                   ORDER BY variant, family, part""",
                (region, catalog_id, spoilers, region == Region.NA),
            )
            return GalleryRecord(
                release,
                _servant.validate_json(row[0]),
                tuple(ArtworkReference(*asset) for asset in assets),
            )

    def coverage(self, region: Region) -> dict[str, object]:
        with self._read() as db:
            families = db.execute(
                """SELECT family, COUNT(*), COUNT(DISTINCT catalog_id), COUNT(DISTINCT url)
                   FROM artwork_reference WHERE region = ? GROUP BY family""",
                (region,),
            )
            return {
                family: {"references": count, "servants": servants, "unique_urls": unique}
                for family, count, servants, unique in families
            }
