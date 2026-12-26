using System.Linq;

namespace KartClient
{
    /// <summary>What the sheets of results of the rooms' other games have of their own (multiplayer-result-view.ts).</summary>
    static class ResultSheets
    {
        const int Rows = 8;
        const float BoxWide = 166;

        /// <summary>The sheet of the duo games and of 组队夺旗赛; null: one of the ordinary ones.</summary>
        public static ArtNode[] Page(RaceSnapshot race) => race.gameplay is "speedDuo" or "itemDuo" or "flagTeam" ? ArenaArt.Data.pages["result-" + race.gameplay] : null;

        /// <summary>Of more than eight the first seven and the player's own.</summary>
        public static RaceResult[] Shown(RaceResult[] results, string own)
        {
            if (results.Length <= Rows) return results;
            int local = System.Array.FindIndex(results, result => result.playerId == own);
            return local < Rows ? results.Take(Rows).ToArray() : results.Take(Rows - 1).Append(results[local]).ToArray();
        }

        /// <summary>The boxes with the points of the duo teams stand side by side at the right, only of teams that race. False: this one does not.</summary>
        public static bool Box(RaceSnapshot race, string name, ref float x)
        {
            if (race.gameplay != "speedDuo" || !(name.StartsWith("bg") && name.Length > 2 || name.EndsWith("/tpBoardTemplate"))) return true;
            int team = name.StartsWith("bg") ? System.Array.FindIndex(RoomGames.Data["duoColors"].ToArray(), one => "bg" + one["alias"] == name) + 1 : name[5] - '0';
            var teams = race.roster.Select(member => member.team ?? 0).Distinct().OrderBy(one => one).ToList();
            int at = teams.IndexOf(team);
            // Laid out for four teams.
            x += (4 - teams.Count + at - (team - 1)) * BoxWide;
            return at >= 0;
        }

        /// <summary>The ground of the own row, which the sheet has in the colour of the first team.</summary>
        public static string Ground(RaceSnapshot race, string picture, int team)
        {
            var own = race.gameplay == "flagTeam" ? ArenaArt.Data.ownFlag : RoomGames.Duo(race.gameplay) ? ArenaArt.Data.own : null;
            return own != null && picture == own[0] && team > 0 ? own[team - 1] : picture;
        }

        /// <summary>The last column: the time, in 夺旗赛 what was captured or how long the flag was held.</summary>
        public static string Time(RaceSnapshot race, RaceResult result)
        {
            if (result.elapsedMs is not { } time) return "未完成";
            if (race.rules?.flag is not { } flag || !flag.players.TryGetValue(result.playerId, out var bearer)) return RaceNews.Clock(time);
            return race.gameplay == "flagTeam" ? bearer.captures.ToString() : RaceNews.Clock(bearer.heldMs);
        }
    }
}
