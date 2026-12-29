package api

import (
	"encoding/json"
	"io"
	"mime"
	"net/http"
	"path/filepath"
	"strconv"
	"strings"

	"kartsim/internal/data/airuns"
	"kartsim/internal/data/economy"
	"kartsim/internal/data/store"
	"kartsim/internal/shared/apierr"
)

var errAIInput = apierr.New(http.StatusBadRequest, "INVALID_AI_INPUT")
var errAIResult = apierr.New(http.StatusBadRequest, "INVALID_AI_RESULT")
var errAIKart = apierr.New(http.StatusBadRequest, "AI_KART_NOT_ALLOWED")

func aiRunID(r *http.Request) (int64, error) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id < 1 {
		return 0, errInvalidRequest
	}
	return id, nil
}

func readAIForm(w http.ResponseWriter, r *http.Request) error {
	r.Body = http.MaxBytesReader(w, r.Body, airuns.MaxFileBytes+(64<<10))
	if err := r.ParseMultipartForm(airuns.MaxFileBytes + (64 << 10)); err != nil {
		if r.MultipartForm != nil {
			_ = r.MultipartForm.RemoveAll()
		}
		return errAIInput
	}
	return nil
}
func readAIFile(r *http.Request, key string, optional bool) ([]byte, string, error) {
	f, h, err := r.FormFile(key)
	if err == http.ErrMissingFile && optional {
		return nil, "", nil
	}
	if err != nil {
		return nil, "", errAIInput
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, airuns.MaxFileBytes+1))
	if err != nil || len(b) == 0 || len(b) > airuns.MaxFileBytes {
		return nil, "", errAIInput
	}
	return b, filepath.Base(strings.ReplaceAll(h.Filename, "\\", "/")), nil
}

func (a *API) createAIRun(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	if err = readAIForm(w, r); err != nil {
		return err
	}
	defer r.MultipartForm.RemoveAll()
	request, err := requestID(r.FormValue("requestId"))
	if err != nil {
		return err
	}
	raw, name, err := readAIFile(r, "file", false)
	if err != nil {
		return err
	}
	if !validText(name, 255) || !strings.EqualFold(filepath.Ext(name), ".json") {
		return errAIInput
	}
	config, keys, err := airuns.ParseKeys(raw)
	if err != nil {
		return errAIInput
	}
	// Preserve the original file verbatim; the selected map/kart describe this
	// run and may differ from its source recording. Ready settings are explicit;
	// old clients that send only map/kart retain their file's race settings.
	if value := r.FormValue("selection"); value != "" {
		var selected struct {
			TrackID string `json:"trackId"`
			KartID  *int   `json:"kartId"`
			Laps    *int   `json:"laps"`
			Speed   *int   `json:"speed"`
			Booster *int   `json:"booster"`
		}
		decoder := json.NewDecoder(strings.NewReader(value))
		decoder.DisallowUnknownFields()
		if len(value) > 1024 || decoder.Decode(&selected) != nil || selected.KartID == nil ||
			decoder.Decode(new(any)) != io.EOF {
			return errAIInput
		}
		config.TrackID, config.KartID = selected.TrackID, *selected.KartID
		if selected.Laps != nil {
			if *selected.Laps < 1 || *selected.Laps > 9 {
				return errAIInput
			}
			config.Laps = *selected.Laps
		}
		if selected.Speed != nil {
			if *selected.Speed < 0 || *selected.Speed > 9 {
				return errAIInput
			}
			config.Speed = *selected.Speed
		}
		if selected.Booster != nil {
			if *selected.Booster < 0 || *selected.Booster > 1 {
				return errAIInput
			}
			config.Booster = *selected.Booster
		}
	}
	if !a.tracks.Has(config.TrackID) {
		return errInvalidTrack
	}
	directory, err := economy.DefaultVehicleDirectory()
	if err != nil {
		return err
	}
	key := "catalog:3:" + strconv.Itoa(config.KartID)
	if config.KartID == 0 {
		// All system karts share item ID 0. AI runs reserve it for practice V1.
		key = "system:practiceKart"
	}
	kart, ok := directory.Find(key)
	if !ok {
		return errAIInput
	}
	if !airuns.KartAllowed(kart.ItemID, kart.InternalID, kart.Title) {
		return errAIKart
	}
	run, inserted, err := a.store.CreateAIRun(r.Context(), account.ID, request, name, kart.Title, config, keys, raw, a.nowMillis())
	if inserted {
		a.aiBoards.changed(config.TrackID, "pending")
	}
	if err != nil {
		return err
	}
	run.TrackName = a.trackName(run.TrackID)
	run.Self = true
	return writeJSON(w, http.StatusOK, run)
}

