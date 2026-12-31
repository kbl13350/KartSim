// Package lobby is the game node's room authority, a line-by-line port of the
// Java LobbyService/Room/GameModes. One mutex plays the role of Java's
// synchronized: every command, timer and motion frame runs under it, then
// publishes a snapshot with a greater revision to the other members.
package lobby

import (
	"cmp"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log/slog"
	"math"
	"net/http"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"kartsim/internal/game/brawl"
	"kartsim/internal/game/cheat"
	"kartsim/internal/game/itemmode"
	"kartsim/internal/game/names"
	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/competition"
	"kartsim/internal/shared/contract"
	"kartsim/internal/shared/rewards"
	"kartsim/internal/shared/ticket"
)

// Sink delivers messages to one connection. It is called with the lobby
// lock held and must never block.
type Sink interface {
	Text(payload []byte)
	Binary(frame []byte)
}

// SnapshotSink is an optional Sink extension for the room snapshots pushed
// to members. A connection that has fallen behind may drop an unsent
// snapshot of the same room in favour of the newer one: snapshots are
// complete states and clients keep only the highest revision, so one member
// flooding cheap commands cannot overflow a slower member's send buffer.
type SnapshotSink interface {
	Snapshot(roomID string, payload []byte)
}

// Presence reserves live nicknames, and the accounts of account players,
// cluster-wide through the data service.
type Presence interface {
	// Claim reserves a name and account. It is called without the lobby lock
	// and returns an *apierr.Error for INVALID_GUEST_NAME / NICKNAME_TAKEN /
	// ACCOUNT_ONLINE.
	Claim(ctx context.Context, req contract.PresenceClaimRequest) error
	// Release frees a name and account in the background; it must not block.
	Release(req contract.PresenceReleaseRequest)
}

// Tickets verifies a signed entry ticket for this node and consumes its
// nonce, returning an *apierr.Error on rejection.
type Tickets interface {
	Admit(token string) (ticket.Claims, error)
}

// Closer is an optional Sink extension: Evict asks the connection to close
// with a WebSocket close code and reason. It is called with the lobby lock
// held and must not block; the connection's normal disconnect then releases
// its room seat and name.
type Closer interface {
	Close(code int, reason string)
}

// Recorder takes the records the Java service wrote to SQLite (saveRules,
// saveResults), and the anti-cheat's records. It is called with the lobby
// lock held, in order, and must not block on the network.
type Recorder interface {
	SaveRules(contract.RoomRulesRequest)
	SaveRace(contract.RaceSettlement)
	SaveAntiCheat(contract.AntiCheatReport)
}

// AccountClaim verifies a global lobby ticket against the current login
// and claims its seat. The caller releases the account lock after publishing
// the new player or handling the error, including on a refused claim.
type AccountClaim func(context.Context, contract.PresenceClaimRequest, string) (unlock func(), err error)

// Options configure a Lobby.
type Options struct {
	TierRating   TierRating
	NodeID       string
	Clock        Clock
	Presence     Presence
	ClaimAccount AccountClaim // global lobby only
	Tickets      Tickets
	Recorder     Recorder
	// Ownership verifies that account players own the equipment they bring
	// and race with (nil: not checked).
	Ownership Ownership
	// AllowGuests admits guest tickets (KART_ALLOW_GUESTS); otherwise hello
	// with a guest ticket answers 401 LOGIN_REQUIRED.
	AllowGuests bool
	MaxPlayers  int
	// MaxRooms caps the rooms on this node; create answers 503
	// ROOM_LIMIT_REACHED beyond it (default 200).
	MaxRooms int
	// Busy reports memory pressure; hello then answers 503 SERVER_BUSY
	// (nil: never busy).
	Busy   func() bool
	Logger *slog.Logger
	// WallClock stamps rule updates and settlements and times the equipment
	// checks' caches and rate limits (default time.Now).
	WallClock func() time.Time
	// Rates returns the data service's current reward rates (KART_EXP_RATE,
	// KART_LUCCI_RATE; nil: 1/1). Settlements carry the base rewards and the
	// rates used, which the data service applies when it credits them; the
	// race.rewards shown in snapshots are scaled the same way
	// (rewards.ApplyRate) so players see what is credited. Called with the
	// lobby lock held; must not block.
	Rates func() rewards.Rates
	// RaceBonus returns the admin-set grant every finished online race adds
	// (ECONOMY.md 2.4), from the latest heartbeat (nil: none). It is shown
	// in race.rewards for the racers rewarded as finishers and credited by
	// the data service from its own settings. Called with the lobby lock
	// held; must not block.
	RaceBonus func() contract.CurrencyAmounts
	// TrackEnabled filters future random draws (nil: all enabled). Like
	// RaceBonus, it must not block while the lobby lock is held.
	TrackEnabled func(trackID string) bool
	// ItemMode is the item race data (nil: the embedded itemmode.json).
	ItemMode *itemmode.Data
	// CustomItemTrack reports whether a published 地图工坊 map (custom_<id>,
	// server-go/MAPS.md) has item boxes, so item rooms may race it (nil:
	// custom maps are not item tracks). Called with the lobby lock held;
	// must not block.
	CustomItemTrack func(trackID string) bool
	// ItemRandom returns the random source of one item race's draws and
	// random targets (nil: a PCG seeded from crypto/rand).
	ItemRandom func() itemmode.Random
	// ItemTestGrants lets a cube request name the item it grants
	// ("testItemId", KART_ITEM_TEST_GRANTS): a development switch for test
	// bots; otherwise such a request answers ITEM_TEST_GRANTS_DISABLED.
	ItemTestGrants bool
	// ItemChangersInfinite gives every item racer unlimited item changers
	// (KART_ITEM_CHANGERS=infinite, a playtest switch like the original's
	// infinite changers at PC cafés); otherwise each racer has the cards
	// and vouchers it owns.
	ItemChangersInfinite bool
	// AntiCheat checks what racers report (the anti-cheat plugin,
	// ANTICHEAT.md; nil: nothing is checked). Malformed motion frames are
	// never relayed, with or without it.
	AntiCheat cheat.Guard
	// Home makes this the data service's global lobby, whose rooms race on
	// game nodes; RaceHost makes a game node race the rooms the global
	// lobby hands it (handoff.go, GLOBAL_LOBBY.md).
	Home     Home
	RaceHost RaceHost
}

// Client is one WebSocket connection. Its fields are guarded by Lobby.mu.
type Client struct {
	tier            *tierEntry
	tierError       string
	sink            Sink
	playerID        string
	name            string
	folded          string // names.Fold(name), for the duplicate check
	accountID       string
	gm              bool
	onlineDevice    string // admin online list only
	resourceVersion string
	roomID          string
	equipment       json.RawMessage
	initial         *string
	device          string // contract.DeviceMobile or ""

	// ownership is the session's remembered equipment checks and its
	// budget for new ones.
	ownership sessionOwnership
	// kicked: the anti-cheat kicked the session; its connection is closing.
	kicked bool
	// city is the city line the connection is in (0: none), written by the
	// city service without the lobby lock (city.go).
	city atomic.Int32
	// lobbyHeld (game node): the session came with a global lobby ticket;
	// the lobby holds its name and account.
	lobbyHeld bool
	// latency (global lobby): the player's round trips to the game nodes.
	latency map[string]int
}

// NewClient returns a connection that has not said hello yet.
func NewClient(sink Sink) *Client { return NewClientWithMobileHint(sink, false) }

// NewClientWithMobileHint keeps the browser's device class until hello
// supplies a more specific value. Native desktop clients send neither.
func NewClientWithMobileHint(sink Sink, mobile bool) *Client {
	device := contract.DeviceDesktop
	if mobile {
		device = contract.DeviceMobile
	}
	return &Client{sink: sink, onlineDevice: device}
}

func (c *Client) emit(payload []byte) { c.sink.Text(payload) }

func (c *Client) emitSnapshot(roomID string, payload []byte) {
	if sink, ok := c.sink.(SnapshotSink); ok {
		sink.Snapshot(roomID, payload)
		return
	}
	c.sink.Text(payload)
}

// Lobby owns every room on this node.
type Lobby struct {
	tierRating   TierRating
	tierWaiting  []*tierEntry
	tierTicking  bool
	tierDrops    map[string][]int64
	nodeID       string
	clock        Clock
	wall         func() time.Time
	presence     Presence
	claimAccount AccountClaim
	tickets      Tickets
	recorder     Recorder
	ownership    Ownership
	allowGuests  bool
	maxPlayers   int
	maxRooms     int
	busy         func() bool
	rates        func() rewards.Rates
	raceBonus    func() contract.CurrencyAmounts
	trackEnabled func(trackID string) bool
	customItem   func(trackID string) bool
	log          *slog.Logger
	items        *itemmode.Data
	itemRandom   func() itemmode.Random
	itemTests    bool
	// itemChangers gives every item racer unlimited changers
	// (KART_ITEM_CHANGERS=infinite).
	itemChangers bool
	antiCheat    cheat.Guard
	home         Home
	raceHost     RaceHost

	// verifySlots bounds the equipment checks in flight (a semaphore).
	verifySlots chan struct{}

	mu      sync.Mutex
	rooms   map[string]*room
	order   []*room // creation order, like the Java LinkedHashMap
	clients map[string]*Client
	pending map[*Client]pendingHello // hellos claiming presence
	closed  bool
	// A non-nil map means one timer is scheduled for all single-player waits.
	soloDeadlines map[string]int64
	// handoffs (RaceHost) maps the handed-off rooms to their IDs; claiming
	// holds the claims in flight.
	handoffs map[string]string
	claiming map[string]*claimCall
}

// pendingHello is what a hello still claiming presence reserves on the
// node: its folded name and its account.
type pendingHello struct {
	folded    string
	accountID string
}

var (
	resourceVersions = []string{"p3528", "p3543", "p3553"}
	randomTrackCodes = []int{0, 3, 4, 5, 6, 7, 8, 30, 40}
	awardMotions     = []int{3, 4, 5, 12}
	finishPoints     = []int{10, 8, 6, 4, 2, 1, 0, 0}
)

// New returns an empty lobby.
func New(opts Options) *Lobby {
	l := &Lobby{
		nodeID:       opts.NodeID,
		tierRating:   opts.TierRating,
		clock:        opts.Clock,
		wall:         opts.WallClock,
		presence:     opts.Presence,
		claimAccount: opts.ClaimAccount,
		tickets:      opts.Tickets,
		recorder:     opts.Recorder,
		ownership:    opts.Ownership,
		allowGuests:  opts.AllowGuests,
		maxPlayers:   opts.MaxPlayers,
		maxRooms:     opts.MaxRooms,
		busy:         opts.Busy,
		rates:        opts.Rates,
		raceBonus:    opts.RaceBonus,
		trackEnabled: opts.TrackEnabled,
		log:          opts.Logger,
		items:        opts.ItemMode,
		customItem:   opts.CustomItemTrack,
		itemRandom:   opts.ItemRandom,
		itemTests:    opts.ItemTestGrants,
		itemChangers: opts.ItemChangersInfinite,
		antiCheat:    opts.AntiCheat,
		home:         opts.Home,
		raceHost:     opts.RaceHost,
		handoffs:     map[string]string{},
		claiming:     map[string]*claimCall{},
		verifySlots:  make(chan struct{}, maxConcurrentVerifies),
		rooms:        map[string]*room{},
		clients:      map[string]*Client{},
		pending:      map[*Client]pendingHello{},
	}
	if l.clock == nil {
		l.clock = SystemClock()
	}
	if l.wall == nil {
		l.wall = time.Now
	}
	if l.recorder == nil {
		l.recorder = discardRecorder{}
	}
	if l.maxPlayers <= 0 {
		l.maxPlayers = 400
	}
	if l.maxRooms <= 0 {
		l.maxRooms = 200
	}
	if l.log == nil {
		l.log = slog.Default()
	}
	if l.rates == nil {
		l.rates = rewards.DefaultRates
	}
	if l.raceBonus == nil {
		l.raceBonus = func() contract.CurrencyAmounts { return contract.CurrencyAmounts{} }
	}
	if l.items == nil {
		// Item rooms are refused without it; the node's app loads it at
		// startup and fails there instead.
		if data, err := itemmode.Default(); err != nil {
			l.log.Error("item race data unavailable", "error", err)
		} else {
			l.items = data
		}
	}
	if l.itemRandom == nil {
		l.itemRandom = newItemRandom
	}
	return l
}

type discardRecorder struct{}

