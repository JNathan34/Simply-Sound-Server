# Simply Sound Server

Self-host music for [Simply Sound on Android](https://github.com/JNathan34/Simply-Sound). Review listener requests in the web dashboard and let approved users sign in with their email, username or linked Google account.

This is a modified distribution of [Downtify 3.16.1](https://github.com/henriquesebastiao/downtify/tree/6bf6cf4f0fd2090b368431661c80d7fa64c5738b) by Henrique Sebastião and contributors. JNathan34 added the account and approval flows on 1 January 2027. The upstream history, [documentation](UPSTREAM.md) and [AGPL-3.0 license](LICENSE) are included.

## Run the server

Clone this repository and run `docker compose up -d --build`. The dashboard listens on port 8000. Change the initial administrator password before exposing the server and put it behind HTTPS. Use the same HTTPS address in Simply Sound 0.9.0 or newer. New installations use the upstream first-run account described in [the original documentation](UPSTREAM.md).

**Upgrading a server** Stop the previous container, back up the database and configuration, and preserve all existing mounts, environment variables, network settings and user IDs. The example Compose file points at fresh local directories. Point the replacement at your existing data before starting it. Never run both containers against the same database. Startup adds two tables to the auth database. To roll back, stop the new version and restore the backup with the original image.

## Approve access

1. A listener chooses **Sign up** in the Android app and submits a username, email address and password. The server stores a password hash in a pending request. No account or device token exists yet.
2. Sign in to the web dashboard as an administrator. Go to **Settings → Users → Access requests** and use **Refresh** to check for requests. Check ordinary email addresses with the applicant yourself. This build sends no verification or approval email.
3. Choose **Approve** to create a listener or **Decline** to delete the request. Requests expire after 30 days. An approved listener can log in with email or username. Only administrators can review requests.
4. Set `SIMPLY_ACCOUNT_REQUESTS=false` to close sign-ups. Existing accounts can still sign in. Require authentication and leave password login enabled. Keep upstream browser OIDC auto-provisioning disabled if you require administrator approval for all new accounts.

## Enable Continue with Google

In [Google Cloud](https://console.cloud.google.com/auth/clients), configure the consent screen and create two OAuth clients in the same project. For the published Android build, use package `uk.plexpoint.puffdeck` and signing certificate SHA-1 `1C:D3:E4:4D:E0:31:E7:51:DC:6C:55:08:6D:01:29:53:3B:44:BA:C2`. A custom build needs its own package and signing fingerprint.

Set the web application client ID in `SIMPLY_GOOGLE_WEB_CLIENT_ID` and the Android client ID in `SIMPLY_GOOGLE_ANDROID_CLIENT_ID`. Both are public identifiers. No client secret is needed. Recreate the container to load the values. The Android button appears on an HTTPS server advertising the web client ID. This native flow is separate from the upstream browser OIDC settings.

On first use, choose **Link existing account** and enter the current credentials, or request a new account and wait for approval. Change the default admin password before linking. Google sign-in verifies a single-use challenge and token, binds the Google subject to the account, and imports the name and profile image URL. A manually selected photo on the phone takes priority. Google challenges last five minutes and are scoped to one server process. Use one worker or sticky sessions. Google sign-in does not grant access to a music library on Google.

## Checks

The accounts workflow runs the authentication tests on Linux and builds the Docker image. To run the tests locally, install the packages in `requirements.txt` plus `pytest` and `pytest-asyncio`, then run `python -m pytest tests/test_auth.py tests/test_users.py tests/test_auth_cache.py tests/test_auth_offloop.py`.
