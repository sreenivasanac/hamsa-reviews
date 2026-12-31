"""The deploy scripts against stand-ins for ssh, systemd and nginx: v1 must be able to start again whatever goes wrong."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
V1_UNIT, V1_SITE = "ExecStart=/usr/bin/python3 server.py\n", "the v1 site\n"
STUBS = {
    "sudo": 'exec "$@"',
    # as the real one: silent about the exit status unless told, and a line without a number for a program that is not there
    "systemd-analyze": 'for u; do :; done; echo "$*" >> "$LOG.verify"; P=$(sed -n "s/^ExecStart=\\([^ ]*\\).*/\\1/p" "$u" | sed "s#^/home/agent#$HOME#"); '
                       '[ "$FAIL" != unit ] && [ -x "$P" ] || { echo "real-reviews.service: Command $P is not executable: No such file or directory"; [ "$2" != --recursive-errors=no ]; }',
    "sleep": "exit 0",
    "nginx": 'echo "nginx $*" >> "$LOG"; [ "$FAIL" != nginx ] || ! grep -q "api/job" "$CUTOVER_ROOT/etc/nginx/sites-available/reviews.pragnyalabs.com.conf"',
    "systemctl": 'echo "systemctl $*" >> "$LOG"',
    # 8049 is the trial beside v1
    "curl": 'for u; do :; done; case "$u" in *:8049/api/health) [ "$FAIL" != trial ];; *:8040/api/health) [ "$FAIL" != start ];; '
            '*:8049/) echo "<div id=\\"root\\"></div>";; *) F=${u#http://127.0.0.1:}; cat "$SERVED/${F%%\\?*}";; esac',
}


def serve_briefs(folder, count, photos=True):
    """What a server on one port answers: a directory of `count` briefs, each with a photo."""
    shutil.rmtree(folder, ignore_errors=True)
    answers = {"directory": json.dumps({"results": [{"place_key": f"P{n}", "name": f"Shop {n}"} for n in range(count)]})}
    for n in range(count):
        answers[f"result/P{n}"] = json.dumps({"brief": {"genuine_photo_strip": [{"photo_id": f"f{n}"}]}})
        answers |= {f"photos/f{n}": "jpeg"} if photos else {}
    for path, text in answers.items():
        (folder / "api" / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / "api" / path).write_text(text)


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def server(tmp_path):
    home, root = tmp_path / "home", tmp_path / "root"
    app, new = home / "apps/real-reviews", home / "apps/real-reviews-v2"

    def stage():
        script(new / ".venv/bin/uvicorn", "exec /bin/sleep 30")
        for path, text in {new / "data/hamsa.db": "seed", new / "data/photos/f0": "jpeg", app / "data/hamsa.db-wal": "of a failed try", new / "backend/app.py": "v2"}.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        shutil.copytree(REPO / "deploy", new / "deploy", dirs_exist_ok=True)
        (new / "deploy/showcase.txt").write_text("# approved\n" + "".join(f"P{n} Shop {n}\n" for n in range(4)))

    for name, body in STUBS.items():
        script(tmp_path / "bin" / name, body)
    script(home / ".local/bin/uv", '[ "$FAIL" != sync ] || [ "$(basename "$PWD")" = real-reviews-v2 ]')
    for path, text in {app / "server.py": "v1", app / ".env": "TREG_TOKEN=x", app / "data/results/old.json": "{}",
                       root / "etc/systemd/system/real-reviews.service": V1_UNIT,
                       root / "etc/nginx/sites-available/reviews.pragnyalabs.com.conf": V1_SITE}.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def cut_over(fail=""):
        stage()
        serve_briefs(tmp_path / "served/8049", {"seed": 1, "stranger": 5}.get(fail, 3), photos=fail != "photos")
        serve_briefs(tmp_path / "served/8040", 4 if fail == "roster" else 3)
        env = {"SERVED": str(tmp_path / "served"), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "HOME": str(home), "CUTOVER_ROOT": str(root), "LOG": str(tmp_path / "log"), "FAIL": fail}
        return subprocess.run(["sh", new / "deploy/cutover-server.sh"], env=env, capture_output=True, text=True, timeout=30, check=False)

    cut_over.app, cut_over.root, cut_over.log = app, root, tmp_path / "log"
    return cut_over


def installed(server):
    return ((server.root / "etc/systemd/system/real-reviews.service").read_text(), (server.root / "etc/nginx/sites-available/reviews.pragnyalabs.com.conf").read_text())


def test_the_first_cutover_swaps_v2_in_and_keeps_what_v1_had(server):
    done = server()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "uvicorn hamsa_backend.app:app" in installed(server)[0] and "location ^~ /api/job/" in installed(server)[1]
    assert (server.app / "backend/app.py").exists() and not (server.app / "server.py").exists()
    assert [(server.app / f).read_text() for f in (".env", "data/results/old.json", "data/hamsa.db")] == ["TREG_TOKEN=x", "{}", "seed"]
    assert (server.app.parents[1] / "backups/real-reviews-v1/app/server.py").exists()
    data = server.app / "data"
    modes = {p.relative_to(server.app).as_posix(): oct(p.stat().st_mode & 0o777) for p in (data, data / "photos", data / "hamsa.db", data / "photos/f0")}
    assert modes == {"data": "0o700", "data/photos": "0o700", "data/hamsa.db": "0o600", "data/photos/f0": "0o600"}
    # one copy of the database, and no journal of an earlier one beside it
    assert [p.relative_to(server.app).as_posix() for p in server.app.rglob("hamsa.db*")] == ["data/hamsa.db"]


@pytest.mark.parametrize("fail", ["trial", "seed", "stranger", "photos", "unit"])
def test_a_v2_that_does_not_work_never_touches_v1(server, fail):
    assert server(fail).returncode == 1
    assert installed(server) == (V1_UNIT, V1_SITE) and (server.app / "server.py").exists()
    assert not server.log.exists()  # neither the service nor nginx was restarted


def test_a_seed_with_an_unapproved_business_is_named(server):
    assert "Not on the approved list (deploy/showcase.txt): P4 Shop 4" in server("stranger").stderr


@pytest.mark.parametrize("fail", ["nginx", "sync", "start", "roster"])
def test_a_failed_switch_puts_v1_back(server, fail):
    failed = server(fail)
    assert failed.returncode == 1 and "Putting v1 back" in failed.stdout, failed.stdout + failed.stderr
    assert installed(server) == (V1_UNIT, V1_SITE)
    assert (server.app / "server.py").read_text() == "v1" and not (server.app / "backend").exists()
    assert (server.app / ".env").exists() and "systemctl restart real-reviews" in server.log.read_text()
    again = server()
    assert again.returncode == 0, again.stdout + again.stderr


@pytest.mark.parametrize("ready", [False, True])
def test_an_ordinary_deploy_refuses_to_copy_over_v1(tmp_path, ready):
    log = tmp_path / "log"
    shutil.copytree(REPO / "deploy", tmp_path / "repo/deploy")
    shutil.copy(REPO / "deploy.sh", tmp_path / "repo/deploy.sh")
    (tmp_path / "repo/frontend/dist").mkdir(parents=True)
    (tmp_path / "repo/frontend/dist/index.html").write_text("x")
    for name, body in {"ssh": f'echo ssh >> "{log}"; exit {0 if ready else 1}', "rsync": f'echo rsync >> "{log}"', "pnpm": "exit 0"}.items():
        script(tmp_path / "bin" / name, body)
    done = subprocess.run(["sh", tmp_path / "repo/deploy.sh"], env={"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=30, check=False)
    assert ("rsync" in log.read_text()) is ready and (done.returncode == 0) is ready
