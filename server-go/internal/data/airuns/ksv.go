package airuns

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"errors"
	"io"
	"strings"
	"unicode/utf16"
)

var ErrReplay = errors.New("invalid generated AI replay")

func adler(data []byte) uint32 {
	var a, b uint32
	for _, v := range data {
		a = (a + uint32(v)) % 65521
		b = (b + a) % 65521
	}
	return b<<16 | a
}

type ksvReader struct {
	data []byte
	at   int
	bad  bool
}

func (r *ksvReader) take(n int) []byte {
	if n < 0 || n > len(r.data)-r.at {
		r.bad = true
		return nil
	}
	b := r.data[r.at : r.at+n]
	r.at += n
	return b
}
func (r *ksvReader) u32() uint32 {
	b := r.take(4)
	if b == nil {
		return 0
	}
	return binary.LittleEndian.Uint32(b)
}
func (r *ksvReader) u16() uint16 {
	b := r.take(2)
	if b == nil {
		return 0
	}
	return binary.LittleEndian.Uint16(b)
}
func (r *ksvReader) u8() byte {
	b := r.take(1)
	if b == nil {
		return 0
	}
	return b[0]
}
func (r *ksvReader) str() string {
	n := r.u32()
	if n > 65536 {
		r.bad = true
		return ""
	}
	b := r.take(int(n) * 2)
	if b == nil {
		return ""
	}
	u := make([]uint16, n)
	for i := range u {
		u[i] = binary.LittleEndian.Uint16(b[i*2:])
	}
	return string(utf16.Decode(u))
}

// ValidateReplay accepts the single-rider v12 envelope produced by this client.
// It validates structure/configuration, never claims to validate driving physics.
func ValidateReplay(file []byte, config Config, elapsedMs, runMs int) error {
	if len(file) < 18 || len(file) > MaxFileBytes || int(binary.LittleEndian.Uint32(file)) != len(file)-4 || file[4] != 83 || file[5] != 3 {
		return ErrReplay
	}
	checksum := binary.LittleEndian.Uint32(file[6:])
	seed := binary.LittleEndian.Uint32(file[10:])
	size := binary.LittleEndian.Uint32(file[14:])
	if size > 32<<20 {
		return ErrReplay
	}
	var key [64]byte
	word := seed ^ 2222193601
	for i := 0; i < 16; i++ {
		binary.LittleEndian.PutUint32(key[i*4:], word)
		word -= 2072773695
	}
	compressed := make([]byte, len(file)-18)
	for i, v := range file[18:] {
		compressed[i] = v ^ key[i&63]
	}
	z, err := zlib.NewReader(bytes.NewReader(compressed))
	if err != nil {
		return ErrReplay
	}
	body, err := io.ReadAll(io.LimitReader(z, (32<<20)+1))
	z.Close()
	if err != nil || len(body) != int(size) || adler(body) != checksum {
		return ErrReplay
	}
	r := ksvReader{data: body}
	if r.u32() != adler([]byte("KartRecord12Header")) {
		return ErrReplay
	}
	r.str()
	r.take(12)
	r.str()
	r.str()
	r.take(9)
	r.str()
	track := r.str()
	r.take(4)
	elapsed := int(int32(r.u32()))
	r.str()
	blob := r.u32()
	if blob > 32<<20 {
		return ErrReplay
	}
	r.take(int(blob))
	r.u8()
	speed := int(r.u8())
	r.u8()
	if r.u32() != 1 || !strings.EqualFold(track, config.TrackID) || speed != config.Speed || elapsed != elapsedMs {
		return ErrReplay
	}
	r.str()
	r.str()
	for i := 0; i < 14; i++ {
		v := int(int16(r.u16()))
		if i == 3 && v != config.KartID {
			return ErrReplay
		}
	}
	r.str()
	slot := int(r.u8())
	r.u8()
	r.take(16)
	if slot != config.StartSlot || r.u32() != adler([]byte("KartRecord12")) || r.u32() != 1 {
		return ErrReplay
	}
	frames := int(r.u32())
	if frames < 2 || frames > 6102 {
		return ErrReplay
	}
	stride := 18
	if strings.EqualFold(track, "transformer_R02") {
		stride = 20
	}
	previous := -1
	for i := 0; i < frames; i++ {
		t := int(int16(r.u16()))
		if t < 0 || t < previous {
			return ErrReplay
		}
		previous = t
		r.take(stride - 2)
	}
	if r.bad || r.at != len(body) || previous*100 > runMs+7200 || previous*100 < runMs+6800 {
		return ErrReplay
	}
	return nil
}
