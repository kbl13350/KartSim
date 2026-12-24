package itemmode

import "math"

const (
	// barricade/StateSet.size is 10 m. Mine spacing is reconstructed from
	// the 2 m trigger radii, leaving a narrow gap between adjacent objects.
	barricadeSpacing = 10
	mineSpacing      = 5
	waterMineSpacing = 6
)

// ObjectPoint returns the landing point for either a placed or dropped obstacle.
func (u *Use) ObjectPoint() *Point {
	if u.Placed != nil {
		return u.Placed
	}
	return u.Point
}

// addObjects gives each additional obstacle its own ID and position, without
// spending another item, rolling a passive again or changing the use count.
// A client only specifies orientation. The server owns count and separation.
func (r *Race) addObjects(parent *Use, centre, axis Point, offsets ...float64) {
	norm := math.Hypot(math.Hypot(axis.X, axis.Y), axis.Z)
	if norm < 1e-6 || math.IsNaN(norm) || math.IsInf(norm, 0) {
		return
	}
	// Water mines straddle the centre. A row has either all its objects or
	// just the original object, including at the protocol coordinate limit.
	points := make([]Point, len(offsets))
	for i, offset := range offsets {
		scale := offset / norm
		point := Point{centre.X + axis.X*scale, centre.Y + axis.Y*scale, centre.Z + axis.Z*scale}
		if math.Abs(point.X) > 1e6 || math.Abs(point.Y) > 1e6 || math.Abs(point.Z) > 1e6 {
			return
		}
		points[i] = point
	}
	if parent.ItemID == WaterMine {
		parent.Point = &points[0]
		points = points[1:]
	}
	for _, point := range points {
		r.lastUse++
		part := &Use{ID: r.lastUse, ItemID: parent.ItemID, PlayerID: parent.PlayerID, Targets: parent.Targets,
			StartAt: parent.StartAt, Count: 1, hits: map[shotKey]Hit{}}
		if parent.Placed != nil {
			part.Placed = &point
		} else {
			part.Point = &point
		}
		parent.Objects = append(parent.Objects, part)
		r.uses[part.ID] = part
	}
}
