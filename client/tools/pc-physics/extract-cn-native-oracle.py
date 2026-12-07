"""Execute the CN KartRider.exe (x86-64) vehicle physics, not a reimplementation of its maths.

Input: the CN client's KartRider.exe as it is on disk. Its .text and .rdata are
not packed, so the vehicle functions are read straight from the file and run in
an emulator. No Windows process, network or game login is used.

What is supplied instead of executed is listed in the output under `excluded`:
track geometry queries, rail capture and event notifications. Protected values
(mass, half extents, driving input) are read by the client's own getter; only
its substitution tables, which the client fills at start-up, are set here to
the identity so that a stored value is its plain IEEE bytes.

Usage: python extract-cn-native-oracle.py [path/to/KartRider.exe]
Needs the `unicorn` package.
"""
from pathlib import Path
import hashlib
import json
import math
import random
import struct
import sys
from unicorn import Uc, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE, UcError
from unicorn.x86_const import *

CLIENT = Path(__file__).resolve().parents[2]
EXE = Path(sys.argv[1]) if len(sys.argv) > 1 else CLIENT.parents[1] / 'kart' / 'KartRider.exe'
EXPECTED = 'b80b89718e42e4900afd0d0a5be5b827cf2f7b2429900f8cc33d995c480f8e64'
raw = EXE.read_bytes()
assert hashlib.sha256(raw).hexdigest() == EXPECTED, 'not the audited CN KartRider.exe'

# --- image -----------------------------------------------------------------
pe = struct.unpack_from('<I', raw, 0x3c)[0]
sections = struct.unpack_from('<H', raw, pe + 6)[0]
optional = pe + 24
BASE = struct.unpack_from('<Q', raw, optional + 24)[0]
IMAGE_SIZE = struct.unpack_from('<I', raw, optional + 56)[0]
table = optional + struct.unpack_from('<H', raw, pe + 20)[0]
image = bytearray(IMAGE_SIZE)
for index in range(sections):
    name, vsize, rva, rsize, offset = struct.unpack_from('<8sIIII', raw, table + index * 40)
    size = min(vsize, rsize)
    image[rva:rva + size] = raw[offset:offset + size]
TIMESTAMP = struct.unpack_from('<I', raw, pe + 8)[0]

uc = Uc(UC_ARCH_X86, UC_MODE_64)
uc.mem_map(BASE, (IMAGE_SIZE + 0xfff) & ~0xfff)
uc.mem_write(BASE, bytes(image))
STACK, STACK_SIZE = 0x7ff000000000, 0x200000
HEAP, HEAP_SIZE = 0x10000000, 0x400000
TEB = 0x20000000
RETURN = HEAP + HEAP_SIZE - 0x1000
KEYS = HEAP + HEAP_SIZE - 0x20000
THIS = HEAP + 0x10000
RESULT = THIS + 0x1800
uc.mem_map(STACK, STACK_SIZE)
uc.mem_map(HEAP, HEAP_SIZE)
uc.mem_map(TEB, 0x10000)
uc.reg_write(UC_X86_REG_GS_BASE, TEB)
uc.reg_write(UC_X86_REG_MXCSR, 0x1f80)

# Protected-value tables (filled by the client at start-up): key bytes,
# substitution, inverse substitution and checksum words.
KEY_POINTER, SUBSTITUTION, INVERSE, CHECKSUM = 0x9885ab0, 0x98859b0, 0x98858b0, 0x98856b0
uc.mem_write(BASE + KEY_POINTER, struct.pack('<Q', KEYS))
uc.mem_write(BASE + SUBSTITUTION, bytes(range(256)))
uc.mem_write(BASE + INVERSE, bytes(range(256)))
uc.mem_write(BASE + CHECKSUM, bytes(0x200))     # 256 words; the inverse table follows it
initial = uc.context_save()

def f(v): return struct.unpack('<f', struct.pack('<f', v))[0]
def put(a, *v): uc.mem_write(a, struct.pack('<%df' % len(v), *v))
def floats(a, n): return list(struct.unpack('<%df' % n, uc.mem_read(a, n * 4)))
def integer(a, v): uc.mem_write(a, struct.pack('<i', v))
def byte(a, v): uc.mem_write(a, bytes([int(v)]))
def native(v): return [v[0], -v[2], v[1]]
def web(v): return [v[0], v[2], -v[1]]
def protected(offset, value):
    """key index (unique per field), re-key countdown, checksum, plain IEEE bytes."""
    uc.mem_write(THIS + offset, struct.pack('<IHHf', offset, 0x7000, 0, value))
def countdown(*offsets):
    for offset in offsets: uc.mem_write(THIS + offset, struct.pack('<H', 0x7000))

def stub(rva, handler=None):
    """Replace one callee; everything else executes its original bytes."""
    def hook(machine, address, size, _):
        if handler: handler()
        rsp = machine.reg_read(UC_X86_REG_RSP)
        machine.reg_write(UC_X86_REG_RIP, struct.unpack('<Q', machine.mem_read(rsp, 8))[0])
        machine.reg_write(UC_X86_REG_RSP, rsp + 8)
    uc.hook_add(UC_HOOK_CODE, hook, begin=BASE + rva, end=BASE + rva)

def skip(start, end):
    """Jump over one block (an event notification) inside a function."""
    uc.hook_add(UC_HOOK_CODE, lambda machine, address, size, _: machine.reg_write(UC_X86_REG_RIP, BASE + end),
        begin=BASE + start, end=BASE + start)

