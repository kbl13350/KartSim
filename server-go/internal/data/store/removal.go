package store

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"

	"kartsim/internal/data/economy"
	"kartsim/internal/shared/apierr"
)

var (
	ErrAccountProtected = apierr.New(http.StatusForbidden, "ACCOUNT_PROTECTED")
	errAccountLinked    = apierr.New(http.StatusConflict, "ACCOUNT_LINKED")
	errKartProtected    = apierr.New(http.StatusConflict, "KART_PROTECTED")
	errLoginRequired    = apierr.New(http.StatusUnauthorized, "LOGIN_REQUIRED")
)

// A deleted rider's anonymous key still owns the used invite and shared
// history. Deleting the accounts row would cascade into both parties'
// private messages and published maps. This marker cannot verify as a
// password and is excluded from sign-in, session and admin-edit lookups.
const deletedPassword = "!deleted"

// Recheck the authoritative session under the same account lock as logins,
// password changes, bans and role changes. A cached bearer alone isn't enough.
func lockActiveSession(ctx context.Context, tx *sql.Tx, id, token string, now int64) (Account, string, error) {
	var a Account
	var hash string
	err := tx.QueryRowContext(ctx, `SELECT id,username,nickname,admin,gm,password_hash FROM accounts
 WHERE id=? AND password_hash<>? AND banned_until<=? FOR UPDATE`, id, deletedPassword, now).Scan(&a.ID, &a.Username, &a.Nickname, &a.Admin, &a.GM, &hash)
	if errors.Is(err, sql.ErrNoRows) {
		return a, "", errLoginRequired
	}
	if err != nil {
		return a, "", err
	}
	active, err := exists(ctx, tx, "SELECT 1 FROM sessions WHERE account_id=? AND token_hash=? AND expires_at>? FOR UPDATE", id, token, now)
	if err != nil {
		return a, "", err
	}
	if !active {
		return a, "", errLoginRequired
	}
	return a, hash, nil
}

// DeleteAccount permanently removes the login and private game state.
// Shared results, peer-side conversations, issued gifts and audit records
// must keep their original foreign keys. Neither a new owner of the released
// username nor a bearer from a concurrent login can inherit this identity.
func (s *Store) DeleteAccount(ctx context.Context, id, token, verifiedHash string, now int64) ([]string, error) {
	var ended []string
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		a, hash, err := lockActiveSession(ctx, tx, id, token, now)
		if err != nil {
			return err
		}
		if a.Admin || a.GM {
			return ErrAccountProtected
		}
		if hash != verifiedHash {
			return errLoginRequired
		}
		if err := lockMessengers(ctx, tx, now, id); err != nil {
			return err
		}
		for _, q := range []string{
			"SELECT 1 FROM clubs WHERE master_id=? LIMIT 1 FOR UPDATE",
			"SELECT 1 FROM club_members WHERE account_id=? FOR UPDATE",
			"SELECT 1 FROM rider_couples WHERE account_id=? FOR UPDATE",
			"SELECT 1 FROM rider_couples WHERE partner_id=? FOR UPDATE",
			"SELECT 1 FROM shop_gifts WHERE recipient_id=? AND state='pending' LIMIT 1 FOR UPDATE",
		} {
			linked, err := exists(ctx, tx, q, id)
			if err != nil {
				return err
			}
			if linked {
				return errAccountLinked
			}
		}
		ended, err = endSessions(ctx, tx, id)
		if err != nil {
			return err
		}
		if _, err = tx.ExecContext(ctx, "DELETE FROM friendships WHERE account_id=? OR friend_id=?", id, id); err != nil {
			return err
		}
		if _, err = tx.ExecContext(ctx, "DELETE FROM friend_requests WHERE from_id=? OR to_id=?", id, id); err != nil {
			return err
		}
		// Explicit allowlist: never delete a table merely because it references
		// this account. For example, private_messages belongs to both parties.
		for _, table := range []string{
			"account_blocks", "account_careers", "account_counters", "account_dictionary", "account_emblems",
			"account_expedition", "account_login_days", "account_onboarding", "account_profiles", "account_progress",
			"activity_batteries", "ai_runs", "bingo_boards", "club_applications", "club_leaves", "club_welfare",
			"contest_best", "contest_entries", "contest_standings", "daily_rewards", "inventory_items", "kart_fuel", "license_clears", "license_records",
			"license_runs", "license_state", "login_records", "lottery_counters", "lottery_daily", "messenger_settings",
			"pass_points", "player_stats", "private_conversations", "quest_progress", "reward_box", "season_accounts",
			"story_progress", "tier_scores", "timeattack_bests", "timeattack_entries", "timeattack_missions", "timeattack_records",
			"timeattack_replays", "timeattack_runs", "timeattack_state", "wallets",
		} {
			if _, err := tx.ExecContext(ctx, "DELETE FROM "+table+" WHERE account_id=?", id); err != nil {
				return err
			}
		}
		// Pending draws must not award new items after the removal.
		if _, err := tx.ExecContext(ctx, "DELETE FROM season_jackpot WHERE account_id=? AND place=0", id); err != nil {
			return err
		}
		// Both aliases lie outside the names accepted at registration. The
		// permanent ban also rejects outstanding game tickets at presence claim.
		tag := rand.Text()[:16]
		_, err = tx.ExecContext(ctx, `UPDATE accounts SET username=?,nickname=?,password_hash=?,
   register_ip='',last_login_at=0,last_login_ip='',last_seen_at=0,last_seen_ip='',
   banned_until=253402300799999,ban_reason='' WHERE id=?`, "!closed_"+tag, "已注销车手·"+tag, deletedPassword, id)
		return err
	})
	return ended, err
}

