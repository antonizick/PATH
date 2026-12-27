# PATH Logging & Diagnostics

Comprehensive documentation of what gets logged, where logs are stored, and how to access them.

---

## Overview

PATH maintains **three tiers of logging:**

1. **Activity Logs** — User actions (login, curriculum creation, testing, etc.) stored in PostgreSQL
2. **Curriculum Operation Logs** — Detailed structured logs of curriculum design & synthesis operations
3. **Application Logs** — Real-time stderr output from backend process (for debugging)

---

## Activity Logs

### What is logged
Every significant user action:
- Authentication (login, logout, password reset, MFA setup)
- User management (create, update, deactivate accounts)
- Curriculum operations (create, update, delete)
- Test/assessment operations (create, update, delete)
- Backend restart commands

### Storage
**Table:** `activity_logs`  
**Retention:** Permanent (no auto-purge)  
**Database:** PostgreSQL (PATH)

### Fields
```sql
CREATE TABLE activity_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),          -- NULL for system actions
    action VARCHAR(50) NOT NULL,                   -- "login", "design_turn", etc.
    resource_type VARCHAR(50),                     -- "curriculum", "session", "user", etc.
    resource_id INTEGER,                           -- ID of affected resource
    description TEXT,                              -- Human-readable summary
    extra_data JSONB,                              -- Additional context (model, tokens, etc.)
    ip_address VARCHAR(45),                        -- IPv4 or IPv6
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
);
```

### Accessing Activity Logs

**Via Admin Panel:**
1. Navigate to Admin → Activity Log tab
2. View recent actions with user info (email + name, not just ID)
3. Logs shown with action color-coding and timestamps

**Via API:**
```bash
GET /api/admin/activity-logs?skip=0&limit=100&days=7&action=design_turn&user_id=1
```

**Via SQL:**
```sql
SELECT
    al.action,
    u.email,
    u.display_name,
    al.description,
    al.created_at
FROM activity_logs al
LEFT JOIN users u ON al.user_id = u.id
WHERE al.created_at > NOW() - INTERVAL '7 days'
ORDER BY al.created_at DESC;
```

---

## Curriculum Operation Logs

### What is logged

Detailed metrics for every curriculum design and synthesis operation:

- **operation:** `design_turn` or `synthesize_from_sources`
- **timing:** start time, end time, total duration (ms)
- **context:** subject, message count, source count, etc.
- **checkpoints:** per-step timing (sources loaded, prompt prepared, response parsed, session persisted)
- **LLM calls:** model, prompt tokens, generated tokens, step name, duration
- **structure:** whether curriculum structure was generated
- **error:** error message if operation failed

### Storage

**Table:** `curriculum_logs`  
**Retention:** Last 30 days (default query range in Admin UI; older records retained permanently)  
**Database:** PostgreSQL (PATH)

### Fields

```sql
CREATE TABLE curriculum_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    curriculum_id INTEGER REFERENCES curricula(id),  -- NULL if not yet saved
    operation VARCHAR(50) NOT NULL,                  -- "design_turn", "synthesize_from_sources"
    status VARCHAR(20) DEFAULT 'pending',            -- "pending", "completed", "failed"
    started_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
    ended_at TIMESTAMP WITH TIME ZONE,
    duration_ms FLOAT NOT NULL DEFAULT 0.0,
    context JSONB,                                    -- {subject, message_count, source_count}
    checkpoints JSONB,                                -- [{checkpoint, elapsed_ms, metadata}]
    llm_calls JSONB,                                  -- [{step, model, prompt_tokens, generated_tokens, ...}]
    result_preview TEXT,                              -- First 200 chars of result
    structure_generated BOOLEAN DEFAULT false,
    error TEXT                                        -- Full error message if failed
);

-- Indexes for fast filtering
CREATE INDEX ix_curriculum_logs_user_id ON curriculum_logs (user_id);
CREATE INDEX ix_curriculum_logs_curriculum_id ON curriculum_logs (curriculum_id);
CREATE INDEX ix_curriculum_logs_operation ON curriculum_logs (operation);
CREATE INDEX ix_curriculum_logs_status ON curriculum_logs (status);
CREATE INDEX ix_curriculum_logs_started_at ON curriculum_logs (started_at);
```

### Example: Design Turn Log

```json
{
  "id": 1,
  "user_id": 42,
  "curriculum_id": null,
  "operation": "design_turn",
  "status": "completed",
  "started_at": "2026-06-22T14:30:00Z",
  "ended_at": "2026-06-22T14:32:15Z",
  "duration_ms": 135000.5,
  "context": {
    "subject": "GSEC exam prep",
    "message_count": 8,
    "source_count": 2
  },
  "checkpoints": [
    {
      "timestamp": "2026-06-22T14:30:00.000000Z",
      "checkpoint": "start",
      "elapsed_ms": 0.0
    },
    {
      "timestamp": "2026-06-22T14:30:05.234000Z",
      "checkpoint": "sources_loaded",
      "elapsed_ms": 5234.2,
      "attached_count": 2
    },
    {
      "timestamp": "2026-06-22T14:30:10.500000Z",
      "checkpoint": "prompt_prepared",
      "elapsed_ms": 10500.1,
      "system_len": 3200
    },
    {
      "timestamp": "2026-06-22T14:32:00.000000Z",
      "checkpoint": "response_parsed",
      "elapsed_ms": 120000.3,
      "structure_present": true
    },
    {
      "timestamp": "2026-06-22T14:32:15.500000Z",
      "checkpoint": "session_persisted",
      "elapsed_ms": 135500.1,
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
      "input_summary": "Build a curriculum about GSEC exam...",
      "error": null,
      "timestamp": "2026-06-22T14:31:30.000000Z"
    }
  ],
  "result_preview": "I'll design a comprehensive curriculum for GSEC exam prep. Let me break this down...",
  "structure_generated": true,
  "error": null
}
```

