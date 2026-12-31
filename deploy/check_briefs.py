"""Whether a server on this machine serves the first briefs whole. Usage: check_briefs.py PORT [ROSTER]

Fetches every brief the directory lists and every photo of its strip, and prints one "place_key name" line per brief. With ROSTER, the
file those lines were kept in, the briefs must be the same ones. Every business must be on the approved list, showcase.txt. Exits 1 with the reason otherwise.
"""
import json
import subprocess
import sys
from pathlib import Path

APPROVED = Path(__file__).with_name("showcase.txt")
LEAST_BRIEFS = 3  # the showcase the site opens with


def get(port: str, path: str) -> bytes:
    return subprocess.run(["curl", "-fsS", f"http://127.0.0.1:{port}{path}"], check=True, capture_output=True, timeout=30).stdout


def roster(port: str) -> str:
    listed = json.loads(get(port, "/api/directory?page_size=50"))["results"]
    if len(listed) < LEAST_BRIEFS:
        sys.exit(f"The directory lists {len(listed)} briefs; the site opens with {LEAST_BRIEFS} or more.")
    approved = {line.split()[0] for line in APPROVED.read_text(encoding="utf-8").splitlines() if line.strip()}
    if strangers := [f"{card['place_key']} {card['name']}" for card in listed if card["place_key"] not in approved]:
        sys.exit(f"Not on the approved list (deploy/{APPROVED.name}): {', '.join(strangers)}")
    for card in listed:
        for photo in json.loads(get(port, f"/api/result/{card['place_key']}"))["brief"]["genuine_photo_strip"]:
            if not get(port, f"/api/photos/{photo['photo_id']}"):
                sys.exit(f"A photo of {card['name']} is empty.")
    return "".join(sorted(f"{card['place_key']} {card['name']}\n" for card in listed))


try:
    found = roster(sys.argv[1])
except subprocess.CalledProcessError as e:
    sys.exit(f"{e.cmd[-1]} did not load.")
except (KeyError, TypeError, ValueError) as e:
    sys.exit(f"The server's answer is not a brief: {e!r}")
if len(sys.argv) > 2 and open(sys.argv[2], encoding="utf-8").read() != found:
    sys.exit("The briefs are not the ones that were tried.")
print(found, end="")
