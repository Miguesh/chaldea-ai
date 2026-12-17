# Third-party notices

The [MIT project license](LICENSE) covers original CHALDE.AI code and documentation by Miguesh. Third-party software, fonts, game data, artwork, model weights and user material retain their own terms.

## Built frontend

- React, React DOM and Scheduler use MIT. Their installed versions include the same [copyright and license notice](frontend/public/licenses/react.txt).
- Manrope and Cormorant Garamond use SIL OFL 1.1. Their notices are included beside the frontend sources. [Manrope](frontend/public/licenses/manrope.txt) · [Cormorant Garamond](frontend/public/licenses/cormorant-garamond.txt).

Vite copies these notices into `dist/licenses/`. The local console serves them at `/licenses/react.txt`, `/licenses/manrope.txt` and `/licenses/cormorant-garamond.txt`.

## Local builds and external components

- `uv.lock` and `frontend/package-lock.json` track dependency versions. Python distributions retain their respective notices, including Certifi under MPL-2.0 and Pillow under MIT-CMU. The exact wheels and the base image should be inventoried before distributing a compiled application or container image. [Certifi](https://github.com/certifi/python-certifi) · [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE).
- The console Dockerfile installs Debian's FFmpeg for local video analysis. Source and Dockerfiles can be built locally. A distributed container binary would also need to meet the terms for the FFmpeg package it contains. [Debian FFmpeg package copyright](https://metadata.ftp-master.debian.org/changelogs/main/f/ffmpeg/ffmpeg_5.1.9-0%2Bdeb12u1_copyright).
- The optional Atlas API is a service accessed over HTTP. Its code license and the rights to the game data returned by the service are separate. The source distribution contains the data adapters and synthetic demo. Users install Atlas releases and the applicable local quest data on their own device. [Atlas Academy API](https://api.atlasacademy.io/docs) · [Atlas Academy API source](https://github.com/atlasacademy/fgo-game-data-api).
- Ollama is an optional external runtime. The upstream Qwen3-VL-8B-Instruct model is Apache-2.0. The rights and terms of any separately installed checkpoint or service apply to that installation. [Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) · [Qwen3-VL](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct).
- Fate/Grand Order names, trademarks and materials belong to their respective rights holders. The demo uses an original encounter and synthetic roster. [Official fan-work guidelines](https://www.fate-go.jp/guidelines/).