def reset():
    uc.context_restore(initial)
    uc.mem_write(THIS, bytes(0x2000))

def xmm(index, value):
    uc.reg_write(UC_X86_REG_XMM0 + index, int.from_bytes(struct.pack('<f', value) + bytes(12), 'little'))

def call(rva, rcx=THIS, r9=0, **scalars):
    rsp = ((STACK + STACK_SIZE - 0x8000) & ~0xf) - 8
    uc.mem_write(rsp, struct.pack('<Q', RETURN) + bytes(64))
    uc.reg_write(UC_X86_REG_RSP, rsp)
    uc.reg_write(UC_X86_REG_RCX, rcx)
    uc.reg_write(UC_X86_REG_R9, r9)
    for name, value in scalars.items(): xmm(int(name[3:]), value)
    try:
        uc.emu_start(BASE + rva, RETURN, count=2_000_000)
    except UcError as error:
        raise RuntimeError('stopped at rva %#x: %s' % (uc.reg_read(UC_X86_REG_RIP) - BASE, error))
    assert uc.reg_read(UC_X86_REG_RIP) == RETURN, hex(uc.reg_read(UC_X86_REG_RIP) - BASE)
    return uc.reg_read(UC_X86_REG_RAX)

def run(start, end, **registers):
    uc.reg_write(UC_X86_REG_RSP, (STACK + STACK_SIZE - 0x10000) & ~0xf)
    uc.reg_write(UC_X86_REG_RBP, STACK + STACK_SIZE - 0x20000)
    for name, value in registers.items(): uc.reg_write(globals()['UC_X86_REG_' + name.upper()], value)
    uc.emu_start(BASE + start, BASE + end, count=2_000_000)
    assert uc.reg_read(UC_X86_REG_RIP) == BASE + end

# --- vehicle layout (CN 2026-11 build) ---------------------------------------
POSITION, ROTATION, VELOCITY, ANGULAR = 0xe8, 0xf4, 0x118, 0x124
GROUNDED, MOTION_MODE, SCALE, RAW_HEIGHT = 0x1e0, 0x22c, 0x290, 0x298
GRAVITY, FORCE, TORQUE = 0x784, 0x794, 0x7a0
MASS, HALF_WIDTH, HALF_LENGTH = 0x7e0, 0x7ec, 0x7f8          # protected
SPRING, INVERSE_INERTIA, MASS_GRAVITY = 0x940, 0xb44, 0xb70
WHEEL_OFFSETS, WHEEL_NORMALS, WHEEL_HIT, COMPRESSION, COMPRESSION_DELTA = 0xb74, 0xb94, 0xbc4, 0xbd4, 0xbe4
INPUT_FORWARD, RAW_STEER, STEER_INVERTED = 0xc04, 0xc20, 0xc2c   # forward is protected
RIGHT, UP, FORWARD = 0xc38, 0xc44, 0xc50
ACTIVE_DRIFT, FREE_ORIENTATION, EXTRA_FORCE, GRAVITY_DIVISOR = 0xc74, 0xcf0, 0xd2c, 0xfd8
ANIMATION_OWNER, DISPLAY_SPEED, PHYSICS_STATE = 0x98, 0x19c, 0x208      # state is a protected byte
INSTANT_ACTIVE, DRAFT_MUL, DRIFT_BOOST_MUL, USE_TRANSFORM = 0x73c, 0x804, 0x81c, 0x864
FORWARD_ACCEL, BACKWARD_ACCEL, AIR_FRICTION, DRAG_FACTOR = 0x868, 0x874, 0x880, 0x88c   # protected
GRIP_BRAKE, SLIP_BRAKE, DRIFT_ESCAPE = 0x8a0, 0x8a4, 0x8cc
TRANS_ACCEL, BOOST_ACCEL, START_ACCEL_SPEED, DUAL_MUL = 0x988, 0x994, 0x9c4, 0xa2c       # protected
INST_ACCEL, WALL_MIN_VEL, SPEED_MODE, AVERAGE_NORMAL = 0xa68, 0xacc, 0xb38, 0xbc8
REVERSE_TIME, INPUT_REVERSE, LOCAL_FORWARD_SPEED, LOCAL_RIGHT_SPEED = 0xc00, 0xc10, 0xc5c, 0xc60
BODY_SPEED, ONE_SUBSTEP_DRIFT, DRAG_SCALE, DRIVE_SCALE = 0xc70, 0xc7c, 0xd20, 0xd44
GRIP_MODE, DRAFT_ACTIVE = 0x101c, 0x10a0
OWNER = HEAP + 0x40000           # object holding the animation slot at +0x388
VTABLE = HEAP + 0x41000          # the vehicle's virtual table; +0xc8 returns the road surface tag
SETUP = (0x3ec32f6, 0x3ec33e8)   # spring, damping, inverse inertia, 1/mass, mass*9.8
LONGITUDINAL, DRAG = 0x3ed0ec0, 0x3edd2c0
# steering and tires
ROAD_KIND, TIRE_TRANSIENT, DRIFT_TIMESTAMP, TRIGGER_RAW_STEER = 0x230, 0x748, 0x74c, 0x750
MAX_STEER_DEG, STEER_CONSTRAINT, DRIFT_TRIG_FACTOR, DRIFT_TRIG_TIME = 0x898, 0x89c, 0x8a8, 0x8b4   # last two protected
DRIFT_SLIP, DRIFT_LEAN, STEER_LEAN, CORNER_DRAW, FRONT_GRIP, REAR_GRIP = 0x8c0, 0x8d8, 0x8dc, 0x8ec, 0x8f8, 0x8fc
STEERING_ANGLE, STEERING_ENVELOPE, TIRE_ENVELOPE, DRIFT_DECAY = 0xc24, 0xc28, 0xc30, 0xc78
TRIGGER_PHASE, TRIGGER_TIMER, DRIFT_TAIL_LATCH, STEER_SCALE = 0xc88, 0xc8c, 0xcdc, 0xd38
STEERING = 0x3ed3ca0
ROAD_TABLE = ((0x3eb13c2, 0x3eb145b), (0x3eb15c6, 0x3eb1609))   # constructor: default tire road rows
ROAD_TABLE_ROADS = (0x3eb1eef, 0x3eb1f5a)                        # constructor: dirt and slip rows, blend
CLOCK_POINTER, EXPF = 0x9885b58, 0x7d79070
# Drift gauge. The function at 0x3edec10 enters a virtualized block (a jump into the packed section,
# not present on disk) that computes the slip charge and advances the window time. From GAUGE_TAIL
# on it is ordinary code: the 0.2 s / 0.5 s weighting, the charger factor and the accumulation.
GAUGE_WINDOW, GAUGE_ELAPSED, PENDING_GAUGE, GAUGE_FACTOR = 0xc9c, 0xca0, 0xcac, 0xb14
CHARGER_ACTIVE, CHARGER_ENABLED = 0x1196, 0x1197
GAUGE_TAIL = (0x3edefd0, 0x3edf3e4)
KEY_ALLOCATE = 0x7804ca0
SUSPENSION, AIRBORNE, INTEGRATE, COLLISION = 0x3ed05e0, 0x3edcf90, 0x3ede6e0, 0x3ee14b0
TRACK_QUERY, RAIL_CAPTURE = 0x36251e0, 0x3eddd30

