namespace KartClient
{
    /// <summary>
    /// A kart that is now a vehicle and now a character: which of the two is seen (class _a of the web client's world.js). It waits as the
    /// character, departs as the vehicle, turns into the character 0.1 s after a booster begins and back when that ends.
    /// </summary>
    public sealed class LinkedShow
    {
        const int Drive = 18, Boost = 14;
        double clock, due;
        int before;
        bool turned;

        public bool Character { get; private set; } = true;

        public void Reset() => (clock, due, before, turned, Character) = (0, 0, 0, false, true);

        /// <summary>In the garage, and in a race when the countdown shows 2. Returns whether that changes anything.</summary>
        public bool Depart() => Turn(false);

        // The first turn of a race counts even if it is the character's already.
        bool Turn(bool character)
        {
            bool changed = !turned || Character != character;
            (turned, Character) = (true, character);
            return changed;
        }

        /// <summary>Returns the movement a change begins with, or 0. `speed`: the kart has no dual booster.</summary>
        public int Update(int booster, bool speed, float deltaTime)
        {
            clock += deltaTime;
            int begin = 0;
            bool again = speed && booster == 11 && before != 0;
            if (booster != before || again)
            {
                if (before != 0)
                {
                    due = 0;
                    if (Turn(false)) begin = Drive;
                }
                before = booster;
                if (speed ? !again && booster is not (0 or 1 or 2 or 13 or 14 or 15 or 16 or 18 or 19) : booster == 3) due = clock + 0.1;
            }
            if (due == 0 || due >= clock) return begin;
            due = 0;
            return Turn(true) ? Boost : begin;
        }
    }
}
