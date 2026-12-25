package translation

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestTranslateCoalescesAndCachesByLanguageAndKey(t *testing.T) {
	var calls atomic.Int32
	entered := make(chan struct{}, 1)
	release := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.Header.Get("Authorization") != "Bearer test-key" {
			t.Error("missing provider auth")
		}
		var body struct {
			Model    string
			Messages []struct{ Role, Content string }
			Thinking struct{ Type string }
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || body.Model != DefaultModel || body.Thinking.Type != "disabled" || len(body.Messages) != 2 || body.Messages[1].Role != "user" || !strings.HasPrefix(body.Messages[1].Content, `{"context":[],"message":"Hello","translateTo":`) {
			t.Error("bad payload")
		}
		select {
		case entered <- struct{}{}:
		default:
		}
		<-release
		_, _ = w.Write([]byte(`{"choices":[{"message":{"content":"你好"},"finish_reason":"stop"}]}`))
	}))
	defer server.Close()
	client := New()
	client.Endpoint = server.URL
	cfg := Config{"test-key", DefaultModel}
	var wg sync.WaitGroup
	for range 8 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			text, err := client.Translate(context.Background(), cfg, "Hello", "zh-CN", nil)
			if err != nil || text != "你好" {
				t.Errorf("%q %v", text, err)
			}
		}()
	}
	<-entered
	close(release)
	wg.Wait()
	if calls.Load() != 1 {
		t.Fatalf("concurrent calls %d", calls.Load())
	}
	_, _ = client.Translate(context.Background(), cfg, "Hello", "zh-CN", nil)
	if calls.Load() != 1 {
		t.Fatal("cache miss")
	}
	_, _ = client.Translate(context.Background(), cfg, "Hello", "ko", nil)
	if calls.Load() != 2 {
		t.Fatal("target not in cache key")
	}
}
func TestHistoryIsSentAsContextAndCachedSeparately(t *testing.T) {
	var calls atomic.Int32
	history := []Line{{Speaker: 2, Text: `换图吗? <3 "ok"`}, {Speaker: 1, Text: "ㅇㅇ"}}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Messages []struct{ Role, Content string }
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body.Messages) != 2 {
			t.Error("bad payload")
			return
		}
		system, user := body.Messages[0], body.Messages[1]
		if system.Role != "system" || !strings.Contains(system.Content, "into Simplified Chinese") ||
			strings.Contains(system.Content, "{language}") || strings.Contains(system.Content, "换图吗") {
			t.Error("bad system prompt")
		}
		if calls.Add(1) == 1 && user.Content != `{"context":[{"speaker":2,"text":"换图吗? <3 \"ok\""},{"speaker":1,"text":"ㅇㅇ"}],"message":"go","translateTo":"Simplified Chinese"}` {
			t.Error("bad context", user.Content)
		}
		_, _ = w.Write([]byte(`{"choices":[{"message":{"content":"换吧"},"finish_reason":"stop"}]}`))
	}))
	defer server.Close()
	client := New()
	client.Endpoint = server.URL
	cfg := Config{"test-key", DefaultModel}
	for _, lines := range [][]Line{history, history, nil, history[:1]} {
		if text, err := client.Translate(context.Background(), cfg, "go", "zh-CN", lines); err != nil || text != "换吧" {
			t.Fatal(text, err)
		}
	}
	if calls.Load() != 3 {
		t.Fatalf("history not in cache key: %d calls", calls.Load())
	}
}
func TestProviderErrorsAndMalformedResultsAreSafe(t *testing.T) {
	for _, body := range []string{`{"choices":[]}`, `{"choices":[{"message":{"content":""},"finish_reason":"stop"}]}`, `{"choices":[{"message":{"content":"partial"},"finish_reason":"length"}]}`, strings.Repeat("x", 40000)} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write([]byte(body)) }))
		client := New()
		client.Endpoint = server.URL
		if _, err := client.Translate(context.Background(), Config{"secret", DefaultModel}, "hello", "en", nil); err != ErrUnavailable {
			t.Errorf("unexpected %v", err)
		}
		server.Close()
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { http.Error(w, "secret-provider-error", 401) }))
	defer server.Close()
	client := New()
	client.Endpoint = server.URL
	_, err := client.Translate(context.Background(), Config{"secret", DefaultModel}, "hi", "en", nil)
	if err != ErrUnavailable || strings.Contains(err.Error(), "secret") {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err = client.Translate(ctx, Config{"secret", DefaultModel}, "hi", "en", nil); err != ErrUnavailable {
		t.Fatal(err)
	}
}
func TestInputAndEncryptedSettings(t *testing.T) {
	for _, target := range []string{"zh-CN", "en", "ko"} {
		if !Valid("你好🙂", target, []Line{{Speaker: 1, Text: "안녕"}, {Speaker: MaxContext + 1, Text: "hi"}}) {
			t.Fatal(target)
		}
	}
	if Valid(strings.Repeat("赛", 121), "en", nil) || Valid(" ", "en", nil) || Valid("hi", "xx", nil) {
		t.Fatal("invalid input accepted")
	}
	for _, history := range [][]Line{
		{{Speaker: 0, Text: "hi"}}, {{Speaker: MaxContext + 2, Text: "hi"}}, {{Speaker: 1, Text: " "}},
		{{Speaker: 1, Text: strings.Repeat("赛", 121)}}, slices.Repeat([]Line{{Speaker: 1, Text: "hi"}}, MaxContext+1),
	} {
		if Valid("hi", "en", history) {
			t.Fatal("invalid context accepted", history)
		}
	}
	secret := []byte("server-secret")
	cipher, err := Seal(secret, "test-provider-key")
	if err != nil || strings.Contains(cipher, "test-provider-key") {
		t.Fatal(cipher, err)
	}
	plain, err := Open(secret, cipher)
	if plain != "test-provider-key" || err != nil {
		t.Fatal(plain, err)
	}
	if _, err = Open([]byte("wrong-secret"), cipher); err == nil {
		t.Fatal("wrong key accepted")
	}
	if _, err = Seal(nil, "test"); err == nil {
		t.Fatal("missing secret accepted")
	}
	client := New()
	client.HTTP.Timeout = 20 * time.Millisecond
	if _, err = client.Translate(context.Background(), Config{"", DefaultModel}, "hi", "en", nil); err != ErrUnavailable {
		t.Fatal(err)
	}
}
