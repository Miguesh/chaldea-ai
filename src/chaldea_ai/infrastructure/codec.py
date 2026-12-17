import json

from pydantic import TypeAdapter, ValidationError

from chaldea_ai.application.contracts import (
    EXPORT_VERSION,
    AccountExport,
    ApplicationError,
)

_backup = TypeAdapter(AccountExport)


def encode_backup(backup: AccountExport) -> bytes:
    return _backup.dump_json(backup, indent=2, ensure_ascii=True) + b"\n"


def decode_backup(content: bytes) -> AccountExport:
    # Route on the version before validating the version-specific structure.
    try:
        header = json.loads(content)
    except (ValueError, UnicodeError) as exc:
        raise ApplicationError("The account backup is not valid JSON.") from exc
    if not isinstance(header, dict):
        raise ApplicationError("The account backup must be a JSON object.")
    version = header.get("schema_version")
    if type(version) is not int or version != EXPORT_VERSION:
        raise ApplicationError(f"Expected account export schema version {EXPORT_VERSION}.")
    try:
        return _backup.validate_json(content, strict=True)
    except ValidationError as exc:
        raise ApplicationError("The account backup contains invalid or inconsistent data.") from exc
