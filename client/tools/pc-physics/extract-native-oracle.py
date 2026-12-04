"""Execute recovered TW 1.3570 x86 physics, not a reimplementation of its maths.

Input: the image dumped by the audited loader emulator. No Windows process,
network or game login is used. Track queries, event notifications and protected
scalar storage are outside these kernels; their supplied inputs/skips are listed
in the output. The arithmetic/vector routines execute their original bytes.
"""
from pathlib import Path
import hashlib
import json
import math
import random
import struct
import sys
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn.x86_const import *

CLIENT = Path(__file__).resolve().parents[2]
AUDIT = CLIENT.parents[1] / 'PC物理参数核查-2026-12-04'
IMAGE = AUDIT / 'evidence/speakeasy-native-image.bin'
EXPECTED = 'e86ed9342135bc5912d33f52e9f1d586b880b303f13b7f003f7b04411de5ff7c'
blob = IMAGE.read_bytes()
assert hashlib.sha256(blob).hexdigest() == EXPECTED
uc = Uc(UC_ARCH_X86, UC_MODE_32)
uc.mem_map(0x400000, (len(blob) + 4095) & ~4095)
uc.mem_write(0x400000, blob)
HEAP, STACK, FRAME, THIS, STUB = 0x3000000, 0x3100000, 0x3180000, 0x3000000, 0x3010000
uc.mem_map(HEAP, 0x20000)
uc.mem_map(STACK, 0x100000)
uc.reg_write(UC_X86_REG_FPCW, 0x37f)
uc.reg_write(UC_X86_REG_MXCSR, 0x1f80)
initial = uc.context_save()

def f(v): return struct.unpack('<f', struct.pack('<f', v))[0]
def put(a, *v): uc.mem_write(a, struct.pack('<' + 'f' * len(v), *v))
def ptr(a, v): uc.mem_write(a, struct.pack('<I', v))
def floats(a, n): return list(struct.unpack('<' + 'f' * n, uc.mem_read(a, n * 4)))
def native(v): return [v[0], -v[2], v[1]]
def web(v): return [v[0], v[2], -v[1]]
def run(start, end):
    uc.emu_start(start, end, count=100_000)
    assert uc.reg_read(UC_X86_REG_EIP) == end, hex(uc.reg_read(UC_X86_REG_EIP))

scalars = {}
def scalar_input(machine, address, size, _):
    key = machine.reg_read(UC_X86_REG_ECX)
    assert key in scalars, f'Unexpected scalar read {key:x}'
    put(STUB + 0x100, scalars[key])
    # fld dword [supplied value]; ret. The encoded-container getter alone is
    # replaced, not any physics operation or vector helper.
    machine.reg_write(UC_X86_REG_EIP, STUB)

uc.mem_write(STUB, b'\xd9\x05' + struct.pack('<I', STUB + 0x100) + b'\xc3')
uc.hook_add(UC_HOOK_CODE, scalar_input, begin=0x65c420, end=0x65c420)
def skip(target): return lambda machine, address, size, _: machine.reg_write(UC_X86_REG_EIP, target)
# Drift-gauge bookkeeping and rail capture have separate state dependencies.
uc.hook_add(UC_HOOK_CODE, skip(0xa27a9f), begin=0xa279d9, end=0xa279d9)
uc.hook_add(UC_HOOK_CODE, skip(0xa28249), begin=0xa278e8, end=0xa278e8)
uc.hook_add(UC_HOOK_CODE, skip(0xa2a3b7), begin=0xa2a2e6, end=0xa2a2e6)

def reset():
    uc.context_restore(initial)
    uc.mem_write(THIS, bytes(0x1000))
    uc.mem_write(FRAME - 0x1000, bytes(0x2000))
    uc.reg_write(UC_X86_REG_EBP, FRAME)
    uc.reg_write(UC_X86_REG_ESP, FRAME - 0x1000)
    ptr(FRAME - 4, THIS)
    scalars.clear()

