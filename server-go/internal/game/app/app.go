// Package app wires a game node together: the lobby, the WebSocket
// endpoint, ticket admission, the data service agent (heartbeat and
// presence) and the settlement outbox.
package app

import (
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"runtime"
	"sync"
	"time"

	"kartsim/internal/game/admission"
	"kartsim/internal/game/cheat"
	"kartsim/internal/game/cheat/plugin"
	"kartsim/internal/game/city"
	"kartsim/internal/game/cluster"
	"kartsim/internal/game/config"
	"kartsim/internal/game/itemmode"
	"kartsim/internal/game/lobby"
	"kartsim/internal/game/outbox"
	"kartsim/internal/game/ws"
	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/buildinfo"
	"kartsim/internal/shared/contract"
)

// Options are test hooks; the zero value is production behaviour.
type Options struct {
	Outbox outbox.Options
	WS     ws.Options
	Clock  lobby.Clock
}

// App is one game node.
type App struct {
	cfg     config.Config
	log     *slog.Logger
	data    *cluster.DataClient
	agent   *cluster.Agent
	outbox  *outbox.Outbox
	lobby   *lobby.Lobby
	city    *city.Service
	ws      *ws.Server
	memory  *memoryGuard
	handler http.Handler
	// cheat is the anti-cheat plugin (nil: none).
	cheat *plugin.Plugin
	// certs serves HTTPS/WSS (KART_TLS_CERT; nil: plain HTTP).
	certs *certFiles

	agentCancel context.CancelFunc
	agentDone   chan struct{}

	shutdownOnce sync.Once
	shutdownErr  error
}

// DataClient is the node's client of the data service: with its own key
// when it has one, else with the cluster secret.
func DataClient(cfg config.Config) *cluster.DataClient {
	if cfg.NodeKey != "" {
		return cluster.NewKeyedDataClient(cfg.DataInternalURL, cfg.NodeKey)
	}
	return cluster.NewDataClient(cfg.DataInternalURL, cfg.Secret)
}

// Register completes a keyed node's configuration from the data service
// (NODE.md "后台添加节点"); it waits until the data service answers.
func Register(ctx context.Context, cfg *config.Config, log *slog.Logger) error {
	reg, err := cluster.Register(ctx, DataClient(*cfg), log)
	if err != nil {
		return err
	}
	if err := cfg.ApplyRegistration(reg); err != nil {
		return err
	}
	log.Info("已向数据服务注册", "node", cfg.NodeID, "name", cfg.NodeName, "origin", cfg.PublicOrigin,
		"dataNode", cfg.DataNodeID, "observedIP", reg.ObservedIP)
	return nil
}

func ticketKey(cfg config.Config) []byte {
	if len(cfg.TicketKey) > 0 {
		return cfg.TicketKey
	}
	return cfg.Secret
}