### Accessing Curriculum Logs

**Via Admin Panel:**
1. Navigate to Admin → Curriculum Logs tab
2. **Filter by user:** Dropdown showing users by email/name
3. **Filter by curriculum ID:** Optional numeric input
4. View detailed operation metrics:
   - Duration (ms)
   - LLM call breakdown (model, tokens, timing per step)
   - Error messages
   - Structure generation status

**Via API:**
```bash
# Get last 50 operations from past 30 days
GET /api/admin/curriculum-logs?skip=0&limit=50&days=30

# Filter by user
GET /api/admin/curriculum-logs?user_id=42

# Filter by curriculum
GET /api/admin/curriculum-logs?curriculum_id=5

# Filter by operation type
GET /api/admin/curriculum-logs?operation=design_turn

# Filter by status
GET /api/admin/curriculum-logs?status=completed

# Combine filters
GET /api/admin/curriculum-logs?user_id=42&operation=design_turn&status=failed
```

**Via SQL (for custom analysis):**
```sql
-- Average design turn duration by user
SELECT
    u.email,
    u.display_name,
    COUNT(*) as operation_count,
    AVG(cl.duration_ms) as avg_duration_ms,
    MAX(cl.duration_ms) as max_duration_ms,
    COUNT(CASE WHEN cl.status = 'failed' THEN 1 END) as failed_count
FROM curriculum_logs cl
JOIN users u ON cl.user_id = u.id
WHERE cl.operation = 'design_turn'
  AND cl.started_at > NOW() - INTERVAL '7 days'
GROUP BY u.id, u.email
ORDER BY avg_duration_ms DESC;

-- LLM token usage
SELECT
    cl.operation,
    (cl.llm_calls -> 0 ->> 'model') as model,
    COUNT(*) as calls,
    SUM((cl.llm_calls -> 0 ->> 'prompt_tokens')::int) as total_prompt_tokens,
    SUM((cl.llm_calls -> 0 ->> 'generated_tokens')::int) as total_generated_tokens
FROM curriculum_logs cl
WHERE cl.started_at > NOW() - INTERVAL '1 day'
GROUP BY cl.operation, model;

-- Failed operations
SELECT
    cl.id,
    u.email,
    cl.operation,
    cl.error,
    cl.started_at
FROM curriculum_logs cl
JOIN users u ON cl.user_id = u.id
WHERE cl.status = 'failed'
ORDER BY cl.started_at DESC
LIMIT 20;
```

---

## Application Logs

### What is logged

Real-time backend application events:
- HTTP requests (FastAPI access logs)
- Model router decisions (which model was selected for each operation)
- Database operations (migrations, queries)
- LLM API interactions (Ollama calls)
- File processing (source extraction, chunking)
- Error stack traces
- Startup/shutdown events

### Storage

**Output:** stderr/stdout of the backend and frontend, collected by **systemd's journal** (Phase 09: installs and `./deploy.sh up` run PATH as a systemd unit; no log files are written to `/tmp`).  
**Retention:** the journal's own settings (`journalctl --disk-usage`; `/etc/systemd/journald.conf`).

### Format

```
[2026-06-22 14:30:00] INFO - app.main - PATH backend v0.1.0 ready (local_mode=true)
[2026-06-22 14:30:15] INFO - app.routers.curriculum - [design_turn] sources_loaded: 5.23s
[2026-06-22 14:31:30] INFO - app.routers.curriculum - [design_turn] completed in 135.50s
[2026-06-22 14:31:31] DEBUG - app.curriculum_log - Curriculum operation log: {"operation": "design_turn", ...}
```

### Accessing Application Logs

```bash
./deploy.sh logs                                   # follow, whichever unit runs this copy

# "Only this computer" installs (user unit)
journalctl --user -u aivu -f                       # follow
journalctl --user -u aivu -n 100                   # last 100 lines
journalctl --user -u aivu --since "5 min ago"

# Server installs (system units; Caddy logs its own requests and certificates)
journalctl -u aivu-backend -u aivu-frontend -f
journalctl -u aivu-db -u caddy --since today

# Search
journalctl --user -u aivu | grep -E "design_turn|ERROR|failed"
```
A copy started with `./deploy.sh up` and no installed unit runs as the transient user unit `aivu-dev-<backend port>`; `./deploy.sh serve` in a terminal prints to that terminal.

