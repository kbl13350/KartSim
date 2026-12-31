using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by Json.NET
    /// <summary>What webui/garage/garage.json (tools/webui_garage.py) knows of a kart.</summary>
    sealed class GarageKart
    {
        /// <summary>The name of its files, which the search knows too.</summary>
        public string inside;
        public int? grade, rarity, unique, effectLock;
        public int exceed;
        public int[] locks, defaults, scores;
        public float?[] input;
        public Dictionary<string, float> radar;
        public string[] functions;
        public bool factory;

        public int Grade => grade ?? -1;
        /// <summary>The build of parts it takes: legacy, x, v1 or xun.</summary>
        public string Family => Grade switch { >= 0 and <= 6 => "legacy", 7 => "x", 8 => "v1", 9 => "xun", _ => null };
        public bool Xun => Grade == 9;
        public bool Upgradable => Grade is >= 0 and <= 6 or 9;
        static readonly int[] places = { 0, 2, 1, 3 };
        public bool Locked(int slot) => locks[places[slot]] != 0;
        public bool CoatingLocked => locks[4] != 0;
        public bool LampLocked => locks[5] != 0;
        public bool EffectLocked => effectLock is not (null or 0) || exceed <= 0;
    }
    sealed class GaragePart
    {
        public string family, slot, name;
        public int itemId, value, grade;
        public int? legacyCategory, legacyRarity;
        public string legacyTitle, legacyImagePath, legacyEffect, legacyDescription;
        public Dictionary<string, float> legacySpec;
        public Dictionary<string, string> legacySetSpec;
        /// <summary>What the kart was built with: it is never kept in the profile.</summary>
        [JsonIgnore] public bool builtIn;
        public bool Same(GaragePart other) => other != null && (family, slot, itemId, value, grade, builtIn) == (other.family, other.slot, other.itemId, other.value, other.grade, other.builtIn);
        /// <summary>The colour of its frame.</summary>
        public int? Quality => family == "legacy" ? legacyRarity : grade;
    }
    sealed class GarageLook { public string family, slot, title, color, icon, effect, previewModel, texturePath; public int id, textureIndex; }
    sealed class GarageFilm { public string name, error; public float ms; public int frames; }
    /// <summary>The heights of things on their cards at moments of one round, by category.</summary>
    sealed class GarageMoves { public float ms; public Dictionary<int, float[]> heights; }
    /// <summary>What the live cards need (LiveCards): which movement of cards.kpk a character has there, the paint a kart comes with, the tyre marks there
    /// are, and the camera before each kind of thing: place, view and the angle it sees, on the web client's axes.</summary>
    sealed class GarageCards { public Dictionary<int, int> of; public Dictionary<string, int> paints; public HashSet<int> skidMarks; public Dictionary<string, float[]> cameras; }
    sealed class GarageSkill { public int id, groupId; public string label, field; public float[] values; }
    sealed class GarageAbility { public int id, level; public string label, field; public float delta; }
    sealed class GarageExceed { public int id, textureType, accelLevel, timeLevel; }
    sealed class GarageWeight { public float enchantVariable, generalWeight, enchantWeight, publicCutDown; }
    sealed class GarageRow { public float[] values; public float fallback; }
    /// <summary>A control of one of the original's windows as the web client lays it out.</summary>
    sealed class WebNode
    {
        public string kind, name, frame, picture, text, align, letters;
        public float[] at, uv, margin;
        public bool hidden, wrap, right, middle, closes;
        public string[] series, colors;
        public string color, rim;
        public int? size, stroke, space, columns;
        public float[] font, shift;
        public float? turn;
        public WebNode[] parts;
        public Dictionary<string, string> strings;
        /// <summary>The same control under another name at another place.</summary>
        public WebNode Moved(string to, params float[] place) { var copy = (WebNode)MemberwiseClone(); (copy.name, copy.at) = (to, place); return copy; }
    }
    sealed class WebStyle { public JArray frame; public int color; }
    sealed class GarageBook
    {
        public Dictionary<string, GarageKart> karts;
        public Dictionary<string, GarageWeight> weights;
        public Dictionary<string, GarageRow[]> body;
        // Json.NET reads Type.FullName for these dictionaries. IL2CPP crashes on a jagged
        // array as a generic argument. Lists preserve the same JSON rows and indexing.
        public Dictionary<int, Dictionary<string, List<int[]>>> grid;
        public Dictionary<string, int> partScores;
        public Dictionary<int, List<int[]>> skillScores;
        public GaragePart[] parts;
        public Dictionary<string, string> models, words;
        public Dictionary<string, GarageFilm> films;
        public GarageMoves moves;
        public GarageLook[] lamps, effects, coatings;
        public GarageSkill[] skills;
        public GarageAbility[] abilities;
        public GarageExceed[] exceedTypes;
        public int[] exceedUnable, plates;
        public Dictionary<int, int> rarities;
        public Dictionary<string, WebNode> trees;
        public Dictionary<string, JArray[]> frames;
        public Dictionary<string, WebStyle[]> styles;
        public JArray[] bar, tutorial;
        /// <summary>What a kept ability is called and does.</summary>
        public Dictionary<int, string[]> told;
        public Dictionary<string, JArray> buttons;
        public GarageCards cards;
    }
