# PATH Frontend — User Management Implementation TODO

## Phase 1: Core Auth + User Self-Service

### 1. Login/Register Page Updates
- [ ] **Update login flow** to handle MFA
  - Modify `src/lib/api.ts::login()` to check `mfa_required` flag
  - If true, store `temporary_token` and redirect to MFA verification page
  - Current code expects `access_token` in all cases — needs conditional logic

- [ ] **Add MFA verification page** (`/mfa-verify`)
  - Input: 6-digit code from authenticator app
  - Call `POST /api/auth/mfa-verify` with `temporary_token` + `code`
  - On success, store `access_token` and redirect to dashboard

### 2. User Settings/Profile Page
- [ ] **MFA setup UI** (`/settings/mfa` or modal in profile)
  - Display QR code from `POST /api/users/me/mfa/setup`
  - Option for manual entry (show `manual_entry_key`)
  - Button to launch authenticator app or open manual entry
  - Input: 6-digit code to verify setup
  - Call `POST /api/users/me/mfa/verify`
  - Show success and warning: "Save your recovery codes (Phase 1)"
  - Disable MFA button: `POST /api/users/me/mfa/disable`

- [ ] **Password management**
  - Change password form: current + new password
  - Call `POST /api/auth/change-password`
  - Success message

### 3. Password Reset Flow
- [ ] **Login page: "Forgot password?" link**
  - Redirect to `/password-reset` form
  - Input: email
  - Call `POST /api/auth/password-reset-request`
  - Show: "Check your email for reset link"
  - In Phase 0: Token logged to console; link format TBD

- [ ] **Reset confirmation page** (`/password-reset/[token]`)
  - Input: new password
  - Call `POST /api/auth/password-reset-confirm` with `token` + `new_password`
  - On success: redirect to login

---

## Phase 2: Admin User Management

### 1. Admin Panel — User Management Page
- [ ] **User list view** (`/admin/users`)
  - Table with columns: email, display_name, role, is_active, mfa_enabled, created_at
  - Pagination controls (skip, limit)
  - Call `GET /api/admin/users?skip=0&limit=100`
  - Sorting: email, role, created_at
  - Search: filter by email (client-side or backend TBD)

- [ ] **Create user dialog**
  - Inputs: email, display_name, role (dropdown: admin/user), temporary_password (optional)
  - Call `POST /api/admin/users`
  - If no temporary_password: show message "User must reset password via forgot-password"
  - Refresh table

- [ ] **Edit user dialog**
  - Load current data: `GET /api/admin/users/{user_id}`
  - Editable fields: display_name, role, storage_quota_mb, is_active
  - Call `PUT /api/admin/users/{user_id}`
  - Refresh table

- [ ] **Delete user**
  - Confirm dialog: "This will deactivate the user. Continue?"
  - Call `DELETE /api/admin/users/{user_id}`
  - Remove from table

### 2. Admin Panel — Model Router Config
- [ ] Already implemented in backend
  - Frontend may already have this (check `/admin/models` route)
  - If not: show form with model selection dropdowns

---

## API Client Updates (`src/lib/api.ts`)

### New Functions Needed

```typescript
// MFA
export async function setupMFA(): Promise<{ secret, qr_code, manual_entry_key }>;
export async function verifyMFASetup(code: string): Promise<{ success }>;  // no backup codes by design
export async function disableMFA(): Promise<{ message }>;

// Password reset
export async function requestPasswordReset(email: string): Promise<{ message }>;
export async function confirmPasswordReset(token: string, newPassword: string): Promise<{ message }>;
export async function changePassword(currentPassword: string, newPassword: string): Promise<{ message }>;

// Admin user management
export async function listUsers(skip?: number, limit?: number): Promise<UserAdmin[]>;
export async function createUser(email, displayName, role, tempPassword?): Promise<UserAdmin>;
export async function getUser(userId): Promise<UserAdmin>;
export async function updateUser(userId, updates): Promise<UserAdmin>;
export async function deleteUser(userId): Promise<void>;

// MFA login flow
export async function loginWithMFA(email, password): Promise<{ mfaRequired: boolean, temporaryToken?: string, accessToken?: string }>;
export async function verifyMFALogin(temporaryToken, code): Promise<{ accessToken }>;
```

### Update Existing Functions

**`login()` function:** Handle new response format
- Old: Returns `access_token` directly
- New: Returns `{ mfa_required, temporary_token?, access_token? }`
- Logic:
  - If `mfa_required === false`: store `access_token`, return
  - If `mfa_required === true`: store `temporary_token` temporarily, redirect to MFA verification page

---

## Component Structure Recommendations

```
src/routes/
├── login/
│   ├── +page.svelte          (updated for MFA flow)
│   └── mfa-verify/           (new)
│       └── +page.svelte
├── password-reset/           (new)
│   ├── +page.svelte          (request form)
│   └── [token]/
│       └── +page.svelte      (confirm form)
├── settings/                 (existing or new)
│   ├── +page.svelte
│   └── mfa/                  (new)
│       └── setup.svelte      (component or modal)
├── admin/                    (Phase 2)
│   ├── users/
│   │   └── +page.svelte      (user list, create, edit, delete)
│   └── models/               (may exist already)
│       └── +page.svelte

src/lib/
├── api.ts                    (add functions above)
├── stores.ts                 (may need user MFA status)
└── components/
    ├── MFASetup.svelte       (setup dialog)
    ├── MFAVerify.svelte      (login verification)
    ├── PasswordReset.svelte  (password reset forms)
    └── UserTable.svelte      (admin user list)
```

---

## Testing Checklist

### Auth Flow
- [ ] Login without MFA works (token stored, redirects to dashboard)
- [ ] Login with MFA required (show verification page, token set in session)
- [ ] MFA verification (invalid code rejected, valid code grants token)
- [ ] Register new account (email, password validation, auto-login)

### User Self-Service
- [ ] MFA setup: QR scans correctly, verification works, can disable
- [ ] Password change: validates current password, updates successfully
- [ ] Password reset: request sends token, reset confirmation works

### Admin
- [ ] List users (pagination, filters)
- [ ] Create user (with and without temporary password)
- [ ] Edit user (role change, quota update, deactivate)
- [ ] Delete user (soft delete, user deactivated)

---

## Phase 1 Completion Criteria

- [ ] Login/register flow updated for MFA
- [ ] MFA setup/verify in user settings
- [ ] Password reset flow working end-to-end
- [ ] Password change in user settings
- [ ] All forms validate inputs client-side
- [ ] Error messages displayed clearly
- [ ] UI consistent with dark-academic theme

---

## Phase 2 (Admin) Completion Criteria

- [ ] Admin user list with pagination
- [ ] Create/edit/delete user dialogs
- [ ] Role change UI
- [ ] Quota management UI
- [ ] Account deactivation UI
- [ ] Audit log view (TBD)

---

## Notes

1. **MFA Temporary Token:** Not a real access token—can only be used with `/mfa-verify`. TTL is 5 minutes.

2. **Password Reset Token:** Logged to console in Phase 0. Phase 1 will add email integration.

3. **Soft Delete:** Users are deactivated, not removed. Preserves audit trail.

4. **Dark Theme:** Ensure all new pages/components follow the existing dark-academic palette.

5. **Accessibility:** Use semantic HTML, ARIA labels, focus management in modals.

6. **Mobile:** All forms should be responsive (360px min width).
