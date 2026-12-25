"""Playable 山海环游大陆: Blender terrain, roads, structures and Tripo art.

Internal coordinates are XY east/north, Z up. Run via blender-city.mjs.
Generated artwork never determines the driving envelope of roads or tunnels.
"""
import os
import sys
import json
import math
import random
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import bpy
from mathutils import Vector
import scene_library as s
from continent import (Continent, EXTENT_X, EXTENT_Y, CELL, REGIONS, RIVER,
    LAKE, coast_distance, water_at, region_at, smooth, mix)

WORLD = Continent()
RNG = random.Random(20261012)
MESHES, MATERIALS, PLACED = {}, {}, []
LANDSCAPE = {'version': 5, 'streetBlocks': [], 'groves': [], 'destinations': []}
OCCUPIED = defaultdict(list)


def material(id_, rgb, road=None):
    """Reproducible tile textures, packed in GLB/RHO and saved for art iteration."""
    if id_ in MATERIALS: return MATERIALS[id_]
    size=128
    image=bpy.data.images.new('continent_'+id_,width=size,height=size)
    pixels=[]
    for y in range(size):
        for x in range(size):
            grain=(((x*73856093 ^ y*19349663)%1024)/1024-.5)*.065
            wash=.025*math.sin(x*math.tau/size)*math.sin(y*math.tau/size)
            pixels.extend([max(0,min(1,c+grain+wash)) for c in rgb]+[1])
    image.pixels=pixels
    directory=os.path.abspath(os.path.join(os.path.dirname(__file__),'../../../../design/open-world/generated-textures'))
    os.makedirs(directory,exist_ok=True)
    image.filepath_raw=os.path.join(directory,id_+'.png'); image.file_format='PNG'; image.save(); image.pack()
    mat=s.new_material('continent_'+id_,image,{'kr_road':json.dumps(road) if road is not None else ''})
    MATERIALS[id_]=mat
    return mat


ASPHALT=material('highway-asphalt',(.19,.25,.31),{})
SHOULDER=material('gravel-shoulder',(.56,.58,.52),{'surface':'dirt'})
TRAIL=material('rally-earth',(.65,.49,.29),{'surface':'dirt'})
WHITE=material('lane-white',(.91,.94,.88))
YELLOW=material('lane-amber',(.98,.70,.18))
CONCRETE=material('bridge-stone',(.63,.67,.69),{})
PLAZA=material('plaza-limestone',(.70,.67,.56),{})
ROCK=material('granite-cliff',(.43,.49,.49),{})
SNOW_ROCK=material('snow-cliff',(.84,.92,.98),{})
SANDSTONE=material('sandstone-cliff',(.76,.49,.28),{})
PINE=material('pine-canopy',(.18,.40,.23))
LEAF=material('meadow-canopy',(.30,.57,.27))
SNOW_LEAF=material('snow-canopy',(.84,.92,.98))
TRUNK=material('tree-bark',(.34,.24,.15),{})
WOOD=material('harbor-timber',(.44,.30,.17),{})
PAVING=material('sidewalk-warm-stone',(.76,.73,.64),{})
BRICK=material('town-terracotta',(.68,.43,.31),{})
FOUNDATION=material('foundation-sandstone',(.53,.48,.38),{})
FIELD=material('pasture-green',(.44,.59,.29),{'surface':'dirt'})
GOLD_FIELD=material('harvest-gold',(.70,.62,.32),{'surface':'dirt'})
FLOWER=material('flower-meadow',(.65,.55,.66))
TEAL=material('festival-teal',(.10,.63,.67),{})
CORAL=material('festival-coral',(.93,.32,.24),{})
LEAF_DARK=material('grove-dark-leaf',(.23,.44,.23))

def painted_material(id_,road=None):
    path=os.path.abspath(os.path.join(os.path.dirname(__file__),
        '../../../../design/open-world/textures/v4',id_+'.png'))
    image=s.load_image(path)
    if image is None: raise RuntimeError('Missing terrain artwork: '+path)
    image.pack()
    return s.new_material('painted_'+id_,image,{'kr_road':json.dumps(road) if road is not None else ''})

MEADOW=painted_material('meadow',{'surface':'dirt'})
SAND=painted_material('sand',{'surface':'dirt'})
GROUND={
    'village':MEADOW,
    'forest':painted_material('forest',{'surface':'dirt'}),
    'ice':painted_material('snow',{'surface':'dirt'}),
    'desert':SAND,
    'beach':SAND,
    'mine':material('quarry-earth',(.64,.45,.30),{'surface':'dirt'}),
    'factory':MEADOW,
    'city':MEADOW,
}
DRY_GRASS=material('dry-grass-transition',(.58,.58,.37),{'surface':'dirt'})
ALPINE=material('alpine-grass-stone',(.49,.54,.43),{'surface':'dirt'})
SNOW_EDGE=material('snowline-stone',(.70,.76,.73),{'surface':'dirt'})


def batch(group,mat,x,y):
    key=group,mat.name,math.floor(x/200),math.floor(y/200)
    if key not in MESHES: MESHES[key]=(s.Builder(),mat,group)
    return MESHES[key][0]