// New builds a node; nothing runs until Start.
func New(cfg config.Config, log *slog.Logger, opts Options) (*App, error) {
	items, err := itemmode.Default()
	if err != nil {
		return nil, fmt.Errorf("item race data: %w", err)
	}
	var certs *certFiles
	if cfg.TLSCert != "" {
		if certs, err = loadCertFiles(cfg.TLSCert, cfg.TLSKey, log); err != nil {
			return nil, err
		}
	}
	data := DataClient(cfg)
	if opts.Outbox.Logger == nil {
		opts.Outbox.Logger = log
	}
	box, err := outbox.Open(cfg.OutboxDir, data, opts.Outbox)
	if err != nil {
		return nil, err
	}
	agent := cluster.NewAgent(data, cluster.NodeInfo{
		NodeID:   cfg.NodeID,
		Name:     cfg.NodeName,
		Origin:   cfg.PublicOrigin,
		Capacity: cfg.MaxPlayers,
		DataNode: cfg.DataNodeID,
	}, cfg.HeartbeatInterval, log)
	memory := newMemoryGuard(cfg.MemoryLimitMB)
	cheatPlugin, err := loadAntiCheat(cfg, log)
	if err != nil {
		return nil, err
	}
	var guard cheat.Guard
	if cheatPlugin != nil {
		guard = cheatPlugin
	}
	rooms := lobby.New(lobby.Options{
		NodeID:       cfg.NodeID,
		Clock:        opts.Clock,
		Presence:     agent,
		Tickets:      admission.New(ticketKey(cfg), cfg.NodeID, cfg.DataNodeID),
		Recorder:     recorder{box: box, log: log},
		Ownership:    cluster.NewOwnership(data),
		AllowGuests:  cfg.AllowGuests,
		MaxPlayers:   cfg.MaxPlayers,
		MaxRooms:     cfg.MaxRooms,
		Busy:         memory.busy,
		Rates:        agent.Rates,
		RaceBonus:    agent.RaceBonus,
		TrackEnabled: agent.TrackEnabled,
		Logger:       log,
		ItemMode:     items,
		// A development switch (KART_ITEM_TEST_GRANTS): cube requests may
		// name their item.
		ItemTestGrants: cfg.ItemTestGrants,
		// A playtest switch (KART_ITEM_CHANGERS=infinite): unlimited changers.
		ItemChangersInfinite: cfg.ItemChangersInfinite,
		AntiCheat:            guard,
		// Races the global lobby hands this node (GLOBAL_LOBBY.md).
		RaceHost: raceHost{data: data, box: box, nodeID: cfg.NodeID, log: log},
	})
	if cfg.ItemTestGrants {
		log.Warn("item test grants are on (KART_ITEM_TEST_GRANTS): item race clients may choose the items " +
			"their cubes grant; never enable this on a public deployment")
	}
	if cfg.ItemChangersInfinite {
		log.Warn("item changers are unlimited for every racer (KART_ITEM_CHANGERS=infinite)")
	}
	agent.SetSource(rooms)
	agent.SetConflictHandler(func(playerIDs []string) { rooms.Evict(playerIDs) })
	if opts.WS.Logger == nil {
		opts.WS.Logger = log
	}
	// Explicit test options win; otherwise the configured memory guards apply.
	if opts.WS.SendBufferLimit == 0 {
		opts.WS.SendBufferLimit = cfg.SendBufferBytes
	}
	if opts.WS.MaxConnections == 0 {
		opts.WS.MaxConnections = cfg.MaxConnections
	}
	if opts.WS.HelloTimeout == 0 {
		opts.WS.HelloTimeout = cfg.HelloTimeout
	}
	if opts.WS.Busy == nil {
		opts.WS.Busy = memory.busy
	}
	if !cfg.WSCompression {
		opts.WS.DisableCompression = true
	}
	// The city zone (CITY.md) runs beside the rooms; off, it only answers
	// city-join CITY_DISABLED.
	zone, err := city.New(city.Options{
		Disabled:       !cfg.City,
		Lines:          cfg.CityLines,
		LinePlayers:    cfg.CityLinePlayers,
		InterestRadius: cfg.CityInterestRadius,
		ChatRadius:     cfg.CityChatRadius,
		AFKTimeout:     time.Duration(cfg.CityAFKMinutes) * time.Minute,
		MaxSpeed:       cfg.CityMaxSpeed,
		DayLength:      time.Duration(cfg.CityDayMinutes) * time.Minute,
		WeatherOff:     !cfg.CityWeather,
		RainPercent:    cfg.CityRainPercent,
		SnowPercent:    cfg.CitySnowPercent,
		Traffic:        cfg.CityTraffic,
		Clock:          opts.Clock,
		Profiles:       rooms,
		// Tanks and the 金币 they cost live on the data service (FUEL.md).
		Fuel: cluster.NewCityFuel(data),
		// 送货任务 (CITY-QUESTS.md).
		QuestRewards: cluster.NewCityQuests(data),
		Logger:       log,
	})
	if err != nil {
		return nil, fmt.Errorf("city zone: %w", err)
	}
	opts.WS.City = zone
	sockets := ws.NewServer(rooms, cfg.Network, opts.WS)
	// The heartbeat's load figures for the admin console's node page.
	agent.SetStats(func() *contract.NodeStats {
		return &contract.NodeStats{HeapMB: contract.RoundMB(heapInUseBytes()), Goroutines: runtime.NumGoroutine(),
			Connections: sockets.Connections(), Races: rooms.Racing(), Version: buildinfo.Version()}
	})
	if cfg.WebRTC {
		// Without WebRTC (a taken UDP port) browsers keep the WebSocket.
		if err := sockets.EnableWebRTC(ws.RTCOptions{UDPPort: cfg.WebRTCUDPPort, PublicIPs: cfg.WebRTCPublicIPs,
			IncludeLoopback: cfg.WebRTCLoopback}); err != nil {
			log.Error("WebRTC transport unavailable; players connect over WebSocket", "error", err)
		}
	}

	a := &App{cfg: cfg, log: log, data: data, agent: agent, outbox: box,
		lobby: rooms, city: zone, ws: sockets, memory: memory, cheat: cheatPlugin, certs: certs}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /multiplayer/healthz", a.health)
	mux.Handle("GET /multiplayer/ws", sockets)
	mux.Handle("POST /multiplayer/offer", sockets.OfferHandler())
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		apierr.WriteError(w, apierr.New(http.StatusNotFound, "NOT_FOUND"))
	})
	a.handler = cfg.Network.CORS(mux)
	return a, nil
}