func (discardRecorder) SaveRules(contract.RoomRulesRequest)    {}
func (discardRecorder) SaveRace(contract.RaceSettlement)       {}
func (discardRecorder) SaveAntiCheat(contract.AntiCheatReport) {}

// Close stops timers from acting; it is called during shutdown.
func (l *Lobby) Close() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.closed = true
}

// Online lists the hello'd players (with the name of the room each is in
// and the account each claimed) and the room count for the heartbeat.
func (l *Lobby) Online() ([]contract.OnlinePlayer, int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	players := make([]contract.OnlinePlayer, 0, len(l.clients))
	for _, c := range l.clients {
		player := contract.OnlinePlayer{PlayerID: c.playerID, Name: c.name, AccountID: c.accountID,
			Lobby: c.lobbyHeld, Device: c.onlineDevice}
		if r := l.rooms[c.roomID]; r != nil {
			player.Room = r.name
			if r.away != nil && r.away.node.Name != "" {
				player.Room = truncateRunes(r.name+"（比赛中："+r.away.node.Name+"）", 64)
			}
		} else if line := c.CityLine(); line != 0 {
			player.Room = cityRoom(line)
		}
		players = append(players, player)
	}
	slices.SortFunc(players, func(a, b contract.OnlinePlayer) int { return cmp.Compare(a.Name, b.Name) })
	return players, len(l.rooms)
}

// Counts reports the hello'd players and the rooms (healthz).
func (l *Lobby) Counts() (players, rooms int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.clients), len(l.rooms)
}

// Racing reports the rooms whose race is under way: loading, counting down
// or racing (the heartbeat's stats).
func (l *Lobby) Racing() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	racing := 0
	for _, r := range l.rooms {
		if r.phase == "loading" || r.phase == "countdown" || r.phase == "racing" {
			racing++
		}
	}
	return racing
}

// Admitted reports whether c has completed hello.
func (l *Lobby) Admitted(c *Client) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return c.playerID != "" && l.clients[c.playerID] == c
}

// Handle runs one command for c (the Java LobbyService.handle). Rejections
// are *apierr.Error; any other error is an internal failure. The commands of
// one client must not run concurrently (each connection has one reader).
//
// Commands that bring or race with an account's equipment (create, join,
// equipment, ready, start) need the data service to confirm it is owned.
// The command first runs under the lobby lock; when it reaches the point
// where Java applies the equipment without a fresh answer, it stops before
// changing anything, the call runs on this goroutine without the lock, and
// the command runs again (runVerified).
func (l *Lobby) Handle(ctx context.Context, c *Client, in Request) (Reply, error) {
	l.mu.Lock()
	typ, err := in.text("type", 1, 40)
	if err == nil && typ != "hello" && c.playerID == "" {
		err = fail(http.StatusBadRequest, "HELLO_REQUIRED")
	}
	if c.playerID != "" && l.clients[c.playerID] != c {
		err = fail(http.StatusUnauthorized, "SESSION_REPLACED")
	}
	if c.kicked {
		err = errCheatDetected()
	}
	if err != nil || typ == "hello" {
		l.mu.Unlock()
		if err != nil {
			return Reply{}, err
		}
		return l.hello(ctx, c, in)
	}
	if typ == "tier-join" {
		return l.joinTier(ctx, c, in)
	}
	if c.tier != nil && (typ == "create" || typ == "join" || typ == "city-host") {
		l.mu.Unlock()
		return Reply{}, fail(http.StatusConflict, "TIER_WAITING")
	}
	if typ == "city-host" && l.home != nil {
		l.mu.Unlock()
		return l.cityHost(ctx, c)
	}
	defer l.mu.Unlock()
	body, err := l.runVerified(ctx, c, func(check *ownershipCheck) (obj, error) {
		return l.dispatch(c, typ, in, check)
	})
	if err != nil {
		return Reply{}, err
	}
	return Reply{body: body}, nil
}

func (l *Lobby) dispatch(c *Client, typ string, in Request, check *ownershipCheck) (obj, error) {
	switch typ {
	case "tier-cancel":
		return l.tierCancel(c), nil
	case "tier-status":
		return l.tierStatus(c), nil
	case "clock":
		return l.clockCommand(in)
	case "list-ordinary", "list-gameplay":
		return l.list(typ, in)
	case "create":
		return l.create(c, in, check)
	case "join":
		return l.join(c, in, check)
	case "leave":
		return l.leave(c, in)
	case "get-room-settings":
		return l.getSettings(c, in)
	case "chat":
		return l.chat(c, in, false)
	case "race-chat":
		return l.chat(c, in, true)
	case "ready", "team", "track", "random-track", "slot", "kick",
		"kick-vote", "transfer-host", "equipment", "changing", "room-settings",
		"random-team":
		return l.mutate(c, typ, in, check)
	case "start":
		return l.start(c, in, check)
	case "loaded":
		return l.loaded(c, in)
	case "load-failed":
		return l.loadFailed(c, in)
	case "finish":
		return l.finish(c, in)
	case "return-room":
		return l.returnRoom(c, in)
	case "giant-state":
		return l.giantState(c, in)
	case "brave-collision":
		return l.braveCollision(c, in)
	case "deathmatch-contact":
		return l.deathmatchContact(c, in)
	case "deathmatch-fall":
		return l.deathmatchFallHint(c, in)
	case "team-charge":
		return l.teamCharge(c, in)
	case "award-motion":
		return l.awardMotion(c, in)
	case "item":
		return l.itemCommand(c, in)
	case "node-latency":
		if l.home != nil {
			return l.nodeLatency(c, in)
		}
		return nil, fail(http.StatusBadRequest, "UNSUPPORTED_COMMAND")
	default:
		return nil, fail(http.StatusBadRequest, "UNSUPPORTED_COMMAND")
	}
}

// Disconnect releases the connection's room and live name (Java disconnect).
func (l *Lobby) Disconnect(c *Client) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.disconnect(c)
}

// disconnect removes the seat synchronously. A late socket cleanup after
// replacement must never remove another player's seat or release it twice.
func (l *Lobby) disconnect(c *Client) {
	if c.playerID == "" || l.clients[c.playerID] != c {
		return
	}
	l.removeTier(c, "")
	delete(l.clients, c.playerID)
	if c.roomID != "" {
		l.leaveInternal(c, nil)
	}
	if !c.lobbyHeld {
		l.presence.Release(contract.PresenceReleaseRequest{
			NodeID: l.nodeID, PlayerID: c.playerID, Name: c.name, AccountID: c.accountID})
	}
}

// ReplaceAccount ends a previous login immediately, even if its socket
// is unresponsive. The data service first marks its old Redis claims.
func (l *Lobby) ReplaceAccount(accountID string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.replaceAccount(accountID)
}

func (l *Lobby) accountClient(accountID string) *Client {
	if accountID != "" {
		for _, c := range l.clients {
			if c.accountID == accountID {
				return c
			}
		}
	}
	return nil
}

func (l *Lobby) replaceAccount(accountID string) bool {
	old := l.accountClient(accountID)
	if old == nil {
		return false
	}
	old.Close(ConflictCloseCode, ConflictCloseReason)
	l.disconnect(old)
	return true
}

// Close code and reason of a session whose nickname claim another node took
// over (heartbeat conflicts): 1008 policy violation.
const (
	ConflictCloseCode   = 1008
	ConflictCloseReason = "nickname taken elsewhere"
)

// Evict closes the sessions of playerIDs, which the data service reports as
// holding a nickname claim that another node now owns (HeartbeatResponse
// Conflicts). Each connection then disconnects normally, which releases its
// room seat like any disconnect; its name release is a no-op at the data
// service because the claim is someone else's. Unknown IDs are ignored. It
// returns how many sessions were asked to close.
func (l *Lobby) Evict(playerIDs []string) int {
	l.mu.Lock()
	defer l.mu.Unlock()
	evicted := 0
	for _, id := range playerIDs {
		c := l.clients[id]
		if c == nil {
			continue
		}
		closer, ok := c.sink.(Closer)
		if !ok {
			l.log.Warn("cannot close a conflicting session", "player", id)
			continue
		}
		closer.Close(ConflictCloseCode, ConflictCloseReason)
		evicted++
	}
	return evicted
}

// admitted is a hello that passed every local check and waits for the
// cluster-wide nickname claim.
type admitted struct {
	loginNonce string // only a global lobby account claim can replace a seat
	gm         bool
	playerID   string
	name       string
	accountID  string
	guest      bool
	version    string
	equipment  json.RawMessage
	initial    *string
	device     string
	// lobbyHeld: a global lobby ticket (handoff.go); use is its
	// ticket.UseRace or ticket.UseCity, handoff the room a race ticket names.
	lobbyHeld bool
	use       string
	handoff   string
}

// hello admits a connection. The checks run under the lock and reserve the
// name and account locally; the data service calls (equipment ownership,
// then the nickname and account claim) run without the lock.
func (l *Lobby) hello(ctx context.Context, c *Client, in Request) (Reply, error) {
	l.mu.Lock()
	ad, err := l.admit(c, in)
	if err == nil {
		l.pending[c] = pendingHello{folded: names.Fold(ad.name), accountID: ad.accountID}
		// Refused like create/join/equipment, so the client learns that its
		// gear is not owned (an expired rental): the browser re-reads the
		// inventory, falls back to its starter gear and says hello again.
		// A racer from the global lobby races with the gear the lobby checked.
		if ad.use != ticket.UseRace {
			_, err = l.runVerified(ctx, c, func(check *ownershipCheck) (obj, error) {
				return nil, l.owns(check, c, ad.accountID, ad.equipment)
			})
		}
		if err != nil {
			delete(l.pending, c)
		}
	}
	l.mu.Unlock()
	if err != nil {
		return Reply{}, err
	}

	// The global lobby holds a lobby ticket's name and account; a race
	// ticket's room comes from it.
	var claimErr error
	switch {
	case ad.use == ticket.UseRace:
		claimErr = l.ensureHandoff(ctx, ad.handoff)
	case !ad.lobbyHeld:
		req := contract.PresenceClaimRequest{NodeID: l.nodeID, PlayerID: ad.playerID,
			Name: ad.name, Guest: ad.guest, AccountID: ad.accountID}
		if ad.loginNonce != "" {
			var unlock func()
			unlock, claimErr = l.claimAccount(ctx, req, ad.loginNonce)
			defer unlock()
		} else {
			claimErr = l.presence.Claim(ctx, req)
		}
	}

	l.mu.Lock()
	defer l.mu.Unlock()
	defer delete(l.pending, c)
	if claimErr != nil {
		if rejected, ok := apierr.As(claimErr); ok {
			return Reply{}, rejected
		}
		l.log.Warn("presence claim failed", "error", claimErr)
		return Reply{}, fail(http.StatusServiceUnavailable, "DATA_SERVICE_UNAVAILABLE")
	}
	if l.closed {
		if !ad.lobbyHeld {
			l.presence.Release(contract.PresenceReleaseRequest{
				NodeID: l.nodeID, PlayerID: ad.playerID, Name: ad.name, AccountID: ad.accountID})
		}
		return Reply{}, fail(http.StatusServiceUnavailable, "SERVER_SHUTTING_DOWN")
	}
	if l.clients[ad.playerID] != nil {
		// A second session of the same lobby player.
		return Reply{}, fail(http.StatusConflict, "ACCOUNT_ONLINE")
	}
	if ad.lobbyHeld && ad.accountID != "" {
		if err := l.checkNodeReplacement(ctx, ad); err != nil {
			return Reply{}, err
		}
	}
	c.playerID = ad.playerID
	c.name = ad.name
	c.folded = names.Fold(ad.name)
	c.accountID = ad.accountID
	c.gm = ad.gm
	c.resourceVersion = ad.version
	c.equipment = ad.equipment
	c.initial = ad.initial
	c.device = ad.device
	c.lobbyHeld = ad.lobbyHeld
	var then []byte
	if ad.use == ticket.UseRace {
		snapshot, err := l.attachRacer(c, ad.handoff)
		if err != nil {
			c.playerID = ""
			return Reply{}, err
		}
		then = snapshot
	}
	// An unknown or malformed hint never prevents joining.
	if raw, ok := in.get("device"); ok {
		if device, _ := decodeString(raw); device == contract.DeviceMobile || device == contract.DeviceDesktop {
			c.onlineDevice = device
		}
	}
	if ad.loginNonce != "" || ad.lobbyHeld && !ad.guest {
		l.replaceAccount(ad.accountID)
	}
	l.clients[c.playerID] = c
	return Reply{body: obj{
		{"type", "welcome"},
		{"playerId", c.playerID},
		{"protocolVersion", contract.ProtocolVersion},
		{"ruleset", contract.Ruleset},
		{"capabilities", []string{}},
	}, then: then}, nil
}