contact = {'normal': None, 'calls': 0}
def track_query():
    """One supplied contact: the normal goes into the result the client passed in rdx."""
    contact['calls'] += 1
    if contact['calls'] == 1: put(uc.reg_read(UC_X86_REG_RDX) + 0xc, *contact['normal'])
    uc.reg_write(UC_X86_REG_RAX, int(contact['calls'] == 1))
stub(TRACK_QUERY, track_query)
stub(RAIL_CAPTURE)

def axes(case):
    put(THIS + RIGHT, *native(case['right']))
    put(THIS + UP, *native(case['up']))
    put(THIS + FORWARD, *native(case['forward']))

def setup(mass, gravity):
    protected(MASS, mass)
    put(THIS + GRAVITY, *native(gravity))
    run(*SETUP, rsi=THIS)

def collision(case):
    reset()
    protected(INPUT_FORWARD, float(case['input'][0]))
    protected(0xc10, 0.0)
    protected(MASS, 100.0); protected(HALF_WIDTH, f(.98)); protected(HALF_LENGTH, f(1.32))
    protected(0x9d0, 0.0); protected(0xcac, 0.0)          # drift-gauge bookkeeping reads these
    countdown(0x690, 0xca4, 0xcb0, 0xc80)
    put(THIS + SCALE, 1.0, 1.0, 1.0)
    put(THIS + VELOCITY, *native(case['velocity']))
    put(THIS + ANGULAR, *native(case['angularVelocity']))
    axes(case)
    put(THIS + RAW_STEER, float(case['input'][1]))
    byte(THIS + STEER_INVERTED, case['input'][2])
    byte(THIS + GROUNDED, 1)
    byte(THIS + ACTIVE_DRIFT, case['drifting'])
    byte(THIS + 0x768, 1)            # the crash notification was already sent
    integer(THIS + 0x108c, 4)        # contact iteration limit
    contact['normal'] = native(case['normal']); contact['calls'] = 0
    uc.mem_write(RESULT, bytes(16))
    hit = call(COLLISION, r9=RESULT, xmm2=f(.65)) & 1
    return {**case, 'expectedVelocity': web(floats(THIS + VELOCITY, 3)),
        'expectedAngularVelocity': web(floats(THIS + ANGULAR, 3)),
        'expectedResponseHit': bool(hit), 'expectedLowHit': bool(uc.mem_read(RESULT, 1)[0])}

def suspension(case):
    reset()
    setup(case['mass'], case['gravity'])
    coefficients = floats(THIS + SPRING, 3)
    grip = floats(THIS + MASS_GRAVITY, 1)[0]
    protected(HALF_WIDTH, case['halfExtents'][0]); protected(HALF_LENGTH, case['halfExtents'][1])
    put(THIS + UP, *native(case['up']))
    put(THIS + FORCE, *native(case['force']))
    put(THIS + TORQUE, *native(case['torque']))
    for i, offsets in enumerate([[1, 1], [-1, 1], [1, -1], [-1, -1]]):
        put(THIS + WHEEL_OFFSETS + i * 8, *offsets)
        put(THIS + WHEEL_NORMALS + i * 12, *native(case['normals'][i]))
    uc.mem_write(THIS + WHEEL_HIT, bytes(case['hit']))
    put(THIS + COMPRESSION, *case['compression'])
    put(THIS + COMPRESSION_DELTA, *case['compressionDelta'])
    call(SUSPENSION, xmm1=case['seconds'])
    return {**case, 'expectedCoefficients': coefficients, 'expectedMassGravityForce': grip,
        'expectedForce': web(floats(THIS + FORCE, 3)), 'expectedTorque': web(floats(THIS + TORQUE, 3))}

