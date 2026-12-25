"""山海环游大陆: deterministic layout and a continuous, drivable heightfield.

Pure Python so road connectivity, grades and shoulders can be checked without
Blender. Internal XY is east/north; exported design XZ is east/south.
"""
import math
import heapq
from collections import defaultdict

EXTENT_X, EXTENT_Y, CELL = 2400, 2200, 20

# Low-slope urban sites are part of the terrain, not tall boxes under houses.
# (centre x/y, flat radius x/y, outer blend multiplier, elevation)
SETTLEMENTS = [(0, 0, 320, 265, 1.55, 24),
               (1120, 35, 305, 180, 1.50, 38),
               (-420, -350, 135, 115, 1.40, 24)]

LANDMARK_PLOTS = [(-20,1370,48,44), (175,1360,28,25),
    (-1425,-690,55,55), (-1640,-850,52,52), (-1245,-770,40,34),
    (1360,1160,32,28), (1050,1020,32,26), (1265,-610,42,36),
    (1400,-520,30,26), (-1190,345,25,22), (-1570,600,25,25)]


def smooth(a, b, value):
    t = max(0.0, min(1.0, (value - a) / (b - a)))
    return t * t * (3 - 2 * t)


def mix(a, b, t):
    return a + (b - a) * t


def distance_segment(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((x-a[0])*dx + (y-a[1])*dy) / (dx*dx+dy*dy or 1)))
    return math.hypot(x-a[0]-t*dx, y-a[1]-t*dy), t


def spline(controls, closed=False, spacing=12):
    """Cardinal spline through the exact junction control points."""
    out = []
    n = len(controls)
    for i in range(n if closed else n-1):
        p0, p1 = controls[(i-1) % n] if closed or i else controls[0], controls[i]
        p2 = controls[(i+1) % n]
        p3 = controls[(i+2) % n] if closed or i+2 < n else controls[-1]
        count = max(2, math.ceil(math.dist(p1, p2)/spacing))
        for k in range(count):
            t = k/count
            out.append(tuple(0.5*((2*p1[d])+(-p0[d]+p2[d])*t +
                (2*p0[d]-5*p1[d]+4*p2[d]-p3[d])*t*t +
                (-p0[d]+3*p1[d]-3*p2[d]+p3[d])*t*t*t) for d in range(2)))
    if not closed:
        out.append(tuple(controls[-1]))
    return out


def coast_distance(x, y):
    angle = math.atan2(y/1980, x/2250)
    radius = math.hypot(x/2250, y/1980)
    shape = .965 + .045*math.sin(3*angle) + .028*math.cos(7*angle) + .014*math.sin(11*angle)
    shore = (shape-radius)*1800
    # A real sheltered bay in the southeast, opening to the surrounding ocean.
    bay = (math.hypot((x-920)/550, (y+1700)/500)-1)*450
    return min(shore, bay)


def terrain_noise(x, y, scale=180):
    """Coherent, deterministic relief rather than a repeating sine checkerboard."""
    x,y=x/scale,y/scale
    ix,iy=math.floor(x),math.floor(y); u,v=smooth(0,1,x-ix),smooth(0,1,y-iy)
    def value(a,b):
        n=(a*374761393+b*668265263+20261013)&0xffffffff
        n=((n^(n>>13))*1274126177)&0xffffffff
        return ((n^(n>>16))&65535)/32767.5-1
    return mix(mix(value(ix,iy),value(ix+1,iy),u),
               mix(value(ix,iy+1),value(ix+1,iy+1),u),v)


def settlement_height(x,y,h):
    for cx,cy,rx,ry,blend,level in SETTLEMENTS:
        radius=math.hypot((x-cx)/rx,(y-cy)/ry)
        h=mix(level,h,smooth(.88,blend,radius))
    return h


