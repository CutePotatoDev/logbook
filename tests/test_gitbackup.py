"""Git backup: flat ADIF files per year, commit only on change, push to the repository (GitHub).
The local repository is internal: data/git-backup next to the database (here tmp_path)."""
import json
import subprocess

import pytest

from tests.test_api import qso


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def bare(path, branch="main"):
    subprocess.run(["git", "init", "-q", "--bare", "-b", branch, str(path)], check=True)
    return path


def test_settings_validation(client, tmp_path):
    url = "/api/git-backup"
    v = client.get(url).json()
    assert v["config"] == {"enabled": False, "remote": "", "github": None} and v["status"] == {} and v["key"] is None
    bad = [
        {"enabled": True, "remote": ""},                                     # on, but nowhere to send it
        {"enabled": True, "remote": "-oProxyCommand=evil"},
        {"enabled": True, "remote": "ext::sh -c touch% /tmp/x"},
        {"enabled": True, "remote": "not a url"},
    ]
    for cfg in bad:
        r = client.put(url, json=cfg)
        assert r.status_code == 422 and r.json()["detail"].startswith("Repository"), cfg
    assert client.post(url + "/run").status_code == 409                    # still switched off


def test_commit_only_on_change_and_push(client, lb, tmp_path):
    repo, remote = tmp_path / "git-backup", bare(tmp_path / "remote.git")
    url = f"/api/logbooks/{lb['id']}/qsos"
    client.post(url, json=qso())
    client.post(url, json=qso(call="ok1abc", qso_date="2025-06-01"))

    r = client.put("/api/git-backup", json={"enabled": True, "remote": str(remote)})
    assert r.status_code == 200, r.text
    st = r.json()["status"]
    assert st["ok"] and st["changed"] and st["pushed"] is True and st["qsos"] == 2, st
    files = sorted(p.name for p in (repo / "logbook").iterdir())
    assert files == ["README.md", "logbook.json", "qsos-2025.adi", "qsos-2026.adi", "settings.json"]
    assert json.loads((repo / "logbook" / "settings.json").read_text())["git_backup"]["remote"] == str(remote)
    assert json.loads((repo / "logbook" / "logbook.json").read_text())["my_gridsquare"] == "KO24pq"
    lines = (repo / "logbook" / "qsos-2026.adi").read_text().splitlines()
    assert lines[-1].startswith("<CALL:6>DL1ABC ") and lines[-1].endswith("<EOR>")   # one QSO per line
    assert "created_timestamp" not in (repo / "logbook" / "qsos-2026.adi").read_text().lower()
    assert git(remote, "log", "--oneline", "main").count("\n") == 1                   # pushed

    st = client.post("/api/git-backup/run").json()["status"]                 # nothing changed: no commit
    assert st["ok"] and not st["changed"]
    assert git(repo, "log", "--oneline").count("\n") == 1

    client.post(url, json=qso(call="sp2xyz", time_on="13:00"))              # one more QSO in 2026
    st = client.post("/api/git-backup/run").json()["status"]
    assert st["changed"] and st["pushed"] is True
    changed = git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert changed == ["logbook/qsos-2026.adi"]                              # only that year's file
    assert git(remote, "log", "--oneline", "main").count("\n") == 2


def test_push_failure_is_reported_and_retried(client, lb, tmp_path):
    remote = tmp_path / "later.git"
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso())
    st = client.put("/api/git-backup", json={"enabled": True, "remote": str(remote)}).json()["status"]
    assert not st["ok"] and "Repository not found" in st["error"] and st["pushed"] is False and st["commit"]
    bare(remote)                                                             # the repository appears
    st = client.post("/api/git-backup/run").json()["status"]
    assert st["ok"] and not st["changed"] and st["pushed"] is True          # waiting commit sent now