func (l *Lobby) admit(c *Client, in Request) (admitted, error) {
	var ad admitted
	if c.playerID != "" {
		return ad, fail(http.StatusBadRequest, "ALREADY_CONNECTED")
	}
	protocol, err := in.integer("protocolVersion", 0, 1000)
	if err != nil {
		return ad, err
	}
	if protocol != contract.ProtocolVersion {
		return ad, fail(http.StatusBadRequest, "PROTOCOL_MISMATCH")
	}
	ruleset, err := in.text("ruleset", 1, 40)
	if err != nil {
		return ad, err
	}
	if ruleset != contract.Ruleset {
		return ad, fail(http.StatusBadRequest, "PROTOCOL_MISMATCH")
	}
	version, err := in.text("resourceVersion", 1, 20)
	if err != nil {
		return ad, err
	}
	if !slices.Contains(resourceVersions, version) {
		return ad, fail(http.StatusBadRequest, "RESOURCE_VERSION_UNSUPPORTED")
	}
	supplied, err := in.text("name", 1, 18)
	if err != nil {
		return ad, err
	}
	// A replacement consumes no extra seat, even when the lobby is full.
	full := len(l.clients)+len(l.pending) >= l.maxPlayers
	if full && l.claimAccount == nil && l.raceHost == nil {
		return ad, fail(http.StatusServiceUnavailable, "SERVER_FULL")
	}
	if l.busy != nil && l.busy() {
		return ad, fail(http.StatusServiceUnavailable, "SERVER_BUSY")
	}
	token, err := ticketField(in)
	if err != nil {
		return ad, err
	}
	claims, err := l.tickets.Admit(token)
	if err != nil {
		return ad, err
	}
	if full && (claims.Guest || (l.claimAccount == nil && !lobbyTicket(claims)) || !l.accountOnline(claims.AccountID)) {
		return ad, fail(http.StatusServiceUnavailable, "SERVER_FULL")
	}
	if lobbyTicket(claims) {
		// From the global lobby: it checked the account and holds the name.
		if l.raceHost == nil || !playerIDPattern.MatchString(claims.PlayerID) ||
			(claims.Use != ticket.UseRace && claims.Use != ticket.UseCity) ||
			(claims.Use == ticket.UseRace && claims.Handoff == "") || claims.Nickname == "" {
			return ad, fail(http.StatusUnauthorized, "TICKET_INVALID")
		}
		ad.lobbyHeld, ad.use, ad.handoff = true, claims.Use, claims.Handoff
		ad.guest, ad.name, ad.accountID = claims.Guest, claims.Nickname, claims.AccountID
		ad.gm = !claims.Guest && claims.GM
		if ad.guest && ad.accountID != "" {
			return ad, fail(http.StatusUnauthorized, "TICKET_INVALID")
		}
		if l.nameTaken(ad.name, ad.accountID) || l.clients[claims.PlayerID] != nil {
			return ad, fail(http.StatusConflict, "ACCOUNT_ONLINE")
		}
		if raw, present := in.get("equipment"); validEquipment(raw, present) {
			ad.equipment = compactJSON(raw)
		}
		if ad.initial, err = in.optionalText("initial", 64); err != nil {
			return ad, err
		}
		ad.device = helloDevice(in)
		ad.playerID, ad.version = claims.PlayerID, version
		return ad, nil
	}
	if claims.Guest && !l.allowGuests {
		return ad, fail(http.StatusUnauthorized, "LOGIN_REQUIRED")
	}
	ad.guest = claims.Guest
	ad.name = supplied
	if claims.Guest {
		if !validGuestName(supplied) {
			return ad, fail(http.StatusBadRequest, "INVALID_GUEST_NAME")
		}
	} else {
		ad.name = claims.Nickname
		ad.accountID = claims.AccountID
		ad.gm = claims.GM
	}
	var replacing string
	if l.claimAccount != nil && ad.accountID != "" && !ad.guest {
		replacing, ad.loginNonce = ad.accountID, claims.Nonce
	}
	if l.nameTaken(ad.name, replacing) {
		return ad, fail(http.StatusConflict, "NICKNAME_TAKEN")
	}
	// Not in Java: one session per account. Nicknames alone do not ensure
	// it (an account renamed while connected could say hello again), and
	// two seats of one account would race and be rewarded twice. The data
	// service enforces the same cluster-wide (PresenceClaimRequest.AccountID).
	if replacing == "" && ad.accountID != "" && l.accountOnline(ad.accountID) {
		return ad, fail(http.StatusConflict, "ACCOUNT_ONLINE")
	}
	if raw, present := in.get("equipment"); validEquipment(raw, present) {
		ad.equipment = compactJSON(raw)
	}
	if ad.initial, err = in.optionalText("initial", 64); err != nil {
		return ad, err
	}
	ad.device = helloDevice(in)
	ad.playerID = newUUID()
	ad.version = version
	return ad, nil
}

// helloDevice reads the hello's optional "device" (not in Java). Only
// contract.DeviceMobile means something; anything else is ignored, so a
// later client's values do not lock it out.
func helloDevice(in Request) string {
	raw, _ := in.get("device")
	if device, _ := decodeString(raw); device == contract.DeviceMobile {
		return device
	}
	return ""
}

// ticketField reads the hello ticket: missing or null is TICKET_REQUIRED,
// any other non-string is TICKET_INVALID.
func ticketField(in Request) (string, error) {
	raw, ok := in.get("ticket")
	if !ok || kindOf(raw) == kindNull {
		return "", fail(http.StatusUnauthorized, "TICKET_REQUIRED")
	}
	token, isText := decodeString(raw)
	if !isText {
		return "", fail(http.StatusUnauthorized, "TICKET_INVALID")
	}
	return token, nil
}

// nameTaken excludes only the signed account eligible for re-entry.
// It is the Java equalsIgnoreCase scan over live names, including
// names reserved by hellos still claiming presence. names.Fold is that rule
// (strings.EqualFold is not: it keeps İ and ı apart from I and i).
func (l *Lobby) nameTaken(name, replacing string) bool {
	folded := names.Fold(name)
	for _, other := range l.clients {
		if other.folded == folded && (replacing == "" || other.accountID != replacing) {
			return true
		}
	}
	for _, reserved := range l.pending {
		if reserved.folded == folded && (replacing == "" || reserved.accountID != replacing) {
			return true
		}
	}
	return false
}

// accountOnline reports whether a live session, or a hello still claiming
// presence, belongs to accountID.
func (l *Lobby) accountOnline(accountID string) bool {
	if l.accountClient(accountID) != nil {
		return true
	}
	for _, reserved := range l.pending {
		if reserved.accountID == accountID {
			return true
		}
	}
	return false
}

// validGuestName mirrors Accounts.validName(name, 18).
func validGuestName(name string) bool {
	if name == "" || javaIsBlank(name) || name[0] <= ' ' || name[len(name)-1] <= ' ' ||
		len([]rune(name)) > 18 {
		return false
	}
	for _, r := range name {
		if isISOControl(r) || r == '<' || r == '>' {
			return false
		}
	}
	return true
}

func (l *Lobby) clockCommand(in Request) (obj, error) {
	tick, ok := in.number("clientTick")
	if !ok || tick < 0 || math.IsInf(tick, 0) || math.IsNaN(tick) {
		return nil, fail(http.StatusBadRequest, "INVALID_CLOCK")
	}
	return obj{{"type", "clock"}, {"clientTick", jdouble(tick)}, {"serverTick", l.clock.Now()}}, nil
}

func (l *Lobby) list(typ string, in Request) (obj, error) {
	page, err := in.integer("page", 0, 100_000)
	if err != nil {
		return nil, err
	}
	gameplay := "ordinary"
	if typ != "list-ordinary" {
		if gameplay, err = in.text("gameplay", 1, 20); err != nil {
			return nil, err
		}
	}
	// The room list filters apply to the full catalogue, before paging.
	// Older clients omit both fields and still see every room in their mode.
	channel, err := in.optionalText("channelName", 40)
	if err != nil {
		return nil, err
	}
	privacy, err := in.optionalText("privacy", 7)
	if err != nil {
		return nil, err
	}
	if privacy != nil && *privacy != "open" && *privacy != "locked" {
		return nil, invalid("privacy")
	}
	var open, full, gaming []*room
	for _, r := range l.order {
		if r.gameplay != gameplay || competition.IsTier(gameplay) || (channel != nil && *channel != r.channelName) {
			continue
		}
		if privacy != nil && (*privacy == "locked") != (r.password != "") {
			continue
		}
		// Preserve creation order within each group, even for full rooms in a race.
		switch {
		case r.gaming():
			gaming = append(gaming, r)
		case len(r.members) >= r.capacity:
			full = append(full, r)
		default:
			open = append(open, r)
		}
	}
	const pageSize = 10
	rooms := make([]obj, 0, pageSize)
	total := 0
	for _, group := range [][]*room{open, full, gaming} {
		offset := max(0, page*pageSize-total)
		total += len(group)
		for i := offset; i < len(group) && len(rooms) < pageSize; i++ {
			rooms = append(rooms, group[i].summary())
		}
	}
	return obj{{"type", "rooms"}, {"page", page}, {"total", total}, {"rooms", rooms}}, nil
}

func (l *Lobby) create(c *Client, in Request, check *ownershipCheck) (obj, error) {
	if c.roomID != "" {
		return nil, fail(http.StatusBadRequest, "ALREADY_IN_ROOM")
	}
	if c.CityLine() != 0 {
		return nil, errInCity()
	}
	channel, err := in.text("channelName", 1, 40)
	if err != nil {
		return nil, err
	}
	var mode string
	switch channel {
	case competition.RotationChannel, competition.FlagTeam:
		value, err := in.text("gameplay", 1, 20)
		if err != nil {
			return nil, err
		}
		special := competition.Special(value)
		if special == nil || channel != special.Channel {
			return nil, fail(http.StatusBadRequest, "INVALID_CHANNEL")
		}
		mode = "individual"
		if special.Team {
			mode = "team"
		}
		if !special.Open(l.wall().UnixMilli()) {
			return nil, rotationClosed()
		}
	case "speedIndiCombine", "speedIndiInfinit", "itemIndiCombine", "bokbulbokSpeedIndi", "bokbulbokItemNewItemIndi":
		mode = "individual"
	case "speedTeamCombine", "speedTeamInfinit", "itemTeamCombine":
		mode = "team"
	default:
		return nil, fail(http.StatusBadRequest, "INVALID_CHANNEL")
	}
	speed := 7
	if strings.HasSuffix(channel, "Infinit") {
		speed = 4
	}
	requestedMode, err := in.text("mode", 1, 20)
	if err != nil {
		return nil, err
	}
	if requestedMode != mode {
		return nil, fail(http.StatusBadRequest, "INVALID_CHANNEL")
	}
	requestedSpeed, err := in.integer("speed", 4, 7)
	if err != nil {
		return nil, err
	}
	if requestedSpeed != speed {
		return nil, fail(http.StatusBadRequest, "INVALID_CHANNEL")
	}
	speedVersion, err := in.text("speedVersion", 1, 10)
	if err != nil {
		return nil, err
	}
	if speedVersion != "国服" {
		return nil, fail(http.StatusBadRequest, "INVALID_CHANNEL")
	}
	gameplay := "ordinary"
	if value, err := in.optionalText("gameplay", 20); err != nil {
		return nil, err
	} else if value != nil {
		gameplay = *value
	}
	name, err := in.text("name", 1, 18)
	if err != nil {
		return nil, err
	}
	capacity, err := in.integer("capacity", 2, brawl.Slots)
	if err != nil {
		return nil, err
	}
	if mode == "team" && capacity%2 != 0 {
		return nil, fail(http.StatusBadRequest, "INVALID_CAPACITY")
	}
	if err := validateCreation(gameplay, channel, c.resourceVersion, capacity); err != nil {
		return nil, err
	}
	if p := competition.RP(gameplay); p != nil && !p.Open(l.wall().UnixMilli()) {
		return nil, fail(http.StatusConflict, "RP_CLOSED")
	}
	if itemGameplay(gameplay) && l.items == nil {
		return nil, fail(http.StatusBadRequest, "INVALID_GAMEPLAY")
	}
	password := ""
	if value, err := in.optionalText("password", 12); err != nil {
		return nil, err
	} else if value != nil {
		password = *value
	}
	if len(l.rooms) >= l.maxRooms {
		return nil, fail(http.StatusServiceUnavailable, "ROOM_LIMIT_REACHED")
	}
	equipment := appliedEquipment(c, in)
	if err := l.owns(check, c, c.accountID, equipment); err != nil {
		return nil, err
	}
	c.equipment = equipment
	r := newRoom(newUUID(), name, password, mode, channel, gameplay,
		c.resourceVersion, capacity, speed, c.playerID)
	initializeTrack(r)
	l.initializeItemTrack(r)
	team := 0
	if mode == "team" {
		team = 1
	}
	r.members = append(r.members, &member{playerID: c.playerID, name: c.name,
		accountID: c.accountID, gm: c.gm, slot: 0, team: team, equipment: c.equipment, initial: c.initial, device: c.device})
	l.rooms[r.id] = r
	l.order = append(l.order, r)
	c.roomID = r.id
	l.updateSoloWait(r)
	l.saveRules(r)
	return roomReply(r), nil
}