def quad(group,mat,points,tile=16):
    batch(group,mat,points[0][0],points[0][1]).face(points,[(p[0]/tile,p[1]/tile) for p in points])


def prism(group,mat,x,y,w,d,h,z=0):
    b=s.Builder(); s.box_mesh(b,w,d,h)
    b.build(f'{group}_{x:.0f}_{y:.0f}',mat,s.COL[group],(x,y,z))


def rotated_rect(x,y,w,d,yaw=0):
    a=math.radians(yaw); ca,sa=math.cos(a),math.sin(a)
    return [(x+px*ca-py*sa,y+px*sa+py*ca) for px,py in
        [(-w/2,-d/2),(w/2,-d/2),(w/2,d/2),(-w/2,d/2)]]


def patch(mat,x,y,w,d,yaw=0,lift=.065,group='plaza'):
    """Low, drivable paving follows the same triangles as the heightfield."""
    conform_polygon(group,mat,rotated_rect(x,y,w,d,yaw),
        lambda px,py: WORLD.ground(px,py)+lift)


def foundation(poly,top):
    """A fitted stone skirt, never the old large freestanding concrete cube."""
    for a,b in zip(poly,poly[1:]+poly[:1]):
        za,zb=WORLD.ground(*a)-.03,WORLD.ground(*b)-.03
        quad('props',FOUNDATION,[(a[0],a[1],za),(b[0],b[1],zb),
            (b[0],b[1],top),(a[0],a[1],top)],tile=4)


def disc(group,mat,x,y,r,z=None):
    if z is None:
        # Match the terrain triangles exactly. A large centre fan otherwise
        # interpolates across hills and hides roads crossing the town plaza.
        poly=[(x+r*math.cos(i*math.tau/48),y+r*math.sin(i*math.tau/48)) for i in range(48)]
        conform_polygon(group,mat,poly,lambda px,py: WORLD.ground(px,py)+.018)
        return
    b=batch(group,mat,x,y)
    center=(x,y,WORLD.ground(x,y)+.04 if z is None else z)
    for i in range(48):
        points=[center]
        for angle in [i*math.tau/48,(i+1)*math.tau/48]:
            px,py=x+r*math.cos(angle),y+r*math.sin(angle)
            points.append((px,py,WORLD.ground(px,py)+.05 if z is None else z))
        b.face(points,[(p[0]/12,p[1]/12) for p in points])


TERRAIN_BASE=material('continental-neutral-grain',(.92,.94,.90),{'surface':'dirt'})
TERRAIN_COLORS={}


def terrain_color(x,y,z):
    key=x,y
    if key in TERRAIN_COLORS: return TERRAIN_COLORS[key]
    def blend(a,b,t): return tuple(mix(u,v,t) for u,v in zip(a,b))
    # One material and a shared vertex palette keep every tile edge continuous.
    # The low-frequency detail is geographical; the tile texture only adds grain.
    color=(.46,.65,.34)
    forest=math.exp(-.5*(((x+1450)/540)**2+((y-550)/580)**2))
    color=blend(color,(.33,.48,.28),forest*.88)
    aridity=smooth(-330,-920,y+35*math.sin(x/160))*smooth(-650,-1140,x)
    color=blend(color,(.76,.63,.40),aridity)
    quarry=math.exp(-.5*(((x-1480)/430)**2+((y-1040)/360)**2))
    color=blend(color,(.66,.48,.34),quarry*smooth(80,160,z))
    alpine=smooth(150,280,z)*smooth(740,1080,y)
    color=blend(color,(.55,.60,.53),alpine)
    snow=smooth(260,375,z+11*math.sin(x/80)*math.cos(y/65))*smooth(900,1080,y)
    slope=math.hypot(WORLD.ground(x+CELL,y)-WORLD.ground(x-CELL,y),
        WORLD.ground(x,y+CELL)-WORLD.ground(x,y-CELL))/(2*CELL)
    snow*=1-.60*smooth(.48,1.2,slope)
    color=blend(color,(.92,.96,.96),snow)
    beach=1-smooth(35,135,coast_distance(x,y))
    color=blend(color,(.83,.74,.53),beach)
    shade=.97+.035*math.sin(x/190)*math.cos(y/240)
    result=tuple(v*shade for v in color)+(1,)
    TERRAIN_COLORS[key]=result
    return result


