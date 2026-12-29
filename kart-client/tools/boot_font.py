"""Generate the small font that displays update messages before the art bundle arrives."""
from pathlib import Path
from fontTools import subset

assets = Path(__file__).resolve().parents[1] / 'Unity/Assets'
fonts = assets / 'GameFont'
(fonts / 'Resources').mkdir(parents=True, exist_ok=True)
chars = {c for file in (assets / 'Base').glob('*.cs')
         for c in file.read_text(encoding='utf-8') if ord(c) > 127}
for source, name in [('GameFont.otf', 'BootFont.otf'), ('Korean.ttf', 'BootKorean.ttf')]:
    target = fonts / 'Resources' / name
    subset.main([str(fonts / 'Art' / source), '--output-file=' + str(target), '--unicodes=U+0020-007E,' +
                 ','.join('U+%04X' % ord(c) for c in sorted(chars)), '--layout-features='])
    print(target)