#pragma warning restore 0649

    /// <summary>What was changed on one kart, as the web client keeps it in the profile ("garage"/"builds"/"item:serial").</summary>
    sealed class GarageBuild
    {
        public readonly GaragePart[] parts = new GaragePart[4];
        public int coating, lamp, effect, level = -1, exceed;
        public int[] points = new int[4];
        public (int id, int points)[] skills;
        public bool active;
        public int[] abilities;

        public bool Raised => level >= 0;
        public GarageBuild Copy()
        {
            var copy = (GarageBuild)MemberwiseClone();
            var made = new GarageBuild { coating = copy.coating, lamp = copy.lamp, effect = copy.effect, level = copy.level, exceed = copy.exceed, points = (int[])points.Clone(), skills = ((int, int)[])skills?.Clone(), active = active, abilities = (int[])abilities?.Clone() };
            for (int i = 0; i < 4; i++) made.parts[i] = parts[i];
            return made;
        }

        public static GarageBuild Of(JObject kept, GarageKart kart)
        {
            var build = new GarageBuild();
            if (kept == null) return build;
            for (int i = 0; i < 4; i++) if (kept[Garage.Slots[i]] is JObject part) build.parts[i] = part.ToObject<GaragePart>();
            if (kept["cosmetics"] is JObject looks) (build.coating, build.lamp, build.effect) = ((int?)looks["coating"] ?? 0, (int?)looks["tailLamp"] ?? 0, (int?)looks["boosterEffect"] ?? 0);
            if (kept["progression"] is JObject raised && (string)raised["kind"] == (kart.Xun ? "xun" : "classic"))
            {
                build.level = (int)raised["level"];
                if (raised["points"] is JArray points) build.points = points.Select(point => (int)point).ToArray();
                if (raised["skills"] is JArray skills) build.skills = skills.Select(skill => ((int)skill["id"], (int)skill["points"])).ToArray();
            }
            if (kept["factory"] is JObject factory) (build.active, build.abilities) = ((bool)factory["active"], factory["abilities"].Select(id => (int)id).ToArray());
            build.exceed = (int?)kept["exceedType"] ?? 0;
            return build;
        }

        /// <summary>The same with what is kept but not known here.</summary>
        public JObject Write(JObject before, GarageKart kart)
        {
            var kept = before == null ? new JObject() : (JObject)before.DeepClone();
            for (int i = 0; i < 4; i++)
                if (parts[i] is { } part) kept[Garage.Slots[i]] = Json(part); else kept.Remove(Garage.Slots[i]);
            if (coating + lamp + effect > 0)
            {
                var looks = new JObject { ["family"] = kart.Xun ? "xun" : "classic" };
                if (lamp > 0) looks["tailLamp"] = lamp;
                if (effect > 0) looks["boosterEffect"] = effect;
                if (coating > 0) looks["coating"] = coating;
                kept["cosmetics"] = looks;
            }
            else kept.Remove("cosmetics");
            if (Raised) kept["progression"] = kart.Xun
                ? new JObject { ["kind"] = "xun", ["level"] = level, ["skills"] = new JArray(Skills.Select(skill => new JObject { ["id"] = skill.id, ["points"] = skill.points })) }
                : new JObject { ["kind"] = "classic", ["level"] = level, ["points"] = new JArray(points) };
            else kept.Remove("progression");
            if (abilities != null) kept["factory"] = new JObject { ["active"] = active, ["abilities"] = new JArray(abilities) };
            else kept.Remove("factory");
            if (exceed > 0) kept["exceedType"] = exceed; else kept.Remove("exceedType");
            return kept;
        }

        static JObject Json(GaragePart part)
        {
            var json = JObject.FromObject(part, JsonSerializer.Create(new JsonSerializerSettings { NullValueHandling = NullValueHandling.Ignore }));
            json.Remove("name");
            return json;
        }

        public (int id, int points)[] Skills => skills ?? new[] { (1, 0), (4, 0), (7, 0) };
        public int Level => Math.Max(0, level);
        static readonly int[] budget = { 0, 2, 5, 10, 20, 35 };
        public int Budget(bool xun) => xun ? Level * (Level + 1) / 2 : budget[Level];
        public int Left(bool xun) => Budget(xun) - (xun ? Skills.Sum(skill => skill.points) : points.Sum());
        /// <summary>Where one 升级 leads: karts of the grades 3 to 6 and 迅 go up by one level, the others to the top.</summary>
        public int Next(GarageKart kart, bool full) => full || kart.Grade is >= 0 and <= 2 ? 5 : Level + 1;
    }

    /// <summary>The garage's rules, worked out as the web client does (client/src/ui/garage-*.ts).</summary>
    static class Garage
    {
        public static readonly string[] Slots = { "engine", "handle", "wheel", "booster" };
        /// <summary>The five values of the list 性能, in the order of the page.</summary>
        public static readonly string[] Fields = { "TransAccelFactor", "DriftEscapeForce", "SteerConstraint", "NormalBoosterTime", "DriftMaxGauge" };
        static readonly string[] legacy = { "transAccelFactor", "driftEscapeForce", "steerConstraint", "normalBoosterTime", "driftMaxGauge" };
        /// <summary>Which of the values a slot's part makes.</summary>
        static readonly int[] made = { 0, 2, 1, 3 };
        static GarageBook book;
        /// <summary>The pictures that come with the phone's app (tools/webui_garage.py).</summary>
        static readonly PicturePak pictures = new("garage.pak");

        /// <summary>On the phone before anything else here; on the computer all of it lies beside the app and is read when it is asked for.</summary>
        public static async Awaitable Open()
        {
            if (!WebUi.Wanted) await pictures.Open();
            await Read();
        }
        /// <summary>The same without the pictures.</summary>
        public static async Awaitable Read()
        {
            if (WebUi.Wanted || book != null) return;
            book = JsonConvert.DeserializeObject<GarageBook>(System.Text.Encoding.UTF8.GetString(await GamePack.Read("garage.json")));
        }
        /// <summary>The phone's garage is left.</summary>
        public static void Close() => pictures.Forget();

        // KartPlate reads the original RGBA pixels so it can match the plain plate on each chassis.
        internal static byte[] PlateSheet() => pictures.Read("plates");

        public static GarageBook Book => book ??= JsonConvert.DeserializeObject<GarageBook>(File.ReadAllText(Path.Combine(WebUi.Folder, "garage/garage.json")));
        public static GarageKart Kart(int itemId, string systemKey = null) => Book.karts.TryGetValue(itemId != 0 ? itemId.ToString() : systemKey ?? "practiceKart", out var kart) ? kart : null;
        /// <summary>The picture of that name; other than plain letters are written as their numbers.</summary>
        public static Texture2D Art(string name) => !WebUi.Wanted ? pictures[name] : WebUi.Has("garage/" + name) ? WebUi.Picture("garage/" + name) : null;
        public static string Spelled(string name) => string.Concat(name.Select(letter => letter is >= 'a' and <= 'z' or >= 'A' and <= 'Z' or >= '0' and <= '9' or '_' or '-' or '@' ? letter.ToString() : $"~{(int)letter:x}"));
        public static string Word(string key) => Book.words.TryGetValue(key, out string text) ? GameLanguage.Translate(text) : key;

        public static string SlotName(int slot, string family) => slot == 3 ? family == "legacy" ? "部件" : "加速器" : slot == 0 ? "引擎" : slot == 1 ? "方向盘" : "车轮";

        /// <summary>All parts of a kind, the best first.</summary>
        public static GaragePart[] Parts(string family, int slot)
        {
            var all = Book.parts.Where(part => part.family == family && part.slot == Slots[slot]);
            return (family == "legacy" ? all.OrderBy(part => part.legacyRarity ?? int.MaxValue) : all.OrderByDescending(part => part.value).ThenByDescending(part => part.itemId)).ToArray();
        }

        public static string Icon(GaragePart part) => Spelled(part.family == "legacy" ? "legacy:" + part.legacyImagePath : $"parts:parts{char.ToUpper(part.slot[0])}{part.slot[1..]}{(part.family == "xun" ? "12_" : $"_{part.itemId}")}{part.grade}");
        public static GarageFilm Film(GaragePart part) => part.family == "xun" && Book.models.TryGetValue($"{part.slot}:{part.itemId}", out string model) && Book.films.TryGetValue(model, out var film) && film.error == null ? film : null;
        /// <summary>How much lower than at rest a thing of that kind is on its card now; null for those that stand still.</summary>
        public static float? Lower(int category)
        {
            if (!Book.moves.heights.TryGetValue(category, out var heights)) return null;
            float at = Time.unscaledTime * 1000 % Book.moves.ms / Book.moves.ms * heights.Length;
            return Mathf.Lerp(heights[(int)at % heights.Length], heights[((int)at + 1) % heights.Length], at % 1);
        }
        /// <summary>The best part of its colour has a glow.</summary>
        public static bool Best(GaragePart part) => part.family == "xun" && Book.parts.Where(other => other.family == "xun" && other.slot == part.slot && other.grade == part.grade).OrderBy(other => other.value).ThenBy(other => other.itemId).Last().itemId == part.itemId;

        /// <summary>What sits in a slot, also what the kart was built with.</summary>
        public static GaragePart In(GarageKart kart, GarageBuild build, int slot)
        {
            string family = kart.Family;
            if (build.parts[slot] is { } part && part.family == family && !(family == "xun" && part.itemId == 1)) return Known(part);
            if (family == "xun") return Array.Find(Book.parts, one => one.family == "xun" && one.slot == Slots[slot] && one.itemId == kart.defaults[slot]);
            if (family is not ("x" or "v1")) return null;
            int score = Scores(kart, new GarageBuild())[made[slot]], grade = 4;
            var ranges = Book.grid[kart.Grade][Fields[made[slot]]];
            for (int i = ranges.Count - 1; i >= 0; i--) if (score >= ranges[i][0]) { grade = 4 - i; break; }
            string quality = Word(grade switch { 1 => "loGradeUnique", 2 => "loGradeLegend", 3 => "loGradeRare", _ => "loGradeAverage" });
            return new GaragePart { family = family, slot = Slots[slot], itemId = family == "v1" ? 2 : 1, grade = grade, builtIn = true, name = $"{(family == "v1" ? "V1" : "X")} {quality} 基本 {SlotName(slot, family)}" };
        }

        static GaragePart Known(GaragePart part) => Array.Find(Book.parts, one => one.Same(part)) ?? part;
        public static string NameOf(GaragePart part) => part.name ?? Known(part).name ?? part.legacyTitle;

        // ---- the values

        static float F(double value) => (float)value;
        static float Round(float value) => F(Math.Floor(F(value + (value < 0 ? -0.5 : 0.5))));

        static int Project(int field, float input, GarageRow[] rows, bool xun)
        {
            var w = rows[field].values;
            float score = field switch
            {
                0 => Round(F(F(F(input - w[1]) * (!xun && input <= F(1.85) ? w[3] : w[2])) + w[0])),
                1 => F(input / w[0]),
                2 => Round(xun ? F(F(input + w[0]) * w[1]) : F(F(F(input - w[1]) * w[2]) + w[0])),
                3 => xun ? F(F(input - F(-w[0])) - F(-w[1])) : F(F(input - w[1]) + w[0]),
                _ => F(input * w[0]),
            };
            return (short)((int)Math.Truncate(score) & 0xffff);
        }

        static float Inverse(int field, int value, GarageRow[] rows)
        {
            var w = rows[field].values;
            return field is 0 or 2 ? F(F(F(value - w[0]) / w[2]) + w[1]) : field == 1 ? F(value * w[0]) : F(F(value - w[0]) + w[1]);
        }

        static int Ability(string field) => Array.IndexOf(legacy, field);

        /// <summary>The five values with everything that was changed; `without` leaves out one slot's part.</summary>
        public static int[] Scores(GarageKart kart, GarageBuild build, int without = -1)
        {
            bool xun = kart.Xun;
            var rows = Book.body[xun ? "xun" : "x-v1"];
            var input = kart.input.Select((value, field) => value ?? rows[field].fallback).ToArray();
            if (xun)
            {
                var scores = input.Select((value, field) => Project(field, value, rows, true)).ToArray();
                for (int slot = 0; slot < 4; slot++)
                    if (slot != without && In(kart, build, slot) is { } part && Book.partScores.TryGetValue($"{72 + slot}:{part.itemId}", out int more)) scores[made[slot]] += more;
                if (build.Raised)
                    foreach (var (id, points) in build.Skills)
                    {
                        if (points == 0) continue;
                        var bonus = Book.skillScores[id][points];
                        for (int i = 0; i < 4; i++) scores[i < 2 ? i : i + 1] += bonus[i];
                    }
                return scores.Select(score => score & 0xffff).ToArray();
            }
            bool old = kart.Family == "legacy";
            for (int slot = 0; slot < 4; slot++)
            {
                if (build.parts[slot] is not { } part || slot == without) continue;
                if (old)
                {
                    foreach (var (name, by) in part.legacySpec ?? new Dictionary<string, float>()) if (Ability(name) is >= 0 and var field) input[field] = F(input[field] + by);
                }
                else input[made[slot]] = Inverse(made[slot], part.value, rows);
            }
            if (build.active)
                foreach (var one in build.abilities.Select(id => Array.Find(Book.abilities, one => one.id == id)))
                    if (one != null && Ability(one.field) is >= 0 and var field) input[field] = F(input[field] + F(one.delta));
            var found = input.Select((value, field) => Project(field, value, rows, false));
            return (old ? found : found.Select(score => score & 0xffff)).ToArray();
        }

        // ---- the web of the page 升级

        static readonly (string weight, string field)[] radar = { ("DragFactor", "dragFactor"), ("ForwardAccelForce", "forwardAccel"), ("TransAccelFactor", "transAccelFactor"), ("TeamBoosterTime", "teamBoosterTime"),
            ("NormalBoosterTime", "normalBoosterTime"), ("StartBoosterTimeSpeed", "startBoosterTimeSpeed"), ("DriftMaxGauge", "driftMaxGauge"), ("DriftEscapeForce", "driftEscapeForce"), ("CornerDrawFactor", "cornerDrawFactor") };
        /// <summary>What none to ten points of 升级 add.</summary>
        internal static readonly Dictionary<string, float[]> Points = new()
        {
            ["dragFactor"] = new[] { 0, -1e-4f, -2e-4f, -3e-4f, -4e-4f, -5e-4f, -6e-4f, -7e-4f, -8e-4f, -0.001f, -0.0012f }, ["forwardAccel"] = new[] { 0, 0.1f, 0.2f, 0.3f, 0.4f, 0.5f, 0.6f, 0.7f, 0.8f, 1, 1.5f },
            ["cornerDrawFactor"] = new[] { 0, 1e-4f, 2e-4f, 3e-4f, 4e-4f, 5e-4f, 6e-4f, 7e-4f, 8e-4f, 9e-4f, 0.001f }, ["steerConstraint"] = new[] { 0, 0.01f, 0.02f, 0.03f, 0.04f, 0.05f, 0.06f, 0.08f, 0.11f, 0.15f, 0.2f },
            ["driftEscapeForce"] = new[] { 0, 1f, 3, 6, 10, 15, 20, 26, 33, 40, 50 },
            ["transAccelFactor"] = new[] { 0, 1e-4f, 3e-4f, 6e-4f, 0.001f, 0.0014f, 0.0019f, 0.0025f, 0.0032f, 0.004f, 0.005f }, ["startBoosterTimeSpeed"] = new[] { 0, 5f, 10, 15, 20, 30, 40, 50, 65, 80, 100 },
        };

        /// <summary>The eight corners of the web, 0 to 100: as built and as changed.</summary>
        public static (float[] plain, float[] raised) Radar(GarageKart kart, GarageBuild build)
        {
            if (kart.radar == null) return default;
            var changed = new Dictionary<string, float>(kart.radar);
            void Add(string field, float by) { if (by != 0 && changed.ContainsKey(field)) changed[field] = F(changed[field] + by); }
            foreach (var part in build.parts)
                foreach (var (name, by) in part?.legacySpec ?? new Dictionary<string, float>()) if (name != "driftMaxGauge" || changed[name] != 1) Add(name, by);
            foreach (var part in build.parts)
                foreach (var (name, text) in part?.legacySetSpec ?? new Dictionary<string, string>()) if (changed.ContainsKey(name) && float.TryParse(text, out float set)) changed[name] = set;
            if (build.active) foreach (int id in build.abilities) if (Array.Find(Book.abilities, one => one.id == id) is { } ability) Add(ability.field, ability.delta);
            if (build.Raised)
            {
                void Spent(string field, int on) => Add(field, Points[field][build.points[on]]);
                Spent("dragFactor", 0); Spent("forwardAccel", 0);
                Spent("cornerDrawFactor", 1);
                Spent("driftEscapeForce", 2);
                Spent("transAccelFactor", 3); Spent("startBoosterTimeSpeed", 3);
            }
            Dictionary<string, float> plain = new(), raised = new();
            foreach (var (name, field) in radar)
            {
                var weight = Book.weights[name];
                float from = kart.radar[field], own = Math.Max(0, F(F(F(F(from - weight.publicCutDown) / weight.enchantVariable) * weight.generalWeight) * kart.radar["DescEngineGrade"]));
                float more = F(F(F(F(changed[field] - from) / weight.enchantVariable) * weight.enchantWeight) * kart.radar["DescEngineGrade"]);
                (plain[name], raised[name]) = (own, Math.Max(0, F(own + more)));
            }
            float[] Corners(Dictionary<string, float> of) => new[] { of["DriftMaxGauge"], of["TeamBoosterTime"] + of["NormalBoosterTime"] + of["StartBoosterTimeSpeed"], of["TransAccelFactor"], of["DragFactor"] + of["ForwardAccelForce"],
                of["DriftEscapeForce"] + of["CornerDrawFactor"] + kart.radar["DescCornering"], kart.radar["DescStability"], kart.radar["DescBalance"], kart.radar["DescEnchantCap"] }
                .Select(value => (Mathf.Clamp(value, 20, 70) - 10) * 100 / 60).ToArray();
            return (Corners(plain), Corners(raised));
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        /// <summary>How many karts come out with other values than the web client's.</summary>
        public static int Check() => Book.karts.Values.Count(kart => kart.scores != null && !Scores(kart, new GarageBuild()).SequenceEqual(kart.scores));
#endif
    }
}