def terrain():
    for ix in range(2*EXTENT_X//CELL):
        for iy in range(2*EXTENT_Y//CELL):
            x,y=-EXTENT_X+ix*CELL,-EXTENT_Y+iy*CELL
            pts=[(x,y,WORLD.grid_height(ix,iy)),(x+CELL,y,WORLD.grid_height(ix+1,iy)),
                (x+CELL,y+CELL,WORLD.grid_height(ix+1,iy+1)),(x,y+CELL,WORLD.grid_height(ix,iy+1))]
            b=batch('ground',TERRAIN_BASE,x,y)
            for ids in [(0,1,2),(0,2,3)]:
                points=[pts[i] for i in ids]
                b.face(points,[(p[0]/38,p[1]/38) for p in points])
                # Builder's default face color is uniform; overwrite its three
                # fresh vertices with the continuous, edge-sharing biome colors.
                b.colors[-3:]=[terrain_color(*p) for p in points]
    print('continent: terrain heightfield and continuous biome palette complete',flush=True)


def road_frames(r):
    pts=r['points']; frames=[]
    for i,p in enumerate(pts):
        a=pts[i-1] if i or r['closed'] else p
        b=pts[(i+1)%len(pts)] if i+1<len(pts) or r['closed'] else p
        dx,dy=b[0]-a[0],b[1]-a[1]; length=math.hypot(dx,dy) or 1
        frames.append((-dy/length,dx/length))
    return frames


def ribbon(r,frames,offset,width,mat,lift=0):
    points=r['points']; count=len(points) if r['closed'] else len(points)-1
    for i in range(count):
        j=(i+1)%len(points); corners=[]
        for k,side in [(i,1),(i,-1),(j,-1),(j,1)]:
            p,n=points[k],frames[k]; d=offset+side*width/2
            x,y=p[0]+n[0]*d,p[1]+n[1]*d
            corners.append((x,y,WORLD.deck(r,k,x,y)+lift))
        # Clip the ribbon against the actual collision heightfield triangles.
        # Independent quad interpolation otherwise lets terrain poke through
        # asphalt and makes a visible/collidable step at open shoulders.
        p,q=points[i],points[j]
        dx,dy=q[0]-p[0],q[1]-p[1]; length2=dx*dx+dy*dy or 1
        bridge=WORLD.bridge_at(p[0],p[1]) or WORLD.bridge_at(q[0],q[1])
        suspended=max(WORLD.deck(r,k)-WORLD.ground(*points[k][:2]) for k in [i,j])>3
        def height(x,y):
            ground=WORLD.ground(x,y)
            t=max(0,min(1,((x-p[0])*dx+(y-p[1])*dy)/length2))
            deck=p[2]+(q[2]-p[2])*t
            top=max(ground,deck) if bridge else ground
            if mat==SHOULDER and not suspended:
                lateral=abs((x-p[0])*dy-(y-p[1])*dx)/math.sqrt(length2)
                top=mix(top,ground,smooth(r['width']/2,r['width']/2+4,lateral))
            return top+.045+lift
        conform_polygon('roads',mat,[p[:2] for p in corners],height)


def clip_polygon(poly,a,b):
    out=[]
    def side(p): return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    if not poly: return out
    last=poly[-1]; previous=side(last)
    for current in poly:
        value=side(current)
        if (value>=-1e-7)!=(previous>=-1e-7):
            t=previous/(previous-value)
            out.append((last[0]+(current[0]-last[0])*t,last[1]+(current[1]-last[1])*t))
        if value>=-1e-7: out.append(current)
        last,previous=current,value
    return out


def conform_polygon(group,mat,poly,height):
    x0,x1=math.floor(min(p[0] for p in poly)/CELL),math.floor(max(p[0] for p in poly)/CELL)
    y0,y1=math.floor(min(p[1] for p in poly)/CELL),math.floor(max(p[1] for p in poly)/CELL)
    for ix in range(x0,x1+1):
        for iy in range(y0,y1+1):
            x,y=ix*CELL,iy*CELL
            corners=[(x,y),(x+CELL,y),(x+CELL,y+CELL),(x,y+CELL)]
            for ids in [(0,1,2),(0,2,3)]:
                clipped=poly
                tri=[corners[k] for k in ids]
                for a,b in zip(tri,tri[1:]+tri[:1]): clipped=clip_polygon(clipped,a,b)
                if len(clipped)<3: continue
                points=[(px,py,height(px,py)) for px,py in clipped]
                # Fan triangulation is stable for these convex clipped polygons.
                builder=batch(group,mat,x,y)
                for k in range(1,len(points)-1):
                    a,b,c=points[0],points[k],points[k+1]
                    if abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))<1e-6: continue
                    builder.face([a,b,c],[(p[0]/10,p[1]/10) for p in [a,b,c]])


def bridge_segment(r,i,j,frames):
    pts=r['points']; width=r['width']+5; p,q=pts[i],pts[j]
    for side in [-1,1]:
        a=(p[0]+frames[i][0]*side*width/2,p[1]+frames[i][1]*side*width/2,WORLD.deck(r,i))
        b=(q[0]+frames[j][0]*side*width/2,q[1]+frames[j][1]*side*width/2,WORLD.deck(r,j))
        quad('roads',CONCRETE,[a,b,(b[0],b[1],b[2]+1.0),(a[0],a[1],a[2]+1.0)])
        quad('roads',CONCRETE,[(a[0],a[1],a[2]-2),(b[0],b[1],b[2]-2),b,a])
    if i%5==0:
        ground=WORLD.ground(p[0],p[1]); height=WORLD.deck(r,i)-ground
        if height>3: prism('roads',CONCRETE,p[0],p[1],4,5,height-1,ground)


