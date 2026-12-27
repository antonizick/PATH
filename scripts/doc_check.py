#!/usr/bin/env python3
"""Docs lint for PATH's user-facing Markdown (Phase 15). Standard library only.

  python3 scripts/doc_check.py                  links + commands in the user docs
  python3 scripts/doc_check.py links [FILE...]  relative links and #anchors resolve
  python3 scripts/doc_check.py commands [FILE...]  ./manage.sh / ./deploy.sh / install.sh
                                                mentions name real subcommands and flags
  python3 scripts/doc_check.py block FILE NAME  print the fenced block after
                                                <!-- doc-run: NAME --> (scripts/incus-docs.sh)
  python3 scripts/doc_check.py external [FILE...]  also fetch every http(s) link (network)

Exit 0 when clean, 1 with one line per problem. `make check` runs the default form.
"""

from __future__ import annotations

import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    "README.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs/guides").glob("*.md")),
]
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)|\!\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(```|~~~)")


def _strip_code(text: str) -> str:
    """Drop fenced blocks and inline code so example links inside them are ignored."""
    out, fenced = [], False
    for line in text.splitlines():
        if FENCE.match(line.strip()):
            fenced = not fenced
            out.append("")
            continue
        out.append("" if fenced else re.sub(r"`[^`]*`", "", line))
    return "\n".join(out)


def slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    h = re.sub(r"[`*_]|<[^>]+>", "", heading.strip().lower())
    h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h)
    h = re.sub(r"[^\w\- ]", "", h)
    return h.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    result = set()
    for line in _strip_code(path.read_text()).splitlines():
        m = re.match(r"^#{1,6}\s+(.*)$", line)
        if not m:
            continue
        s = slug(m.group(1))
        n = seen.get(s, 0)
        seen[s] = n + 1
        result.add(s if n == 0 else f"{s}-{n}")
    return result


def check_links(files: list[str], external: bool = False) -> list[str]:
    problems = []
    for f in files:
        path = ROOT / f
        for lineno, line in enumerate(_strip_code(path.read_text()).splitlines(), 1):
            for m in LINK.finditer(line):
                target = m.group(1) or m.group(2)
                if target.startswith(("http://", "https://")):
                    if external and not _url_ok(target):
                        problems.append(f"{f}:{lineno}: {target} does not answer")
                    continue
                if target.startswith("mailto:"):
                    continue
                file_part, _, frag = target.partition("#")
                dest = (path.parent / file_part).resolve() if file_part else path
                if not dest.exists():
                    problems.append(f"{f}:{lineno}: {target}: no such file")
                    continue
                if frag and dest.suffix == ".md" and frag not in anchors(dest):
                    problems.append(f"{f}:{lineno}: {target}: no heading #{frag}")
    return problems


def _url_ok(url: str) -> bool:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "doc-check"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status < 400
    except Exception as e:  # noqa: BLE001 - any failure is "does not answer"
        # github.com answers 404 to anonymous requests for a private repository.
        return "github.com/antonizick/aivu" in url and "404" in str(e)


def _manage_commands() -> set[str]:
    text = (ROOT / "manage.sh").read_text()
    m = re.search(r'^case "\$\{1:-\}" in\n(.*?)^esac', text, re.S | re.M)
    words = set(
        re.findall(
            r"[a-z][a-z-]*", " ".join(re.findall(r"^\s*([^)]*)\)", m.group(1), re.M))
        )
    )
    return words | {"exposure", "health", "invite", "demo", "user"}


def _flags(script: str) -> set[str]:
    out = subprocess.run(
        ["bash", str(ROOT / script), "--help"], capture_output=True, text=True, cwd=ROOT
    )
    return set(re.findall(r"--[a-z][a-z-]*", out.stdout + out.stderr))


def check_commands(files: list[str]) -> list[str]:
    manage = _manage_commands()
    deploy_usage = re.search(
        r"usage: \./deploy\.sh \[([^\n]*)\]", (ROOT / "deploy.sh").read_text()
    )
    deploy = (
        set(re.findall(r"[a-z]+", deploy_usage.group(1))) if deploy_usage else set()
    )
    install_flags = _flags("install.sh") | {"--help"}
    verify_flags = set(re.findall(r"--[a-z][a-z-]*", (ROOT / "verify.sh").read_text()))
    problems = []
    cmd = re.compile(
        r"(\./manage\.sh|\./deploy\.sh|bash install\.sh|\./verify\.sh)((?: +[^\s`|;&)]+)*)"
    )
    for f in files:
        for lineno, line in enumerate((ROOT / f).read_text().splitlines(), 1):
            for m in cmd.finditer(line):
                tool, args = m.group(1), m.group(2).split()
                first = args[0] if args else ""
                if tool == "./manage.sh" and first and not first.startswith(("-", "<")):
                    if first not in manage and not first.startswith("→"):
                        problems.append(
                            f"{f}:{lineno}: ./manage.sh {first}: no such command"
                        )
                if (
                    tool == "./deploy.sh"
                    and first
                    and first[0].isalpha()
                    and first not in deploy
                ):
                    problems.append(
                        f"{f}:{lineno}: ./deploy.sh {first}: no such command"
                    )
                flags = {a.split("=")[0] for a in args if a.startswith("--")}
                known = (
                    install_flags
                    if tool == "bash install.sh"
                    else verify_flags
                    if tool == "./verify.sh"
                    else None
                )
                for fl in sorted(flags - (known or flags)):
                    problems.append(f"{f}:{lineno}: {tool} {fl}: no such flag")
    return problems


def check_failure_keys() -> list[str]:
    """Every installer failure key (install/FAILURES.md) has its TROUBLESHOOTING section."""
    keys = re.findall(
        r"^\| `([a-z-]+)` \|", (ROOT / "install/FAILURES.md").read_text(), re.M
    )
    have = anchors(ROOT / "docs/guides/TROUBLESHOOTING.md")
    return [
        f"install/FAILURES.md: key {k} has no '### {k}' in TROUBLESHOOTING.md"
        for k in keys
        if k not in have
    ]


def block(file: str, name: str) -> str:
    lines = (ROOT / file).read_text().splitlines()
    for i, line in enumerate(lines):
        if line.strip() == f"<!-- doc-run: {name} -->":
            j = i + 1
            while not FENCE.match(lines[j].strip()):
                j += 1
            k = j + 1
            while not FENCE.match(lines[k].strip()):
                k += 1
            return "\n".join(lines[j + 1 : k]) + "\n"
    raise SystemExit(f"{file}: no block named {name}")


# README's two install blocks are INSTALL.md's, word for word (the Incus walk-throughs run INSTALL.md's).
SAME_BLOCKS = [
    (("README.md", "quickstart"), ("docs/guides/INSTALL.md", "local-install")),
    (("README.md", "quickstart-server"), ("docs/guides/INSTALL.md", "server-install")),
]


def check_same_blocks() -> list[str]:
    return [
        f"{a[0]} block {a[1]} differs from {b[0]} block {b[1]}"
        for a, b in SAME_BLOCKS
        if block(*a) != block(*b)
    ]


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "all"
    files = argv[1:] or DOCS
    if mode == "block":
        sys.stdout.write(block(argv[1], argv[2]))
        return 0
    problems: list[str] = []
    if mode in ("all", "links", "external"):
        problems += check_links(files, external=mode == "external")
    if mode in ("all", "commands"):
        problems += check_commands(files)
    if mode == "all":
        problems += check_failure_keys()
        problems += check_same_blocks()
    for p in problems:
        print(p)
    if not problems:
        print(f"doc_check: {len(files)} files, links and commands ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
