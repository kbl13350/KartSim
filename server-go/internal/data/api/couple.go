package api

import (
	"net/http"
	"strings"

	"kartsim/internal/data/store"
	"kartsim/internal/shared/apierr"
)

func (a *API) coupleState(w http.ResponseWriter, r *http.Request) error {
	u, err := a.signedIn(r)
	if err != nil {
		return err
	}
	return a.writeCouple(w, r, u)
}
func (a *API) writeCouple(w http.ResponseWriter, r *http.Request, u store.Account) error {
	partner, err := a.store.Partner(r.Context(), u.ID)
	if err != nil {
		return err
	}
	riders, proposal := a.rooms.Letters(u.ID, digest(*bearer(r)))
	w.Header().Set("Cache-Control", "private, no-store")
	return writeJSON(w, http.StatusOK, map[string]any{"partner": partner, "riders": riders, "proposal": proposal})
}

func (a *API) coupleAction(w http.ResponseWriter, r *http.Request) error {
	var req struct {
		Action  string `json:"action"`
		Target  string `json:"accountId"`
		Message string `json:"message"`
		ID      int64  `json:"id"`
		Since   int64  `json:"since"`
	}
	u, err := a.messengerWrite(w, r, &req)
	if err != nil {
		return err
	}
	session := digest(*bearer(r))
	now := a.nowMillis()
	ctx := r.Context()
	switch req.Action {
	case "send":
		req.Message = strings.TrimSpace(strings.ReplaceAll(strings.ReplaceAll(req.Message, "\r", ""), "\n", " "))
		if !validAccountID(req.Target) || req.Target == u.ID || !optionalText(req.Message, 100) {
			return errInvalidRequest
		}
		people, _ := a.rooms.Letters(u.ID, session)
		here := false
		for _, p := range people {
			if p.ID == req.Target {
				here = true
				break
			}
		}
		if !here {
			return apierr.New(http.StatusConflict, "COUPLE_ROOM_REQUIRED")
		}
		if err = a.store.CoupleLetter(ctx, u.ID, req.Target, false, now); err == nil {
			err = a.rooms.SendLetter(u.ID, session, req.Target, req.Message)
		}
	case "decline", "cancel", "accept":
		if req.ID <= 0 {
			return errInvalidRequest
		}
		err = a.rooms.AnswerLetter(u.ID, session, req.ID, req.Action, func(from, to string) error {
			return a.store.CoupleLetter(ctx, from, to, true, now)
		})
	case "break":
		if !validAccountID(req.Target) || req.Target == u.ID || req.Since <= 0 {
			return errInvalidRequest
		}
		if err = a.store.BreakCouple(ctx, u.ID, req.Target, req.Since, now); err == nil {
			a.rooms.NotifyBreak(req.Target, u.Nickname)
		}
	default:
		return errInvalidRequest
	}
	if err != nil {
		return err
	}
	return a.writeCouple(w, r, u)
}