def land_height(x, y):
    gauss = lambda cx, cy, sx, sy: math.exp(-.5*(((x-cx)/sx)**2+((y-cy)/sy)**2))
    h = 27 + 175*gauss(-100, 1390, 660, 500) + 98*gauss(1360, 1010, 500, 460)
    h += 57*gauss(-1360, 600, 440, 490) + 24*gauss(-1460, -820, 450, 430)
    h += 9*terrain_noise(x,y,380) + 3.8*terrain_noise(x+870,y-230,150)
    shore=coast_distance(x,y)
    # The same signed coast drives water, the minimap and recovery logic:
    # its zero contour must really be at sea level, not several metres below.
    return (-18*smooth(0,150,-shore) if shore<0 else
        settlement_height(x,y,h)*smooth(0,320,shore))


# River endpoints carry water surface height. Wide banks form an actual valley.
RIVER_CONTROLS = [(-1200,560,78),(-1030,475,55),(-920,370,40),
    (-865,185,31),(-765,30,25),(-795,-125,23),(-650,-260,18),
    (-625,-455,13),(-580,-580,10),(-405,-670,7),(-310,-870,5),
    (-95,-1030,3),(90,-1150,2),(205,-1400,1),(340,-1630,0)]
RIVER = []
for x,y in spline([p[:2] for p in RIVER_CONTROLS],spacing=32):
    _,level=min((distance_segment(x,y,a,b)[0],mix(a[2],b[2],distance_segment(x,y,a,b)[1]))
                for a,b in zip(RIVER_CONTROLS,RIVER_CONTROLS[1:]))
    RIVER.append((x,y,level))
LAKE = (-1290, 630, 118, 88)


def river_sample(x, y):
    best = (1e9, 0)
    for a, b in zip(RIVER, RIVER[1:]):
        distance, t = distance_segment(x, y, a, b)
        if distance < best[0]:
            best = (distance, mix(a[2], b[2], t))
    return best


def water_at(x, y):
    if coast_distance(x, y) < 0:
        return 0.0
    distance, height = river_sample(x, y)
    if distance < 32:
        return height
    if math.hypot(x-LAKE[0], y-LAKE[1]) < LAKE[2]:
        return LAKE[3]
    return None


def natural_height(x, y):
    h = land_height(x, y)
    # The northern skyline and quarry ridges are terrain, so players can climb
    # them. Road grading cuts broad passes through these larger landforms.
    peak = lambda cx,cy,sx,sy: math.exp(-.5*(((x-cx)/sx)**2+((y-cy)/sy)**2))
    # A connected alpine spine with shoulders and glacial saddles. These are
    # continuous collision landforms; no cones are planted on a flat snow mat.
    relief = (205*peak(-570,1550,360,280) + 350*peak(110,1650,300,245)
        + 200*peak(730,1440,275,320) + 128*peak(1530,1140,235,360)
        + 95*peak(-1700,770,290,350))
    alpine=peak(0,1500,1050,500)
    relief += alpine*(34*terrain_noise(x,y,190)+15*terrain_noise(x+300,y,75))
    # Broad traversable dunes, a canyon basin, and distinct forest foothills.
    relief += 17*peak(-1420,-1050,560,420)*(1+math.sin(x/105+y/230+terrain_noise(x,y,250)))
    relief -= 48*peak(1190,1010,160,470)
    h += relief*smooth(0,250,coast_distance(x,y))
    h = settlement_height(x,y,h)
    distance, water = river_sample(x, y)
    h = (water-6*(1-smooth(12,32,distance)) if distance<=32 else
         mix(water,h,smooth(32,132,distance)))
    distance = math.hypot(x-LAKE[0], y-LAKE[1])-LAKE[2]
    h = (LAKE[3]-7*(1-smooth(-35,0,distance)) if distance<=0 else
         mix(LAKE[3],h,smooth(0,65,distance)))
    return h


