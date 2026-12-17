import json
from http.client import HTTPConnection, HTTPException

from pydantic import BaseModel, ConfigDict, ValidationError

from chaldea_ai.application.contracts import ApplicationError


class _Order(BaseModel):
    model_config = ConfigDict(strict=True)
    order: list[str]


class OllamaExplanation:
    """An explicit opt-in adapter for a model hosted on loopback."""

    def __init__(self, model: str) -> None:
        if not model.strip() or model.endswith(":cloud") or "-cloud" in model:
            raise ApplicationError("Choose an installed local Ollama model.")
        self._model = model

    def order(self, facts: dict[str, str]) -> tuple[str, ...]:
        request = json.dumps(
            {
                "model": self._model,
                "stream": False,
                "format": _Order.model_json_schema(),
                "messages": [
                    {
                        "role": "system",
                        "content": "Order the evidence for an explanation. Return every ID once.",
                    },
                    {"role": "user", "content": json.dumps(facts)},
                ],
            }
        )
        conn = HTTPConnection("127.0.0.1", 11434, timeout=25)
        try:
            conn.request(
                "POST", "/api/chat", body=request, headers={"Content-Type": "application/json"}
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ApplicationError(
                    f"The local Ollama endpoint returned HTTP {response.status}."
                )
            payload = json.loads(response.read(128_000))
            order = _Order.model_validate_json(payload["message"]["content"])
        except (OSError, HTTPException, ValueError, TypeError, KeyError, ValidationError) as exc:
            raise ApplicationError(
                "The local Ollama model did not return a valid explanation order."
            ) from exc
        finally:
            conn.close()
        return tuple(order.order)