def airborne(case):
    reset()
    protected(MASS, case['mass'])
    countdown(0xc80)
    put(THIS + GRAVITY, *native(case['gravity']))
    put(THIS + GRAVITY_DIVISOR, case['gravityDivisor'])
    put(THIS + ANGULAR, *native(case['angularVelocity']))
    axes(case)
    put(THIS + FORCE, *native(case['force']))
    put(THIS + TORQUE, *native(case['torque']))
    integer(THIS + MOTION_MODE, case['motionMode'])
    byte(THIS + FREE_ORIENTATION, case['freeOrientationLatch'])
    call(AIRBORNE)
    return {**case, 'expectedForce': web(floats(THIS + FORCE, 3)), 'expectedTorque': web(floats(THIS + TORQUE, 3))}

def integrate(case):
    reset()
    setup(case['mass'], [0, f(-58.80000305175781), 0])
    put(THIS + VELOCITY, *native(case['velocity']))
    put(THIS + ANGULAR, *native(case['angularVelocity']))
    put(THIS + FORCE, *native(case['force']))
    put(THIS + TORQUE, *native(case['torque']))
    put(THIS + EXTRA_FORCE, *native(case['extraForce']))
    call(INTEGRATE, xmm1=case['seconds'])
    return {**case, 'expectedVelocity': web(floats(THIS + VELOCITY, 3)),
        'expectedAngularVelocity': web(floats(THIS + ANGULAR, 3))}

clock = {'ms': 0}
uc.mem_write(BASE + CLOCK_POINTER, struct.pack('<Q', VTABLE + 0xa00))
stub(VTABLE + 0xa00 - BASE, lambda: uc.reg_write(UC_X86_REG_RAX, clock['ms']))
def expf():
    """The C runtime's expf is an import that is not in the client folder: correctly rounded exp supplied."""
    value = struct.unpack('<f', uc.reg_read(UC_X86_REG_XMM0).to_bytes(16, 'little')[:4])[0]
    xmm(0, f(math.exp(value)))
stub(EXPF, expf)
skip(0x3ed4b73, 0x3ed4e15)        # "drift started" event sent when the trigger timer runs out

keys = {'next': 0x8000}
def allocate_key():
    keys['next'] += 1
    uc.reg_write(UC_X86_REG_RAX, keys['next'])
stub(KEY_ALLOCATE, allocate_key)   # key slot for a temporary protected value

def rotation(case):
    """Row-major 3x3 with columns right, -forward, up: the client's own body-state function
    (0x3ecd480) reads right and up from columns 0 and 2 and the forward axis as minus column 1."""
    right, forward, up = native(case['right']), native(case['forward']), native(case['up'])
    back = [-x for x in forward]
    put(THIS + ROTATION, *[axis[row] for row in range(3) for axis in (right, back, up)])

def protected_byte(offset, value):
    uc.mem_write(THIS + offset, struct.pack('<IHHB', offset, 0x7000, 0, int(value)))

def longitudinal(case):
    reset()
    t = case['tuning']; r = case['runtime']
    protected(MASS, t['mass'])
    put(THIS + GRAVITY, 0, 0, f(-58.80000305175781))
    run(*SETUP, rsi=THIS)                                   # mass * 9.8
    axes(case)
    put(THIS + AVERAGE_NORMAL, *native(case['averageNormal']))
    put(THIS + VELOCITY, *native(case['velocity']))
    put(THIS + FORCE, *native(case['force']))
    protected(INPUT_FORWARD, case['input']['forward']); protected(INPUT_REVERSE, case['input']['reverse'])
    for lock in (0x220, 0x6f8, 0x704): protected_byte(lock, 0)
    protected(FORWARD_ACCEL, r['liveForwardAccel']); protected(BACKWARD_ACCEL, t['backwardAccel'])
    protected(DRIVE_SCALE, r['driveScale'])
    protected_byte(PHYSICS_STATE, r['physicsState'])
    protected_byte(SPEED_MODE, 1)
    byte(THIS + USE_TRANSFORM, t['useTransformBooster'])
    uc.mem_write(THIS + ANIMATION_OWNER, struct.pack('<Q', OWNER)); integer(OWNER + 0x388, r['animationSlot'])
    protected(TRANS_ACCEL, t['transAccelFactor']); protected(BOOST_ACCEL, t['boostAccelFactor'])
    protected(START_ACCEL_SPEED, t['startForwardAccelSpeed']); protected(0x9b8, 0.0)
    protected(DRIFT_BOOST_MUL, t['driftBoostMulAccelFactor']); protected_byte(GRIP_MODE, 0)
    integer(THIS + DRAFT_ACTIVE, int(r['draftAccelerationScale'] != 1)); protected(DRAFT_MUL, r['draftAccelerationScale'])
    protected(DUAL_MUL, t['dualMulAccelFactor'])
    byte(THIS + INSTANT_ACTIVE, r['instantAccelerationActive'])
    protected(INST_ACCEL, t['instAccelFactor']); protected(WALL_MIN_VEL, t['wallCollGaugeMinVelBound'])
    put(THIS + DISPLAY_SPEED, r['cachedDisplaySpeedKmh'])
    protected_byte(ONE_SUBSTEP_DRIFT, r['oneSubstepDrift']); protected(DRIFT_ESCAPE, t['driftEscapeForce'])
    byte(THIS + ACTIVE_DRIFT, r['activeDrift'])
    byte(THIS + GROUNDED, 1)
    put(THIS + LOCAL_FORWARD_SPEED, r['localForwardSpeed']); protected(LOCAL_RIGHT_SPEED, r['localRightSpeed'])
    put(THIS + BODY_SPEED, r['bodySpeed'])
    put(THIS + REVERSE_TIME, r['reverseAccumulator'])
    put(THIS + GRIP_BRAKE, t['gripBrake'], t['slipBrake'])
    call(LONGITUDINAL, xmm1=case['seconds'])
    return {**case, 'expectedForce': web(floats(THIS + FORCE, 3)),
        'expectedVelocity': web(floats(THIS + VELOCITY, 3)),
        'expectedReverseAccumulator': floats(THIS + REVERSE_TIME, 1)[0]}

