package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"

	"kartsim/internal/data/store"
	"kartsim/internal/shared/apierr"
)

var (
	errInvalidConfirmation = apierr.New(http.StatusBadRequest, "INVALID_CONFIRMATION")
	errAccountInUse        = apierr.New(http.StatusConflict, "ACCOUNT_IN_USE")
)

// A destructive request must never silently accept a target account,
// category, quantity override or another action's confirmation fields.
func removalBody(w http.ResponseWriter, r *http.Request, target any) error {
	body, err := readBody(w, r)
	if err != nil {
		return err
	}
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.DisallowUnknownFields()
	if !json.Valid(body) || decoder.Decode(target) != nil {
		return errInvalidRequest
	}
	return nil
}

func (a *API) idleAccount(ctx context.Context, id string) (func(), error) {
	if a.cluster == nil {
		return nil, errServiceUnavailable
	}
	release, err := a.cluster.BeginAccountChange(ctx, id)
	if err != nil {
		return nil, errServiceUnavailable
	}
	if release == nil {
		return nil, errAccountInUse
	}
	releaseRoom := a.rooms.ReserveIdleAccount(id)
	if releaseRoom == nil {
		release()
		return nil, errAccountInUse
	}
	return func() { releaseRoom(); release() }, nil
}

func (a *API) deleteAccount(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	token := bearer(r)
	actor, err := a.requireAccount(ctx, token)
	if err != nil {
		return err
	}
	var request struct {
		Username string `json:"username"`
		Password string `json:"password"`
		Confirm  string `json:"confirm"`
	}
	if err := removalBody(w, r, &request); err != nil {
		return err
	}
	if request.Confirm != "DELETE" || request.Username != actor.Username {
		return errInvalidConfirmation
	}
	if actor.Admin || actor.GM {
		return store.ErrAccountProtected
	}
	if request.Password == "" || utf16Len(request.Password) > maxPasswordLength {
		return errInvalidCredentials
	}
	if err := a.hit(ctx, "account-delete:"+actor.ID, a.limits.LoginFailures, a.limits.LoginFailuresWindow, true); err != nil {
		return err
	}
	current, hash, found, err := a.store.LoginAccount(ctx, actor.Username)
	if err != nil {
		return err
	}
	if !found || current.ID != actor.ID {
		return errLoginRequired
	}
	var verified bool
	if err := withPasswordSlot(ctx, func() { verified = verifyPassword(request.Password, hash) }); err != nil {
		return err
	}
	if !verified {
		return errInvalidCredentials
	}
	release, err := a.idleAccount(ctx, actor.ID)
	if err != nil {
		return err
	}
	defer release()
	audience, err := a.store.MessengerAudience(ctx, actor.ID)
	if err != nil {
		return err
	}
	ended, err := a.store.DeleteAccount(ctx, actor.ID, digest(*token), hash, a.nowMillis())
	if err != nil {
		return err
	}
	// Finish the revocation even when the caller closed the page.
	done, cancel := context.WithTimeout(context.WithoutCancel(ctx), lateReleaseTimeout)
	defer cancel()
	sawAccount(ctx, "")
	a.closeSessions(done, ended)
	a.cache.Invalidate(done, "account:"+actor.ID)
	a.hub.Sync(audience...)
	a.aiBoards.reset()
	return ok(w)
}

func (a *API) deleteKart(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	token := bearer(r)
	actor, err := a.requireAccount(ctx, token)
	if err != nil {
		return err
	}
	var request struct {
		ItemID   int    `json:"itemId"`
		Quantity int    `json:"quantity"`
		Confirm  string `json:"confirm"`
	}
	if err := removalBody(w, r, &request); err != nil {
		return err
	}
	if request.Confirm != "DELETE" {
		return errInvalidConfirmation
	}
	if err := a.accountWrite(ctx, actor.ID); err != nil {
		return err
	}
	release, err := a.idleAccount(ctx, actor.ID)
	if err != nil {
		return err
	}
	defer release()
	if err := a.store.DeleteKart(ctx, actor.ID, digest(*token), request.ItemID, request.Quantity, a.nowMillis()); err != nil {
		return err
	}
	return ok(w)
}