func (a *API) listAIRuns(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	f := store.AIRunFilter{TrackID: r.URL.Query().Get("trackId"), Laps: queryInt(r, "laps", -1), Speed: queryInt(r, "speed", -1),
		Booster: queryInt(r, "booster", -1), Page: queryInt(r, "page", 1), PageSize: 10, Status: r.URL.Query().Get("status")}
	switch f.Status {
	case "", "pending", "finished", "unfinished", "cancelled":
	default:
		return errInvalidRequest
	}
	if f.Page < 1 || f.Page > 10000 || f.Laps < -1 || f.Laps == 0 || f.Laps > 9 || f.Speed < -1 || f.Speed > 9 || f.Booster < -1 || f.Booster > 1 {
		return errInvalidRequest
	}
	for _, key := range []string{"laps", "speed", "booster", "page"} {
		if value := r.URL.Query().Get(key); value != "" {
			if _, e := strconv.Atoi(value); e != nil {
				return errInvalidRequest
			}
		}
	}
	if f.TrackID != "" && !a.tracks.Has(f.TrackID) {
		return errInvalidTrack
	}
	if r.URL.Query().Get("mine") == "true" {
		f.AccountID = account.ID
	}
	rows, total, err := a.aiBoards.list(r.Context(), a.cache, f, a.store.AIRuns)
	if err != nil {
		return err
	}
	for i := range rows {
		rows[i].TrackName = a.trackName(rows[i].TrackID)
		rows[i].Self = rows[i].AccountID == account.ID
	}
	return writeJSON(w, http.StatusOK, map[string]any{"rows": rows, "total": total, "page": f.Page, "pageSize": f.PageSize})
}

func (a *API) completeAIRun(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	id, err := aiRunID(r)
	if err != nil {
		return err
	}
	run, err := a.store.AIRun(r.Context(), id)
	if err != nil {
		return err
	}
	if run.AccountID != account.ID {
		return store.ErrAIRunMissing
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	if err = readAIForm(w, r); err != nil {
		return err
	}
	defer r.MultipartForm.RemoveAll()
	var result store.AIRunResult
	if json.Unmarshal([]byte(r.FormValue("result")), &result) != nil {
		return errAIResult
	}
	// A run is a whole number of its recording's ticks. The row does not keep the tick length, so the
	// shortest one a recording may name is what every run's length has to be a multiple of.
	if !validText(result.RuntimeVersion, 128) || result.RunMs < 0 || result.RunMs > run.DurationMs || result.RunMs%airuns.MinTickMs != 0 {
		return errAIResult
	}
	switch result.Status {
	case "finished":
		if result.ElapsedMs != result.RunMs || result.ElapsedMs <= 0 {
			return errAIResult
		}
	case "unfinished":
		if result.ElapsedMs != 0 || result.RunMs != run.DurationMs {
			return errAIResult
		}
	case "cancelled":
		if result.ElapsedMs != 0 {
			return errAIResult
		}
	default:
		return errAIResult
	}
	ksv, _, err := readAIFile(r, "replay", result.Status == "cancelled")
	if err != nil {
		return errAIResult
	}
	if len(ksv) > 0 && airuns.ValidateReplay(ksv, run.Config, result.ElapsedMs, result.RunMs) != nil {
		return errAIResult
	}
	track := run.TrackID
	run, changed, err := a.store.CompleteAIRun(r.Context(), id, account.ID, result, ksv)
	if changed {
		a.aiBoards.changed(track, "pending", result.Status)
	}
	if err != nil {
		return err
	}
	run.TrackName = a.trackName(run.TrackID)
	run.Self = true
	return writeJSON(w, http.StatusOK, run)
}

func (a *API) aiRunFile(w http.ResponseWriter, r *http.Request) error {
	if _, err := a.signedIn(r); err != nil {
		return err
	}
	id, err := aiRunID(r)
	if err != nil {
		return err
	}
	replay := strings.HasSuffix(r.URL.Path, "/replay")
	data, hash, err := a.store.AIRunFile(r.Context(), id, replay)
	if err != nil {
		return err
	}
	etag := `"` + hash + `"`
	w.Header().Set("ETag", etag)
	w.Header().Set("Cache-Control", "private, no-cache")
	if r.Header.Get("If-None-Match") == etag {
		w.WriteHeader(http.StatusNotModified)
		return nil
	}
	ext, kind := ".json", "application/json"
	if replay {
		ext, kind = ".ksv", "application/octet-stream"
	}
	w.Header().Set("Content-Type", kind)
	w.Header().Set("Content-Disposition", mime.FormatMediaType("attachment", map[string]string{"filename": "ai-" + strconv.FormatInt(id, 10) + ext}))
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	_, err = w.Write(data)
	return err
}

func (a *API) deleteAIRun(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	id, err := aiRunID(r)
	if err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	track, status, err := a.store.DeleteAIRun(r.Context(), id, account.ID)
	if track != "" {
		a.aiBoards.changed(track, status)
	}
	if err != nil {
		return err
	}
	return writeJSON(w, http.StatusOK, map[string]bool{"deleted": true})
}
