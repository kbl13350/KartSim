// Package contract is the internal API between game nodes and the single
// data service. Only the data service talks to MySQL and Redis; game nodes
// call these endpoints on the data service's internal listener.
//
// Every request is a POST with a JSON body and the header
// ClusterKeyHeader: <KART_CLUSTER_SECRET>. Errors use {"error": code} with
// the HTTP status of the apierr package.
package contract

import (
	"encoding/json"
	"math"
)

const (
	ClusterKeyHeader = "X-Kart-Cluster-Key"
	// NodeKeyHeader carries a node's own key (nodekey package) instead of
	// the cluster secret. Such a node may only act as itself.
	NodeKeyHeader = "X-Kart-Node-Key"
	// NodePathPrefix also serves the API below it for nodes with their own
	// key: on the internal listener and on the public one, where a reverse
	// proxy already forwards /multiplayer/ (NODE.md).
	NodePathPrefix = "/multiplayer"

	PathNodeRegister    = "/internal/v1/nodes/register"
	PathHeartbeat       = "/internal/v1/nodes/heartbeat"
	PathNodeLeave       = "/internal/v1/nodes/leave"
	PathPresenceClaim   = "/internal/v1/presence/claim"
	PathPresenceRelease = "/internal/v1/presence/release"
	PathRoomRules       = "/internal/v1/room-rules"
	PathRaces           = "/internal/v1/races"
	PathEquipmentVerify = "/internal/v1/equipment/verify"
	PathAntiCheat       = "/internal/v1/anti-cheat"

	// ProtocolVersion is 40 since motion frames name racers by room slot
	// (game/lobby/motion.go); the release is 39.
	ProtocolVersion = 40
	Ruleset         = "launcher-room-v1"
)

// CityRoomPrefix starts OnlinePlayer.Room for a player in the 卡丁城
// ("city:<line>").
const CityRoomPrefix = "city:"

// Device types for the admin console's online list.
const (
	DeviceMobile  = "mobile"
	DeviceDesktop = "desktop"
)

// OnlinePlayer is one hello'd WebSocket session on a game node.
type OnlinePlayer struct {
	PlayerID string `json:"playerId"`
	Name     string `json:"name"`
	// Device is a display hint for this connection, absent on older nodes.
	Device string `json:"device,omitempty"`
	// Room is the name of the room the player is in, or CityRoomPrefix and
	// the line in the 卡丁城; absent in the lobby and from older nodes. The
	// admin console shows it and the global lobby counts the city players
	// with it (GLOBAL_LOBBY.md 卡丁城).
	Room string `json:"room,omitempty"`
	// AccountID is the account the player claimed at hello; absent for
	// guests and from older nodes. The data service rebuilds the node's
	// account mapping from it when Redis lost it (a restart or a flush).
	AccountID string `json:"accountId,omitempty"`
	// Lobby marks a session whose nickname and account the global lobby
	// holds (a race or city ticket, GLOBAL_LOBBY.md): the node neither
	// claims nor refreshes them, and the data service reports it as a
	// conflict once the lobby no longer holds them for this player.
	Lobby bool `json:"lobby,omitempty"`
}

// HeartbeatRequest registers or refreshes a game node (every 5 s). Origin is
// the public HTTP(S) origin browsers use for the node's WebSocket; empty means
// "same origin as the data service" (a reverse proxy routes /multiplayer/ws).
type HeartbeatRequest struct {
	NodeID          string         `json:"nodeId"`
	Name            string         `json:"name"`
	Origin          string         `json:"origin"`
	Capacity        int            `json:"capacity"`
	Rooms           int            `json:"rooms"`
	Players         []OnlinePlayer `json:"players"`
	StartedAt       int64          `json:"startedAt"`
	ProtocolVersion int            `json:"protocolVersion"`
	// Stats are the node's load figures for the admin console; absent from
	// older nodes.
	Stats *NodeStats `json:"stats,omitempty"`
}

// NodeStats are a game node's process and load figures (ADMIN.md 2): the
// heap in use, goroutines, open client connections, rooms currently racing
// (loading, countdown or racing) and the build version. HeapMB is rounded
// to 0.1 MB; older nodes send whole numbers, which decode the same. (A data
// service older than this field's float type refuses a fractional value,
// so data services are updated before game nodes.)
type NodeStats struct {
	HeapMB      float64 `json:"heapMB"`
	Goroutines  int     `json:"goroutines"`
	Connections int     `json:"connections"`
	Races       int     `json:"races"`
	Version     string  `json:"version"`
}