REGIONS = [
    dict(id='village', name='城镇老街', center=(0, 0), color='#f7bd82',
         polygon=[(-600,-620),(420,-600),(570,-220),(570,420),(-180,640),(-600,310)]),
    dict(id='city', name='摩天都市', center=(920, 70), color='#9cd7ea',
         polygon=[(570,-350),(1790,-270),(1870,460),(1070,570),(570,420)]),
    dict(id='forest', name='森林秘境', center=(-1260,550), color='#76bc81',
         polygon=[(-2050,-50),(-1950,900),(-1200,1390),(-560,720),(-600,310),(-900,-50)]),
    dict(id='ice', name='冰河雪域', center=(-130,1320), color='#d7edff',
         polygon=[(-1200,1390),(-760,1840),(350,1860),(970,1380),(670,710),(-560,720)]),
    dict(id='desert', name='金字塔沙漠', center=(-1280,-920), color='#f2cf8a',
         polygon=[(-2050,-50),(-1950,-880),(-1500,-1530),(-650,-1540),(-600,-620),(-900,-50)]),
    dict(id='mine', name='矿山峡谷', center=(1320,1000), color='#cc9063',
         polygon=[(670,710),(970,1380),(1380,1650),(1900,1220),(1980,580),(1070,570)]),
    dict(id='factory', name='机械工厂', center=(1280,-580), color='#eda86b',
         polygon=[(570,-350),(1790,-270),(1810,-720),(1350,-1240),(650,-930),(420,-600)]),
    dict(id='beach', name='海盗海湾', center=(510,-1230), color='#f7dfa1',
         polygon=[(-650,-1540),(-600,-620),(420,-600),(650,-930),(1350,-1240),(1500,-1700),(-220,-1860)]),
]


