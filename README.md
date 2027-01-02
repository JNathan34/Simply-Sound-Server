<img src="docs/showcase/server-banner.png" alt="Simply Sound Server with the web album library" width="100%">

# Simply Sound Server

Run your own music library in a browser and take it with you on [Simply Sound for Android](https://github.com/JNathan34/Simply-Sound). Invite listeners, review sign-up requests and manage access from one dashboard.

**[Run the server](#run-the-server)** · **[Manage accounts](#existing-accounts)** · **[Get the Android app](https://github.com/JNathan34/Simply-Sound/releases/latest)**

## Inside the web player

<p align="center">
  <a href="docs/showcase/home.png"><img src="docs/showcase/home.png" width="49%" alt="Web home with album spotlight and recent listening"></a>
  <a href="docs/showcase/tracks.png"><img src="docs/showcase/tracks.png" width="49%" alt="Tracks with album artwork, duration and playback controls"></a>
</p>

[Browse the full album grid](docs/showcase/albums.png) · Screenshots from a self-hosted library. Cover art belongs to the respective rights holders.

### Video beside lyrics

Desktop lyrics play one muted music video across the background, with a soft blur behind the words. The picture follows playback, seeking and speed changes. Short clips loop. The expand button opens full screen.

Open **Now playing → Lyrics → Add video** to choose a file on this device or enter a direct HTTPS link to a video you have permission to use (MP4, WebM, MOV or M4V in a browser-supported codec). On browsers with folder selection, **Choose folder** matches video filenames such as \`Artist - Title.mp4\` or the song's filename with a video extension. The folder stays available across songs in the current tab until you disconnect it, reload or sign out. Its contents are never uploaded.

Local files stay on the device for this view. A signed-in listener can remember a link privately for that song. Links with a query string are temporary. The browser streams from the host, which sees the request and may buffer or cache data according to its own settings. Simply Sound stores only the link. If no link is selected, an existing library video can play, with cover art as the fallback.

Turn off **Settings → General → Play music videos** to save bandwidth. Mobile layouts, reduced motion and detected cellular or data-saving connections start with art. Choose **Video** to opt in for the current song.

## Run the server

Clone this repository and run `docker compose up -d --build`. The dashboard listens on port 8000. Change the initial administrator password before exposing the server and put it behind HTTPS. Use the same HTTPS address in Simply Sound 0.9.0 or newer. New installations use the upstream first-run account described in [the original documentation](UPSTREAM.md).

**Upgrading a server** Stop the previous container, back up the database and configuration, and preserve all existing mounts, environment variables, network settings and user IDs. The example Compose file points at fresh local directories. Point the replacement at your existing data before starting it. Never run both containers against the same database. Startup creates missing account and profile tables in the auth database. To roll back, stop the new version and restore the backup with the original image.

## Existing accounts

Signed-in listeners without an email see **Add your email** when they open the web player or Simply Sound for Android 0.10.40 and later. **Later** dismisses the prompt for that session. On the web, open **Settings → General → Account** to edit your display name, username, email or optional date of birth. On Android, use **Settings → Account**. Email changes require the current password. Email and birthday are excluded from social profiles.

To sign in for the first time without an email, type your username in **Email or username** on the web or **No email yet? Use username** on Android. Enter your own username and password. Adding an email preserves your music, profile and paired devices.

Android and web sign-in use email and password. Code pairing is retired. Under **Settings → Apps**, copy the server address, download the Android app or revoke a connected device. The server display name and icons use Simply Sound. The API keeps the Downtify product identifier for older clients.

## Approve access

1. Configure [email delivery](#password-recovery-by-email) and update both the server and the Android app (0.11.10 or newer). In the browser, reload the sign-up page. Without a configured sender, new signup requests cannot proceed.
2. The listener chooses **Sign up**, enters an email address and username, then selects **Next**. On the next screen they enter the same password twice and select **Send code**. Simply Sound sends a six-digit code to that address. Only after the listener verifies it does the server save a pending request and password hash. Sign-up codes are separate from password resets. Each expires after 10 minutes, five wrong guesses, a successful verification, a successful resend or a server restart. Resends are available after 60 seconds, up to three emails per address per hour.
3. As an administrator, go to **Settings → Users → Access requests**. Requests from before the upgrade are marked **Unverified email** and cannot be approved. Decline those requests so applicants can sign up again. Existing accounts and accounts created directly by an administrator are unaffected.
4. Choose **Approve** to create a listener or **Decline** to delete the request. Requests expire after 30 days. An approved listener can log in with their email and password. Only administrators can review requests.
5. Set `SIMPLY_ACCOUNT_REQUESTS=false` to close sign-ups. Existing accounts can still sign in. Require authentication and leave password login enabled. Keep upstream browser OIDC auto-provisioning disabled if you require administrator approval for all new accounts.

## Profiles, friends and listening rooms

Simply Sound Android 0.10.0 and later use the built-in `POST /api/puffdeck` route. With Android 0.10.17 or newer, signed-in listeners can find each other by username and exchange requests. Search returns a display name, handle, avatar thumbnail and friendship status. Only mutual friends can chat. Room codes still work.

Route both `/api/puffdeck` and its subpaths to the server. Allow 20 MiB uploads. Chat supports text, emoji, library song IDs, photos, GIFs and MP4 video (requires ffprobe). Messages and media are stored in the auth database, readable by the server operator. They are not end-to-end encrypted. Attachments are limited to 256 MiB per sender. Removing a friend or deleting an account clears the conversation for both people. Backups may retain prior content.

With Android 0.10.43 or later, hosts invite accepted friends directly. Friends can join or decline in the app. Rooms show profile thumbnails, and guests need a pending invitation to join. Update both the server and app for this change. Keep authentication enabled. Use one server worker. Rooms live in memory and expire 45 seconds after the host stops checking in.

A friend request shows your display name, username and thumbnail. Only accepted friends can open your full profile or send you songs. Profile photos, banners, bios, pinned song IDs, friendships and shared song IDs stay in the account database. Removing a friend clears the shared inbox between those accounts. The server never proxies audio through a room.

Android 0.10.44 syncs counted plays, recent listening contexts, playback position and queue, and personal preferences through `POST /api/puffdeck/account`. The server checks the authenticated user on every request, including offline retries. The app keeps a per-account offline cache. A new account starts with empty history even on a shared music library. Older unlabelled offline reports are never assigned to the next person signing in.

Android 0.10.16 adds three ordered song pins and an optional listening summary. Existing pinned songs stay first. Listeners always see their own totals. Sharing is off by default and only mutual friends can see shared totals. Songs and artists count distinct entries. Estimated listening time adds the full durations of counted plays, including repeats. No individual play history is shared.

Route this path to Simply Sound Server along with the rest of the API. Remove any separate legacy companion proxy rule after backing up its SQLite file. The old companion database is separate and its friend links are not imported automatically.

## Checks

The accounts workflow runs the authentication tests on Linux and builds the Docker image. To run the tests locally, install the packages in `requirements.txt` plus `pytest` and `pytest-asyncio`, then run `python -m pytest tests/test_auth.py tests/test_users.py tests/test_auth_cache.py tests/test_auth_offloop.py`.

### Password recovery by email

Set `SIMPLY_RESET_FROM` to an address on your verified Resend domain and
`SIMPLY_RESEND_KEY_FILE` to a read-only file containing a domain-restricted
sending key. Keep the file outside the source tree and media directories.
You can also provide the key through `SIMPLY_RESEND_API_KEY`. Restart the
server after configuring it. For Docker Compose, use the container path for the key file and mount the file read-only. Signup shares this mail configuration. Use HTTPS for public deployments.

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

Connect once per Simply Sound account on Android or in the desktop AI DJ tab through [OpenAI device login](https://developers.openai.com/codex/auth/). Device code login needs to be enabled in ChatGPT security or by the workspace admin. Only approve a code initiated on your own phone. The host can access the stored Codex login. Treat the volume and backups like passwords. On Android 0.11.12 and later, go to **Settings → AI** to disconnect before changing servers. If you left during sign-in, tap **Connect ChatGPT** again to resume the same device login. Revoking one device blocks its access without signing out other devices. Disconnect, password reset or account-wide revocation clears the shared login. A single existing active device login migrates automatically. Multiple old logins require reconnecting once. Pending codes and job results remain private to the originating session.

Android 0.10.41 adds conversational replies, optional quick answers and song cards. Ask about music, attach up to six library songs or paste a Simply Sound track link. Choose the source for a mix, then review it before saving. Older apps can still use the original playlist flow.

Each chat request uses the connected listener's Codex allowance. There is no shared key or API fallback. Requests send music metadata, never audio. Personalisation adds the listener's favourite and recent songs and aggregated play history. Disabling it leaves only the conversation and candidate song metadata. Android 0.10.45 saves conversations, playlist drafts and DJ preferences to the listener’s server account via `POST /api/puffdeck/dj/chats`. Previous chats are private to that account and can be deleted individually. Disconnecting ChatGPT removes the connection across devices and keeps saved chats. The server operator can read stored chats. Protect database backups accordingly. Pending sign-ins are temporary. Restarting the server interrupts active requests.

Only explicitly approved playlist saves can enqueue downloads through the existing download service and its permission checks. Use only music you are authorised to download. The server appends successful matches to the owned playlist when the batch finishes. Failed or unmatched songs are omitted.

## Animated profile banners

Android 0.10.39 supports uploading animated GIFs through the profile editor. The server applies the selected crop to every frame, removes metadata, normalises very short delays to 20 ms and loops the result. The maximum upload size is 8 MiB. To limit decoding work, GIFs can have up to 180 frames, 2,048 pixels per side, 2,097,152 pixels per frame and 60 million pixels across all frames. Saved animations are scaled to fit within 2 MiB. Existing JPEG banners and avatars need no migration.


## Credits

Based on [Downtify 3.16.1](https://github.com/henriquesebastiao/downtify/tree/6bf6cf4f0fd2090b368431661c80d7fa64c5738b) by Henrique Sebastião and contributors. JNathan34 added account approvals, social features and Simply Sound integration on 1 January 2027. See the [upstream documentation](UPSTREAM.md) and [AGPL-3.0 licence](LICENSE).
