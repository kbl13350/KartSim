import gzip
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('race_viewer_serve', HERE / 'serve.py')
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)


class RaceServerTest(unittest.TestCase):
    def test_http_uses_shared_contract_and_gzip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # Legacy input deliberately has a final frame on an odd tick.
            columns = ('x,y,z,rightX,rightY,rightZ,upX,upY,upZ,forwardX,forwardY,forwardZ,kmh,distance,lap,'
                       'wall,boost,vx,vy,vz,steering,motorcyclePresentation,wheel0,wheel1,wheel2,wheel3,'
                       'rawSteer,tireTransient,boosterState,forwardSpeed,instantAccelerationActive,landingSequence,'
                       'collisionSequence,collisionStrength,visualScaleMode,dualMode,scaleX,scaleY,scaleZ,'
                       'draftCharging,draftCharge,draftBurst,draftMultiplier,draftCount,draftCooldownMs,'
                       'drifting,dualBoosterState,landingShockStrength')
            replay = {'track': 'village_R01', 'ticks': 1, 'tickMs': 16,
                      'replay': {'sampleMs': 32, 'columns': columns, 'frames': [[[0] * 48 for _ in range(8)] for _ in range(2)]},
                      'standings': [{'slot': i, 'rank': i + 1, 'outcome': 'timeout', 'raceMs': None} for i in range(8)]}
            replay_file = root / 'race.json'
            replay_file.write_text(json.dumps(replay), encoding='utf-8')
            handler = serve.make_handler(root, root / 'viewer.js', replay_file, shutil.which('node'))
            server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                with urlopen(Request(base + '/api/race', headers={'Accept-Encoding': 'gzip'})) as response:
                    self.assertEqual(response.headers['Content-Encoding'], 'gzip')
                    race = json.loads(gzip.decompress(response.read()))
                self.assertEqual(race['format'], 'kart-race')
                self.assertEqual(race['version'], 1)
                self.assertEqual([frame['tick'] for frame in race['frames']], [0, 1])
                with urlopen(base + '/api/replay') as response:
                    self.assertEqual(json.load(response), race)
                with urlopen(Request(base + '/api/race', method='HEAD')) as response:
                    self.assertEqual(response.read(), b'')
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
            race['metadata']['rules']['catchup'] = True
            for frame in race['frames']:
                frame['catchup'] = [{'gap': 20, 'drag': .95, 'steering': .98} for _ in range(8)]
            replay_file.write_text(json.dumps(race), encoding='utf-8')
            self.assertEqual(json.loads(serve.load_race(replay_file, shutil.which('node'))), race,
                             'server retains optional per-frame catchup state')
            replay_file.write_text(json.dumps({**race, 'version': 99}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '不支持的格式或版本'):
                serve.load_race(replay_file, shutil.which('node'))


if __name__ == '__main__':
    unittest.main()