def test_import_commits_state_before(client, lb, tmp_path):
    from tests.test_adif import SAMPLE
    client.put("/api/git-backup", json={"enabled": True, "remote": str(bare(tmp_path / "remote.git"))})
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso())
    r = client.post(f"/api/logbooks/{lb['id']}/import/adif?dry_run=false", content=SAMPLE.encode())
    assert r.status_code == 200, r.text
    assert "(before import)" in git(tmp_path / "git-backup", "log", "--format=%s").splitlines()[0]


def test_never_commits_into_a_parent_repo(client, lb, tmp_path):
    git(tmp_path, "init", "-q")                                              # the data folder is inside a repo
    st = client.put("/api/git-backup", json={"enabled": True, "remote": str(bare(tmp_path / "r.git"))}).json()["status"]
    assert st["ok"], st
    assert (tmp_path / "git-backup" / ".git").is_dir()                       # its own repository
    assert subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True).returncode != 0


def test_github_name_and_key(client, lb, tmp_path):
    from app import gitbackup
    for given in ("LY7LS/logbook-backup", "https://github.com/LY7LS/logbook-backup",
                  "https://github.com/LY7LS/logbook-backup.git", "git@github.com:LY7LS/logbook-backup.git"):
        cfg = client.put("/api/git-backup", json={"enabled": False, "remote": given}).json()["config"]
        assert cfg["remote"] == "git@github.com:LY7LS/logbook-backup.git", given
        assert cfg["github"] == "LY7LS/logbook-backup"

    v = client.post("/api/git-backup/key").json()                           # access key made on the page
    assert v["key"].startswith("ssh-ed25519 ") and v["key"].endswith(" logbook-backup")
    key = gitbackup.key_file()
    assert key.exists() and oct(key.stat().st_mode & 0o777) == "0o600"
    assert "PRIVATE" not in json.dumps(client.get("/api/git-backup").json())
    cmd = gitbackup._ssh_command()
    assert f"-i {key}" in cmd and "IdentitiesOnly=yes" in cmd and "github_known_hosts" in cmd and "BatchMode=yes" in cmd
    assert client.post("/api/git-backup/key").json()["key"] != v["key"]    # a new key replaces the old one

    # the private key is never committed
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso())
    st = client.put("/api/git-backup", json={"enabled": True, "remote": str(bare(tmp_path / "r.git"))}).json()["status"]
    assert st["ok"] and st["changed"], st
    tracked = git(tmp_path / "git-backup", "ls-files").split()
    assert tracked and all(f.startswith("logbook/") for f in tracked) and not any("key" in f for f in tracked)


def test_remote_with_its_own_commits(client, lb, tmp_path):
    """A repository made on GitHub with a README: the backup goes on top of it."""
    remote, other = bare(tmp_path / "remote.git"), tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(remote), str(other)], check=True, capture_output=True)
    (other / "README.md").write_text("made on GitHub\n")
    git(other, "add", "README.md")
    git(other, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Initial commit")
    git(other, "push", "-q", "origin", "main")
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso())
    st = client.put("/api/git-backup", json={"enabled": True, "remote": str(remote)}).json()["status"]
    assert st["ok"] and st["pushed"] is True, st
    assert git(remote, "log", "--format=%s", "main").splitlines()[1] == "Initial commit"
    assert "logbook/qsos-2026.adi" in git(remote, "ls-tree", "-r", "--name-only", "main")
    assert "README.md" in git(remote, "ls-tree", "--name-only", "main")


def test_errors_are_explained():
    from app import gitbackup
    cases = {
        "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.": "deploy key",
        "ERROR: The key you are authenticating with has been marked as read only.": "Allow write access",
        "ERROR: Repository not found.\nfatal: Could not read from remote repository.": "Repository not found",
        "ssh: Could not resolve hostname github.com: Temporary failure": "network",
    }
    for err, hint in cases.items():
        with pytest.raises(RuntimeError, match=hint):
            gitbackup._ok(subprocess.CompletedProcess([], 128, "", err), "git push")