def roads():
    spans=0
    for r in WORLD.roads:
        frames=road_frames(r)
        for side in [-1,1]: ribbon(r,frames,side*(r['width']/2+2),4,SHOULDER,lift=-.015)
        ribbon(r,frames,0,r['width'],TRAIL if r['type']=='trail' else ASPHALT)
        if r['type']!='trail':
            for side in [-1,1]: ribbon(r,frames,side*(r['width']/2-.7),.18,WHITE,lift=.015)
            ribbon(r,frames,0,.22,YELLOW,lift=.016)
            if r['type']=='expressway':
                for i in range(0,len(r['points'])-1,3):
                    sub=dict(r,points=r['points'][i:i+2],closed=False)
                    for side in [-1,1]: ribbon(sub,frames[i:i+2],side*r['width']/4,.15,WHITE,lift=.018)
        for i in range(len(r['points']) if r['closed'] else len(r['points'])-1):
            j=(i+1)%len(r['points'])
            if all(WORLD.deck(r,k)-WORLD.ground(*r['points'][k][:2])>3 for k in [i,j]):
                bridge_segment(r,i,j,frames); spans+=1
    print(f'continent: {len(WORLD.roads)} roads; {spans} elevated segments',flush=True)


def waters():
    sea=painted_material('ocean')
    river=sea
    for x in range(-EXTENT_X,EXTENT_X,200):
        for y in range(-EXTENT_Y,EXTENT_Y,200):
            quad('water',sea,[(x,y,0),(x+200,y,0),(x+200,y+200,0),(x,y+200,0)],tile=80)
    for a,b in zip(RIVER,RIVER[1:]):
        dx,dy=b[0]-a[0],b[1]-a[1]; length=math.hypot(dx,dy); nx,ny=-dy/length,dx/length
        quad('water',river,[(a[0]-nx*33,a[1]-ny*33,a[2]),(b[0]-nx*33,b[1]-ny*33,b[2]),
            (b[0]+nx*33,b[1]+ny*33,b[2]),(a[0]+nx*33,a[1]+ny*33,a[2])],tile=30)
        disc('water',river,a[0],a[1],34,a[2])
    disc('water',river,LAKE[0],LAKE[1],LAKE[2],LAKE[3])


def open_spot(x,y,radius,plaza=False,margin=5):
    if coast_distance(x,y)<30 or water_at(x,y) is not None: return False
    near=WORLD.nearest(x,y)
    if near and near[0]<near[2]['width']/2+radius+margin: return False
    if not plaza and math.hypot(x,y)<108: return False
    cx,cy=math.floor(x/100),math.floor(y/100)
    for ix in range(cx-2,cx+3):
        for iy in range(cy-2,cy+3):
            for px,py,rad in OCCUPIED[(ix,iy)]:
                if math.hypot(x-px,y-py)<radius+rad+2: return False
    return True


def prop(id_,x,y,yaw=0,scale=1,force=False,z=None,plaza=False):
    size=s.ASSETS[id_]['size']; w,d=size[0]*scale,size[1]*scale
    radius=math.hypot(w,d)/2
    if not force and not open_spot(x,y,radius,plaza): return False
    footprint=rotated_rect(x,y,w,d,yaw)
    midpoints=[((footprint[a][0]+footprint[b][0])/2,(footprint[a][1]+footprint[b][1])/2)
        for a,b in [(0,3),(1,2),(0,1),(3,2)]]
    sample_points=footprint+[(x,y)]+midpoints
    samples=[WORLD.ground(*p) for p in sample_points]
    top,low=max(samples),min(samples)
    natural=id_.startswith(('f_rock','d_rock','b_rock','i_crystal','i_iceblock'))
    foundation_top=None
    if z is None:
        z=low-.12 if natural else WORLD.ground(x,y)
        if s.ASSETS[id_]['collider']=='box' and not natural:
            # Streets are intentionally sited on broad low-slope terraces.
            # Reject steep plots instead of balancing houses on giant cubes.
            if top-low>2.0: return False
            z=top+.025
            if top-low>.16:
                foundation(footprint,z)
                foundation_top=z
    s.place(id_,x,y,yaw,z=z,scale=scale)
    OCCUPIED[(math.floor(x/100),math.floor(y/100))].append((x,y,radius))
    near=WORLD.nearest(x,y)
    PLACED.append(dict(asset=id_,x=round(x,2),y=round(y,2),z=round(z,3),yaw=round(yaw,3),scale=scale,
        footprint=dict(width=round(w,3),depth=round(d,3),radius=round(radius,3)),
        groundSamples=[round(v,3) for v in samples],foundationBase=round(low,3),
        groundSamplePoints=[dict(x=round(p[0],3),y=round(p[1],3),height=round(h,3)) for p,h in zip(sample_points,samples)],
        foundationTop=round(foundation_top,3) if foundation_top is not None else None,
        clearance=round(near[0]-near[2]['width']/2-radius,3) if near else None,
        forceReason='water-landmark' if force and id_=='p_pirate_ship' else None))
    return True


def along_road(id_,assets,spacing=56,offset=32,scale=1):
    road=next(r for r in WORLD.roads if r['id']==id_)
    for i,(p,angle) in enumerate(s.along([v[:2] for v in road['points']],spacing,road['closed'],18)):
        for side in [-1,1]:
            nx,ny=-math.sin(math.radians(angle)),math.cos(math.radians(angle))
            prop(assets[i%len(assets)],p[0]+side*nx*offset,p[1]+side*ny*offset,angle-side*90,scale)


