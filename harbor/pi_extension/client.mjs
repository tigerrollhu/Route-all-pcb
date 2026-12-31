// Shared by the Pi extension and the scripted contestant.
import { constants, lstatSync, realpathSync } from "node:fs";
import { open } from "node:fs/promises";
import http from "node:http";
import https from "node:https";
import { isAbsolute, relative, resolve, sep } from "node:path";

function checkInside(root, file) {
  const rel = relative(root, file);
  if (isAbsolute(rel) || rel === ".." || rel.startsWith(".." + sep)) {
    throw new Error("Choose a file inside /work.");
  }
}

export async function submit(path, signal, work = "/work") {
  const root = realpathSync(work);
  const file = resolve(root, path);
  checkInside(root, file);
  if (!file.endsWith(".kicad_pcb") || path.split(/[\\/]/).includes("..")) {
    throw new Error("Use a .kicad_pcb path under /work without '..'.");
  }
  const stat = lstatSync(file);
  if (!stat.isFile() || stat.isSymbolicLink() || !stat.size) {
    throw new Error("Select a non-empty regular PCB file. Directories and symlinks are invalid.");
  }
  checkInside(root, realpathSync(file));
  const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const opened = await handle.stat();
    if (opened.dev !== stat.dev || opened.ino !== stat.ino || opened.size !== stat.size) {
      throw new Error("File changed while opening. Save a stable copy in /work.");
    }
    if (process.platform === "linux") checkInside(root, realpathSync("/proc/self/fd/" + handle.fd));
    const { PCB_INTAKE_SOCKET, PCB_INTAKE_URL, PCB_INTAKE_TOKEN } = process.env;
    if (!PCB_INTAKE_TOKEN || !(PCB_INTAKE_SOCKET || PCB_INTAKE_URL)) {
      throw new Error("Missing organizer intake endpoint or attempt token.");
    }
    const url = new URL("/submit", PCB_INTAKE_SOCKET ? "http://localhost" : PCB_INTAKE_URL);
    const transport = url.protocol === "https:" ? https : http;
    return await new Promise((accept, reject) => {
      const req = transport.request(url, {
        socketPath: PCB_INTAKE_SOCKET || undefined, method: "POST", signal, agent: false,
        headers: { "X-Intake-Token": PCB_INTAKE_TOKEN, "Content-Length": opened.size },
      }, (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => { body += chunk; });
        res.on("error", reject);
        res.on("end", () => {
          try {
            const data = JSON.parse(body);
            if (res.statusCode === 200) accept(data);
            else reject(new Error("Intake HTTP " + res.statusCode + ": " + data.error));
          } catch (error) { reject(error); }
        });
      });
      req.on("error", reject);
      req.setTimeout(60000, () => req.destroy(new Error("Intake timeout. Check pcb_time.py.")));
      const stream = handle.createReadStream({ autoClose: false, end: opened.size - 1 });
      stream.on("error", (error) => req.destroy(error));
      stream.pipe(req);
    });
  } finally {
    await handle.close();
  }
}
