package season

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

//go:embed garage.json
var garageJSON []byte
var Garage struct {
	Deny    []int
	Alerts  map[int]int
	Yields  map[string][4]int
	Costs   map[int][4]int
	Ranges  map[string][4][3]int
	Parts   map[string]string
	Quality map[string]int
}

func init() {
	if err := json.Unmarshal(garageJSON, &Garage); err != nil {
		panic(err)
	}
}

func partKey(category, item int) string { return strconv.Itoa(category) + ":" + strconv.Itoa(item) }

type Component struct {
	Category int    `json:"category"`
	ItemID   int    `json:"itemId"`
	Engine   int    `json:"engine"`
	Quality  int    `json:"quality"`
	Name     string `json:"name"`
	Count    int    `json:"count"`
	Value    int    `json:"value,omitempty"`
}

func (p Component) Yield() int {
	if p.Quality < 1 || p.Quality > 4 {
		return 0
	}
	return Garage.Yields[partKey(p.Engine, p.Category)][p.Quality-1]
}
func Piece(engine, qty int) Component {
	return Component{Category: 67, ItemID: engine - 6, Engine: engine, Name: Garage.Parts[partKey(67, engine-6)], Count: qty, Quality: 4}
}

// Stock ids encode the generation, quality and level for X and V1.
// XUN stocks carry the itemTable id and take quality from the item row.
func Part(cat, id int) (Component, bool) {
	p := Component{Category: cat, ItemID: id, Count: 1, Quality: 4}
	key := partKey(cat, id)
	p.Name = Garage.Parts[key]
	switch {
	case cat >= 63 && cat <= 66:
		p.Engine = 6 + id/10000
		p.Quality = id / 1000 % 10
		level := id % 1000
		if p.Engine < 7 || p.Engine > 8 || p.Quality < 1 || p.Quality > 4 || level < 1 {
			return Component{}, false
		}
		r := Garage.Ranges[partKey(p.Engine, cat)][p.Quality-1]
		p.Value = r[0] + (level-1)*r[2]
		if r[2] <= 0 || p.Value > r[1] {
			return Component{}, false
		}
		template := Garage.Parts[partKey(cat, p.Engine-6)]
		if strings.Contains(template, "%s") {
			p.Name = fmt.Sprintf(template, []string{"", "终极", "稀有", "高级", "普通"}[p.Quality], level)
		}
	case cat == 68 || cat == 69:
		p.Engine = 8
	case cat >= 72 && cat <= 75:
		p.Engine = 9
		p.Quality = Garage.Quality[key]
		if id < 1 || id > 30 {
			return Component{}, false
		}
		p.Value = 201 + ((id-1)/10)*23 + [10]int{0, 2, 4, 7, 10, 13, 17, 21, 25, 30}[(id-1)%10]
	case cat >= 76 && cat <= 78:
		p.Engine = 9
	default:
		return Component{}, false
	}
	return p, p.Name != "" && p.Yield() > 0
}

func SelectPart(engine, quality int, roll func(int) int) (Component, bool) {
	if engine < 7 || engine > 9 || quality < 1 || quality > 4 {
		return Component{}, false
	}
	// The client supplies the four slot ranges and quality bands but no
	// server drop weights. Each performance slot and each level is equiprobable.
	slot := roll(4)
	if engine == 9 {
		id := (4-max(2, quality))*10 + roll(10) + 1
		return Part(72+slot, id)
	}
	cat := 63 + slot
	r := Garage.Ranges[partKey(engine, cat)][quality-1]
	if r[2] <= 0 {
		return Component{}, false
	}
	level := 1 + roll(1+(r[1]-r[0])/r[2])
	return Part(cat, (engine-6)*10000+quality*1000+level)
}