def streetscape(id_,assets,spacing=31,setback=27,scale=1.05,paving=PAVING):
    """Readable streets with consistent frontages, footpaths and small courts."""
    road=next(r for r in WORLD.roads if r['id']==id_)
    frames=road_frames(road)
    for side in [-1,1]:
        ribbon(road,frames,side*(road['width']/2+4.0),4.8,paving,lift=.008)
        ribbon(road,frames,side*(road['width']/2+1.7),.25,BRICK,lift=.012)
    placed=0
    for i,(p,angle) in enumerate(s.along([v[:2] for v in road['points']],spacing,road['closed'],22)):
        nx,ny=-math.sin(math.radians(angle)),math.cos(math.radians(angle))
        for side in [-1,1]:
            # Small public courtyards break up street walls every fourth plot.
            x,y=p[0]+side*nx*setback,p[1]+side*ny*setback
            if i%5==3:
                if prop('v_tree_pink' if road['theme']=='village' else 'c_tree',x,y,scale=.65):
                    patch(paving,x,y,16,18,angle)
                    prop('v_bench',x+nx*side*8,y+ny*side*8,angle-side*90,plaza=True)
                continue
            asset=assets[(i+(1 if side>0 else 0))%len(assets)]
            yaw=angle-side*90
            if prop(asset,x,y,yaw,scale):
                placed+=1
                # Front forecourt physically links each house to the sidewalk.
                depth=max(8,setback-road['width']/2-2)
                px,py=p[0]+side*nx*(road['width']/2+depth/2+2),p[1]+side*ny*(road['width']/2+depth/2+2)
                patch(paving,px,py,spacing*.83,depth,angle)
        if i%2==0:
            side=-1 if i%4==0 else 1
            offset=road['width']/2+9
            prop('v_lamp',p[0]+side*nx*offset,p[1]+side*ny*offset,angle,scale=.7,plaza=True)
    LANDSCAPE['streetBlocks'].append(dict(road=id_,buildings=placed,spacing=spacing,setback=setback))


def site_landmark(id_,x,y,yaw,scale):
    # Search nearby along contours, keeping anchors recognizable and roads clear.
    for radius in [0,16,32,55,80,110,150,190]:
        for i in range(1 if radius==0 else 20):
            a=i*math.tau/20
            px,py=x+radius*math.cos(a),y+radius*math.sin(a)
            if prop(id_,px,py,yaw,scale):
                if s.ASSETS[id_]['collider']=='box':
                    w,d,_=s.ASSETS[id_]['size']
                    patch(BRICK if id_.startswith('v_') else PAVING,px,py,w*scale+10,d*scale+10,yaw)
                return
    raise RuntimeError('No safe landmark site: '+id_)


def landmarks():
    disc('plaza',PLAZA,0,0,102)
    # Offset the fountain into the northwest garden: both through streets stay
    # unobstructed and their driving collision remains the terrain surface.
    prop('v_fountain',-43,43,scale=.85,plaza=True)
    disc('plaza',BRICK,-43,43,19)
    for x,y in [(-78,45),(-45,78),(76,43),(46,78),(-72,-54),(70,-53)]:
        if prop('v_tree_pink',x,y,scale=.6,plaza=True):
            disc('plaza',FIELD,x,y,5)
    for x,y,yaw in [(-65,30,90),(-30,68,0),(57,57,135),(-60,-60,45),(56,-65,0)]:
        prop('v_bench',x,y,yaw,scale=1,plaza=True)
    for x,y in [(-86,22),(-22,87),(85,-22),(22,-87),(-85,-22),(22,87)]:
        prop('v_lamp',x,y,scale=.75,plaza=True)
    # Flush zebra markings make the town entrance legible from kart height.
    for x in range(-7,8,3):
        patch(WHITE,x,-87,1.5,4,lift=.072)
    for id_,x,y,yaw,scale in [
        ('v_clocktower',-135,112,0,1.15),('v_windmill',-440,360,0,1.1),
        ('v_shop',130,140,180,1.05),('v_cafe',-135,-100,0,1.05),
        ('f_oak',-1170,630,0,1.5),('f_tower',-1570,600,0,1.15),('f_cabin',-1190,345,100,1),
        ('i_castle',-20,1370,0,1.5),('i_crystal',-355,1280,0,1.4),('i_lodge',175,1360,0,1.05),
        ('d_pyramid',-1425,-690,30,1.35),('d_pyramid',-1640,-850,-15,.9),('d_sphinx',-1245,-770,0,1.25),
        ('m_headframe',1360,1160,-20,1.15),('m_workshop',1050,1020,0,1),
        ('q_factory',1265,-610,0,1.05),('q_gear',1120,-550,0,1),('q_tank',1400,-520,0,1),
        ('c_tower_a',1060,45,0,1.2),('c_tower_c',1390,80,0,1),('c_station',1490,190,0,1),
        ('p_harbor_tower',620,-1135,180,1),('b_lighthouse',840,-1170,0,1.05)]:
        site_landmark(id_,x,y,yaw,scale)
    prop('p_pirate_ship',955,-1450,-25,1.35,force=True,z=-4)
    for i in range(8): prism('props',WOOD,800+i*20,-1300-i*12,26,18,2,1)


