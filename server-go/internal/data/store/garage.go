package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"math/rand/v2"
	"slices"
	"strconv"

	"kartsim/internal/data/economy"
	"kartsim/internal/data/expedition"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

var errGarageChanged = apierr.New(409, "GARAGE_CHANGED")

type GarageChoice struct {
	Category int   `json:"category"`
	ItemID   int   `json:"itemId"`
	Updated  int64 `json:"updated"`
	Count    int   `json:"count"`
}
type GarageEntry struct {
	season.Component
	Updated int64 `json:"updated"`
	Alert   bool  `json:"alert,omitempty"`
}
type GarageState struct {
	Items  []GarageEntry  `json:"items"`
	Pieces map[int]int    `json:"pieces"`
	Costs  map[int][4]int `json:"costs"`
}

func garageProtected(ctx context.Context, tx *sql.Tx, account string, now int64) (map[int]bool, error) {
	p, err := garageRead(ctx, tx, account)
	if err != nil {
		return nil, err
	}
	deny := map[int]bool{0: true, p.Equipment.ItemIDs["3"]: true}
	for _, v := range p.LockedItems {
		if v.Category == 3 {
			deny[v.ItemID] = true
		}
	}
	for _, v := range p.MyRoom.DisplayKarts {
		if v.Kind == "kart" {
			deny[v.ItemID] = true
		}
	}
	for _, id := range season.Garage.Deny {
		deny[id] = true
	}
	var raw string
	err = tx.QueryRowContext(ctx, "SELECT state_json FROM account_expedition WHERE account_id=? FOR UPDATE", account).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return deny, nil
	}
	if err != nil {
		return nil, err
	}
	var trips expedition.State
	if err = json.Unmarshal([]byte(raw), &trips); err != nil {
		return nil, err
	}
	for _, slot := range trips.Slots {
		if slot.InProgress(now) {
			for _, pair := range slot.Crew {
				deny[pair.Kart] = true
			}
		}
	}
	return deny, nil
}

// A consumed row remains in the dictionary. Read current quantity, lock,
// rental status, active expedition, display and setup again before spending it.
func (s *Store) garageInventory(ctx context.Context, tx *sql.Tx, id string, now int64) (GarageState, error) {
	out := GarageState{Items: []GarageEntry{}, Pieces: map[int]int{}, Costs: season.Garage.Costs}
	deny, err := garageProtected(ctx, tx, id, now)
	if err != nil {
		return out, err
	}
	vehicles, err := economy.DefaultVehicleDetails()
	if err != nil {
		return out, err
	}
	rows, err := tx.QueryContext(ctx, `SELECT category,item_id,quantity,updated_at FROM inventory_items
 WHERE account_id=? AND (category=3 OR category BETWEEN 63 AND 69 OR category BETWEEN 72 AND 78)
 AND quantity>0 AND system_key='' AND expires_at IS NULL AND source<>'starter'
 ORDER BY category, item_id`, id)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	for rows.Next() {
		var cat, item, qty int
		var updated int64
		if err = rows.Scan(&cat, &item, &qty, &updated); err != nil {
			return out, err
		}
		if cat == 67 {
			out.Pieces[6+item] = qty
			continue
		}
		p, ok := season.Part(cat, item)
		if cat == 3 {
			if deny[item] {
				continue
			}
			k, found := s.rules.Data.Catalog.ItemByKey(3, item)
			detail, valid := vehicles.Find("catalog:3:" + strconv.Itoa(item))
			if !found || !valid || k.EngineGrade == nil || *k.EngineGrade < 6 || *k.EngineGrade > 9 {
				continue
			}
			rarity, _ := detail.Identity["uniqueLevel"].(float64)
			if rarity < 1 || rarity > 4 {
				continue
			}
			p = season.Component{Category: 3, ItemID: item, Name: k.Name, Quality: int(rarity), Engine: *k.EngineGrade}
		} else if !ok {
			continue
		}
		p.Count = qty
		alert := cat == 3 && (p.Engine >= 9 || p.Quality <= season.Garage.Alerts[p.Engine])
		out.Items = append(out.Items, GarageEntry{p, updated, alert})
	}
	return out, rows.Err()
}

func (s *Store) GarageInventory(ctx context.Context, id string, now int64) (GarageState, error) {
	var result GarageState
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
			return err
		}
		var err error
		result, err = s.garageInventory(ctx, tx, id, now)
		return err
	})
	return result, err
}

func (s *Store) garageAction(t *seasonTx, in SeasonAction, result *SeasonResult) error {
	ctx, tx, id, now := t.ctx, t.tx, t.id, t.now
	award := func(p season.Component) error {
		n, err := itemCount(ctx, tx, id, p.Category, p.ItemID, now)
		if err != nil {
			return err
		}
		if p.Count < 1 || n > MaxQuantity-p.Count {
			return errQuantityLimit
		}
		_, err = s.grantItem(ctx, tx, id, ItemGrant{Category: p.Category, ItemID: p.ItemID, Count: p.Count}, "garage", now)
		if err != nil {
			return err
		}
		result.Components = append(result.Components, p)
		return nil
	}
	if in.Action == "pieceExchange" {
		engine, grade := in.Index, in.Stock
		costs, ok := season.Garage.Costs[engine]
		if !ok || len(in.Scrap) != 0 || grade < 1 || grade > 4 || costs[grade-1] <= 0 || in.Price != costs[grade-1] {
			return errSeasonAction
		}
		if _, err := consumeItem(ctx, tx, id, 67, engine-6, in.Price, now); err != nil {
			return err
		}
		part, ok := season.SelectPart(engine, grade, rand.IntN)
		if !ok {
			return errSeasonAction
		}
		result.Message = "兑换部件碎片"
		return award(part)
	}
	if len(in.Scrap) == 0 || len(in.Scrap) > 16 {
		return errSeasonAction
	}
	state, err := s.garageInventory(ctx, tx, id, now)
	if err != nil {
		return err
	}
	seen := make(map[[2]int]bool)
	kart := in.Scrap[0].Category == 3
	result.Message = "分解结果"
	for _, x := range in.Scrap {
		k := [2]int{x.Category, x.ItemID}
		if x.Count < 1 || x.Count > MaxQuantity || kart != (x.Category == 3) || seen[k] {
			return errSeasonAction
		}
		seen[k] = true
		i := slices.IndexFunc(state.Items, func(p GarageEntry) bool { return p.Category == x.Category && p.ItemID == x.ItemID })
		if i < 0 || state.Items[i].Updated != x.Updated || x.Count > state.Items[i].Count {
			return errGarageChanged
		}
		p := state.Items[i]
		if _, err := consumeItem(ctx, tx, id, p.Category, p.ItemID, x.Count, now); err != nil {
			return err
		}
		signal := season.Signal{Kind: "scrapPart", Grade: p.Engine}
		part := season.Piece(p.Engine, p.Yield()*x.Count)
		if kart {
			if x.Count != 1 {
				return errSeasonAction
			}
			signal.Kind = "scrapKart"
			var ok bool
			part, ok = season.SelectPart(max(7, p.Engine), p.Quality, rand.IntN)
			if !ok {
				return errSeasonAction
			}
		}
		if err := award(part); err != nil {
			return err
		}
		for _, q := range season.Data.Tasks {
			if q.Group == "return" && q.Active(now) && q.Gain(signal) > 0 {
				if err := t.rollWishes(); err != nil {
					return err
				}
				if err := t.applyWish(q, signal); err != nil {
					return err
				}
			}
		}
	}
	return nil
}
