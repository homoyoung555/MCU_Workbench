"""Build the desktop host with every served GUI asset and a source receipt.

Run with the packaging Python environment. Outputs must stay outside the source
checkout. No workspace data, credentials, vendor toolchains or hardware access.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    if output.is_relative_to(source):
        raise ValueError('Build output must be outside the source checkout')
    output.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed',
               '--name', 'MCU_Workbench_App', '--paths', str(source), '--collect-submodules', 'program_gen',
               '--distpath', str(output / 'dist'), '--workpath', str(output / 'work'), '--specpath', str(output / 'spec')]
    for package in ('PyQt5', 'PyQt6', 'PySide2', 'PySide6'):
        command += ['--exclude-module', package]
    for path in sorted((source / 'gui').iterdir()):
        if path.suffix in ('.html', '.css', '.js'):
            command += ['--add-data', str(path) + ':gui']
    for relative in ('gui/data', 'swd_authoring/data', 'swd_authoring/schema', 'tools'):
        path = source / relative
        if path.exists():
            command += ['--add-data', str(path) + ':' + relative]
    command.append(str(source / 'gui/desktop.py'))
    subprocess.run(command, cwd=source, check=True)
    app = output / 'dist/MCU_Workbench_App'
    # Bind the actual GUI backend in the executable to the build source snapshot.
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
    dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=source, text=True).strip())
    files = {}
    for folder in ('gui', 'program_gen'):
        for path in sorted((source / folder).rglob('*')):
            if path.is_file() and path.suffix in ('.py', '.html', '.css', '.js', '.json') and '__pycache__' not in path.parts:
                files[path.relative_to(source).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    for path in sorted(source.glob('*.py')):
        files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt = {'productVersion': 'V0.6', 'sourceCommit': commit, 'sourceDirty': dirty,
               'builtAtUtc': datetime.now(timezone.utc).isoformat(),
               'exeSha256': hashlib.sha256((app / 'MCU_Workbench_App.exe').read_bytes()).hexdigest(),
               'sourceFiles': files, 'vendorCompiled': False, 'hardwareVerified': False}
    (app / 'BUILD_INFO.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'app': str(app), 'sourceCommit': commit, 'sourceDirty': dirty}, ensure_ascii=False))


if __name__ == '__main__':
    main()
