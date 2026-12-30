using System;
using System.Collections.Generic;
using KartClient;
using UnityEngine;
using static KartClient.TouchLayout;

static class TouchLayoutCheck
{
    static void Require(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    static void Near(Vector2 at, float x, float y, string what) =>
        Require(Vector2.Distance(at, new Vector2(x, y)) < 0.01f, what);

    static void Main()
    {
        var phone = new Vector2(2000, 900);
        var tablet = new Vector2(1600, 1200);
        var layout = new TouchLayout();
        Near(layout.Position(Left, phone, false), 165, 185, "left anchor");
        Near(layout.Position(Drift, phone, true), 1835, 175, "drift anchor");
        Near(layout.Position(Reset, tablet, false), 64, 760, "top anchor");
        Near(layout.Position(Burst, phone, false), 1440, 470, "speed burst");
        Near(layout.Position(Burst, phone, true), 1420, 560, "item burst");
        Near(layout.Position(Change, phone, true, 2), 1560, 505, "two slots");
        Near(layout.Position(Change, phone, true, 3), 1520, 640, "three slots");

        var ids = new HashSet<string>();
        foreach (var group in new[] { Common, Speed, Items })
            foreach (var key in group)
            {
                Require(ids.Add(key.id), "duplicate id " + key.id);
                foreach (var area in new[] { phone, tablet })
                {
                    bool items = group == Items;
                    var at = layout.Position(key, area, items);
                    Require(layout.Conflict(key, area, at, 1, items) == null, "default conflict " + key.id);
                    foreach (float scale in new[] { Minimum, 1f, Maximum })
                    {
                        var edge = Limit(key, area, new Vector2(-400, 4000), scale);
                        float radius = key.size * 0.43f * scale;
                        Require(edge.x >= radius && edge.y + radius <= area.y - Toolbar, "unsafe " + key.id);
                        var edit = new TouchLayout();
                        edit.Set(key, area, edge, scale);
                        var loaded = Parse(edit.Encode());
                        Require(loaded.Scale(key) == scale, "lost size " + key.id);
                        Near(loaded.Position(key, area, items), edge.x, edge.y, "lost position " + key.id);
                    }
                }
            }

        layout.Set(Left, phone, new Vector2(500, 450), 1.25f);
        Near(layout.Position(Change, phone, true, 2), 1560, 505, "steering changed the card");
        var saved = layout.Encode();
        var draft = Parse(saved);
        draft.Set(Left, phone, new Vector2(700, 500), 0.75f);
        Require(layout.Encode() == saved && layout.Scale(Right) == 1, "draft leaked");
        Near(layout.Fit(tablet).Position(Left, tablet, true), 400, 600, "relative position");
        Require(layout.Conflict(Right, phone, new Vector2(500, 450), 1, false) != null, "overlap accepted");
        Require(layout.Conflict(Right, phone, new Vector2(725, 450), 1.6f, false) != null, "oversize accepted");
        Require(layout.Conflict(Right, phone, new Vector2(725, 450), 0.6f, false) == null, "smaller key rejected");

        layout.Set(Items[0], phone, new Vector2(790, 460), 1.2f);
        Require(layout.Conflict(Reset, phone, new Vector2(790, 460), 1, false) != null, "hidden item slot");
        Require(layout.Conflict(Speed[0], phone, new Vector2(790, 460), 1, false) == null, "mutually exclusive slots");

        Require(layout.Conflict(Reset, tablet, new Vector2(1470, 1010), 1, false) != null, "map obstructed");
        var cross = new TouchLayout();
        cross.Set(Reset, phone, new Vector2(1300, 352.5f), 1);
        var adjusted = cross.Fit(tablet);
        var point = adjusted.Position(Reset, tablet, false);
        Require(adjusted.Conflict(Reset, tablet, point, 1, false) == null, "overlap after resize");
        Near(cross.Fit(phone).Position(Reset, phone, false), 1300, 352.5f, "resize changed saved layout");

        foreach (string bad in new[] { "", "null", "{", "[]", "{\"left\":null}", "{\"left\":[0,0]}",
            "{\"right\":[1,1,9]}", "{\"left\":[NaN,0,1]}", "{\"other\":[0.2,0.4,1]}" })
            Require(Parse(bad).Encode() == "{}", "invalid placement " + bad);
        Console.WriteLine($"Verified {ids.Count} touch controls, placement, scale, conflicts and saved data.");
    }
}
