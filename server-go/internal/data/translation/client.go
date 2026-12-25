// Package translation translates short room messages with DeepSeek, using the
// lines said before a message as context.
package translation

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const DefaultModel = "deepseek-flash"

var ErrUnavailable = errors.New("translation unavailable")
var ErrInvalid = errors.New("invalid translation input")
var Languages = map[string]string{"zh-CN": "Simplified Chinese", "en": "English", "ko": "Korean"}

// MaxContext is how many earlier lines a message may bring along.
const MaxContext = 8

// Line is an earlier message of the same room. Speaker 1 wrote the message being
// translated; other players have other numbers. Names are never sent.
type Line struct {
	Speaker int    `json:"speaker"`
	Text    string `json:"text"`
}

func validText(text string) bool {
	return strings.TrimSpace(text) != "" && utf8.RuneCountInString(text) <= 120
}
func Valid(text, target string, history []Line) bool {
	if Languages[target] == "" || !validText(text) || len(history) > MaxContext {
		return false
	}
	for _, line := range history {
		if line.Speaker < 1 || line.Speaker > MaxContext+1 || !validText(line.Text) {
			return false
		}
	}
	return true
}
func ValidModel(model string) bool {
	return model == "deepseek-flash" || model == "deepseek-v4-pro"
}

type Config struct{ APIKey, Model string }
type entry struct {
	text    string
	expires time.Time
}
type flight struct {
	done chan struct{}
	text string
	err  error
}
type Client struct {
	HTTP     *http.Client
	Endpoint string
	mu       sync.Mutex
	cache    map[[32]byte]entry
	pending  map[[32]byte]*flight
}

func New() *Client {
	return &Client{HTTP: &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}, Endpoint: "https://api.deepseek.com/chat/completions"}
}

// The cache is bounded and keyed by configuration as well as text/target/history.
// Multiple recipients with the same language share one in-flight provider request.
func (c *Client) Translate(ctx context.Context, cfg Config, text, target string, history []Line) (string, error) {
	if !Valid(text, target, history) || !ValidModel(cfg.Model) {
		return "", ErrInvalid
	}
	if cfg.APIKey == "" {
		return "", ErrUnavailable
	}
	input := userMessage(text, target, history)
	key := sha256.Sum256([]byte(cfg.APIKey + "\x00" + cfg.Model + "\x00" + target + "\x00" + input))
	c.mu.Lock()
	if cached, ok := c.cache[key]; ok && time.Now().Before(cached.expires) {
		c.mu.Unlock()
		return cached.text, nil
	}
	if call, ok := c.pending[key]; ok {
		c.mu.Unlock()
		select {
		case <-call.done:
			return call.text, call.err
		case <-ctx.Done():
			return "", ErrUnavailable
		}
	}
	if len(c.pending) >= 8 {
		c.mu.Unlock()
		return "", ErrUnavailable
	}
	if c.pending == nil {
		c.pending = make(map[[32]byte]*flight)
	}
	call := &flight{done: make(chan struct{})}
	c.pending[key] = call
	c.mu.Unlock()
	result, err := c.request(ctx, cfg, input, target)
	c.mu.Lock()
	defer c.mu.Unlock()
	if err == nil {
		if c.cache == nil || len(c.cache) >= 512 {
			c.cache = make(map[[32]byte]entry)
		}
		c.cache[key] = entry{result, time.Now().Add(10 * time.Minute)}
	}
	call.text, call.err = result, err
	delete(c.pending, key)
	close(call.done)
	return result, err
}
func (c *Client) request(ctx context.Context, cfg Config, input, target string) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	payload := map[string]any{"model": cfg.Model, "stream": false, "max_tokens": 512, "temperature": 0, "thinking": map[string]string{"type": "disabled"}, "messages": []map[string]string{
		{"role": "system", "content": systemPrompt(target)},
		{"role": "user", "content": input},
	}}
	body, _ := json.Marshal(payload)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.Endpoint, bytes.NewReader(body))
	if err != nil {
		return "", ErrUnavailable
	}
	req.Header.Set("Authorization", "Bearer "+cfg.APIKey)
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return "", ErrUnavailable
	}
	defer resp.Body.Close()
	// Never expose provider error bodies (which can contain credentials or input).
	if resp.StatusCode != http.StatusOK {
		return "", ErrUnavailable
	}
	var data struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
			} `json:"message"`
			Finish string `json:"finish_reason"`
		} `json:"choices"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 32768)).Decode(&data) != nil || len(data.Choices) != 1 || data.Choices[0].Finish != "stop" {
		return "", ErrUnavailable
	}
	result := strings.TrimSpace(data.Choices[0].Message.Content)
	if result == "" || utf8.RuneCountInString(result) > 600 {
		return "", ErrUnavailable
	}
	return result, nil
}
