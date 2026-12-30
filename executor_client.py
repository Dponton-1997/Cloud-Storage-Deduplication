import os
import dropbox

def executor_client():
    required = [
        "DROPBOX_APP_KEY",
        "DROPBOX_APP_SECRET",
        "DROPBOX_WRITE_REFRESH_TOKEN"
    ]

    missing = [
        name for name in required
        if not os.environ.get(name)
    ]

    if missing:
        raise RuntimeError(
            "Missing environment variables: "
            + ", ".join(missing)
        )

    return dropbox.Dropbox(
        oauth2_refresh_token=os.environ[
            "DROPBOX_WRITE_REFRESH_TOKEN"
        ],
        app_key=os.environ["DROPBOX_APP_KEY"],
        app_secret=os.environ["DROPBOX_APP_SECRET"],
        scope=[
            "files.metadata.read",
            "files.content.read",
            "files.content.write"
        ],
        max_retries_on_error=0
    )

if __name__ == "__main__":
    client = executor_client()
    client.check_and_refresh_access_token()
    print("EXECUTOR AUTHENTICATION PASSED")
    print("No cloud files modified.")