surface = {'calls': 0}
def surface_tag():
    """No road surface tag: an empty string object (length 0, shared reference count)."""
    surface['calls'] += 1
    text = OWNER + 0x800
    uc.mem_write(text - 0x18, struct.pack('<QiiiH', 0, 0, 0, 1000, 0))   # manager, length, capacity, references
    uc.mem_write(uc.reg_read(UC_X86_REG_RDX), struct.pack('<Q', text))
uc.mem_write(VTABLE + 0xc8, struct.pack('<Q', VTABLE + 0x800))
stub(VTABLE + 0x800 - BASE, surface_tag)

def drag(case):
    reset()
    uc.mem_write(THIS, struct.pack('<Q', VTABLE))
    protected(AIR_FRICTION, case['airFriction']); protected(DRAG_FACTOR, case['liveDragFactor'])
    protected(DRAG_SCALE, case['dragScale'])
    put(THIS + VELOCITY, *native(case['velocity']))
    put(THIS + ANGULAR, *native(case['angularVelocity']))
    put(THIS + FORCE, *native(case['force']))
    put(THIS + TORQUE, *native(case['torque']))
    byte(THIS + GROUNDED, case['grounded'])
    uc.reg_write(UC_X86_REG_RDX, int(case['full3DRail']))
    call(DRAG)
    return {**case, 'expectedForce': web(floats(THIS + FORCE, 3)), 'expectedTorque': web(floats(THIS + TORQUE, 3))}

tire_road_table = []
def steering(case):
    reset()
    t = case['tuning']; r = case['runtime']
    uc.mem_write(THIS, struct.pack('<Q', VTABLE))
    for start, end in ROAD_TABLE: run(start, end, rdi=THIS)
    run(*ROAD_TABLE_ROADS, rsi=THIS)
    tire_road_table[:] = floats(THIS + 0xea8, 66)        # as the constructor code leaves it
    protected(MASS, t['mass'])
    put(THIS + GRAVITY, 0, 0, f(-58.80000305175781))
    run(*SETUP, rsi=THIS)
    axes(case); rotation(case)
    put(THIS + ANGULAR, *native(case['angularVelocity']))
    put(THIS + FORCE, *native(case['force']))
    put(THIS + TORQUE, *native(case['torque']))
    protected(INPUT_FORWARD, case['input']['forward']); protected(INPUT_REVERSE, 0.0)
    put(THIS + RAW_STEER, case['input']['rawSteer']); byte(THIS + STEER_INVERTED, case['input']['steeringInverted'])
    put(THIS + MAX_STEER_DEG, t['maxSteerDeg'], t['steerConstraint'])
    protected(DRIFT_TRIG_FACTOR, t['driftTrigFactor']); protected(DRIFT_TRIG_TIME, t['driftTrigTime'])
    protected(DRIFT_SLIP, t['driftSlipFactor']); protected(CORNER_DRAW, t['cornerDrawFactor'])
    put(THIS + DRIFT_LEAN, t['driftLeanFactor'], t['steerLeanFactor'])
    put(THIS + FRONT_GRIP, t['frontGripFactor'], t['rearGripFactor'])
    put(THIS + LOCAL_FORWARD_SPEED, r['localForwardSpeed']); protected(LOCAL_RIGHT_SPEED, r['localRightSpeed'])
    put(THIS + BODY_SPEED, r['bodySpeed'])
    protected(STEER_SCALE, r['steeringExponentialScale'])
    put(THIS + STEERING_ENVELOPE, r['steeringEnvelope'])
    protected_byte(ONE_SUBSTEP_DRIFT, r['oneSubstepDrift'])
    byte(THIS + ACTIVE_DRIFT, r['activeDrift']); byte(THIS + TRIGGER_PHASE, r['triggerPhase'])
    put(THIS + TRIGGER_TIMER, r['triggerTimer']); put(THIS + TRIGGER_RAW_STEER, r['triggerRawSteer'])
    put(THIS + DRIFT_DECAY, r['driftDecay'])
    protected_byte(PHYSICS_STATE, 0); protected_byte(SPEED_MODE, 1)
    countdown(0x224, 0x6fc, 0x708, 0xca4, 0xcb0)
    clock['ms'] = 100000
    call(STEERING, xmm1=case['seconds'])
    return {**case, 'expectedForce': web(floats(THIS + FORCE, 3)), 'expectedTorque': web(floats(THIS + TORQUE, 3)),
        'expectedRuntime': {'steeringAngle': floats(THIS + STEERING_ANGLE, 1)[0],
            'steeringEnvelope': floats(THIS + STEERING_ENVELOPE, 1)[0],
            'oneSubstepDrift': uc.mem_read(THIS + ONE_SUBSTEP_DRIFT + 8, 1)[0],
            'activeDrift': uc.mem_read(THIS + ACTIVE_DRIFT, 1)[0],
            'triggerPhase': uc.mem_read(THIS + TRIGGER_PHASE, 1)[0],
            'triggerTimer': floats(THIS + TRIGGER_TIMER, 1)[0],
            'triggerRawSteer': floats(THIS + TRIGGER_RAW_STEER, 1)[0],
            'driftDecay': floats(THIS + DRIFT_DECAY, 1)[0]}}