def point_inside(x, y, poly):
    inside = False
    for i, a in enumerate(poly):
        b = poly[i-1]
        if (a[1] > y) != (b[1] > y) and x < (b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:
            inside = not inside
    return inside


def region_at(x, y):
    for region in REGIONS:
        if point_inside(x, y, region['polygon']):
            return region['id']
    if y > 1000:
        return 'ice'
    if coast_distance(x, y) < 90:
        return 'beach'
    return 'forest' if x < -400 else 'village'


ROAD_TYPES = {
    'expressway': dict(label='山海高速', width=26, lanes=4, speed='高速', color='#43576b'),
    'avenue': dict(label='城区大道', width=18, lanes=2, speed='中速', color='#7c8b94'),
    'street': dict(label='街区道路', width=12, lanes=2, speed='慢行', color='#c0c4c6'),
    'trail': dict(label='探索小径', width=9, lanes=2, speed='探索', color='#c8ad78'),
}


class Continent:
    def __init__(self):
        self.roads = []
        self._roads()
        self._grade_roads()
        self.buckets = defaultdict(list)
        for road in self.roads:
            pts = road['points']
            for i in range(len(pts) if road['closed'] else len(pts)-1):
                a, b = pts[i], pts[(i+1) % len(pts)]
                segment = (a, b, road)
                for gx in range(math.floor((min(a[0],b[0])-240)/100), math.floor((max(a[0],b[0])+240)/100)+1):
                    for gy in range(math.floor((min(a[1],b[1])-240)/100), math.floor((max(a[1],b[1])+240)/100)+1):
                        self.buckets[(gx,gy)].append(segment)
        self.grid = {}
        self.plot_heights = [self.base_graded_height(x,y) for x,y,_,_ in LANDMARK_PLOTS]

    def _grade_roads(self):
        """Solve one grade-limited network, sharing elevation at intersections.

        Multi-source shortest paths find the highest profile below the natural
        surface satisfying every edge's grade bound. This makes cuttings, not
        disconnected ramps, and keeps all highway climbs below 13 percent.
        """
        nodes, lookup, adjacency = [], {}, defaultdict(list)
        buckets = defaultdict(list)
        for road in self.roads:
            road['node_ids'] = []
            for p in road['points']:
                key = round(p[0],3),round(p[1],3)
                if key not in lookup:
                    lookup[key]=len(nodes); nodes.append(p)
                    buckets[(math.floor(p[0]/20),math.floor(p[1]/20))].append(lookup[key])
                road['node_ids'].append(lookup[key])
            # Reserve headroom for the exported, triangle-conforming surface
            # and the smooth blending of adjacent corridors.
            ids=road['node_ids']; grade=.105 if road['type']=='expressway' else .16
            for a,b in zip(ids,ids[1:]+(ids[:1] if road['closed'] else [])):
                cost=math.dist(nodes[a][:2],nodes[b][:2])*grade
                adjacency[a].append((b,cost)); adjacency[b].append((a,cost))
        for i,p in enumerate(nodes):
            gx,gy=math.floor(p[0]/20),math.floor(p[1]/20)
            for x in range(gx-3,gx+4):
                for y in range(gy-3,gy+4):
                    for j in buckets[(x,y)]:
                        if j<=i: continue
                        d=math.dist(p[:2],nodes[j][:2])
                        # Overlapping shoulders must share a grade envelope,
                        # even when the sampled centre lines never intersect.
                        if d<60:
                            adjacency[i].append((j,d*.08)); adjacency[j].append((i,d*.08))
        heights=[p[2] for p in nodes]; queue=[(h,i) for i,h in enumerate(heights)]
        heapq.heapify(queue)
        while queue:
            h,i=heapq.heappop(queue)
            if h>heights[i]+1e-9: continue
            for j,cost in adjacency[i]:
                if h+cost<heights[j]:
                    heights[j]=h+cost; heapq.heappush(queue,(heights[j],j))
        for road in self.roads:
            road['points']=[(p[0],p[1],heights[i]) for p,i in zip(road['points'],road.pop('node_ids'))]

    def add(self, id_, name, controls, kind='avenue', theme='village', closed=False, route=False):
        points = spline(controls, closed)
        self.roads.append(dict(id=id_,name=name,type=kind,theme=theme,closed=closed,route=route,
            width=ROAD_TYPES[kind]['width'], controls=controls,
            points=[(x,y,max(4,natural_height(x,y))) for x,y in points]))

    def _roads(self):
        ring = [(-1580,-1160),(-1810,-620),(-1730,40),(-1660,570),(-1280,1000),
            (-730,1420),(-100,1570),(620,1300),(1250,1070),(1720,750),
            (1740,120),(1510,-420),(1200,-900),(600,-1220),(-150,-1480),(-990,-1410)]
        self.add('ring','山海环游高速',ring,'expressway',closed=True,route=True)
        self.add('inner-ring','繁荣谷环城高速',[(-560,-100),(-300,350),(250,460),(720,280),
            (800,-200),(420,-500),(-120,-590)],'expressway',closed=True)
        self.add('forest-link','森林联络高速',[(-560,-100),(-1000,30),(-1420,210),(-1730,40)],'expressway','forest')
        self.add('alpine-link','冰河联络高速',[(250,460),(160,770),(-260,1050),(-100,1570)],'expressway','ice')
        self.add('city-link','都市联络高速',[(720,280),(1110,320),(1480,340),(1740,120)],'expressway','city')
        self.add('harbor-link','海湾联络高速',[(420,-500),(590,-800),(600,-1220)],'expressway','beach')
        self.add('desert-link','沙漠联络高速',[(-120,-590),(-740,-770),(-1280,-960),(-1580,-1160)],'expressway','desert')
        self.add('mine-link','矿山横贯高速',[(250,460),(730,670),(1230,640),(1720,750)],'expressway','mine')
        self.add('factory-link','工业港联络高速',[(800,-200),(1140,-230),(1370,-300),(1510,-420)],'expressway','factory')
        # Town: a real interconnected neighborhood, with a traversable central plaza.
        self.add('town-ns','风车大道',[(0,-560),(0,-240),(0,0),(0,250),(250,460)])
        self.add('town-ew','繁荣大街',[(-560,-100),(-260,-20),(0,0),(300,70),(720,280)])
        self.add('town-west','钟楼街',[(-300,350),(-320,200),(-280,-180),(-120,-590)],'street')
        self.add('town-east','车库街',[(250,460),(330,260),(340,-220),(420,-500)],'street')
        self.add('town-cross','集市街',[(-320,200),(0,250),(330,260)],'street')
        self.add('town-south','小屋街',[(-280,-180),(0,-240),(340,-220)],'street')
        # Forest: high and low approaches with a lake bypass and a camping trail.
        self.add('forest-loop','巨树湖畔公路',[(-1420,210),(-1470,430),(-1520,720),(-1280,1000),
            (-1000,800),(-940,500),(-1000,30)],'avenue','forest')
        self.add('forest-trail','瀑布营地小径',[(-1660,570),(-1590,250),(-1250,50),(-1080,320),(-940,500)],'trail','forest')
        self.add('snow-pass','蓝冰山口', [(-730,1420),(-700,1200),(-430,1210),(-130,1120),
            (150,1220),(450,1120),(620,1300)],'avenue','ice')
        self.add('snow-view','雪峰观景线',[(-130,1120),(-300,1410),(-100,1570),(160,1580),(400,1440),(450,1120)],'street','ice')
        self.add('dunes','金字塔环游路',[(-1810,-620),(-1580,-470),(-1230,-600),(-1080,-1020),
            (-990,-1410)],'avenue','desert')
        self.add('oasis','绿洲集市路',[(-1580,-1160),(-1490,-850),(-1280,-960),(-1080,-1020)],'street','desert')
        self.add('dune-trail','沙丘穿越线',[(-1580,-470),(-1780,-820),(-1630,-1040),(-1580,-1160)],'trail','desert')
        self.add('mine-terraces','矿山盘道',[(730,670),(930,880),(1310,900),(1510,1080),
            (1440,1270),(1150,1260),(1250,1070)],'avenue','mine')
        self.add('mine-yard','矿场支线',[(1310,900),(1480,780),(1720,750)],'street','mine')
        self.add('city-west','都市西街',[(800,-200),(920,-40),(920,130),(1110,320)],'avenue','city')
        self.add('city-east','都市东街',[(1140,-230),(1220,-50),(1240,140),(1480,340)],'avenue','city')
        self.add('city-block','车站大街',[(920,130),(1090,140),(1240,140),(1590,40),(1740,120)],'street','city')
        self.add('city-south','滨河大道',[(920,-40),(1070,-70),(1220,-50)],'street','city')
        self.add('industrial','机械工厂大道',[(1140,-230),(1010,-520),(1100,-720),(1390,-710),(1510,-420)],'avenue','factory')
        self.add('factory-yard','厂区环街',[(1010,-520),(1230,-480),(1370,-300)],'street','factory')
        self.add('factory-coast','工业港海岸路',[(1390,-710),(1200,-900)],'avenue','factory')
        self.add('harbor-front','海盗港滨海公路',[(1200,-900),(940,-1030),(600,-1220),(310,-1280),(-150,-1480)],'avenue','beach')
        self.add('harbor-village','棕榈小镇路',[(590,-800),(360,-1000),(310,-1280)],'street','beach')
        self.add('harbor-west','灯塔观景道',[(-150,-1480),(-350,-1230),(-120,-590)],'trail','beach')
        # Exploration destinations: a compact festival circuit, a proper
        # climbing road to the alpine saddle, and a meandering coastal drive.
        self.add('festival-circuit','积木嘉年华试驾环',
            [(-400,-260),(-310,-315),(-350,-420),(-490,-440),(-530,-340)],
            'street','village',closed=True)
        self.add('festival-access','嘉年华入口路',
            [(-280,-180),(-325,-235),(-400,-260)],'street','village')
        self.add('alpine-hairpins','雪岭天际公路',
            [(-300,1410),(-485,1460),(-620,1550),(-480,1630),
             (-280,1590),(-125,1650),(45,1750),(285,1720),(400,1440)],'street','ice')
        self.add('coastal-lookout','落日崖海岸线',
            [(-1580,-1160),(-1480,-1330),(-1210,-1560),(-930,-1610),
             (-670,-1510),(-460,-1630),(-150,-1480)],'street','beach')
        self.add('valley-rally','林间河谷拉力线',
            [(-1080,320),(-1200,65),(-1130,-240),(-980,-470),(-740,-770)],'trail','forest')

    def nearest(self, x, y):
        best = None
        for a,b,road in self.buckets.get((math.floor(x/100),math.floor(y/100)), []):
            d,t = distance_segment(x,y,a,b)
            if best is None or d < best[0]:
                best = (d, mix(a[2],b[2],t),road,a,b,t)
        return best

    def base_graded_height(self, x, y):
        ground = natural_height(x,y)
        near = self.nearest(x,y)
        if near:
            distance, deck, road = near[:3]
            half = road['width']/2
            # Blend overlapping road corridors continuously; choosing just the
            # closest road produces a seam where two different profiles meet.
            nearby={}
            for a,b,r in self.buckets.get((math.floor(x/100),math.floor(y/100)),[]):
                d,t=distance_segment(x,y,a,b)
                if d<90 and (r['id'] not in nearby or d<nearby[r['id']][0]):
                    nearby[r['id']]=(d,mix(a[2],b[2],t))
            weighted=[((1-smooth(40,90,d))/(d*d+225),h) for d,h in nearby.values()]
            weight=sum(w for w,h in weighted)
            if weight: deck=sum(w*h for w,h in weighted)/weight
            river_d,_ = river_sample(x,y)
            lake_d = math.hypot(x-LAKE[0],y-LAKE[1])-LAKE[2]
            # Keep water beds below bridges without a discontinuous vertical
            # seam at the old 90 m river / 40 m lake grading boundary.
            bank=smooth(42,115,river_d)*smooth(5,70,lake_d)*smooth(0,60,coast_distance(x,y))
            grade=mix(deck,ground,smooth(half+30,half+128,distance))
            # Preserve the river bed under a bridge, but excavate a high bank
            # down to the road profile instead of leaving a steep mound across
            # the bridge approach.
            ground=min(grade,mix(ground,grade,bank))
        return ground

    def graded_height(self,x,y):
        ground=self.base_graded_height(x,y)
        for (cx,cy,rx,ry),level in zip(LANDMARK_PLOTS,self.plot_heights):
            radius=math.hypot((x-cx)/rx,(y-cy)/ry)
            if radius>=1.9: continue
            near=self.nearest(x,y)
            # Grading a building plot never changes the driving corridor.
            # A 20 m heightfield cell can reach back into a shoulder; include
            # its diagonal in the buffer before modifying any grid vertex.
            road_clear=1 if not near else smooth(near[2]['width']/2+40,
                near[2]['width']/2+72,near[0])
            ground=mix(ground,level,(1-smooth(1.10,1.9,radius))*road_clear)
        return ground

    def grid_height(self, ix, iy):
        key = ix,iy
        if key not in self.grid:
            self.grid[key] = self.graded_height(-EXTENT_X+ix*CELL,-EXTENT_Y+iy*CELL)
        return self.grid[key]

    def ground(self, x, y):
        """Exact interpolation of the same SW–NE triangles exported to collision."""
        gx,gy = (x+EXTENT_X)/CELL,(y+EXTENT_Y)/CELL
        ix,iy = math.floor(gx),math.floor(gy)
        u,v = gx-ix,gy-iy
        a,b,c,d = (self.grid_height(ix,iy),self.grid_height(ix+1,iy),
                   self.grid_height(ix+1,iy+1),self.grid_height(ix,iy+1))
        return a+(b-a)*u+(c-b)*v if v <= u else a+(c-d)*u+(d-a)*v

    def deck(self, road, index, x=None, y=None):
        p = road['points'][index]
        x,y = (p[0],p[1]) if x is None else (x,y)
        ground=self.ground(x,y)
        return (max(ground,p[2]) if self.bridge_at(p[0],p[1]) else ground)+.045

    def bridge_at(self,x,y):
        return (river_sample(x,y)[0]<120 or
            math.hypot(x-LAKE[0],y-LAKE[1])-LAKE[2]<60 or coast_distance(x,y)<35)

    def design(self):
        point = lambda p: [round(p[0],2),round(-p[1],2),round(p[2],3)]
        roads = [{k:r[k] for k in ('id','name','type','theme','closed','route','width')} |
                 dict(points=[point((p[0],p[1],self.deck(r,i))) for i,p in enumerate(r['points'])],
                      bridgeIndices=[i for i,p in enumerate(r['points']) if self.bridge_at(*p[:2])],
                      tunnelIndices=[i for i,p in enumerate(r['points']) if r['id']=='mine-link' and 970<p[0]<1110],
                      lengthM=round(sum(math.dist(a[:2],b[:2]) for a,b in zip(r['points'],r['points'][1:]+(r['points'][:1] if r['closed'] else [])))))
                 for r in self.roads]
        districts = [dict(id=r['id'],name=r['name'],theme=r['id'],color=r['color'],
            polygon=[[x,-y] for x,y in r['polygon']],desc=r['name']+'：高速互通、开放地形与区域探索道路。') for r in REGIONS]
        spawn_xy = [('main','繁荣广场',0,-78,0),('forest','森林入口',-1420,210,0),
            ('ice','冰河山口',-730,1420,100),('desert','沙漠绿洲',-1280,-960,90),
            ('mine','矿场入口',1310,900,270),('city','都市入口',920,-40,0),
            ('factory','工厂入口',1010,-520,0),('beach','海湾入口',600,-1220,0)]
        def spawn_height(x,y):
            near=self.nearest(x,y)
            return max(self.ground(x,y),near[1] if near and self.bridge_at(x,y) else -100)+.1
        pois = [dict(id='spawn-'+id_,name=name+'出生点',kind='spawn',at=[x,-y],y=round(spawn_height(x,y),3),heading=h,
                     desc='安全道路上的出生点。') for id_,name,x,y,h in spawn_xy]
        for id_,name,x,y in [('fountain','繁荣广场喷泉',-43,43),('forest-camp','巨树营地',-1170,370),
            ('snow-lookout','冰河观景台',-100,1500),('oasis','绿洲集市',-1420,-920),
            ('harbor','海盗港',680,-1190),('mine-view','矿山瞭望台',1390,1150),('factory-square','齿轮广场',1210,-590),
            ('festival','积木嘉年华',-420,-350),('summit','雪岭观景垭口',45,1750),
            ('sunset','落日崖观景点',-1210,-1560)]:
            pois.append(dict(id=id_,name=name,kind='social',at=[x,-y],y=round(self.ground(x,y),2),desc=name))
        for i,p in enumerate(pois): p['n']=i+1
        outline=[]
        for i in range(180):
            angle=i*math.tau/180
            # Sample the actual signed coast so the minimap includes the bay.
            lo,hi=0,2700
            for _ in range(18):
                mid=(lo+hi)/2
                if coast_distance(mid*math.cos(angle),mid*math.sin(angle)) > 0: lo=mid
                else: hi=mid
            outline.append([round(lo*math.cos(angle),1),round(-lo*math.sin(angle),1)])
        return dict(meta=dict(name='卡丁城 · 山海乐游大陆',version=5,extent=[[-EXTENT_X,-EXTENT_Y],[EXTENT_X,EXTENT_Y]],
                    units='world meters',origin='繁荣广场',axes='x 东, z 南, y 上',builder='blender/continent_scene.py',cameraFar=2000),
            roadTypes=ROAD_TYPES,roads=roads,districts=districts,pois=pois,boostPads=[],coins=[],
            world=dict(layout='grand-continent',coast=outline,river=[point(p) for p in RIVER],
                lake=dict(center=[LAKE[0],-LAKE[1]],radius=LAKE[2],level=LAKE[3]),seaLevel=0,terrainCell=CELL,openShoulders=True),
            rules=dict(instancePlayers=60,interestRadius=160,chatBubbleRadius=60,chatBubbleSeconds=6,
                districtChannel=True,cityChannel=True,afkMinutes=10,resetToRoad=True,dayNightMinutes=48))