def collision(case):
    reset()
    scalars[THIS + 0xa04] = case['input'][0]
    put(THIS + 0xc0, *native(case['velocity']))
    put(THIS + 0xcc, *native(case['angularVelocity']))
    put(THIS + 0xa38, *native(case['right']))
    put(THIS + 0xa44, *native(case['up']))
    put(THIS + 0xa50, *native(case['forward']))
    put(THIS + 0xa20, case['input'][1])
    uc.mem_write(THIS + 0xa2c, bytes([case['input'][2]]))
    uc.mem_write(THIS + 0x188, b'\x01')
    uc.mem_write(THIS + 0xa74, bytes([case['drifting']]))
    put(FRAME - 0x120, *native(case['normal']))
    put(FRAME + 0xc, f(0.65))
    # Start after the track query with one real contact; stop before the next.
    run(0xa276d3, 0xa28249)
    return {**case, 'expectedVelocity': web(floats(THIS + 0xc0, 3)),
        'expectedAngularVelocity': web(floats(THIS + 0xcc, 3))}

def suspension(case):
    reset()
    mass = case['mass']
    scalars[THIS + 0x644] = mass
    put(THIS + 0x5ec, *native(case['gravity']))
    # Original coefficient setup: k = m*abs(g.z)*.5, c+ = 0, c- = k*.2.
    run(0xa1b814, 0xa1b983)
    coefficients = floats(THIS + 0x794, 3)
    grip = floats(THIS + 0x970, 1)[0]
    put(THIS + 0x650, *case['halfExtents'])
    put(THIS + 0xa44, *native(case['up']))
    put(THIS + 0x5fc, *native(case['force']))
    put(THIS + 0x608, *native(case['torque']))
    for i, offsets in enumerate([[1, 1], [-1, 1], [1, -1], [-1, -1]]):
        put(THIS + 0x974 + i * 8, *offsets)
        put(THIS + 0x994 + i * 12, *native(case['normals'][i]))
    uc.mem_write(THIS + 0x9c4, bytes(case['hit']))
    put(THIS + 0x9d4, *case['compression'])
    put(THIS + 0x9e4, *case['compressionDelta'])
    # Enter and return from the complete original suspension-force method.
    uc.reg_write(UC_X86_REG_ECX, THIS)
    uc.reg_write(UC_X86_REG_ESP, FRAME + 0x100)
    ptr(FRAME + 0x100, STUB + 0x200)
    put(FRAME + 0x104, case['seconds'])
    run(0xa23870, STUB + 0x200)
    return {**case, 'expectedCoefficients': coefficients, 'expectedMassGravityForce': grip,
        'expectedForce': web(floats(THIS + 0x5fc, 3)),
        'expectedTorque': web(floats(THIS + 0x608, 3))}

def pair(case):
    reset()
    other = THIS + 0x2000
    uc.mem_write(other, bytes(0x1000))
    ptr(FRAME + 8, other)
    for address, body, extents, inertia in [(THIS, case['a'], 0x650, 0x944),
                                           (other, case['b'], 0x5d4, 0x5ac)]:
        put(address + 0x90, *body['position'])
        put(address + 0x9c, *sum(body['rotation'], []))
        put(address + 0xc0, *body['velocity'])
        put(address + 0xcc, *body['angularVelocity'])
        put(address + extents, body['halfWidth'], body['halfLength'])
        put(address + inertia, *[f(12 / body['mass']) if i in (0, 4, 8) else 0 for i in range(9)])
    scalars[THIS + 0x644] = case['a']['mass']
    put(THIS + 0x96c, f(1 / case['a']['mass']))
    put(other + 0x5d0, case['b']['mass'])
    # Geometry is already an overlap. Stop after impulse computation and its
    # angular cap, before user/network/event and anti-collision multipliers.
    run(0xa29d58, 0xa2a4b9)
    return {**case, 'expectedLinear': floats(FRAME - 0xd8, 3),
        'expectedAngular': floats(FRAME - 0x40, 3),
        'expectedStrength': floats(THIS + 0xae4, 1)[0]}

