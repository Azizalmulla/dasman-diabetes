const fs = require("node:fs");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..", "..");
const frontendRoot = path.join(repoRoot, "frontend");
const standaloneDir = path.join(frontendRoot, ".next", "standalone");
const staticDir = path.join(frontendRoot, ".next", "static");
const publicDir = path.join(frontendRoot, "public");
const targetDir = path.join(repoRoot, "desktop", "resources", "frontend");

if (!fs.existsSync(standaloneDir)) {
  throw new Error("Missing frontend/.next/standalone. Run npm --prefix frontend run build first.");
}

fs.rmSync(targetDir, { recursive: true, force: true });
fs.mkdirSync(targetDir, { recursive: true });
copyDir(standaloneDir, targetDir);

const targetNextDir = path.join(targetDir, ".next");
fs.mkdirSync(targetNextDir, { recursive: true });
copyDir(staticDir, path.join(targetNextDir, "static"));

if (fs.existsSync(publicDir)) {
  copyDir(publicDir, path.join(targetDir, "public"));
}

console.log(`Prepared desktop frontend at ${targetDir}`);

function copyDir(source, target) {
  if (!fs.existsSync(source)) {
    return;
  }
  fs.mkdirSync(target, { recursive: true });
  for (const entry of fs.readdirSync(source, { withFileTypes: true })) {
    const sourcePath = path.join(source, entry.name);
    const targetPath = path.join(target, entry.name);
    if (entry.isDirectory()) {
      copyDir(sourcePath, targetPath);
    } else if (entry.isSymbolicLink()) {
      fs.symlinkSync(fs.readlinkSync(sourcePath), targetPath);
    } else {
      fs.copyFileSync(sourcePath, targetPath);
    }
  }
}
