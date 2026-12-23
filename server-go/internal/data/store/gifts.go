package store

import (
	"context"
	"database/sql"
	"errors"
	"net/http"
	"slices"

	"kartsim/internal/data/economy"
	"kartsim/internal/shared/apierr"
)

var (
	errGiftSelf    = apierr.New(http.StatusConflict, "SELF_GIFT")
	errGiftOwned   = apierr.New(http.StatusConflict, "DUPLICATE_GIFT")
	errGiftMissing = apierr.New(http.StatusNotFound, "GIFT_NOT_FOUND")
	errGiftClosed  = apierr.New(http.StatusConflict, "GIFT_RESOLVED")
)

type SendGift struct {
	Sender                        Account
	RequestID, Recipient, Message string
	Offer                         economy.Offer
	Item                          *economy.Item
	ExpectedPrice                 int64
	Now                           int64
}

type Gift struct {
	ID        int64  `json:"id"`
	Sender    string `json:"sender"`
	Recipient string `json:"recipient"`
	Message   string `json:"message"`
	Name      string `json:"name"`
	OfferID   string `json:"offerId"`
	Price     int64  `json:"price"`
	ItemGrant
	CreatedAt  int64  `json:"createdAt"`
	State      string `json:"state"`
	ResolvedAt int64  `json:"resolvedAt,omitempty"`
}

const giftColumns = `id,sender_name,recipient_name,message,item_name,offer_id,price,category,item_id,count,days,created_at,state,COALESCE(resolved_at,0)`

func scanGift(row interface{ Scan(...any) error }) (g Gift, err error) {
	err = row.Scan(&g.ID, &g.Sender, &g.Recipient, &g.Message, &g.Name, &g.OfferID, &g.Price, &g.Category, &g.ItemID, &g.Count, &g.Days, &g.CreatedAt, &g.State, &g.ResolvedAt)
	return
}

func (s *Store) giftInventory(ctx context.Context, tx *sql.Tx, id string, g ItemGrant, now int64) error {
	var count int
	var until sql.NullInt64
	err := tx.QueryRowContext(ctx, `SELECT quantity,expires_at FROM inventory_items
    WHERE account_id=? AND category=? AND item_id=? AND system_key='' FOR UPDATE`, id, g.Category, g.ItemID).Scan(&count, &until)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if until.Valid && until.Int64 <= now || count <= 0 {
		return nil
	}
	if s.Counted(g.Category, g.ItemID) {
		if count > MaxQuantity-g.Count {
			return errQuantityLimit
		}
	} else if !until.Valid {
		return errGiftOwned
	}
	return nil
}

// The server snapshots the item and price. A removed offer cannot change
// a paid gift. Rentals begin only when the recipient accepts the gift.
func (s *Store) SendShopGift(ctx context.Context, in SendGift) (out Gift, err error) {
	err = inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		out = Gift{}
		sender := in.Sender.ID
		target, found, err := contactWhere(ctx, tx, "a.nickname = ?", in.Recipient)
		if err != nil {
			return err
		}
		recipient := target.AccountID
		if !found {
			return errPlayerNotFound
		}
		if recipient == sender {
			return errGiftSelf
		}
		order := []string{sender, recipient}
		slices.Sort(order)
		var payer *ledger
		for _, id := range order {
			l, err := s.lockLedger(ctx, tx, id, in.Now)
			if err != nil {
				return err
			}
			if id == sender {
				payer = l
			}
		}
		old, err := scanGift(tx.QueryRowContext(ctx, "SELECT "+giftColumns+" FROM shop_gifts WHERE sender_id=? AND request_id=?", sender, in.RequestID))
		if err == nil {
			if old.Recipient != target.Nickname || old.Message != in.Message || old.OfferID != in.Offer.OfferID || old.Price != in.ExpectedPrice {
				return errRequestIDReuse
			}
			out = old
			return nil
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if in.Offer.Currency != economy.Coupon || in.Offer.Price <= 0 {
			return errPaidBattery
		}
		if in.Offer.Price != in.ExpectedPrice {
			return errPriceChanged
		}
		if payer.exp < in.Offer.MinExp {
			return errExpRequired
		}
		if payer.batterySummary().Paid < in.Offer.Price {
			return errPaidBattery
		}
		if err := checkVehiclePurchase(ctx, tx, in.Item); err != nil {
			return err
		}
		if err := lockMessengers(ctx, tx, in.Now, sender, recipient); err != nil {
			return err
		}
		blocked, err := exists(ctx, tx, `SELECT 1 FROM account_blocks WHERE
       (account_id=? AND blocked_id=?) OR (account_id=? AND blocked_id=?) LIMIT 1`, sender, recipient, recipient, sender)
		if err != nil {
			return err
		}
		if blocked {
			return errBlockedTarget
		}
		// Serialise with rider name changes before charging.
		var current string
		if err = tx.QueryRowContext(ctx, "SELECT nickname FROM accounts WHERE id=? FOR SHARE", recipient).Scan(&current); err != nil {
			return err
		}
		if current != target.Nickname {
			return errPlayerNotFound
		}
		g := ItemGrant{Category: in.Item.Category, ItemID: in.Item.ItemID, Count: in.Offer.Count, Days: in.Offer.Days}
		if err := s.giftInventory(ctx, tx, recipient, g, in.Now); err != nil {
			return err
		}
		if !s.Counted(g.Category, g.ItemID) {
			pending, err := exists(ctx, tx, `SELECT 1 FROM shop_gifts WHERE recipient_id=? AND state='pending'
        AND category=? AND item_id=? LIMIT 1`, recipient, g.Category, g.ItemID)
			if err != nil {
				return err
			}
			if pending {
				return errGiftOwned
			}
		}
		if paid, err := payer.add(economy.Coupon, -in.Offer.Price, reasonGift, in.RequestID, in.Offer.OfferID); err != nil {
			return err
		} else if !paid {
			return errRequestIDReuse
		}
		result, err := tx.ExecContext(ctx, `INSERT INTO shop_gifts
   (request_id,sender_id,sender_name,recipient_id,recipient_name,message,offer_id,price,category,item_id,item_name,count,days,created_at,state)
   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')`,
			in.RequestID, sender, in.Sender.Nickname, recipient, current, in.Message, in.Offer.OfferID, in.Offer.Price, g.Category, g.ItemID, in.Item.Name, g.Count, g.Days, in.Now)
		if err != nil {
			return err
		}
		id, err := result.LastInsertId()
		if err != nil {
			return err
		}
		out = Gift{ID: id, Sender: in.Sender.Nickname, Recipient: current, Message: in.Message, OfferID: in.Offer.OfferID, Price: in.Offer.Price, Name: in.Item.Name, ItemGrant: g, CreatedAt: in.Now, State: "pending"}
		return nil
	})
	return
}

