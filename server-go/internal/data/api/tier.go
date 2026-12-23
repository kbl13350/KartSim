package api

import (
	"net/http"
	"strconv"

	"kartsim/internal/data/season"
)

func (a *API) tierView(w http.ResponseWriter, r *http.Request) error {
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	sid, _ := strconv.Atoi(r.URL.Query().Get("season"))
	board, err := a.store.TierView(r.Context(), user.ID, sid, a.nowMillis())
	if err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	return writeJSON(w, http.StatusOK, map[string]any{"board": board, "prizes": season.TierCatalog()})
}
func (a *API) tierClaim(w http.ResponseWriter, r *http.Request) error {
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	var request struct {
		Season int `json:"season"`
	}
	if err = decodeJSON(w, r, &request); err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), user.ID); err != nil {
		return err
	}
	grant, err := a.store.TierClaim(r.Context(), user.ID, request.Season, a.nowMillis())
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, grant)
}
