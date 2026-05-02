const fs = require("node:fs");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..", "..");
const backendRoot = path.join(repoRoot, "backend");
const docsRoot = path.join(repoRoot, "docs");
const targetRoot = path.join(repoRoot, "desktop", "resources");
const targetBackend = path.join(targetRoot, "backend");
const targetDocs = path.join(targetRoot, "docs");

for (const requiredPath of [
  path.join(backendRoot, "pyproject.toml"),
  path.join(backendRoot, "src"),
  path.join(docsRoot, "prompts"),
]) {
  if (!fs.existsSync(requiredPath)) {
    throw new Error(`Missing required backend resource: ${requiredPath}`);
  }
}

fs.rmSync(targetBackend, { recursive: true, force: true });
fs.rmSync(targetDocs, { recursive: true, force: true });
fs.mkdirSync(targetBackend, { recursive: true });
fs.mkdirSync(targetDocs, { recursive: true });

copyFile(path.join(backendRoot, "pyproject.toml"), path.join(targetBackend, "pyproject.toml"));
copyFile(path.join(backendRoot, "alembic.ini"), path.join(targetBackend, "alembic.ini"));
copyDir(path.join(backendRoot, "src"), path.join(targetBackend, "src"));
copyDir(path.join(docsRoot, "prompts"), path.join(targetDocs, "prompts"));

console.log(`Prepared desktop backend at ${targetBackend}`);

function copyFile(source, target) {
  if (!fs.existsSync(source)) {
    return;
  }
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.copyFileSync(source, target);
}

function copyDir(source, target) {
  if (!fs.existsSync(source)) {
    return;
  }
  fs.mkdirSync(target, { recursive: true });
  for (const entry of fs.readdirSync(source, { withFileTypes: true })) {
    const sourcePath = path.join(source, entry.name);
    const targetPath = path.join(target, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === "__pycache__") {
        continue;
      }
      copyDir(sourcePath, targetPath);
    } else if (entry.isFile() && !entry.name.endsWith(".pyc")) {
      fs.copyFileSync(sourcePath, targetPath);
    }
  }
}