type GiftBox struct {
	Incoming []Gift `json:"incoming"`
	History  []Gift `json:"history"`
	Total    int    `json:"total"`
	Page     int    `json:"page"`
}

func (s *Store) IncomingGiftCount(ctx context.Context, id string) (int, error) {
	var count int
	err := s.db.QueryRowContext(ctx, "SELECT COUNT(*) FROM shop_gifts WHERE recipient_id=? AND state='pending'", id).Scan(&count)
	return count, err
}
func (s *Store) ShopGifts(ctx context.Context, id string, page int) (box GiftBox, err error) {
	tx, err := s.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelRepeatableRead, ReadOnly: true})
	if err != nil {
		return box, err
	}
	defer tx.Rollback()
	err = tx.QueryRowContext(ctx, "SELECT COUNT(*) FROM shop_gifts WHERE recipient_id=? AND state='pending'", id).Scan(&box.Total)
	if err != nil {
		return box, err
	}
	box.Page = max(0, min(page, (box.Total-1)/8))
	box.Incoming = []Gift{}
	box.History = []Gift{}
	read := func(to *[]Gift, suffix string, args ...any) error {
		rows, err := tx.QueryContext(ctx, "SELECT "+giftColumns+" FROM shop_gifts WHERE recipient_id=? AND "+suffix, append([]any{id}, args...)...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			g, err := scanGift(rows)
			if err != nil {
				return err
			}
			*to = append(*to, g)
		}
		return rows.Err()
	}
	if err = read(&box.Incoming, "state='pending' ORDER BY id DESC LIMIT 8 OFFSET ?", box.Page*8); err != nil {
		return box, err
	}
	if err = read(&box.History, "state='received' AND hidden=FALSE ORDER BY resolved_at DESC,id DESC LIMIT 10"); err != nil {
		return box, err
	}
	return box, tx.Commit()
}

// Receiving, discarding and hiding a log row are separately idempotent.
// Never delete a receipt or make it claimable again.
func (s *Store) ResolveShopGift(ctx context.Context, accountID string, id int64, action string, now int64) error {
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		if _, err := s.lockLedger(ctx, tx, accountID, now); err != nil {
			return err
		}
		g, err := scanGift(tx.QueryRowContext(ctx, "SELECT "+giftColumns+" FROM shop_gifts WHERE recipient_id=? AND id=? FOR UPDATE", accountID, id))
		if errors.Is(err, sql.ErrNoRows) {
			return errGiftMissing
		}
		if err != nil {
			return err
		}
		if action == "hide" && g.State == "received" {
			_, err = tx.ExecContext(ctx, "UPDATE shop_gifts SET hidden=TRUE WHERE id=?", id)
			return err
		}
		state := "received"
		if action == "drop" {
			state = "dropped"
		} else if action != "receive" {
			return errGiftClosed
		}
		if g.State == state {
			return nil
		}
		if g.State != "pending" {
			return errGiftClosed
		}
		if action == "receive" {
			if err := s.giftInventory(ctx, tx, accountID, g.ItemGrant, now); err != nil {
				return err
			}
			if _, err := s.grantItem(ctx, tx, accountID, g.ItemGrant, "gift", now); err != nil {
				return err
			}
		}
		_, err = tx.ExecContext(ctx, "UPDATE shop_gifts SET state=?,resolved_at=? WHERE id=?", state, now, id)
		return err
	})
}
