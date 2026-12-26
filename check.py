#!/usr/bin/env python3
"""Check the exact public files in isolation. Optionally package those files for release."""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from providers import providers

ROOT = Path(__file__).resolve().parent
PUBLIC = """
.github/workflows/check.yml .gitignore LICENSE README.md AGENTS.md CLAUDE.md AI-SETUP.md
chat.py media.py models.py providers.py providers.example.json server.py start.command
web/index.html web/app.css web/app.js web/participants.js web/claude.svg web/gpt.svg
test_chat.py test_participants.py check.py
""".split()


def scan():
    private = [
        re.compile(r"/(?:Users|home)/[a-zA-Z]|[A-Z]:\\Users\\[a-zA-Z]"),
        re.compile(r"\b(?:sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[a-zA-Z0-9]{20,}|github_pat_\w{20,})"),
        re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    ]
    words = Path.home() / ".config/threesome/private-words"
    if words.is_file():
        private.extend(re.compile(line.strip(), re.I) for line in words.read_text(encoding="utf-8").splitlines()
                       if line.strip() and not line.lstrip().startswith("#"))
    for name in PUBLIC:
        path = ROOT / name
        expected = ROOT / ("AGENTS.md" if name == "CLAUDE.md" and path.is_symlink() else name)
        if path.resolve() != expected or not path.is_file():
            raise SystemExit(f"Missing file or unexpected link: {name}")
        text = path.read_text(encoding="utf-8")
        if name == "CLAUDE.md" and text != (ROOT / "AGENTS.md").read_text(encoding="utf-8"):
            raise SystemExit("CLAUDE.md and AGENTS.md must agree.")
        if any(pattern.search(text) for pattern in private):
            raise SystemExit(f"Private marker found in {name}")
    providers(ROOT / "providers.example.json")
    if (ROOT / ".git").exists() and shutil.which("git"):
        print(f"Checking Git paths in {ROOT}", flush=True)
        paths = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", "--cached",
                                         "--others", "--exclude-standard"]).decode().split("\0")
        unexpected = set(paths) - set(PUBLIC) - {""}
        if unexpected:
            raise SystemExit(f"Review {len(unexpected)} unexpected Git path(s) before release.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", action="store_true", help="Build dist/threesome.zip after checks pass")
    args = parser.parse_args()
    scan()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "threesome"
        for name in PUBLIC:
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
            if name == "start.command":
                target.chmod(0o755)
        if shutil.which("node"):
            for name in ("web/app.js", "web/participants.js"):
                subprocess.run(["node", "--check", name], cwd=folder, check=True)
        subprocess.run([sys.executable, "-m", "unittest"], cwd=folder, check=True)
        if args.pack:
            output = ROOT / "dist/threesome.zip"
            output.parent.mkdir(exist_ok=True)
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                for name in PUBLIC:
                    archive.write(folder / name, "threesome/" + name)
            print(f"Packed {len(PUBLIC)} files into {output.relative_to(ROOT)}")
    print("Offline checks passed.")


if __name__ == "__main__":
    main()
