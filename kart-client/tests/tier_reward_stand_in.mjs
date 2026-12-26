// node tier_reward_stand_in.mjs [port] [service]: the season of the 等级赛 is over and its reward waits, for the native client whose 服务器 is
// http://127.0.0.1:<port>. The claim is answered here and never reaches the service.
import http from "node:http";
const [port = "8841", service = "8832"] = process.argv.slice(2);
let claimed = false;
http.createServer((ask, answer) => {
  const place = ask.url.split("?")[0];
  if (place === "/api/tier/claim") { claimed = true; ask.resume(); answer.writeHead(200, { "content-type": "application/json" }); answer.end("{}"); return; }
  const headers = { ...ask.headers }; delete headers["accept-encoding"];
  ask.pipe(http.request({ port: service, host: "127.0.0.1", method: ask.method, path: ask.url, headers }, from => {
    if (place !== "/api/tier") { answer.writeHead(from.statusCode, from.headers); from.pipe(answer); return; }
    const parts = [];
    from.on("data", part => parts.push(part)).on("end", () => {
      const view = JSON.parse(Buffer.concat(parts));
      if (view.board) Object.assign(view.board, { open: false, eligible: !claimed && view.board.score.peak > 0 }).score.claimed = claimed;
      const body = Buffer.from(JSON.stringify(view));
      answer.writeHead(from.statusCode, { "content-type": "application/json", "content-length": body.length }); answer.end(body);
    });
  }).on("error", () => answer.destroy()));
}).listen(+port, "127.0.0.1");
