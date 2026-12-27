# PATH API Reference — User Management & Auth

## Authentication Flow

### Without MFA
1. `POST /api/auth/login` with email + password
2. Returns `access_token` immediately

### With MFA Enabled
1. `POST /api/auth/login` with email + password
2. Returns `mfa_required: true` + `temporary_token`
3. User enters 6-digit TOTP code
4. `POST /api/auth/mfa-verify` with `temporary_token` + `code`
5. Returns `access_token`

---

## Auth Endpoints

### Register
**POST** `/api/auth/register`
```json
{
  "email": "user@example.com",
  "password": "password123",
  "display_name": "John Doe"
}
```
**Returns:** `UserRead` (id, email, display_name, role, learning_profile, storage_quota_mb, mfa_enabled, is_active)

### Login
**POST** `/api/auth/login`
- Form data: `username` (email), `password`
- **Without MFA:** Returns `{ mfa_required: false, access_token, token_type }`
- **With MFA:** Returns `{ mfa_required: true, temporary_token }`

### Verify MFA (Login)
**POST** `/api/auth/mfa-verify`
```json
{
  "temporary_token": "...",
  "code": "123456"
}
```
**Returns:** `Token` (access_token, token_type)

### Get Current User
**GET** `/api/auth/me`
**Auth:** Required (Bearer token)
**Returns:** `UserRead`

### Request Password Reset
**POST** `/api/auth/password-reset-request`
```json
{
  "email": "user@example.com"
}
```
**Returns:** `{ message: "..." }`
- **Security note:** Always returns success message, even if email not found
- Token sent to console in Phase 0; Phase 1 will email it

### Confirm Password Reset
**POST** `/api/auth/password-reset-confirm`
```json
{
  "token": "reset-token-from-email",
  "new_password": "newpassword123"
}
```
**Returns:** `{ message: "..." }`

### Change Password (Authenticated)
**POST** `/api/auth/change-password`
**Auth:** Required
```json
{
  "current_password": "oldpassword",
  "new_password": "newpassword123"
}
```
**Returns:** `{ message: "..." }`

---

## User Endpoints

### Get Current User Profile
**GET** `/api/users/me`
**Auth:** Required
**Returns:** `UserRead`

### Update Learning Profile
**PUT** `/api/users/me/profile`
**Auth:** Required
```json
{
  "learning_profile": {
    "goals": ["GIAC certification"],
    "pace": "intensive",
    "modality": "video+text"
  }
}
```
**Returns:** `UserRead`

### Setup MFA (Google Authenticator)
**POST** `/api/users/me/mfa/setup`
**Auth:** Required
**Returns:**
```json
{
  "secret": "JBSWY3DPEBLW64TMMQ......",
  "qr_code": "data:image/png;base64,...",
  "manual_entry_key": "JBSWY3DPEBLW64TMMQ......"
}
```
- QR code can be scanned by Google Authenticator, Authy, Microsoft Authenticator, etc.
- Manual entry key is fallback for manual setup

### Verify MFA Setup
**POST** `/api/users/me/mfa/verify`
**Auth:** Required
```json
{
  "code": "123456"
}
```
**Returns:** `{ success: true }`
- User must have scanned the QR code before calling this
- Code is 6-digit TOTP from their authenticator app
- **No backup codes.** Recovery from a lost authenticator is administrative:
  `./manage.sh user clear-mfa <email>` (docs/history/DEPLOYMENT_PLAN §6.5)

### Disable MFA
**POST** `/api/users/me/mfa/disable`
**Auth:** Required
**Returns:** `{ message: "..." }`

---

## Admin Endpoints

**Note:** All admin endpoints require `role: admin`

### List Users (Paginated)
**GET** `/api/admin/users?skip=0&limit=100`
**Auth:** Required (Admin)
**Returns:** `List[UserAdmin]`
```json
{
  "id": 1,
  "email": "user@example.com",
  "display_name": "John Doe",
  "role": "user",
  "is_active": true,
  "storage_quota_mb": 1024,
  "mfa_enabled": false,
  "created_at": "2026-06-21T12:00:00Z",
  "updated_at": "2026-06-21T12:00:00Z"
}
```