---

## How Logging Works (Code Level)

### Curriculum Operation Logging Flow

```
User calls /api/curricula/design/turn
    │
    ├─ Create CurriculumLogger("design_turn", user_id, subject=...)
    │
    ├─ [Step 1] logger.checkpoint("sources_loaded", attached_count=2)
    │
    ├─ [Step 2] Fetch LLM model
    │
    ├─ [Step 3] logger.llm_call("design_turn", model="qwen3.5:latest",
    │                           prompt_tokens=3200, generated_tokens=850, ...)
    │
    ├─ [Step 4] Parse response
    │
    ├─ [Step 5] logger.checkpoint("response_parsed", structure_present=true)
    │
    ├─ [Step 6] Persist session to DB
    │
    ├─ [Step 7] logger.checkpoint("session_persisted", session_id=42)
    │
    ├─ [Step 8] summary = logger.finish(result=..., structure_generated=true)
    │            summary = {operation, user_id, status, duration_ms, checkpoints, llm_calls, ...}
    │
    └─ log_to_file(summary, db)
       │
       ├─ Log to stderr (Python logging)
       │
       └─ Persist to curriculum_logs table (PostgreSQL)
```

### Code Locations

| Component | File | Purpose |
|-----------|------|---------|
| **CurriculumLogger class** | `backend/app/curriculum_log.py` | Structured timing + LLM call tracking |
| **Logging persistence** | `backend/app/curriculum_log.py:log_to_file()` | Saves logs to DB |
| **Routers integration** | `backend/app/routers/curriculum.py` | Calls logger at each stage |
| **Activity logging** | `backend/app/activity_log.py` | Logs high-level user actions |
| **Admin API endpoints** | `backend/app/routers/admin.py` | Serves logs to UI |
| **Frontend UI** | `frontend/src/routes/admin/+page.svelte` | Curriculum Logs tab + filtering |
| **Database models** | `backend/app/models.py` | CurriculumLog + ActivityLog tables |
| **Migrations** | `backend/app/migrate.py`, `backend/alembic/` | Alembic upgrade or adoption at startup (logger `path.migrate`) |

---

## Troubleshooting via Logs

### Slow Curriculum Design
1. Check **Admin → Curriculum Logs**
2. Filter by problematic user
3. Look for operations with `duration_ms > 60000` (>60s)
4. Examine **checkpoints** to find the slow step:
   - `sources_loaded` slow → source extraction issue
   - `response_parsed` slow → LLM inference slow (model size, VRAM pressure)
   - `session_persisted` slow → database issue
5. Check **LLM calls** for token counts and model choice

### Failed Curriculum Synthesis
1. Check **Admin → Curriculum Logs**
2. Filter by `status=failed`
3. Read **error** field for exception details
4. Check **checkpoints** to see where it failed
5. Inspect LLM call (`llm_calls`) for incomplete inference

### User Activity Investigation
1. Go to **Admin → Activity Log**
2. Filter by `user_email` (now shows name + email)
3. Review `description` and `extra_data` for context
4. Cross-reference with **Curriculum Logs** if design operations are involved

### Token Usage Analysis
```sql
-- Daily token usage
SELECT
    DATE(cl.started_at) as day,
    COUNT(*) as operation_count,
    SUM((cl.llm_calls -> 0 ->> 'prompt_tokens')::int) as prompt_tokens,
    SUM((cl.llm_calls -> 0 ->> 'generated_tokens')::int) as generated_tokens
FROM curriculum_logs cl
GROUP BY DATE(cl.started_at)
ORDER BY day DESC;
```

---

## Best Practices

### For Admins
- **Monitor failed operations** weekly: check `status='failed'` in Curriculum Logs
- **Check slow operations** if users report delays: look for high `duration_ms`
- **Review activity logs** if investigating user issues or security concerns
- **Archive old logs** if storage becomes an issue (keep last 90 days in hot DB, archive older)

### For Developers
- **Add checkpoints** at major steps in long operations (every 5–10 seconds)
- **Log LLM calls** with full metadata (model, tokens, step name)
- **Include context** in `extra_data` to make logs actionable
- **Test error paths** to ensure error field is populated on failure
- **Query curriculum_logs** table for performance analysis before adding new features

---

## Log Retention Policy

| Log Type | Retention | Auto-Purge |
|----------|-----------|-----------|
| Activity Logs | Permanent | No |
| Curriculum Logs | Permanent (indexed for last 30 days) | No |
| Application Logs | Session lifetime | On process restart |

**Recommendation:** Archive curriculum_logs older than 90 days monthly to a cold storage (S3, etc.) if storage is a concern.

---

## Future Enhancements

- [ ] **Structured logging to stdout** (JSON format) for centralized log aggregation (e.g., ELK stack)
- [ ] **Performance alerting** (e.g., if design_turn > 60s, notify admin)
- [ ] **LLM cost tracking** based on token counts
- [ ] **User heatmap** (which users, which operations, which times)
- [ ] **Export logs** as CSV/JSON for external analysis
- [ ] **Log retention policies** (auto-archive old logs, purge after N days)
