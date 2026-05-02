const { app, BrowserWindow, dialog, shell } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const DEFAULT_FRONTEND_URL = "http://localhost:3000";
const DEFAULT_BACKEND_PORT = "8000";
const DEFAULT_FRONTEND_PORT = "3180";

let mainWindow = null;
let backendProcess = null;
let frontendProcess = null;

loadDesktopEnv();

function loadDesktopEnv() {
  const envFiles = [
    path.resolve(__dirname, "..", "..", ".env"),
    path.resolve(__dirname, "..", ".env.local"),
    path.join(process.resourcesPath || "", "dasman-desktop.env"),
    path.join(path.dirname(process.execPath), "dasman-desktop.env"),
  ];

  for (const filePath of envFiles) {
    if (!fs.existsSync(filePath)) {
      continue;
    }
    const contents = fs.readFileSync(filePath, "utf8");
    for (const line of contents.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) {
        continue;
      }
      const [rawKey, ...rawValue] = trimmed.split("=");
      const key = rawKey.trim();
      const value = rawValue.join("=").trim().replace(/^['"]|['"]$/g, "");
      if (key && process.env[key] === undefined) {
        process.env[key] = value;
      }
    }
  }
}

function appDataDir() {
  const dir = path.join(app.getPath("userData"), "runtime");
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function sqliteUrl(filePath, asyncDriver = true) {
  const normalizedPath = filePath.replace(/\\/g, "/");
  const prefix = `sqlite${asyncDriver ? "+aiosqlite" : ""}:`;
  if (/^[A-Za-z]:\//.test(normalizedPath)) {
    return `${prefix}///${normalizedPath}`;
  }
  return `${prefix}////${normalizedPath.replace(/^\/+/, "")}`;
}

function desktopJwtSecret() {
  if (process.env.JWT_SECRET_KEY) {
    return process.env.JWT_SECRET_KEY;
  }
  const secretPath = path.join(appDataDir(), "jwt-secret.txt");
  if (fs.existsSync(secretPath)) {
    return fs.readFileSync(secretPath, "utf8").trim();
  }
  const secret = require("node:crypto").randomBytes(48).toString("hex");
  fs.writeFileSync(secretPath, secret, { encoding: "utf8", mode: 0o600 });
  return secret;
}

function desktopEnv() {
  const runtimeDir = appDataDir();
  const databasePath = path.join(runtimeDir, "dasman.sqlite3");
  const frontendPort = process.env.DASMAN_DESKTOP_FRONTEND_PORT || DEFAULT_FRONTEND_PORT;
  const backendDir = bundledBackendDir();
  const docsDir = bundledDocsDir();
  const pythonPathParts = [
    backendDir ? path.join(backendDir, "src") : null,
    process.env.PYTHONPATH,
  ].filter(Boolean);
  return {
    ...process.env,
    APP_ENV: "desktop",
    CORS_ORIGINS:
      process.env.DASMAN_DESKTOP_CORS_ORIGINS ||
      [
        `http://127.0.0.1:${frontendPort}`,
        `http://localhost:${frontendPort}`,
        "http://127.0.0.1:3000",
        "http://localhost:3000",
      ].join(","),
    DATABASE_URL: process.env.DATABASE_URL || sqliteUrl(databasePath, true),
    SYNC_DATABASE_URL: process.env.SYNC_DATABASE_URL || sqliteUrl(databasePath, false),
    JWT_SECRET_KEY: desktopJwtSecret(),
    LOCAL_STORAGE_ROOT: process.env.LOCAL_STORAGE_ROOT || path.join(runtimeDir, "storage"),
    OPENAI_API_KEY: process.env.DASMAN_DESKTOP_OPENAI_API_KEY || process.env.OPENAI_API_KEY || "",
    PROMPT_REGISTRY_PATH:
      process.env.PROMPT_REGISTRY_PATH || (docsDir ? path.join(docsDir, "prompts") : "/docs/prompts"),
    PYTHONPATH: pythonPathParts.join(path.delimiter),
  };
}

function logDir() {
  const dir = path.join(app.getPath("userData"), "logs");
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function startBackendIfRequested() {
  const backendDir = bundledBackendDir();
  const shouldStart =
    process.env.DASMAN_DESKTOP_START_BACKEND === "1" ||
    (app.isPackaged && backendDir && process.env.DASMAN_DESKTOP_DISABLE_BACKEND !== "1");
  if (!shouldStart) {
    return;
  }

  const command = process.env.DASMAN_DESKTOP_BACKEND_CMD || backendPythonCommand();
  const args = process.env.DASMAN_DESKTOP_BACKEND_ARGS
    ? process.env.DASMAN_DESKTOP_BACKEND_ARGS.split(" ")
    : [
        "-m",
        "uvicorn",
        "dasman.main:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        process.env.DASMAN_DESKTOP_BACKEND_PORT || DEFAULT_BACKEND_PORT,
      ];

  const stdout = fs.openSync(path.join(logDir(), "backend.stdout.log"), "a");
  const stderr = fs.openSync(path.join(logDir(), "backend.stderr.log"), "a");

  backendProcess = spawn(command, args, {
    env: desktopEnv(),
    cwd: process.env.DASMAN_DESKTOP_BACKEND_CWD || backendDir || process.cwd(),
    stdio: ["ignore", stdout, stderr],
    windowsHide: true,
  });

  backendProcess.on("exit", (code) => {
    if (code && mainWindow) {
      dialog.showMessageBox(mainWindow, {
        type: "warning",
        title: "Local backend stopped",
        message: "The local Dasman backend stopped unexpectedly.",
        detail: `Exit code: ${code}. Check logs in ${logDir()}.`,
      });
    }
    backendProcess = null;
  });
}

function bundledBackendDir() {
  const packagedDir = path.join(process.resourcesPath || "", "backend");
  if (app.isPackaged && fs.existsSync(path.join(packagedDir, "src", "dasman"))) {
    return packagedDir;
  }
  const devDir = path.resolve(__dirname, "..", "resources", "backend");
  if (fs.existsSync(path.join(devDir, "src", "dasman"))) {
    return devDir;
  }
  return null;
}

function bundledDocsDir() {
  const packagedDir = path.join(process.resourcesPath || "", "docs");
  if (app.isPackaged && fs.existsSync(path.join(packagedDir, "prompts"))) {
    return packagedDir;
  }
  const devDir = path.resolve(__dirname, "..", "resources", "docs");
  if (fs.existsSync(path.join(devDir, "prompts"))) {
    return devDir;
  }
  return null;
}

function backendPythonCommand() {
  const runtimePython = app.isPackaged
    ? path.join(
        process.resourcesPath || "",
        "backend-runtime",
        process.platform === "win32" ? "python.exe" : "bin/python3",
      )
    : path.resolve(__dirname, "..", "..", ".venv", "bin", "python");
  if (fs.existsSync(runtimePython)) {
    return runtimePython;
  }
  const fallbackRuntimePython = app.isPackaged
    ? path.join(process.resourcesPath || "", "backend-runtime", "bin", "python")
    : null;
  if (fallbackRuntimePython && fs.existsSync(fallbackRuntimePython)) {
    return fallbackRuntimePython;
  }
  return process.platform === "win32" ? "python" : "python3";
}

function bundledFrontendDir() {
  const packagedDir = path.join(process.resourcesPath || "", "frontend");
  if (app.isPackaged && fs.existsSync(path.join(packagedDir, "server.js"))) {
    return packagedDir;
  }
  const devDir = path.resolve(__dirname, "..", "resources", "frontend");
  if (fs.existsSync(path.join(devDir, "server.js"))) {
    return devDir;
  }
  return null;
}

function startFrontendIfBundled() {
  if (process.env.DASMAN_DESKTOP_FRONTEND_URL) {
    return process.env.DASMAN_DESKTOP_FRONTEND_URL;
  }

  const frontendDir = bundledFrontendDir();
  if (!frontendDir) {
    return DEFAULT_FRONTEND_URL;
  }

  const port = process.env.DASMAN_DESKTOP_FRONTEND_PORT || DEFAULT_FRONTEND_PORT;
  const env = {
    ...process.env,
    ELECTRON_RUN_AS_NODE: "1",
    HOSTNAME: "127.0.0.1",
    PORT: port,
    NEXT_PUBLIC_API_BASE_URL:
      process.env.NEXT_PUBLIC_API_BASE_URL || `http://127.0.0.1:${process.env.DASMAN_DESKTOP_BACKEND_PORT || DEFAULT_BACKEND_PORT}`,
  };
  const stdout = fs.openSync(path.join(logDir(), "frontend.stdout.log"), "a");
  const stderr = fs.openSync(path.join(logDir(), "frontend.stderr.log"), "a");
  frontendProcess = spawn(process.execPath, [path.join(frontendDir, "server.js")], {
    cwd: frontendDir,
    env,
    stdio: ["ignore", stdout, stderr],
    windowsHide: true,
  });
  frontendProcess.on("exit", () => {
    frontendProcess = null;
  });
  return `http://127.0.0.1:${port}`;
}

function appIconPath() {
  const candidates = app.isPackaged
    ? [path.join(process.resourcesPath || "", "app.asar", "build", "icon.png")]
    : [path.resolve(__dirname, "..", "build", "icon.png")];
  return candidates.find((candidate) => fs.existsSync(candidate));
}

function waitForUrl(url, timeoutMs = 15000) {
  const started = Date.now();
  return new Promise((resolve) => {
    function check() {
      const request = http.get(url, (response) => {
        response.resume();
        resolve(true);
      });
      request.on("error", () => {
        if (Date.now() - started > timeoutMs) {
          resolve(false);
          return;
        }
        setTimeout(check, 300);
      });
      request.setTimeout(1000, () => {
        request.destroy();
      });
    }
    check();
  });
}

async function createWindow(frontendUrl) {
  const icon = appIconPath();
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 960,
    minWidth: 1100,
    minHeight: 720,
    title: "Dasman Diabetes AI Scientist",
    ...(icon ? { icon } : {}),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  if (frontendProcess) {
    await waitForUrl(frontendUrl);
  }
  mainWindow.loadURL(frontendUrl);

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.webContents.on("did-fail-load", async () => {
    await dialog.showMessageBox(mainWindow, {
      type: "warning",
      title: "Dasman is not ready yet",
      message: "The local Dasman UI is not reachable. Start the frontend/backend dev services, then relaunch the desktop app.",
      detail: `Tried to load ${frontendUrl}`,
    });
  });
}

app.whenReady().then(() => {
  startBackendIfRequested();
  const frontendUrl = startFrontendIfBundled();
  createWindow(frontendUrl);

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow(frontendUrl);
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});

app.on("before-quit", () => {
  if (backendProcess) {
    backendProcess.kill();
    backendProcess = null;
  }
  if (frontendProcess) {
    frontendProcess.kill();
    frontendProcess = null;
  }
});