def gauge(case):
    reset()
    seconds = case['seconds']
    # Inside the virtualized block (supplied, as the web engine computes them):
    charge = f(f(case['localRightSpeed'] * case['localRightSpeed']) * seconds)
    if case['full3DRail']: charge = f(charge * 2)
    elapsed = f(case['driftGaugeElapsed'] + seconds)
    protected(GAUGE_ELAPSED, elapsed); protected(PENDING_GAUGE, case['pendingGauge'])
    protected(GAUGE_FACTOR, case['driftGaugeFactor'])
    byte(THIS + CHARGER_ACTIVE, case['chargerActive']); byte(THIS + CHARGER_ENABLED, case['chargerEnabled'])
    keys['next'] = 0x8000
    frame = (STACK + STACK_SIZE - 0x20000) & ~0xf
    uc.reg_write(UC_X86_REG_RSP, frame - 0x100); uc.reg_write(UC_X86_REG_RBP, frame)
    uc.reg_write(UC_X86_REG_RSI, THIS); uc.reg_write(UC_X86_REG_RDI, THIS + GAUGE_ELAPSED)
    xmm(6, charge)
    uc.emu_start(BASE + GAUGE_TAIL[0], BASE + GAUGE_TAIL[1], count=2_000_000)
    assert uc.reg_read(UC_X86_REG_RIP) == BASE + GAUGE_TAIL[1]
    return {**case, 'suppliedCharge': charge, 'suppliedElapsed': elapsed,
        'expectedPendingGauge': floats(THIS + PENDING_GAUGE + 8, 1)[0]}

# --- cases -------------------------------------------------------------------
rng = random.Random(20261123)
def unit(v):
    d = math.sqrt(sum(x * x for x in v))
    return [f(x / d) for x in v]
def vector(limit): return [f(rng.uniform(-limit, limit)) for _ in range(3)]

contacts = []
for i in range(240):
    normal = ([1, 0, 0] if i % 8 == 0 else [0, 0, 1] if i % 8 == 1 else
              [0, 1, 0] if i % 8 == 2 else unit(vector(1)))
    # 160 ordinary speeds, then 80 beyond anything a kart reaches, to cross the caps.
    velocity = vector(80) if i < 160 else vector(260)
    if i < 24: velocity = [f(-4 * normal[0]), f(-4 * normal[1]), f(-4 * normal[2])]
    contacts.append(collision({'label': f'contact-{i}', 'normal': normal, 'velocity': velocity,
        'angularVelocity': vector(.5), 'up': [0, 1, 0], 'right': [1, 0, 0], 'forward': [0, 0, -1],
        'input': [int(i % 3 == 0), [-1, 0, 1][i % 3], int(i % 2 == 0)], 'drifting': int(i % 5 == 0)}))

surfaces = []
for i in range(40):
    surfaces.append(suspension({'label': f'surface-{i}', 'mass': f(60 + i * 7.3),
        'gravity': [0, f(-58.80000305175781), 0], 'halfExtents': [f(.98), f(1.32)],
        'up': unit([rng.uniform(-.1, .1), 1, rng.uniform(-.1, .1)]),
        'force': vector(100), 'torque': vector(10),
        'hit': [int(i % (w + 2) != 0) for w in range(4)],
        'normals': [unit([rng.uniform(-.2, .2), 1, rng.uniform(-.2, .2)]) for _ in range(4)],
        'compression': [f(rng.uniform(0, .5)) for _ in range(4)],
        'compressionDelta': [f(rng.uniform(-.1, .1)) for _ in range(4)],
        'seconds': f(.002) if i % 2 else f(1 / 120)}))

air = []
for i in range(56):
    air.append(airborne({'label': f'air-{i}', 'mass': f(80 + i * 2.3),
        'gravity': [0, f(-58.80000305175781), 0], 'gravityDivisor': [1, 2, 4.5, 8][i % 4],
        'motionMode': i % 7, 'freeOrientationLatch': int(i >= 42),
        'angularVelocity': vector(2), 'up': unit(vector(1)), 'right': unit(vector(1)),
        'forward': unit(vector(1)), 'force': vector(100), 'torque': vector(10)}))

integrations = []
for i in range(80):
    integrations.append(integrate({'label': f'integrate-{i}', 'mass': f(60 + i * 3.1),
        'velocity': vector(70), 'angularVelocity': vector(3),
        'force': vector(6000), 'torque': vector(400),
        'extraForce': vector(300) if i % 4 == 0 else [0, 0, 0],
        'seconds': f(.002) if i % 3 else f(.001)}))

