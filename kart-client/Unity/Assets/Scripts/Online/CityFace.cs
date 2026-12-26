using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>What 卡丁城 shows over its picture, on the computer as in the web client, on the phone in the look of the mobile game.</summary>
    abstract class CityFace
    {
        protected readonly City city;
        protected RaceTalk talk;

        protected CityFace(City city) => this.city = city;

        /// <summary>The line at the top: where one is, the hour, who is here.</summary>
        public string Status { protected get; set; } = "";
        /// <summary>A window covers most of the picture: what else is over it steps aside.</summary>
        public bool Covered { protected get; set; }

        /// <summary>The sign for the menu, on the phone.</summary>
        public virtual void Pause() { }
        public abstract void Frame(double now, float seconds);
        public abstract void Dispose();
        /// <summary>What an open window makes of the keys.</summary>
        public virtual void Pressed(UnityEngine.InputSystem.Keyboard keys) { }

        /// <summary>A short notice of the game's own, over everything.</summary>
        public abstract void Toast(string text);

        /// <summary>The keys are for the line one writes in.</summary>
        public bool Talking => talk.Took;

        protected void Say(string text) => city.Talk.Say(city.Link, text);
    }
}