// RoundMB is a byte count in MB rounded to 0.1 (NodeStats.HeapMB and the
// data service's own heap), so an idle process shows 0.6 MB instead of 0.
func RoundMB(bytes uint64) float64 {
	return math.Round(float64(bytes)/(1<<20)*10) / 10
}

// HeartbeatResponse confirms the registration.
type HeartbeatResponse struct {
	Accepted   bool   `json:"accepted"`
	DataNode   string `json:"dataNode"`
	ServerTime int64  `json:"serverTime"`
	// Conflicts lists player IDs from the request whose nickname claim is
	// now held by another node (e.g. after this node's registration lapsed).
	// The node must disconnect those sessions.
	Conflicts []string `json:"conflicts,omitempty"`
	// ExpRate and LucciRate are the data service's KART_EXP_RATE and
	// KART_LUCCI_RATE. RaceSettlement.Rewards stay the base amounts (the data
	// service applies the rates when it credits them); the node multiplies
	// the race.rewards it shows players by the latest rates it received
	// (rewards.ApplyRate), so they see what is credited. Absent from an older
	// data service: the node keeps showing base amounts (rates 1).
	ExpRate   *float64 `json:"expRate,omitempty"`
	LucciRate *float64 `json:"lucciRate,omitempty"`
	// RaceBonus is the admin-set grant every finished online race adds
	// (ECONOMY.md 2.4). The node shows it in race.rewards for the racers it
	// rewards as finishers; the data service credits it from its own
	// settings for the settlement entries marked finished. Absent from an
	// older data service: nothing extra is shown.
	RaceBonus *CurrencyAmounts `json:"raceBonus,omitempty"`
	// DisabledTrackIDs applies to future random draws only. nil means an older
	// data service supplied no setting; an empty array explicitly enables all.
	DisabledTrackIDs *[]string `json:"disabledTrackIds,omitempty"`
}

// CurrencyAmounts is an amount of each currency (点券, 金币, K币).
type CurrencyAmounts struct {
	Coupon int64 `json:"coupon"`
	Lucci  int64 `json:"lucci"`
	Koin   int64 `json:"koin"`
}

// MaxCurrencyGrant bounds each amount of an admin-set grant (the
// registration and per-race grants of ECONOMY.md 2.3/2.4).
const MaxCurrencyGrant = 1_000_000_000

// NodeRegisterRequest is a keyed node's first call: it learns who it is.
type NodeRegisterRequest struct {
	ProtocolVersion int    `json:"protocolVersion"`
	Version         string `json:"version,omitempty"`
}

// NodeRegistration is what the console set for the node and what it needs
// to run: its ID and name, the browser origin if the admin set one (else
// the node uses its own or ObservedIP), the data node of the tickets and the
// node's ticket key.
type NodeRegistration struct {
	NodeID    string `json:"nodeId"`
	Name      string `json:"name"`
	Origin    string `json:"origin,omitempty"`
	DataNode  string `json:"dataNode"`
	TicketKey string `json:"ticketKey"`
	// ObservedIP is the node's address as the data service sees it.
	ObservedIP string `json:"observedIp,omitempty"`
	// PageHosts are the hosts the data service trusts (its KART_LAN_HOSTS
	// and public origin): the game page is served from one of them, so the
	// node accepts browser connections from them too.
	PageHosts  []string `json:"pageHosts,omitempty"`
	ServerTime int64    `json:"serverTime"`
}

// LobbyNodeID is the global lobby's place in the node registry
// (GLOBAL_LOBBY.md): the data service registers its lobby under it, so its
// nickname and account claims look like a node's. No game node may use it.
const LobbyNodeID = "lobby"

// Paths for players and rooms handed from the global lobby to a game node.
const (
	PathLobbyPlayerCheck = "/internal/v1/lobby/player-check"
	PathRoomClaim        = "/internal/v1/rooms/claim"
	PathRoomReturn       = "/internal/v1/rooms/return"
)