def airborne(case):
    reset()
    scalars[THIS + 0x644] = case['mass']
    put(THIS + 0x5ec, *native(case['gravity']))
    put(THIS + 0xdc4, case['gravityDivisor'])
    put(THIS + 0xcc, *native(case['angularVelocity']))
    put(THIS + 0xa38, *native(case['right']))
    put(THIS + 0xa44, *native(case['up']))
    put(THIS + 0xa50, *native(case['forward']))
    put(THIS + 0x5fc, *native(case['force']))
    put(THIS + 0x608, *native(case['torque']))
    ptr(THIS + 0x1cc, case['motionMode'])
    uc.mem_write(THIS + 0xaf0, bytes([case['freeOrientationLatch']]))
    # Skip only the preceding drift-state reset; execute all force/torque math
    # and native mode 4/6 orientation branches.
    run(0xa26cdd, 0xa26eb0)
    return {**case, 'expectedForce': web(floats(THIS + 0x5fc, 3)),
        'expectedTorque': web(floats(THIS + 0x608, 3))}

ordinary_road = True
def road_query(machine, address, size, _):
    machine.reg_write(UC_X86_REG_EIP, 0xa21a00 if ordinary_road else 0xa21a86)
uc.hook_add(UC_HOOK_CODE, road_query, begin=0xa21902, end=0xa21902)
def road_return(case):
    global ordinary_road
    reset()
    ordinary_road = case['ordinaryRoad']
    uc.reg_write(UC_X86_REG_ECX, THIS)
    ptr(THIS + 0x1cc, case['mode'])
    put(THIS + 0xbe0, case['timer'])
    uc.reg_write(UC_X86_REG_ESP, FRAME + 0x100)
    ptr(FRAME + 0x100, STUB + 0x200)
    put(FRAME + 0x104, case['seconds'])
    run(0xa218d0, STUB + 0x200)
    return {**case, 'expectedMode': struct.unpack('<I', uc.mem_read(THIS + 0x1cc, 4))[0],
        'expectedTimer': floats(THIS + 0xbe0, 1)[0],
        'expectedReset': bool(uc.mem_read(THIS + 0x5f8, 1)[0])}

rng = random.Random(3570)
def unit(v):
    d = math.sqrt(sum(x*x for x in v))
    return [f(x/d) for x in v]
cases = []
for i in range(160):
    normal = ([1, 0, 0] if i % 8 == 0 else [0, 0, 1] if i % 8 == 1 else
              [0, 1, 0] if i % 8 == 2 else unit([rng.uniform(-1, 1) for _ in range(3)]))
    velocity = [f(rng.uniform(-80, 80)) for _ in range(3)]
    if i < 24:
        velocity = [f(-4 * normal[0]), f(-4 * normal[1]), f(-4 * normal[2])]
    cases.append(collision({'label': f'contact-{i}', 'normal': normal, 'velocity': velocity,
        'angularVelocity': [f(rng.uniform(-.5, .5)) for _ in range(3)],
        'up': [0, 1, 0], 'right': [1, 0, 0], 'forward': [0, 0, -1],
        'input': [int(i % 3 == 0), [-1, 0, 1][i % 3], int(i % 2 == 0)],
        'drifting': int(i % 5 == 0)}))
