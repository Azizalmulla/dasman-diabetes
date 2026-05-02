const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..", "..");
const iconDir = path.join(repoRoot, "desktop", "build");
const sourceArg = process.argv[2];
const sourceIcon = path.join(iconDir, "source-logo.png");
const croppedIcon = path.join(iconDir, ".icon-crop.png");
const iconIcoPng = path.join(iconDir, ".icon-ico.png");
const iconPng = path.join(iconDir, "icon.png");
const iconIco = path.join(iconDir, "icon.ico");
const CROP_SIZE = process.env.DASMAN_DESKTOP_ICON_CROP_SIZE || "360";

main();

function main() {
  fs.mkdirSync(iconDir, { recursive: true });
  if (sourceArg) {
    fs.copyFileSync(path.resolve(sourceArg), sourceIcon);
  }
  if (!fs.existsSync(sourceIcon)) {
    throw new Error(
      `Missing source logo. Run: npm run prepare:icon -- "/absolute/path/to/logo.png"`,
    );
  }

  cropPng(sourceIcon, croppedIcon, CROP_SIZE);
  resizePng(croppedIcon, iconPng, 1024);
  resizePng(croppedIcon, iconIcoPng, 256);
  fs.rmSync(croppedIcon, { force: true });
  writeIco(iconIcoPng, iconIco);
  fs.rmSync(iconIcoPng, { force: true });
  console.log(`Prepared desktop icons at ${iconDir}`);
}

function cropPng(source, target, size) {
  const result = spawnSync("sips", ["-c", String(size), String(size), source, "--out", target], {
    encoding: "utf8",
  });
  if (result.status !== 0) {
    throw new Error(
      `Could not crop icon with sips. stderr: ${result.stderr || "unknown error"}`,
    );
  }
}

function resizePng(source, target, size) {
  const result = spawnSync("sips", ["-z", String(size), String(size), source, "--out", target], {
    encoding: "utf8",
  });
  if (result.status !== 0) {
    throw new Error(
      `Could not resize icon with sips. stderr: ${result.stderr || "unknown error"}`,
    );
  }
}

function writeIco(pngPath, icoPath) {
  const png = fs.readFileSync(pngPath);
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(1, 4);

  const directory = Buffer.alloc(16);
  directory.writeUInt8(0, 0); // 256px
  directory.writeUInt8(0, 1); // 256px
  directory.writeUInt8(0, 2);
  directory.writeUInt8(0, 3);
  directory.writeUInt16LE(1, 4);
  directory.writeUInt16LE(32, 6);
  directory.writeUInt32LE(png.length, 8);
  directory.writeUInt32LE(header.length + directory.length, 12);

  fs.writeFileSync(icoPath, Buffer.concat([header, directory, png]));
}
