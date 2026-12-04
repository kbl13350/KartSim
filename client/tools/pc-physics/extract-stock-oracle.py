"""Build stock-race test hashes by interpreting the native launcher's packet IL.

This is independent of the TypeScript restoration/speed implementation. Only
the packet builder executes in this tiny interpreter: all unrelated calls fail.
Parts, pets, upgrades, and the optional speed patch are zero for these fixtures.
"""
from pathlib import Path
import hashlib
import json
import logging
import struct
import dnfile
from dncil.cil.body import CilMethodBody
from dncil.cil.body.reader import CilMethodBodyReaderBytes

PROJECT = Path(__file__).resolve().parents[3]
AUDIT = PROJECT.parent / 'PC物理参数核查-2026-12-04'
SOURCE = PROJECT.parent / 'KartRider_TW/Launcher.exe'
native = json.loads((AUDIT / 'evidence/launcher-vehicle-table.json').read_text())
speeds = json.loads((AUDIT / 'evidence/launcher-speed-profiles.json').read_text())
restored = json.loads((PROJECT / 'client/src/physics/data/pc-tw-launcher.json').read_text())
assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == native['sha256'] == speeds['launcherSha256']
logging.getLogger('dnfile').setLevel(logging.ERROR)
pe = dnfile.dnPE(str(SOURCE))
names = {}
method = None
for t in pe.net.mdtables.TypeDef.rows:
    for f in t.FieldList: names[(4, f.row_index)] = f'{t.TypeNamespace}.{t.TypeName}.{f.row.Name}'
    for m in t.MethodList:
        name = f'{t.TypeNamespace}.{t.TypeName}.{m.row.Name}'
        names[(6, m.row_index)] = name
        if name == 'KartRider.StartGameData.PrStartTimeAttack': method = m.row
assert method is not None
ins = CilMethodBody(CilMethodBodyReaderBytes(pe.get_data(method.Rva))).instructions
offsets = {i.offset: n for n, i in enumerate(ins)}
by_id = {k['itemId']: k for k in native['karts']}

def resolve(token):
    return names.get((token.table, token.rid), '')

def literal(i):
    op = i.opcode.name
    if op in ('ldc.r4', 'ldc.r8', 'ldc.i4', 'ldc.i4.s'): return i.operand
    if op.startswith('ldc.i4.'): return -1 if op.endswith('m1') else int(op.rsplit('.', 1)[1])
    raise ValueError(op)

def packet(kart_id, speed, expected_order=None):
    fields = {f'KartRider.Kart.{k}': (v, frozenset([k])) for k, v in by_id[kart_id]['fields'].items()}
    fields.update({f'ExcData.SpeedType.{k}': (v, frozenset()) for k, v in speeds['profiles'][str(speed)].items()})
    fields.update({f'KartRider.GameType.{k}': (v, frozenset()) for k, v in speeds['special'].items()})
    fields['KartRider.StartGameData.StartTimeAttack_SpeedType'] = (speed, frozenset())
    stack = []; local = {}; writes = []; pos = 0
    for _ in range(1500):
        i = ins[pos]; pos += 1; op = i.opcode.name; operand = i.operand
        if op == 'nop': continue
        if op.startswith('ldc.'): stack.append((literal(i), frozenset()))
        elif op == 'ldstr': stack.append(('PrStartTimeAttack', frozenset()))
        elif op == 'ldsfld':
            name = resolve(operand)
            if name in fields: stack.append(fields[name])
            else:
                assert name.startswith(('ExcData.TuneSpec.', 'ExcData.PartSpec.', 'ExcData.SpeedPatch.',
                    'KartRider.FlyingPet.', 'KartRider.StartGameData.', 'Set_Data.SetRider.')), name
                stack.append((0, frozenset()))
        elif op.startswith('stloc') or op.startswith('ldloc'):
            index = int(op.rsplit('.', 1)[1]) if op[-1].isdigit() else operand.index
            if op.startswith('stloc'): local[index] = stack.pop()
            else: stack.append(local[index])
        elif op in ('ceq', 'cgt', 'add'):
            b, bs = stack.pop(); a, ass = stack.pop()
            value = int(a == b) if op == 'ceq' else int(a > b) if op == 'cgt' else a + b
            stack.append((value, ass | bs))
        elif op.startswith('beq'):
            if stack.pop()[0] == stack.pop()[0]: pos = offsets[operand]
        elif op.startswith('brfalse'):
            if not stack.pop()[0]: pos = offsets[operand]
        elif op in ('br', 'br.s'): pos = offsets[operand]
        elif op == 'newobj':
            assert resolve(operand) == 'KartRider.IO.OutPacket..ctor'
            stack.pop(); stack.append(('packet', frozenset()))
        elif op == 'callvirt':
            name = resolve(operand)
            assert name.startswith('KartRider.IO.OutPacket.Write'), name
            value, dependencies = stack.pop(); receiver = stack.pop()
            assert receiver[0] == 'packet'
            if name.endswith('WriteEncFloat'): value = struct.unpack('<f', struct.pack('<f', value))[0]
            if '.WriteEnc' in name:
                if expected_order is None:
                    assert len(dependencies) == 1, (name, dependencies)
                    label = next(iter(dependencies))
                else:
                    label = expected_order[len(writes)]
                    assert not dependencies or dependencies == {label}, (label, dependencies)
                writes.append((label, value))
                if len(writes) == 70: return writes
        else: raise ValueError(f'{op} at {i.offset:x}')
    raise ValueError('packet did not complete')

order = [name for name, value in packet(1336, 7)]
assert set(order) == set(native['karts'][0]['fields'])
rename = {'ForwardAccelForce': 'forwardAccel', 'BackwardAccelForce': 'backwardAccel',
    'GripBrakeForce': 'gripBrake', 'SlipBrakeForce': 'slipBrake', 'MaxSteerAngle': 'maxSteerDeg',
    'DriftTriggerFactor': 'driftTrigFactor', 'DriftTriggerTime': 'driftTrigTime',
    'StartForwardAccelForceItem': 'startForwardAccelItem', 'StartForwardAccelForceSpeed': 'startForwardAccelSpeed',
    'BikeRearWheel': 'effectSetupSelectorByte'}
rows = []
for row in restored['records']:
    expected = {}
    for speed in [0, 1, 2, 3, 4, 6, 7]:
        values = [value for _, value in packet(row['nativeIds'][0], speed, order)]
        expected[speed] = hashlib.sha256(struct.pack('<70f', *values)).hexdigest()
    rows.append({'webId': row['webId'], 'nativeId': row['nativeIds'][0], 'hashes': expected})
result = {'provenance': {'launcherSha256': native['sha256'], 'method': 'KartRider.StartGameData.PrStartTimeAttack',
    'methodRva': hex(method.Rva), 'scope': 'Stock; no parts, upgrades, flying pet, or speed patch',
    'hashEncoding': 'SHA-256 of 70 little-endian float32 decoded numeric values in native packet order; this is not the encrypted wire packet'},
    'fields': [rename.get(k, k[0].lower() + k[1:]) for k in order], 'rows': rows}
target = PROJECT / 'client/src/physics/fixtures/pc-stock-packets.json'
target.parent.mkdir(exist_ok=True)
text = json.dumps({k: v for k, v in result.items() if k != 'rows'}, indent=2)[:-2] + ',\n  "rows": [\n'
text += ',\n'.join('    ' + json.dumps(row, separators=(',', ':')) for row in rows) + '\n  ]\n}\n'
target.write_text(text)
print(json.dumps({'vehicles': len(rows), 'stockRaceCases': len(rows) * 7, 'methodRva': hex(method.Rva)}))
