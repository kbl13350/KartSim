// node rotation_stand_in.mjs <speedDuo|itemDuo|miniGround|miniBoost> [port] [data service] [game server]: a game of the 轮换模式 on a day without it.
// It stands between a native client (-dev-lobby http://127.0.0.1:<port> -dev-rotation) and the test services: the room is one of the ordinary
// games there and bears the wanted name here. Pairs are made of the seats, their points and 组队集气 counted here as lobby/rotation.go and lobby.go
// do. The service's own rules of the game (tables of items, seats, points) are NOT tested by it.
import http from "node:http";
import net from "node:net";
const [game, port = "8842", data = "8797", races = "8798"] = process.argv.slice(2);
const base = { speedDuo: ["ordinary", "speedIndiCombine", "individual"], itemDuo: ["item", "itemIndiCombine", "individual"], miniBoost: ["item", "itemIndiCombine", "individual"], miniGround: ["item", "itemTeamCombine", "team"] }[game];
const [gameplay, channel, mode] = base, duo = game.endsWith("Duo"), points = [0, 10, 8, 7, 5, 4, 3, 2, 1];

const teams = new Map, links = new Set, gauges = new Map;  // a race's players' teams; who listens to it; its gauges

/** 组队集气, which the room behind does not have (teamCharge in lobby.go). */
function charge(from, { requestId, roomId, raceId, charge }) {
  const team = teams.get(raceId)?.[from.playerId], key = `${raceId} ${team}`, gauge = gauges.get(key) ?? { target: 0, sequence: 0 }, target = Math.min(1, gauge.target + charge / 8000);
  gauges.set(key, { target: target >= 1 ? 0 : target, sequence: gauge.sequence + 1 });
  const event = { type: "team-gauge", roomId, raceId, team, sequence: gauge.sequence + 1, target };
  for (const link of links) if (link.raceId === raceId) link.say(link === from ? { ...event, requestId } : event);
}

function up(message, link) {
  if (game === "speedDuo" && message.type === "team-charge") return charge(link, message);
  if (message.type === "list-gameplay" && message.gameplay === game) { if (gameplay === "ordinary") { message.type = "list-ordinary"; delete message.gameplay; } else message.gameplay = gameplay; }
  if (message.gameplay === game) { Object.assign(message, { gameplay, channelName: channel, mode }); delete message.randomTrackCode; delete message.resourceVersion; }
  return message;
}
function down(value) {
  if (Array.isArray(value)) { value.forEach(down); return value; }
  if (!value || typeof value !== "object") return value;
  Object.values(value).forEach(down);
  if (value.channelName === channel) { value.channelName = "RotationMode"; if ("gameplay" in value) value.gameplay = game; if (value.mode) value.mode = duo ? "team" : mode; }
  if (duo && "playerId" in value && "slot" in value) value.team = (value.slot >> 1) + 1;
  if (duo && value.raceId && value.roster) teams.set(value.raceId, Object.fromEntries(value.roster.map(one => [one.playerId, one.team])));
  if (duo && value.raceId && value.results) {
    const team = teams.get(value.raceId), sums = { 1: 0, 2: 0, 3: 0, 4: 0 };
    for (const row of value.results) { row.points = row.elapsedMs == null ? 0 : points[row.rank] ?? 0; sums[team[row.playerId]] += row.points; }
    value.teamScores = sums;
    value.winningTeam = 0;
    for (const row of value.results) { const own = team[row.playerId]; if (!value.winningTeam || game === "speedDuo" && sums[own] > sums[value.winningTeam]) value.winningTeam = own; }
  }
  if (value.type === "race-host") value.origin = `http://127.0.0.1:${+port + 1}`;
  return value;
}

/** Reads whole messages out of a stream of frames and writes them on, the words changed. */
function through(to, change, masked) {
  let kept = Buffer.alloc(0), words = [], kind = 0;
  const write = (opcode, body) => {
    const long = body.length > 65535 ? 8 : body.length > 125 ? 2 : 0, head = Buffer.alloc(2 + long + (masked ? 4 : 0));
    head[0] = 0x80 | opcode; head[1] = (masked ? 0x80 : 0) | (long === 8 ? 127 : long === 2 ? 126 : body.length);
    if (long === 2) head.writeUInt16BE(body.length, 2); else if (long) head.writeBigUInt64BE(BigInt(body.length), 2);
    to.write(Buffer.concat([head, body]));  // a mask of zeros leaves the bytes as they are
  };
  const read = chunk => {
    kept = Buffer.concat([kept, chunk]);
    for (;;) {
      if (kept.length < 2) return;
      let size = kept[1] & 127, at = 2;
      if (size === 126) { if (kept.length < 4) return; size = kept.readUInt16BE(2); at = 4; } else if (size === 127) { if (kept.length < 10) return; size = Number(kept.readBigUInt64BE(2)); at = 10; }
      const mask = kept[1] & 128 ? kept.subarray(at, at += 4) : null;
      if (kept.length < at + size) return;
      const last = kept[0] & 128, opcode = kept[0] & 15, body = Buffer.from(kept.subarray(at, at + size));
      if (mask) for (let i = 0; i < size; i++) body[i] ^= mask[i & 3];
      kept = kept.subarray(at + size);
      if (opcode > 2) { write(opcode, body); continue; }
      if (opcode) kind = opcode;
      words.push(body);
      if (!last) continue;
      const whole = Buffer.concat(words); words = [];
      const other = kind === 1 ? change(JSON.parse(whole)) : whole;
      if (other) write(kind, kind === 1 ? Buffer.from(JSON.stringify(other)) : whole);
    }
  };
  read.say = message => write(1, Buffer.from(JSON.stringify(message)));
  return read;
}

for (const [own, target] of [[+port, +data], [+port + 1, +races]]) {
  const server = http.createServer((ask, answer) => ask.pipe(http.request({ port: target, host: "127.0.0.1", method: ask.method, path: ask.url, headers: ask.headers }, from => { answer.writeHead(from.statusCode, from.headers); from.pipe(answer); }).on("error", () => answer.destroy())));
  server.on("upgrade", (ask, socket) => {
    const far = net.connect(target, "127.0.0.1"), close = () => { far.destroy(); socket.destroy(); };
    const lines = [];
    for (let i = 0; i < ask.rawHeaders.length; i += 2) if (!/^sec-websocket-extensions$/i.test(ask.rawHeaders[i])) lines.push(`${ask.rawHeaders[i]}: ${ask.rawHeaders[i + 1]}`);
    far.write(`GET ${ask.url} HTTP/1.1\r\n${lines.join("\r\n")}\r\n\r\n`);
    const link = {}, toClient = through(socket, message => {
      if (message.type === "welcome") link.playerId = message.playerId;
      if (target === +races && message.room?.race) link.raceId = message.room.race.raceId;
      return down(message);
    }, false);
    link.say = toClient.say; links.add(link);
    let head = Buffer.alloc(0), open = false;
    far.on("data", chunk => {
      if (open) return toClient(chunk);
      head = Buffer.concat([head, chunk]);
      const end = head.indexOf("\r\n\r\n");
      if (end < 0) return;
      open = true; socket.write(head.subarray(0, end + 4)); toClient(head.subarray(end + 4));
    });
    socket.on("data", through(far, message => up(message, link), true));
    for (const one of [far, socket]) one.on("error", close).on("close", () => { links.delete(link); close(); });
  });
  server.listen(own, "127.0.0.1");
}
console.log(`${game} at ${port}`);
