package rewards

import (
	"encoding/json"
	"fmt"
	"reflect"
	"testing"
)

func TestPandaFinishRules(t *testing.T) {
	for _, tt := range []struct {
		id, n, rank        int
		team, won, perfect bool
		exp, lucci         int
	}{
		{502, 2, 2, false, false, false, 50, 100}, {502, 8, 4, false, false, false, 0, 0},
		{502, 4, 2, true, true, false, 0, 100}, {502, 4, 2, true, false, false, 0, 0},
		{503, 3, 1, false, false, false, 0, 0}, {503, 4, 1, false, false, false, 0, 300},
		{503, 4, 1, true, true, true, 0, 150}, {503, 4, 1, true, true, false, 0, 0},
		{504, 2, 2, false, false, false, 100, 0}, {504, 6, 1, true, true, true, 0, 0},
		{504, 8, 1, true, true, true, 200, 200}, {505, 2, 1, false, false, false, 200, 200},
		{505, 4, 1, true, true, false, 100, 0},
	} {
		rule := bonusTable.Character[tt.id]
		var e, l int
		if eligible(rule.Kind, tt.n, tt.rank, tt.n, tt.team, tt.won, tt.perfect) {
			if tt.team {
				e, l = rule.MulRpTeam, rule.MulLucciTeam
			} else {
				e, l = rule.MulRpIndi, rule.MulLucciIndi
			}
		}
		if e != tt.exp || l != tt.lucci {
			t.Errorf("%+v got %d %d", tt, e, l)
		}
	}
}

func TestRaceBonusesStableAndBounded(t *testing.T) {
	raw := json.RawMessage(`{"roster":[{"playerId":"x","equipment":{"itemIds":{"1":502,"21":202,"52":137}}},{"playerId":"y"}],"results":[{"playerId":"x","rank":2,"elapsedMs":45000},{"playerId":"y","rank":1,"elapsedMs":42000}]}`)
	valid := map[string]bool{"x": true, "y": true}
	for i := range 40 {
		race := fmt.Sprint(i)
		b := RaceBonuses(race, false, raw, valid)
		if !reflect.DeepEqual(b, RaceBonuses(race, false, raw, valid)) {
			t.Fatal("unstable bonus")
		}
		earned := b["x"].Apply(Reward{Exp: 100, Lucci: 100, Coupon: 1, Koin: 2})
		if earned.Exp < 160 || earned.Exp > 450 || earned.Lucci < 200 || earned.Lucci > 400 || earned.Coupon != 1 || earned.Koin != 2 || b["y"] != (EquipmentBonus{}) {
			t.Fatal(earned)
		}
	}
	valid["x"] = false
	if b := RaceBonuses("1", false, raw, valid); b["x"] != (EquipmentBonus{}) {
		t.Fatal(b)
	}
}
