using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What is seen and heard of one of the rooms' other games beside the race that all games have: before the loading, on the road,
    /// on the display and at the end. MultiRace keeps it; `Layer` is the display's, 1600 x 900 on a computer, at least so large on a phone.
    /// </summary>
    abstract class GameShow : IDisposable
    {
        protected MultiRace race;
        protected Sheet sheet;
        protected ItemPlayer player;
        ItemPlayer loops;
        ItemModels models;
        ItemDraws draws;
        protected RaceRules Rules => race.Race.rules;
        protected RectTransform Layer { get; private set; }
        protected static bool Web => WebUi.Wanted;

        /// <summary>What everybody sees before the loading screen (lobby-race-loader.ts).</summary>
        internal static async Awaitable Introduce(MultiRace race, Transform over, string server)
        {
            if (race.Race.rules is not { } rules) return;
            if (rules.runnerId != null) await RoadblockNotice.Show(over, rules.runnerId == race.Link.PlayerId);
            if (rules.draws != null && over) await RpNotice.Show(over, rules.draws[race.Link.PlayerId], server);
        }

        /// <summary>Null for games that show nothing of their own.</summary>
        internal static GameShow For(MultiRace race)
        {
            GameShow show = race.Mode switch
            {
                RaceMode.Runner or RaceMode.Blocker => new RoadblockShow(),
                RaceMode.Giant => new GiantShow(),
                RaceMode.Flag => new FlagShow(),
                RaceMode.Deathmatch => new DeathShow(),
                RaceMode.Brave => new BraveShow(),
                _ => null,
            };
            if (show != null) show.race = race;
            return show;
        }

        // ---- what of the usual display stays

        /// <summary>The own place in large figures; the list of all is always there.</summary>
        internal virtual bool Places => true;
        /// <summary>The clock, the shortest lap and how many laps are driven.</summary>
        internal virtual bool Laps => true;
        /// <summary>Winner, finish, retire.</summary>
        internal virtual bool Banners => true;

        /// <summary>The last ten seconds in large figures, and who drives the wrong way.</summary>
        internal virtual bool Course => true;
        /// <summary>Whose kart has a flag on the small map; the flag alone at a place of its own.</summary>
        internal virtual string FlagOn => null;
        internal virtual Vector3? FlagAt => null;
        /// <summary>The winners are shown on their stand.</summary>
        internal virtual bool Stand => true;
        /// <summary>Another order than that of the road.</summary>
        internal virtual void Rank(List<Racer> ranked) { }

        /// <summary>While the race loads; what cannot be had is left out.</summary>
        internal Awaitable Load(string server) => ArenaFiles.Load(server);

        internal void Begin(RectTransform layer)
        {
            Layer = layer;
            sheet = new Sheet(UiKit.Stretch("Game", layer));
            player = new ItemPlayer(8);
            loops = new ItemPlayer(2);
            (models, draws) = (ArenaFiles.Models(), new ItemDraws());
            Begin();
        }

        internal void Frame(double now, float seconds)
        {
            Show(now, seconds);
            draws.Show(race.Camera.transform, race.Camera.farClipPlane, race.Track);
        }

        protected virtual void Begin() { }
        /// <summary>After each step of the physics.</summary>
        internal virtual void Tick(double at) { }
        /// <summary>With each picture; `now` is the race's clock.</summary>
        protected virtual void Show(double now, float seconds) { }
        /// <summary>The runner asked to be put back onto the track, which this game does not allow.</summary>
        internal virtual void Refused() { }
        /// <summary>The race is over: takes its things off the road, and shows results of its own when it returns true.</summary>
        internal virtual bool Results(Action back) => false;

        public virtual void Dispose()
        {
            if (!Web) foreach (var part in new[] { Layer, foot }) if (part) UnityEngine.Object.Destroy(part.gameObject);
            player?.StopAll(); player?.Dispose();
            loops?.StopAll(); loops?.Dispose();
            draws?.Dispose();
            models?.Dispose();
        }

        // ---- helpers

        RectTransform foot;
        /// <summary>On a phone under results of its own the same as under the usual ones.</summary>
        protected void Foot(Action leave) => MobileResults.Foot(foot = UiKit.Stretch("Foot", race.Hud.Safe), race, leave);

        AudioSource loop;
        /// <summary>One sound that goes on while `on`.</summary>
        protected void Loop(ArenaFiles.Sound sound, bool on)
        {
            if (on == loop || on && ArenaFiles.Clip(sound) == null) return;
            if (on) loop = loops.Play(ArenaFiles.Clip(sound), 1, 0, true);
            else { loops.Stop(loop); loop = null; }
        }

        /// <summary>One of the models of ArenaFiles in this picture, `ms` of its own clock after it began.</summary>
        protected ItemModel Model(string key) => models?.Find(key) is > 0 and var number ? models[number] : null;
        protected void Put(string key, double ms, Vector3 at, Vector3 forward, Vector3 up, float scale = 1) =>
            Model(key)?.Draw(ms, Matrix4x4.TRS(at, Quaternion.LookRotation(forward, up), Vector3.one * scale), race.Camera.transform, draws);

        /// <summary>The kart of a racer in the scene, null while it is not to be seen.</summary>
        protected Transform Kart(string playerId) => race.Of(playerId) is { departed: false } racer && racer.view && racer.view.gameObject.activeSelf ? racer.view : null;

        protected void Sound(ArenaFiles.Sound sound) => ArenaFiles.Play(player, sound);

        /// <summary>Where the web client's stage begins in the display, that its middle is in the middle.</summary>
        protected Vector2 Stage => Web ? Vector2.zero : new Vector2((sheet.Root.rect.width - 1600) / 2, 0);

        protected static string Two(double ms, int unit, int most) => ((int)(ms / unit) % most).ToString("00");
    }
}
