//go:build darwin || linux

package ws

import (
	"bufio"
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"math"
	"net"
	"net/http"
	"os"
	"os/exec"
	"strconv"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/pion/ice/v4"
	"github.com/pion/webrtc/v4"

	"kartsim/internal/game/lobby"
	"kartsim/internal/shared/netcfg"
)

// KART_CAPACITY_LOAD=48 go test -count=1 -run '^TestCapacityLoad$' -v ./internal/game/ws
// Compare equal racer counts in 3-, 4- and 8-player rooms. Only the node process
// is metered. No real tickets, database, heartbeat, plugins or public network.
// This measures relative relay cost on this host, not production capacity.
func TestCapacityLoad(t *testing.T) {
	if os.Getenv("KART_CAPACITY_LOAD") == "" || testing.Short() {
		t.Skip("opt-in loopback load test")
	}
	if os.Getenv("KART_CAPACITY_CHILD") == "1" {
		serveCapacityNode(t)
		return
	}
	n, err := strconv.Atoi(os.Getenv("KART_CAPACITY_LOAD"))
	if err != nil || n < 24 || n > 240 || n%24 != 0 {
		t.Fatal("KART_CAPACITY_LOAD must be a multiple of 24 in [24,240]")
	}
	cost := map[int]float64{}
	for _, size := range []int{3, 4, 8} {
		t.Run(fmt.Sprintf("room%d", size), func(t *testing.T) {
			cost[size] = measureCapacity(t, n, size)
		})
	}
	if !t.Failed() && len(cost) == 3 {
		t.Logf("node CPU per input frame, 3/8=%.3f, 4/8=%.3f", cost[3]/cost[8], cost[4]/cost[8])
	}
}

func capacityEngine() webrtc.SettingEngine {
	var e webrtc.SettingEngine
	e.SetNetworkTypes([]webrtc.NetworkType{webrtc.NetworkTypeUDP4})
	e.SetIncludeLoopbackCandidate(true)
	e.SetIPFilter(net.IP.IsLoopback)
	e.SetICEMulticastDNSMode(ice.MulticastDNSModeDisabled)
	return e
}

// Bind both signaling and the shared UDP socket exclusively to loopback.
// stdin is the parent process's sampling pipe. EOF also stops this server
// if its parent is interrupted.
func serveCapacityNode(t *testing.T) {
	l := lobby.New(lobby.Options{NodeID: "loopback", Presence: nopPresence{}, Tickets: anyTickets{}, AllowGuests: true})
	s := NewServer(l, netcfg.LoopbackOnly(), Options{Logger: slog.New(slog.NewTextHandler(io.Discard, nil))})
	udp, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	mux := ice.NewUDPMuxDefault(ice.UDPMuxParams{UDPConn: udp})
	e := capacityEngine()
	e.SetICEUDPMux(mux)
	s.rtc, s.rtcMux = webrtc.NewAPI(webrtc.WithSettingEngine(e)), mux
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	httpServer := &http.Server{Handler: s.OfferHandler(), ReadTimeout: 5 * time.Second}
	go httpServer.Serve(ln)
	defer func() {
		httpServer.Close()
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		_ = s.Shutdown(ctx)
	}()
	fmt.Println(ln.Addr().(*net.TCPAddr).Port)
	input := bufio.NewScanner(os.Stdin)
	for input.Scan() {
		var r syscall.Rusage
		if err := syscall.Getrusage(syscall.RUSAGE_SELF, &r); err != nil {
			t.Fatal(err)
		}
		fmt.Println(r.Utime.Nano()+r.Stime.Nano(), s.Connections())
	}
}

func capacityNode(t *testing.T, players int) (string, func() time.Duration) {
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(exe, "-test.run=^TestCapacityLoad$", "-test.timeout=2m")
	cmd.Env = append(os.Environ(), "KART_CAPACITY_CHILD=1")
	cmd.Stderr = os.Stderr
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		in.Close()
		body, _ := io.ReadAll(out)
		if err := cmd.Wait(); err != nil {
			t.Errorf("node: %v %s", err, body)
		}
	})
	reader := bufio.NewReader(out)
	var port int
	if _, err := fmt.Fscanln(reader, &port); err != nil || port <= 0 || port > 65535 {
		t.Fatalf("starting local node: %v", err)
	}
	return fmt.Sprintf("http://127.0.0.1:%d/multiplayer/offer", port), func() time.Duration {
		fmt.Fprintln(in, "cpu")
		var ns int64
		var count int
		if _, err := fmt.Fscanln(reader, &ns, &count); err != nil || count != players {
			t.Fatalf("sampling node CPU: %v, connections=%d want=%d", err, count, players)
		}
		return time.Duration(ns)
	}
}

