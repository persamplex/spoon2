# Spoon2 Windows Bridge

Requires Windows, Chrome and Python 3.10+ with the `py` launcher.

## Start from CMD

From this directory, run:

```cmd
Start-Spoon2.cmd
```

Sign in to the Spoon2 panel, add or select a device, then use **Show connection
key** to copy its key. Paste it when the launcher prompts. It includes the
server address, device ID and device secret. The launcher installs its Python
dependency on first run. A successful connection saves the encrypted profile
under `%LOCALAPPDATA%\Spoon2\connection.dpapi` for the same Windows account.
Later runs use it automatically. Stop the bridge with Ctrl+C.

Use `Start-Spoon2.cmd --setup` to replace the saved connection. The old profile
is replaced after the new connection authenticates.

The explicit Python command with `--server` and optional `--device-id` still
works for installations that configure the bridge manually.

## Chrome

The bridge uses Chrome already listening on `127.0.0.1:9222`, or starts Chrome
with the dedicated `%LOCALAPPDATA%\Spoon2\ChromeProfile` profile. The launcher
accepts `--chrome`, `--profile`, and `--cdp-url` overrides. Keep the debugging
port local. The normal Chrome profile and the dedicated profile have separate
sign-ins and site data.
