// Helper side of a two-computer run (`train.py --sim-for`): one env-server per learner connection, bytes copied both ways.
// Node streams do the copying, so 24+ relays share one event loop instead of contending for Python's GIL.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";
import path from "node:path";

const [host, port, countArg, hoursArg, cwd, stopFile] = process.argv.slice(2);
const count = Number(countArg), deadline = Date.now() + Number(hoursArg) * 3600e3;
const HELLO = Buffer.from("KSIMHELO"), MAGIC = "KSIM", TRACK = /^[A-Za-z0-9_]+-track\.1s$/;
const sockets = new Set(), children = new Set();
let connecting = true, served = 0, started = Date.now();

function connect() {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port: Number(port) });
    const fail = () => { socket.destroy(); resolve(null); };
    socket.setTimeout(5000, fail);
    socket.once("error", fail);
    socket.once("connect", () => {
      socket.setTimeout(0);
      socket.off("error", fail);
      resolve(socket);
    });
  });
}

function finish() {
  if (connecting || sockets.size || children.size) return;
  clearInterval(watch);
  console.log(`RESULT relayed ${served} env processes for ${host}:${port} for ${((Date.now() - started) / 3600e3).toFixed(2)} h`);
}

function relay(socket) {
  sockets.add(socket);
  socket.setNoDelay(true);
  socket.on("error", () => {});
  socket.on("close", () => { sockets.delete(socket); finish(); });
  socket.write(HELLO);
  let head = Buffer.alloc(0);
  const refuse = (why) => { console.log(`relay refused: ${why}`); socket.destroy(); };
  const onData = (chunk) => {
    head = Buffer.concat([head, chunk]);
    if (head.length >= 4 && head.toString("latin1", 0, 4) !== MAGIC) return refuse("not a kart learner");
    if (head.length < 8) return;
    const size = head.readInt32LE(4);
    if (size < 0 || size > 1 << 16) return refuse("argument block too large");
    if (head.length < 8 + size) return;
    socket.off("data", onData);
    let argv;
    try {
      argv = JSON.parse(head.toString("utf8", 8, 8 + size));
    } catch {
      return refuse("arguments are not JSON");
    }
    if (!Array.isArray(argv) || argv.length < 5 || !argv.every((a) => typeof a === "string") || !TRACK.test(argv[0])
        || argv[1] !== "practiceV1-param.xml" || argv[4] !== "train" || !existsSync(path.join(cwd, argv[0])))
      return refuse(`env-server arguments ${JSON.stringify(argv).slice(0, 200)}`);
    const child = spawn(process.execPath, ["env-server.mjs", ...argv], { cwd, stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
    children.add(child);
    child.on("error", (error) => refuse(error.message));
    child.on("close", () => { children.delete(child); socket.end(); finish(); });
    child.stdin.on("error", () => {});
    const rest = head.subarray(8 + size);
    if (rest.length) child.stdin.write(rest);
    socket.pipe(child.stdin);
    child.stdout.pipe(socket);
    socket.on("close", () => setTimeout(() => child.kill(), 10000).unref());
  };
  socket.on("data", onData);
}

const watch = setInterval(() => {
  if (!existsSync(stopFile)) return;
  for (const socket of sockets) socket.destroy();
  for (const child of children) child.kill();
  clearInterval(watch);
}, 1000);

console.log(`connecting ${count} env processes to learner ${host}:${port}`);
while (served < count && Date.now() < deadline && !existsSync(stopFile)) {
  const socket = await connect();
  if (!socket) {
    if (served) break;
    await new Promise((resolve) => setTimeout(resolve, 2000));
    continue;
  }
  relay(socket);
  served += 1;
}
connecting = false;
started = Date.now();
console.log(`serving ${served} env processes for ${host}:${port}`);
finish();