// RoomState is a waiting room as it moves between the global lobby and a
// game node: the room's settings and members without the race.
type RoomState struct {
	TierSeason      int             `json:"tierSeason,omitempty"`
	TierAt          int64           `json:"tierAt,omitempty"`
	RoomID          string          `json:"roomId"`
	Name            string          `json:"name"`
	Password        string          `json:"password,omitempty"`
	Mode            string          `json:"mode"`
	ChannelName     string          `json:"channelName"`
	Gameplay        string          `json:"gameplay"`
	ResourceVersion string          `json:"resourceVersion"`
	Capacity        int             `json:"capacity"`
	Speed           int             `json:"speed"`
	HostID          string          `json:"hostId"`
	TrackID         string          `json:"trackId,omitempty"`
	RandomTrackCode *int            `json:"randomTrackCode,omitempty"`
	Revision        int             `json:"revision"`
	RaceError       string          `json:"raceError,omitempty"`
	RandomTeam      bool            `json:"randomTeam,omitempty"`
	ClosedSlots     []int           `json:"closedSlots,omitempty"`
	Chat            json.RawMessage `json:"chat,omitempty"`
	ChatSequence    int             `json:"chatSequence"`
	Members         []RoomMember    `json:"members"`
}

// RoomMember is one member of a RoomState.
type RoomMember struct {
	GM        bool            `json:"gm,omitempty"`
	PlayerID  string          `json:"playerId"`
	Name      string          `json:"name"`
	AccountID string          `json:"accountId,omitempty"`
	Slot      int             `json:"slot"`
	Ready     bool            `json:"ready"`
	Team      int             `json:"team,omitempty"`
	Equipment json.RawMessage `json:"equipment,omitempty"`
	Initial   *string         `json:"initial,omitempty"`
	Device    string          `json:"device,omitempty"` // DeviceMobile or ""
	Changing  bool            `json:"changing,omitempty"`
}

// RoomClaimRequest is a game node asking for the room a race ticket names
// (the first racer's hello brings it).
type RoomClaimRequest struct {
	NodeID    string `json:"nodeId"`
	HandoffID string `json:"handoffId"`
}

// RoomHandoff is a room the lobby handed to a node to race: its state when
// the host started, and each account's item changers from the check made
// at start (item races, ITEM_MODE.md C.6).
type RoomHandoff struct {
	HandoffID string              `json:"handoffId"`
	Room      RoomState           `json:"room"`
	Changers  map[string]Changers `json:"changers,omitempty"`
}

// RoomReturnRequest gives a room back to the lobby when its race is over
// (everyone back in the room, or the race cancelled). Room is nil when
// every racer left.
type RoomReturnRequest struct {
	NodeID    string     `json:"nodeId"`
	HandoffID string     `json:"handoffId"`
	Room      *RoomState `json:"room,omitempty"`
}

// NodeLeaveRequest removes a node and its presence claims on shutdown.
type NodeLeaveRequest struct {
	NodeID string `json:"nodeId"`
}

// LobbyPlayerCheckRequest checks that the global lobby still holds the
// account for this player before a race or city connection replaces an
// older one. It never reserves or refreshes presence.
type LobbyPlayerCheckRequest struct {
	NodeID    string `json:"nodeId"`
	PlayerID  string `json:"playerId"`
	AccountID string `json:"accountId"`
}

// PresenceClaimRequest reserves a live nickname cluster-wide at hello.
// Guest claims are also checked against account nicknames.
// Errors: 400 INVALID_GUEST_NAME, 400 INVALID_ACCOUNT_ID (malformed id, or
// a guest claim carrying one), 409 NICKNAME_TAKEN, 409 ACCOUNT_ONLINE.
type PresenceClaimRequest struct {
	NodeID   string `json:"nodeId"`
	PlayerID string `json:"playerId"`
	Name     string `json:"name"`
	Guest    bool   `json:"guest"`
	// AccountID, for account players, is also reserved cluster-wide so one
	// account has at most one live session (409 ACCOUNT_ONLINE otherwise),
	// even after a rename.
	AccountID string `json:"accountId,omitempty"`
}

// PresenceReleaseRequest frees the nickname when the WebSocket closes.
type PresenceReleaseRequest struct {
	NodeID    string `json:"nodeId"`
	PlayerID  string `json:"playerId"`
	Name      string `json:"name"`
	AccountID string `json:"accountId,omitempty"`
}

// OK is the body of a successful call without other data.
type OK struct {
	OK bool `json:"ok"`
}

// RoomRulesRequest upserts the saved rules of one room. UpdatedAt is Unix
// milliseconds; an older update never overwrites a newer one.
type RoomRulesRequest struct {
	NodeID    string          `json:"nodeId"`
	RoomID    string          `json:"roomId"`
	Rules     json.RawMessage `json:"rules"`
	UpdatedAt int64           `json:"updatedAt"`
}

