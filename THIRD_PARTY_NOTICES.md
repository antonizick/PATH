# Third-party notices

PATH is licensed under **AGPL-3.0-or-later** (see `LICENSE` and `NOTICE`). This file lists the direct dependencies, how each is licensed, and the components that need a note. Audited 2026-12-22 14:35 CST from installed package metadata (`importlib.metadata` for Python, `package.json` for npm); transitive dependencies are not listed, and a re-audit is part of the release phase.

PATH only **links to or downloads** these components; none of the voice models, model weights or browsers below is vendored in this repository.

## Components that need a note

| Component | Licence | Note |
|---|---|---|
| `piper-tts` (backend, bundled TTS engine) | GPL-3.0-or-later | GPLv3 is compatible with AGPLv3 (GPLv3 section 13 allows combining). Running it as a local subprocess/library inside PATH is fine; distributing PATH together with it stays under AGPL terms. |
| `fpdf2` (PDF export) | LGPL-3.0-only | Used unmodified as a library; LGPLv3 combines with AGPLv3. Users may replace it with their own build. |
| `frozendict` (transitive of `genanki`, Phase 14) | LGPL-3.0-only | Used unmodified as a library; LGPLv3 combines with AGPLv3. |
| `psycopg2-binary` (PostgreSQL driver) | LGPL with exceptions | Used unmodified as a library. |
| Piper voice models (downloaded by `./deps.sh` / `./setup`, checksum-verified) | **Per voice** | Not vendored. Each voice has its own `MODEL_CARD` in <https://huggingface.co/rhasspy/piper-voices>. The offered set (`backend/app/piper_voices.py`, licences read from each MODEL_CARD on 2026-12-22): **`en_GB-cori-medium` (the default), `en_GB-alba-medium`, `fr_FR-siwis-medium`: CC BY 4.0** (credit: the Hi-Fi TTS dataset, NVIDIA, reader Cori Samuel; the Alba and SIWIS corpora; voices trained and published by the Piper project); **`de_DE-thorsten-medium`, `es_ES-davefx-medium`, `it_IT-paola-medium`, `pt_BR-faber-medium`: CC0**; **`en_GB-alan-medium`: "All rights reserved, not licensed for commercial use" (Copyright 2022 Mycroft AI)**, listed with a warning, personal and non-commercial use only. Voices with unstated or restricted licences (`amy`, `jenny_dioco`, `lessac`, `ryan`, `hfc_*`) are not offered. |
| Demo course sources (`install/demo/sources/`) | Public domain | Excerpts from Hermann Ebbinghaus, *Memory* (1885; Ruger & Bussenius translation, 1913; transcription from *Classics in the History of Psychology*, York University) and William James, *Talks to Teachers on Psychology* (1899) and *The Principles of Psychology* (1890) (texts from Project Gutenberg with its header, footer and licence removed). The demo deck's narration is generated at install time with the CC BY 4.0 voice `en_GB-cori-medium` (credit above). Details: `install/demo/NOTICE.md`. |
| XTTS-v2 weights (optional `xtts` compose service, `gpu` profile) | Coqui Public Model License (CPML, non-commercial) | Never vendored or downloaded by default. Opt-in only; the licence must be shown to the user before use. |
| Playwright's Chromium (video export) | Chromium: BSD-3-Clause plus its bundled components' licences | Downloaded by `playwright install chromium` into the venv; not vendored. |
| uv (Astral; installed by `deps.sh`) | MIT OR Apache-2.0 | Pinned release binary (checksum-verified) installed to `~/.local/bin`; used to create the venv and install the locked packages. Not redistributed by PATH. |
| Docker Engine and Compose, Node.js, NodeSource packages (installed by `deps.sh`) | Apache-2.0 (Docker, Compose), MIT (Node.js) | Installed from the vendors' package repositories by the user's package manager; not shipped by PATH. |
| `@fontsource/jetbrains-mono` (frontend font) | OFL-1.1 (SIL Open Font License) | Font files keep their licence; they are not sold on their own. |
| `dompurify` | MPL-2.0 **or** Apache-2.0 | PATH uses it under Apache-2.0. |
| `qrcode` | BSD (its metadata also carries a stray "Other/Proprietary" classifier; the project's own licence text is BSD) | Verify at release time. |
| `ffmpeg` (host binary, video/audio muxing) | LGPL-2.1+ or GPL-2+ depending on the build | A host dependency installed by the user's package manager, not shipped by PATH. |
| `axe-core` (development only, `frontend/package.json` `devDependencies`) | MPL-2.0 | Accessibility rules engine run by `backend/tests/test_a11y.py` against the built frontend. Used unmodified, not installed in production and not redistributed. |
| `pytest`, `ruff`, `@types/node` (development only, `requirements-dev.txt` / `devDependencies`) | MIT | Test and lint tooling; not installed in production and not redistributed. |

## Python (`backend/requirements.txt`)

| Package | Version | Licence |
|---|---|---|
| fastapi | 0.115.6 | MIT |
| uvicorn | 0.34.0 | BSD-3-Clause |
| sqlmodel | 0.0.22 | MIT |
| psycopg2-binary | 2.9.10 | LGPL with exceptions |
| alembic | 1.20.1 | MIT (pulls in mako 1.4.3, MIT, and markupsafe 3.0.4, BSD-3-Clause) |
| pydantic-settings | 2.7.1 | MIT |
| python-jose | 3.3.0 | MIT |
| passlib | 1.7.4 | BSD |
| bcrypt | 4.2.1 | Apache-2.0 |
| httpx | 0.28.1 | BSD-3-Clause |
| python-multipart | 0.0.20 | Apache-2.0 |
| email-validator | 2.2.0 | Unlicense |
| pyotp | 2.9.0 | MIT |
| qrcode | 8.0 | BSD |
| pypdf | 6.13.3 | BSD-3-Clause |
| python-docx | 1.2.0 | MIT |
| python-pptx | 1.0.2 | MIT |
| openpyxl | 3.1.5 | MIT |
| trafilatura | 2.1.0 | Apache-2.0 |
| lancedb | 0.33.0 | Apache-2.0 |
| ddgs | 9.14.4 | MIT |
| fpdf2 | 2.8.7 | LGPL-3.0-only |
| genanki | 0.13.1 (Phase 14, Anki export) | MIT |
| ↳ chevron 0.14.0 | transitive | MIT |
| ↳ cached-property 2.0.1 | transitive | BSD-3-Clause |
| ↳ frozendict 2.5.1 | transitive | LGPL-3.0-only (see above) |
| boto3 | 1.35.99 | Apache-2.0 |
| fastembed | 0.10.0 (Phase 04, built-in CPU embedder) | Apache-2.0 |
| ↳ huggingface-hub 2.8.0, hf-xet 1.8.2, tokenizers 0.23.3, requests 2.34.2 | transitive | Apache-2.0 |
| ↳ loguru 0.8.0, mmh3 5.3.2, py-rust-stemmers 0.1.8, filelock 4.7.0, truststore 0.10.5 | transitive | MIT |
| ↳ fsspec 2026.9.0, httpx2 2.18.1, httpcore2 2.18.1 | transitive | BSD-3-Clause |
| piper-tts | 1.9.2 installed (`>=1.4.2` required) | GPL-3.0-or-later |
| Pillow | 12.2.0 | MIT-CMU (HPND-style) |
| playwright | 1.49.0 | Apache-2.0 |

## JavaScript (`frontend/package.json`)

| Package | Version | Licence |
|---|---|---|
| @fontsource/jetbrains-mono | 5.3.0 | OFL-1.1 |
| chart.js | 4.5.1 | MIT |
| dompurify | 3.4.12 | MPL-2.0 OR Apache-2.0 |
| katex | 0.17.0 | MIT |
| marked | 15.0.12 | MIT |
| @sveltejs/adapter-node | 5.5.4 | MIT |
| @sveltejs/kit | 2.65.0 | MIT |
| @sveltejs/vite-plugin-svelte | 4.0.4 | MIT |
| svelte | 5.56.3 | MIT |
| svelte-check | 4.6.0 | MIT |
| typescript | 5.9.3 | Apache-2.0 |
| vite | 5.4.21 | MIT |

## Icons in generated slide decks
`backend/app/deck_icons.json` holds 221 line icons from **Lucide** (`lucide-static` 1.96.0, https://lucide.dev), ISC License, Copyright (c) 2026 Lucide Icons and Contributors; the icons Lucide derives from **Feather** are also under the MIT License, Copyright (c) 2013-present Cole Bemis. Both licence texts, with the list of Feather-derived icons, are in `backend/app/deck_icons.LICENSE`. The icons are drawn inline in decks (they travel with the exported ZIP and video); the subset is regenerated by `backend/scripts/build_deck_icons.py`. Both licences are permissive and compatible with AGPL-3.0-or-later.

## Pictures in generated slide decks
Decks may include photographs found at build time on **Wikimedia Commons** and through **Openverse**. They are third-party works under CC0, the Public Domain Mark, CC BY or CC BY-SA only (other licences are rejected); each picture is credited on its slide (creator and licence) and listed with its title, creator, licence, version and source page in the deck's `images/credits.json`, which travels with the exported ZIP. Two-tone backdrops are adaptations of the original (CC BY-SA adaptations stay under CC BY-SA). PATH is not affiliated with either service; their API terms apply: [Wikimedia API usage](https://www.mediawiki.org/wiki/API:Etiquette) (descriptive User-Agent, serial requests) and [Openverse API terms](https://docs.openverse.org/api/reference/terms_of_service.html). PATH ships no photographs itself.

## Container images

`postgres:16-alpine` (PostgreSQL licence), `python:3.11-slim` (PSF and Debian licences) and `node:22-slim` (frontend build). Images are pulled at build time, not redistributed.

## AGPL compatibility summary

Every direct dependency is permissive (MIT, BSD, Apache-2.0, Unlicense, MIT-CMU, OFL-1.1, MPL-2.0 or Apache-2.0) or a GPL/LGPL licence that AGPL-3.0 can combine with. The non-commercial items (XTTS-v2 weights, the optional `en_GB-alan-medium` voice) are data/model files that are downloaded, not part of the program, and are isolated and flagged above.
