"""Build a native host for Unity or a platform-independent physics update."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
BUILD = HERE / 'build'
ENGINE = Path(os.getenv('ENGINE', '../../kart-native/src')).resolve()
DEFAULT_PLUGINS = Path('../Unity/Assets/Plugins').resolve()
PLUGINS = Path(os.getenv('PLUGINS', DEFAULT_PLUGINS)).resolve()
UNITY = Path(os.getenv('UNITY_ROOT', '/Applications/Unity/Hub/Editor/6000.6.7f1'))
RUNTIME = '28ecb9af6d2040e474a70f7cb7f43666740141fb'
PARTS = 'driving_core driving_tires driving_contact driving_state item_effects world obstacles moving events motion scene env warp traps multi solo'
SOURCES = [Path('kart_client.cpp'), Path('gateway.cpp')] + [ENGINE / (name + '.cpp') for name in PARTS.split()]
PRECISE = ['-O2', '-ffp-contract=off', '-fno-fast-math', '-fvisibility=hidden']
OUTPUTS = {
    'wasm': HERE / 'kartclient.wasm',
    'mac': PLUGINS / 'macOS/libkartclient.dylib',
    'android': PLUGINS / 'Android/arm64-v8a/libkartclient.so',
    'ios': PLUGINS / 'iOS/libkartclient.a',
    'windows': PLUGINS / 'Windows/x86_64/kartclient.dll',
    'ios-simulator': BUILD / 'ios-simulator/libkartclient.a',
}


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def check_gate(read_only=False):
    names = re.findall(r'^KC_API [^()]+?\b(kc_\w+)\(', Path('kart_client.h').read_text(encoding='utf-8'), re.M)
    if len(names) != len(set(names)) or 'kc_create_from' not in names:
        raise SystemExit('Check KC_API declarations in kart_client.h')
    gate = Path('gateway_list.h')
    body = '// Every function of kart_client.h, written by build.sh.\n' + ''.join(f'KC_GATE({n})\n' for n in names)
    if not gate.exists() or gate.read_text() != body:
        if read_only:
            raise SystemExit('gateway_list.h is stale. Rebuild physics with python3 native/build.py wasm <platform>.')
        gate.write_text(body)


def stamp_path(target):
    if target == 'ios-simulator':
        return OUTPUTS[target].with_suffix('.json')
    root = HERE if target == 'wasm' or PLUGINS == DEFAULT_PLUGINS else PLUGINS
    return root / 'stamps' / (target + '.json')


def fingerprint(files, settings):
    # Source trees can be checked out at different paths and with different Git line endings.
    digest = hashlib.sha256(json.dumps(settings).encode())
    for path in files:
        name = ('engine/' if path.parent == ENGINE else 'native/') + path.name
        data = path.read_bytes().replace(b'\r\n', b'\n')
        digest.update(name.encode() + b'\0' + hashlib.sha256(data).digest())
    return digest.hexdigest()


def runtime_flags(target):
    # Even one wasm3 guard slot needs over 8 GiB of contiguous virtual address space.
    # Use explicit bounds checks on iOS, including the simulator.
    return ['-Dd_m3GuardedMemory=0'] if target in ('ios', 'ios-simulator') else []


def inputs(target):
    headers = sorted(HERE.glob('*.h'), key=lambda p: p.name) + sorted(ENGINE.glob('*.h'), key=lambda p: p.name)
    shared = SOURCES + [p for p in headers if p != HERE / 'bridge.h']
    stamp = {'target': target, 'physics': fingerprint(shared, PRECISE)}
    if target != 'wasm':
        stamp['host'] = fingerprint([HERE / 'bridge.h', HERE / 'bridge.cpp'], [RUNTIME, *runtime_flags(target)])
    return stamp


def record(target, before):
    if inputs(target) != before:
        raise SystemExit(f'{target}: physics sources changed during compilation. Rebuild this target.')
    path = stamp_path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = dict(before, sha256=hashlib.sha256(OUTPUTS[target].read_bytes()).hexdigest())
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(stamp, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


def check(target):
    path = stamp_path(target)
    try:
        stamp = json.loads(path.read_text(encoding='utf-8'))
        expected = inputs(target)
        if not isinstance(stamp, dict) or any(stamp.get(k) != v for k, v in expected.items()):
            raise ValueError(f'physics sources do not match {path}')
        if stamp.get('sha256') != hashlib.sha256(OUTPUTS[target].read_bytes()).hexdigest():
            raise ValueError(f'output digest mismatch for {OUTPUTS[target]}')
    except (OSError, ValueError) as error:
        raise SystemExit(f'{target}: {error}. Restore matching files or run python3 native/build.py {target}.')
    print('verified', target, stamp['sha256'], flush=True)


def runtime():
    root = Path(os.getenv('WASM3_ROOT', BUILD / ('wasm3-' + RUNTIME))).resolve()
    if not os.getenv('WASM3_ROOT'):
        if not (root / '.git').exists():
            run('git', 'init', '-q', root)
        if not (root / 'source/wasm3.h').exists():
            run('git', '-C', root, 'fetch', '--depth=1', 'https://github.com/wasm3/wasm3.git', RUNTIME)
            run('git', '-C', root, 'checkout', '--detach', '-q', RUNTIME)
        if subprocess.check_output(['git', '-C', root, 'rev-parse', 'HEAD'], text=True).strip() != RUNTIME:
            raise SystemExit('Unexpected wasm3 checkout in ' + str(root))
    if not (root / 'source/wasm3.h').is_file():
        raise SystemExit(f'Set WASM3_ROOT to a checkout of wasm3 at {RUNTIME}.')
    return root / 'source'


def wasm():
    # Unity ships a relocatable toolchain. Write caches to the build directory, even on a read-only installation.
    folder = BUILD / 'wasm'
    folder.mkdir(parents=True, exist_ok=True)
    tools = Path(os.getenv('EMSCRIPTEN_TOOLS', UNITY / 'PlaybackEngines/WebGLSupport/BuildTools/Emscripten')).resolve()
    if (tools / 'emscripten/em++').exists():
        settings = dict(LLVM_ROOT=tools / 'llvm', BINARYEN_ROOT=tools / 'binaryen', NODE_JS=tools / 'node/node',
                        EMSCRIPTEN_ROOT=tools / 'emscripten', CACHE=folder / 'cache')
        config = folder / 'em.cfg'
        config.write_text(''.join(f'{k}={str(v)!r}\n' for k, v in settings.items()))
        env = os.environ.copy()
        env.update(EM_CONFIG=str(config), PATH=str(tools / 'python/bin') + os.pathsep + env['PATH'])
        compiler = tools / 'emscripten/em++'
    else:
        env = os.environ
        compiler = os.getenv('EMXX') or shutil.which('em++')
        if not compiler:
            raise SystemExit('Set EMSCRIPTEN_TOOLS to the Unity WebGL Emscripten folder or activate emsdk.')
    output = folder / 'kartclient.wasm'
    subprocess.run([compiler, *SOURCES, '-I' + str(ENGINE), '-std=c++17', *PRECISE,
                    '-mno-bulk-memory', '-mno-nontrapping-fptoint', '-fwasm-exceptions', '-sWASM_LEGACY_EXCEPTIONS=0',
                    '--no-entry', '-sSTANDALONE_WASM', '-sALLOW_MEMORY_GROWTH=1', '-sINITIAL_MEMORY=16MB', '-sSTACK_SIZE=1MB',
                    '-sEXPORTED_FUNCTIONS=_malloc,_free,_kc_gate_find,_kc_gate_call', '-o', output], env=env, check=True)
    output.replace(OUTPUTS['wasm'])


def host(target):
    dest = OUTPUTS[target]
    m3 = runtime()
    sources = SOURCES + [Path('bridge.cpp')] + sorted(p for p in m3.glob('m3_*.c') if not p.name.startswith('m3_api_'))
    base = BUILD / target
    base.mkdir(parents=True, exist_ok=True)
    cc, cxx = ['clang'], ['clang++']
    flags, link = [], []
    msvc = False
    if target == 'mac':
        flags = ['-arch', 'arm64', '-arch', 'x86_64', '-mmacosx-version-min=12.0']
        link = ['-dynamiclib', '-install_name', '@rpath/libkartclient.dylib']
    elif target in ('ios', 'ios-simulator'):
        os.environ['DEVELOPER_DIR'] = os.getenv('XCODE', '/Applications/Xcode.app/Contents/Developer')
        sdk = 'iphoneos' if target == 'ios' else 'iphonesimulator'
        flags = ['-arch', 'arm64', '-m' + ('iphoneos' if target == 'ios' else 'ios-simulator') + '-version-min=15.0',
                 '-isysroot', subprocess.check_output(['xcrun', '--sdk', sdk, '--show-sdk-path'], text=True).strip()]
        cc, cxx = ['xcrun', '--sdk', sdk, 'clang'], ['xcrun', '--sdk', sdk, 'clang++']
    elif target == 'android':
        ndk = Path(os.getenv('ANDROID_NDK', UNITY / 'PlaybackEngines/AndroidPlayer/NDK'))
        directory = next(ndk.glob('toolchains/llvm/prebuilt/*/bin'), None)
        if not directory:
            raise SystemExit('Set ANDROID_NDK to the Android NDK directory')
        cc, cxx = [directory / 'clang'], [directory / 'clang++']
        flags = ['--target=aarch64-linux-android26', '-fPIC']
        link = ['-shared', '-static-libstdc++', '-Wl,-soname,libkartclient.so', '-Wl,-z,max-page-size=16384', '-Wl,--no-undefined']
    elif target == 'windows':
        if os.name == 'nt':
            msvc = True
        elif shutil.which('x86_64-w64-mingw32-g++'):
            cc, cxx = ['x86_64-w64-mingw32-gcc'], ['x86_64-w64-mingw32-g++']
        elif os.getenv('ZIG') or shutil.which('zig'):
            zig = os.getenv('ZIG', 'zig')
            cc, cxx = [zig, 'cc'], [zig, 'c++']
            flags = ['-target', 'x86_64-windows-gnu']
        else:
            raise SystemExit('Use MinGW-w64, Zig, or build.bat on Windows.')
        link = ['-shared', '-static']
    dest.parent.mkdir(parents=True, exist_ok=True)

    def compile_one(source):
        cpp = source.suffix == '.cpp'
        obj = base / (source.stem + ('.obj' if msvc else '.o'))
        if msvc:
            args = ['/std:c++17', '/EHsc'] if cpp else ['/std:c11']
            run('cl', '/nologo', '/utf-8', '/O2', '/fp:precise', '/MT', '/I' + str(m3), '/I' + str(ENGINE),
                *args, '/c', source, '/Fo' + str(obj))
        else:
            args = ['-std=c++17', '-Wall', '-Wextra', '-Wno-unused-parameter'] if cpp else ['-std=gnu11']
            run(*(cxx if cpp else cc), *flags, *PRECISE, *runtime_flags(target), *args, '-I' + str(ENGINE), '-I' + str(m3), '-c', source, '-o', obj)
        return obj

    with ThreadPoolExecutor(max_workers=int(os.getenv('JOBS', '6'))) as pool:
        objects = list(pool.map(compile_one, sources))
    output = base / ('out-' + dest.name)
    if target.startswith('ios'):
        if output.exists():
            output.unlink()
        run('xcrun', '--sdk', sdk, 'ar', 'rcs', output, *objects)
    elif msvc:
        run('link', '/nologo', '/DLL', '/OUT:' + str(output), *objects, 'kernel32.lib')
    else:
        run(*cxx, *flags, *link, '-o', output, *objects)
    output.replace(dest)


if __name__ == '__main__':
    verify = sys.argv[1:2] == ['check']
    targets = (sys.argv[2:] or ['mac', 'android', 'ios', 'windows']) if verify else (sys.argv[1:] or ['mac'])
    targets = ['mac' if t == 'macos' else t for t in targets]
    if any(t not in OUTPUTS for t in targets):
        raise SystemExit('Usage: python3 native/build.py [check] [wasm mac android windows ios ios-simulator]')
    check_gate(read_only=verify)
    if verify:
        for target in dict.fromkeys(['wasm', *targets]):
            check(target)
        sys.exit(0)
    for target in targets:
        before = inputs(target)
        if target == 'wasm':
            wasm()
        else:
            host(target)
        record(target, before)
        print('built', target, flush=True)
