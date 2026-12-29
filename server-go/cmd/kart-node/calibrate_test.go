package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestCalibratedSettings(t *testing.T) {
	dir := t.TempDir()
	conf := filepath.Join(dir, "node.conf")
	write := func(path, content string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write(conf, "KART_CAPACITY_SAMPLES=sample.jsonl\nKART_UPLINK_MBPS=1562\nKART_NODE_ID=tw\nKART_MAX_PLAYERS=220\n")
	args := []string{"--config", conf}
	auto := append(args, "--players", "auto")
	s := mustLoad(t, auto, nil)
	if s.estimate != nil || s.plan.MaxPlayers != 160 || !strings.Contains(strings.Join(s.notes, " "), "容量校准失败") {
		t.Fatal(s.notes)
	}
	var data strings.Builder
	now := time.Now().Unix()
	for i := 0; i < 60; i++ {
		fmt.Fprintf(&data, "{\"time\":%d,\"host\":%q,\"node\":\"tw\",\"cpus\":4,\"pid\":1,\"players\":200,\"rooms\":72,\"rss\":180,\"cpu\":17,\"busy\":18,\"hottest\":20,\"txMbps\":17,\"drops\":0,\"udpErrors\":0,\"pending\":0,\"writeFail\":false,\"webrtc\":true}\n", now-int64(60-i)*5, box.Hostname)
	}
	write(filepath.Join(dir, "sample.jsonl"), data.String())
	s = mustLoad(t, auto, nil)
	if s.estimate == nil || s.plan.MaxPlayers != 200 || s.get("KART_MAX_ROOMS") != "100" || s.get("KART_MAX_CONNECTIONS") != "220" {
		t.Fatalf("%+v", s)
	}
	s = mustLoad(t, args, nil)
	if s.estimate == nil || s.estimate.Plan.MaxPlayers != 200 || s.plan.MaxPlayers != 220 || s.get("KART_MAX_ROOMS") != "110" || s.get("KART_MAX_CONNECTIONS") != "242" {
		t.Fatalf("%+v", s)
	}
}
