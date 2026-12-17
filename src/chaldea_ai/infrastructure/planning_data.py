import hashlib
import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from chaldea_ai.application.contracts import ApplicationError
from chaldea_ai.application.guidance import GuidanceRequest
from chaldea_ai.application.planning import InputScope, PlanningData
from chaldea_ai.application.verified_planning import VerifiedScenario
from chaldea_ai.domain.battle import Build, NPOutcome, Scenario, Wave
from chaldea_ai.domain.catalog import Region
from chaldea_ai.domain.progression import DropSample, FarmingQuest, Material, Upgrade
from chaldea_ai.infrastructure.synthetic import DEMO_SERVANT_ID, DEMO_SNAPSHOT_ID

_data = TypeAdapter(PlanningData)
_verified = TypeAdapter(VerifiedScenario)
_guidance = TypeAdapter(GuidanceRequest)
_source = "synthetic:chaldea-planning-v1"


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ApplicationError("Planning input contains a duplicate JSON field.")
    return result


def _check_fields(raw: object, decoded: object) -> None:
    if isinstance(raw, dict) and isinstance(decoded, dict):
        if raw.keys() - decoded.keys():
            raise ApplicationError("Planning input contains an unrecognized JSON field.")
        for key, value in raw.items():
            _check_fields(value, decoded[key])
    elif isinstance(raw, list) and isinstance(decoded, list):
        for raw_item, decoded_item in zip(raw, decoded, strict=True):
            _check_fields(raw_item, decoded_item)


def _decode[T](content: bytes, adapter: TypeAdapter[T], *, exact_fields: bool = False) -> T:
    if len(content) > 8_000_000:
        raise ApplicationError("Planning input exceeds the supported file size.")
    try:
        value = adapter.validate_json(content, strict=True)
    except ValidationError as exc:
        issues = exc.errors(include_input=False, include_context=False, include_url=False)
        fields = ", ".join(".".join(map(str, item["loc"])) or "document" for item in issues[:5])
        raise ApplicationError(f"Invalid planning data at {fields}.") from exc
    if exact_fields:
        _check_fields(
            json.loads(content, object_pairs_hook=_unique_keys),
            adapter.dump_python(value, mode="json"),
        )
    return value


def _read[T](path: Path, adapter: TypeAdapter[T], *, exact_fields: bool = False) -> tuple[T, str]:
    with path.open("rb") as file:
        content = file.read(8_000_001)
    value = _decode(content, adapter, exact_fields=exact_fields)
    return value, hashlib.sha256(content).hexdigest()


def read_data(path: Path) -> tuple[PlanningData, str]:
    return _read(path, _data)


def read_verified_scenario(path: Path) -> tuple[VerifiedScenario, str]:
    return _read(path, _verified, exact_fields=True)


def decode_verified_scenario(content: bytes) -> VerifiedScenario:
    return _decode(content, _verified, exact_fields=True)


def read_guidance_request(path: Path) -> tuple[GuidanceRequest, str]:
    return _read(path, _guidance, exact_fields=True)


def demo_planning_data() -> PlanningData:
    servant = Build(
        DEMO_SERVANT_ID,
        30,
        1,
        cost=10,
        initial_charge=100,
        charge_skill=30,
        outcomes=(NPOutcome(1, (100, 100), 100), NPOutcome(2, (110,), 70), NPOutcome(3, (125,), 0)),
    )
    waves = (Wave((90, 90)), Wave((100,)), Wave((120,)))
    quest = FarmingQuest(
        "demo-field",
        "Synthetic training field",
        12,
        (DropSample("demo-stone", 30, 15, 18, _source), DropSample("demo-seed", 30, 6, 8, _source)),
    )
    return PlanningData(
        1,
        Region.NA,
        DEMO_SNAPSHOT_ID,
        _source,
        InputScope.SYNTHETIC,
        upgrades=(
            Upgrade(DEMO_SERVANT_ID, "level", 30, (Material("demo-stone", 2),), _source),
            Upgrade(
                DEMO_SERVANT_ID,
                "level",
                31,
                (Material("demo-stone", 1), Material("demo-seed", 1)),
                _source,
            ),
        ),
        farming=(quest,),
        scenarios=(Scenario(quest.id, waves, 1, (servant,)),),
    )


def demo_data() -> bytes:
    return encode_data(demo_planning_data())


def encode_data(data: PlanningData) -> bytes:
    return _data.dump_json(data, indent=2, ensure_ascii=True) + b"\n"