surfaces = []
for i in range(40):
    surfaces.append(suspension({'label': f'surface-{i}', 'mass': f(60 + i * 7.3),
        'gravity': [0, f(-58.80000305175781), 0], 'halfExtents': [f(.98), f(1.32)],
        'up': unit([rng.uniform(-.1, .1), 1, rng.uniform(-.1, .1)]),
        'force': [f(rng.uniform(-100, 100)) for _ in range(3)],
        'torque': [f(rng.uniform(-10, 10)) for _ in range(3)],
        'hit': [int(i % (w + 2) != 0) for w in range(4)],
        'normals': [unit([rng.uniform(-.2, .2), 1, rng.uniform(-.2, .2)]) for _ in range(4)],
        'compression': [f(rng.uniform(0, .5)) for _ in range(4)],
        'compressionDelta': [f(rng.uniform(-.1, .1)) for _ in range(4)],
        'seconds': f(1 / 120)}))

pairs = []
for i in range(40):
    angle = i * .17
    def body(which):
        c, s = f(math.cos(angle + which * .09)), f(math.sin(angle + which * .09))
        return {'mass': f(70 + i * 2.7 + which * 23),
            'halfWidth': f(.98), 'halfLength': f(1.32), 'scaleX': 1, 'scaleY': 1,
            'position': [f(which * .8), f(which * .35), 0],
            'velocity': [f((1 - which) * (4 + i * 2)), f(which * -2), 0],
            'angularVelocity': [0, 0, f(.1 * which)],
            'rotation': [[c, -s, 0], [s, c, 0], [0, 0, 1]]}
    pairs.append(pair({'label': f'pair-{i}', 'a': body(0), 'b': body(1)}))

air = []
for i in range(56):
    air.append(airborne({'label': f'air-{i}', 'mass': f(80 + i * 2.3),
        'gravity': [0, f(-58.80000305175781), 0], 'gravityDivisor': [1, 2, 4.5, 8][i % 4],
        'motionMode': i % 7, 'freeOrientationLatch': int(i >= 42),
        'angularVelocity': [f(rng.uniform(-2, 2)) for _ in range(3)],
        'up': unit([rng.uniform(-1, 1) for _ in range(3)]),
        'right': unit([rng.uniform(-1, 1) for _ in range(3)]),
        'forward': unit([rng.uniform(-1, 1) for _ in range(3)]),
        'force': [f(rng.uniform(-100, 100)) for _ in range(3)],
        'torque': [f(rng.uniform(-10, 10)) for _ in range(3)]}))
returns = [road_return({'mode': mode, 'timer': f(timer), 'seconds': f(.2), 'ordinaryRoad': ordinary})
    for mode in [0, 1, 2, 3, 4, 6] for timer in [.1, .2, .3] for ordinary in [True, False]]

out = {'schemaVersion': 1, 'nativeVersion': '1.3570.0.0',
    'nativeExeSha256': 'af8e49b96b184cfaa03b011b647282d85a13224d0ba819ddd05d9da7ad402d83',
    'unpackedImageSha256': EXPECTED, 'gravity': floats(0x10088a8, 1)[0],
    'scope': 'Original x86 track contact, car-pair impulse and complete suspension-force method; not full game or track detection.',
    'excluded': ['track geometry query', 'crash event notification', 'drift gauge bookkeeping', 'rail capture',
        'car-pair notification and final per-car multipliers', 'protected scalar storage (input values supplied to its getter)'],
    'coordinates': 'native (x,y,z) = web (x,-z,y)',
    'contactRange': ['0xa276d3', '0xa28249'], 'suspensionMethod': '0xa23870',
    'coefficientRange': ['0xa1b814', '0xa1b983'],
    'carPairRange': ['0xa29d58', '0xa2a4b9'], 'airborneRange': ['0xa26cdd', '0xa26eb0'],
    'roadReturnMethod': '0xa218d0 (road query result supplied; modes 4/6 and non-returning states)',
    'contacts': cases, 'surfaces': surfaces, 'pairs': pairs, 'airborne': air, 'roadReturns': returns}
target = CLIENT / 'src/physics/fixtures/pc-native-kernels.json'
target.write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps({'file': str(target), 'contacts': len(cases), 'surfaces': len(surfaces),
    'pairs': len(pairs), 'airborne': len(air), 'roadReturns': len(returns)}))
