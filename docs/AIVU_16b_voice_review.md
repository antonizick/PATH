# Phase 16b voice review (for Nick)

Proposed 2026-12-23. These picks are **provisional**: chosen from a public blind-listening leaderboard and price, never heard by PATH. Please listen and confirm or swap them; your answer is recorded in ADR-0041.

**Evidence:** Artificial Analysis "Provider Voice Arena Leaderboard", https://artificialanalysis.ai/text-to-speech/leaderboard, read 2026-12-23 (113 models; Elo from blind listener votes, about ±10 to ±20). Caveat: it ranks each provider's own voices; the Hugging Face TTS Arena page returned no data, so there is no second board.

## Proposed models (only models OpenRouter offers with a zero-retention route)

| Pick | Model | Elo (rank) | Price per 1k chars | Per 10,000-char deck |
|---|---|---|---|---|
| **Best value** | `mistralai/voxtral-mini-tts-3-1` | 1344 (4) | US$0.013 | about US$0.13 |
| **Best quality** | `elevenlabs/eleven-v4-turbo` | 1347 (2) | US$0.04 | about US$0.40 |

Reference points: Kokoro (the cheap baseline) Elo 1060 at about US$0.04 a deck; ElevenLabs v4 Elo 1345 at about US$0.80 a deck (same quality as the Turbo, twice the price); Speechify Simba 3.5 Elo 1300 at US$0.15 a deck; the Elo leader, Qwen-Audio-3.1-TTS-Plus (1365), has no zero-retention route on OpenRouter, so it is not offered.

## Recommended voices

| Model | Voice | Gender / accent (source) |
|---|---|---|
| Voxtral 3.1 | `en_paul_neutral`, `en_paul_confident` | gender not published by Mistral; English |
| Voxtral 3.1 | `gb_oliver_neutral`, `gb_jane_neutral` | gender not published; British (country code in the id) |
| ElevenLabs v4 Turbo | `alice` | female, British (ElevenLabs label; "educator") |
| ElevenLabs v4 Turbo | `george` | male, British ("storyteller") |
| ElevenLabs v4 Turbo | `matilda` | female, American ("informative, educational") |
| ElevenLabs v4 Turbo | `daniel` | male, British ("broadcaster", educational) |
| ElevenLabs v4 Turbo | `bella` | female, American ("professional", educational) |
| ElevenLabs v4 Turbo | `eric` | male, American ("smooth, trustworthy") |

The Voxtral shortlist cannot promise a gender mix because Mistral does not publish genders and PATH does not guess them from first names: listen and tell me which are which, and I will record them.

## How to listen
- **In PATH (needs an OpenRouter key; capped, a fraction of a cent each):** Admin → Model Router → Narration → Premium voice through OpenRouter → pick the model → **Hear a sample**.
- **Without a key:** ElevenLabs' public voice library (elevenlabs.io/app/voice-library) for the six ElevenLabs voices; Mistral's Voxtral TTS page for the Voxtral voices.

## What I need from you
Confirm both models and each shortlist, or name swaps (any model in Admin's list, any voice). ElevenLabs states that its default voices expire on 2026-12-31 (docs/capabilities/voices), so the six premade names may stop working eight days from now; worth a re-check then.