def settlements():
    homes=['v_house_a','v_house_b','v_house_c','v_shop','v_house_d','v_cafe']
    for id_ in ['town-ns','town-ew','town-west','town-east','town-cross','town-south']:
        streetscape(id_,homes,31,28,1.05)
    for id_ in ['city-west','city-east','city-block','city-south']:
        streetscape(id_,['c_tower_b','c_tower_d','c_mall','c_tower_c'],60,43,.9)
    streetscape('harbor-front',['b_hut','v_house_c','b_surfshop'],36,27,1.05,BRICK)
    streetscape('harbor-village',['b_hut','b_surfshop','v_house_b'],35,27,1.05,BRICK)
    streetscape('oasis',['d_house','d_market','d_house'],33,26,1.05,PLAZA)
    along_road('industrial',['q_tank','m_workshop','c_gasstation'],85,42,1)
    along_road('mine-terraces',['m_cart','m_workshop','d_rock'],110,36,.9)
    along_road('snow-pass',['i_pine','i_igloo','i_lodge'],95,34,1)
    along_road('forest-loop',['f_pine_a','f_oak','f_cabin','f_pine_b'],115,35,.85)
    for theme,ids,count in [('forest',['f_pine_a','f_oak','f_mushroom'],32),
        ('ice',['i_pine','i_crystal','i_iceblock'],28),('desert',['d_cactus_a','d_rock','d_obelisk'],38),
        ('beach',['b_palm','b_rock','b_umbrella'],46)]:
        poly=next(r for r in REGIONS if r['id']==theme)['polygon']
        for _ in range(count):
            for _ in range(12):
                x,y=RNG.uniform(min(p[0] for p in poly),max(p[0] for p in poly)),RNG.uniform(min(p[1] for p in poly),max(p[1] for p in poly))
                if region_at(x,y)==theme and prop(RNG.choice(ids),x,y,RNG.uniform(0,360),RNG.uniform(.65,1.1)): break


def cone(group,mat,x,y,z,r,h,n=7):
    b=batch(group,mat,x,y)
    for i in range(n):
        a,c=i*math.tau/n,(i+1)*math.tau/n
        b.face([(x+r*math.cos(a),y+r*math.sin(a),z),(x+r*math.cos(c),y+r*math.sin(c),z),(x,y,z+h)],[(0,0),(1,0),(.5,1)])


def canopy(mat,x,y,z,r,h):
    """Faceted rounded crowns distinguish deciduous groves from alpine pines."""
    n=7; levels=[(0,.45),(.28,1),(.72,.86),(1,.1)]
    for (az,ar),(bz,br) in zip(levels,levels[1:]):
        for i in range(n):
            p,q=i*math.tau/n,(i+1)*math.tau/n
            quad('props',mat,[(x+r*ar*math.cos(p),y+r*ar*math.sin(p),z+h*az),
                (x+r*ar*math.cos(q),y+r*ar*math.sin(q),z+h*az),
                (x+r*br*math.cos(q),y+r*br*math.sin(q),z+h*bz),
                (x+r*br*math.cos(p),y+r*br*math.sin(p),z+h*bz)])


def small_tree(x,y,h,conifer=False,snow=False):
    z=WORLD.ground(x,y); radius=h*(.25 if conifer else .32)
    cone('props',TRUNK,x,y,z,.32,h*.65,5)
    mat=PINE if conifer else LEAF_DARK if RNG.random()<.4 else LEAF
    if conifer:
        for level in range(3):
            cone('props',SNOW_LEAF if snow and level==2 else mat,x,y,
                z+h*(.24+.20*level),radius*(1-.24*level),h*.38,7)
    else:
        canopy(mat,x,y,z+h*.38,radius,h*.62)
    OCCUPIED[(math.floor(x/100),math.floor(y/100))].append((x,y,radius*.58))


def pastoral_fields():
    # Distinct empty, drivable meadow/crop parcels make the groves readable.
    for cx,cy,rx,ry,mat in [(-390,550,165,85,FIELD),(95,-725,210,115,GOLD_FIELD),
        (490,55,100,130,FIELD),(-1090,-290,125,160,GOLD_FIELD),(-320,-1080,155,90,FIELD)]:
        for x in range(math.floor((cx-rx)/CELL)*CELL,math.ceil((cx+rx)/CELL)*CELL,CELL):
            for y in range(math.floor((cy-ry)/CELL)*CELL,math.ceil((cy+ry)/CELL)*CELL,CELL):
                if ((x-cx)/rx)**2+((y-cy)/ry)**2>1+.07*math.sin(x/35): continue
                near=WORLD.nearest(x+CELL/2,y+CELL/2)
                if water_at(x,y) is not None or coast_distance(x,y)<80: continue
                if near and near[0]<near[2]['width']/2+30: continue
                patch(mat,x+CELL/2,y+CELL/2,CELL,CELL,lift=.012,group='ground')