def frame(yaw, pitch, roll):
    """Orthonormal right/up/forward in web coordinates (y up)."""
    cy, sy, cp, sp, cr, sr = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch), math.cos(roll), math.sin(roll)
    forward = [sy * cp, sp, -cy * cp]
    right0 = [cy, 0, sy]
    up0 = [right0[1] * forward[2] - right0[2] * forward[1], right0[2] * forward[0] - right0[0] * forward[2],
           right0[0] * forward[1] - right0[1] * forward[0]]
    up0 = [-x for x in up0] if up0[1] < 0 else up0
    right = [right0[i] * cr + up0[i] * sr for i in range(3)]
    up = [up0[i] * cr - right0[i] * sr for i in range(3)]
    return [f(x) for x in right], [f(x) for x in up], [f(x) for x in forward]

drives = []
for i in range(400):
    right, up, forward = frame(rng.uniform(-math.pi, math.pi), rng.uniform(-.25, .25), rng.uniform(-.15, .15))
    kind = ['forward', 'forward', 'forward', 'reverse', 'none'][i % 5]
    speed = f(rng.uniform(-12, 80)) if i % 7 else f(rng.uniform(-1, 1))
    velocity = [f(forward[k] * speed + right[k] * rng.uniform(-6, 6)) for k in range(3)]
    mass = f(rng.choice([70, 80, 90, 100, 110]))
    drives.append(longitudinal({'label': f'drive-{i}', 'seconds': f(.002),
        'input': {'forward': float(kind == 'forward'), 'reverse': float(kind == 'reverse')},
        'right': right, 'up': up, 'forward': forward,
        'averageNormal': unit([up[k] + rng.uniform(-.05, .05) for k in range(3)]),
        'velocity': velocity, 'force': vector(500),
        'tuning': {'mass': mass, 'backwardAccel': f(rng.uniform(1500, 2500)),
            'boostAccelFactor': f(rng.uniform(1.4, 1.8)), 'transAccelFactor': f(rng.uniform(1.3, 1.95)),
            'driftBoostMulAccelFactor': f(rng.uniform(1.2, 1.5)), 'dualMulAccelFactor': f(rng.uniform(1.03, 1.1)),
            'instAccelFactor': f(rng.uniform(1.1, 1.4)), 'wallCollGaugeMinVelBound': f(rng.uniform(120, 260)),
            'startForwardAccelSpeed': f(rng.uniform(3000, 5200)), 'driftEscapeForce': f(rng.uniform(3500, 5000)),
            'gripBrake': f(rng.uniform(1800, 2300)), 'slipBrake': f(rng.uniform(1200, 1600)),
            'useTransformBooster': int(i % 3 == 0)},
        'runtime': {'liveForwardAccel': f(rng.uniform(1500, 4000)), 'driveScale': f(rng.choice([1, 1, .5, rng.uniform(.3, 1.2)])),
            'physicsState': rng.choice([0, 0, 1, 2, 3, 3, 10, 4, 5, 6, 8, 9, 11]),
            'animationSlot': rng.choice([50, 2, 4, 5, 6, 1, 3, 0]),
            'draftAccelerationScale': f(rng.choice([1, 1, 1, rng.uniform(1.02, 1.15)])),
            'instantAccelerationActive': int(i % 4 == 1), 'cachedDisplaySpeedKmh': f(rng.uniform(0, 320)),
            'oneSubstepDrift': int(i % 6 == 2), 'activeDrift': int(i % 5 == 3),
            'localForwardSpeed': speed, 'localRightSpeed': f(rng.choice([rng.uniform(-.4, .4), rng.uniform(-6, 6)])),
            'bodySpeed': f(abs(speed) + rng.uniform(0, 3)),
            'reverseAccumulator': f(rng.choice([0, rng.uniform(0, .19), rng.uniform(.19, .21), rng.uniform(.21, 1)]))}}))

drags = []
for i in range(120):
    drags.append(drag({'label': f'drag-{i}', 'airFriction': f(rng.uniform(1, 5)),
        'liveDragFactor': f(rng.uniform(.55, .8)), 'dragScale': f(rng.choice([1, 1, rng.uniform(.5, 1.5)])),
        'velocity': vector(75), 'angularVelocity': vector(3), 'force': vector(4000), 'torque': vector(300),
        'grounded': int(i % 3 != 0), 'full3DRail': int(i % 10 == 9)}))

