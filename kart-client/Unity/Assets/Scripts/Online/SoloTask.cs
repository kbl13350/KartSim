using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>How a race with a task ended; without a finish it was given up.</summary>
    public struct SoloOutcome { public bool finished, timedOut, cleared; public int ms, crashes, boosters; }

    /// <summary>
    /// A race of one's own that somebody waits for (story/story-race.ts and timeattack/ranked-race.ts of the web client): its way and
    /// its rivals are not the ready page's, and the page hears how it ended.
    /// </summary>
    sealed class SoloTask
    {
        public TrackEntry track;
        public SoloMode mode;
        /// <summary>Whom it is against, asked for once before the first start; null for nobody.</summary>
        public Func<string, Awaitable<SoloGhost[]>> Rivals;
        /// <summary>At the line: whether it is won. Without it the race has no verdict, and may be a new best run.</summary>
        public Func<int, bool> Judge;
        /// <summary>After so long it ends without a finish; 0 for never.</summary>
        public int limitMs;
        /// <summary>At the line, with the recording of the run: hands it in, in place of the practice's way.</summary>
        public Action<SoloOutcome, Ksv> Line;
        /// <summary>Back on the ready page.</summary>
        public Action<SoloOutcome> Back;
        /// <summary>Not a race at all: the recording that is watched, which is the rival.</summary>
        public Replay Watch;
        /// <summary>A round of 极速方程: its drivers are in the physics, and it lasts until the last of them is in.</summary>
        public FormulaRace formula;
        /// <summary>The track that was chosen before stays the chosen one.</summary>
        public bool aside;
        /// <summary>What a lesson or a step of the story adds; its result is known when Back is called.</summary>
        public SoloMission mission;
        public SoloOutcome outcome;
    }
}
