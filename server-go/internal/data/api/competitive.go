package api

import (
	"net/http"

	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

func (a *API) contestView(w http.ResponseWriter, r *http.Request) error {
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if rider := r.URL.Query().Get("rider"); rider != "" {
		if !validText(rider, 64) {
			return errInvalidRequest
		}
		record, err := a.store.ContestRiderRecord(r.Context(), queryInt(r, "season", 0), queryInt(r, "week", 0), rider, a.nowMillis())
		if err != nil {
			return err
		}
		w.Header().Set("Cache-Control", "no-store")
		return writeJSON(w, http.StatusOK, record)
	}
	if track := r.URL.Query().Get("ghost"); track != "" {
		if !validText(track, 64) {
			return errInvalidTrack
		}
		b, err := a.store.ContestGhost(r.Context(), user.ID, queryInt(r, "season", 0), queryInt(r, "week", 0), track)
		if err != nil {
			return err
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Cache-Control", "private, no-store")
		_, err = w.Write(b)
		return err
	}
	b, err := a.store.ContestView(r.Context(), user.ID, queryInt(r, "season", 0), queryInt(r, "week", 0), a.nowMillis())
	if err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	return writeJSON(w, http.StatusOK, map[string]any{"board": b, "catalog": season.CompetitiveCatalog()})
}
func (a *API) contestEnter(w http.ResponseWriter, r *http.Request) error {
	var in store.ContestEntry
	if err := decodeJSON(w, r, &in); err != nil {
		return err
	}
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if in.RequestID, err = requestID(in.RequestID); err != nil {
		return err
	}
	if !a.tracks.Has(in.Track) {
		return errInvalidTrack
	}
	if err = a.accountWrite(r.Context(), user.ID); err != nil {
		return err
	}
	if err = a.store.EnterContest(r.Context(), user.ID, in, a.nowMillis()); err != nil {
		return err
	}
	summary, err := a.summary(r, user)
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]any{"requestId": in.RequestID, "summary": summary})
}
func (a *API) contestReport(w http.ResponseWriter, r *http.Request) error {
	var in struct {
		Season, Week int
		Rider        string
	}
	if err := decodeJSON(w, r, &in); err != nil {
		return err
	}
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if !validText(in.Rider, 64) {
		return errInvalidRequest
	}
	if err = a.accountWrite(r.Context(), user.ID); err != nil {
		return err
	}
	if err = a.store.ContestReport(r.Context(), user.ID, in.Season, in.Week, in.Rider, a.nowMillis()); err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]bool{"reported": true})
}
