package api

import (
	"context"
	"hash/crc32"
	"net/http"
	"sync"

	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/contract"
	"kartsim/internal/shared/ticket"
)

// The global lobby and login API run in the same process. Serialize a
// player's login, ticket issue and final seat change (including Redis)
// without holding the lobby lock across I/O. Stripes bound the lock count.
type lobbyLogins struct {
	locks   [256]sync.Mutex
	pending sync.Map // account ID -> lobbyPass, only the latest unused ticket
}

type lobbyPass struct {
	nonce, sessionHash string
	expiresAt          int64
}

func (l *lobbyLogins) lock(id string) func() {
	mu := &l.locks[crc32.ChecksumIEEE([]byte(id))%uint32(len(l.locks))]
	mu.Lock()
	return mu.Unlock
}

func (l *lobbyLogins) expire(now int64) {
	l.pending.Range(func(id, value any) bool {
		if value.(lobbyPass).expiresAt <= now {
			l.pending.CompareAndDelete(id, value)
		}
		return true
	})
}

// Keep the session digest server-side. A delayed ticket request from an
// ended login must not overwrite the current login's unused ticket.
func (h *lobbyHome) rememberPass(ctx context.Context, issued ticket.Claims, token string) error {
	unlock := h.logins.lock(issued.AccountID)
	defer unlock()
	pass := lobbyPass{nonce: issued.Nonce, sessionHash: digest(token), expiresAt: issued.ExpiresAt}
	if err := h.validatePass(ctx, pass, issued.AccountID, issued.Nickname); err != nil {
		return err
	}
	h.logins.pending.Store(issued.AccountID, pass)
	return nil
}

// Check the authoritative session at issuance and again at hello. A
// logout, password reset or ban can happen between those two requests.
func (h *lobbyHome) validatePass(ctx context.Context, pass lobbyPass, accountID, nickname string) error {
	now := h.a.nowMillis()
	if pass.expiresAt <= now {
		return apierr.New(http.StatusUnauthorized, "TICKET_EXPIRED")
	}
	account, _, valid, err := h.a.store.SessionAccount(ctx, pass.sessionHash, now)
	if err != nil {
		return err
	}
	if !valid {
		if err := h.a.store.CheckNotBanned(ctx, accountID, now); err != nil {
			return err
		}
		return errSessionReplaced
	}
	if account.ID != accountID || account.Nickname != nickname {
		return apierr.New(http.StatusUnauthorized, "TICKET_INVALID")
	}
	return nil
}

// claimAccount runs after ticket verification and equipment checks. Keep
// the account lock until the new connection is installed in the lobby so
// a concurrent login either rejects this hello or evicts the new seat.
func (h *lobbyHome) claimAccount(ctx context.Context, req contract.PresenceClaimRequest, nonce string) (func(), error) {
	unlock := h.logins.lock(req.AccountID)
	value, ok := h.logins.pending.Load(req.AccountID)
	if !ok || value.(lobbyPass).nonce != nonce {
		return unlock, errSessionReplaced
	}
	h.logins.pending.Delete(req.AccountID)
	if err := h.validatePass(ctx, value.(lobbyPass), req.AccountID, req.Name); err != nil {
		return unlock, err
	}
	if h.a.cluster == nil {
		return unlock, errServiceUnavailable
	}
	return unlock, h.a.claimPresence(ctx, req, true)
}
