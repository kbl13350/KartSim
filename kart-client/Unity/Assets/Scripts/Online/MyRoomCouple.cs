using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the server
    public sealed class CoupleRider { public string accountId, nickname; public int slot; public long since; }
    public sealed class CoupleOffer { public long id, until; public CoupleRider peer; public bool @out; public string message; }
    public sealed class CoupleState { public CoupleRider partner; public CoupleRider[] riders; public CoupleOffer proposal; }
#pragma warning restore 0649

    /// <summary>情侣 in 小屋 (couple-window.ts): who may write a letter to whom, and what follows from it. The windows for it are the pages'.</summary>
    sealed class MyRoomCouple
    {
        readonly Server server;
        public Func<bool> Here;
        public Action<string> Tell;
        /// <summary>Asks with a title, words and two answers.</summary>
        public Func<string, string, string, string, Awaitable<bool>> Ask;
        /// <summary>The windows: a letter to answer, one to write to one of them, and news, which is good (`true`) or bad.</summary>
        public Action<CoupleOffer> Letter;
        public Action<CoupleRider[], CoupleRider> Write;
        public Action<bool, string> News;
        public Action Shut;
        /// <summary>The ring is gone from the player's things.</summary>
        public Action Broken;
        public Func<bool> Open;
        /// <summary>News wait for it, where a window of their own would take the place of another one.</summary>
        public Func<Awaitable> Free;

        /// <summary>The player has one prompt at a time, in the room and in 仓库 alike.</summary>
        static MyRoomCouple current;
        static MyRoomCouple Now => current is { } one && (one.pairing || one.Open()) ? one : null;
        /// <summary>The letter that the player has answered or taken back last: the server tells the room of that too, perhaps later than it answers.</summary>
        static long answered;
        long proposal;
        bool answering, pairing;
        int turn;

        public MyRoomCouple(Server server) => this.server = server;

        int Begin(long id) { (current, proposal, answering, pairing) = (this, id, false, true); return ++turn; }
        void Stop() { turn++; answering = pairing = false; Shut(); }

        public static string Word(string key) => MyRoomBook.Word(key);
        static string Refused(string code) => code switch
        {
            "COUPLE_ROOM_REQUIRED" => Word("errorDeclareLoveAtMyRoom"), "COUPLE_PENDING" => Word("declareLoveErrorMsg3"), "COUPLE_GONE" => Word("errorDeclareeLoveTimeout"),
            "COUPLE_UNAVAILABLE" or "BLOCKED_TARGET" => Word("declareLoveErrorMsg4"), "ITEM_NOT_ENOUGH" => Word("errorNoHaveLoveCard"), "ALREADY_PAIRED" => Word("declareLoveErrorMsg2"),
            "PARTNER_CHANGED" => Word("msgServiceUnavailableBreakCouple"), _ => "操作失败，请稍后再试。",
        };
        async Awaitable<CoupleState> State(JObject body = null) => (await server.Couple(body)).ToObject<CoupleState>();
        static string Filled(string words, params string[] values)
        {
            words = GameLanguage.Translate(words);
            foreach (string value in values) { int at = words.IndexOf("%s", StringComparison.Ordinal); if (at >= 0) words = words[..at] + value + words[(at + 2)..]; }
            return words;
        }
        public static string Asked(CoupleOffer offer) => Filled(Word("declareLoveMsgFormat"), offer.peer.nickname, offer.peer.nickname);

        /// <summary>A rider who was pressed, or news of a letter; the answer of both sides comes from the server, perhaps before one's own.</summary>
        public async void Take(JObject news, string rider)
        {
            string happened = (string)news?["event"];
            long id = (long?)news?["id"] ?? 0;
            var old = Now;
            if (id > 0 && id == answered) return;
            if (!Here() || news == null && old != null || id > 0 && old != null && id < old.proposal) return;
            bool dismissed = old is { answering: true } && old.proposal == id && happened != "accepted";
            old?.Stop();
            if (dismissed) return;
            int mine = Begin(id);
            bool Gone() => mine != turn || !Here();
            try
            {
                if (news != null && Free != null) { await Free(); if (Gone()) return; }
                if (happened == "accepted") { Accepted((string)news["nickname"]); return; }
                if (happened is "broken" or "declined") { News(false, happened == "declined" ? Word("declineCoupleMsg") : Filled(Word("brokenCoupleMsgFormat"), (string)news["nickname"])); return; }
                if (happened is "expired" or "cancelled") { Tell(Word(happened == "expired" ? "declareLoveErrorMsg8" : "declareLoveErrorMsg4")); return; }
                var state = await State();
                if (Gone() || news != null && state.proposal?.id != id) return;
                if (state.proposal is { @out: true } own)
                {
                    proposal = own.id;
                    if (!await Ask(Word("declareLove"), Word("declareLoveErrorMsg1"), "取消告白", "返回") || Gone()) return;
                    answering = true;
                    await State(new JObject { ["action"] = "cancel", ["id"] = own.id });
                    answered = own.id;
                }
                else if (state.proposal is { } theirs)
                {
                    proposal = theirs.id;
                    if (theirs.message != "") await Ask(theirs.peer.nickname, theirs.message, "确定", null);
                    if (!Gone()) Letter(theirs);
                }
                else
                {
                    await server.LoadOwned();
                    if (Gone()) return;
                    var chosen = rider != null ? state.riders.FirstOrDefault(one => one.accountId == rider) : state.riders.FirstOrDefault();
                    string problem = state.partner != null ? "declareLoveErrorMsg2" : !server.Owned.Any(one => one.category == 23 && one.itemId == 4 && one.quantity > 0) ? "errorNoHaveLoveCard"
                        : chosen != null ? null : rider != null ? "errorInvalidRider" : "errorDeclareLoveAtMyRoom";
                    if (problem != null) Tell(Word(problem)); else Write(state.riders, chosen);
                }
            }
            catch (ServerException refused) { if (!Gone()) Tell(Refused(refused.Code)); }
            finally { if (mine == turn) pairing = false; }
        }

        /// <summary>The ring: ends it after a question.</summary>
        public async void Break()
        {
            if (Now != null) return;
            int mine = Begin(0);
            bool Gone() => mine != turn || !Here();
            try
            {
                var state = await State();
                if (Gone()) return;
                if (state.proposal != null) { pairing = false; Take(null, null); return; }
                if (state.partner is not { } partner) { Tell(Word("errorInvalidRider")); return; }
                if (!await Ask(Word("breakCoupleCaption"), $"{partner.nickname}|{Word("warnBreakCouple")}", "确定", "取消") || Gone()) return;
                await State(new JObject { ["action"] = "break", ["accountId"] = partner.accountId, ["since"] = partner.since });
                await server.LoadOwned();
                if (!Here()) return;
                Broken?.Invoke();
                Tell(Word("msgSucceedToBreakCouple"));
            }
            catch (ServerException refused) { if (Here()) Tell(Refused(refused.Code)); }
            finally { if (mine == turn) pairing = false; }
        }

        void Accepted(string name) => News(true, Filled(Word("acceptMsg"), name, "1").Replace("%d", "1"));

        public async void Answer(CoupleOffer offer, bool yes)
        {
            int mine = turn;
            answering = pairing = true;
            try
            {
                var state = await State(new JObject { ["action"] = yes ? "accept" : "decline", ["id"] = offer.id });
                answered = offer.id;
                if (mine != turn || !Here()) return;
                Shut();
                if (yes && state.partner != null) Accepted(state.partner.nickname);
            }
            catch (ServerException refused) { if (mine == turn && Here()) { Shut(); Tell(Refused(refused.Code)); } }
            finally { if (mine == turn) pairing = false; }
        }

        /// <summary>Sends a letter; false when it was refused.</summary>
        public async Awaitable<bool> Send(CoupleRider to, string message, Func<bool> still)
        {
            try
            {
                var state = await State(new JObject { ["action"] = "send", ["accountId"] = to.accountId, ["message"] = message });
                proposal = state.proposal?.id ?? 0;
                if (still()) Shut();
                Tell(Word("declareLoveErrorMsg1"));
                return true;
            }
            catch (ServerException refused) { Tell(Refused(refused.Code)); return false; }
        }
    }
}