// AntiCheatReport is one anomaly the game node's anti-cheat found
// (ANTICHEAT.md): a racer it kicked, or with KART_ANTICHEAT=log only
// noted. The data service stores it idempotently by EventID.
type AntiCheatReport struct {
	NodeID    string `json:"nodeId"`
	EventID   string `json:"eventId"`
	PlayerID  string `json:"playerId"`
	AccountID string `json:"accountId,omitempty"` // "" for a guest
	Name      string `json:"name"`
	RoomID    string `json:"roomId,omitempty"`
	RaceID    string `json:"raceId,omitempty"`
	TrackID   string `json:"trackId,omitempty"`
	Gameplay  string `json:"gameplay,omitempty"`
	// Code names the check (defined by the anti-cheat plugin), Detail the
	// measured values.
	Code   string `json:"code"`
	Detail string `json:"detail"`
	// Action is AntiCheatKick or AntiCheatLog.
	Action string `json:"action"`
	At     int64  `json:"at"`
}

// Anti-cheat actions: the racer was kicked, or only logged.
const (
	AntiCheatKick = "kick"
	AntiCheatLog  = "log"
)

// RaceResult is one ranked racer of a finished race.
type RaceResult struct {
	Left       bool   `json:"left,omitempty"`
	Boosts     int    `json:"boosts,omitempty"`
	WaterUses  int    `json:"waterUses,omitempty"`
	WaterHits  int    `json:"waterHits,omitempty"`
	RocketHits int    `json:"rocketHits,omitempty"`
	PlayerID   string `json:"playerId"`
	AccountID  string `json:"accountId,omitempty"`
	Name       string `json:"name"`
	Rank       int    `json:"rank"`
	ElapsedMs  *int   `json:"elapsedMs"`
	Points     int    `json:"points"`
	// DistanceMeters is how far along the track the racer got: the
	// furthest route progress its motion frames reported while racing,
	// bounded by the time since the start (the distance careers).
	DistanceMeters int `json:"distanceMeters,omitempty"`
	// Titles are an item race racer's result titles (client/ITEM_MODE.md
	// C.9: perfectAim, ironWall, …), as race.results shows them.
	Titles []string `json:"titles,omitempty"`
}

// RaceSettlement is sent once per finished race. Snapshot is the outcome
// document stored in race_outcomes ({"roomId","mode","gameplay","race"}).
// The data service stores it idempotently by RaceID.
type RaceSettlement struct {
	NodeID   string          `json:"nodeId"`
	RaceID   string          `json:"raceId"`
	RoomID   string          `json:"roomId"`
	Mode     string          `json:"mode"`
	Gameplay string          `json:"gameplay"`
	TrackID  string          `json:"trackId"`
	Snapshot json.RawMessage `json:"snapshot"`
	Results  []RaceResult    `json:"results"`
	// Rewards holds one entry per racer the node rewarded, computed with
	// internal/shared/rewards (ECONOMY.md 2.1) for every gameplay mode,
	// including roadblock races that have no ranked Results. The data
	// service credits AccountID entries, applying daily caps and level-ups.
	Rewards []RaceReward `json:"rewards,omitempty"`
	// ExpRate and LucciRate are the rates the node used for the rewards it
	// showed players (from its latest heartbeat). The data service credits
	// with them when present and within its allowed range, so the shown and
	// credited amounts match even if the configured rates changed meanwhile.
	ExpRate    *float64 `json:"expRate,omitempty"`
	LucciRate  *float64 `json:"lucciRate,omitempty"`
	FinishedAt int64    `json:"finishedAt"`
	// Consumed are the consumables racers used up in the race (an item
	// race's changer cards, client/ITEM_MODE.md C.6). The data service
	// takes them from the accounts' inventories in the settlement's
	// transaction (never below 0, once per RaceID).
	Consumed []ConsumedItem `json:"consumed,omitempty"`
}

// RaceReward is the experience and lucci one racer earned in a race.
type RaceReward struct {
	PlayerID  string `json:"playerId"`
	AccountID string `json:"accountId,omitempty"`
	Exp       int    `json:"exp"`
	Lucci     int    `json:"lucci"`
	// BonusLucci is an item race's in-race lucci (client/ITEM_MODE.md C.8,
	// at most MaxBonusLucci): credited on top of Lucci, without the rate
	// (race.rewards shows the sum).
	BonusLucci int `json:"bonusLucci,omitempty"`
	// Finished says the node rewarded the racer as a finisher (ECONOMY.md
	// 2.1; everyone in a roadblock race): the data service adds the
	// admin-set per-race grant (ECONOMY.md 2.4) to such entries.
	Finished bool `json:"finished,omitempty"`
}

