# Simply Sound Server

Self-host music for [Simply Sound on Android](https://github.com/JNathan34/Simply-Sound). Review listener requests in the web dashboard and let approved users sign in with their email and password.

This is a modified distribution of [Downtify 3.16.1](https://github.com/henriquesebastiao/downtify/tree/6bf6cf4f0fd2090b368431661c80d7fa64c5738b) by Henrique Sebastião and contributors. JNathan34 added the account and approval flows on 1 January 2027. The upstream history, [documentation](UPSTREAM.md) and [AGPL-3.0 license](LICENSE) are included.

## Run the server

Clone this repository and run `docker compose up -d --build`. The dashboard listens on port 8000. Change the initial administrator password before exposing the server and put it behind HTTPS. Use the same HTTPS address in Simply Sound 0.9.0 or newer. New installations use the upstream first-run account described in [the original documentation](UPSTREAM.md).

**Upgrading a server** Stop the previous container, back up the database and configuration, and preserve all existing mounts, environment variables, network settings and user IDs. The example Compose file points at fresh local directories. Point the replacement at your existing data before starting it. Never run both containers against the same database. Startup adds five tables to the auth database. To roll back, stop the new version and restore the backup with the original image.

## Existing accounts

Open the server in a browser and choose **Link an existing account**. Enter your existing username, an unused email address and your current password. The address can be attached once and cannot replace an existing or pending address. This keeps your original profile, music and device sessions. Use this flow for the initial administrator too.

Android and web sign-in use email and password. Code pairing is retired. Under **Settings → Apps**, copy the server address, download the Android app or revoke a connected device. The server display name and icons use Simply Sound. The API keeps the Downtify product identifier for older clients.

## Approve access

1. A listener chooses **Sign up** in the Android app or browser and submits a username, email address and password. The server stores a password hash in a pending request. No account or device token exists yet.
2. Sign in to the web dashboard as an administrator. Go to **Settings → Users → Access requests** and use **Refresh** to check for requests. Check ordinary email addresses with the applicant yourself. This build sends no verification or approval email.
3. Choose **Approve** to create a listener or **Decline** to delete the request. Requests expire after 30 days. An approved listener can log in with their email and password. Only administrators can review requests.
4. Set `SIMPLY_ACCOUNT_REQUESTS=false` to close sign-ups. Existing accounts can still sign in. Require authentication and leave password login enabled. Keep upstream browser OIDC auto-provisioning disabled if you require administrator approval for all new accounts.

## Profiles, friends and listening rooms

Simply Sound Android 0.10.0 and later use the built-in `POST /api/puffdeck` route. With Android 0.10.17 or newer, signed-in listeners can find each other by username and exchange requests. Search returns a display name, handle, avatar thumbnail and friendship status. Only mutual friends can chat. Room codes still work.

Route both `/api/puffdeck` and its subpaths to the server. Allow 20 MiB uploads. Chat supports text, emoji, library song IDs, photos, GIFs and MP4 video (requires ffprobe). Messages and media are stored in the auth database, readable by the server operator. They are not end-to-end encrypted. Attachments are limited to 256 MiB per sender. Removing a friend or deleting an account clears the conversation for both people. Backups may retain prior content.

Anyone can host or join a room. Keep authentication enabled. Use one server worker. Rooms live in memory and expire 45 seconds after the host stops checking in.

A friend request shows your display name, username and thumbnail. Only accepted friends can open your full profile or send you songs. Profile photos, banners, bios, pinned song IDs, friendships and shared song IDs stay in the account database. Removing a friend clears the shared inbox between those accounts. The server never proxies audio through a room.

Android 0.10.16 adds three ordered song pins and an optional listening summary. Existing pinned songs stay first. Listeners always see their own totals. Sharing is off by default and only mutual friends can see shared totals. Songs and artists count distinct entries. Estimated listening time adds the full durations of counted plays, including repeats. No individual play history is shared.

Route this path to Simply Sound Server along with the rest of the API. Remove any separate legacy companion proxy rule after backing up its SQLite file. The old companion database is separate and its friend links are not imported automatically.

## Checks

The accounts workflow runs the authentication tests on Linux and builds the Docker image. To run the tests locally, install the packages in `requirements.txt` plus `pytest` and `pytest-asyncio`, then run `python -m pytest tests/test_auth.py tests/test_users.py tests/test_auth_cache.py tests/test_auth_offloop.py`.

### Password recovery by email

Set `SIMPLY_RESET_FROM` to an address on your verified Resend domain and
`SIMPLY_RESEND_KEY_FILE` to a read-only file containing a domain-restricted
sending key. Keep the file outside the source tree and media directories.
You can also provide the key through `SIMPLY_RESEND_API_KEY`. Restart the
server after configuring it. Use HTTPS for public deployments.

The Android and web login screens offer **Forgot password?** when mail is
configured and local login is enabled. A reset requires an approved account
with a linked email. Users with a username and password can link their address
on the web login page. Without access to that mailbox, contact the server owner.

The single server process keeps one code per account in memory. Codes expire
after 10 minutes, five wrong guesses, a successful reset, or a restart.
Wait a minute before requesting another code. Each address can receive three
codes per hour. A successful reset signs out the account on all devices and
sends a confirmation email. Neither email includes a password.

### Log in with your phone

On the web login screen, choose **Log in with QR code**. Scan with the phone
camera, open Simply Sound on Android and check that the numbers match on both
screens. Only approve a login you initiated on a device you control. Device,
time zone and approximate country (when the proxy supplies it) are hints.
No GPS permission is needed.

Use the same server on both devices. The QR holds a single-use request ID
that expires after two minutes. The browser keeps a separate secret in the
open tab. Refreshing or closing the page discards that secret. The phone must
already be signed in and its login must still be valid at redemption.

The production Android app handles the PlexPoint sign-in link directly.
For other hosts, keep the bundled `sign-in/phone.html` and `sign-in/open.js`
available over HTTPS so the phone browser can offer **Open Simply Sound**.
For a custom Android build and domain, update the Android App Link filter,
link parser and `.well-known/assetlinks.json` package and signing fingerprint.

## Personal AI DJ

Android 0.10.38 adds AI DJ in the profile drawer. Use a trusted HTTPS server with individual accounts and a single application worker. The included Compose file installs the official Codex CLI and mounts a dedicated private login volume. For a custom deployment mount a private writable directory outside your shared library and set `SIMPLY_DJ_HOME` to it. Leave the variable unset to disable DJ. Never expose the Codex app-server port or share a host's Codex home.

Each phone connects through [OpenAI device login](https://developers.openai.com/codex/auth/). Device code login needs to be enabled in ChatGPT security or by the workspace admin. Only approve a code initiated on your own phone. The host can access the stored Codex login. Treat the volume and backups like passwords. Disconnect from the waveform button in AI DJ before changing servers. Device revocation removes that device's stored login.

The first source question is local. Follow-up questions and playlist revisions use the connected listener's Codex allowance. There is no shared key or API fallback. Requests send music metadata, never audio. Personalisation adds the listener's favourite and recent songs and aggregated play history. Disabling it leaves only the conversation and candidate song metadata. Drafts and pending sign-ins are temporary. Restarting the server interrupts active requests.

Only explicitly approved playlist saves can enqueue downloads through the existing download service and its permission checks. Use only music you are authorised to download. The server appends successful matches to the owned playlist when the batch finishes. Failed or unmatched songs are omitted.

## Animated profile banners

Android 0.10.39 supports uploading animated GIFs through the profile editor. The server applies the selected crop to every frame, removes metadata, normalises very short delays to 20 ms and loops the result. The maximum upload size is 8 MiB. To limit decoding work, GIFs can have up to 180 frames, 2,048 pixels per side, 2,097,152 pixels per frame and 60 million pixels across all frames. Saved animations are scaled to fit within 2 MiB. Existing JPEG banners and avatars need no migration.
