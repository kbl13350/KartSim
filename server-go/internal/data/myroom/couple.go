package myroom

import (
	"net/http"
	"sort"
	"time"

	"kartsim/internal/shared/apierr"
)

var (
	errSameRoom = apierr.New(http.StatusConflict, "COUPLE_ROOM_REQUIRED")
	errWaiting  = apierr.New(http.StatusConflict, "COUPLE_PENDING")
	errGone     = apierr.New(http.StatusConflict, "COUPLE_GONE")
	errRefused  = apierr.New(http.StatusConflict, "COUPLE_UNAVAILABLE")
)

type LetterRider struct {
	ID       string `json:"accountId"`
	Nickname string `json:"nickname"`
	Slot     int    `json:"slot"`
}

type Proposal struct {
	ID      int64       `json:"id"`
	Out     bool        `json:"out"`
	Peer    LetterRider `json:"peer"`
	Message string      `json:"message"`
	Until   int64       `json:"until"`
}

type proposal struct {
	id        int64
	from, to  *member
	message   string
	until     time.Time
	timer     *time.Timer
	resolving bool
}

func letterRider(m *member) LetterRider {
	return LetterRider{m.view.AccountID, m.view.Nickname, m.view.Slot}
}

func (h *Hub) letterMember(id, session string) *member {
	m := h.members[id]
	if m == nil {
		return nil
	}
	cl := h.conns[m.conn]
	if cl == nil || cl.sessionKey != session || cl.entering {
		return nil
	}
	return m
}

func (h *Hub) Letters(me, session string) ([]LetterRider, *Proposal) {
	h.mu.Lock()
	defer h.mu.Unlock()
	peers := []LetterRider{}
	m := h.letterMember(me, session)
	if m == nil {
		return peers, nil
	}
	for _, v := range m.room.members {
		if v != m {
			peers = append(peers, letterRider(v))
		}
	}
	sort.Slice(peers, func(i, j int) bool { return peers[i].Slot < peers[j].Slot })
	p := h.currentProposalLocked(me)
	if p == nil {
		return peers, nil
	}
	out := p.from == m
	peer := p.from
	if out {
		peer = p.to
	}
	return peers, &Proposal{p.id, out, letterRider(peer), p.message, p.until.UnixMilli()}
}
func (h *Hub) currentProposalLocked(me string) *proposal {
	p := h.letters[me]
	if p != nil && !p.resolving && !h.opts.Now().Before(p.until) {
		h.endProposalLocked(p, "expired")
		return nil
	}
	return p
}

// The socket is the authority on who shares a house. An HTTP request from
// another login of the same rider must not answer the in-room prompt.
func (h *Hub) SendLetter(me, session, target, message string) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	from, to := h.letterMember(me, session), h.members[target]
	if from == nil || to == nil || to == from || to.room != from.room || h.conns[to.conn] == nil || h.conns[to.conn].entering {
		return errSameRoom
	}
	if h.currentProposalLocked(me) != nil || h.currentProposalLocked(target) != nil {
		return errWaiting
	}
	now := h.opts.Now()
	if now.Before(h.declined[h.conns[to.conn].sessionKey][me]) {
		return errRefused
	}
	h.letterSerial = max(h.letterSerial+1, now.UnixMilli())
	p := &proposal{id: h.letterSerial, from: from, to: to, message: message, until: now.Add(90 * time.Second)}
	h.letters[me], h.letters[target] = p, p
	p.timer = time.AfterFunc(90*time.Second, func() {
		h.mu.Lock()
		defer h.mu.Unlock()
		if h.letters[me] == p && !p.resolving {
			h.endProposalLocked(p, "expired")
		}
	})
	to.conn.send(encode(map[string]any{"type": "couple", "event": "letter", "id": p.id}))
	return nil
}

func (h *Hub) endProposalLocked(p *proposal, status string) {
	p.timer.Stop()
	for _, m := range []*member{p.from, p.to} {
		delete(h.letters, m.view.AccountID)
		peer := p.from
		if m == peer {
			peer = p.to
		}
		if h.members[m.view.AccountID] == m {
			m.conn.send(encode(map[string]any{"type": "couple", "event": status, "id": p.id, "nickname": peer.view.Nickname}))
		}
	}
}

// Reserve the decision while both riders are in the room. SQL and socket
// writes never hold each other's locks. Only the addressee may accept.
func (h *Hub) AnswerLetter(me, session string, id int64, action string, accept func(from, to string) error) error {
	h.mu.Lock()
	p := h.currentProposalLocked(me)
	m := h.letterMember(me, session)
	if p == nil || p.id != id || p.resolving || m == nil {
		h.mu.Unlock()
		return errGone
	}
	switch {
	case action == "cancel" && m == p.from:
		h.endProposalLocked(p, "cancelled")
	case action == "decline" && m == p.to:
		// As in declareLoveMsgFormat, suppress this sender until the login ends.
		now := h.opts.Now()
		for key, senders := range h.declined {
			for s, end := range senders {
				if !now.Before(end) {
					delete(senders, s)
				}
			}
			if len(senders) == 0 {
				delete(h.declined, key)
			}
		}
		if h.declined[session] == nil {
			h.declined[session] = map[string]time.Time{}
		}
		h.declined[session][p.from.view.AccountID] = now.Add(31 * 24 * time.Hour)
		h.endProposalLocked(p, "declined")
	case action == "accept" && m == p.to:
		p.resolving = true
		h.mu.Unlock()
		err := accept(p.from.view.AccountID, p.to.view.AccountID)
		h.mu.Lock()
		if err == nil {
			h.endProposalLocked(p, "accepted")
		} else {
			h.endProposalLocked(p, "cancelled")
		}
		h.mu.Unlock()
		return err
	default:
		h.mu.Unlock()
		return errGone
	}
	h.mu.Unlock()
	return nil
}

func (h *Hub) NotifyBreak(id, name string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if m := h.members[id]; m != nil {
		m.conn.send(encode(map[string]any{"type": "couple", "event": "broken", "nickname": name}))
	}
}
