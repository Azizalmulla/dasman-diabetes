const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const https = require("node:https");
const path = require("node:path");

const PYTHON_VERSION = process.env.DASMAN_DESKTOP_PYTHON_VERSION || "3.12.10";
const PYTHON_TAG = "312";
const PYTHON_EMBED_URL =
  process.env.DASMAN_DESKTOP_PYTHON_EMBED_URL ||
  `https://www.python.org/ftp/python/${PYTHON_VERSION}/python-${PYTHON_VERSION}-embed-amd64.zip`;

const repoRoot = path.resolve(__dirname, "..", "..");
const backendRoot = path.join(repoRoot, "backend");
const targetRoot = path.join(repoRoot, "desktop", "resources", "backend-runtime");
const cacheRoot = path.join(repoRoot, "desktop", ".runtime-cache");
const pythonZipPath = path.join(cacheRoot, `python-${PYTHON_VERSION}-embed-amd64.zip`);
const wheelsDir = path.join(cacheRoot, "wheels");
const sitePackagesDir = path.join(targetRoot, "Lib", "site-packages");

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
  fs.mkdirSync(sitePackagesDir, { recursive: true });

  await downloadFile(PYTHON_EMBED_URL, pythonZipPath);
  extractZip(hostPython, pythonZipPath, targetRoot);
  configureEmbeddedPythonPath();
  downloadWindowsWheels(hostPython, dependencies);
  extractWheels(hostPython);

  console.log(`Prepared Windows Python runtime at ${targetRoot}`);
}

function findHostPython() {
  for (const command of ["python3", "python"]) {
    const result = spawnSync(command, ["--version"], { encoding: "utf8" });
    if (result.status === 0) {
      return command;
    }
  }
  throw new Error("Python is required to assemble the Windows backend runtime.");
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

function extractZip(hostPython, zipPath, targetDir) {
  run(hostPython, [
    "-c",
    "import pathlib, sys, zipfile; pathlib.Path(sys.argv[2]).mkdir(parents=True, exist_ok=True); zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])",
    zipPath,
    targetDir,
  ]);
}

function configureEmbeddedPythonPath() {
  const pthPath = path.join(targetRoot, `python${PYTHON_TAG}._pth`);
  if (!fs.existsSync(pthPath)) {
    throw new Error(`Missing embedded Python path file: ${pthPath}`);
  }
  fs.writeFileSync(
    pthPath,
    [
      `python${PYTHON_TAG}.zip`,
      ".",
      "Lib/site-packages",
      "../backend/src",
      "import site",
      "",
    ].join("\n"),
  );
}

function downloadWindowsWheels(hostPython, dependencies) {
  run(hostPython, [
    "-m",
    "pip",
    "download",
    "--dest",
    wheelsDir,
    "--only-binary=:all:",
    "--platform",
    "win_amd64",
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
