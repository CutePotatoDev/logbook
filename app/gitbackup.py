"""Backups to a git repository (mostly GitHub) as flat text files, so the repository grows only by what changed.

In the repository everything is written to logbook/:
  logbook.json       logbook settings (all fields, also those not on the form)
  settings.json      program settings (git backup)
  qsos-YYYY.adi      the QSOs of one year, one QSO per line, oldest first (qsos-undated.adi: no date)
  README.md          how to restore
A commit is made only when a file changed, in the logbook's own working repository (data/git-backup, managed
here: nothing to set up), and pushed to the repository given in Settings; a push that failed is tried again
on the next run. If the remote has commits of its own
(e.g. a README made on GitHub), the backup is put on top of them.

Access: the logbook makes its own SSH key (data/git/deploy_key, never committed). Added to a GitHub repository
as a deploy key with write access it opens that one repository only, and no password or token is stored.
GitHub's server keys ship with the program (app/data/github_known_hosts, from api.github.com/meta, checked
against the fingerprints GitHub publishes), so a fake server cannot take the push. Other SSH servers are
trusted on first use. Everything is set up from Settings → Backups.
"""
import json
import os
import re
import shlex
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import adif, db

FOLDER = "logbook"
KEY_CONFIG, KEY_STATUS = "git_backup", "git_backup_status"
DEFAULT = {"enabled": False, "remote": ""}
GITHUB_HOSTS = Path(__file__).resolve().parent / "data" / "github_known_hosts"
REMOTE_RE = re.compile(r"^(https?://|ssh://|git://|file://)\S+$|^[\w.-]+@[\w.-]+:\S+$|^/\S*$")
GITHUB_SHORT = re.compile(r"^([\w.-]+)/([\w.-]+?)(\.git)?$")
GITHUB_URL = re.compile(r"^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
README = """# Logbook backup

Written by the logbook's git backup: plain ADIF text, one file per year, one QSO per line.

- `qsos-*.adi`: the QSOs. To restore, open the logbook, then Settings → Import, and import each file.
- `logbook.json`: the logbook settings (name, callsign, grid, …).
- `settings.json`: the program settings (git backup).

Only the primary logbook is backed up here; temporary ones (activations, events) are not.

The access key is not stored here: after a restore, create a new one in Settings → Backups
and add it to this repository as a deploy key.
"""
EXPLAIN = [  # git / ssh message -> what to do
    ("marked as read only", "The access key has no write access: on GitHub, tick “Allow write access” for the deploy key."),
    ("permission to", "The access key has no write access: on GitHub, tick “Allow write access” for the deploy key."),
    ("Permission denied (publickey)", "GitHub did not accept the access key: add it to the repository as a deploy key (step 2)."),
    ("Repository not found", "Repository not found: check the name, and that the access key is added to this repository."),
    ("does not appear to be a git repository", "Repository not found: check the name, and that the access key is added to this repository."),
    ("Could not resolve hostname", "No connection to the git server (is the network down?)."),
    ("Network is unreachable", "No connection to the git server (is the network down?)."),
    ("Connection timed out", "No connection to the git server (is the network down?)."),
    ("REMOTE HOST IDENTIFICATION HAS CHANGED", "The git server's identity did not match: nothing was sent."),
    ("Host key verification failed", "The git server's identity did not match: nothing was sent."),
]

_lock = threading.Lock()


# ---------- settings ----------
def data_dir() -> Path:
    return db.db_path().parent


def repo_dir() -> Path:
    """The working repository the commits are made in before they are pushed."""
    return data_dir() / "git-backup"


def github_name(remote: str) -> str | None:
    m = GITHUB_URL.match(remote or "")
    return f"{m[1]}/{m[2]}" if m else None


def config() -> dict:
    stored = db.get_setting(KEY_CONFIG, {})
    return {k: stored.get(k, v) for k, v in DEFAULT.items()}


def status() -> dict:
    return db.get_setting(KEY_STATUS, {})


def check(cfg: dict) -> dict:
    """Clean and validate a configuration; ValueError with a message for the user."""
    remote = (cfg.get("remote") or "").strip()
    m = GITHUB_SHORT.match(remote) or GITHUB_URL.match(remote)
    if m:                                                    # owner/name or a GitHub address -> SSH address
        remote = f"git@github.com:{m[1]}/{m[2]}.git"
    elif remote and (remote.startswith("-") or "::" in remote or not REMOTE_RE.match(remote)):
        raise ValueError("Repository: give the GitHub repository as owner/name, "
                         "or a git address like git@host:user/logbook.git")
    enabled = bool(cfg.get("enabled"))
    if enabled and not remote:
        raise ValueError("Repository: enter the GitHub repository (owner/name) to back up to")
    return {"enabled": enabled, "remote": remote}


def save(cfg: dict) -> dict:
    cfg = check(cfg)
    db.set_setting(KEY_CONFIG, cfg)
    return cfg


def view() -> dict:
    """Everything the Settings page shows (never the private key)."""
    cfg = config()
    return {"config": {**cfg, "github": github_name(cfg["remote"])},
            "status": status(), "key": public_key()}


# ---------- access key ----------
def key_file() -> Path:
    d = data_dir() / "git"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d / "deploy_key"


def public_key() -> str | None:
    pub = key_file().with_name("deploy_key.pub")
    return pub.read_text().strip() if pub.exists() else None


def create_key() -> str:
    """A new ed25519 key pair; the old one stops working."""
    f = key_file()
    f.unlink(missing_ok=True)
    f.with_name("deploy_key.pub").unlink(missing_ok=True)
    r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "logbook-backup", "-f", str(f)],
                       capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError(f"ssh-keygen: {r.stderr.strip()}")
    return public_key()


