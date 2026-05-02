const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const https = require("node:https");
const path = require("node:path");

const RELEASE = process.env.DASMAN_DESKTOP_PYTHON_STANDALONE_RELEASE || "20251209";
const PYTHON_VERSION = process.env.DASMAN_DESKTOP_PYTHON_STANDALONE_VERSION || "3.12.12";
const ARCH = normalizeArch(process.argv[2] || process.env.DASMAN_DESKTOP_MAC_ARCH || process.arch);
const TARGET = ARCH === "arm64" ? "aarch64-apple-darwin" : "x86_64-apple-darwin";
const PIP_PLATFORM = ARCH === "arm64" ? "macosx_11_0_arm64" : "macosx_10_9_x86_64";
const PYTHON_URL =
  process.env.DASMAN_DESKTOP_MAC_PYTHON_URL ||
  `https://github.com/astral-sh/python-build-standalone/releases/download/${RELEASE}/cpython-${PYTHON_VERSION}+${RELEASE}-${TARGET}-install_only.tar.gz`;

const repoRoot = path.resolve(__dirname, "..", "..");
const backendRoot = path.join(repoRoot, "backend");
const targetRoot = path.join(repoRoot, "desktop", "resources", "backend-runtime");
const cacheRoot = path.join(repoRoot, "desktop", ".runtime-cache");
const archivePath = path.join(cacheRoot, `cpython-${PYTHON_VERSION}-${TARGET}.tar.gz`);
const wheelsDir = path.join(cacheRoot, `wheels-mac-${ARCH}`);
const sitePackagesDir = path.join(targetRoot, "lib", "python3.12", "site-packages");

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

async function main() {
  const hostPython = process.env.PYTHON || findHostPython();
  const dependencies = readBackendDependencies();

  fs.rmSync(targetRoot, { recursive: true, force: true });
  fs.rmSync(wheelsDir, { recursive: true, force: true });
  fs.mkdirSync(cacheRoot, { recursive: true });
  fs.mkdirSync(wheelsDir, { recursive: true });

  await downloadFile(PYTHON_URL, archivePath);
  extractRuntime(archivePath, targetRoot);
  fs.mkdirSync(sitePackagesDir, { recursive: true });
  downloadMacWheels(hostPython, dependencies);
  extractWheels(hostPython);

  console.log(`Prepared macOS ${ARCH} Python runtime at ${targetRoot}`);
}

function normalizeArch(arch) {
  if (arch === "arm64" || arch === "aarch64") {
    return "arm64";
  }
  if (arch === "x64" || arch === "x86_64") {
    return "x64";
  }
  throw new Error(`Unsupported macOS runtime arch: ${arch}`);
}

function findHostPython() {
  for (const command of ["python3", "python"]) {
    const result = spawnSync(command, ["--version"], { encoding: "utf8" });
    if (result.status === 0) {
      return command;
    }
  }
  throw new Error("Python is required to assemble the macOS backend runtime.");
}

function readBackendDependencies() {
  const lines = fs.readFileSync(path.join(backendRoot, "pyproject.toml"), "utf8").split(/\r?\n/);
  const start = lines.findIndex((line) => line.trim() === "dependencies = [");
  if (start === -1) {
    throw new Error("Could not find backend dependencies in pyproject.toml.");
  }
  const dependencyLines = [];
  for (const line of lines.slice(start + 1)) {
    if (line.trim() === "]") {
      break;
    }
    dependencyLines.push(line);
  }
  return dependencyLines
    .map((line) => line.trim().replace(/,$/, ""))
    .filter((line) => line.startsWith('"') && line.endsWith('"'))
    .map((line) => line.slice(1, -1))
    .map(normalizeDesktopRuntimeDependency);
}

function normalizeDesktopRuntimeDependency(dependency) {
  if (dependency.startsWith("uvicorn[standard]")) {
    return dependency.replace("uvicorn[standard]", "uvicorn");
  }
  return dependency;
}

async function downloadFile(url, target) {
  if (fs.existsSync(target)) {
    return;
  }
  console.log(`Downloading ${url}`);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  await new Promise((resolve, reject) => {
    const file = fs.createWriteStream(target);
    https
      .get(url, (response) => {
        if (
          response.statusCode &&
          response.statusCode >= 300 &&
          response.statusCode < 400 &&
          response.headers.location
        ) {
          file.close();
          fs.rmSync(target, { force: true });
          downloadFile(response.headers.location, target).then(resolve, reject);
          return;
        }
        if (response.statusCode !== 200) {
          file.close();
          fs.rmSync(target, { force: true });
          reject(new Error(`Download failed with status ${response.statusCode}: ${url}`));
          return;
        }
        response.pipe(file);
        file.on("finish", () => {
          file.close(resolve);
        });
      })
      .on("error", (error) => {
        file.close();
        fs.rmSync(target, { force: true });
        reject(error);
      });
  });
}

function extractRuntime(archive, target) {
  fs.mkdirSync(target, { recursive: true });
  run("tar", ["-xzf", archive, "-C", target, "--strip-components", "1"]);
}

function downloadMacWheels(hostPython, dependencies) {
  run(hostPython, [
    "-m",
    "pip",
    "download",
    "--dest",
    wheelsDir,
    "--only-binary=:all:",
    "--platform",
    PIP_PLATFORM,
    "--implementation",
    "cp",
    "--python-version",
    "3.12",
    "--abi",
    "cp312",
    ...dependencies,
  ]);
}

function extractWheels(hostPython) {
  const wheels = fs
    .readdirSync(wheelsDir)
    .filter((name) => name.endsWith(".whl"))
    .map((name) => path.join(wheelsDir, name));
  if (!wheels.length) {
    throw new Error("No backend dependency wheels were downloaded.");
  }
  run(hostPython, [
    "-c",
    "import pathlib, sys, zipfile\nsite=pathlib.Path(sys.argv[1]); site.mkdir(parents=True, exist_ok=True)\nfor wheel in sys.argv[2:]:\n    zipfile.ZipFile(wheel).extractall(site)",
    sitePackagesDir,
    ...wheels,
  ]);
}

function run(command, args) {
  const result = spawnSync(command, args, {
    cwd: repoRoot,
    encoding: "utf8",
    stdio: "inherit",
  });
  if (result.status !== 0) {
    throw new Error(`Command failed: ${command} ${args.join(" ")}`);
  }
}