// allowDirectJoin is shared by invitations and the ordinary join command.
func (l *Lobby) allowDirectJoin(r *room) error {
	if competition.IsTier(r.gameplay) {
		return fail(http.StatusForbidden, "TIER_MATCH_ONLY")
	}
	if p := competition.Special(r.gameplay); p != nil && !p.Open(l.wall().UnixMilli()) {
		return rotationClosed()
	}
	if r.away != nil {
		// Its members race on a game node; it opens again when they are back.
		return errRoomRacing()
	}
	return nil
}

// joinSeat returns a negative slot if no seat is available, including
// when the host has closed the remaining slots.
func (r *room) joinSeat() (team, slot int) {
	if len(r.members) >= r.capacity {
		return 0, -1
	}
	if r.mode == "team" {
		team = preferredTeam(r)
	}
	return team, availableSlot(r, team)
}

func (l *Lobby) join(c *Client, in Request, check *ownershipCheck) (obj, error) {
	if c.roomID != "" {
		return nil, fail(http.StatusBadRequest, "ALREADY_IN_ROOM")
	}
	if c.CityLine() != 0 {
		return nil, errInCity()
	}
	id, err := in.text("roomId", 1, 64)
	if err != nil {
		return nil, err
	}
	if in.has("invitedBy") {
		from, err := in.text("invitedBy", 1, 64)
		if err != nil {
			return nil, err
		}
		if !l.hasRoomInvite(id, from, c.accountID) {
			return nil, fail(http.StatusConflict, "INVITE_EXPIRED")
		}
	}
	r, err := l.requireRoom(id)
	if err != nil {
		return nil, err
	}
	if err := l.allowDirectJoin(r); err != nil {
		return nil, err
	}
	// A racing room with space can be joined; the newcomer is not in the
	// frozen roster and waits in the room until the race closes.
	if r.resourceVersion != c.resourceVersion {
		return nil, fail(http.StatusBadRequest, "RESOURCE_VERSION_MISMATCH")
	}
	password, err := in.optionalText("password", 12)
	if err != nil {
		return nil, err
	}
	supplied := ""
	if password != nil {
		supplied = *password
	}
	if r.password != supplied {
		return nil, fail(http.StatusForbidden, "INVALID_PASSWORD")
	}
	team, slot := r.joinSeat()
	if slot < 0 {
		return nil, fail(http.StatusBadRequest, "ROOM_FULL")
	}
	equipment := appliedEquipment(c, in)
	if err := l.owns(check, c, c.accountID, equipment); err != nil {
		return nil, err
	}
	for _, m := range r.members {
		delete(m.invites, c.accountID)
	}
	c.equipment = equipment
	r.members = append(r.members, &member{playerID: c.playerID, name: c.name,
		accountID: c.accountID, gm: c.gm, slot: slot, team: team, equipment: c.equipment, initial: c.initial, device: c.device})
	c.roomID = r.id
	r.revision++
	l.broadcastRoom(r, c)
	return roomReply(r), nil
}

func (l *Lobby) leave(c *Client, in Request) (obj, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	l.leaveInternal(c, r)
	return obj{{"type", "left"}, {"roomId", r.id}}, nil
}

func (l *Lobby) leaveInternal(c *Client, existing *room) {
	r := existing
	if r == nil {
		r = l.rooms[c.roomID]
	}
	c.roomID = ""
	if r == nil {
		return
	}
	r.removeMember(c.playerID)
	r.kickVote = nil
	if len(r.members) == 0 {
		l.removeRoom(r)
		return
	}
	if r.hostID == c.playerID {
		r.hostID = r.members[0].playerID
	}
	// Not in Java (which cancelled the race, MEMBER_LEFT): a racer leaving
	// before the race finishes drops out alone; a late joiner leaving does
	// not touch the race.
	if r.race != nil && r.race.inRoster(c.playerID) &&
		(r.phase == "loading" || r.phase == "countdown" || r.phase == "racing") {
		l.racerLeft(r, c.playerID)
		return
	}
	if r.phase == "finished" && r.race != nil {
		r.race.returnedIDs = removeFirst(r.race.returnedIDs, c.playerID)
		closeRaceWhenReturned(r)
	}
	r.revision++
	l.broadcastRoom(r, nil)
}

// racerLeft keeps a race going for the racers still in the room when one
// leaves it before it finishes. The leaver stays in the frozen roster (and
// in race.results as unfinished when it had loaded) but earns no reward
// unless it had already finished, is out of the race even if it rejoins the
// room, and is no longer waited for: the countdown starts once everyone
// else has loaded, and the race finalizes once everyone else has finished.
// The race is cancelled (MEMBER_LEFT) only when it cannot go on: a loading
// race that cannot start (continueLoading), or a race that has no racer
// left before anyone finished.
func (l *Lobby) racerLeft(r *room, playerID string) {
	rc := r.race
	rc.markOut(playerID)
	switch {
	case rc.flag != nil && r.phase == "racing":
		if !flagTeamsRemain(r) {
			l.finishFlag(r, "left", l.clock.Now())
			l.closeAbandonedRace(r)
			return
		}
		if rc.flag.Holder == playerID {
			rc.flag.release(l.clock.Now(), false)
		}
	case (r.gameplay == "deathmatch" || competition.IsTier(r.gameplay) || competition.IsDuo(r.gameplay) || rc.flag != nil && !flagTeamsRemain(r)) && r.phase == "countdown":
		cancelBraveRace(r, "MEMBER_LEFT")
	case r.gameplay == "deathmatch" && r.phase == "racing":
		rc.deathmatch.removePlayer(playerID)
		if deathmatchTeamGone(r) {
			l.endDeathmatch(r, "team-left", l.clock.Now())
			l.closeAbandonedRace(r)
			return
		}
	case r.gameplay == "brave" && r.phase == "countdown" && !braveCanStart(r):
		cancelBraveRace(r, "MEMBER_LEFT")
	case r.gameplay == "brave" && r.phase == "racing" && braveTeamGone(r):
		if len(rc.finishes) > 0 {
			l.finalizeRace(r.id, rc.id)
			l.closeAbandonedRace(r)
			return
		}
		cancelBraveRace(r, "MEMBER_LEFT")
	case r.gameplay == "roadblock" && playerID == rc.roadblockRunner && r.phase != "loading":
		l.endRoadblock(r, "runner-left", max(l.clock.Now(), *rc.startAt))
		l.closeAbandonedRace(r)
		return
	case r.phase == "racing" && len(rc.finishes) > 0 && r.gameplay != "roadblock" && allFinished(r):
		l.finalizeRace(r.id, rc.id)
		l.closeAbandonedRace(r)
		return
	case r.phase == "loading":
		l.continueLoading(r, "MEMBER_LEFT")
	case len(racers(r)) == 0:
		if r.phase != "racing" {
			r.raceError = "MEMBER_LEFT"
		}
		r.phase = "open"
		r.race.endCheat()
		r.race = nil
	}
	r.revision++
	l.broadcastRoom(r, nil)
}

// continueLoading goes on with a loading race after racers dropped out of
// it: the countdown starts once the racers still in it have all loaded. The
// race is cancelled with reason when it can no longer start: no racer is
// left, a roadblock race lost its runner or can no longer load five, or a
// brave race no longer has two equal teams of at least two racers.
func (l *Lobby) continueLoading(r *room, reason string) {
	rc := r.race
	if (competition.IsDuo(r.gameplay) && !duoRosterPresent(r)) || (rc.flag != nil && !flagTeamsRemain(r)) || len(racers(r)) == 0 || ((r.gameplay == "deathmatch" || competition.IsTier(r.gameplay)) && len(racers(r)) != 8) || (r.gameplay == "brave" && !braveCanStart(r)) || (r.gameplay == "roadblock" &&
		(rc.isOut(rc.roadblockRunner) || loadableRacers(r) < 5)) {
		r.phase = "open"
		r.race.endCheat()
		r.race = nil
		r.raceError = reason
		return
	}
	l.startCountdownWhenLoaded(r)
}

// closeAbandonedRace reopens a race that just ended with no racer left in
// the room, so the late joiners there need not wait for returns that will
// never come.
func (l *Lobby) closeAbandonedRace(r *room) {
	if r.race == nil || r.phase != "finished" || len(racers(r)) > 0 {
		return
	}
	closeRaceWhenReturned(r)
	r.revision++
	l.broadcastRoom(r, nil)
}

// loadableRacers is how many racers a loading race can still have loaded:
// those who loaded (even if they left since) and those still in the room.
func loadableRacers(r *room) int {
	n := len(r.race.loadedIDs)
	for _, id := range racers(r) {
		if !r.race.isLoaded(id) {
			n++
		}
	}
	return n
}

// allFinished reports whether every racer still in the room has finished.
func allFinished(r *room) bool {
	for _, id := range racers(r) {
		if !r.race.hasFinished(id) {
			return false
		}
	}
	return true
}

func (l *Lobby) removeRoom(r *room) {
	r.race.endCheat()
	delete(l.soloDeadlines, r.id)
	delete(l.rooms, r.id)
	if i := slices.Index(l.order, r); i >= 0 {
		l.order = slices.Delete(l.order, i, i+1)
	}
	if r.handoffID != "" {
		// Every racer left: the lobby learns the room is gone.
		l.sendHome(r, true)
	}
}

func (l *Lobby) getSettings(c *Client, in Request) (obj, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	if err := requireHost(r, c); err != nil {
		return nil, err
	}
	return obj{{"type", "room-settings"}, {"roomId", r.id}, {"revision", r.revision},
		{"name", r.name}, {"password", r.password}}, nil
}

func (l *Lobby) mutate(c *Client, typ string, in Request, check *ownershipCheck) (obj, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	if competition.IsTier(r.gameplay) {
		return nil, fail(http.StatusForbidden, "TIER_MATCH_ONLY")
	}
	if p := competition.Special(r.gameplay); p != nil && !p.Open(l.wall().UnixMilli()) {
		return nil, rotationClosed()
	}
	if r.phase != "open" || r.away != nil {
		return nil, fail(http.StatusBadRequest, "ROOM_NOT_OPEN")
	}
	if in.has("revision") {
		revision, err := in.integer("revision", 1, math.MaxInt32)
		if err != nil {
			return nil, err
		}
		if revision != r.revision {
			return nil, fail(http.StatusConflict, "STALE_REVISION")
		}
	}
	m := r.member(c.playerID)
	if err := l.applyMutation(r, m, c, typ, in, check); err != nil {
		return nil, err
	}
	r.revision++
	l.broadcastRoom(r, c)
	return roomReply(r), nil
}

