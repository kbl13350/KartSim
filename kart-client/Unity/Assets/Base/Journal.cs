using System;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;

namespace KartBase
{
    // Only a successful first screen promotes a candidate. The signed high-water mark is independent of rollback.
    internal sealed class Journal
    {
        readonly string root;
        readonly Func<byte[], Release> verify;
        readonly long floor;
        internal Release Good { get; private set; }
        internal Release Previous { get; private set; }
        internal Release Highest { get; private set; }
        internal long Blocked { get; private set; }

        sealed class Attempts { public long serial; public int count; }
        Attempts attempts = new();
        string FileAt(string name) => Path.Combine(root, name);

        internal Journal(string root, long floor, Func<byte[],Release> verify)
        {
            this.root = root;
            this.floor = floor;
            this.verify = verify;
            Good = Load("active");
            Previous = Load("previous");
            Highest = new[] { Good, Previous, Load("highest") }.Where(x => x != null).OrderByDescending(x => x.serial).FirstOrDefault();
            if (File.Exists(FileAt("trying")))
            {
                try { attempts = JsonConvert.DeserializeObject<Attempts>(File.ReadAllText(FileAt("trying"))) ?? new Attempts(); }
                catch (JsonException) { attempts = new Attempts(); }
            }
            // A previous launcher may have blocked the release now bundled with the new player.
            // Only newer updates can roll back to a release at or above the installed floor.
            if (File.Exists(FileAt("blocked")) && long.TryParse(File.ReadAllText(FileAt("blocked")), out var blocked)
                && blocked > floor) Blocked = blocked;
            if (attempts.count >= 2 && attempts.serial > floor && new[] { Good, Previous }.Any(x => x != null && x.serial != attempts.serial &&
                x.serial != Blocked && x.serial >= floor && x.@base <= BaseInfo.Generation))
            {
                Blocked = Math.Max(Blocked, attempts.serial);
                Storage.Write(FileAt("blocked"), Encoding.ASCII.GetBytes(Blocked.ToString()));
            }
        }

        Release Load(string name)
        {
            string file = FileAt(name);
            if (!File.Exists(file)) return null;
            try { return verify(File.ReadAllBytes(file)); }
            catch (Exception) { return null; } // A broken cache entry cannot authorize any content.
        }

        internal Release[] Candidates(Release first) => new[] { first, Good, Previous }
            .Where(r => r != null && r.serial >= floor && r.serial != Blocked && r.@base <= BaseInfo.Generation)
            .GroupBy(r => r.serial).Select(g => g.First()).ToArray();

        internal void Observe(Release remote)
        {
            if (remote != null && remote.serial >= floor)
            {
                if (Highest == null || remote.serial > Highest.serial)
                {
                    Storage.Write(FileAt("highest"), remote.Signed);
                    Highest = remote;
                }
                else if (remote.serial == Highest.serial && !remote.Signed.SequenceEqual(Highest.Signed))
                    throw new InvalidDataException("更新序号冲突");
            }
        }

        internal Release Select(Release remote)
        {
            Observe(remote);
            if (Highest == null || Highest.serial < floor) return null;
            if (Highest.@base > BaseInfo.Generation) throw new BaseRequiredException();
            return Highest.serial == Blocked ? Candidates(null).FirstOrDefault() : Highest;
        }

        internal bool Retrying(Release candidate) => attempts.serial == candidate.serial && attempts.count > 0;

        internal void Trying(Release candidate)
        {
            attempts = new Attempts { serial = candidate.serial, count = attempts.serial == candidate.serial ? attempts.count + 1 : 1 };
            Storage.Write(FileAt("trying"), Encoding.UTF8.GetBytes(JsonConvert.SerializeObject(attempts)));
        }

        internal void Promote(Release candidate)
        {
            if (Good?.serial != candidate.serial)
            {
                if (Good != null && Good.serial != Blocked)
                {
                    Storage.Write(FileAt("previous"), Good.Signed);
                    Previous = Good;
                }
                Storage.Write(FileAt("active"), candidate.Signed);
                Good = candidate;
            }
            File.Delete(FileAt("trying"));
            attempts = new Attempts();
        }
    }

    internal sealed class BaseRequiredException : IOException
    {
        public BaseRequiredException() : base("需要安装新版客户端") {}
    }
}
