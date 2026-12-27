# Narration voices

PATH reads lessons and slide decks aloud. Every deck is voiced **once**, when it is built, and the audio is kept with the deck: playing it again, exporting it as a ZIP and watching it offline never cost anything.

## Choosing a voice

| | Piper (default) | Premium voice through OpenRouter | ElevenLabs, your own key |
|---|---|---|---|
| Sounds like | A clear, steady synthetic voice | A natural, studio-quality voice (ElevenLabs and others) | The same family of voices, from your own account |
| Cost | Free | About $0.04 (Kokoro) to $0.40 (ElevenLabs Flash v2.5) for a 12-minute deck, shown beside each voice | Billed to your ElevenLabs plan (about 10,000 characters a deck) |
| Needs | Nothing: works offline on any machine, no GPU | An OpenRouter key | An ElevenLabs key |
| What leaves your machine | **Nothing** | The text of each narrated slide, to OpenRouter and the company that runs the voice model, only by routes that keep no copy and may not train on it | The text of each narrated slide, to ElevenLabs (their retention terms apply; PATH cannot require zero retention on a direct account) |

The installer asks once (question 4). Change it any time in **Admin → Model Router → Narration**. The premium voice is **off until you choose it**; Piper is always the voice of last resort.

## Piper voices

Admin → Narration lists a short, checked set of Piper voices (English, German, Spanish, French, Italian, Portuguese), each with its licence and size. **Download** fetches the voice and verifies it against a pinned SHA-256 (`install/voices.sha256`, generated from `backend/app/piper_voices.py`); a file that does not match is deleted, never used.

- **Default: `en_GB-cori-medium`** (CC BY 4.0, so it may be used commercially). `en_GB-alan-medium`, the previous default, is *All rights reserved, not licensed for commercial use*: it stays in the list with a warning, and an existing install that chose it keeps it.
- **Pace** is the slider under the list (**Faster** on the left, **Slower** on the right; lower numbers are faster; default 0.80). It is a Piper setting, separate from the playback speed chosen when a deck is built.
- **Hear this voice** plays at the pace shown on the slider right now, saved or not, so you can try a faster or slower pace before committing it. Reloading the page without saving restores the saved pace.
- A voice you copy into `backend/voices/` yourself (`NAME.onnx` and `NAME.onnx.json`) is used as it is; only the listed voices are ever downloaded.
- On **server installs** `PIPER_AUTO_DOWNLOAD=false`: a server fetches nothing at run time, so a voice must be downloaded from Admin (or by `./deps.sh`) before it can be used.

## The premium voice

1. **OpenRouter:** needs the AI provider set to OpenRouter (so the key is the one under *OpenRouter / OpenAI-compatible*). Pick a model (cheapest first; only models with a zero-retention route are listed, with the price per 1,000 characters), then a voice, then **Hear a sample** (costs a fraction of a cent). The **Sample pace** menu (0.75x to 1.5x, default 1.0x natural) speeds up or slows down that sample only; it is not saved, and a deck's speed is chosen when you build it (Learn mode). Pressing the button again after changing the pace stops the old clip and plays the new one. Each press is one billed request at any pace.
2. **ElevenLabs:** paste your key (write-only: it is never shown again), save, **Load my voices**, pick a model and voice.
3. Set the **daily cap** (US$, default 2.00). It is separate from the AI budgets. When the day's spending would pass it, Piper speaks the rest of the deck.

### Choosing among hundreds of voices

OpenRouter offers dozens of voice models and nearly two thousand voices, so the picker narrows them down:

