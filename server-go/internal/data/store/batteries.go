package store

import (
	"errors"
	"net/http"
	"sort"
	"strconv"

	"kartsim/internal/data/economy"
	"kartsim/internal/shared/apierr"
)

// Existing wallet totals and paid credits stay in wallets.coupon. The
// activity lots are a subset of that total, never an extra balance.
type BatterySummary struct {
	Paid      int64 `json:"paid"`
	Activity  int64 `json:"activity"`
	Expiring  int64 `json:"expiring"`
	ExpiresAt int64 `json:"expiresAt"`
}

type batteryLot struct{ until, amount int64 }

const reasonGift = "shopgift"

var (
	errPaidBattery      = apierr.New(http.StatusConflict, "PAID_BATTERY_REQUIRED")
	errInvalidActivity  = apierr.New(http.StatusBadRequest, "INVALID_GRANT")
	errBatteryInvariant = errors.New("inconsistent activity battery balance")
)

func ValidActivityGrant(currency string, amount int64, days int) bool {
	return days == 0 || currency == string(economy.Coupon) && amount > 0 && days > 0 && days <= 3650
}

func (l *ledger) batterySummary() BatterySummary {
	b := BatterySummary{Paid: l.wallet.Coupon}
	for _, r := range l.batteries {
		b.Paid -= r.amount
		b.Activity += r.amount
		if r.until > 0 && b.ExpiresAt == 0 {
			b.ExpiresAt = r.until
			b.Expiring = r.amount
		}
	}
	return b
}

// Every change to the lots takes the same wallet row lock as the ledger.
// Expiry is accounted for once, before accepting a debit or a new grant.
func (l *ledger) loadBatteries() error {
	rows, err := l.tx.QueryContext(l.ctx, `SELECT expires_at,remaining FROM activity_batteries WHERE account_id=? ORDER BY expires_at=0,expires_at FOR UPDATE`, l.accountID)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var b batteryLot
		if err := rows.Scan(&b.until, &b.amount); err != nil {
			return err
		}
		if b.amount <= 0 {
			return errBatteryInvariant
		}
		l.batteries = append(l.batteries, b)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if l.batterySummary().Paid < 0 {
		return errBatteryInvariant
	}
	for len(l.batteries) > 0 {
		b := l.batteries[0]
		if b.until == 0 || b.until > l.now {
			break
		}
		changed, err := l.add(economy.Coupon, -b.amount, "batteryexpire", strconv.FormatInt(b.until, 10), "")
		if err != nil {
			return err
		}
		if !changed {
			return errBatteryInvariant
		}
	}
	return nil
}

// Only called after the unique ledger insert succeeded. A duplicate request
// cannot use the activity balance a second time.
func (l *ledger) changeActivity(delta, until int64) error {
	if delta == 0 {
		return nil
	}
	if delta > 0 {
		_, err := l.tx.ExecContext(l.ctx, `INSERT INTO activity_batteries(account_id,expires_at,remaining) VALUES(?,?,?) AS v
   ON DUPLICATE KEY UPDATE remaining=activity_batteries.remaining+v.remaining`, l.accountID, until, delta)
		if err != nil {
			return err
		}
		for i, b := range l.batteries {
			if b.until == until {
				l.batteries[i].amount += delta
				return nil
			}
		}
		l.batteries = append(l.batteries, batteryLot{until, delta})
		sort.Slice(l.batteries, func(i, j int) bool {
			a, b := l.batteries[i].until, l.batteries[j].until
			return a != 0 && (b == 0 || a < b)
		})
		return nil
	}
	for delta < 0 {
		if len(l.batteries) == 0 {
			return errBatteryInvariant
		}
		b := &l.batteries[0]
		applied := min(b.amount, -delta)
		delta += applied
		b.amount -= applied
		if b.amount == 0 {
			if _, err := l.tx.ExecContext(l.ctx, "DELETE FROM activity_batteries WHERE account_id=? AND expires_at=?", l.accountID, b.until); err != nil {
				return err
			}
			l.batteries = l.batteries[1:]
		} else if _, err := l.tx.ExecContext(l.ctx, "UPDATE activity_batteries SET remaining=? WHERE account_id=? AND expires_at=?", b.amount, l.accountID, b.until); err != nil {
			return err
		}
	}
	return nil
}
