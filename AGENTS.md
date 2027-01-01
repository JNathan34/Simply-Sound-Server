## Simply Sound private preview friend

Keep the private preview conversation and profile current when a change affects shared music, chat cards, attachments, profiles or listening activity. Use the same message formats and renderers as regular friends. Update `downtify/auth/preview_friend.py` and the corresponding `test_private_preview_*` cases in `tests/test_auth.py` when examples change.

The preview is opt-in and bound to an existing account ID. It has no login or public directory entry. Keep real usernames, IDs and media out of the repo. Run `python -m tools.provision_preview --help` for the offline installer. Re-running it with the existing owner's settings refreshes named samples in place and keeps their conversation. For renderer-only changes the stored cards already use the updated view.

Check both the owner and an unrelated listener. Use `/live`, `/last`, `/next`, `/auto`, `/history` and `/samples` in the preview thread to exercise the different states.
