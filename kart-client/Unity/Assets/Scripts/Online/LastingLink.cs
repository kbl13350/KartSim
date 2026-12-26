using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// A connection to one of the server's sockets that says hello with the login and comes back by itself after it was lost.
    /// All it tells comes out of Pump, on Unity's main thread.
    /// </summary>
    abstract class LastingLink
    {
        const double ReplyMs = 10000, PingMs = 25000;
        protected const int SessionEnded = 4001;

        readonly string address, path;
        readonly Func<string> token;
        readonly int[] waits;
        readonly CancellationTokenSource over = new();
        readonly ConcurrentQueue<(int line, JObject message)> arrived = new();
        readonly Dictionary<string, (AwaitableCompletionSource<JObject> reply, double until)> pending = new();
        readonly SemaphoreSlim writing = new(1);
        WebSocket socket;
        int line, attempts, requests;
        double again, nextPing;
        protected bool Stopped { get; private set; }
        public bool Open { get; private set; }

        protected LastingLink(string address, string path, Func<string> token, params int[] waits)
        {
            (this.address, this.path, this.token, this.waits) = (address, path, token, waits);
            _ = Connect();
        }

        /// <summary>What came and is no answer.</summary>
        protected abstract void Take(string type, JObject message);
        /// <summary>The connection is gone; with false it does not come back.</summary>
        protected abstract bool Lost(bool was, int code);
        protected abstract Exception Refused(string code, JObject answer = null);

        static double Now => RoomSocket.Now;

        async Task Connect()
        {
            int mine = ++line;
            again = double.MaxValue;
            string hello = new JObject { ["type"] = "hello", ["token"] = token() ?? "" }.ToString(Formatting.None);
            int code = 0;
            try
            {
                using var limit = CancellationTokenSource.CreateLinkedTokenSource(over.Token);
                limit.CancelAfter(20000);
                var found = await Task.Run(() => RoomSocket.Dial(new Uri("ws" + address["http".Length..] + path), limit.Token));
                if (Stopped || mine != line) { found.Dispose(); return; }
                socket = found;
                await Write(found, hello);
                code = await Task.Run(() => Receive(found, mine));
            }
            catch (Exception error) { if (!Stopped) Debug.Log($"{path}: {error.GetBaseException().Message}"); }
            arrived.Enqueue((mine, new JObject { ["type"] = "lost", ["code"] = code }));
        }

        async Task<int> Receive(WebSocket from, int mine)
        {
            var buffer = new byte[16384];
            using var whole = new MemoryStream();
            while (true)
            {
                var part = await from.ReceiveAsync(new ArraySegment<byte>(buffer), over.Token).ConfigureAwait(false);
                if (part.MessageType == WebSocketMessageType.Close) return (int)(from.CloseStatus ?? 0);
                whole.Write(buffer, 0, part.Count);
                if (whole.Length > 1 << 22) return 0;
                if (!part.EndOfMessage) continue;
                if (part.MessageType == WebSocketMessageType.Text)
                    try { arrived.Enqueue((mine, JObject.Parse(Encoding.UTF8.GetString(whole.GetBuffer(), 0, (int)whole.Length)))); }
                    catch (JsonException) { }
                whole.SetLength(0);
            }
        }

        async Task Write(WebSocket to, string text)
        {
            await writing.WaitAsync();
            try { await to.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(text)), WebSocketMessageType.Text, true, over.Token); }
            finally { writing.Release(); }
        }

        protected bool Send(JObject fields)
        {
            if (!Open) return false;
            _ = Sent(Write(socket, fields.ToString(Formatting.None)));
            return true;
        }

        static async Task Sent(Task writing) { try { await writing; } catch (Exception) { } }  // the reader finds out

        /// <summary>Hands on what has arrived.</summary>
        public virtual void Pump()
        {
            double now = Now;
            while (arrived.TryDequeue(out var one)) if (one.line == line) Arrived(one.message);
            if (Stopped) return;
            if (now >= again) _ = Connect();
            if (Open && now >= nextPing) { nextPing = now + PingMs; Send(new JObject { ["type"] = "ping" }); }
            foreach (var late in pending.Where(one => one.Value.until < now).ToArray()) { pending.Remove(late.Key); late.Value.reply.SetException(Refused("TIMEOUT")); }
        }

        void Arrived(JObject message)
        {
            string type = (string)message["type"], request = (string)message["requestId"];
            if (type == "lost")
            {
                bool was = Open;
                (Open, socket) = (false, null);
                Fail("CONNECTION_CLOSED");
                if (Lost(was, (int)message["code"])) again = Now + waits[Math.Min(attempts++, waits.Length - 1)]; else Stopped = true;
            }
            else if (request != null && pending.Remove(request, out var asked))
            {
                if (type == "error") asked.reply.SetException(Refused((string)message["code"] ?? "INTERNAL_ERROR", message)); else asked.reply.SetResult(message);
            }
            else
            {
                if (type == "welcome") (Open, attempts, nextPing) = (true, 0, Now + PingMs);
                Take(type, message);
            }
        }

        void Fail(string code)
        {
            foreach (var one in pending.Values.ToArray()) one.reply.SetException(Refused(code));
            pending.Clear();
        }

        protected string NextId(string prefix) => prefix + ++requests;
        protected void GiveUp() => Stopped = true;

        /// <summary>Asks something and waits for the answer, if need be until the connection is there.</summary>
        protected async Awaitable<JObject> Request(JObject fields)
        {
            for (double until = Now + ReplyMs; !Open;)
            {
                if (Stopped) throw Refused("CONNECTION_CLOSED");
                if (Now > until) throw Refused("DATA_SERVICE_UNAVAILABLE");
                await Awaitable.NextFrameAsync();
            }
            string id = NextId("r");
            var reply = new AwaitableCompletionSource<JObject>();
            pending[id] = (reply, Now + ReplyMs);
            fields["requestId"] = id;
            Send(fields);
            return await reply.Awaitable;
        }

        /// <summary>Ends it, after everything that was sent before.</summary>
        public virtual void Stop()
        {
            if (Stopped) return;
            (Stopped, line) = (true, line + 1);
            var closing = socket;
            _ = Task.Run(async () =>
            {
                await writing.WaitAsync();
                over.Cancel();
                closing?.Dispose();
            });
            Fail("CONNECTION_CLOSED");
        }
    }
}
