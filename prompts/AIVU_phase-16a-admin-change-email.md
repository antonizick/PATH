# AIVU Phase 16a: Admin can change a login's email

**Model:** Claude Opus 5.5 (`/model opus`) · **Depends on:** Phase 16 · **Branch:** `phase-16a-admin-change-email` · **Worktree:** `../aivu-phase-16a` · **Gate:** auto

PATH has no SMTP and no self-service email change, so when someone's address changes (or was typed wrong at invite or creation time), today the only remedy is deleting the account and creating a new one, which loses their courses, progress and review history. Admins need to correct the email on any login in place. The email is also the identity inside every sign-in token (`sub`), so this is an account-identity change with security consequences, not a cosmetic field edit. Planned by `/phase-add` on 2026-12-23 alongside Phase 16b (independent; they can run in parallel).

## Read first
`CLAUDE.md`, `prompts/AIVU_shared-instructions.md`, spec §10.3 (S2, S3, S6) in `docs/AIVU_SPECIFICATION.md`, `docs/guides/ACCOUNTS.md` and `SECURITY.md` (accounts section), the Phase Log entries "Docs (no phase): password reset and account recovery guide" and "Hotfix (no phase): password reset link bounced to sign-in" (2026-12-23), and ADR-0030 (installer-made admin). Owner questions: none needed.

## Nick's request (verbatim intent, 2026-12-23 22:08 CST)
> 1. An administrator with admin rights should be able to change the email associated with any login

## Decisions already made
- Split from the same request as Phase 16b and planned to run in parallel with it (ADR-0039). No owner decision was needed for this phase; the defaults below are the phase's to confirm or change in its own ADR.

## Goal
In Admin → Users, an admin can change any account's email (their own and other admins' included), safely: the new address is normalised and unique, the change is logged, the person's existing sessions stop working, and nothing that refers to the account by id loses data.

## What exists (verified 2026-12-23 22:08 CST; re-check before relying on it)
- **No email edit anywhere.** `backend/app/schemas.py:UserUpdate` has `display_name`, `role`, `is_active` and six quota/budget overrides; `backend/app/routers/admin.py:update_user` (`PUT /api/admin/users/{user_id}`) applies only those and logs `update_user`. `backend/scripts/manage_users.py` has `reset-password`, `clear-mfa`, `list`, `disable`, `delete`, `create-admin`, and no email command.
- **The email is the session identity.** `app/security.py:create_access_token(subject=email)`; `get_current_user` and `optional_admin` look the user up by `payload["sub"] == User.email`; `app/media_auth.py` (line ~158) resolves the login JWT the same way; the MFA temp token (`security.py` ~227) also carries the email. Media cookies (`media_open`, `media_session`) carry the **user id**, not the email. **Consequence:** after an email change every outstanding login token of that user fails with 401 (they must sign in again with the new address), while the media cookie keeps working until it expires. An admin changing their own email signs themselves out.
- **Lowercasing is inconsistent (a real bug to fix here).** Login, registration and password-reset lowercase the email (`app/routers/auth.py:81,130,457`; `manage_users.py:_find`), but `admin.py:create_user` stores and checks `payload.email` as typed. An admin who creates `Bob@Example.com` makes an account that can never sign in (login looks for `bob@example.com`), and the uniqueness check misses case variants. `User.email` is `Field(index=True, unique=True)` (`app/models.py` ~96), case-sensitive in Postgres.
- **Account lockout is keyed by the email string** (`auth.py:144`, `_recent_events(…, email=email)` over `login_failed` activity rows), so an email change effectively resets that account's lockout counter. Acceptable (only an admin can do it), but say so in the ADR.
- **Other references to an email:** `config.settings.admin_email` (`ADMIN_EMAIL` in `.env`) is used only by `main.py:bootstrap_admin` (runs only when no users exist) and as the fallback contact address (`app/security_settings.py:effective_admin_contact`, when `admin_contact_email` is blank); the installer records `admin_email` in `install.state.json`; `app/verify/checks.py:_admin` prefers that address and **falls back to the first active admin**, so verify keeps working after the installer's admin is renamed. Activity-log descriptions embed emails as text history (leave them). Password-reset tokens live on the `User` row (`password_reset_token`), so they survive a change.
- **UI:** `frontend/src/routes/admin/+page.svelte`, Users tab: the table shows Email, Name, Role, Quota, AI Budget, MFA, Status and action buttons (🔑 reset password, 🔓 remove MFA, ✕ deactivate, 🗑 purge); there is no edit dialog for identity fields. Dialogs use `lib/dom.ts`'s `dialog` action (focus trap, Esc) since Phase 13; axe runs in `tests/test_a11y.py`.
- No email validation library is in the lock file; `UserCreate.email` is a plain `str`.