func (l *Lobby) applyMutation(r *room, m *member, c *Client, typ string, in Request, check *ownershipCheck) error {
	switch typ {
	case "ready":
		if r.hostID == c.playerID {
			return fail(http.StatusBadRequest, "HOST_CANNOT_READY")
		}
		ready, err := in.booleanField("ready")
		if err != nil {
			return err
		}
		// Not in Java: a member readies only with equipment still owned (a
		// rental may have expired since it was confirmed).
		if ready {
			if err := l.owns(check, c, m.accountID, m.equipment); err != nil {
				return err
			}
		}
		m.ready = ready
	case "team":
		if r.mode != "team" {
			return fail(http.StatusBadRequest, "TEAM_REQUIRED")
		}
		team, err := in.integer("team", 1, teamCount(r))
		if err != nil {
			return err
		}
		slot := availableSlot(r, team)
		if slot < 0 {
			return fail(http.StatusBadRequest, "TEAM_FULL")
		}
		m.slot = slot
		m.team = team
	case "track":
		if err := requireHost(r, c); err != nil {
			return err
		}
		track, err := in.text("trackId", 1, 64)
		if err != nil {
			return err
		}
		if !identifierPattern.MatchString(track) {
			return fail(http.StatusBadRequest, "INVALID_TRACK")
		}
		if err := l.validateTrack(r, track); err != nil {
			return err
		}
		r.trackID = track
		r.randomTrackCode = nil
		l.saveRules(r)
	case "random-track":
		if err := requireHost(r, c); err != nil {
			return err
		}
		if r.resourceVersion != "p3553" {
			return fail(http.StatusBadRequest, "RESOURCE_VERSION_UNSUPPORTED")
		}
		code, err := in.integer("randomTrackCode", 0, 40)
		if err != nil {
			return err
		}
		if !slices.Contains(randomTrackCodes, code) && !(code == 20 && circuitItem(r.gameplay)) {
			return fail(http.StatusBadRequest, "INVALID_TRACK")
		}
		if err := l.validateRandomTrack(r, code); err != nil {
			return err
		}
		r.trackID = ""
		r.randomTrackCode = &code
		l.saveRules(r)
	case "slot":
		if err := requireHost(r, c); err != nil {
			return err
		}
		slot, err := in.integer("slot", 0, brawl.Slots-1)
		if err != nil {
			return err
		}
		if slot >= maxRoomCapacity && r.gameplay != "brawl" {
			return fail(http.StatusBadRequest, "INVALID_SLOT")
		}
		closed, err := in.booleanField("closed")
		if err != nil {
			return err
		}
		if r.gameplay == "deathmatch" && closed {
			return fail(http.StatusBadRequest, "DEATHMATCH_SLOTS_FIXED")
		}
		if !validSeat(r, slot) {
			return fail(http.StatusBadRequest, "INVALID_SLOT")
		}
		for _, other := range r.members {
			if other.slot == slot {
				return fail(http.StatusBadRequest, "SLOT_OCCUPIED")
			}
		}
		r.closedSlots = removeFirst(r.closedSlots, slot)
		if closed {
			r.closedSlots = append(r.closedSlots, slot)
		}
	case "kick":
		if err := requireHost(r, c); err != nil {
			return err
		}
		target, err := in.text("playerId", 1, 64)
		if err != nil {
			return err
		}
		if target == c.playerID {
			return fail(http.StatusBadRequest, "INVALID_TARGET")
		}
		if r.member(target) == nil {
			return fail(http.StatusBadRequest, "PLAYER_NOT_FOUND")
		}
		if r.kickVote != nil {
			return fail(http.StatusBadRequest, "VOTE_IN_PROGRESS")
		}
		var voters []string
		for _, other := range r.members {
			if other.playerID != target {
				voters = append(voters, other.playerID)
			}
		}
		vote := &kickVote{id: newUUID(), targetID: target, eligibleIDs: voters,
			deadline: l.clock.Now() + 20_000}
		r.kickVote = vote
		vote.yesIDs = append(vote.yesIDs, c.playerID)
		if len(voters) == 1 {
			l.resolveVote(r)
		} else {
			roomID, voteID := r.id, vote.id
			l.schedule(20*time.Second, func() { l.voteTimeout(roomID, voteID) })
		}
	case "kick-vote":
		vote := r.kickVote
		if vote == nil {
			return fail(http.StatusBadRequest, "VOTE_NOT_FOUND")
		}
		voteID, err := in.text("voteId", 1, 64)
		if err != nil {
			return err
		}
		if vote.id != voteID || !slices.Contains(vote.eligibleIDs, c.playerID) ||
			slices.Contains(vote.yesIDs, c.playerID) || slices.Contains(vote.noIDs, c.playerID) {
			return fail(http.StatusBadRequest, "VOTE_NOT_FOUND")
		}
		approve, err := in.booleanField("approve")
		if err != nil {
			return err
		}
		if approve {
			vote.yesIDs = append(vote.yesIDs, c.playerID)
		} else {
			vote.noIDs = append(vote.noIDs, c.playerID)
		}
		l.resolveVote(r)
	case "transfer-host":
		if err := requireHost(r, c); err != nil {
			return err
		}
		if r.kickVote != nil {
			return fail(http.StatusBadRequest, "VOTE_IN_PROGRESS")
		}
		target, err := in.text("playerId", 1, 64)
		if err != nil {
			return err
		}
		if r.member(target) == nil {
			return fail(http.StatusBadRequest, "PLAYER_NOT_FOUND")
		}
		r.hostID = target
	case "equipment":
		raw, present := in.get("equipment")
		if !validEquipment(raw, present) {
			return fail(http.StatusBadRequest, "INVALID_EQUIPMENT")
		}
		equipment := compactJSON(raw)
		if err := l.owns(check, c, c.accountID, equipment); err != nil {
			return err
		}
		m.equipment = equipment
		c.equipment = m.equipment
		m.ready = false
		// Confirming the garage closes it; the client relies on this instead
		// of sending changing=false, so the member must not stay "装备中".
		m.changing = false
	case "changing":
		changing, err := in.booleanField("changing")
		if err != nil {
			return err
		}
		m.changing = changing
	case "room-settings":
		if err := requireHost(r, c); err != nil {
			return err
		}
		name, err := in.text("name", 1, 18)
		if err != nil {
			return err
		}
		// Java assigns the name before validating the password.
		r.name = name
		password, err := in.optionalText("password", 12)
		if err != nil {
			return err
		}
		r.password = ""
		if password != nil {
			r.password = *password
		}
		l.saveRules(r)
	case "random-team":
		// Not in Java: the host switches 隊伍隨機分配 on or off (team rooms).
		if err := requireHost(r, c); err != nil {
			return err
		}
		if r.mode != "team" {
			return fail(http.StatusBadRequest, "TEAM_REQUIRED")
		}
		enabled, err := in.booleanField("enabled")
		if err != nil {
			return err
		}
		r.randomTeam = enabled
		l.saveRules(r)
	default:
		return fail(http.StatusBadRequest, "UNSUPPORTED_COMMAND")
	}
	return nil
}

func (l *Lobby) chat(c *Client, in Request, inRace bool) (obj, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	if inRace {
		if r.race == nil {
			return nil, fail(http.StatusBadRequest, "RACE_NOT_FOUND")
		}
		raceID, err := in.text("raceId", 1, 64)
		if err != nil {
			return nil, err
		}
		if r.race.id != raceID {
			return nil, fail(http.StatusBadRequest, "RACE_NOT_FOUND")
		}
	}
	text, err := in.text("text", 1, 120)
	if err != nil {
		return nil, err
	}
	if javaIsBlank(text) {
		return nil, fail(http.StatusBadRequest, "INVALID_CHAT")
	}
	r.chatSequence++
	message := obj{{"sequence", r.chatSequence}, {"playerId", c.playerID},
		{"name", c.name}, {"text", text}}
	if c.device != "" {
		message = append(message, field{"device", c.device})
	}
	r.chat = append(r.chat, message)
	if len(r.chat) > 32 {
		r.chat = slices.Delete(r.chat, 0, 1)
	}
	typ := "chat"
	if inRace {
		typ = "race-chat"
	}
	event := obj{{"type", typ}, {"roomId", r.id}}
	if inRace {
		event = append(event, field{"raceId", r.race.id})
	}
	event = append(event, field{"message", message})
	l.broadcastPeerEvent(r, c, event)
	return event, nil
}

func (l *Lobby) start(c *Client, in Request, check *ownershipCheck) (obj, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	if err := requireHost(r, c); err != nil {
		return nil, err
	}
	if competition.IsTier(r.gameplay) {
		return nil, fail(http.StatusForbidden, "TIER_MATCH_ONLY")
	}
	if p := competition.Special(r.gameplay); p != nil && !p.Open(l.wall().UnixMilli()) {
		return nil, rotationClosed()
	}
	if r.phase != "open" || r.away != nil {
		return nil, fail(http.StatusBadRequest, "ROOM_NOT_OPEN")
	}
	revision, err := in.integer("revision", 1, math.MaxInt32)
	if err != nil {
		return nil, err
	}
	if revision != r.revision {
		return nil, fail(http.StatusConflict, "STALE_REVISION")
	}
	if p := competition.RP(r.gameplay); p != nil && !p.Open(l.wall().UnixMilli()) {
		return nil, fail(http.StatusConflict, "RP_CLOSED")
	}
	// A 50人乱斗 room races its AI too: one player and an open seat do.
	if len(r.members) < 2 && (r.gameplay != "brawl" || len(openSeats(r)) == 0) {
		return nil, fail(http.StatusBadRequest, "NOT_ENOUGH_PLAYERS")
	}
	if r.gameplay == "roadblock" && len(r.members) < 5 {
		return nil, fail(http.StatusBadRequest, "NOT_ENOUGH_PLAYERS")
	}
	if err := validateBraveStart(r); err != nil {
		return nil, err
	}
	if err := validateDeathmatchStart(r); err != nil {
		return nil, err
	}
	if !duoCanStart(r) {
		return nil, fail(http.StatusBadRequest, "DUO_PAIRS_REQUIRED")
	}
	hasTeam := [5]bool{}
	for _, m := range r.members {
		if m.playerID != r.hostID && !m.ready {
			return nil, fail(http.StatusBadRequest, "PLAYERS_NOT_READY")
		}
	}
	for _, m := range r.members {
		if m.equipment == nil {
			return nil, fail(http.StatusBadRequest, "EQUIPMENT_REQUIRED")
		}
		hasTeam[m.team] = true
	}
	// With 隊伍隨機分配 the deal below fills both teams.
	if r.mode == "team" && !competition.IsDuo(r.gameplay) && !r.randomTeam && (!hasTeam[1] || !hasTeam[2]) {
		return nil, fail(http.StatusBadRequest, "TEAM_REQUIRED")
	}
	// Not in Java: one seat per account (hello already refuses a second
	// session, ACCOUNT_ONLINE), and everyone's equipment still owned.
	accounts := map[string]bool{}
	for _, m := range r.members {
		if m.accountID == "" {
			continue
		}
		if accounts[m.accountID] {
			return nil, fail(http.StatusConflict, "ACCOUNT_ONLINE")
		}
		accounts[m.accountID] = true
	}
	if err := l.membersOwnEquipment(r, check); err != nil {
		return nil, err
	}
	if r.trackID == "" && l.chooseTrack(r) == "" {
		return nil, fail(http.StatusBadRequest, "NO_ENABLED_TRACKS")
	}
	if l.home != nil {
		// The global lobby: the race runs on a game node.
		return l.handOff(c, r, check)
	}
	l.launchRace(r, c, check)
	return roomReply(r), nil
}

// launchRace freezes the race of a room whose start passed every check and
// starts loading it; c (nil for a handed-off room) sent the start.
func (l *Lobby) launchRace(r *room, c *Client, check *ownershipCheck) {
	if !duoCanStart(r) || validateBraveStart(r) != nil || validateDeathmatchStart(r) != nil {
		r.raceError = "HOST_CANCELLED"
		r.revision++
		l.broadcastRoom(r, c)
		return
	}
	loadingWindow := int64(30_000)
	trackID := l.chooseTrack(r)
	if trackID == "" {
		// Settings can change during handoff; never silently fall back to a
		// disabled default or launch a race with an empty resource path.
		r.raceError = "NO_ENABLED_TRACKS"
		r.revision++
		l.broadcastRoom(r, c)
		return
	}
	switch r.gameplay {
	case "roadblock", "giant", "rp", competition.SpeedRP, competition.ItemRP, competition.TierSpeed, competition.TierItem, "lte", "brave", "deathmatch":
		loadingWindow = 90_000
	case "item":
		loadingWindow = itemLoadingWindowMs
	}
	if competition.Special(r.gameplay) != nil {
		loadingWindow = itemLoadingWindowMs
	}
	rc := &race{
		id:         newUUID(),
		tierSeason: r.tierSeason, tierAt: r.tierAt,
		channelName:         r.channelName,
		gameplay:            r.gameplay,
		trackID:             trackID,
		loadingDeadline:     l.clock.Now() + loadingWindow,
		rosterAccounts:      map[string]string{},
		rosterNames:         map[string]string{},
		rosterTeams:         map[string]int{},
		giantStates:         map[string]giantState{},
		progress:            map[string]float64{},
		teamChargeSequences: map[string]int{},
		teamGaugeSequences:  map[int]int{},
		teamGaugeTargets:    map[int]float64{},
		current:             map[string]routeSample{},
		itemSequences:       map[string]int{},
		perfectStart:        map[string]bool{},
		lapTrailed:          map[string]bool{},
	}
	if r.mode == "team" && r.randomTeam {
		dealRandomTeams(r)
		rc.randomTeam = true
	}
	for _, m := range r.members {
		rc.roster = append(rc.roster, m.snapshot())
		rc.rosterIDs = append(rc.rosterIDs, m.playerID)
		rc.startSlots = append(rc.startSlots, m.slot)
		rc.rosterAccounts[m.playerID] = m.accountID
		rc.rosterNames[m.playerID] = m.name
		rc.rosterTeams[m.playerID] = m.team
		rc.rosterEquipment = append(rc.rosterEquipment, m.equipment)
	}
	r.race = rc
	addRaceData(r, rc)
	l.seatBrawlBots(r, rc)
	l.startItemRace(r, rc, check)
	r.kickVote = nil
	r.phase = "loading"
	r.raceError = ""
	r.revision++
	roomID, raceID := r.id, rc.id
	l.schedule(time.Duration(loadingWindow)*time.Millisecond,
		func() { l.loadingTimeout(roomID, raceID) })
	l.broadcastRoom(r, c)
}

