# Development setup

Use uv and CPython 3.12 on Windows, macOS, or Linux. CI targets Windows and Linux. Install dependencies exactly as resolved in `uv.lock`.

```console
uv python install 3.12
uv sync --locked
uv run chaldea doctor
uv run chaldea db init
```

The repository README shows the complete account flow. Use `uv run python -m chaldea_ai` if the generated entry-point launcher is blocked. Set `CHALDEA_DB` in the shell or pass `--db PATH` to select a SQLite file. The default is relative to the working directory. The CLI reads its process environment, so copying `.env.example` serves as a settings reference.

`db init` creates parent directories and applies outstanding migrations. It is safe to rerun. A database created by another application or a newer schema is rejected. Before upgrading a real account, export it to a private destination or copy the SQLite file with all application connections closed. To restore an exported account, initialize the destination and run `account restore PATH`.

Use `create_runtime(Path("development.sqlite3"))` from `chaldea_ai.bootstrap` to call the same service programmatically. Initialize `runtime.database` and use `runtime.accounts`. For tests, construct a fresh database under pytest's `tmp_path`.

The video proof of concept uses FFmpeg and Tesseract with English trained data. Install them separately and make their executables visible on PATH to use `scan capture` or `scan evaluate`. The account, strategy and test workflows have no OCR binary dependency. Live Atlas synchronization needs an internet connection. The optional Ollama adapter uses a model already installed on the local Ollama service. [Tesseract installation](https://tesseract-ocr.github.io/tessdoc/Installation.html)
