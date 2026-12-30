package lobby

import (
	"context"
	"math/rand/v2"
	"net/http"
	"slices"
	"time"

	"kartsim/internal/shared/competition"
)

type TierRating func(ctx context.Context, account string, season int) (int, error)

type tierEntry struct {
	client        *Client
	season        *competition.TierSeason
	queued        int64
	rating, group int
}

const queueDeadline = 3 * time.Minute

func (l *Lobby) joinTier(ctx context.Context, c *Client, in Request) (Reply, error) {
	defer l.mu.Unlock()
	if c.accountID == "" {
		return Reply{}, fail(http.StatusForbidden, "TIER_LOGIN_REQUIRED")
	}
	if c.resourceVersion != "p3553" || l.raceHost != nil && l.home == nil {
		return Reply{}, fail(http.StatusBadRequest, "TIER_LOBBY_REQUIRED")
	}
	id, err := in.integer("season", 1, 99999)
	if err != nil {
		return Reply{}, err
	}
	s := competition.TierByID(id)
	if !s.Open(l.wall().UnixMilli()) {
		return Reply{}, fail(http.StatusConflict, "TIER_CLOSED")
	}
	if c.tier != nil && c.tier.season == s {
		return Reply{body: l.tierStatus(c)}, nil
	}
	available := func() bool {
		return !l.closed && l.clients[c.playerID] == c && !c.kicked && c.roomID == "" && c.tier == nil && c.CityLine() == 0
	}
	if !available() {
		return Reply{}, fail(http.StatusConflict, "ALREADY_IN_ROOM")
	}
	if len(l.rooms) >= l.maxRooms {
		return Reply{}, fail(http.StatusServiceUnavailable, "ROOM_LIMIT_REACHED")
	}
	if l.tierLimited(c.accountID, false) {
		return Reply{}, fail(http.StatusTooManyRequests, "TIER_COOLDOWN")
	}
	gear := appliedEquipment(c, in)
	if !validEquipment(gear, gear != nil) || !competition.ValidTierKart(equipmentOf(gear).Kart) {
		return Reply{}, fail(http.StatusBadRequest, "TIER_KART")
	}
	_, err = l.runVerified(ctx, c, func(check *ownershipCheck) (obj, error) { return nil, l.owns(check, c, c.accountID, gear) })
	if err != nil {
		return Reply{}, err
	}
	rating := competition.InitialTierMP(0)
	if l.tierRating != nil {
		account := c.accountID
		l.mu.Unlock()
		rating, err = l.tierRating(ctx, account, id)
		l.mu.Lock()
		if err != nil {
			return Reply{}, fail(http.StatusServiceUnavailable, "DATA_SERVICE_UNAVAILABLE")
		}
	}
	if !available() {
		return Reply{}, fail(http.StatusConflict, "ALREADY_IN_ROOM")
	}
	if !s.Open(l.wall().UnixMilli()) {
		return Reply{}, fail(http.StatusConflict, "TIER_CLOSED")
	}
	for _, q := range l.tierWaiting {
		if q.client.accountID == c.accountID {
			return Reply{}, fail(http.StatusConflict, "ACCOUNT_ONLINE")
		}
	}
	c.equipment = gear
	c.tierError = ""
	c.tier = &tierEntry{client: c, season: s, queued: l.clock.Now(), rating: rating, group: competition.TierGroup(rating)}
	l.tierWaiting = append(l.tierWaiting, c.tier)
	if !l.tierTicking {
		l.tierTicking = true
		l.schedule(time.Second, l.matchTier)
	}
	return Reply{body: l.tierStatus(c)}, nil
}

func (l *Lobby) tierLimited(account string, add bool) bool {
	policy := competition.Tiers.Obstacle
	cutoff := l.clock.Now() - int64(policy.Duration)
	if l.tierDrops == nil {
		l.tierDrops = map[string][]int64{}
	}
	timestamps := slices.DeleteFunc(l.tierDrops[account], func(t int64) bool { return t <= cutoff })
	if add {
		timestamps = append(timestamps, l.clock.Now())
		l.schedule(time.Duration(policy.Duration)*time.Millisecond, func() { l.tierLimited(account, false) })
	}
	if len(timestamps) == 0 {
		delete(l.tierDrops, account)
	} else {
		l.tierDrops[account] = timestamps
	}
	return len(timestamps) >= policy.LimitCount
}
func (l *Lobby) removeTier(c *Client, code string) {
	if c.tier == nil {
		return
	}
	l.tierWaiting = slices.DeleteFunc(l.tierWaiting, func(e *tierEntry) bool { return e == c.tier })
	c.tier = nil
	c.tierError = code
}
func (l *Lobby) tierStatus(c *Client) obj {
	q := c.tier
	if q == nil {
		if r := l.rooms[c.roomID]; r != nil && competition.IsTier(r.gameplay) {
			return roomReply(r)
		}
		return obj{{"type", "tier-queue"}, {"waiting", false}, {"code", c.tierError}}
	}
	count := 0
	for _, other := range l.tierWaiting {
		if other.season == q.season {
			count++
		}
	}
	return obj{{"type", "tier-queue"}, {"waiting", true}, {"count", min(count, competition.TierSize)}, {"season", q.season.ID}, {"elapsedMs", l.clock.Now() - q.queued}, {"mp", q.rating}}
}
func (l *Lobby) tierCancel(c *Client) obj {
	if c.tier != nil {
		l.tierLimited(c.accountID, true)
		l.removeTier(c, "")
	}
	return l.tierStatus(c)
}