// membersOwnEquipment checks, at start, that every member still owns the
// equipment it races with: confirmations older than ownedTTL or past a
// rental's expiry are asked again (all at once, without the lobby lock).
// Members whose equipment is no longer owned are un-readied (a new room
// revision tells everyone who; the host has no ready state, so its own
// refused equipment only fails the start) and the start fails with
// ITEM_NOT_OWNED; the member's next ready is refused until it equips owned
// items.
func (l *Lobby) membersOwnEquipment(r *room, check *ownershipCheck) error {
	need := &verifyNeeded{}
	var refused []*member
	var failure error
	// An item race reads each racer's changer cards from a check made now
	// (ITEM_MODE.md C.6), so remembered answers do not count.
	fresh := itemGameplay(r.gameplay)
	for _, m := range r.members {
		session := l.clients[m.playerID]
		if session == nil {
			continue
		}
		err := l.ownsChecked(check, session, m.accountID, m.equipment, fresh)
		var more *verifyNeeded
		switch {
		case err == nil:
		case errors.As(err, &more):
			need.items = append(need.items, more.items...)
		case isCode(err, "ITEM_NOT_OWNED"):
			refused = append(refused, m)
		case failure == nil:
			failure = err
		}
	}
	switch {
	case len(need.items) > startVerifyBatch:
		// A 50人乱斗 room can need more checks than the node runs at once
		// (maxConcurrentVerifies): a batch per round (maxVerifyRounds).
		need.items = need.items[:startVerifyBatch]
		return need
	case len(need.items) > 0:
		return need
	case failure != nil:
		return failure
	case len(refused) == 0:
		return nil
	}
	changed := false
	for _, m := range refused {
		changed = changed || m.ready
		m.ready = false
	}
	if changed {
		r.revision++
		if !competition.IsTier(r.gameplay) {
			l.broadcastRoom(r, nil)
		}
	}
	return errNotOwned()
}

// startVerifyBatch is the most equipment checks one round of a start makes.
const startVerifyBatch = 24

func isCode(err error, code string) bool {
	rejected, ok := apierr.As(err)
	return ok && rejected.Code == code
}

// loadingTimeout drops the racers who have not loaded by the deadline (not
// in Java, which cancelled the race): they stay in the room and wait for
// the next race while the others start.
func (l *Lobby) loadingTimeout(roomID, raceID string) {
	r := l.rooms[roomID]
	if r == nil || r.race == nil || r.race.id != raceID || r.phase != "loading" {
		return
	}
	for _, id := range racers(r) {
		if !r.race.isLoaded(id) {
			r.race.markOut(id)
		}
	}
	l.continueLoading(r, "LOAD_TIMEOUT")
	r.revision++
	l.broadcastRoom(r, nil)
}

func (l *Lobby) loaded(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.phase != "loading" {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_LOADING")
	}
	rc := r.race
	if !rc.isLoaded(c.playerID) {
		rc.loadedIDs = append(rc.loadedIDs, c.playerID)
	}
	l.startCountdownWhenLoaded(r)
	r.revision++
	l.broadcastRoom(r, c)
	return roomReply(r), nil
}

// countdownLeadMs is how far ahead of the start the countdown begins. The
// browser shows the start camera (stage_common.rho readyCamera.1s, its swoop
// to the kart lasts 3.3 s) until 3 s before the start, then counts 3-2-1, the
// time attack timeline (start 7 s after the race resets).
const countdownLeadMs = 7_000

// startCountdownWhenLoaded starts the countdown of a loading race once every
// racer still in the room has loaded.
func (l *Lobby) startCountdownWhenLoaded(r *room) {
	rc := r.race
	if (r.gameplay == "deathmatch" || competition.IsTier(r.gameplay)) && len(racers(r)) != 8 {
		cancelBraveRace(r, "MEMBER_LEFT")
		return
	}
	if r.gameplay == "brave" && !braveCanStart(r) {
		cancelBraveRace(r, "MEMBER_LEFT")
		return
	}
	if !containsAll(rc.loadedIDs, racers(r)) {
		return
	}
	startAt := l.clock.Now() + countdownLeadMs
	rc.startAt = &startAt
	if rc.flag != nil {
		l.startFlagClock(r)
	}
	if r.gameplay == "deathmatch" {
		l.startDeathmatchCountdown(r)
	}
	if r.gameplay == "roadblock" {
		deadline := startAt + roadblockLimitMs
		rc.finishDeadline = &deadline
		roomID, raceID := r.id, rc.id
		l.schedule((roadblockLimitMs+countdownLeadMs)*time.Millisecond,
			func() { l.roadblockTimeout(roomID, raceID) })
	}
	r.phase = "countdown"
	rc.itemStartPending = rc.items != nil
	l.startCheatRace(r)
	l.startBrawlField(r)
	roomID, raceID := r.id, rc.id
	l.schedule(countdownLeadMs*time.Millisecond, func() { l.beginRace(roomID, raceID) })
}

func (l *Lobby) beginRace(roomID, raceID string) {
	r := l.rooms[roomID]
	if r == nil || r.race == nil || r.race.id != raceID || r.phase != "countdown" {
		return
	}
	if (competition.IsDuo(r.gameplay) && !duoRosterPresent(r)) || (r.gameplay == "brave" && !braveCanStart(r)) || ((r.gameplay == "deathmatch" || competition.IsTier(r.gameplay)) && len(racers(r)) != 8) {
		cancelBraveRace(r, "MEMBER_LEFT")
		r.revision++
		l.broadcastRoom(r, nil)
		return
	}
	r.phase = "racing"
	r.revision++
	l.broadcastRoom(r, nil)
}

func (l *Lobby) loadFailed(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.phase != "loading" {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_LOADING")
	}
	// Not in Java (which cancelled the race): only this racer drops out,
	// even if it had reported loaded; it stays in the room for the next race.
	rc := r.race
	rc.loadedIDs = removeFirst(rc.loadedIDs, c.playerID)
	rc.markOut(c.playerID)
	l.continueLoading(r, "LOAD_FAILED")
	r.revision++
	l.broadcastRoom(r, c)
	return roomReply(r), nil
}

func (l *Lobby) finish(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.race.flag != nil {
		return nil, fail(http.StatusBadRequest, "FLAG_FINISH_DISABLED")
	}
	if r.gameplay == "deathmatch" {
		return nil, fail(http.StatusBadRequest, "DEATHMATCH_FINISH_DISABLED")
	}
	if r.phase != "racing" {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_RUNNING")
	}
	elapsed, err := in.integer("elapsedMs", 0, math.MaxInt32)
	if err != nil {
		return nil, err
	}
	rc := r.race
	if r.gameplay == "roadblock" {
		if c.playerID != rc.roadblockRunner {
			return nil, fail(http.StatusForbidden, "RUNNER_REQUIRED")
		}
		if l.clock.Now() >= *rc.finishDeadline {
			l.endRoadblock(r, "timeout", *rc.finishDeadline)
			return roomReply(r), nil
		}
		// The runner's finish wins the race: the anti-cheat checks it like
		// any finish (a kick ends the race as the runner leaving).
		if l.cheatFinish(r, c, cheat.Finish{ElapsedMs: elapsed}) {
			return nil, errCheatDetected()
		}
		l.endRoadblock(r, "finish", l.clock.Now())
		return roomReply(r), nil
	}
	if rc.hasFinished(c.playerID) {
		return nil, fail(http.StatusBadRequest, "ALREADY_FINISHED")
	}
	if in.hasNonNull("boosterCount") {
		n, err := in.integer("boosterCount", 0, 10000)
		if err != nil {
			return nil, err
		}
		if rc.boosts == nil {
			rc.boosts = map[string]int{}
		}
		rc.boosts[c.playerID] = min(n, elapsed/500)
	}
	perfectStart := false
	if itemGameplay(r.gameplay) && in.hasNonNull("perfectStart") {
		// Not in Java: an item race finish says whether the start boost
		// succeeded (the 完美起步 title, ITEM_MODE.md C.9).
		if perfectStart, err = in.booleanField("perfectStart"); err != nil {
			return nil, err
		}
	}
	if l.cheatFinish(r, c, cheat.Finish{ElapsedMs: elapsed, PerfectStart: perfectStart}) {
		return nil, errCheatDetected()
	}
	if itemGameplay(r.gameplay) && in.hasNonNull("perfectStart") {
		rc.perfectStart[c.playerID] = perfectStart
	}
	rc.finishes = append(rc.finishes, finishRow{playerID: c.playerID, elapsedMs: elapsed,
		serverAt: l.clock.Now()})
	if rc.finishDeadline == nil {
		deadline := l.clock.Now() + 10_000
		rc.finishDeadline = &deadline
		roomID, raceID := r.id, rc.id
		l.schedule(10*time.Second, func() { l.finalizeRace(roomID, raceID) })
	}
	if allFinished(r) {
		l.finalizeRace(r.id, rc.id)
	} else {
		r.revision++
		l.broadcastRoom(r, c)
	}
	return roomReply(r), nil
}

func (l *Lobby) roadblockTimeout(roomID, raceID string) {
	r := l.rooms[roomID]
	if r == nil || r.race == nil || r.race.id != raceID || r.phase != "racing" {
		return
	}
	l.endRoadblock(r, "timeout", *r.race.finishDeadline)
}

// endRoadblock ends a roadblock race. The runner is the only racer who can
// win; blockers win at the time limit.
func (l *Lobby) endRoadblock(r *room, reason string, observedAt int64) {
	rc := r.race
	endAt := max(*rc.startAt, min(observedAt, *rc.finishDeadline))
	runner := rc.roadblockRunner
	if reason == "finish" {
		rc.finishes = append(rc.finishes, finishRow{playerID: runner,
			elapsedMs: int(int32(endAt - *rc.startAt)), serverAt: endAt})
	}
	rc.roadblockResult = obj{{"runnerWon", reason == "finish"}, {"reason", reason}, {"endAt", endAt}}
	raceOverAt := endAt + 3_000
	rc.raceOverAt = &raceOverAt
	rc.results = []resultRow{}
	rc.resultsSet = true
	l.awardRoadblock(r, rewards.Roadblock{RunnerID: runner, RunnerWon: reason == "finish"},
		endAt-*rc.startAt)
	r.phase = "finished"
	r.revision++
	l.saveResults(r)
	l.broadcastRoom(r, nil)
}

func (l *Lobby) giantState(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	rc := r.race
	if r.gameplay != "giant" || r.phase != "racing" || !rc.isLoaded(c.playerID) {
		return nil, fail(http.StatusBadRequest, "GIANT_STATE_UNAVAILABLE")
	}
	sequence, err := in.integer("sequence", 1, math.MaxInt32)
	if err != nil {
		return nil, err
	}
	mainState, err := in.integer("main", 0, 4)
	if err != nil {
		return nil, err
	}
	extra, err := in.integer("extra", 0, 2)
	if err != nil {
		return nil, err
	}
	status, err := in.integer("status", 0, 1)
	if err != nil {
		return nil, err
	}
	if mainState != 4 && extra != 0 {
		return nil, fail(http.StatusBadRequest, "INVALID_GIANT_STATE")
	}
	previous := rc.giantStates[c.playerID]
	if sequence != previous.sequence+1 {
		return nil, fail(http.StatusConflict, "INVALID_SEQUENCE")
	}
	next := (previous.main + previous.extra + 1) % 7
	if (status == 1 && (mainState != previous.main || extra != previous.extra)) ||
		(status != 1 && (mainState != min(next, 4) || extra != max(0, next-4))) {
		return nil, fail(http.StatusBadRequest, "INVALID_GIANT_STATE")
	}
	rc.giantStates[c.playerID] = giantState{sequence: sequence, main: mainState, extra: extra, status: status}
	event := obj{{"type", "giant-state"}, {"roomId", r.id}, {"raceId", rc.id},
		{"playerId", c.playerID}, {"sequence", sequence}, {"main", mainState},
		{"extra", extra}, {"status", status}}
	l.broadcastPeerEvent(r, c, event)
	return event, nil
}

