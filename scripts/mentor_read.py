"""Read the scoped Mentor API from Codex Cloud. Never print the network secret."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

BASE = "https://xaana.club/api/mentor/v1/"
ROUTES = ("plan", "messages", "media", "timeline", "updates")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read(route, after=None):
    if route not in ROUTES and not re.fullmatch("media/[0-9a-f]{32}", route):
        raise ValueError("Invalid resource")
    token = os.environ.get("XAANA_MENTOR_TOKEN")
    if not token:
        raise RuntimeError("Configure XAANA_MENTOR_TOKEN as a network secret for xaana.club")
    headers = {"Authorization": "Bearer " + token}
    if after:
        headers["X-After"] = after
    request = urllib.request.Request(BASE + route, headers=headers)
    return urllib.request.build_opener(NoRedirect).open(request, timeout=30)


def fetch(route, after=None):
    with read(route, after) as response:
        if response.headers.get_content_type() != "application/json":
            raise RuntimeError("Unexpected response from Xaana")
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=(*ROUTES, "check", "download"))
    parser.add_argument("--after", help="cursor or ISO timestamp with UTC offset")
    parser.add_argument("--media-id")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.route == "download":
        if not args.media_id or not args.out:
            parser.error("download needs --media-id and --out (new file)")
        with read("media/" + args.media_id) as r:
            if r.headers.get("Content-Disposition") != "attachment":
                raise RuntimeError("Unexpected download response")
            import shutil
            with args.out.open("xb") as f:
                shutil.copyfileobj(r, f)
        return
    if args.route == "check":
        plan = fetch("plan")
        result = {k: len(plan[k]) for k in ("books", "sessions", "study_log", "exams")}
        for route in ("messages", "media"):
            count = 0
            cursor = None
            while True:
                batch = fetch(route, cursor)
                count += len(batch["items"])
                if not batch["has_more"]:
                    break
                cursor = batch["cursor"]
            result[route] = count
    else:
        result = fetch(args.route, args.after)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        sys.exit(f"Mentor API returned HTTP {error.code}")
    except urllib.error.URLError:
        sys.exit("Mentor API connection failed. Check HTTPS policy for xaana.club.")
