#!/usr/bin/env python3
"""Prompt for an Azure DevOps PAT and save it to $PAPERCLIP_HOME/.secrets/azdo_pat.

Called by claude_login.sh (the ingress login menu) as the node user, so the
agents, which also run as node, can read the file. The file holds only the
PAT, with no trailing newline.
"""

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request

from masked_input import read_secret

SECRETS_DIR = os.path.join(os.environ["PAPERCLIP_HOME"], ".secrets")
PAT_FILE = os.path.join(SECRETS_DIR, "azdo_pat")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # a redirect means "sign in"; report it, don't follow it


def check(org, pat):
    """Test the PAT. Returns "accepted", "rejected", "no-org" or "unknown".

    A bad PAT isn't always a 401: a malformed one is treated as no login at
    all, which gets a redirect to the sign-in page, or, in an organization
    with public projects, a 200 for the anonymous user.
    """
    auth = base64.b64encode(f":{pat}".encode()).decode()
    request = urllib.request.Request(
        f"https://dev.azure.com/{org}/_apis/connectionData",
        headers={"Authorization": f"Basic {auth}"},
    )
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as response:
            user = json.load(response)["authenticatedUser"]
        anonymous = user["descriptor"].startswith("System:PublicAccess")
        return "rejected" if anonymous else "accepted"
    except urllib.error.HTTPError as error:
        if error.code in (301, 302, 303, 307, 401):
            return "rejected"
        if error.code == 404:
            return "no-org"
        print(f"Azure DevOps answered with HTTP status {error.code}.")
    except (OSError, ValueError, KeyError) as error:
        print(f"No usable answer from Azure DevOps: {error}")
    return "unknown"


def save(pat):
    os.makedirs(SECRETS_DIR, mode=0o700, exist_ok=True)
    # Write then rename, so an agent never reads a half-written PAT.
    tmp = PAT_FILE + ".new"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(pat)
    os.replace(tmp, PAT_FILE)


def main():
    pat = read_secret("Paste the PAT, then press Enter (Ctrl-C cancels): ")
    if pat is None:
        print("Cancelled; nothing changed.")
        return 1
    if not pat.isascii():
        print("That contains characters a PAT can't have. Nothing changed.")
        return 1

    org = input("Organization to test it against (dev.azure.com/<name>, Enter to skip): ").strip()
    org = re.sub(r"^(https?://)?dev\.azure\.com/", "", org).split("/")[0]
    if org and not re.fullmatch(r"[A-Za-z0-9-]+", org):
        print("That isn't an organization name. Skipping the test.")
        org = ""

    if org:
        result = check(org, pat)
        if result == "accepted":
            print(f"Azure DevOps accepted the PAT for {org}.")
        elif result == "rejected":
            print(f"Azure DevOps rejected the PAT for {org} (wrong, expired, or for another")
            print("organization). Nothing changed.")
            return 1
        elif result == "no-org":
            print(f"No organization named {org}, so the PAT is untested. Saving it anyway.")
        else:
            print("Couldn't test the PAT. Saving it anyway.")

    save(pat)
    print(f"Saved to {PAT_FILE}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled; nothing changed.")
        sys.exit(1)