steers = []
for i in range(600):
    right, up, forward = frame(rng.uniform(-math.pi, math.pi), rng.uniform(-.2, .2), rng.uniform(-.1, .1))
    slow = i % 9 == 0
    forward_speed = f(rng.uniform(-4, 4.5)) if slow else f(rng.uniform(6, 80)) if i % 11 else f(rng.uniform(-30, -6))
    right_speed = f(rng.uniform(-2, 2)) if slow else f(rng.uniform(-1, 1) * rng.choice([1, 4, 15, 45]))
    mode = i % 6       # 0 ordinary, 1 trigger not yet timed, 2 trigger timed, 3 active drift, 4 decay, 5 first drift slice
    mass = f(rng.choice([70, 80, 90, 100, 110]))
    steers.append(steering({'label': f'steer-{i}', 'seconds': f(.002),
        'input': {'rawSteer': float(rng.choice([-1, 1, 1, -1, 0])), 'steeringInverted': int(i % 13 == 0),
            'forward': float(i % 4 != 0)},
        'right': right, 'up': up, 'forward': forward,
        'angularVelocity': vector(2.5), 'force': vector(3000), 'torque': vector(200),
        'tuning': {'mass': mass, 'maxSteerDeg': f(rng.uniform(8, 12)), 'steerConstraint': f(rng.uniform(21, 28)),
            'frontGripFactor': f(rng.uniform(4, 6)), 'rearGripFactor': f(rng.uniform(4, 6)),
            'driftTrigFactor': f(rng.uniform(.15, .3)), 'driftTrigTime': f(rng.uniform(.15, .3)),
            'driftSlipFactor': f(rng.uniform(.15, .3)), 'driftLeanFactor': f(rng.uniform(.03, .08)),
            'steerLeanFactor': f(rng.uniform(.005, .02)), 'cornerDrawFactor': f(rng.uniform(.2, .3))},
        'runtime': {'localForwardSpeed': forward_speed, 'localRightSpeed': right_speed,
            'bodySpeed': f(math.hypot(forward_speed, right_speed)) if i % 5 else f(rng.uniform(0, 12)),
            'steeringExponentialScale': f(rng.choice([1, 1, rng.uniform(.5, 1.5)])),
            'steeringEnvelope': f(rng.choice([0, rng.uniform(-.2, .2), rng.uniform(-.02, .02)])),
            'oneSubstepDrift': int(mode == 5), 'activeDrift': int(mode == 3 or (mode == 5 and i % 2)),
            'triggerPhase': int(mode in (1, 2)), 'triggerTimer': f(rng.choice([.001, .002, rng.uniform(.003, .25)])) if mode == 2 else 0.0,
            'triggerRawSteer': float(rng.choice([-1, 1])), 'driftDecay': f(rng.choice([.001, rng.uniform(.01, .5)])) if mode == 4 else 0.0}}))

gauges = []
for i in range(200):
    gauges.append(gauge({'label': f'gauge-{i}', 'seconds': f(.002),
        'localRightSpeed': f(rng.uniform(-40, 40)), 'full3DRail': int(i % 17 == 0),
        'driftGaugeElapsed': f(rng.choice([rng.uniform(0, .19), rng.uniform(.196, .204), rng.uniform(.21, .49),
            rng.uniform(.496, .504), rng.uniform(.51, 3)])),
        'pendingGauge': f(rng.uniform(0, 2500)), 'driftGaugeFactor': f(rng.uniform(1.05, 1.4)),
        'chargerEnabled': int(i % 5 == 0), 'chargerActive': int(i % 10 == 0)}))

out = {'schemaVersion': 1, 'client': 'CN KartRider.exe (x86-64)',
    'nativeExeSha256': EXPECTED, 'peTimestamp': TIMESTAMP,
    'scope': 'Original CN x86-64 vehicle functions run one call at a time; not full game or track detection.',
    'excluded': ['track geometry query (one contact supplied)', 'rail capture',
        'crash event notification', 'start-up initialisation of the protected-value tables (identity supplied)',
        'road surface tag lookup (no tag supplied, so the DF road drag factor is not exercised)',
        'item-race and locked-control branches of the drive force',
        'C runtime expf import (correctly rounded exp supplied)', 'clock read (a fixed time supplied)',
        'motorcycles, dirt and slip roads and the drift-gauge commit in the steering function',
        'drift-start event notification',
        'drift gauge: the slip charge and the window-time update are inside a virtualized block that is '
        'not on disk; they are supplied and only the weighting and accumulation that follow are executed'],
    'coordinates': 'native (x,y,z) = web (x,-z,y)',
    'functions': {'coefficientRange': ['%#x' % SETUP[0], '%#x' % SETUP[1]], 'suspension': '%#x' % SUSPENSION,
        'airborne': '%#x' % AIRBORNE, 'integrateVelocity': '%#x' % INTEGRATE, 'trackCollision': '%#x' % COLLISION,
        'longitudinalForce': '%#x' % LONGITUDINAL, 'drag': '%#x' % DRAG, 'steeringTires': '%#x' % STEERING,
        'driftGaugeTail': ['%#x' % GAUGE_TAIL[0], '%#x' % GAUGE_TAIL[1]]},
    'gravity': struct.unpack('<f', bytes(image[0x3eb0c98:0x3eb0c9c]))[0],
    'contacts': contacts, 'surfaces': surfaces, 'airborne': air, 'integrations': integrations,
    'tireRoadTable': tire_road_table,
    'drives': drives, 'drags': drags, 'steers': steers, 'gauges': gauges}
target = CLIENT / 'src/physics/fixtures/cn-native-kernels.json'
def compact(value):
    """One case per line: readable diffs without a line per number."""
    parts = []
    for key, item in value.items():
        if isinstance(item, list) and item and isinstance(item[0], dict):
            rows = ',\n'.join('    ' + json.dumps(row, separators=(',', ':')) for row in item)
            parts.append('  %s: [\n%s\n  ]' % (json.dumps(key), rows))
        else:
            parts.append('  %s: %s' % (json.dumps(key), json.dumps(item, separators=(',', ':'))))
    return '{\n' + ',\n'.join(parts) + '\n}\n'
target.write_text(compact(out))
print(json.dumps({'file': str(target), 'contacts': len(contacts), 'surfaces': len(surfaces),
    'airborne': len(air), 'integrations': len(integrations), 'drives': len(drives), 'drags': len(drags), 'steers': len(steers), 'gauges': len(gauges)}))
