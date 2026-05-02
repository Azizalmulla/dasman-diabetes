# Dasman Desktop

Windows-first Electron shell for the Dasman Diabetes AI Scientist Workstation.

## Development

Run the normal local stack first:

```bash
make up
```

Then run the desktop shell:

```bash
cd desktop
npm install
npm run dev
```

By default, the desktop shell loads `http://localhost:3000`.

## Private OpenAI Key Build

Do not commit API keys. For the private 3-desktop prototype, `npm run prepare:app:win`
generates a bundled `desktop/resources/dasman-desktop.env` from the repo root `.env`, so the
installer can work without asking users to place config files manually. The desktop shell reads env
values from:

1. repo root `.env`
2. `desktop/.env.local`
3. bundled `resources/dasman-desktop.env`
4. `dasman-desktop.env` next to the packaged `.exe`

You can also provide the key at runtime:

```bash
export DASMAN_DESKTOP_OPENAI_API_KEY="..."
```

When backend sidecar startup is enabled, the desktop shell passes that value to the local backend as
`OPENAI_API_KEY`.

## Backend Sidecar Flag

For now, backend sidecar startup is opt-in while we keep using the existing dev stack:

```bash
export DASMAN_DESKTOP_START_BACKEND=1
export DASMAN_DESKTOP_BACKEND_CWD="../backend"
npm run dev
```

The final installer should bundle a packaged backend runtime instead of requiring Python, Docker, or
manual terminal commands.

## Windows Packaging

Prepare the app icon from a PNG source:

```bash
cd desktop
npm run prepare:icon -- "/absolute/path/to/logo.png"
```

Build an unpacked Windows app directory:

```bash
cd desktop
npm run prepare:app
cd ..
make desktop-pack-win
```

Build a Windows installer:

```bash
cd desktop
npm run prepare:app:win
npm run dist:win
```

The desktop app will start the bundled production frontend automatically when
`desktop/resources/frontend/server.js` exists. If the bundled frontend is missing, it falls back to
`http://localhost:3000` for development.

`npm run prepare:app` also copies backend source and prompt docs into `desktop/resources`. In packaged
mode, Electron will try to start that backend automatically. The desktop backend defaults to a local
SQLite database under the app user data directory and runs workflows synchronously, so the desktop path
does not need Postgres, Redis, or a worker process. `npm run prepare:app:win` also bundles the Windows
embeddable Python runtime and backend dependency wheels into `desktop/resources/backend-runtime`, so the
installer can launch the local backend without a system Python install. For development, set
`DASMAN_DESKTOP_START_BACKEND=1` only when you want Electron to start the sidecar itself.

To disable backend sidecar startup in a packaged app:

```bash
set DASMAN_DESKTOP_DISABLE_BACKEND=1
```

## Runtime Logs

When backend sidecar mode is enabled, backend logs are written under the app user data directory:

- `logs/backend.stdout.log`
- `logs/backend.stderr.log`
- `logs/frontend.stdout.log`
- `logs/frontend.stderr.log`
