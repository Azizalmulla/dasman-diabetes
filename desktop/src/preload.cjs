const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("dasmanDesktop", {
  platform: process.platform,
  version: process.versions.electron,
});
