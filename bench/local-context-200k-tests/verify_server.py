"""Read-only final verification, run inside the Strata container."""
import json
import urllib.request
from pathlib import Path

cfg = json.loads(Path('/data/config/strata-iq3_xxs.json').read_text())
before = json.loads(Path('/data/config/strata-iq3_xxs.json.before-200k.bak').read_text())
normalized = dict(cfg)
normalized['args'] = list(cfg['args'])
index = normalized['args'].index('--max-context') + 1
assert normalized['args'][index] == '204800'
normalized['args'][index] = before['args'][index]
assert normalized == before, 'Configuration changed beyond context capacity'
key = cfg['api_key'][0] if isinstance(cfg['api_key'], list) else cfg['api_key']
request = urllib.request.Request('http://127.0.0.1:8080/v1/status',
                                 headers={'Authorization': 'Bearer ' + key})
with urllib.request.urlopen(request, timeout=30) as response:
    status = json.load(response)
assert status['context']['max_positions'] == 204800
assert status['loaded'] and status['activity']['in_flight'] == 0
mem = {line.split(':')[0]: int(line.split()[1])
       for line in Path('/proc/meminfo').read_text().splitlines()
       if line.startswith(('MemTotal:', 'MemAvailable:', 'SwapTotal:', 'SwapFree:'))}
report = {'context': status['context'], 'loaded': status['loaded'],
          'activity': status['activity'], 'concurrency': status.get('concurrency'),
          'machine': status.get('machine'), 'memory_kib': mem,
          'reasoning_budget_tokens': cfg['reasoning_budget_tokens'],
          'fit_max_tokens': cfg['fit_max_tokens'],
          'configuration_preserved_except_context': True}
Path('/data/benchmarks/context-200k-final-state.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'context': status['context']['max_positions'],
                  'loaded': status['loaded'], 'in_flight': status['activity']['in_flight'],
                  'concurrency': status.get('concurrency'), 'memory_kib': mem,
                  'configuration_preserved_except_context': True}))