### Create User (Admin)
**POST** `/api/admin/users`
**Auth:** Required (Admin)
```json
{
  "email": "newuser@example.com",
  "display_name": "New User",
  "role": "user",
  "temporary_password": "temp123"
}
```
**Returns:** `UserAdmin`
- If `temporary_password` is empty, user must reset via password-reset flow
- The email is stored in lower case; an invalid one returns 422, one already used (any case) 409

### Get User Details
**GET** `/api/admin/users/{user_id}`
**Auth:** Required (Admin)
**Returns:** `UserAdmin`

### Update User
**PUT** `/api/admin/users/{user_id}`
**Auth:** Required (Admin)
```json
{
  "display_name": "Updated Name",
  "role": "admin",
  "storage_quota_mb": 2048,
  "is_active": true
}
```
**Returns:** `UserAdmin`

### Change a User's Email
**PUT** `/api/admin/users/{user_id}/email`
**Auth:** Required (Admin)
```json
{ "email": "New.Address@example.com" }
```
**Returns:**
```json
{
  "user": { "...": "UserAdmin, email now new.address@example.com" },
  "changed": true,
  "self_changed": false,
  "contact_note": null
}
```
- The address is trimmed, lower-cased and shape-checked: **422** with a plain `detail` string if invalid; **409** `That email is already used by another account` if any other account has it (any case); **404** if the user does not exist.
- The same address again is a no-op (`changed: false`).
- Sign-in tokens carry the email, so every token of that user stops working (401); they sign in with the new address. `self_changed: true` means the caller changed their own address and must sign in again.
- `contact_note` is set when the old address was the fallback admin contact (`ADMIN_EMAIL`, used while `admin_contact_email` is blank).
- Logged as activity `update_user_email` with `extra_data.old_email` / `new_email`.
- Command-line equivalent: `./manage.sh user change-email OLD NEW`.

### Delete User (Soft Delete)
**DELETE** `/api/admin/users/{user_id}`
**Auth:** Required (Admin)
**Status Code:** 204 (No Content)
- User is deactivated, not removed from database
- Account data preserved for audit/recovery

---

## Model Router Config (Admin)

### Get Model Router Config
**GET** `/api/admin/model-router`
**Auth:** Required (any user)
**Returns** the values in effect (a database value wins; an empty one inherits `.env`, ADR-0023). Secrets are never returned, only whether one is set. Abridged:
```json
{
  "provider_professor": "openai_compat", "provider_fast": "ollama", "provider_embed": "fastembed",
  "model_professor": "qwen3:8b", "model_fast": "qwen3:4b-instruct", "model_embed": "nomic-embed-text",
  "model_pin": null,
  "openai_compat_preset": "openrouter",
  "openai_compat_base_url": "",
  "openai_compat_effective_url": "https://openrouter.ai/api/v1",
  "openai_compat_api_key_set": true,
  "openai_compat_api_key_source": "admin",
  "openai_compat_model_professor": "",
  "openai_compat_model_fast": "",
  "openai_compat_model_embed": "",
  "fastembed_model": "BAAI/bge-small-en-v1.5",
  "presets": {"openrouter": "https://openrouter.ai/api/v1", "openai": "https://api.openai.com/v1", "custom": ""},
  "resolved": {"professor": {"provider": "openai_compat", "model": "anthropic/claude-haiku-5.5"}, "...": {}},
  "bedrock_access_key_set": false, "bedrock_secret_set": false,
  "ollama": {"reachable": true, "models": {"...": {}}},
  "bedrock": {"reachable": false},
  "openai_compat": {"reachable": true, "models": 488, "base_url": "https://openrouter.ai/api/v1"}
}
```
`openai_compat` appears only when a lane uses that provider, so opening the page never contacts a provider nobody chose. `resolved` shows the model each lane will actually call: a blank `openai_compat_model_*` uses the preset's Best value pick.

