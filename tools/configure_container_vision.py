"""Add Qwen vision to an existing container config without rerunning model setup.

Run inside the container when ready for a subsequent server restart. This script
downloads the image encoder and writes the config; it never restarts the server.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('/data/config/strata-iq3_xxs.json'))
    parser.add_argument('--mode', choices=('cpu', 'gpu'), default='cpu')
    parser.add_argument('--max-tokens', type=int, default=1024,
                        help='Maximum image tokens; 1024 retains more detail than the CPU setup default of 300.')
    parser.add_argument('--threads', type=int, default=8, help='CPU encoder threads.')
    parser.add_argument('--dry-run', action='store_true')
    options = parser.parse_args()
    if options.max_tokens < 1 or options.threads < 1:
        parser.error('Image tokens and threads must be positive.')

    config_path = options.config.resolve(strict=True)
    original_bytes = config_path.read_bytes()
    config = json.loads(original_bytes.decode('utf-8-sig'))
    if not str(config.get('model_name', '')).startswith('qwen3.8-flash-next-'):
        parser.error('This helper targets the original Qwen3.8-Flash-Next family.')
    root = Path(config['cwd'])
    engine = Path(config['exe']).resolve()
    encoder = engine.with_name('strata-vision')
    if not encoder.is_file() or not os.access(encoder, os.X_OK):
        parser.error('The image lacks an executable strata-vision helper. Rebuild it with BUILD_VISION=1 first.')
    arguments = list(config['args'])
    if '--native' not in arguments:
        parser.error('Expected the existing native GGUF model path in engine arguments.')
    model = Path(arguments[arguments.index('--native') + 1])
    if not model.is_file():
        parser.error('The existing GGUF model path is unavailable.')

    sys.path.insert(0, str(root))
    import setup

    family = setup.FAMILIES['qwen']
    mmproj = config_path.parent.parent / 'models' / family['mmproj']
    print(f'Vision: {options.mode}; maximum image tokens: {options.max_tokens}; encoder: {encoder}')
    print(f'Encoder file: {mmproj}; context and existing server settings will be preserved.')
    if options.dry_run:
        print('Preview only: no download, configuration write or restart.')
        return

    setup.download(family['mmproj_hf'] + family['mmproj'], mmproj, 'vision encoder')
    with mmproj.open('rb') as stream:
        if stream.read(4) != b'GGUF':
            raise RuntimeError('Downloaded image encoder is not a GGUF file; config was not changed.')
    config['vision'] = {'exe': str(encoder), 'mmproj': str(mmproj), 'model': str(model),
                        'gpu': options.mode == 'gpu', 'max_tokens': options.max_tokens}
    if options.mode == 'cpu':
        config['vision']['threads'] = options.threads
    if '--vision' not in arguments:
        arguments.append('--vision')
    config['args'] = arguments

    if config_path.read_bytes() != original_bytes:
        raise RuntimeError('The config changed during the download. Run again; it was not overwritten.')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = config_path.with_name(config_path.name + f'.before-vision-{stamp}.bak')
    shutil.copy2(config_path, backup)
    temporary = config_path.with_name(config_path.name + '.vision.tmp')
    temporary.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    os.chmod(temporary, config_path.stat().st_mode & 0o777)
    temporary.replace(config_path)
    print(f'Config updated. Backup: {backup}')
    print('The running server was not changed. Restart the container when ready, then test an image.')


if __name__ == '__main__':
    main()