## Tasks
1. **One normaliser.** Add a small helper (e.g. `app/security.py:normalise_email`) that strips, lowercases and validates the shape (one `@`, non-empty local part and domain with a dot, no whitespace or control characters, ≤ 254 chars; stdlib only, no new dependency). Use it in `admin.py:create_user` (fixes the case bug above), the new email change, and wherever an email enters the system without it today. Do not touch the login path's behaviour beyond calling the same helper.
2. **API.** Add `email: Optional[str]` to `UserUpdate` (or a dedicated `PUT /api/admin/users/{id}/email` if that reads more clearly; justify in the ADR). On change: normalise; refuse with 422 and a plain message when invalid; refuse with 409 "That email is already used by another account" when any other user has it (compare normalised; rely on the unique index as the final guard and turn an `IntegrityError` into the same 409); no-op if unchanged. Set `updated_at`; write an activity row `update_user_email` with old → new and the acting admin (activity logs are admin-only). `require_admin` stays the only gate.
3. **Sessions.** Keep tokens keyed by email (an email change therefore ends the person's sessions, which is the safe default). The response tells the client whether the acting admin changed **their own** email; the UI then says "Sign in again with the new address" and returns to `/login` rather than failing on the next 401. Do not re-key tokens to user id in this phase (that touches every auth path; record it as a Phase 17 consideration if you think it worth doing).
4. **Contact address.** If the changed account's old address is the effective admin contact (`app/security_settings.py:effective_admin_contact`) and `admin_contact_email` is blank (falling back to `ADMIN_EMAIL`), the response carries a note and the UI offers a link to Admin → Security settings to set the contact explicitly. Never write `.env` from the API.
5. **UI.** In the Users table, an ✎ "Change email" action (title and `aria-label` naming the account) opens a dialog (use `lib/dom.ts` `dialog`): current address shown, new address field (`type="email"`, labelled), a sentence "They will be signed out everywhere and must sign in with the new address. Their courses, progress and password stay the same.", Save / Cancel, inline error for 409/422. After saving, the row updates in place. Keep the 🔑/🔓/✕/🗑 buttons as they are.
6. **CLI.** `./manage.sh user change-email OLD NEW` via `manage_users.py` (same normaliser, same uniqueness check, prints the result; logs as system/CLI), so a locked-out admin can fix their own address from the server. Add it to `manage.sh help`.
7. **Docs.** `docs/guides/ACCOUNTS.md` (a "Change someone's email" section: Admin → Users ✎, or the CLI; it signs them out; MFA and password unchanged; the installer's `ADMIN_EMAIL` and `install.state.json` are not rewritten and need not be), USER-GUIDE admin section, SECURITY accounts paragraph, `API_REFERENCE.md`, CHANGELOG. `make docs` must stay green (it checks `manage.sh` subcommands named in docs).

## Out of scope
Self-service email change by the user; email verification or notification (no SMTP in v1, spec §10.5 item 7); re-keying sessions to the user id; ending sessions on password reset (a separate follow-up in the 2026-12-23 accounts entry); rewriting historical activity-log text.

## Tests
- `backend/tests/test_admin_email.py`: admin changes another user's email → 200, stored lowercased; the old token now 401s and a new login with the new address works; the user's curricula/review cards are untouched (same `user_id`); duplicate (including a case variant) → 409 and nothing changes; invalid shapes → 422; non-admin → 403; self-change flag set when the admin edits themselves; activity row written with old and new; contact-address note when applicable.
- `admin.py:create_user` with a mixed-case email → stored lowercased and that user can sign in (regression test for the bug above; it fails on the current code).
- A CLI test for `manage_users.py change-email` (success, duplicate, missing user).
- Extend `tests/test_a11y.py` (or the admin page test) so the dialog has no serious/critical axe findings.
- `PLAYWRIGHT_BROWSERS_PATH=0 make check` green.

## Acceptance criteria
- On a scratch worktree instance (own `.env`, ports and DB; never the live instance): create a learner, sign in as them in one browser, change their email as admin in another; the learner's next action returns them to sign-in; they sign in with the new address and see the same courses and review cards.
- Creating `Mixed.Case@Example.com` from Admin → Users produces an account that can sign in as `mixed.case@example.com`.
- Changing the email to one another account already uses is refused with a clear message, and both accounts are unchanged.
- An admin changing their own email is told to sign in again and lands on `/login`; `./verify.sh` still passes check 5 afterwards (fallback to the first active admin).
- `./manage.sh user change-email` works and is documented.

## Phase-specific docs
ACCOUNTS.md, USER-GUIDE.md (admin), SECURITY.md, API_REFERENCE.md, CHANGELOG.md, `docs/AIVU_ARCHITECTURE.md` if it describes the auth identity, an ADR for the endpoint shape and session behaviour.

Then the standard close-out checklist.
