"""Generate the small font that displays update messages before the art bundle arrives."""
from pathlib import Path
from fontTools import subset

assets = Path(__file__).resolve().parents[1] / 'Unity/Assets'
source = assets / 'GameFont/Art/GameFont.otf'
target = assets / 'GameFont/Resources/BootFont.otf'
target.parent.mkdir(parents=True, exist_ok=True)
chars = {c for file in (assets / 'Base').glob('*.cs')
         for c in file.read_text(encoding='utf-8') if ord(c) > 127}
subset.main([str(source), '--output-file=' + str(target), '--unicodes=U+0020-007E,' +
             ','.join('U+%04X' % ord(c) for c in sorted(chars)), '--layout-features='])
print(target)