// DeleteKart spends exactly one owned kart. expected is the quantity shown
// at confirmation, not a user-supplied number to remove. Retain the exhausted
// row for the dictionary, just as disassembly does.
func (s *Store) DeleteKart(ctx context.Context, id, token string, item, expected int, now int64) error {
	if item <= 0 {
		return errKartProtected
	}
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		if _, _, err := lockActiveSession(ctx, tx, id, token, now); err != nil {
			return err
		}
		if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
			return err
		}
		protected, err := garageProtected(ctx, tx, id, now)
		if err != nil {
			return err
		}
		if protected[item] {
			return errKartProtected
		}
		held, err := itemCount(ctx, tx, id, economy.CategoryKart, item, now)
		if err != nil {
			return err
		}
		if held < 1 || held != expected {
			return errGarageChanged
		}
		row, err := inventoryRow(ctx, tx, id, economy.CategoryKart, item)
		if err != nil {
			return err
		}
		if row.Source == "starter" {
			return errKartProtected
		}
		left, err := consumeItem(ctx, tx, id, economy.CategoryKart, item, 1, now)
		if err != nil || left != 0 {
			return err
		}
		return clearKartProfile(ctx, tx, id, item, now)
	})
}

// Work on the original JSON so a delete never strips another client's
// settings or rounds large integer fields.
func clearKartProfile(ctx context.Context, tx *sql.Tx, id string, item int, now int64) error {
	var raw string
	err := tx.QueryRowContext(ctx, "SELECT json FROM account_profiles WHERE account_id=? FOR UPDATE", id).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	var doc map[string]json.RawMessage
	if err := json.Unmarshal([]byte(raw), &doc); err != nil {
		return err
	}
	changed := false
	if v, ok := doc["favoriteItems"]; ok {
		var entries []json.RawMessage
		if err := json.Unmarshal(v, &entries); err != nil {
			return err
		}
		keep := entries[:0]
		for _, e := range entries {
			var ref struct{ Category, ItemID int }
			if json.Unmarshal(e, &ref) == nil && ref.Category == economy.CategoryKart && ref.ItemID == item {
				continue
			}
			keep = append(keep, e)
		}
		if len(keep) != len(entries) {
			changed = true
			doc["favoriteItems"], err = json.Marshal(keep)
			if err != nil {
				return err
			}
		}
	}
	if v, ok := doc["garage"]; ok {
		var garage, builds map[string]json.RawMessage
		if err := json.Unmarshal(v, &garage); err != nil {
			return err
		}
		if b, ok := garage["builds"]; ok {
			if err := json.Unmarshal(b, &builds); err != nil {
				return err
			}
			before := len(builds)
			for key := range builds {
				if strings.HasPrefix(key, strconv.Itoa(item)+":") {
					delete(builds, key)
				}
			}
			if len(builds) != before {
				changed = true
				garage["builds"], err = json.Marshal(builds)
				if err != nil {
					return err
				}
				doc["garage"], err = json.Marshal(garage)
				if err != nil {
					return err
				}
			}
		}
	}
	if !changed {
		return nil
	}
	next, err := json.Marshal(doc)
	if err != nil {
		return err
	}
	return saveProfile(ctx, tx, id, string(next), now)
}
