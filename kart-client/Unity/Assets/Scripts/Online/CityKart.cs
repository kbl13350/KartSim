using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>A kart with its driver on the streets of 卡丁城: the packs it is made of, fetched beside the game, and how it is put together.</summary>
    sealed class CityKart
    {
        PackData rider;
        WornItems items;
        RoomEquipment worn;
        int character;

        public PackData Chassis { get; private set; }
        public KartParameters Parameters { get; private set; }

        /// <summary>A line has the colours of a room of single racers: one for each seat, by its name (individual-rider-colors.ts).</summary>
        static int Dye(string instance, int slot) => MultiRaceRules.RiderDye(new RoomSnapshot { roomId = $"city:{instance}", mode = "individual", gameplay = "ordinary" }, new RoomMember { slot = slot });

        /// <summary>`game`: for the player's own, which the garage has painted; what cannot be shown here is the practice kart's.</summary>
        public static async Awaitable<CityKart> Fetch(RoomEquipment worn, string server, RaceGame game = null)
        {
            int its = worn.itemIds.GetValueOrDefault(3), character = worn.itemIds.GetValueOrDefault(1) is > 0 and var chosen ? chosen : 2;
            var all = game ? game.WithGarage(worn.itemIds, its) : worn.itemIds;
            var items = await RiderWear.Fetch(all, server, game);
            try { if (Content.Kart(its) is { } entry) return await Fetch(entry, character, items, worn, server, game); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"kart {its}, driver {character}: {error.Message}"); }
            return await Fetch(Content.Kart(0), 2, null, worn, server, false);
        }

        static async Awaitable<CityKart> Fetch(KartEntry entry, int character, WornItems items, RoomEquipment worn, string server, bool mine)
        {
            var kart = new CityKart { Chassis = await Content.Get("karts", entry, server), items = items, character = character, worn = worn };
            await KartDriving.Load(int.Parse(entry.id), server, items?.worn, mine);
            int linked = kart.Chassis.Document.linked;
            var driver = linked > 0 ? Content.Linked(linked) : Content.Rider(character, entry.pose) ?? Content.Rider(2, entry.pose);
            if (driver != null && kart.Chassis.Document.mount >= 0) kart.rider = await Content.Get("riders", driver, server);
            kart.Parameters = RacePhysics.Parameters(kart.Chassis.Bytes(kart.Chassis.Document.physicsKart).ToArray()) ?? throw new InvalidDataException("赛车的驾驶数据读不出来");
            return kart;
        }

        public int Pet => worn.itemIds.GetValueOrDefault(RiderWear.PetSlot);

        public KartView Build(string instance, int slot)
        {
            var paint = Content.Paint(worn.itemIds.GetValueOrDefault(2));
            var view = KartView.Create(new GamePack(Chassis, paint) { Plate = worn.itemIds.GetValueOrDefault(KartPlate.Slot) }, rider == null ? null
                : new GamePack(rider, Chassis.Document.linked > 0 ? paint : Content.Dye(Dye(instance, slot), character)));
            if (items != null) view.Dress(items);
            view.Racing = true;
            return view;
        }

        /// <summary>The colour of its mark on the map.</summary>
        public static int Color(string instance, int slot) => RaceArt.Data.dyes.TryGetValue(Dye(instance, slot), out int color) ? color & 0xffffff : 0xffffff;
    }
}
