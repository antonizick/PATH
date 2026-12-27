# Installer failure taxonomy

When an installer step fails, `install.sh` prints the step's own one-line detail (what exactly went wrong), then the **Why** and **Fix** lines from this table, and offers retry / skip / abort; for a key whose **Retry** cell is `no` (the same run would fail the same way, whatever the user waits for) it offers only skip / abort, with abort as the default. A step reports a failure by setting `FAIL=<key>` and `FAIL_DETAIL="<one line>"` and returning 1 (contract in `install/lib/runner.sh`).

This table is read by the installer at run time: keep one row per key, the key in backticks in the first cell, and no `|` inside a cell. Write Why and Fix for someone who has never seen PATH: one sentence each, a command they can copy where one helps.

| Key | Why (shown to the user) | Fix (shown to the user) | Retry | Raised by |
|---|---|---|---|---|
| `network` | A download or a connection to the internet failed. | Check that this machine is online (`curl -I https://github.com`), and that any proxy or firewall allows outgoing HTTPS; then retry. | yes | deps, ai, narration, demo |
| `permission` | The installer needed administrator rights (sudo) and did not get them. | Run the installer from a terminal as a user who can use `sudo` (check with `sudo -v`), then retry. | yes | deps, ai, services |
| `location` | PATH is in a folder that its service user cannot read: server installs run as the system user `aivu`, and Ubuntu keeps home folders private. | Move PATH to /opt/aivu and continue there: run `bash install.sh --move-to=/opt/aivu` from this folder (your answers, .env and data come along). | no | services |
| `package` | A required program is missing and could not be installed. | Install the package named above with your package manager (`apt`, `dnf` or `pacman`), then retry. | yes | deps |
| `port` | Another program is already using a port PATH needs. | Stop the program named above, or choose other ports with `bash install.sh --port-base=N` (for example 8210). | yes | services, exposure |
| `docker-group` | Docker is installed, but your user cannot use it yet. | Run `sudo usermod -aG docker $USER`, then retry; the installer uses `sg docker`, so you do not need to log out. | yes | deps, services |
| `disk` | There is not enough free disk space to continue. | Free some space (PATH needs about 4 GB, plus the AI model download for local models), then retry; `df -h` shows what is free. | yes | deps, ai, demo |
| `gpu-driver` | An NVIDIA GPU was found, but its driver is not working, so local models would run on the CPU. | Install the NVIDIA driver for your system and reboot (`nvidia-smi` should list the GPU), or skip to run models on the CPU, slowly. | yes | ai |
| `provider-auth` | The AI or voice provider refused the key or account details. | Check the key (no spaces, not expired) and that the account has credit or access to the model, then retry. | yes | ai, narration |
| `verify` | A step finished, but checking its result failed (for the last step: one of the health checks failed). | Each failed check printed its fix above: apply it, then retry; `./manage.sh health` runs the checks again and docs/guides/TROUBLESHOOTING.md explains each one. | yes | any, verify |
| `unknown` | Something unexpected went wrong. | Retry once; if it fails again, run `./manage.sh` → Health check and report the output (see CONTRIBUTING.md). | yes | any |

`docs/guides/TROUBLESHOOTING.md` has a section per key ("When the installer stops", one `###` heading named after each key) with symptoms and longer fixes; keep the keys in step with it. `scripts/doc_check.py` fails if a key here has no section there.
