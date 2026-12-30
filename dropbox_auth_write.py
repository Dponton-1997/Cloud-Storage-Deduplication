import os
import sys
import webbrowser
from getpass import getpass
from dropbox import DropboxOAuth2FlowNoRedirect

flow = DropboxOAuth2FlowNoRedirect(
    os.environ["DROPBOX_APP_KEY"],
    os.environ["DROPBOX_APP_SECRET"],
    token_access_type="offline",
    scope=[
        "files.metadata.read",
        "files.content.read",
        "files.content.write"
    ]
)

url = flow.start()
print(url, file=sys.stderr)
webbrowser.open(url)

code = getpass("Enter authorization code: ").strip()
result = flow.finish(code)

if not result.refresh_token:
    raise SystemExit("ERROR: No refresh token returned.")

print(result.refresh_token)
