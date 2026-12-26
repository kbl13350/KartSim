using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The best runs of the time attack, which stay with their account (app/account-local-data.ts of the web client): another
    /// account on the same device begins without any. What was driven before runs had owners belongs to the first account that
    /// signed in after that.
    /// </summary>
    static class Records
    {
        static readonly string[] parts = { "", ".kart", ".crashes", ".boosters" };

        /// <summary>The account whose runs these are; empty without a login.</summary>
        public static string Owner { get; private set; } = "";
        /// <summary>The runs without an owner are this account's.</summary>
        public static bool First { get; private set; }

        static string Key(string track) => Owner == "" ? "best." + track : $"best.{Owner}.{track}";
        static string Held(string track) => First && !PlayerPrefs.HasKey(Key(track)) ? "best." + track : Key(track);

        public static int Best(string track) => PlayerPrefs.GetInt(Held(track), 0);
        /// <summary>What the best run on a track was driven with.</summary>
        public static (string kart, int crashes, int boosters) Run(string track)
        {
            string key = Held(track);
            return (PlayerPrefs.GetString(key + parts[1], ""), PlayerPrefs.GetInt(key + parts[2]), PlayerPrefs.GetInt(key + parts[3]));
        }

        public static void Keep(string track, int ms, string kart, int crashes = 0, int boosters = 0)
        {
            string key = Key(track);
            PlayerPrefs.SetInt(key, ms);
            PlayerPrefs.SetString(key + parts[1], kart);
            PlayerPrefs.SetInt(key + parts[2], crashes);
            PlayerPrefs.SetInt(key + parts[3], boosters);
        }

        public static void Forget(string track) { foreach (string part in parts) PlayerPrefs.DeleteKey(Key(track) + part); }

        /// <summary>This account has signed in.</summary>
        public static void BelongTo(AccountInfo account)
        {
            string owner = $"{account.username}.{account.createdAt}", place = Server.Place + ".records";
            if (owner == Owner) return;
            Owner = owner;
            if (PlayerPrefs.GetString(place, "") == "") PlayerPrefs.SetString(place, owner);
            First = Server.Place == "server" && PlayerPrefs.GetString(place) == owner;
        }
    }
}