// maxTeamCharge bounds one team-charge report.
const maxTeamCharge = 1e12

// teamCharge sums the team's drift charge and publishes the next normalized
// meter target.
func (l *Lobby) teamCharge(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	rc := r.race
	// Item team races have no team gauge (stage_itemTeamGame).
	if r.mode != "team" || r.speed == 4 || r.gameplay == "grip" || itemGameplay(r.gameplay) ||
		r.phase != "racing" || !rc.isLoaded(c.playerID) {
		return nil, fail(http.StatusBadRequest, "TEAM_GAUGE_UNAVAILABLE")
	}
	team := r.member(c.playerID).team
	if team == 0 {
		return nil, fail(http.StatusBadRequest, "TEAM_REQUIRED")
	}
	sequence, err := in.integer("sequence", 1, math.MaxInt32)
	if err != nil {
		return nil, err
	}
	if sequence != rc.teamChargeSequences[c.playerID]+1 {
		return nil, fail(http.StatusConflict, "INVALID_SEQUENCE")
	}
	amount, ok := in.number("charge")
	// Not in Java (which capped a report at 100000): a drift's charge is
	// uncapped and the charger multiplies a wall hit's by 100, so a legit
	// report may be far larger; the target is capped at a full gauge anyway.
	if !ok || math.IsInf(amount, 0) || math.IsNaN(amount) || amount <= 0 || amount > maxTeamCharge {
		return nil, fail(http.StatusBadRequest, "INVALID_CHARGE")
	}
	if g := l.guard(r, c.playerID); g != nil && l.cheated(r, c, g.TeamCharge(amount, l.clock.Now())) {
		return nil, errCheatDetected()
	}
	target := math.Min(1.0, rc.teamGaugeTargets[team]+amount/8_000.0)
	rc.teamChargeSequences[c.playerID] = sequence
	if target >= 1 {
		rc.teamGaugeTargets[team] = 0
	} else {
		rc.teamGaugeTargets[team] = target
	}
	rc.teamGaugeSequences[team]++
	event := obj{{"type", "team-gauge"}, {"roomId", r.id}, {"raceId", rc.id},
		{"team", team}, {"sequence", rc.teamGaugeSequences[team]}, {"target", jdouble(target)}}
	l.broadcastPeerEvent(r, c, event)
	return event, nil
}

func (l *Lobby) awardMotion(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.phase != "racing" && r.phase != "finished" {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_RUNNING")
	}
	motion, err := in.integer("motion", 3, 12)
	if err != nil {
		return nil, err
	}
	if !slices.Contains(awardMotions, motion) {
		return nil, fail(http.StatusBadRequest, "INVALID_MOTION")
	}
	event := obj{{"type", "award-motion"}, {"roomId", r.id}, {"raceId", r.race.id},
		{"playerId", c.playerID}, {"motion", motion}}
	l.broadcastPeerEvent(r, c, event)
	return event, nil
}

func (l *Lobby) broadcastPeerEvent(r *room, sender *Client, event obj) {
	payload := encode(event)
	for _, m := range r.members {
		if receiver := l.clients[m.playerID]; receiver != nil && receiver != sender {
			receiver.emit(payload)
		}
	}
}

func (l *Lobby) finalizeRace(roomID, raceID string) {
	r := l.rooms[roomID]
	if r == nil || r.race == nil || r.race.id != raceID || r.phase != "racing" {
		return
	}
	if r.gameplay == "deathmatch" || r.race.flag != nil {
		return // Only the authoritative arena state can settle this mode.
	}
	rc := r.race
	deadline := l.clock.Now()
	rc.finishDeadline = &deadline
	raceOverAt := deadline + 6_000
	rc.raceOverAt = &raceOverAt
	times := map[string]int{}
	for _, row := range rc.finishes {
		times[row.playerID] = row.elapsedMs
	}
	timeOf := func(id string) int {
		if t, ok := times[id]; ok {
			return t
		}
		return math.MaxInt32
	}
	// Racers who left without finishing rank after the other unfinished ones.
	retired := func(id string) bool { return rc.isOut(id) && !rc.hasFinished(id) }
	// Not in Java: a 50人乱斗 race, where most racers are still on the
	// track, ranks the unfinished ones by how far they got.
	further := func(a, b string) int {
		if rc.brawl == nil {
			return 0
		}
		return cmp.Compare(rc.progress[b], rc.progress[a])
	}
	order := slices.Clone(rc.loadedIDs)
	slices.SortStableFunc(order, func(a, b string) int {
		return cmp.Or(cmp.Compare(timeOf(a), timeOf(b)), compareBool(retired(a), retired(b)), further(a, b))
	})
	rc.results = make([]resultRow, 0, len(order))
	rc.resultsSet = true
	for index, id := range order {
		row := resultRow{playerID: id, rank: index + 1}
		if t, ok := times[id]; ok {
			row.elapsedMs = &t
			if index < len(finishPoints) {
				row.points = finishPoints[index]
			}
		}
		if rc.items != nil {
			row.titles = rc.items.Titles(id, itemmode.TitleFacts{Finished: row.elapsedMs != nil,
				First: index == 0 && row.elapsedMs != nil, PerfectStart: rc.perfectStart[id],
				LapLeader: !rc.lapTrailed[id]})
		}
		rc.results = append(rc.results, row)
	}
	if competition.IsDuo(r.gameplay) {
		scoreDuo(rc)
	} else if r.mode == "team" {
		var scores [2]int
		// The frozen teams: a racer who finished and then left still scores.
		for _, row := range rc.results {
			if team := rc.rosterTeams[row.playerID]; team != 0 {
				scores[team-1] = min(39, scores[team-1]+row.points)
			}
		}
		rc.teamScores = &scores
		rc.winningTeam = 1
		if scores[1] > scores[0] {
			rc.winningTeam = 2
		}
		// Item team races (ITEM_MODE.md 8): the first finisher's team wins;
		// the scores stay for the snapshot.
		if itemGameplay(r.gameplay) && len(rc.results) > 0 && rc.results[0].elapsedMs != nil {
			if team := rc.rosterTeams[rc.results[0].playerID]; team != 0 {
				rc.winningTeam = team
			}
		}
	}
	l.awardRanked(r)
	r.phase = "finished"
	r.revision++
	l.saveResults(r)
	l.broadcastRoom(r, nil)
}

func (l *Lobby) returnRoom(c *Client, in Request) (obj, error) {
	r, err := l.raceRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.phase != "finished" {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_FINISHED")
	}
	// Ranked rooms are single-use. Release the driver after results even
	// when other drivers have not dismissed their podium yet.
	if competition.IsTier(r.gameplay) {
		l.leaveInternal(c, r)
		return obj{{"type", "left"}, {"roomId", r.id}, {"tierSeason", r.tierSeason}}, nil
	}
	if !slices.Contains(r.race.returnedIDs, c.playerID) {
		r.race.returnedIDs = append(r.race.returnedIDs, c.playerID)
	}
	closeRaceWhenReturned(r)
	r.revision++
	l.broadcastRoom(r, c)
	return roomReply(r), nil
}

func closeRaceWhenReturned(r *room) {
	if r.race == nil || r.phase != "finished" || !containsAll(r.race.returnedIDs, racers(r)) {
		return
	}
	r.phase = "open"
	r.race.endCheat()
	r.race = nil
	r.raceError = ""
	for _, m := range r.members {
		m.ready = false
	}
}

// saveResults replaces the Java SQLite insert: the outcome document and the
// ranked rows (with account IDs) go to the data service as one settlement.
func (l *Lobby) saveResults(r *room) {
	rc := r.race
	snapshot := obj{{"roomId", r.id}, {"mode", r.mode}, {"gameplay", r.gameplay},
		{"race", rc.snapshot()}}
	results := make([]contract.RaceResult, 0, len(rc.results))
	for _, row := range rc.results {
		name, accountID := cmp.Or(rc.rosterNames[row.playerID], row.playerID), rc.rosterAccounts[row.playerID]
		if m := r.member(row.playerID); m != nil {
			name, accountID = m.name, m.accountID
		}
		var elapsed *int
		if row.elapsedMs != nil {
			value := *row.elapsedMs
			elapsed = &value
		}
		waterUses, waterHits, rocketHits := 0, 0, 0
		if rc.items != nil {
			waterUses, waterHits, rocketHits = rc.items.SeasonCounts(row.playerID)
		}
		results = append(results, contract.RaceResult{PlayerID: row.playerID,
			Left: rc.isOut(row.playerID) && row.elapsedMs == nil, Boosts: rc.boosts[row.playerID], WaterUses: waterUses, WaterHits: waterHits, RocketHits: rocketHits,
			AccountID: accountID, Name: name, Rank: row.rank, ElapsedMs: elapsed, Points: row.points,
			DistanceMeters: int(math.Round(rc.progress[row.playerID])), Titles: row.titles})
	}
	granted := make([]contract.RaceReward, 0, len(rc.rewards))
	for _, reward := range rc.rewards {
		// Guests have no account ID: shown their reward, never credited.
		granted = append(granted, contract.RaceReward{PlayerID: reward.PlayerID,
			AccountID: rc.rosterAccounts[reward.PlayerID], Exp: int(reward.Exp), Lucci: int(reward.Lucci),
			BonusLucci: rc.bonusLucci[reward.PlayerID], Finished: reward.Finished})
	}
	l.recorder.SaveRace(contract.RaceSettlement{
		NodeID:     l.nodeID,
		RaceID:     rc.id,
		RoomID:     r.id,
		Mode:       r.mode,
		Gameplay:   r.gameplay,
		TrackID:    rc.trackID,
		Snapshot:   encode(snapshot),
		Results:    results,
		Rewards:    granted,
		Consumed:   itemConsumed(rc),
		ExpRate:    settledRate(rc.rates.Exp),
		LucciRate:  settledRate(rc.rates.Lucci),
		FinishedAt: l.wall().UnixMilli(),
	})
	// The podium can stay open until the last racer returns. Keep its
	// snapshot and the sequence numbers for late commands, but release
	// simulation state after recording the distance, items and rewards.
	rc.current, rc.progress = nil, nil
	rc.items, rc.perfectStart, rc.lapTrailed = nil, nil, nil
	rc.giantStates, rc.teamChargeSequences = nil, nil
	rc.teamGaugeSequences, rc.teamGaugeTargets = nil, nil
	rc.bravePositions, rc.braveCollisionAt = nil, nil
}

// settledRate is a rate race.rewards were shown with, for the settlement:
// the data service credits with it, so what players saw is what they get.
// Like rewards.ApplyRate, NaN, infinite and negative rates count as 0 (and
// stay encodable as JSON).
func settledRate(rate float64) *float64 {
	if math.IsNaN(rate) || math.IsInf(rate, 0) || rate < 0 {
		rate = 0
	}
	return &rate
}

// Reward rules on top of ECONOMY.md 2.1. They decide only the rewards:
// race.results, ranks and points stay exactly as Java computes them from
// the elapsed times the clients report.
const (
	// minRewardedRaceMs: a finish less than 10 s of server time after the
	// race start, and every racer of a roadblock race that ends within 10 s,
	// earns only the unfinished reward.
	minRewardedRaceMs = 10_000
	// finishToleranceMs: a finish counts only if the elapsedMs the client
	// reports is at most this much shorter than the race time the server
	// observed (finish received minus startAt), which allows for latency.
	finishToleranceMs = 3_000
)

