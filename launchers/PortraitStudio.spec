# From the project root: .venv\Scripts\python.exe -m PyInstaller --noconfirm launchers\PortraitStudio.spec
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata
from pathlib import Path

project = Path(SPECPATH).resolve().parent
datas = [(str(project / name), name) for name in
         ('assets', 'backend/prompts', 'frontend/style-lab', 'docs')]
if (project / 'models').is_dir():
    datas.append((str(project / 'models'), 'models'))
binaries = []
hidden = []
for package in ('mediapipe', 'nextdraw', 'nextdrawcore', 'plotink', 'ink_extensions', 'ink_extensions_utils', 'uharfbuzz'):
    package_data, package_binaries, package_hidden = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hidden += package_hidden
hidden += collect_submodules('backend')
hidden += collect_submodules('experiments.generators')
hidden += collect_submodules('serial')
hidden += collect_submodules('fontTools')
for package in ('nextdraw_api', 'nextdrawcore', 'plotink', 'ink_extensions', 'mediapipe'):
    datas += copy_metadata(package)

a = Analysis([str(project / 'launchers' / 'portrait_app.py')], pathex=[str(project)], binaries=binaries,
             datas=datas, hiddenimports=hidden, hookspath=[], hooksconfig={},
             runtime_hooks=[], excludes=['pytest', 'IPython', 'matplotlib', 'pandas', 'scipy', 'torch'],
             noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='PortraitStudio',
          icon=str(project / 'assets/icons/studio.ico'),
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='NextDraw Portrait Studio')
