package api

import (
	"net/http"

	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

func (a *API) garageInventory(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	state, err := a.store.GarageInventory(r.Context(), account.ID, a.nowMillis())
	if err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "private,no-store")
	return writeJSON(w, http.StatusOK, state)
}

func (a *API) seasonView(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	now := a.nowMillis()
	state, err := a.store.SeasonView(r.Context(), account.ID, now)
	if err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	return writeJSON(w, http.StatusOK, map[string]any{"catalog": season.Catalog(), "account": state})
}

func (a *API) seasonAction(w http.ResponseWriter, r *http.Request) error {
	var req store.SeasonAction
	if err := decodeJSON(w, r, &req); err != nil {
		return err
	}
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if req.RequestID, err = requestID(req.RequestID); err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	result, err := a.store.SeasonAction(r.Context(), account.ID, a.nowMillis(), req)
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, result)
}

func (a *API) seasonPulse(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	now := a.nowMillis()
	ready, err := a.store.SeasonPulse(r.Context(), account.ID, now)
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]any{"now": now, "ready": ready})
}
