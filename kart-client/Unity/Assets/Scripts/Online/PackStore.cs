using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    public static partial class Content
    {
        internal static IEnumerable<PackEntry> Karts => catalog.karts;
        internal static IEnumerable<PackEntry> Riders => catalog.riders;
        internal static string PlaceOf(PackEntry entry) => Cached(entry);
        internal static HashSet<string> Held() => Directory.Exists(Cache) ? new DirectoryInfo(Cache).GetFiles().Where(file => file.Extension == "").Select(file => file.Name).ToHashSet() : new();

        /// <summary>Fetches a pack without opening it. It has a name of its own until it is whole: a race may want the same one.</summary>
        internal static async Awaitable Fetch(string folder, PackEntry entry, string server, Action<float> progress)
        {
            string place = Cached(entry), ahead = place + ".ahead";
            try
            {
                await Download(AddressOf(folder, entry, server), entry, ahead, server, progress);
                if (File.Exists(place)) File.Delete(ahead); else File.Move(ahead, place);
            }
            catch
            {
                foreach (string left in Directory.GetFiles(Cache, entry.hash + ".ahead*")) File.Delete(left);
                throw;
            }
        }
    }

    /// <summary>The packs of the window 资源下载, group by group: how much of them is here, fetching them ahead and deleting them.</summary>
    static class PackStore
    {
        /// <summary>`folder` is null for what came with the game.</summary>
        public sealed class Group { public string id, title, about, folder; public PackEntry[] packs; public Group[] parts = Array.Empty<Group>(); public long bytes; }
        public struct State
        {
            public long here, done, whole;
            public bool queued;
            public readonly bool Complete => here >= whole;
            public readonly string Share => done > 0 && done * 100 < whole ? "<1%" : $"{(whole > 0 ? done * 100 / whole : 0)}%";
        }

        const int AtOnce = 3, MostMisses = 3;
        static Group[] groups;
        static HashSet<string> held = new();
        static readonly HashSet<PackEntry> wanted = new();
        static readonly List<(string folder, PackEntry entry)> queue = new();
        static readonly List<Group> jobs = new();
        static int workers, misses;
        static string address;

        /// <summary>What is on its way, with the bytes that are here already.</summary>
        public static readonly Dictionary<PackEntry, long> Loading = new();
        /// <summary>Why the last download failed.</summary>
        public static string Failure { get; private set; }
        public static Group[] Groups => groups ??= Sorted();

        static Group[] Sorted()
        {
            Group Of(string id, string title, string about, string folder, IEnumerable<PackEntry> packs)
            {
                var all = packs.OrderByDescending(pack => pack.bytes).ToArray();
                return new Group { id = id, title = title, about = about, folder = folder, packs = all, bytes = all.Sum(pack => (long)pack.bytes) };
            }
            var own = Directory.Exists(Application.streamingAssetsPath) ? new DirectoryInfo(Application.streamingAssetsPath).GetFiles("*", SearchOption.AllDirectories).Where(file => file.Directory.Name is not ("tracks" or "karts" or "riders")) : Array.Empty<FileInfo>();
            var tracks = Of("tracks", "赛道", "按主题下载：赛道模型、主题贴图与主题音乐", "tracks", Content.Tracks.Concat(Content.Songs));
            tracks.parts = Content.Themes.Select(theme => Of("track:" + theme.id, theme.title, $"{theme.title}主题的赛道", "tracks", Content.Tracks.Where(track => track.theme == theme.id).SelectMany(track => Content.SongsOn(track.id).Prepend<PackEntry>(track)).Distinct())).Where(theme => theme.packs.Length > 0).ToArray();
            return new[]
            {
                Of("home", "首页（基础资源）", "随游戏安装：界面、字体、首页场景、主菜单音乐、道具图片、道具与赛道目录、最初的赛道与车辆", null, own.Select(file => new PackEntry { id = Path.GetRelativePath(Application.streamingAssetsPath, file.FullName).Replace('\\', '/'), bytes = (int)file.Length, bundled = true })),
                tracks,
                Of("karts", "车辆", "全部车辆模型与贴图（选车、比赛、车库、商城预览）", "karts", Content.Karts),
                Of("characters", "角色", "全部角色模型（比赛、房间与车库）", "riders", Content.Riders),
            };
        }

        /// <summary>Looks anew what is here: races and pages fetch their packs by themselves.</summary>
        public static void Look() => held = Content.Held();
        public static bool Here(PackEntry entry) => entry.bundled || held.Contains(entry.hash);

        public static State Of(Group group)
        {
            var state = new State { whole = group.bytes };
            foreach (var entry in group.packs)
            {
                if (Here(entry)) { state.here += entry.bytes; continue; }
                if (Loading.TryGetValue(entry, out long some)) state.done += some;
                state.queued |= wanted.Contains(entry);
            }
            state.done += state.here;
            return state;
        }

        /// <summary>The groups that are being fetched.</summary>
        public static List<Group> Jobs { get { jobs.RemoveAll(job => !Of(job).queued); return jobs; } }

        public static void Want(Group group, string server)
        {
            (address, Failure, misses) = (server, null, 0);
            if (!jobs.Contains(group)) jobs.Add(group);
            foreach (var entry in group.packs) if (!Here(entry) && wanted.Add(entry) && !Loading.ContainsKey(entry)) queue.Add((entry is SongEntry ? "music" : group.folder, entry));
            for (int more = Mathf.Min(AtOnce - workers, queue.Count); more > 0; more--) Work();
        }

        public static void Stop(Group group = null)
        {
            if (group == null) wanted.Clear(); else wanted.ExceptWith(group.packs);
            queue.RemoveAll(one => !wanted.Contains(one.entry));
        }

        static async void Work()
        {
            workers++;
            while (queue.Count > 0)
            {
                var (folder, entry) = queue[0];
                queue.RemoveAt(0);
                Loading[entry] = 0;
                try
                {
                    await Content.Fetch(folder, entry, address, share => Loading[entry] = wanted.Contains(entry) ? (long)(share * entry.bytes) : throw new OperationCanceledException());
                    held.Add(entry.hash);
                    misses = 0;
                }
                catch (OperationCanceledException) { }
                catch (Exception error) { Failure = error.Message; if (++misses >= MostMisses) Stop(); }
                Loading.Remove(entry);
                wanted.Remove(entry);
            }
            workers--;
        }

        static IEnumerable<PackEntry> Removable(Group group) => group.packs.Where(entry => !entry.bundled && Here(entry));
        public static long Freed(Group group) => Removable(group).Sum(entry => (long)entry.bytes);

        public static void Delete(Group group)
        {
            foreach (var entry in Removable(group).ToArray()) { File.Delete(Content.PlaceOf(entry)); held.Remove(entry.hash); }
        }

        /// <summary>341.4 MB, 1.24 GB.</summary>
        public static string Size(long bytes) => bytes >= 1L << 30 ? $"{bytes / (double)(1L << 30):0.00} GB" : bytes >= 1L << 20 ? $"{bytes / (double)(1L << 20):0.0} MB" : $"{Math.Max(0, (bytes + 512) / 1024)} KB";
    }
}