// Like dialRTC, but restrict both ICE peers to loopback and consume motion
// continuously, so the driver's receive queue never stops the SCTP reader.
func capacityPeer(t *testing.T, url string, receive func(webrtc.DataChannelMessage)) *rtcClient {
	pc, err := webrtc.NewAPI(webrtc.WithSettingEngine(capacityEngine())).NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = pc.Close() })
	yes, no := true, false
	zero, one := uint16(0), uint16(1)
	control, err := pc.CreateDataChannel("control", &webrtc.DataChannelInit{Negotiated: &yes, ID: &zero, Ordered: &yes})
	if err != nil {
		t.Fatal(err)
	}
	motion, err := pc.CreateDataChannel("motion", &webrtc.DataChannelInit{Negotiated: &yes, ID: &one, Ordered: &no, MaxRetransmits: &zero})
	if err != nil {
		t.Fatal(err)
	}
	c := &rtcClient{pc: pc, control: control, motion: motion, texts: make(chan map[string]any, 64)}
	opened := make(chan struct{})
	control.OnOpen(func() { close(opened) })
	control.OnMessage(func(m webrtc.DataChannelMessage) {
		var v map[string]any
		if json.Unmarshal(m.Data, &v) == nil && v["requestId"] != nil {
			c.texts <- v
		}
	})
	motion.OnMessage(receive)
	offer, err := pc.CreateOffer(nil)
	if err != nil {
		t.Fatal(err)
	}
	done := webrtc.GatheringCompletePromise(pc)
	if err := pc.SetLocalDescription(offer); err != nil {
		t.Fatal(err)
	}
	<-done
	body, err := json.Marshal(pc.LocalDescription())
	if err != nil {
		t.Fatal(err)
	}
	client := http.Client{Timeout: 10 * time.Second}
	resp, err := client.Post(url, "application/json", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var answer webrtc.SessionDescription
	if err := json.NewDecoder(resp.Body).Decode(&answer); err != nil || resp.StatusCode != 200 {
		t.Fatalf("local offer: HTTP %d, %v", resp.StatusCode, err)
	}
	if err := pc.SetRemoteDescription(answer); err != nil {
		t.Fatal(err)
	}
	select {
	case <-opened:
	case <-time.After(10 * time.Second):
		t.Fatal("control channel did not open")
	}
	return c
}

func capacityRace(t *testing.T, group []*rtcClient) byte {
	request := func(c *rtcClient, command string, fields map[string]any) map[string]any {
		fields["type"], fields["requestId"] = command, command
		b, err := json.Marshal(fields)
		if err != nil {
			t.Fatal(err)
		}
		m := c.request(t, string(b))
		if m["type"] != "room" {
			t.Fatalf("%s: %v", command, m)
		}
		return m["room"].(map[string]any)
	}
	room := request(group[0], "create", map[string]any{"name": "Load", "capacity": len(group),
		"channelName": "speedIndiCombine", "mode": "individual", "speed": 7, "speedVersion": "国服"})
	id := room["roomId"]
	for _, c := range group[1:] {
		room = request(c, "join", map[string]any{"roomId": id})
	}
	for _, c := range group[1:] {
		room = request(c, "ready", map[string]any{"roomId": id, "ready": true, "revision": room["revision"]})
	}
	room = request(group[0], "start", map[string]any{"roomId": id, "revision": room["revision"]})
	race := room["race"].(map[string]any)["raceId"].(string)
	for _, c := range group {
		request(c, "loaded", map[string]any{"roomId": id, "raceId": race})
	}
	tag, err := strconv.ParseUint(race[:2], 16, 8)
	if err != nil {
		t.Fatal(err)
	}
	return byte(tag)
}

