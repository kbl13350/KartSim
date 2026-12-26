using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace KartClient
{
    /// <summary>
    /// One connection, to the lobby or to a race's game server. It reads and writes on threads of its own;
    /// all it tells comes out of Pump, on Unity's main thread. Limits and times are the web client's.
    /// </summary>
    sealed class RoomSocket
    {
        public const int Protocol = 40;
        const int MostPending = 32, MostQueued = 65536, MostReceived = 1 << 22;
        const double ConnectMs = 20000, ReplyMs = 10000, ClockMs = 10000;

        struct Arrived { public JObject message; public byte[] frame; public double at; }

        WebSocket socket;
        readonly CancellationTokenSource over = new();
        readonly ConcurrentQueue<Arrived> arrived = new();
        readonly Queue<(byte[] data, WebSocketMessageType type)> outgoing = new();
        readonly Dictionary<string, (AwaitableCompletionSource<JObject> reply, double until)> pending = new();
        readonly List<(double offset, double trip, double at)> clocks = new();
        bool open, closed, sending;
        int queued;
        long requests;
        double nextClock = double.MaxValue, receivedAt;

        /// <summary>Everything that is not a refusal of a request; replies come here before their request goes on.</summary>
        public event Action<JObject> Message;
        public event Action<byte[]> Frame;
        /// <summary>The other side is gone. Not told after Close.</summary>
        public event Action Lost;

        public static double Now => Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency;
        public bool Open => open && !closed;
        /// <summary>Bytes that still wait for the network.</summary>
        public int Backlog => Volatile.Read(ref queued);
        public float RoundTripMs { get; private set; }

        /// <summary>The server's clock: from the quickest of the last clock replies.</summary>
        public double ServerNow
        {
            get
            {
                (double offset, double trip, double at) best = default;
                foreach (var clock in clocks) if (best.at == 0 || clock.trip <= best.trip) best = clock;
                return Now + best.offset;
            }
        }

        public async Awaitable<JObject> Connect(string origin, string path, JObject hello)
        {
            string url = "ws" + origin.Substring("http".Length) + path;
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(over.Token);
            limit.CancelAfter((int)ConnectMs);
            try { socket = await Task.Run(() => Dial(new Uri(url), limit.Token)); }
            catch (Exception error)
            {
                Debug.Log($"No connection to {url}: {error.GetBaseException().Message}");
                bool late = limit.IsCancellationRequested && !closed;
                Close();
                throw error as LobbyException ?? new LobbyException(late ? "WebSocket connection timeout" : "WebSocket connection failed");
            }
            if (closed) { socket.Dispose(); throw new LobbyException("Connection closed"); }
            open = true;
            _ = Task.Run(Receive);
            hello["type"] = "hello";
            hello["protocolVersion"] = Protocol;
            hello["ruleset"] = "launcher-room-v1";
            hello["resourceVersion"] = "p3553";
            hello["raceRuntime"] = true;
            if (PhoneMark.Here) hello["device"] = "mobile";
            var welcome = await Request(hello);
            if ((string)welcome["type"] != "welcome" || (int?)welcome["protocolVersion"] != Protocol) throw new LobbyException("PROTOCOL_MISMATCH");
            for (int i = 0; i < 3; i++) await Clock();
            nextClock = Now + ClockMs;
            return welcome;
        }

        /// <summary>
        /// ClientWebSocket leaves Nagle's delay on, which holds a motion frame back until the one before it is acknowledged, a round trip long.
        /// So the connection is made here; the server's reason, when it refuses, comes along.
        /// </summary>
        internal static async Task<WebSocket> Dial(Uri url, CancellationToken limit)
        {
            Socket line = null;
            Exception trouble = null;
            foreach (var address in await Dns.GetHostAddressesAsync(url.IdnHost).ConfigureAwait(false))
            {
                limit.ThrowIfCancellationRequested();
                line = new Socket(address.AddressFamily, SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
                using var stop = limit.Register(line.Dispose);
                try { await line.ConnectAsync(address, url.Port).ConfigureAwait(false); break; }
                catch (Exception error) { line.Dispose(); (line, trouble) = (null, error); }
            }
            if (line == null) throw trouble ?? new SocketException((int)SocketError.HostNotFound);

            Stream stream = new NetworkStream(line, true);
            using var end = limit.Register(line.Dispose);
            try
            {
                if (url.Scheme == "wss")
                {
                    var safe = new SslStream(stream);
                    stream = safe;
                    await safe.AuthenticateAsClientAsync(url.IdnHost).ConfigureAwait(false);
                }
                string key = Convert.ToBase64String(Guid.NewGuid().ToByteArray());
                var ask = Encoding.ASCII.GetBytes($"GET {url.PathAndQuery} HTTP/1.1\r\nHost: {url.Authority}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n");
                await stream.WriteAsync(ask, 0, ask.Length).ConfigureAwait(false);
                // One byte at a time: the first frame may follow at once.
                var head = new StringBuilder();
                var one = new byte[1];
                while (head.Length < 16384 && !(head.Length > 3 && head[^1] == '\n' && head[^2] == '\r' && head[^3] == '\n'))
                {
                    if (await stream.ReadAsync(one, 0, 1).ConfigureAwait(false) == 0) break;
                    head.Append((char)one[0]);
                }
                var lines = head.ToString().Split("\r\n");
                string Header(string name) => Array.Find(lines, text => text.StartsWith(name + ":", StringComparison.OrdinalIgnoreCase))?.Substring(name.Length + 1).Trim();
                if (!lines[0].StartsWith("HTTP/1.1 101"))
                {
                    var body = new byte[Math.Clamp(int.TryParse(Header("Content-Length"), out int length) ? length : 0, 0, 4096)];
                    int read = 0;
                    for (int got; read < body.Length && (got = await stream.ReadAsync(body, read, body.Length - read).ConfigureAwait(false)) > 0;) read += got;
                    string code = null;
                    try { code = (string)JObject.Parse(Encoding.UTF8.GetString(body, 0, read))["error"]; }
                    catch (JsonException) { }
                    throw code == null ? new WebSocketException(lines[0]) : new LobbyException(code);
                }
                using var hash = new SHA1CryptoServiceProvider();  // SHA1.Create looks its class up by name, which a stripped build may lack
                if (Header("Sec-WebSocket-Accept") != Convert.ToBase64String(hash.ComputeHash(Encoding.ASCII.GetBytes(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"))))
                    throw new WebSocketException("The answer belongs to another question.");
                return WebSocket.CreateFromStream(stream, false, null, TimeSpan.FromSeconds(30));
            }
            catch (Exception) { stream.Dispose(); throw; }
        }

        async Awaitable Clock()
        {
            double sent = Now;
            var reply = await Request(new JObject { ["type"] = "clock", ["clientTick"] = sent });
            double at = receivedAt, trip = at - sent;
            clocks.RemoveAll(clock => at - clock.at > 30000);
            clocks.Add(((double)reply["serverTick"] - (sent + at) / 2, trip, at));
            if (clocks.Count > 8) clocks.RemoveAt(0);
            RoundTripMs = (float)trip;
        }

        async void KeepClock()
        {
            try { await Clock(); }
            catch (Exception) { End(); }
        }

        public Awaitable<JObject> Request(JObject message)
        {
            var reply = new AwaitableCompletionSource<JObject>();
            string trouble = !Open ? "Not connected" : pending.Count >= MostPending || Backlog > MostQueued ? "Connection busy" : null;
            if (trouble != null) reply.SetException(new LobbyException(trouble));
            else
            {
                string id = (++requests).ToString();
                message["requestId"] = id;
                pending[id] = (reply, Now + ReplyMs);
                Enqueue(Encoding.UTF8.GetBytes(message.ToString(Formatting.None)), WebSocketMessageType.Text);
            }
            return reply.Awaitable;
        }

        public void Send(byte[] frame) { if (Open) Enqueue(frame, WebSocketMessageType.Binary); }

        void Enqueue(byte[] data, WebSocketMessageType type)
        {
            Interlocked.Add(ref queued, data.Length);
            lock (outgoing)
            {
                outgoing.Enqueue((data, type));
                if (sending) return;
                sending = true;
            }
            _ = Task.Run(SendAll);
        }

        async Task SendAll()
        {
            try
            {
                while (true)
                {
                    (byte[] data, WebSocketMessageType type) next;
                    lock (outgoing) if (!outgoing.TryDequeue(out next)) { sending = false; return; }
                    if (next.type == WebSocketMessageType.Close) await socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, null, over.Token).ConfigureAwait(false);
                    else await socket.SendAsync(new ArraySegment<byte>(next.data), next.type, true, over.Token).ConfigureAwait(false);
                    Interlocked.Add(ref queued, -next.data.Length);
                }
            }
            catch (Exception) { over.Cancel(); }  // the reading side tells of the end
        }

        async Task Receive()
        {
            var buffer = new byte[16384];
            int length = 0;
            try
            {
                while (true)
                {
                    if (length == buffer.Length)
                    {
                        if (length >= MostReceived) break;
                        Array.Resize(ref buffer, length * 2);
                    }
                    var part = await socket.ReceiveAsync(new ArraySegment<byte>(buffer, length, buffer.Length - length), over.Token).ConfigureAwait(false);
                    if (part.MessageType == WebSocketMessageType.Close) break;
                    length += part.Count;
                    if (!part.EndOfMessage) continue;
                    double at = Now;
                    if (part.MessageType == WebSocketMessageType.Binary) arrived.Enqueue(new Arrived { frame = buffer.AsSpan(0, length).ToArray(), at = at });
                    else
                    {
                        // Texts that look like dates stay texts.
                        using var reader = new JsonTextReader(new StringReader(Encoding.UTF8.GetString(buffer, 0, length))) { DateParseHandling = DateParseHandling.None };
                        arrived.Enqueue(new Arrived { message = JObject.Load(reader), at = at });
                    }
                    length = 0;
                }
            }
            catch (Exception) { }  // cut off, closed or not to be understood: over in any case
            arrived.Enqueue(default);
            socket.Dispose();
        }

        /// <summary>Every frame.</summary>
        public void Pump()
        {
            while (!closed && arrived.TryDequeue(out var next))
            {
                if (next.message == null && next.frame == null) { End(); return; }
                receivedAt = next.at;
                try
                {
                    if (next.frame != null) { Frame?.Invoke(next.frame); continue; }
                    string id = (string)next.message["requestId"];
                    bool refused = (string)next.message["type"] == "error";
                    AwaitableCompletionSource<JObject> reply = null;
                    if (id != null && pending.Remove(id, out var asked)) reply = asked.reply;
                    if (!refused)
                    {
                        try { Message?.Invoke(next.message); }
                        finally { reply?.SetResult(next.message); }
                    }
                    else if (id == null) Message?.Invoke(next.message);
                    else reply?.SetException(new LobbyException((string)next.message["code"], next.message));
                }
                catch (Exception error) { Debug.LogException(error); }
            }
            if (!Open) return;
            foreach (var asked in pending)
            {
                if (asked.Value.until > Now) continue;
                pending.Remove(asked.Key);
                asked.Value.reply.SetException(new LobbyException("Request timeout"));
                break;  // the next one next frame
            }
            if (Now < nextClock) return;
            nextClock = Now + ClockMs;
            KeepClock();
        }

        /// <summary>The connection is of no use any more.</summary>
        public void End()
        {
            if (closed) return;
            Close();
            Lost?.Invoke();
        }

        /// <summary>Ends the connection after what is still to be sent.</summary>
        public void Close()
        {
            if (closed) return;
            closed = true;
            if (open) { Enqueue(Array.Empty<byte>(), WebSocketMessageType.Close); over.CancelAfter(1500); }
            else over.Cancel();
            var left = new List<AwaitableCompletionSource<JObject>>();
            foreach (var asked in pending.Values) left.Add(asked.reply);
            pending.Clear();
            foreach (var reply in left) reply.SetException(new LobbyException("Connection closed"));
        }
    }
}