def wilderness():
    # Groves with deliberate clearings replace the random 22–46m spike forest.
    # Each cluster has a separate silhouette; town streets stay visually open.
    groves=[(-1610,430,210,180,140),(-1520,860,230,155,155),(-1090,910,185,140,110),
        (-1070,570,170,165,110),(-1380,90,240,120,135),(-1840,100,150,210,90),
        (-1930,730,110,130,65),(-735,405,140,110,75),(-360,620,170,100,60),
        (465,520,155,100,65),(580,80,100,125,45),(145,-690,140,80,50),
        (-405,-800,95,160,55),(-910,-1180,130,100,45),
        (-700,1310,150,95,100),(-260,1190,180,85,100),(340,1240,130,95,90),
        (730,1120,140,130,65),(970,835,140,100,55),(1520,650,110,150,50)]
    count=0
    for cx,cy,rx,ry,target in groves:
        local=0
        for _ in range(target*5):
            if local>=target: break
            x,y=cx+RNG.gauss(0,.52)*rx,cy+RNG.gauss(0,.52)*ry
            if ((x-cx)/rx)**2+((y-cy)/ry)**2>1: continue
            if not open_spot(x,y,4.4,margin=10): continue
            if -520<x<415 and -535<y<375: continue
            z=WORLD.ground(x,y)
            if z<3 or z>325: continue
            theme=region_at(x,y)
            h=RNG.uniform(10,20) if theme in ['forest','ice'] else RNG.uniform(6.5,11.5)
            small_tree(x,y,h,conifer=theme in ['forest','ice'] and RNG.random()<.72,snow=z>265)
            local+=1; count+=1
        LANDSCAPE['groves'].append(dict(center=[cx,cy],radii=[rx,ry],trees=local))
    pastoral_fields()
    print(f'continent: {len(PLACED)} human-scale Tripo props, {count} clustered trees',flush=True)


def festival():
    """Toy-brick paddock in the west pocket between the circuit and highway."""
    if not any(r['id']=='festival-circuit' for r in WORLD.roads): return
    x,y=-470,-380
    constructs=LANDSCAPE.setdefault('constructs',[])

    def footprint(id_,cx,cy,width,depth,yaw,kind):
        poly=rotated_rect(cx,cy,width,depth,yaw)
        # Test corners and the entire interior every <=2m, against EVERY road
        # width in the spatial bucket. A nearest-centre-only query can miss a
        # wider highway when a narrow circuit happens to be slightly closer.
        samples=[]; minimum=1e9
        nx,ny=max(1,math.ceil(width/2)),max(1,math.ceil(depth/2))
        for ix in range(nx+1):
            for iy in range(ny+1):
                u,v=ix/nx,iy/ny
                px=poly[0][0]+u*(poly[1][0]-poly[0][0])+v*(poly[3][0]-poly[0][0])
                py=poly[0][1]+u*(poly[1][1]-poly[0][1])+v*(poly[3][1]-poly[0][1])
                samples.append(WORLD.ground(px,py))
                for ra,rb,road in WORLD.buckets.get((math.floor(px/100),math.floor(py/100)),[]):
                    dx,dy=rb[0]-ra[0],rb[1]-ra[1]
                    t=max(0,min(1,((px-ra[0])*dx+(py-ra[1])*dy)/(dx*dx+dy*dy or 1)))
                    clearance=math.hypot(px-ra[0]-t*dx,py-ra[1]-t*dy)-road['width']/2
                    minimum=min(minimum,clearance)
        if minimum<8: raise RuntimeError(f'Festival footprint overlaps road or shoulder: {id_} ({minimum:.3f}m)')
        record=dict(id=id_,destination='festival',kind=kind,footprint=[[round(px,3),round(py,3)] for px,py in poly],
            sampleSpacing=2,requiredRoadEdgeClearance=8,minRoadEdgeClearance=round(minimum,3),
            groundMin=round(min(samples),3),groundMax=round(max(samples),3))
        constructs.append(record)
        return min(samples),max(samples),record

    # The original large patch crossed inner-ring. This smaller, fully tested
    # plaza sits entirely in its southwest pocket, retaining every road marking.
    footprint('festival-paddock',x,y,66,38,-8,'paving')
    patch(PLAZA,x,y,66,38,yaw=-8)
    for id_,px,py,mat in [('festival-teal-court',-484,-378,TEAL),('festival-coral-court',-458,-378,CORAL)]:
        footprint(id_,px,py,24,20,-8,'paving')
        patch(mat,px,py,24,20,yaw=-8)

    for i,sx in enumerate([-494,-470,-446]):
        sy=-392
        last_top=0
        for level in range(3):
            py=sy-level*2.3
            low,high,record=footprint(f'festival-stand-{i}-{level}',sx,py,19,2.3,0,'stand')
            # Embed the bottom below the lowest point, with a level seat above
            # the highest point; no part of a stand floats over its sloped site.
            base=low-.04; top=high+.6*(level+1)
            prism('props',TEAL if i%2 else CORAL,sx,py,19,2.3,top-base,base)
            record.update(base=round(base,3),top=round(top,3))
            last_top=top
        for dx in [-6,0,6]:
            cone('props',YELLOW,sx+dx,sy-4.6,last_top,.7,.3,8)

    for i,(px,py) in enumerate([(-491,-362),(-455,-370)]):
        low,high,record=footprint(f'festival-flag-{i}',px+2.5,py,6,1,0,'flag')
        z=WORLD.ground(px,py)
        prism('props',WOOD,px,py,.65,.65,11,z)
        quad('props',CORAL if i==0 else TEAL,
            [(px,py,z+7),(px+5,py,z+7.5),(px+5,py,z+10.7),(px,py,z+11)])
        record.update(base=round(z,3),top=round(z+11,3))
    LANDSCAPE['destinations'].append(dict(id='festival',name='积木嘉年华赛车场',center=[x,y],
        road='festival-circuit',features=['open-access circuit','terracotta and teal module stands','paddock','festival flags']))