// Handler serves /multiplayer/healthz, /multiplayer/ws and /multiplayer/offer.
func (a *App) Handler() http.Handler { return a.handler }

// Lobby exposes the room authority (tests).
func (a *App) Lobby() *lobby.Lobby { return a.lobby }

// City exposes the city zone (its admin methods, tests).
func (a *App) City() *city.Service { return a.city }

// health reports the Java healthz fields plus load figures for monitoring
// (DESIGN.md 4.5): open sockets, hello'd players, rooms, the live heap, the
// undelivered outbox records and whether outbox writes are failing.
func (a *App) health(w http.ResponseWriter, _ *http.Request) {
	players, rooms := a.lobby.Counts()
	apierr.WriteJSON(w, http.StatusOK, struct {
		ProtocolVersion    int    `json:"protocolVersion"`
		Ruleset            string `json:"ruleset"`
		Transport          string `json:"transport"`
		Service            string `json:"service"`
		NodeID             string `json:"nodeId"`
		Connections        int    `json:"connections"`
		Players            int    `json:"players"`
		Rooms              int    `json:"rooms"`
		HeapMB             uint64 `json:"heapMB"`
		OutboxPending      int    `json:"outboxPending"`
		OutboxWriteFailing bool   `json:"outboxWriteFailing"`
		// WebRTC: the node also answers /multiplayer/offer (data channels).
		WebRTC bool `json:"webrtc"`
	}{contract.ProtocolVersion, contract.Ruleset, "websocket", "game", a.cfg.NodeID,
		a.ws.Connections(), players, rooms, a.memory.heapBytes() >> 20,
		a.outbox.Len(), a.outbox.WriteFailing(), a.ws.WebRTCEnabled()})
}

// Start registers the node with the data service (immediately, then every
// heartbeat interval) and starts delivering the outbox.
//
// Before the first heartbeat it removes the nickname claims a previous run
// of this node ID may have left (a crash or kill skips the leave at
// shutdown): the first heartbeat re-registers the node, after which those
// claims look alive and would refuse every reconnecting player for up to 30
// seconds. Run calls Start before serving, so no claim of this run exists
// yet. Two live processes must therefore never share a node ID.
func (a *App) Start() {
	leaveCtx, cancelLeave := context.WithTimeout(context.Background(), 2*time.Second)
	if err := a.agent.Leave(leaveCtx); err != nil {
		a.log.Warn("could not clear nickname claims of a previous run", "node", a.cfg.NodeID, "error", err)
	}
	cancelLeave()
	ctx, cancel := context.WithCancel(context.Background())
	a.agentCancel = cancel
	a.agentDone = make(chan struct{})
	go func() {
		defer close(a.agentDone)
		a.agent.Run(ctx)
	}()
	a.outbox.Start()
	a.city.Start()
}