// Oldest players first. Expand a player's group by one at each matchLevelTick.
// Once a group is found, re-check all equipment without holding the lobby lock.
func (l *Lobby) matchTier() {
	defer func() {
		l.tierTicking = len(l.tierWaiting) > 0
		if l.tierTicking {
			l.schedule(time.Second, l.matchTier)
		}
	}()
	now := l.clock.Now()
	for _, q := range slices.Clone(l.tierWaiting) {
		if !q.season.Open(l.wall().UnixMilli()) {
			l.removeTier(q.client, "TIER_CLOSED")
		} else if now-q.queued >= queueDeadline.Milliseconds() {
			l.removeTier(q.client, "TIER_TIMEOUT")
		}
	}
	for _, q := range slices.Clone(l.tierWaiting) {
		if q.client.tier != q {
			continue
		}
		radius := int((now - q.queued) / int64(competition.Tiers.Tick))
		batch := []*tierEntry{q}
		for _, b := range l.tierWaiting {
			if b == q || b.season != q.season || b.group < q.group-radius || b.group > q.group+radius {
				continue
			}
			batch = append(batch, b)
			if len(batch) == competition.TierSize {
				break
			}
		}
		if len(batch) == competition.TierSize {
			l.startTier(batch)
		}
	}
}
func (l *Lobby) startTier(batch []*tierEntry) {
	first := batch[0]
	s, g := first.season, first.season.Game()
	discard := func(code string) {
		for _, q := range batch {
			if q.client.tier == q {
				l.removeTier(q.client, code)
			}
		}
	}
	active := func() bool {
		for _, q := range batch {
			c := q.client
			if c.tier != q || l.clients[c.playerID] != c || c.kicked || c.roomID != "" || c.CityLine() != 0 {
				return false
			}
		}
		return !l.closed
	}
	r := newRoom(newUUID(), g.Name, "", "individual", g.Channel, s.Mode, "p3553", competition.TierSize, 7, first.client.playerID)
	rand.Shuffle(len(batch), func(i, j int) { batch[i], batch[j] = batch[j], batch[i] })
	total := 0
	for i, q := range batch {
		c := q.client
		total += q.rating
		r.members = append(r.members, &member{playerID: c.playerID, name: c.name, accountID: c.accountID, gm: c.gm, slot: i, ready: true, equipment: c.equipment, initial: c.initial, device: c.device})
	}
	var verified *ownershipCheck
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	_, err := l.runVerified(ctx, first.client, func(check *ownershipCheck) (obj, error) {
		verified = check
		if !active() {
			return nil, nil
		}
		return nil, l.membersOwnEquipment(r, check)
	})
	if !active() {
		return
	}
	if err != nil {
		if isCode(err, "ITEM_NOT_OWNED") {
			for i, m := range r.members {
				if !m.ready {
					l.removeTier(batch[i].client, "ITEM_NOT_OWNED")
				}
			}
		} else {
			discard("DATA_SERVICE_UNAVAILABLE")
		}
		return
	}
	if len(l.rooms) >= l.maxRooms {
		discard("ROOM_LIMIT_REACHED")
		return
	}
	r.tierAt = l.wall().UnixMilli()
	if !s.Open(r.tierAt) {
		discard("TIER_CLOSED")
		return
	}
	r.tierSeason = s.ID
	var tracks []string
	for _, id := range g.Tracks(total / len(batch)) {
		if l.trackEnabled == nil || l.trackEnabled(id) {
			tracks = append(tracks, id)
		}
	}
	if len(tracks) == 0 {
		discard("NO_ENABLED_TRACKS")
		return
	}
	r.trackID = tracks[rand.IntN(len(tracks))]
	for _, q := range batch {
		l.removeTier(q.client, "")
		q.client.roomID = r.id
	}
	l.rooms[r.id] = r
	l.order = append(l.order, r)
	if l.home != nil {
		// This must precede race-host so the client can bind the private room.
		l.broadcastRoom(r, nil)
		_, _ = l.handOff(first.client, r, verified)
	} else {
		l.launchRace(r, nil, verified)
	}
}

func validTierRoom(r *room) bool {
	if !competition.IsTier(r.gameplay) {
		return r.tierSeason == 0 && r.tierAt == 0
	}
	s := competition.TierByID(r.tierSeason)
	if !s.Open(r.tierAt) || s.Mode != r.gameplay || s.Game().Channel != r.channelName || !s.Game().HasTrack(r.trackID) || r.randomTrackCode != nil ||
		r.capacity != competition.TierSize || len(r.members) != competition.TierSize || r.mode != "individual" || r.speed != 7 || r.resourceVersion != "p3553" {
		return false
	}
	accounts := map[string]bool{}
	for _, m := range r.members {
		if m.accountID == "" || accounts[m.accountID] || !validEquipment(m.equipment, m.equipment != nil) || !competition.ValidTierKart(equipmentOf(m.equipment).Kart) {
			return false
		}
		accounts[m.accountID] = true
	}
	return true
}

// Tier matches are single-use. Leave after the last result or a cancelled start.
func (l *Lobby) releaseTier(r *room) {
	if l.rooms[r.id] != r {
		return
	}
	for _, m := range r.members {
		c := l.clients[m.playerID]
		if c == nil || c.roomID != r.id {
			continue
		}
		c.roomID = ""
		c.emit(encode(obj{{"type", "left"}, {"roomId", r.id}, {"tierSeason", r.tierSeason}, {"code", r.raceError}}))
	}
	l.removeRoom(r)
}
