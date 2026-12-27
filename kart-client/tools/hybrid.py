"""Prepare the embedded UPM package and the mobile IL2CPP sources at known revisions."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REVISIONS = {
    'hybridclr_unity': ('v10.0.0', 'b3221f1c5029b31ae961ffff60461038679f8e2d'),
    'hybridclr': ('v10.0.0', '9efffe6d22efa1a517428e395542a6867601f3bf'),
    'il2cpp_plus': ('v6000.7.x-10.0.0', '8b5090008ec8db1971ba9c47fefbd399524ff3bc'),
}


def prepare(cache):
    cache.mkdir(parents=True, exist_ok=True)
    for name, (tag, commit) in REVISIONS.items():
        path = cache / name
        if not path.exists():
            subprocess.run(['git', 'clone', '--branch', tag, '--depth', '1',
                            f'https://github.com/focus-creative-games/{name}.git', str(path)], check=True)
        if subprocess.check_output(['git', '-C', path, 'rev-parse', 'HEAD'], text=True).strip() != commit:
            raise SystemExit(f'Expected {name} {tag} in {cache}')
        subprocess.run(['git', '-C', path, 'diff', '--quiet', 'HEAD'], check=True)

    for source, output in [('hybridclr_unity', 'Unity/Packages/com.code-philosophy.hybridclr'),
                           ('il2cpp_plus/libil2cpp', '.work/il2cpp/libil2cpp')]:
        destination = ROOT / output
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            copy = Path(tmp) / 'install'
            shutil.copytree(cache / source, copy, ignore=shutil.ignore_patterns('.git'))
            if source.startswith('il2cpp_plus'):
                shutil.copytree(cache / 'hybridclr/hybridclr', copy / 'hybridclr')
            else:
                # v10.0.0 uses RuntimeInformation in the macOS installer without importing its namespace.
                installer = copy / 'Editor/Installer/InstallerController.cs'
                src = installer.read_text()
                if 'using System.Runtime.InteropServices;' not in src:
                    installer.write_text(src.replace('using System.IO;', 'using System.IO;\nusing System.Runtime.InteropServices;'))
            if destination.exists():
                if not (destination / '.kart-version').is_file():
                    raise SystemExit(f'Refusing to replace unmanaged package {destination}')
                destination.rename(Path(tmp) / 'old')
            (copy / '.kart-version').write_text(REVISIONS[source.split('/')[0]][1])
            os.replace(copy, destination)
        print(destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / '.work/hybrid')
    prepare(parser.parse_args().cache.resolve())