def _ssh_command() -> str:
    known = f"{key_file().with_name('known_hosts')} {GITHUB_HOSTS}"   # new hosts are written to the first file
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "StrictHostKeyChecking=accept-new",
           "-o", f"UserKnownHostsFile={known}"]
    if key_file().exists():
        cmd += ["-i", str(key_file()), "-o", "IdentitiesOnly=yes"]
    return shlex.join(cmd)


# ---------- git ----------
def _git(repo: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_SSH_COMMAND": _ssh_command()}
    return subprocess.run(["git", "-c", "protocol.ext.allow=never", "-C", str(repo), *args],
                          capture_output=True, text=True, timeout=timeout, env=env)


def _ok(r: subprocess.CompletedProcess, what: str) -> subprocess.CompletedProcess:
    if r.returncode:
        text = (r.stderr or r.stdout).strip()
        for needle, advice in EXPLAIN:
            if needle.lower() in text.lower():
                raise RuntimeError(advice)
        lines = [l for l in text.splitlines() if l.strip()]
        raise RuntimeError(f"{what}: {lines[-1] if lines else 'git failed'}")
    return r


def _ident(repo: Path) -> list[str]:
    return [] if _git(repo, "config", "user.email").stdout.strip() else \
        ["-c", "user.name=Logbook", "-c", "user.email=logbook@localhost"]


def _write_files(repo: Path) -> int:
    """Write the primary logbook and the settings to repo/logbook/ (temporary logbooks are left out)."""
    out = repo / FOLDER
    out.mkdir(exist_ok=True)
    with db.connect() as con:
        pid = db.logbook_roles(con)[0]
        lb = con.execute("SELECT * FROM logbooks WHERE id=?", (pid,)).fetchone()
        rows = [dict(r) for r in con.execute(
            "SELECT * FROM qsos WHERE logbook_id=? ORDER BY qso_date, time_on, id", (lb["id"],))] if lb else []
    settings = {k: v for k, v in db.all_settings().items() if k not in (KEY_STATUS, "active_logbook")}
    files = {"README.md": README,
             "settings.json": json.dumps(settings, indent=1, ensure_ascii=False, sort_keys=True) + "\n"}
    if lb:
        files["logbook.json"] = json.dumps(dict(lb), indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        years: dict[str, list] = {}
        for q in rows:
            years.setdefault((q.get("qso_date") or "")[:4] or "undated", []).append(q)
        for y, qs in years.items():
            files[f"qsos-{y}.adi"] = adif.write(qs, stamp=False)
    for f in out.glob("qsos-*.adi"):                 # a year with no QSOs left
        if f.name not in files:
            f.unlink()
    if not lb:
        (out / "logbook.json").unlink(missing_ok=True)
    for name, text in files.items():
        f = out / name
        if not f.exists() or f.read_text(encoding="utf-8") != text:
            f.write_text(text, encoding="utf-8")
    return len(rows)


def commit(reason: str = "hourly") -> dict:
    """Write the files and commit them if anything changed. Returns {commit, changed, qsos}."""
    repo = repo_dir()
    repo.mkdir(parents=True, exist_ok=True)
    top = _git(repo, "rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.strip()).resolve() != repo.resolve():   # never commit into a parent repo
        _ok(_git(repo, "init", "-q", "-b", "main"), "git init")
    n = _write_files(repo)
    _ok(_git(repo, "add", "-A", "--", FOLDER), "git add")
    if _git(repo, "diff", "--cached", "--quiet", "--", FOLDER).returncode == 0:
        return {"commit": None, "changed": False, "qsos": n}
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    _ok(_git(repo, *_ident(repo), "commit", "-q", "-m", f"Logbook backup {when}: {n} QSOs ({reason})",
             "--", FOLDER), "git commit")
    return {"commit": _git(repo, "rev-parse", "--short", "HEAD").stdout.strip(), "changed": True, "qsos": n}


def push() -> None:
    cfg = config()
    repo = repo_dir()
    has = _git(repo, "remote", "get-url", "origin")
    if has.returncode:
        _ok(_git(repo, "remote", "add", "origin", cfg["remote"]), "git remote")
    elif has.stdout.strip() != cfg["remote"]:
        _ok(_git(repo, "remote", "set-url", "origin", cfg["remote"]), "git remote")
    r = _git(repo, "push", "-q", "-u", "origin", "HEAD", timeout=120)
    if r.returncode and re.search(r"fetch first|non-fast-forward|\[rejected\]", r.stderr):
        # the remote has commits of its own (a README made on GitHub, another computer): build on top of them
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        _ok(_git(repo, "fetch", "-q", "origin", branch, timeout=120), "git fetch")
        rb = _git(repo, *_ident(repo), "rebase", "-q", "FETCH_HEAD", timeout=60)
        if rb.returncode:
            _git(repo, "rebase", "--abort")
            raise RuntimeError("The repository has other changes to the logbook/ folder; "
                               "use an empty repository (or another one) for this logbook")
        r = _git(repo, "push", "-q", "-u", "origin", "HEAD", timeout=120)
    _ok(r, "git push")


def run(reason: str = "hourly", do_push: bool = True) -> dict | None:
    """One backup run. The status shown in Settings: last commit, and pushed = True (in the repository)
    or False (waiting to be sent)."""
    cfg = config()
    if not cfg["enabled"]:
        return None
    with _lock:
        prev = status()
        st = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), "reason": reason,
              "commit": prev.get("commit"), "pushed": prev.get("pushed")}
        try:
            c = commit(reason)
            st.update(qsos=c["qsos"], changed=c["changed"])
            if c["commit"]:
                st.update(commit=c["commit"], pushed=False)
            if do_push:
                push()
                st["pushed"] = True
                st["commit"] = _git(repo_dir(), "rev-parse", "--short", "HEAD").stdout.strip()  # after a rebase
            st["ok"] = True
        except subprocess.TimeoutExpired:
            st.update(ok=False, error="git took too long (is the network down?)")
        except (RuntimeError, OSError) as err:
            st.update(ok=False, error=str(err))
        db.set_setting(KEY_STATUS, st)
        return st


def commit_now(reason: str) -> bool:
    """Commit the state before an import / delete; True when it should be pushed afterwards (run())."""
    if not config()["enabled"]:
        return False
    run(reason, do_push=False)
    return True