- **Best value** and **Best quality** badges mark two models in the model list, with the price per 1,000 characters and per typical deck (10,000 characters). These two are **provisional**: PATH has not heard them itself. They come from a public blind-listening leaderboard (the Artificial Analysis voice arena), restricted to the models that have a zero-retention route, and the hover text and the line under the picker give the source and the date read. They stay provisional until a person listens; use **Hear a sample** on any voice.
- **Recommended** is a short list of voices for the chosen model, shown above the full list.
- **Gender**, **Accent** (only the accents that exist for that model, with counts) and, for multilingual models, **Language** (English by default) filter the list. The line "Showing N of M voices" updates as you go. Nothing you filter by is saved.
- **Show voices without labels:** OpenRouter's data only names the voices; it says nothing about gender or accent. PATH fills that in from two places only: what the vendor writes into its own voice ids (Kokoro's `bf_` is a British woman; Microsoft's `en-GB-` is British English; MiniMax's `…_Man`), and labels the vendor itself publishes (ElevenLabs, Deepgram, Microsoft, Qwen). Where neither says, the voice is **Not labelled**, and **PATH never guesses a gender from a first name**. If a model has some labelled voices, the unlabelled ones are hidden behind this switch; they are all still selectable. For a model with no labels at all (for example Gemini or Inworld), every voice is shown.
- With your own **ElevenLabs** key the labels come straight from ElevenLabs for every voice in your account.

The data lives in `backend/app/providers/model_recommendations.toml` (picks, `[[picks.openrouter.speech]]`) and `backend/app/voice_traits.toml` (published labels, each with its source and the date it was read).

Every OpenRouter request carries `provider: {zdr: true, data_collection: "deny"}`. If OpenRouter has no such route, the segment is spoken by Piper.

### When the premium voice cannot speak

## Choosing the voice when building decks (Learn mode)
**Learn → Presentations → Voice** opens on **Settings default (<voice>)**, the voice chosen here. A deck built with it uses whatever is set in Admin → Narration at the time of the build, so a change here applies to the next build. The list also offers:
- every Piper voice **installed** on the server (the one chosen here first); installing more stays an admin action on this page;
- each premium voice that is **ready** (key, model and voice set; for OpenRouter, the AI provider on OpenRouter), whether or not it is the active lane, labelled with its voice and vendor, e.g. *george (ElevenLabs, premium)*. The model and voice always come from this page: a learner chooses the vendor, never a billed voice id;
- cloned XTTS voices, as before.

**Every user who can build decks can use the premium voice** (ADR-0042), not only admins. The daily cap bounds the spend: when it is reached, Piper speaks the rest of the deck. To keep the premium voice for admins only, set the cap to what you are willing to spend, or leave the premium voice unset. A user's pick is remembered for their account; a pick that stops being offered (a voice removed, a key cleared) falls back to the Settings default. The build accepts only a voice in that list (anything else is refused with 422). The upgrade that brought this list reset everyone's saved pick once, so all users start on the Settings default.

A deck always builds. Per segment, Piper speaks instead when there is no key, no network, a timeout (45 s), an error, a model with no zero-retention route, or the cap. Three failures in a row, a refused key or a reached cap stop the premium voice for the rest of that build. The build log says why, and the deck's audio manifest (`audio_meta.json`) records how many segments fell back (`premium.fallbacks`) and the reason.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The deck sounds like Piper although a premium voice is on | Open the build log: `no openrouter key is set`, `the daily premium-voice cap … is reached`, `no zero-retention route` or a network error says why. Fix it and rebuild the deck. |
| "The AI provider is not set to OpenRouter" | The OpenRouter voice uses the OpenRouter key; choose the OpenRouter service under *OpenRouter / OpenAI-compatible*. |
| "The key was refused (HTTP 401)" | Check the key and that the account has credit. |
| A Piper voice shows no radio button | It is not downloaded yet: press **Download**. |
| `Piper voice … was downloaded but … does not match its pinned checksum` | The download was damaged or changed upstream; it was removed. Retry; if it persists, the list needs updating (report it). |
| Narration is silent or missing | `ffmpeg`/`ffprobe` must be installed (`./deps.sh` does it). |

## XTTS and Polly

Still available under Admin → Narration as advanced options (XTTS needs its own GPU service; its model weights are licensed for non-commercial use only; Polly is billed per character). The installer no longer offers them (ADR-0017).
