package store

import (
	"context"
	"database/sql"
	"errors"
	"net/http"
	"slices"

	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

var (
	errAlreadyPaired  = apierr.New(http.StatusConflict, "ALREADY_PAIRED")
	errPartnerChanged = apierr.New(http.StatusConflict, "PARTNER_CHANGED")
)

type Partner struct {
	ID       string `json:"accountId"`
	Nickname string `json:"nickname"`
	Since    int64  `json:"since"`
}

func (s *Store) Partner(ctx context.Context, id string) (*Partner, error) {
	var p Partner
	err := s.db.QueryRowContext(ctx, `SELECT partner_id,a.nickname,since_at FROM rider_couples c
 JOIN accounts a ON a.id=c.partner_id WHERE c.account_id=?`, id).Scan(&p.ID, &p.Nickname, &p.Since)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	return &p, err
}

// Both checks run under the same locks at send and at acceptance. A proposal
// itself never consumes an item, even on timeout or disconnect.
func (s *Store) CoupleLetter(ctx context.Context, from, to string, accept bool, now int64) error {
	if from == to || from == "" || to == "" {
		return errPlayerNotFound
	}
	ids := []string{from, to}
	slices.Sort(ids)
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		for _, id := range ids {
			if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
				return err
			}
		}
		if err := lockMessengers(ctx, tx, now, ids...); err != nil {
			return err
		}
		if blocked, err := exists(ctx, tx, `SELECT 1 FROM account_blocks WHERE (account_id=? AND blocked_id=?) OR
    (account_id=? AND blocked_id=?) LIMIT 1`, from, to, to, from); err != nil {
			return err
		} else if blocked {
			return errBlockedTarget
		}
		if paired, err := exists(ctx, tx, "SELECT 1 FROM rider_couples WHERE account_id IN (?,?) LIMIT 1", from, to); err != nil {
			return err
		} else if paired {
			return errAlreadyPaired
		}
		if !accept {
			n, err := itemCount(ctx, tx, from, 23, 4, now)
			if err != nil {
				return err
			}
			if n < 1 {
				return errNotEnoughItems
			}
			return nil
		}
		if _, err := consumeItem(ctx, tx, from, 23, 4, 1, now); err != nil {
			return err
		}
		if _, err := tx.ExecContext(ctx, `INSERT INTO rider_couples(account_id,partner_id,since_at)
     VALUES(?,?,?),(?,?,?)`, from, to, now, to, from, now); err != nil {
			return err
		}
		for _, id := range ids {
			if _, err := s.grantItem(ctx, tx, id, ItemGrant{Category: 23, ItemID: 5, Count: 1}, "couple", now); err != nil {
				return err
			}
			if err := seasonProgress(ctx, tx, id, now, season.Signal{Kind: "couple"}); err != nil {
				return err
			}
		}
		return nil
	})
}

// Check the specific relationship shown by the discard-ring confirmation.
func (s *Store) BreakCouple(ctx context.Context, me, partner string, since, now int64) error {
	ids := []string{me, partner}
	slices.Sort(ids)
	if partner == me || since <= 0 {
		return errPartnerChanged
	}
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		for _, id := range ids {
			if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
				return err
			}
		}
		res, err := tx.ExecContext(ctx, `DELETE FROM rider_couples WHERE since_at=? AND
   ((account_id=? AND partner_id=?) OR (account_id=? AND partner_id=?))`, since, me, partner, partner, me)
		if err != nil {
			return err
		}
		if n, err := res.RowsAffected(); err != nil {
			return err
		} else if n != 2 {
			return errPartnerChanged
		}
		_, err = tx.ExecContext(ctx, `UPDATE inventory_items SET quantity=0,updated_at=? WHERE account_id IN (?,?)
   AND category=23 AND item_id=5 AND system_key=''`, now, me, partner)
		return err
	})
}

// Both partners must appear in this race's actual results. Only relationships
// already established when the race ended can qualify a delayed settlement.
func raceCouples(ctx context.Context, tx *sql.Tx, in Settlement) (map[string]bool, error) {
	entrants := map[string]bool{}
	args := []any{in.CreatedAt}
	for _, r := range in.Results {
		if r.AccountID != "" && !entrants[r.AccountID] {
			entrants[r.AccountID] = true
			args = append(args, r.AccountID)
		}
	}
	if len(entrants) < 2 {
		return nil, nil
	}
	rows, err := tx.QueryContext(ctx, "SELECT account_id,partner_id FROM rider_couples WHERE since_at<=? AND account_id IN ("+placeholders(len(entrants))+")", args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	paired := map[string]bool{}
	for rows.Next() {
		var id, other string
		if err := rows.Scan(&id, &other); err != nil {
			return nil, err
		}
		paired[id] = entrants[other]
	}
	return paired, rows.Err()
}
