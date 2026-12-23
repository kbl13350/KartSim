package api

import (
	"context"
	"net/http"

	"kartsim/internal/data/lottery"
	"kartsim/internal/data/store"
	"kartsim/internal/shared/apierr"
)

var errBingoUnavailable = apierr.New(http.StatusNotFound, "BINGO_UNAVAILABLE")

func bitIndexes(mask uint32, count int) []int {
	indices := []int{}
	for i := 0; i < count; i++ {
		if mask&(1<<i) != 0 {
			indices = append(indices, i)
		}
	}
	return indices
}

func (a *API) bingoView(ctx context.Context, accountID string, state *store.BingoProgress) (map[string]any, error) {
	def := a.lottery.Bingo
	if def == nil {
		return nil, errBingoUnavailable
	}
	now := a.nowMillis()
	if state == nil {
		var err error
		state, err = a.store.BingoState(ctx, accountID, a.lottery, a.lotteryRand(), now)
		if err != nil {
			return nil, err
		}
	}
	stored, err := a.lotterySettings(ctx)
	if err != nil {
		return nil, err
	}
	setting := a.setting(stored, lottery.ActivityBingo)
	daily, err := a.dailyView(ctx, accountID, lottery.ActivityBingo, setting, now)
	if err != nil {
		return nil, err
	}
	holdings, err := a.store.LotteryHoldings(ctx, accountID, store.BingoMaterials(a.lottery), now)
	if err != nil {
		return nil, err
	}
	ref := func(id int) map[string]any {
		key := lottery.ItemKey{Category: lottery.Category, ItemID: id}
		return itemRef(a.lottery, key, holdings[key.String()])
	}
	row, _ := a.lottery.Lottery(def.LotteryItemID)
	sets := []map[string]any{}
	for _, set := range def.Sets {
		rewards := []store.DrawnItem{}
		for _, stockID := range set.CompleteStockIDs {
			rewards = append(rewards, a.stockView(stockID)...)
		}
		sets = append(sets, map[string]any{"id": set.ID, "mileagePoints": set.MileagePoints, "rewards": rewards})
	}
	cells := []map[string]any{}
	for index, number := range state.Numbers {
		cells = append(cells, map[string]any{"index": index, "number": number, "marked": state.Marked&(1<<index) != 0})
	}
	completed := lottery.BingoCompletedLines(state.Marked)
	lines := []map[string]any{}
	for index, cells := range lottery.BingoLines() {
		lines = append(lines, map[string]any{"index": index, "cells": cells, "stockId": state.LineStocks[index],
			"rewards": a.stockView(state.LineStocks[index]), "complete": completed&(1<<index) != 0, "rewarded": state.Rewarded&(1<<index) != 0})
	}
	var lastNumber any
	if state.LastNumber > 0 {
		lastNumber = state.LastNumber
	}
	return map[string]any{"activity": activityView(setting, now), "eventId": def.EventID, "setId": state.SetID,
		"points": state.Points, "sets": sets, "board": map[string]any{"round": state.Round, "cells": cells, "lines": lines,
			"completedLines": bitIndexes(completed, 12), "rewardedLines": bitIndexes(state.Rewarded, 12), "lastNumber": lastNumber, "complete": state.Marked == lottery.BingoFullMask},
		"canSelect": state.Marked == 0, "canClaimMileage": state.Points >= int64(def.Set(state.SetID).MileagePoints),
		"materials": map[string]any{"regular": ref(def.LotteryItemID), "event": ref(def.EventItemID), "key": ref(row.Key)},
		"packs":     a.packViews(a.lottery.LotteryPacks(row)), "daily": daily, "serverTime": now}, nil
}

func (a *API) bingoState(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	view, err := a.bingoView(r.Context(), account.ID, nil)
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, view)
}

func (a *API) bingoResult(w http.ResponseWriter, r *http.Request, accountID string, result store.DrawResult) error {
	view, err := a.bingoView(r.Context(), accountID, result.Bingo)
	if err != nil {
		return err
	}
	if result.Draws == nil {
		result.Draws = []store.Draw{}
	}
	if result.Prizes == nil {
		result.Prizes = []store.Draw{}
	}
	body := map[string]any{"bingo": view, "draws": result.Draws, "prizes": result.Prizes, "wallet": result.Wallet, "holdings": result.Holdings}
	if result.Stopped != nil {
		body["stopped"] = result.Stopped
	}
	return writeJSON(w, http.StatusOK, body)
}

func (a *API) bingoReady(r *http.Request, accountID string) error {
	if a.lottery.Bingo == nil {
		return errBingoUnavailable
	}
	stored, err := a.lotterySettings(r.Context())
	if err != nil {
		return err
	}
	if !a.setting(stored, lottery.ActivityBingo).Open(a.nowMillis()) {
		return errLotteryClosed
	}
	return a.accountWrite(r.Context(), accountID)
}

func (a *API) bingoDraw(w http.ResponseWriter, r *http.Request) error {
	var request struct {
		RequestID string `json:"requestId"`
		ItemID    int    `json:"itemId"`
		Count     int    `json:"count"`
	}
	if err := decodeJSON(w, r, &request); err != nil {
		return err
	}
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	id, err := requestID(request.RequestID)
	if err != nil {
		return err
	}
	if request.Count != 1 && request.Count != 10 {
		return errInvalidCount
	}
	if !a.lottery.IsBingoItem(request.ItemID) {
		return errLotteryNotFound
	}
	if err := a.bingoReady(r, account.ID); err != nil {
		return err
	}
	stored, err := a.lotterySettings(r.Context())
	if err != nil {
		return err
	}
	if !a.lotteryOpen(stored, request.ItemID, a.nowMillis()) {
		return errLotteryClosed
	}
	row, _ := a.lottery.Lottery(request.ItemID)
	result, err := a.store.Gacha(r.Context(), store.GachaDraw{AccountID: account.ID, RequestID: id, Count: request.Count,
		Data: a.lottery, Lottery: row, Rand: a.lotteryRand(), Now: a.nowMillis()})
	if err != nil {
		return err
	}
	return a.bingoResult(w, r, account.ID, result)
}

func (a *API) bingoSelect(w http.ResponseWriter, r *http.Request) error {
	var request struct {
		RequestID string `json:"requestId"`
		SetID     int    `json:"setId"`
	}
	if err := decodeJSON(w, r, &request); err != nil {
		return err
	}
	return a.bingoChange(w, r, request.RequestID, "select", request.SetID)
}

func (a *API) bingoClaim(w http.ResponseWriter, r *http.Request) error {
	var request struct {
		RequestID string `json:"requestId"`
		Mode      string `json:"mode"`
	}
	if err := decodeJSON(w, r, &request); err != nil {
		return err
	}
	if request.Mode != "board" && request.Mode != "mileage" {
		return apierr.New(http.StatusBadRequest, "INVALID_BINGO_MODE")
	}
	return a.bingoChange(w, r, request.RequestID, request.Mode, 0)
}

func (a *API) bingoChange(w http.ResponseWriter, r *http.Request, request string, mode string, setID int) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	id, err := requestID(request)
	if err != nil {
		return err
	}
	if err := a.bingoReady(r, account.ID); err != nil {
		return err
	}
	result, err := a.store.BingoChange(r.Context(), store.BingoAction{AccountID: account.ID, RequestID: id, Mode: mode,
		SetID: setID, Data: a.lottery, Rand: a.lotteryRand(), Now: a.nowMillis()})
	if err != nil {
		return err
	}
	return a.bingoResult(w, r, account.ID, result)
}