// MaxBonusLucci bounds a racer's in-race lucci in one race.
const MaxBonusLucci = 200

// The item changer cards (category 7 slotChanger, client/ITEM_MODE.md C.6).
const (
	CategoryChanger = 7
	// ItemSlotChanger is the 道具换位卡 (counted), ItemItemChanger the
	// 道具变更卡 (counted); ItemItemVoucher the 道具变更卡使用券 and
	// ItemSlotVoucher the 道具换位卡使用券 (rentals: unlimited while valid).
	ItemSlotChanger = 1
	ItemItemChanger = 2
	ItemItemVoucher = 3
	ItemSlotVoucher = 4
)

// ConsumedItem is how many of an inventory item one racer used up.
type ConsumedItem struct {
	PlayerID  string `json:"playerId"`
	AccountID string `json:"accountId"`
	Category  int    `json:"category"`
	ItemID    int    `json:"itemId"`
	Count     int    `json:"count"`
}

// RaceSettlementResponse reports whether the race was new.
type RaceSettlementResponse struct {
	Stored    bool `json:"stored"`
	Duplicate bool `json:"duplicate"`
}

// GameServer is one entry of the public GET /multiplayer/game-servers list.
// Origin is null when the node is reached through the data service origin.
type GameServer struct {
	NodeID   string  `json:"nodeId"`
	Name     string  `json:"name"`
	Origin   *string `json:"origin"`
	Players  int     `json:"players"`
	Rooms    int     `json:"rooms"`
	Capacity int     `json:"capacity"`
	Full     bool    `json:"full"`
}

// GameServerList is the body of GET /multiplayer/game-servers.
type GameServerList struct {
	DataNode string       `json:"dataNode"`
	Servers  []GameServer `json:"servers"`
}

// TicketRequest is the body of POST /multiplayer/game-servers/ticket.
type TicketRequest struct {
	NodeID string `json:"nodeId"`
}

// TicketResponse hands the browser a one-time entry ticket for one node.
type TicketResponse struct {
	Ticket    string  `json:"ticket"`
	NodeID    string  `json:"nodeId"`
	Origin    *string `json:"origin"`
	DataNode  string  `json:"dataNode"`
	ExpiresAt int64   `json:"expiresAt"`
}

// EquipmentVerifyRequest asks whether an account owns every non-zero item in
// an equipment document (the multiplayer hello/create/join/equipment JSON).
// Game nodes call it before admitting equipment into a room.
type EquipmentVerifyRequest struct {
	AccountID string          `json:"accountId"`
	Equipment json.RawMessage `json:"equipment"`
}

// EquipmentSlot names one equipped item the account does not own.
type EquipmentSlot struct {
	Slot   int `json:"slot"`
	ItemID int `json:"itemId"`
}

// EquipmentVerifyResponse is 200 with OK=true, or 409 ITEM_NOT_OWNED with
// the offending slots in Missing.
type EquipmentVerifyResponse struct {
	OK      bool            `json:"ok"`
	Missing []EquipmentSlot `json:"missing,omitempty"`
	// ValidUntil is the earliest expiry (Unix ms) among the checked items
	// that are rentals; absent when all are permanent. A node must not reuse
	// a positive answer after this time.
	ValidUntil *int64 `json:"validUntil,omitempty"`
	// Changers are the account's item changer cards, which an item race
	// reads from the check made at its start.
	Changers *Changers `json:"changers,omitempty"`
}

// Changers are an account's item changer cards (client/ITEM_MODE.md C.6):
// Slot the 道具换位卡 (7:1) count and Item the 道具变更卡 (7:2) count, each
// -1 while the account holds an unexpired voucher (7:4 / 7:3), whose expiry
// (Unix ms; absent for a permanent one) is SlotUntil / ItemUntil.
type Changers struct {
	Slot      int    `json:"slot"`
	Item      int    `json:"item"`
	SlotUntil *int64 `json:"slotUntil,omitempty"`
	ItemUntil *int64 `json:"itemUntil,omitempty"`
}