def tunnel():
    r=next(r for r in WORLD.roads if r['id']=='mine-link'); frames=road_frames(r)
    indices=[i for i,p in enumerate(r['points']) if 970<p[0]<1110]
    for i,j in zip(indices,indices[1:]):
        half=r['width']/2+4; left=[]; right=[]
        for k in [i,j]:
            pt=r['points'][k]; n=frames[k]; z=WORLD.deck(r,k)
            left.append((pt[0]+n[0]*half,pt[1]+n[1]*half,z))
            right.append((pt[0]-n[0]*half,pt[1]-n[1]*half,z))
        for edge in [left,right]:
            a,b=edge; quad('roads',SANDSTONE,[a,b,(b[0],b[1],b[2]+13),(a[0],a[1],a[2]+13)])
        a,b=left; c,d=right
        quad('roads',SANDSTONE,[(a[0],a[1],a[2]+13),(b[0],b[1],b[2]+13),(d[0],d[1],d[2]+13),(c[0],c[1],c[2]+13)])
        quad('roads',SANDSTONE,[(a[0]-3,a[1]+3,a[2]+17),(c[0]+3,c[1]-3,c[2]+17),(d[0]+3,d[1]-3,d[2]+17),(b[0]-3,b[1]+3,b[2]+17)])


def render_overview():
    s.COL['colliders'].hide_render=True; scene=bpy.context.scene
    scene.render.engine='CYCLES'; scene.cycles.samples=20; scene.cycles.use_denoising=True
    scene.render.resolution_x=1920; scene.render.resolution_y=1440; scene.render.resolution_percentage=100
    if scene.world is None: scene.world=bpy.data.worlds.new('Mountain sea daylight')
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.55,.67,.8,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.6
    bpy.ops.object.light_add(type='SUN',location=(0,0,2000))
    sun=bpy.context.object; sun.rotation_euler=(.4,-.5,-.35); sun.data.energy=2.6; sun.data.angle=.12
    bpy.ops.object.camera_add(location=(280,-3850,4300))
    camera=bpy.context.object; camera.rotation_euler=(Vector((0,0,40))-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.type='ORTHO'; camera.data.ortho_scale=5350; camera.data.clip_end=20000; scene.camera=camera
    scene.view_settings.view_transform='Standard'; scene.render.image_settings.file_format='PNG'
    scene.render.filepath=os.path.join(s.OUT_DIR,'continent-overview.png')
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(s.OUT_DIR,'kartcity.blend'))
    bpy.ops.render.render(write_still=True)


terrain(); roads(); waters(); landmarks(); settlements(); festival(); wilderness(); tunnel()
for key,(builder,mat,group) in MESHES.items():
    obj=builder.build('_'.join(str(v) for v in key),mat,s.COL[group])
    if obj and group=='ground':
        for face in obj.data.polygons: face.use_smooth=True
os.makedirs(s.OUT_DIR,exist_ok=True)
with open(os.path.join(s.OUT_DIR,'kartcity-design.json'),'w') as f: json.dump(WORLD.design(),f,ensure_ascii=False,indent=2); f.write('\n')
with open(os.path.join(s.OUT_DIR,'continent-props.json'),'w') as f: json.dump(PLACED,f,ensure_ascii=False,indent=2)
with open(os.path.join(s.OUT_DIR,'continent-landscape.json'),'w') as f: json.dump(LANDSCAPE,f,ensure_ascii=False,indent=2)
missing=[id_ for id_,obj in s._templates.items() if obj.get('kr_placeholder')]
if missing: raise RuntimeError('Missing generated assets: '+','.join(missing))
print('continent: exporting playable world',flush=True)
bpy.ops.object.select_all(action='DESELECT')
bpy.ops.export_scene.gltf(filepath=os.path.join(s.OUT_DIR,'kartcity.glb'),export_format='GLB',export_extras=True,
    export_apply=True,export_yup=True,export_image_format='AUTO',export_materials='EXPORT',export_normals=True,
    export_texcoords=True,export_vertex_color='ACTIVE',use_visible=True,export_animations=False,
    export_skins=False,export_morph=False,export_lights=False,export_cameras=False)
# glTF multiplies COLOR_0 automatically; Cycles needs the equivalent nodes.
from vertex_preview import apply_vertex_colors
apply_vertex_colors()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(s.OUT_DIR,'kartcity.blend'))
if '--render' in sys.argv: render_overview()
print('continent: exported GLB, editable Blender scene and world data',flush=True)
