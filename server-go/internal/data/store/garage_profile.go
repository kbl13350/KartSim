package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"

	"kartsim/internal/data/economy"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

// The free garage writes the whole profile. Only a changed build for the
// equipped, owned kart can trigger a mission. Opening the garage, restoring
// defaults, saving preferences and replaying an old PUT grant no progress.
type garageFit struct {
	Family, Slot         string
	ItemID, Grade, Value int
	BuiltIn              bool
}
type garageTuning struct {
	Kind   string
	Level  int
	Skills []struct{ ID, Points int }
}
type garageBuild struct {
	Engine, Handle, Wheel, Booster garageFit
	Cosmetics                      struct {
		Family                           string
		Coating, TailLamp, BoosterEffect int
	}
	Progression garageTuning
}
type garageProfile struct {
	MyRoom struct {
		DisplayKarts []struct {
			Kind   string
			ItemID int
		}
	}
	Equipment struct {
		ItemIDs    map[string]int
		KartSerial int
	}
	LockedItems []struct{ Category, ItemID int }
	Garage      struct {
		Version int
		Builds  map[string]json.RawMessage
	}
}

func garageRead(ctx context.Context, tx *sql.Tx, id string) (garageProfile, error) {
	var profile garageProfile
	var raw string
	err := tx.QueryRowContext(ctx, "SELECT json FROM account_profiles WHERE account_id=? FOR UPDATE", id).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return profile, nil
	}
	if err != nil {
		return profile, err
	}
	err = json.Unmarshal([]byte(raw), &profile)
	return profile, err
}

func (p garageProfile) current(kart, serial int) garageBuild {
	var b garageBuild
	if p.Garage.Version == 1 {
		raw := p.Garage.Builds[fmt.Sprintf("%d:%d", kart, serial)]
		if err := json.Unmarshal(raw, &b); err != nil {
			return garageBuild{}
		}
	}
	return b
}

func (g garageTuning) upgrade(previous int) bool {
	if g.Kind != "xun" || g.Level <= previous || g.Level > 5 || len(g.Skills) != 3 {
		return false
	}
	used := map[int]bool{}
	left := g.Level * (g.Level + 1) / 2
	for _, s := range g.Skills {
		if s.ID < 1 || s.ID > 9 || used[s.ID] || s.Points < 0 || s.Points > 5 {
			return false
		}
		used[s.ID] = true
		left -= s.Points
	}
	return left >= 0
}

var slotLocks = [...]string{"partsEngineLock", "partsSteeringLock", "partsWheelLock", "partsBoosterLock", "partsCoatingLock", "partsTailLampLock", "partsBoosterEffectLock"}

func garageSignals(engine int, spec economy.VehicleDetailBase, old, b garageBuild) []season.Signal {
	var out []season.Signal
	if engine != 8 && engine != 9 {
		return nil
	}
	if engine == 9 && b.Progression.upgrade(old.Progression.Level) {
		out = append(out, season.Signal{Kind: "enhance", Grade: engine})
	}
	add := func(slot int) {
		if spec.Profiles["7"][slotLocks[slot]] == 0 {
			out = append(out, season.Signal{Kind: "equipPart", Grade: engine, Slot: slot + 1})
		}
	}
	prev := [...]garageFit{old.Engine, old.Handle, old.Wheel, old.Booster}
	for i, f := range []garageFit{b.Engine, b.Handle, b.Wheel, b.Booster} {
		if f == prev[i] || f.BuiltIn || f.Grade < 1 || f.Grade > 4 || f.Slot != [...]string{"engine", "handle", "wheel", "booster"}[i] {
			continue
		}
		if engine == 9 && f.Family == "xun" {
			if p, ok := season.Part(72+i, f.ItemID); ok && p.Quality == f.Grade && p.Value == f.Value {
				add(i)
			}
		}
		if engine == 8 && f.Family == "v1" && f.ItemID == 2 {
			r := season.Garage.Ranges["8:"+strconv.Itoa(63+i)][f.Grade-1]
			if r[2] > 0 && f.Value >= r[0] && f.Value <= r[1] && (f.Value-r[0])%r[2] == 0 {
				add(i)
			}
		}
	}
	c, d := b.Cosmetics, old.Cosmetics
	if engine == 8 && c.Family == "classic" || engine == 9 && c.Family == "xun" {
		for i, x := range []int{c.Coating, c.TailLamp, c.BoosterEffect} {
			if x <= 0 || x == [...]int{d.Coating, d.TailLamp, d.BoosterEffect}[i] || engine == 8 && i == 2 {
				continue
			}
			cat := 68 + i
			if engine == 9 {
				cat = 76 + i
			}
			if _, ok := season.Part(cat, x); ok {
				add(4 + i)
			}
		}
	}
	return out
}

var ErrGarageOwnership = apierr.New(409, "ITEM_NOT_OWNED")

// Serialize with disassembly and repeat the equipped-kart check under lock.
// The API also validates all other equipment and returns missing slot details.
func (s *Store) saveGarageProfile(ctx context.Context, id, raw string, now int64) error {
	// Profile PUT allows unrelated or older fields. Recheck the exact slot
	// accepted by the API even when another field cannot be decoded.
	var doc, gear map[string]json.RawMessage
	var slots map[string]int
	if json.Unmarshal([]byte(raw), &doc) != nil ||
		json.Unmarshal(doc["equipment"], &gear) != nil ||
		json.Unmarshal(gear["itemIds"], &slots) != nil || slots["3"] <= 0 {
		// An in-flight preferences write must not recreate a deleted profile.
		return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
			ok, err := exists(ctx, tx, "SELECT 1 FROM accounts WHERE id=? AND password_hash<>? FOR SHARE", id, deletedPassword)
			if err != nil {
				return err
			}
			if !ok {
				return errAccountNotFound
			}
			return saveProfile(ctx, tx, id, raw, now)
		})
	}
	kart := slots["3"]
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
			return err
		}
		owned, err := itemCount(ctx, tx, id, 3, kart, now)
		if err != nil {
			return err
		}
		if owned <= 0 {
			return ErrGarageOwnership
		}
		var p garageProfile
		if season.Data.Back.Active(now) && json.Unmarshal([]byte(raw), &p) == nil &&
			p.Garage.Version == 1 && p.Equipment.KartSerial >= 0 && p.Equipment.KartSerial <= 65535 {
			serial := p.Equipment.KartSerial
			prior, err := garageRead(ctx, tx, id)
			if err == nil {
				before, after := prior.current(kart, serial), p.current(kart, serial)
				item, ok := s.rules.Data.Catalog.ItemByKey(3, kart)
				if ok && item.EngineGrade != nil && *item.EngineGrade >= 8 {
					detail, err := economy.DefaultVehicleDetails()
					if err != nil {
						return err
					}
					if spec, found := detail.Find("catalog:3:" + strconv.Itoa(kart)); found {
						for _, e := range garageSignals(*item.EngineGrade, spec, before, after) {
							if err := seasonProgress(ctx, tx, id, now, e); err != nil {
								return err
							}
						}
					}
				}
			} else {
				var invalid *json.UnmarshalTypeError
				if !errors.As(err, &invalid) {
					return err
				}
			}
		}
		return saveProfile(ctx, tx, id, raw, now)
	})
}