// Shutdown closes every WebSocket with 1001, leaves the cluster and flushes
// the outbox for at most 5 seconds; what is left stays on disk. Later calls
// return the first result.
func (a *App) Shutdown(ctx context.Context) error {
	a.shutdownOnce.Do(func() { a.shutdownErr = a.shutdown(ctx) })
	return a.shutdownErr
}

func (a *App) shutdown(ctx context.Context) error {
	var errs []error
	closeCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	if err := a.ws.Shutdown(closeCtx); err != nil {
		errs = append(errs, fmt.Errorf("close WebSockets: %w", err))
	}
	cancel()
	a.city.Close()
	a.lobby.Close()
	if a.agentCancel != nil {
		a.agentCancel()
		<-a.agentDone
	}
	if err := a.agent.Leave(ctx); err != nil {
		a.log.Warn("leave cluster failed", "error", err)
	}
	flushCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if err := a.outbox.Close(flushCtx); err != nil {
		errs = append(errs, fmt.Errorf("flush outbox: %w", err))
	}
	if a.cheat != nil {
		if err := a.cheat.Close(ctx); err != nil {
			errs = append(errs, fmt.Errorf("close anti-cheat plugin: %w", err))
		}
	}
	return errors.Join(errs...)
}

// loadAntiCheat loads the anti-cheat plugin (KART_ANTICHEAT_PLUGIN or the
// default places; ANTICHEAT.md), nil when there is none.
func loadAntiCheat(cfg config.Config, log *slog.Logger) (*plugin.Plugin, error) {
	executable, _ := os.Executable()
	path, err := plugin.Find(cfg.AntiCheatPlugin, executable)
	if err != nil {
		return nil, err
	}
	if path == "" {
		log.Info("no anti-cheat plugin: motion frames are only validated (KART_ANTICHEAT_PLUGIN)")
		return nil, nil
	}
	loaded, err := plugin.Load(context.Background(), path, cfg.AntiCheatEnv, log)
	if err != nil {
		return nil, err
	}
	log.Info("anti-cheat plugin loaded", "path", path, "name", loaded.Name, "version", loaded.Version,
		"mode", loaded.Mode)
	return loaded, nil
}

// Run listens on the configured address until ctx ends, then shuts down.
func (a *App) Run(ctx context.Context) error {
	listener, err := net.Listen("tcp", a.cfg.ListenAddr())
	if err != nil {
		return err
	}
	if a.certs != nil {
		// HTTP/1.1 only: WebSockets upgrade over it, never over HTTP/2.
		listener = tls.NewListener(listener, &tls.Config{GetCertificate: a.certs.certificate,
			MinVersion: tls.VersionTLS12, NextProtos: []string{"http/1.1"}})
	}
	server := &http.Server{
		Handler:           a.handler,
		ReadHeaderTimeout: 10 * time.Second,
		IdleTimeout:       120 * time.Second,
		ErrorLog:          slog.NewLogLogger(a.log.Handler(), slog.LevelWarn),
	}
	a.Start()
	a.log.Info("game node listening", "addr", listener.Addr().String(), "node", a.cfg.NodeID, "tls", a.certs != nil,
		"origin", a.cfg.PublicOrigin, "data", a.cfg.DataInternalURL, "capacity", a.cfg.MaxPlayers,
		"maxConnections", a.cfg.MaxConnections, "maxRooms", a.cfg.MaxRooms,
		"memoryLimitMB", a.cfg.MemoryLimitMB, "allowGuests", a.cfg.AllowGuests,
		"webrtc", a.ws.WebRTCEnabled(), "webrtcUDPPort", a.cfg.WebRTCUDPPort,
		"city", a.cfg.City, "cityLines", a.cfg.CityLines, "cityLinePlayers", a.cfg.CityLinePlayers)
	served := make(chan error, 1)
	go func() { served <- server.Serve(listener) }()

	select {
	case err = <-served:
	case <-ctx.Done():
	}
	a.log.Info("game node shutting down")
	stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if shutdownErr := server.Shutdown(stopCtx); shutdownErr != nil {
		a.log.Warn("HTTP shutdown", "error", shutdownErr)
	}
	shutdownErr := a.Shutdown(context.Background())
	if errors.Is(err, http.ErrServerClosed) {
		err = nil
	}
	return errors.Join(err, shutdownErr)
}

