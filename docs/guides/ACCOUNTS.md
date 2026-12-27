# Passwords and account recovery

**Contents:** [Forgotten password](#forgotten-password-reset-it-with-a-link) · [Admin locked out](#an-admin-forgot-their-password) · [No admin left](#no-admin-can-sign-in-at-all) · [Lost authenticator](#lost-authenticator-two-factor) · [Too many attempts](#too-many-attempts) · [Signed in already](#resetting-someone-elses-password-from-the-admin-page) · [Quick reference](#quick-reference)

PATH sends no email, so it has no "Forgot password?" link on the sign-in page and no self-service recovery. Recovery is done by **the person who installed PATH**, with a command run in a terminal on the machine PATH runs on. That person can recover any account, including their own admin account, without knowing any password.

Before you start:

- **Where to run the commands:** in the PATH folder, the one you ran `install.sh` from. On a server that is usually `/opt/aivu`. On your own computer it is wherever you cloned PATH.
- **Who runs them:** the same user who installed PATH, because the commands read `.env` in that folder. You do not need `sudo`, and you should not use it.
- **PATH must be running:** the commands talk to PATH's database, and the reset link opens a page that PATH serves. Start it first if it is stopped. On your own computer, use `systemctl --user start aivu` (or **Start** on its launcher card). On a server, use `sudo systemctl start aivu-db aivu-backend aivu-frontend`.

## Forgotten password: reset it with a link

This works for every account, admins included.

**1. Find the account's email** if you are not sure of it:

```bash
./manage.sh user list
```

```
  #1  admin@example.com  [admin, active, no-mfa]
  #2  sam@example.com  [user, active, mfa]
```

**2. Make a reset link:**

```bash
./manage.sh user reset-password admin@example.com
```

```
Password reset link for admin@example.com (expires in 1h):
  http://localhost:8111/reset-password?token=Xb7kQ2…
```

The address at the start of the link is the one people use to reach PATH: `http://localhost:` plus your port on your own computer, or `https://` plus your server's address or domain.

**3. Open the link** in a browser and choose a new password. Type it twice, then click **Reset password**. You can then sign in with it.

- **The link works once and expires after 1 hour.** If it has expired, the page says "Reset token expired". If it was already used, or a newer link replaced it, the page says "Invalid or expired reset token". Run step 2 again: each new link replaces the previous one.
- **Resetting someone else's password?** Send them the link yourself (chat, text message, in person). Anyone who has the link can set the password, so do not post it anywhere public.
- **The password** must be at least 6 characters. For an admin account, use what the installer asks for: 12 or more characters, not a common word, and not made from the email.
- **Two-factor sign-in stays on.** If the account uses an authenticator app, sign-in still asks for a code after the reset. If the phone is lost too, see [Lost authenticator](#lost-authenticator-two-factor).

## An admin forgot their password

Use the same steps as [above](#forgotten-password-reset-it-with-a-link) with the admin's email. If you cannot remember which email the admin account uses, `./manage.sh user list` shows it next to the word `admin`. Installs made by the installer used the email you gave in question 3. A developer checkout made with `./setup` uses `ADMIN_EMAIL` from `.env`.

Do **not** use `create-admin` for a forgotten password. It never changes an existing account, and only says "is already an administrator; password unchanged".

## No admin can sign in at all

If every admin account is disabled or deleted, make a new admin with a different email. The command reads the password from its input, so it never appears on the command line or in your shell history. This form asks for it without showing it on screen:

```bash
read -rsp 'New admin password: ' pw && echo && printf '%s\n' "$pw" | ./manage.sh user create-admin you@example.com; unset pw
```

The password must be at least 12 characters. Sign in with the new account, then re-enable or tidy up the old ones in **Admin → Users**.

## Lost authenticator (two-factor)

If someone lost the phone with their authenticator app, remove two-factor sign-in from their account:

```bash
./manage.sh user clear-mfa sam@example.com
```

They sign in with their password alone, then turn two-factor back on in **Settings**. If admins require two-factor for everyone (**Admin → Settings**), PATH guides them through setting it up again at that sign-in.

## Too many attempts

After **10 failed sign-ins for one account within 15 minutes**, that account is locked, and sign-in says "Too many failed attempts on this account. Try again in 15 minutes." After 30 failures from one address, every sign-in from that address is locked for 15 minutes.

**Resetting the password does not lift the lock.** Wait until no more than 9 failed attempts fall within the last 15 minutes. In practice that means about 15 minutes after the failed attempts stopped. Then sign in, with a reset password if needed. The attempts are counted in the database, so restarting PATH does not clear them.

## Resetting someone else's password from the Admin page

An admin who can sign in can set a new password for any user, with no terminal and no link. Go to **Admin → Users**, click the key button (🔑, "Reset password") on their row, type the new password (at least 6 characters) and tell them what it is. They can change it later in **Settings → Password**.

## Change someone's email

When someone's address changes, or was typed wrong when the account was made, correct it in place: their courses, progress, review cards, password and two-factor setting all stay. An admin can change any account's email, their own and other admins' included.

- **From the Admin page:** **Admin → Users**, click the pencil button (✎, "Change email of …") on their row, type the new address and press **Save**.
- **From a terminal on the server** (for example when you cannot sign in yourself): `./manage.sh user change-email OLD-EMAIL NEW-EMAIL`.

What to expect:
- The address is stored in lower case (sign-in ignores case) and must not belong to another account; PATH refuses it with "That email is already used by another account".
- **They are signed out everywhere.** Their next click takes them to the sign-in page, where they use the new address. If you change your own, PATH signs you out at once.
- The change is recorded in **Admin → Activity Log** (old and new address, and who made it).
- Failed sign-in attempts are counted per address, so a lock from "Too many attempts" does not follow the account to its new address.
- If the old address was the contact shown on sign-in errors (the installer's admin email, used while **Admin → Settings → Administrator contact email address** is blank), the Users page offers to open Settings so you can set the contact explicitly.
- The installer's record of the first admin's address (`ADMIN_EMAIL` in `.env`, `install.state.json`) is not rewritten and does not need to be: the health check signs in as any active admin.

## Quick reference

Run every command in the PATH folder, as the user who installed PATH.

| Problem | Command |
|---|---|
| Which accounts exist, and which are admins | `./manage.sh user list` |
| Forgotten password (any account, admins included) | `./manage.sh user reset-password EMAIL`: open the link it prints within 1 hour |
| Lost authenticator | `./manage.sh user clear-mfa EMAIL` |
| No admin can sign in | `./manage.sh user create-admin NEW-EMAIL`, with the password on its input ([how](#no-admin-can-sign-in-at-all)) |
| Someone's email changed or was mistyped | `./manage.sh user change-email OLD-EMAIL NEW-EMAIL`, or ✎ in **Admin → Users** ([details](#change-someones-email)) |
| Someone must lose access now | `./manage.sh user disable EMAIL`, or `./manage.sh user delete EMAIL` |
| "Too many failed attempts" | Wait about 15 minutes after the failures stop; a reset does not lift it |

Anyone who can run these commands can take over any account. On a server, shell access is the real admin credential, so protect SSH with keys ([SECURITY.md](../../SECURITY.md#account-recovery-the-admin-cli)).
