using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649
    [Serializable] public class FeaturedReplay { public int id, speed, booster, bestMs; public string title, note, trackId, trackName, nickname, kartName; public long createdAt; }
#pragma warning restore 0649

    /// <summary>A recording that can be watched (timeattack/ready-replays.ts of the web client).</summary>
    sealed class ReplayEntry
    {
        public enum From { Mine, League, Others }

        public From from;
        public TrackEntry track;
        public SoloMode mode;
        public string title, trackTitle, rider, shownRider, kart, note;
        public int ms;
        /// <summary>When it was driven or published, 0 if nobody knows.</summary>
        public long at;
        /// <summary>The record it belongs to, or where the server has it.</summary>
        public string key;

        /// <summary>In Beijing's time, as everybody sees it.</summary>
        public string Date => at == 0 ? "—" : DateTimeOffset.FromUnixTimeMilliseconds(at).ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-MM-dd HH:mm");
        public string Settings => Way(mode);
        public static string Way(SoloMode mode) =>
            $"{(mode.version != SoloMode.Now ? $"复古 S{mode.speed}" : mode.speed == SoloMode.Standard ? "标准速度" : mode.speed == SoloMode.Endless ? "无限" : $"S{mode.speed}")} / {(mode.team ? "组队赛" : "个人赛")}";
        public string FileName
        {
            get
            {
                static string Clean(string name)
                {
                    string plain = string.Concat(name.Select(letter => char.IsControl(letter) || "<>:\"/\\|?*".IndexOf(letter) >= 0 ? '_' : letter)).Trim('.', ' ');
                    return plain == "" ? "replay" : plain[..Math.Min(60, plain.Length)];
                }
                return $"{Clean(track?.id ?? trackTitle)}_{Clean(rider)}_{Math.Max(0, ms)}ms.ksv";
            }
        }
    }

    /// <summary>The recordings the player brings along or takes away: a folder that the system's file manager shows.</summary>
    static class ReplayFiles
    {
        const long Largest = 8 << 20;
        public static string Folder => Directory.CreateDirectory(Path.Combine(Application.persistentDataPath, "replays")).FullName;
        public static FileInfo[] All => new DirectoryInfo(Folder).GetFiles("*.ksv").OrderByDescending(file => file.LastWriteTimeUtc).ToArray();
        public static bool Shows => !Application.isMobilePlatform;
        public static void Show() => Application.OpenURL(new Uri(Folder).AbsoluteUri);

        /// <summary>Reads a file; an InvalidDataException tells what is wrong with it.</summary>
        public static Ksv Read(FileInfo file)
        {
            if (file.Length > Largest) throw new InvalidDataException("录像文件不能超过 8 MB。");
            return Sound(Ksv.Read(File.ReadAllBytes(file.FullName)));
        }

        /// <summary>The same if there is a way to be watched in it.</summary>
        public static Ksv Sound(Ksv run)
        {
            if (run.players.Count is < 1 or > 8 || run.records.Count != run.players.Count) throw new InvalidDataException("KSV 车手和轨迹数量无效。");
            foreach (var stamps in run.records)
            {
                if (stamps.Length is < 2 or > 60000) throw new InvalidDataException("KSV 轨迹帧数无效。");
                for (int i = 0; i < stamps.Length; i++) if (stamps[i].time < (i == 0 ? 0 : stamps[i - 1].time)) throw new InvalidDataException("KSV 时间轴无效。");
                if (stamps[^1].time <= 0) throw new InvalidDataException("KSV 没有可播放的时间轴。");
            }
            return run;
        }
    }

    public partial class Server
    {
        [Serializable] class FeaturedList { public FeaturedReplay[] replays; }
        public async Awaitable<FeaturedReplay[]> Featured() => Read<FeaturedList>(await Ask("/api/timeattack/featured")).replays ?? Array.Empty<FeaturedReplay>();
    }

    public partial class OnlinePages
    {
        /// <summary>The runs of this device, newest first.</summary>
        private protected ReplayEntry[] MyReplays() => SoloGhost.All().Select(file =>
        {
            var (id, mode) = SoloMode.Of(Path.GetFileNameWithoutExtension(file.Name));
            string key = mode.Key(id);
            var track = Content.Known(id);
            int ms = Records.Best(key);
            string title = track == null ? id : TitleOf(track);
            return new ReplayEntry { from = ReplayEntry.From.Mine, track = track, mode = mode, trackTitle = title, title = $"{title}　{RaceNews.Clock(ms)}", rider = DriverName, kart = Records.Run(key).kart, ms = ms, key = key, at = new DateTimeOffset(file.LastWriteTimeUtc).ToUnixTimeMilliseconds() };
        }).ToArray();

        private protected static string TitleOf(TrackEntry track) => (track.reverse ? "[反]" : "") + track.title;

        private protected async Awaitable<ReplayEntry[]> LeagueReplays() => (await server.Featured()).Select(one =>
        {
            var track = Content.Known(one.trackId);
            return new ReplayEntry { from = ReplayEntry.From.League, track = track, mode = new SoloMode(one.speed, one.booster != 0), trackTitle = track == null ? one.trackName ?? one.trackId : TitleOf(track), title = one.title, note = one.note, rider = one.nickname, kart = one.kartName,
                ms = one.bestMs, at = one.createdAt, key = "/api/timeattack/featured/replay?id=" + one.id };
        }).ToArray();

        private protected async Awaitable<ReplayEntry[]> OtherReplays(TrackEntry track, SoloMode mode) =>
            (await server.RankingOf(track.id, mode)).rows.Where(row => row.hasReplay).Select(row => RankedReplay(track, mode, row)).ToArray();

        private protected static ReplayEntry RankedReplay(TrackEntry track, SoloMode mode, RankingRow row) => new()
        {
            from = ReplayEntry.From.Others, track = track, mode = mode, trackTitle = TitleOf(track), title = $"第{row.rank}名　{row.nickname}　{RaceNews.Clock(row.bestMs)}", rider = row.nickname, shownRider = row.self ? row.nickname + "（我）" : null,
            kart = row.kartName, ms = row.bestMs, at = row.updatedAt, key = Server.RankedRecording(track.id, mode, row.accountId),
        };

        async Awaitable<byte[]> FileOf(ReplayEntry one) => one.from == ReplayEntry.From.Mine ? SoloGhost.Recording(one.key)?.Write() ?? throw new InvalidDataException("录像不存在或缺少可导出的 replay 数据。") : await server.Recording(one.key);

        /// <summary>Plays it; `back` is called on the page afterwards, `start` just before the page is left.</summary>
        private protected void WatchReplay(ReplayEntry one, Action start, Action back, Action<string> refuse) => Run(async () =>
        {
            if (one.track == null) { refuse($"赛道 {one.trackTitle} 不在当前目录。"); return; }
            Ksv run;
            try { run = ReplayFiles.Sound(Ksv.Read(await FileOf(one))); }
            catch (Exception error) when (error is InvalidDataException || error is ServerException { EndsLogin: false }) { refuse(error.Message); return; }
            WatchRun(run, one.track, one.mode, one.rider, one.ms, start, back);
        });

        void WatchRun(Ksv run, TrackEntry track, SoloMode mode, string rider, int ms, Action start, Action back)
        {
            start();
            menus.RaceTask(new Replay(run, track, new SoloMode(mode.speed == SoloMode.Endless ? SoloMode.Endless : SoloMode.Standard, mode.team), rider, ms).Task(back));
        }

        /// <summary>Writes it into the folder, the very bytes that are watched.</summary>
        private protected void TakeAway(ReplayEntry one, Action<string> tell) => Run(async () =>
        {
            try
            {
                File.WriteAllBytes(Path.Combine(ReplayFiles.Folder, one.FileName), await FileOf(one));
                tell($"已导出 {one.FileName}");
                if (ReplayFiles.Shows) ReplayFiles.Show();
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException || error is ServerException { EndsLogin: false }) { tell("导出失败：" + error.Message); }
        });

        /// <summary>A file is watched once, or becomes the ghost of its track and way, with its time as the record (导入影子).</summary>
        private protected void BringIn(FileInfo file, bool keep, Action start, Action back, Action<TrackEntry, SoloMode> kept, Action<string> refuse)
        {
            try
            {
                var run = ReplayFiles.Read(file);
                var track = Content.Everything.FirstOrDefault(one => one.id.Equals(run.track, StringComparison.OrdinalIgnoreCase));
                if (track == null) { refuse($"赛道 {run.track} 不在当前目录。"); return; }
                var mode = new SoloMode(run.speed, false);
                int ms = run.bestMs > 0 ? run.bestMs : Math.Max(0, run.records[0][^1].Ms - Ksv.GoMs);
                if (!keep) { WatchRun(run, track, mode, run.players[0].name is { Length: > 0 } name ? name : "Replay", ms, start, back); return; }
                Records.Keep(mode.Key(track.id), ms, Content.Kart(run.players[0].kart)?.title ?? "");
                PlayerPrefs.Save();
                SoloGhost.Keep(mode.Key(track.id), run);
                kept(track, mode);
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException) { refuse("导入失败：" + error.Message); }
        }

        private protected static void Forget(ReplayEntry mine)
        {
            Records.Forget(mine.key);
            PlayerPrefs.Save();
            SoloGhost.Delete(mine.key);
        }
    }
}