// recorder writes the lobby's durable records to the outbox.
type recorder struct {
	box *outbox.Outbox
	log *slog.Logger
}

// SaveRules queues the room's rules; a newer save of the same room replaces
// an older one that has not been delivered (the data service keeps only the
// newest), so rule changes cannot flood the outbox.
func (r recorder) SaveRules(req contract.RoomRulesRequest) {
	err := r.box.EnqueueLatest("room-rules", "rules:"+req.RoomID, contract.PathRoomRules, req)
	if err != nil && !errors.Is(err, outbox.ErrBacklog) { // the outbox logs refusals itself
		r.log.Error("room rules not queued", "room", req.RoomID, "error", err)
	}
}

func (r recorder) SaveRace(req contract.RaceSettlement) {
	if err := r.box.Enqueue("race", contract.PathRaces, req); err != nil {
		r.log.Error("race settlement not queued", "race", req.RaceID, "error", err)
	}
}

// SaveAntiCheat queues an anti-cheat record (ANTICHEAT.md 4). A kick ends
// the racer's session, so a client can cause at most one record per
// session, and in log mode one per check and race.
func (r recorder) SaveAntiCheat(req contract.AntiCheatReport) {
	if err := r.box.Enqueue("anti-cheat", contract.PathAntiCheat, req); err != nil {
		r.log.Error("anti-cheat record not queued", "player", req.PlayerID, "check", req.Code, "error", err)
	}
}

// raceHost fetches the rooms the global lobby hands this node and gives
// them back through the outbox, after their settlements.
type raceHost struct {
	data   *cluster.DataClient
	box    *outbox.Outbox
	nodeID string
	log    *slog.Logger
}

func (h raceHost) Claim(ctx context.Context, handoffID string) (contract.RoomHandoff, error) {
	var handoff contract.RoomHandoff
	err := h.data.Call(ctx, contract.PathRoomClaim, contract.RoomClaimRequest{NodeID: h.nodeID, HandoffID: handoffID},
		&handoff)
	return handoff, err
}

// CheckLobbyPlayer requires an explicit confirmation before the node can
// replace an existing race or city connection.
func (h raceHost) CheckLobbyPlayer(ctx context.Context, playerID, accountID string) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	var result contract.OK
	err := h.data.Call(ctx, contract.PathLobbyPlayerCheck, contract.LobbyPlayerCheckRequest{
		NodeID: h.nodeID, PlayerID: playerID, AccountID: accountID,
	}, &result)
	if refused, ok := apierr.As(err); ok && refused.Code == "SESSION_REPLACED" {
		return refused
	}
	if err != nil || !result.OK {
		return apierr.New(http.StatusServiceUnavailable, "DATA_SERVICE_UNAVAILABLE")
	}
	return nil
}

func (h raceHost) Return(req contract.RoomReturnRequest) {
	if err := h.box.Enqueue("room-return", contract.PathRoomReturn, req); err != nil {
		h.log.Error("room return not queued", "handoff", req.HandoffID, "error", err)
	}
}