### Update Model Router
**PUT** `/api/admin/model-router`
**Auth:** Required (Admin). Send only the fields to change.
```json
{
  "provider_professor": "openai_compat",
  "openai_compat_preset": "openrouter",
  "openai_compat_api_key": "sk-or-…",
  "openai_compat_model_professor": "anthropic/claude-haiku-5.5"
}
```
- `provider_professor` / `provider_fast`: `ollama | bedrock | openai_compat`; `provider_embed` also accepts `fastembed` (the built-in CPU embedder). Anything else is a 400.
- `openai_compat_preset`: `openrouter | openai | custom`. `openai_compat_base_url`: blank (the preset's URL) or an `http(s)` URL.
- Keys (`openai_compat_api_key`, `bedrock_access_key`, `bedrock_secret_key`) are write-only: blank or omitted keeps the stored value. **Changing the OpenAI-compatible server without sending a key forgets the stored key**, so a key is never sent to a server it was not entered for.
**Returns:** the updated config (same shape as GET, without the health blocks).

### Model inventory (priced picker)
**GET** `/api/admin/model-router/inventory?provider=openai_compat&lane=professor[&refresh=true]`
**Auth:** Admin. `provider`: `ollama | bedrock | openai_compat`, plus `fastembed` for `lane=embed`. Fetched from the provider on first use and on `refresh=true`, otherwise from a one-day cache.
```json
{
  "provider": "openai_compat", "kind": "openrouter", "lane": "professor", "fetched_at": 1797977000,
  "error": null, "suggested": "anthropic/claude-haiku-5.5",
  "usage": [{"label": "per lesson written", "tokens_in": 10000, "tokens_out": 2500}],
  "picks": [{"badge": "best-value", "label": "Best value", "model": "anthropic/claude-haiku-5.5", "why": "…", "measured": "…"}],
  "models": [{"id": "anthropic/claude-haiku-5.5", "name": "Anthropic: Claude Haiku 5.5", "kind": "text",
              "context": 1000000, "price_in": 0.1, "price_out": 0.5, "price_source": "live",
              "capable": true, "reason": null, "badges": ["Best value"],
              "estimates": [{"label": "per lesson written", "usd": 0.00225}]}]
}
```
Prices are USD per 1M tokens (`live` from OpenRouter, `table` from the dated Bedrock table with `prices_as_of`, `local` = free). A model the lane cannot use has `capable: false` and a `reason`.

### Test a lane
**POST** `/api/admin/model-router/test` `{"lane": "professor" | "fast" | "embed"}`
**Auth:** Admin. Runs one real call on the lane's **saved** configuration: a 5-token chat, or one embedding.
```json
{"lane": "fast", "provider": "openai_compat", "model": "anthropic/claude-haiku-5.5", "ok": true, "reply": "OK", "latency_ms": 812}
```
A failure is `{"ok": false, "error": "OpenRouter rejected the API key (HTTP 401). …"}` (status 200, key redacted).

### Local model tiers
**GET** `/api/admin/model-router/tiers` (Admin): the catalogue from `install/model-tiers.tsv` with this machine's VRAM and the suggested tier.
```json
{"vram_mb": 8192, "suggested": "8gb", "tiers": [{"id": "8gb", "min_vram_mb": 7500, "label": "~8 GB GPU", "download_gb": 8.0,
  "professor": "qwen3:8b", "fast": "qwen3:4b-instruct", "embed": "nomic-embed-text", "professor_tok_s": 43.2, "fast_tok_s": 73.2, "note": "…"}]}
```

---

## Activity & Operation Logging (Admin)

### Activity Logs
**GET** `/api/admin/activity-logs?skip=0&limit=100&days=7&action=design_turn&user_id=1`
**Auth:** Required (Admin)
**Returns:** `List[ActivityLogResponse]`
```json
{
  "id": 123,
  "user_id": 1,
  "user_email": "user@example.com",
  "user_name": "John Doe",
  "action": "design_turn",
  "resource_type": "session",
  "resource_id": 42,
  "description": "Curriculum design turn (8 messages)",
  "extra_data": {
    "subject": "GSEC exam prep",
    "has_structure": false,
    "attached": [7, 9],
    "proposed_research": true
  },
  "ip_address": "192.168.1.1",
  "created_at": "2026-06-22T14:30:00Z"
}
```
**Query Parameters:**
- `skip`: Pagination offset (default: 0)
- `limit`: Max results per page (default: 100)
- `days`: Look back this many days (default: 7)
- `action`: Filter by action type (optional)
- `user_id`: Filter by user (optional)

### Curriculum Operation Logs
**GET** `/api/admin/curriculum-logs?skip=0&limit=50&days=30&user_id=1&curriculum_id=5&operation=design_turn&status=completed`
**Auth:** Required (Admin)
**Returns:** `List[CurriculumLogResponse]`
```json
{
  "id": 456,
  "user_id": 1,
  "user_email": "user@example.com",
  "user_name": "John Doe",
  "curriculum_id": 5,
  "operation": "design_turn",
  "status": "completed",
  "started_at": "2026-06-22T14:30:00Z",
  "ended_at": "2026-06-22T14:32:15Z",
  "duration_ms": 135000,
  "context": {
    "subject": "GSEC exam prep",
    "message_count": 8,
    "source_count": 2
  },
  "checkpoints": [
    {
      "timestamp": "2026-06-22T14:30:00Z",
      "checkpoint": "start",
      "elapsed_ms": 0
    },
    {
      "timestamp": "2026-06-22T14:30:05Z",
      "checkpoint": "sources_loaded",
      "elapsed_ms": 5200,
      "attached_count": 2
    },
    {
      "timestamp": "2026-06-22T14:32:15Z",
      "checkpoint": "session_persisted",
      "elapsed_ms": 135000,
      "session_id": 42,
      "message_count": 9
    }
  ],
  "llm_calls": [
    {
      "step": "design_turn",
      "model": "qwen3.5:latest",
      "prompt_tokens": 3200,
      "generated_tokens": 850,
      "duration_ms": 45000,
      "input_summary": "Build a curriculum about GSEC...",
      "error": null,
      "timestamp": "2026-06-22T14:31:30Z"
    }
  ],
  "result_preview": "I'll design a curriculum for GSEC that covers...",
  "structure_generated": true,
  "error": null
}
```
**Query Parameters:**
- `skip`: Pagination offset (default: 0)
- `limit`: Max results per page (default: 50)
- `days`: Look back this many days (default: 30)
- `user_id`: Filter by user (optional)
- `curriculum_id`: Filter by curriculum (optional)
- `operation`: Filter by operation type (optional: `design_turn`, `synthesize_from_sources`)
- `status`: Filter by status (optional: `pending`, `completed`, `failed`)

**Status Values:**
- `pending`: Operation is in progress
- `completed`: Operation finished successfully
- `failed`: Operation encountered an error

---

## Curriculum Designer & Sources (Unified Build Flow)

The designer is one conversation that can describe, ingest materials, and research the
web together. See `CURRICULUM_UNIFY_PLAN.md` for the design.

### Design turn (conversation spine)
**POST** `/api/curricula/design/turn`
**Auth:** Required
```json
{
  "messages": [{"role": "user", "content": "..."}],
  "subject": "GSEC exam prep",
  "source_ids": [7, 9],          // attached materials the architect should be aware of
  "session_id": 12               // null on the first turn
}
```
**Returns:** `CurriculumDesignReply`
```json
{
  "reply": "clean prose (sentinel tokens stripped)",
  "structure": null,             // set only when finalizing
  "session_id": 12,
  "readiness": {"goals": true, "level": true, "depth": false, "time": false,
                "scope": false, "pedagogy": true, "met": 3, "total": 6, "ready": false},
  "research_proposal": {"query": "...", "reason": "..."}   // null unless proposed
}
```
- The architect emits `<READINESS>` each turn and withholds `<CURRICULUM>` until the
  6-dim checklist is satisfied or the learner forces finalize. It may emit a
  `<RESEARCH>` proposal the client gates (approve → run research; skip → dismiss).
- Token parsing is order-independent (`llm_parse.extract_tagged`) — handles reordered
  blocks and closing tags without leaking tokens into `reply`.

### Finalize from sources (unified synthesis + attribution)
**POST** `/api/curricula/design/from-sources`
**Auth:** Required — runs the deep (professor) model.
```json
{
  "source_ids": [7, 9],
  "subject": "GSEC exam prep",
  "messages": [...],             // the design conversation, woven into synthesis
  "guidance": "",                // optional extra steer
  "session_id": 12
}
```
**Returns:** `CurriculumDesignReply` with `structure`. Each lesson carries authoritative
attribution resolved server-side from the source records:
```json
{"title": "...", "objectives": ["..."], "resources": ["..."],
 "sources": [{"source_id": 9, "title": "OWASP Cheat Sheet",
              "url": "https://owasp.org/x", "credibility": 0.82}]}
```
`credibility`/`url` come from the DB, never the model (the model only points at which
numbered source it used).

### Sources
- **POST** `/api/sources/upload` (multipart `file`, optional `curriculum_id`) — returns
  immediately with `status: "extracting"`; extract→chunk→embed run in the background.
- **GET** `/api/sources/{id}` — poll until `status` is terminal (`embedded` | `failed`).
- **GET** `/api/sources` — list (optional `?curriculum_id=`).
- **POST** `/api/sources/url` — ingest a single URL (synchronous).
- **POST** `/api/sources/research` — `{query, n}` → web search + credibility scoring;
  ingests vetted pages, returns `{accepted[], rejected[], threshold}`.
- **POST** `/api/sources/{id}/retry`, **DELETE** `/api/sources/{id}`.

### Spitball Ideas (brainstorming mode)
**POST** `/api/curricula/spitball/turn`
**Auth:** Required
```json
{
  "messages": [{"role": "user", "content": "..."}],
  "subject": "machine learning",
  "session_id": null
}
```
**Returns:** `{ reply: str, session_id: int }`

Free-form brainstorming conversation — no readiness checklist, no structure output.
Use "Graduate to Design" in the UI to carry ideas into the full Designer flow.

---

## Testing (MCQ, Short Answer, Essay)

### Generate test (async)
**POST** `/api/tests/generate/async`
**Auth:** Required
```json
{
  "topic": "TCP/IP",
  "bloom_level": "understand",
  "num_questions": 10,
  "kind": "mcq",
  "curriculum_id": null
}
```
`kind`: `"mcq"` | `"short_answer"` | `"essay"`.
**Returns:** `{ job_id, status }` — poll via `GET /api/tests/job/{job_id}`.

### Generate from document (async)
**POST** `/api/tests/generate-from-source/async`
```json
{
  "source_id": 7,
  "topic": "",
  "bloom_level": "apply",
  "num_questions": 10,
  "num_choices": 4,
  "kind": "mcq"
}
```

### Submit test
**POST** `/api/tests/{id}/submit`
```json
{
  "responses": {"0": 2, "1": 0}
}
```
- MCQ: values are choice indices (int)
- Short answer / essay: values are text strings
- SA/essay grading calls the LLM — may take a few seconds

**Returns:** `TestResult` with `score`, `correct`, `total`, `detail[]`,
`performance_vector`. SA detail includes `feedback` + `model_answer`; essay detail
includes `criterion_scores[]` + `feedback`.

### Test actions
- **POST** `/api/tests/{id}/retake` — identical copy
- **POST** `/api/tests/{id}/scramble` — randomized question + choice order
- **POST** `/api/tests/{id}/regenerate/async` — new questions, same params

### Stats
**GET** `/api/tests/stats` — aggregate performance by topic + Bloom's level.

---

## Spaced Repetition (FSRS-5)

### Due cards
**GET** `/api/srs/due?limit=20&interleave=true&curriculum_id=`
**Auth:** Required

With `interleave=true` (default), cards are round-robined across curricula so
adjacent cards test different topics. Each card includes an `item` (MCQ question)
when available.

### Submit answer (auto-grades)
**POST** `/api/srs/{card_id}/answer`
```json
{ "chosen": 2 }
```
Auto-grades against the card's cached MCQ item, derives an FSRS rating, and
reschedules. Rotates to a different question for the next review.

### Submit manual rating
**POST** `/api/srs/{card_id}/review`
```json
{ "rating": 3 }
```
Rating scale: 1=Again, 2=Hard, 3=Good, 4=Easy.

### Stats
**GET** `/api/srs/stats` — total cards, due counts, retention rate, avg
stability/difficulty, breakdown by curriculum.

### All cards
**GET** `/api/srs/cards?curriculum_id=` — list all review cards.

---

## Learn Mode

### Compile curriculum lessons (async)
**POST** `/api/learn/compile/{curriculum_id}`
```json
{ "gap_fill": false }
```
Kicks off background compilation of all lessons. Poll status via
`GET /api/learn/compile/{curriculum_id}/status`.

### Get lesson
**GET** `/api/learn/{curriculum_id}/lesson/{module_idx}/{lesson_idx}`

### Regenerate lesson (async)
**POST** `/api/learn/{curriculum_id}/lesson/{m}/{l}/regenerate/async`
Poll via `GET /api/learn/regenerate/job/{job_id}`.

### Curriculum nav tree
**GET** `/api/learn/{curriculum_id}` — modules + lessons with status + progress.

### Update progress
**PUT** `/api/learn/{curriculum_id}/lesson/{m}/{l}/progress`
```json
{ "completed": true }
```

---

## Exports

- **GET** `/api/export/curriculum/{id}/md` — curriculum as Markdown
- **GET** `/api/export/curriculum/{id}/pdf` — curriculum as PDF
- **GET** `/api/export/test/{id}/md` — test result as Markdown
- **GET** `/api/export/test/{id}/pdf` — test result as PDF
- **GET** `/api/export/curriculum/{id}/anki` — Anki deck (`.apkg`) of the curriculum's test questions, one note per distinct question (multiple choice shows lettered choices; short answer and essay show the model answer and rubric), with the objective and the curriculum's source titles in the note fields. Header `X-Anki-Notes` gives the count. `409` when the curriculum has no test questions yet.
- **GET** `/api/export/curriculum/{id}/json?include_progress=false` — versioned JSON copy (`format: "aivu.curriculum"`, `version: 1`): outline, compiled lessons, test questions, source *metadata* (never source text or uploads). `include_progress=true` adds your review cards and test results.

### Import

- **POST** `/api/import/curriculum` — multipart upload (`file`) of a JSON export. Creates a **new draft curriculum owned by you**; nothing is overwritten. Validation is strict: unknown keys, another `format` or `version`, a malformed outline, an out-of-range answer, a NUL character, or a file over 20 MB is refused with `422` and a message naming the first problems. Ids in the file that point into the exporter's database are ignored.

```json
{ "id": 7, "title": "How Memory Works", "lessons": 3, "tests": 1, "review_cards": 0, "sources_to_add": 4 }
```

---

## Error Responses

### 400 Bad Request
```json
{
  "detail": "Email already registered"
}
```

### 401 Unauthorized
```json
{
  "detail": "Incorrect email or password"
}
```

### 403 Forbidden
```json
{
  "detail": "Admin role required"
}
```

### 404 Not Found
```json
{
  "detail": "User not found"
}
```

---

## Remaining Roadmap

### Phase 1 (in progress)
- [ ] Multi-modal Professor: LaTeX rendering, code execution, ComfyUI image gen

### Phase 2 — Community & Admin
- [ ] Bulletin Board: publish, search, rate, fork curricula
- [ ] Scheduled/auto backups
- [ ] Advanced progress visualizations (mastery heatmaps, retention curves)

### Phase 3 — Polish
- [ ] Light theme + accessibility modes
- [ ] Anki export
- [ ] Email integration for password resets
- [ ] OAuth2 social login
