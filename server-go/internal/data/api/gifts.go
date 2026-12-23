package api

import (
	"net/http"
	"strings"

	"kartsim/internal/data/store"
)

func (a *API) shopGifts(w http.ResponseWriter, r *http.Request) error {
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	page := queryInt(r, "page", 0)
	if page < 0 {
		return errInvalidRequest
	}
	box, err := a.store.ShopGifts(r.Context(), user.ID, page)
	if err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "private, no-store")
	return writeJSON(w, http.StatusOK, box)
}

func (a *API) sendShopGift(w http.ResponseWriter, r *http.Request) error {
	var req struct {
		RequestID     string `json:"requestId"`
		Recipient     string `json:"recipient"`
		Message       string `json:"message"`
		OfferID       string `json:"offerId"`
		ExpectedPrice int64  `json:"expectedPrice"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		return err
	}
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	key, err := requestID(req.RequestID)
	if err != nil {
		return err
	}
	req.Recipient = strings.TrimSpace(req.Recipient)
	if !validText(req.Recipient, 12) || !optionalText(req.Message, 16) || req.ExpectedPrice < 1 {
		return errInvalidRequest
	}
	item, offer, ok := a.economy.Catalog.OfferByID(req.OfferID)
	if !ok {
		return errOfferNotFound
	}
	if err = a.accountWrite(r.Context(), user.ID); err != nil {
		return err
	}
	g, err := a.store.SendShopGift(r.Context(), store.SendGift{Sender: user, RequestID: key, Recipient: req.Recipient,
		Message: req.Message, Offer: offer, Item: item, ExpectedPrice: req.ExpectedPrice, Now: a.nowMillis()})
	if err != nil {
		return err
	}
	summary, err := a.summary(r, user)
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]any{"gift": g, "summary": summary})
}

func (a *API) resolveShopGift(w http.ResponseWriter, r *http.Request) error {
	var req struct {
		ID     int64  `json:"id"`
		Action string `json:"action"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		return err
	}
	user, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if req.ID <= 0 || req.Action != "receive" && req.Action != "drop" && req.Action != "hide" {
		return errInvalidRequest
	}
	if err = a.accountWrite(r.Context(), user.ID); err != nil {
		return err
	}
	if err = a.store.ResolveShopGift(r.Context(), user.ID, req.ID, req.Action, a.nowMillis()); err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]any{"id": req.ID, "action": req.Action})
}
