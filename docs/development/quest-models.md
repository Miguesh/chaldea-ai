# Quest models

Model analysis is optional. Select an Advanced Quest and open **Model analysis**
inside the simulation panel. The text model explains available mechanics and
chooses among deterministic simulator attempts. The app replays the chosen attempt
and labels it as a victory only when the simulator clears the scenario.

## Ollama

Install and start Ollama. Download the default model if it is missing.

```console
ollama pull qwen3-vl:8b-instruct
```

Copy `.env.example` to `.env` for Compose. Use these settings when Ollama runs
on the same host as Docker:

```dotenv
CHALDEA_MODEL_PROVIDER=ollama
CHALDEA_MODEL_URL=http://host.docker.internal:11434
CHALDEA_MODEL_NAME=qwen3-vl:8b-instruct
```

For a native installation, export the variables in the shell that starts the
server and use `http://127.0.0.1:11434`. In the panel, enter a different
installed model name and select **Test model** to use it for that quest.
Change the environment setting and recreate the container to change the default.
The connection test uses a fixture prompt. [Ollama API](https://docs.ollama.com/api).

## OpenAI-compatible providers

Choose `CHALDEA_MODEL_PROVIDER=openai`. Set `CHALDEA_MODEL_URL` to the provider's
base URL including its API prefix, commonly `/v1`. For a server on the Docker
host, an example is `http://host.docker.internal:1234/v1`. HTTPS providers use
their own base URL. Set `CHALDEA_MODEL_NAME` and, if the server requires it,
`CHALDEA_MODEL_API_KEY`. Keep keys in the server environment or ignored `.env`.

The adapter uses `chat/completions` and requires JSON object responses. Use
**Test model** before analyzing. A provider or model that cannot return the
expected JSON may fail the test. Ollama uses its native chat endpoint with a
schema. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

For an external API, explicitly confirm sending data in the panel. The request
contains a quest name, modeled enemy facts and a bounded summary of simulated
formations. It omits account identifiers, recordings, raw backups and API keys
from prompts. The key is used only in the provider request header. A locally
hosted gateway may itself forward requests if configured to do so.

Set `CHALDEA_MODEL_PROVIDER=disabled` to turn off model requests. Combat replay,
archives and deterministic planning continue to work.