// awardRanked computes the exp and lucci of a ranked race (every gameplay
// but roadblock) once its results are set. Racers are rewarded in result
// order; N counts distinct accounts (and every guest), so a second seat of
// one account earns nothing. A racer counts as finished only when the
// server's own timing backs the reported time (finishedForRewards);
// rewards rank those racers in finishing order, ahead of everyone else.
func (l *Lobby) awardRanked(r *room) {
	rc := r.race
	counted := firstSeatOfAccount(rc)
	var racers []rewards.Racer
	for _, row := range rc.results {
		if counted(row.playerID) {
			racers = append(racers, rewards.Racer{PlayerID: row.playerID,
				Finished: rc.finishedForRewards(row.playerID), Team: rc.rosterTeams[row.playerID]})
		}
	}
	rank := 1
	for _, finished := range []bool{true, false} {
		for i := range racers {
			if racers[i].Finished == finished {
				racers[i].Rank = rank
				rank++
			}
		}
	}
	in := rewards.RaceInput{Racers: racers}
	if rc.brawl != nil {
		// 50人乱斗: the AI racers earn nothing; the players' ranks among
		// everyone count as in an eight-racer race (brawlRewardRank).
		total := len(racers)
		in.Racers = slices.DeleteFunc(racers, func(racer rewards.Racer) bool { return rc.brawl.isBot(racer.PlayerID) })
		for i := range in.Racers {
			in.Racers[i].Rank = brawlRewardRank(in.Racers[i].Rank, total)
		}
		in.Counted = min(total, maxRoomCapacity)
	}
	// Racers who left the room before finishing earn nothing; N still
	// counts them.
	var retired []string
	for _, id := range rc.outIDs {
		if !rc.hasFinished(id) {
			retired = append(retired, id)
		}
	}
	l.setRewards(r, in, retired)
}

// awardRoadblock computes the rewards of a roadblock race, which has no
// ranks: its outcome decides them for the loaded racers (in loading order,
// one seat per account) once it has run racedMs. Every racer earns only
// the unfinished reward when it ended within minRewardedRaceMs, and racers
// who left the room during the race earn nothing; N still counts them.
func (l *Lobby) awardRoadblock(r *room, outcome rewards.Roadblock, racedMs int64) {
	rc := r.race
	counted := firstSeatOfAccount(rc)
	in := rewards.RaceInput{}
	for _, id := range rc.loadedIDs {
		if counted(id) {
			in.Racers = append(in.Racers, rewards.Racer{PlayerID: id, Team: rc.rosterTeams[id]})
		}
	}
	if racedMs >= minRewardedRaceMs {
		in.Roadblock = &outcome
	}
	l.setRewards(r, in, rc.outIDs)
}

// setRewards completes in with the race's channel, mode and team bonus,
// keeps the base rewards for the settlement and the amounts shown, scaled
// by the current rates (fixed for this race's snapshots and sent with the
// settlement), and leaves out the racers in excluded.
func (l *Lobby) setRewards(r *room, in rewards.RaceInput, excluded []string) {
	rc := r.race
	in.Channel = rc.channelName
	in.Mode = r.mode
	in.WinningTeam = rewardedTeam(rc)
	// Base amounts for the settlement: the data service applies the rates
	// (rc.rates, sent with it) when it credits them.
	in.Rates = rewards.DefaultRates()
	rc.rewards = slices.DeleteFunc(rewards.RaceRewards(in), func(reward rewards.RacerReward) bool {
		return slices.Contains(excluded, reward.PlayerID)
	})
	// What the players are shown: the same rates, applied the same way, as
	// of the latest heartbeat.
	rc.rates = l.rates()
	bonus := l.raceBonus()
	finishers := map[string]bool{}
	for _, reward := range rc.rewards {
		finishers[reward.PlayerID] = reward.Finished
	}
	extra := rewards.RaceBonuses(rc.id, r.mode == "team", encode(rc.snapshot()), finishers)
	rc.shownRewards = make([]rewards.RacerReward, len(rc.rewards))
	for i, reward := range rc.rewards {
		shown := rc.rates.Apply(extra[reward.PlayerID].Apply(reward.Reward))
		if reward.Finished {
			// The admin-set per-race grant (ECONOMY.md 2.4), credited unscaled.
			shown.Coupon += bonus.Coupon
			shown.Lucci += bonus.Lucci
			shown.Koin += bonus.Koin
		}
		rc.shownRewards[i] = rewards.RacerReward{PlayerID: reward.PlayerID, Finished: reward.Finished, Reward: shown}
	}
	// An item race's in-race lucci (ITEM_MODE.md C.8) adds to what the
	// rewarded racers are shown, unscaled; it is settled apart (bonusLucci).
	if rc.items != nil {
		rc.bonusLucci = map[string]int{}
		for i, reward := range rc.rewards {
			if bonus := rc.items.BonusLucci(reward.PlayerID); bonus > 0 {
				rc.bonusLucci[reward.PlayerID] = bonus
				rc.shownRewards[i].Lucci += int64(bonus)
			}
		}
	}
}

// rewardedTeam is the team that earns the x1.2 team bonus. Product rule
// (ECONOMY.md 2.1, decided 2026-10-07): when the team scores are equal
// neither team gets the bonus, although race.winningTeam keeps the Java
// value (team 1 on a tie) for display.
func rewardedTeam(rc *race) int {
	// An item team race is won by the first finisher's team, whatever the
	// scores.
	if itemGameplay(rc.gameplay) {
		return rc.winningTeam
	}
	if rc.teamScores != nil && rc.teamScores[0] == rc.teamScores[1] {
		return 0
	}
	return rc.winningTeam
}

// firstSeatOfAccount reports, called once per racer in reward order,
// whether the racer is rewarded: every guest, and the first seat of each
// account.
func firstSeatOfAccount(rc *race) func(playerID string) bool {
	seen := map[string]bool{}
	return func(playerID string) bool {
		account := rc.rosterAccounts[playerID]
		if account == "" {
			return true
		}
		if seen[account] {
			return false
		}
		seen[account] = true
		return true
	}
}

func (l *Lobby) resolveVote(r *room) {
	vote := r.kickVote
	if vote == nil {
		return
	}
	majority := len(vote.eligibleIDs)/2 + 1
	if len(vote.yesIDs) >= majority {
		if kicked := l.clients[vote.targetID]; kicked != nil {
			kicked.roomID = ""
			kicked.emit(encode(obj{{"type", "left"}, {"roomId", r.id}}))
		}
		r.removeMember(vote.targetID)
		if r.hostID == vote.targetID && len(r.members) > 0 {
			r.hostID = r.members[0].playerID
		}
		r.kickVote = nil
	} else if len(vote.noIDs) > len(vote.eligibleIDs)-majority {
		r.kickVote = nil
	}
}

func (l *Lobby) voteTimeout(roomID, voteID string) {
	r := l.rooms[roomID]
	if r == nil || r.kickVote == nil || r.kickVote.id != voteID {
		return
	}
	r.kickVote = nil
	r.revision++
	l.broadcastRoom(r, nil)
}

// saveRules replaces the Java room_rules upsert.
func (l *Lobby) saveRules(r *room) {
	rules := obj{
		{"name", r.name},
		{"channelName", r.channelName},
		{"mode", r.mode},
		{"capacity", r.capacity},
		{"speed", r.speed},
		{"gameplay", r.gameplay},
		{"resourceVersion", r.resourceVersion},
	}
	if r.trackID != "" {
		rules = append(rules, field{"trackId", r.trackID})
	}
	if r.randomTrackCode != nil {
		rules = append(rules, field{"randomTrackCode", *r.randomTrackCode})
	}
	if r.randomTeam {
		rules = append(rules, field{"randomTeam", true})
	}
	l.recorder.SaveRules(contract.RoomRulesRequest{NodeID: l.nodeID, RoomID: r.id,
		Rules: encode(rules), UpdatedAt: l.wall().UnixMilli()})
}

func (l *Lobby) raceRoom(c *Client, in Request) (*room, error) {
	r, err := l.memberRoom(c, in)
	if err != nil {
		return nil, err
	}
	if r.race == nil {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_FOUND")
	}
	raceID, err := in.text("raceId", 1, 64)
	if err != nil {
		return nil, err
	}
	if r.race.id != raceID {
		return nil, fail(http.StatusBadRequest, "RACE_NOT_FOUND")
	}
	// A racer out of the race (it left the room and came back, or failed to
	// load) waits like a late joiner.
	if !r.race.inRoster(c.playerID) || r.race.isOut(c.playerID) {
		return nil, fail(http.StatusForbidden, "NOT_RACE_PARTICIPANT")
	}
	return r, nil
}

// racers are the current members who started this race and are not out of
// it; late joiners are left out.
func racers(r *room) []string {
	var ids []string
	for _, m := range r.members {
		if r.race.inRoster(m.playerID) && !r.race.isOut(m.playerID) {
			ids = append(ids, m.playerID)
		}
	}
	return ids
}

// compareBool orders false before true.
func compareBool(a, b bool) int {
	switch {
	case a == b:
		return 0
	case a:
		return 1
	}
	return -1
}

func containsAll(values, required []string) bool {
	for _, id := range required {
		if !slices.Contains(values, id) {
			return false
		}
	}
	return true
}

func (l *Lobby) memberRoom(c *Client, in Request) (*room, error) {
	id, err := in.text("roomId", 1, 64)
	if err != nil {
		return nil, err
	}
	r, err := l.requireRoom(id)
	if err != nil {
		return nil, err
	}
	if id != c.roomID || r.member(c.playerID) == nil {
		return nil, fail(http.StatusForbidden, "NOT_ROOM_MEMBER")
	}
	return r, nil
}

func (l *Lobby) requireRoom(id string) (*room, error) {
	r := l.rooms[id]
	if r == nil {
		return nil, fail(http.StatusNotFound, "ROOM_NOT_FOUND")
	}
	return r, nil
}

func requireHost(r *room, c *Client) error {
	if r.hostID != c.playerID {
		return fail(http.StatusForbidden, "HOST_REQUIRED")
	}
	return nil
}

func preferredTeam(r *room) int {
	if competition.IsDuo(r.gameplay) {
		return preferredDuo(r)
	}
	first, second := 0, 0
	for _, m := range r.members {
		switch m.team {
		case 1:
			first++
		case 2:
			second++
		}
	}
	if first <= second {
		return 1
	}
	return 2
}

// availableSlot returns the first open slot of team (0 for individual mode),
// or -1.
func availableSlot(r *room, team int) int {
	first, size := seatRange(r, team)
	for slot := first; slot < first+size; slot++ {
		if slices.Contains(r.closedSlots, slot) {
			continue
		}
		occupied := false
		for _, m := range r.members {
			if m.slot == slot {
				occupied = true
				break
			}
		}
		if !occupied {
			return slot
		}
	}
	return -1
}

func (l *Lobby) broadcastRoom(r *room, except *Client) {
	l.updateSoloWait(r)
	if r.away != nil {
		// Its members follow the room on the game node until it is back.
		return
	}
	if r.handoffID != "" && r.phase == "open" && r.race == nil && l.rooms[r.id] == r {
		// The race of a handed-off room is over: the room goes home.
		l.sendHome(r, false)
		return
	}
	if competition.IsTier(r.gameplay) && r.phase == "open" && r.race == nil && r.handoffID == "" && r.away == nil && r.revision > 1 {
		l.releaseTier(r)
		return
	}
	starting := r.race != nil && r.race.itemStartPending
	if starting {
		// The item race start goes out after the snapshot of its countdown,
		// to every racer: the command's sender too gets that snapshot first
		// (its reply repeats it).
		except = nil
	}
	payload := encode(roomReply(r))
	for _, m := range r.members {
		if recipient := l.clients[m.playerID]; recipient != nil && recipient != except {
			recipient.emitSnapshot(r.id, payload)
		}
	}
	if starting {
		l.flushItemStart(r)
	}
}

func roomReply(r *room) obj {
	return obj{{"type", "room"}, {"room", r.snapshot()}}
}

// schedule runs f under the lobby lock after d, like the Java single-thread
// timer whose callbacks are synchronized and re-check room, race and phase.
func (l *Lobby) schedule(d time.Duration, f func()) {
	l.clock.AfterFunc(d, func() {
		l.mu.Lock()
		defer l.mu.Unlock()
		if l.closed {
			return
		}
		defer func() {
			if p := recover(); p != nil {
				l.log.Error("room timer failed", "panic", p)
			}
		}()
		f()
	})
}

// newUUID returns a random (version 4) UUID in Java's lowercase form.
func newUUID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	b[6] = b[6]&0x0f | 0x40
	b[8] = b[8]&0x3f | 0x80
	return formatUUID(b[:])
}

func formatUUID(b []byte) string {
	var out [36]byte
	hex.Encode(out[0:8], b[0:4])
	out[8] = '-'
	hex.Encode(out[9:13], b[4:6])
	out[13] = '-'
	hex.Encode(out[14:18], b[6:8])
	out[18] = '-'
	hex.Encode(out[19:23], b[8:10])
	out[23] = '-'
	hex.Encode(out[24:36], b[10:16])
	return string(out[:])
}
