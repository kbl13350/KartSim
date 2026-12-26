using System;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    public partial class OnlinePages
    {
        /// <summary>升级 and 车辆改装.</summary>
        private protected abstract partial class Bench
        {
            protected const string Improved = "强化配置已更新并立即生效。", NoneToRaise = "暂无可升级车辆";
            /// <summary>The words of the window 车辆强化.</summary>
            protected const string EachLevel = "逐级强化：点击升级后提升 1 级。", AllLevels = "一键升满：点击升级后直接提升至 5 级。", RaisedAtOnce = "强化完成后立即写入当前车辆。",
                RaiseSafe = "强化一定会成功，放心升级吧~", RaiseMost = "最高可强化到 5 级，强化点数随等级增加，性能槽最多 3 个！";

            /// <summary>On the page 升级 the kart that is driven is left alone when it cannot be raised.</summary>
            protected void TakeUpgradable()
            {
                if (!Practice && about.Upgradable) return;
                if (Karts(true).FirstOrDefault() is { } first) Ride(first); else empty = true;
            }

            protected GarageBuild Raised()
            {
                var next = build.Copy();
                next.level = build.Level;
                if (about.Xun) next.skills = ((int, int)[])build.Skills.Clone();
                return next;
            }

            /// <summary>One level up, or to the top.</summary>
            protected GarageBuild Higher(bool full)
            {
                var next = Raised();
                next.level = build.Next(about, full);
                return next;
            }

            /// <summary>The karts of 迅, which the window 车辆强化 offers.</summary>
            protected OwnedItem[] Xuns() => server.Owned.Where(one => one.itemId != 0 && Lasts(one) && Garage.Kart(one.itemId) is { Xun: true }).OrderByDescending(one => one.itemId).ToArray();

            protected static int SkillSlots(int level) => Mathf.Min(3, level);
            protected static int SkillPoints(int level) => level * (level + 1) / 2;

            // ---- the skills of a 迅

            protected static readonly string[] skillHelp = { "可根据车辆的等级使用强化点数提高性能。", "以概率触发的性能，会随着投入点数的增加而提高触发概率。", "可点击下端的性能强化槽选择性能，也可重新变更为其他性能。" };
            protected static string SkillName(int id) => Array.Find(Book.skills, one => one.id == id)?.label ?? $"技能{id}";
            /// <summary>Whether another row than this one has the skill.</summary>
            protected bool Taken(int id, int row) => Array.FindIndex(build.Skills, one => one.id == id) is >= 0 and var at && at != row;
            /// <summary>The points that come back when a row gets another skill.</summary>
            protected int Returned(int row, int picked) => picked == build.Skills[row].id ? 0 : build.Skills[row].points;

            protected void AddSkill(int at, int by)
            {
                var next = Raised();
                if (by > next.Left(true) || next.skills[at].points + by is < 0 or > 5) return;
                next.skills[at].points += by;
                Pointed(at, by > 0);
                Keep(next, Improved);
            }
            /// <summary>A skill was given a point, or one was taken from it.</summary>
            protected virtual void Pointed(int at, bool up) { }

            protected void TakeSkill(int row, int id)
            {
                var next = Raised();
                next.skills[row] = (id, 0);
                Keep(next, Improved);
            }

            // ---- 超负荷

            protected static readonly string[] exceedNames = { "S", "B", "L", "随机" };
            protected const int AnyExceed = 3;
            protected int Exceed => build.exceed > 0 ? build.exceed : about.exceed;
            protected static GarageExceed ExceedKind(int id) => Array.Find(Book.exceedTypes, one => one.id == id);
            /// <summary>The kind behind one of the names; null for chance.</summary>
            protected static GarageExceed ExceedOf(int choice) => choice is >= 0 and < AnyExceed ? ExceedKind(choice + 2) : null;
            /// <summary>Why the kind cannot be changed, or null.</summary>
            protected string ExceedClosed => item.kartType == 1 ? "道具车辆无法变更" : Book.exceedUnable.Contains(kart.itemId) ? "该车辆无法变更类型" : build.Level < 5 ? "车辆等级5级以上" : null;
            protected static string ExceedQuestion(int choice) => choice == AnyExceed ? "将随机变更超负荷类型。\n确定继续吗？" : $"确定将当前车辆的超负荷类型变更为 {exceedNames[choice]} 吗？";

            protected void TakeExceed(int choice)
            {
                var next = Raised();
                next.exceed = choice == AnyExceed ? UnityEngine.Random.Range(2, 5) : choice + 2;
                Keep(next, Improved);
            }

            // ---- the older karts

            protected static readonly string[] pointNames = { "速度", "弯道", "漂移", "加速器" };
            protected const int MostPoints = 10;
            protected const string NoAbilities = "属性为空（车辆等级3级以上可使用）";
            /// <summary>The abilities of 车辆改装 that are told of here, too.</summary>
            protected int[] Told => build.active ? build.abilities.Where(id => Book.told.ContainsKey(id)).ToArray() : Array.Empty<int>();

            protected void AddPoint(int at, int by)
            {
                var next = Raised();
                if (by > next.Left(false) || next.points[at] + by is < 0 or > MostPoints) return;
                next.points[at] += by;
                Keep(next, Improved);
            }

            protected void ResetPoints()
            {
                var next = Raised();
                next.points = new int[4];
                Keep(next, Improved);
            }

            /// <summary>What the corners of the web stand for, from the lower right one on; the fourth has two names.</summary>
            protected static readonly string[][] corners = { new[] { "集气速度" }, new[] { "加速时间" }, new[] { "加速", "最高速度" }, new[] { "竞速" }, new[] { "弯道" }, new[] { "稳定性" }, new[] { "平衡" }, new[] { "强化力量" } };
            /// <summary>Its corners' distance from the middle, for a picture of 1.</summary>
            protected const float WebReach = 272 * 0.4f / 224;
            protected static Vector2 Corner(int at) => new(Mathf.Sin(Mathf.PI / 4 * at + Mathf.PI / 8), Mathf.Cos(Mathf.PI / 4 * at + Mathf.PI / 8));
            Texture2D web;
            string webOf;

            /// <summary>The web of the kart's values, or null.</summary>
            protected Texture2D Web()
            {
                var (plain, raised) = Garage.Radar(about, build);
                if (plain == null) return null;
                string of = string.Join(",", plain.Concat(raised));
                if (of != webOf || !web) { if (web) UnityEngine.Object.Destroy(web); (web, webOf) = (Drawn(plain, raised), of); }
                return web;
            }

            /// <summary>The web of eight corners, twice as fine as the page: 224 of its points wide.</summary>
            static Texture2D Drawn(float[] plain, float[] raised)
            {
                const int size = 448;
                const float reach = 272 * 0.4f * 2;
                var pixels = new Color32[size * size];
                var sine = Enumerable.Range(0, 9).Select(i => new Vector2(Mathf.Sin(Mathf.PI / 4 * i + Mathf.PI / 8), Mathf.Cos(Mathf.PI / 4 * i + Mathf.PI / 8)) * reach / 100).ToArray();
                Color dark = WebUi.Hex(0x182a45), light = WebUi.Hex(0x1b355b), edge = WebUi.Hex(0x667482), more = WebUi.Hex(0x50c1ff), moreEdge = WebUi.Hex(0x7dd8ff), own = WebUi.Hex(0x1499ed);
                // How far within the line between two corners that point lies.
                float Within(Vector2 at, int side, float from, float to)
                {
                    Vector2 a = sine[side] * from, b = sine[side + 1] * to, way = (b - a).normalized;
                    return way.x * (at.y - a.y) - way.y * (at.x - a.x);
                }
                for (int row = 0; row < size; row++)
                    for (int column = 0; column < size; column++)
                    {
                        var at = new Vector2(column + 0.5f - size / 2f, row + 0.5f - size / 2f);
                        float angle = Mathf.Atan2(at.x, at.y) - Mathf.PI / 8;
                        int side = Mathf.Clamp((int)(Mathf.Repeat(angle, Mathf.PI * 2) / (Mathf.PI / 4)), 0, 7), next = (side + 1) % 8;
                        var color = Color.clear;
                        void Over(Color with, float alpha)
                        {
                            alpha = Mathf.Clamp01(alpha);
                            float all = alpha + color.a * (1 - alpha);
                            if (all <= 0) return;
                            var mixed = (with * alpha + color * (color.a * (1 - alpha))) / all;
                            color = new Color(mixed.r, mixed.g, mixed.b, all);
                        }
                        float ring = -Within(at, side, 100, 100);
                        if (ring < -3) continue;
                        Over(dark, ring + 0.5f);
                        Over(edge, 1.5f - Mathf.Abs(ring));
                        for (int i = 4; i >= 1; i--) Over(i % 2 == 1 ? dark : light, 0.5f - Within(at, side, i * 20, i * 20));
                        float much = -Within(at, side, raised[side], raised[next]);
                        Over(more, Mathf.Clamp01(much + 0.5f) * 0.45f);
                        Over(moreEdge, 1.5f - Mathf.Abs(much));
                        Over(own, 0.5f - Within(at, side, plain[side], plain[next]));
                        pixels[(size - 1 - row) * size + column] = color;
                    }
                var picture = new Texture2D(size, size, TextureFormat.RGBA32, true) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Trilinear };
                picture.SetPixels32(pixels);
                picture.Apply(true, true);
                return picture;
            }

            // ---- 车辆改装

            protected const string NoCube = "未装备改装魔方。", CubeHint = "装备改装魔方后可以使用粒子激活器强化车辆特别功能。", CubeIn = "已装备的改装魔方", CubeFirst = "请先装备粒子魔方/车辆后再进行自定义",
                NotLent = "当前车辆未满足本地改装适配条件；不代表官服无法装备魔方。";
            /// <summary>Whether the choice of abilities is shown, what was chosen there of three, and whose choice it is.</summary>
            protected bool choosing, chosen;
            protected readonly (int group, int level)[] draft = new (int, int)[3];
            protected int seat;
            string draftOf;

            protected bool Cube => build.abilities != null;
            protected bool Lent => about.factory && !Practice;
            /// <summary>What the main button does now.</summary>
            protected string CubeStep => !Cube ? "装备" : build.active ? "重置" : "装备粒子激活器";
            protected string CubeState => build.active ? "已激活" : "未激活";
            protected string AbilityIn(int at) => Array.Find(Book.abilities, one => one.id == build.abilities[at]) is { } one ? $"{one.label} · {one.level}级" : "属性为空";

            protected static IGrouping<int, GarageAbility>[] AbilityGroups => Book.abilities.GroupBy(one => one.id / 100).ToArray();
            protected static string GroupName(int group) => Array.Find(Book.abilities, one => one.id / 100 == group)?.label;
            /// <summary>Another place has it, or there is no kart for it.</summary>
            protected bool GroupTaken(int group) => !Lent || draft.Where((_, at) => at != seat).Any(one => one.group == group);
            protected bool DraftReady => Lent && chosen && draft.All(one => one.group != 0 && one.level != 0);

            /// <summary>Before the choice is drawn: it begins with what the kart has.</summary>
            protected void Draft()
            {
                if (!Cube) choosing = false;
                string now = $"{kart.itemId}:{build.active}:{string.Join(",", build.abilities ?? new int[3])}";
                if (now == draftOf || chosen && draftOf?.Split(':')[0] == kart.itemId.ToString()) return;
                (draftOf, chosen) = (now, false);
                for (int i = 0; i < 3; i++) { int id = build.abilities?[i] ?? 0; draft[i] = (id / 100, id % 100); }
            }

            protected void Change((int, int) to) => (draft[seat], chosen) = (to, true);

            protected void ShowChoice() { if (Cube) choosing = true; else Ask("提示", CubeFirst, "确认", null, null); }

            /// <summary>What the main button does: the cube is put in, filled, or emptied.</summary>
            protected void Work()
            {
                if (!Cube) Ask("确认", "装备改装魔方并立即记录到当前车辆？不消耗官服道具。", "确定", "取消", () => Filled(false, new int[3]));
                else if (build.active) Ask("确认", "立即重置当前车辆的粒子改记录？", "确定", "取消", () => Filled(false, new int[3]));
                else if (build.abilities.Contains(0)) choosing = true;
                else Ask("确认", "激活所选三项改装功能并立即应用到当前车辆？不消耗道具。", "确定", "取消", () => Filled(true, build.abilities));
            }

            protected void TakeDraft() => Filled(true, draft.Select(one => one.group * 100 + one.level).ToArray());

            void Filled(bool active, int[] abilities)
            {
                var next = build.Copy();
                (next.active, next.abilities, chosen) = (active, abilities, false);
                Keep(next);
            }
        }
    }
}
