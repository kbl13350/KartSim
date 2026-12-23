package itemmode

import (
	_ "embed"
	"encoding/json"

	"kartsim/internal/shared/competition"
)

//go:embed rotation-tables.json
var rotationJSON []byte
var rotation struct{ Tables map[string]*Table }

func init() {
	if err := json.Unmarshal(rotationJSON, &rotation); err != nil {
		panic(err)
	}
	for _, key := range []string{"duo2", "duoChanger2", "flag"} {
		table := rotation.Tables[key]
		if table == nil || len(table.Entries) == 0 {
			panic("missing table " + key)
		}
		for _, item := range table.Entries {
			if _, ok := rules[item.Idx]; !ok && item.Top+item.High+item.Mid+item.Low > 0 {
				panic("unknown rotation item: " + item.Name)
			}
		}
	}
}

// The mini-mode tooltips specify allowed items but no weights. Draw
// uniformly before applying the same kart transformations as in item races.
func miniTable(ids ...int) *Table {
	t := &Table{}
	for _, id := range ids {
		t.Entries = append(t.Entries, Entry{Idx: id, Top: 1, High: 1, Mid: 1, Low: 1})
	}
	return t
}
func (r *Race) useRotation(gameplay string) {
	switch gameplay {
	case competition.DuoItem:
		r.table = rotation.Tables["duo2"]
		r.changer = rotation.Tables["duoChanger2"]
	case competition.FlagIndividual, competition.FlagTeam:
		r.table = rotation.Tables["flag"]
		r.changer = r.table
	case competition.MiniGround:
		r.table = miniTable(Banana, ForceZone, Barricade, SuperShield, Angel)
		r.changer = r.table
	case competition.MiniBoost:
		r.table = miniTable(Booster, TeamBoost, Magnet, Siren, SuperShield)
		r.changer = r.table
	}
}