func measureCapacity(t *testing.T, n, size int) float64 {
	const step = 64 * time.Millisecond
	const warmup, ticks = 16, 128
	url, cpu := capacityNode(t, n)
	var received atomic.Int64
	var latency [1001]atomic.Int64 // 0.1 ms buckets, last bucket saturates
	epoch := time.Now()
	receive := func(m webrtc.DataChannelMessage) {
		if len(m.Data) != 171 || binary.LittleEndian.Uint32(m.Data[4:]) < warmup {
			return
		}
		us := time.Since(epoch).Microseconds() - int64(binary.LittleEndian.Uint32(m.Data[8:]))
		latency[min(max(us/100, 0), 1000)].Add(1)
		received.Add(1)
	}
	peers := make([]*rtcClient, n)
	tags := make([]byte, n/size)
	items := map[int]int{}
	for _, slot := range []int{1, 2, 3, 4, 8, 9, 10, 11, 12, 16, 17, 18, 20, 21, 52, 26, 27, 30, 31, 32, 36, 43, 45, 44, 46, 58, 59, 61, 70, 68, 69, 71, 76, 77, 78} {
		items[slot] = 0
	}
	items[1], items[3] = 1, 1
	var hello map[string]any
	if err := json.Unmarshal([]byte(rtcHello), &hello); err != nil {
		t.Fatal(err)
	}
	hello["equipment"] = map[string]any{"itemIds": items, "kartSerial": 0, "valueAt3E": 0, "exceedType": 0}
	for i := range peers {
		peers[i] = capacityPeer(t, url, receive)
		hello["name"] = fmt.Sprintf("Car%03d", i)
		body, err := json.Marshal(hello)
		if err != nil {
			t.Fatal(err)
		}
		if reply := peers[i].request(t, string(body)); reply["type"] != "welcome" {
			t.Fatalf("hello: %v", reply)
		}
	}
	for i := range tags {
		tags[i] = capacityRace(t, peers[i*size:(i+1)*size])
	}
	time.Sleep(7100 * time.Millisecond) // lobby's 7 s countdown
	var before time.Duration
	var start time.Time
	endpoint := time.Now()
	for tick := range warmup + ticks {
		if tick == warmup {
			before = cpu()
			start = time.Now()
			endpoint = start
		}
		for i, c := range peers {
			time.Sleep(time.Until(endpoint.Add(step * time.Duration(i) / time.Duration(n))))
			// Protocol 40 kind 10, all recipients, identity rotation, unit scales.
			frame := make([]byte, 171)
			frame[0], frame[1], frame[3] = 10, 0xff, tags[i/size]
			binary.LittleEndian.PutUint32(frame[4:], uint32(tick))
			binary.LittleEndian.PutUint32(frame[8:], uint32(time.Since(epoch).Microseconds()))
			for _, off := range []int{16, 128, 132} {
				binary.LittleEndian.PutUint32(frame[8+off:], math.Float32bits(1))
			}
			binary.LittleEndian.PutUint64(frame[8+108:], math.Float64bits(float64(tick+1)))
			if err := c.motion.Send(frame); err != nil {
				t.Fatal(err)
			}
		}
		endpoint = endpoint.Add(step)
	}
	time.Sleep(time.Until(endpoint))
	used, elapsed := cpu()-before, time.Since(start)
	time.Sleep(200 * time.Millisecond)
	want, got := int64(n*ticks*(size-1)), received.Load()
	cost := float64(used) / float64(n*ticks) / 1e3
	percentile := func(percent int64) float64 {
		var sum int64
		for i := range latency {
			sum += latency[i].Load()
			if sum*100 >= got*percent {
				return float64(i+1) / 10
			}
		}
		return math.NaN()
	}
	t.Logf("racers=%d room=%d elapsed=%.3fs nodeCPU=%.3fs cores=%.3f us/input=%.2f relayed=%d/%d p95=%.1fms p99=%.1fms",
		n, size, elapsed.Seconds(), used.Seconds(), float64(used)/float64(elapsed), cost, got, want, percentile(95), percentile(99))
	if got*1000 < want*999 || got > want || elapsed > ticks*step*105/100 {
		t.Fatal("delivery below 99.9% or sender did not sustain the requested rate")
	}
	return cost
}
