// Package competition holds season rules shared by the lobby and account service.
package competition

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"slices"
	"strconv"
)

const (
	SpeedRP = "rpSpeed"
	ItemRP  = "rpItem"
	RPRules = "web-rp-v2"
)

type RPItem struct{ Category, Grade, ID, Weight int }
type RPSet struct {
	Level, Weight int
	Lucky         bool
	Slots         []RPItem
}
type RPPool struct {
	Channel     string
	GameType    int
	From, Until int64
	Pool        []RPItem
	Sets        []RPSet
	Tracks      []string
}
type RPRoll struct {
	KartID      int            `json:"kartId"`
	FlyingPetID int            `json:"flyingPetId"`
	Lucky       bool           `json:"lucky"`
	Level       int            `json:"level"`
	Items       map[string]int `json:"items"`
}
type RPDraws struct {
	Ruleset      string            `json:"ruleset"`
	PoolRevision string            `json:"poolRevision"`
	Draws        map[string]RPRoll `json:"draws"`
}

//go:embed rp.json
var rpConfig []byte
var rp struct {
	Version         string
	RPSpeed, RPItem RPPool
}

func init() {
	if err := json.Unmarshal(rpConfig, &rp); err != nil {
		panic(err)
	}
	for _, p := range []*RPPool{&rp.RPSpeed, &rp.RPItem} {
		if err := p.validate(); err != nil {
			panic(err)
		}
	}
}
func RP(gameplay string) *RPPool {
	switch gameplay {
	case SpeedRP:
		return &rp.RPSpeed
	case ItemRP:
		return &rp.RPItem
	}
	return nil
}
func (p *RPPool) Open(now int64) bool     { return p.From <= now && now < p.Until }
func (p *RPPool) HasTrack(id string) bool { return slices.Contains(p.Tracks, id) }
func (p *RPPool) validate() error {
	if p.Channel == "" || p.From >= p.Until || len(p.Tracks) == 0 || len(p.Sets) == 0 || len(rp.Version) != 64 {
		return fmt.Errorf("invalid RP pool %s", p.Channel)
	}
	for _, item := range p.Pool {
		if !slices.Contains([]int{3, 7, 8, 9, 11, 21, 52}, item.Category) || item.Grade < 1 || item.Grade > 2 || item.Weight <= 0 || item.ID <= 0 || item.ID > 65535 {
			return fmt.Errorf("invalid RP equipment %d", item.ID)
		}
	}
	for _, lucky := range []bool{true, false} {
		count := 0
		for _, set := range p.Sets {
			if set.Lucky != lucky {
				continue
			}
			count++
			seen := map[int]bool{}
			if set.Level <= 0 || set.Weight <= 0 {
				return fmt.Errorf("invalid RP level %d", set.Level)
			}
			for _, slot := range set.Slots {
				if seen[slot.Category] || !slices.ContainsFunc(p.Pool, func(i RPItem) bool { return i.Category == slot.Category && i.Grade == slot.Grade }) {
					return fmt.Errorf("invalid RP slot %+v", slot)
				}
				seen[slot.Category] = true
				if slot.Category == 3 && (slot.Grade == 1) != lucky {
					return fmt.Errorf("RP kart grade mismatch %d", set.Level)
				}
			}
			if !seen[3] {
				return fmt.Errorf("missing RP kart")
			}
		}
		if count == 0 {
			return fmt.Errorf("missing RP sets")
		}
	}
	return nil
}

func choose[T any](entries []T, weight func(T) int, roll func(int) int) T {
	total := 0
	for _, row := range entries {
		total += weight(row)
	}
	n := roll(total)
	for _, row := range entries {
		n -= weight(row)
		if n < 0 {
			return row
		}
	}
	panic("empty validated RP pool")
}

// The relative kart weights decide the grade. Draw the loadout from
// that grade's set table, then pick its other equipment independently.
func (p *RPPool) Draw(roll func(int) int) RPRoll {
	kart := choose(p.Pool, func(i RPItem) int {
		if i.Category == 3 {
			return i.Weight
		}
		return 0
	}, roll)
	lucky := kart.Grade == 1
	set := choose(p.Sets, func(s RPSet) int {
		if s.Lucky == lucky {
			return s.Weight
		}
		return 0
	}, roll)
	out := RPRoll{KartID: kart.ID, Lucky: lucky, Level: set.Level, Items: map[string]int{"3": kart.ID}}
	for _, slot := range set.Slots {
		if slot.Category == 3 {
			continue
		}
		item := choose(p.Pool, func(i RPItem) int {
			if i.Category == slot.Category && i.Grade == slot.Grade {
				return i.Weight
			}
			return 0
		}, roll)
		out.Items[strconv.Itoa(slot.Category)] = item.ID
	}
	out.FlyingPetID = out.Items["52"]
	return out
}
func (p *RPPool) Start(ids []string) *RPDraws {
	out := &RPDraws{Ruleset: RPRules, PoolRevision: rp.Version, Draws: make(map[string]RPRoll, len(ids))}
	for _, id := range ids {
		out.Draws[id] = p.Draw(rand.IntN)
	}
	return out
}

// Apply to the race copy only. 7 grants a temporary slot changer, not a
// garage slot. Strip owned tuning and every unrolled RP item.
func (d *RPDraws) Apply(player string, ids map[string]int) {
	if d == nil || d.Ruleset != RPRules || ids == nil {
		return
	}
	r, ok := d.Draws[player]
	if !ok {
		return
	}
	for _, slot := range []string{"3", "8", "9", "11", "21", "52"} {
		ids[slot] = r.Items[slot]
	}
	for _, slot := range []string{"10", "43", "44", "45", "46", "58", "59", "61", "68", "69", "71", "76", "77", "78"} {
		ids[slot] = 0
	}
}
