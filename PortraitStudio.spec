# Build with: .venv\Scripts\python.exe -m PyInstaller --noconfirm PortraitStudio.spec
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata
from pathlib import Path

project = Path(SPECPATH)
datas = [(str(project / 'models'), 'models'), (str(project / 'fonts'), 'fonts')]
for name in ('portrait_prompt.txt', 'HOW TO USE.txt', 'DEPLOYMENT.txt', 'contour-drawing-guide.txt',
             'contour-reference-examples.svg', 'studio.ico'):
    datas.append((str(project / name), '.'))
for pattern in ('*.py', '*.spec', 'requirements.txt'):
    datas += [(str(path), 'source') for path in project.glob(pattern)]
binaries = []
hidden = []
for package in ('mediapipe', 'nextdraw', 'nextdrawcore', 'plotink', 'ink_extensions', 'ink_extensions_utils', 'uharfbuzz'):
    package_data, package_binaries, package_hidden = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hidden += package_hidden
hidden += collect_submodules('serial')
hidden += collect_submodules('fontTools')
for package in ('nextdraw_api', 'nextdrawcore', 'plotink', 'ink_extensions', 'mediapipe'):
    datas += copy_metadata(package)

a = Analysis([str(project / 'portrait_app.py')], pathex=[str(project)], binaries=binaries,
             datas=datas, hiddenimports=hidden, hookspath=[], hooksconfig={},
             runtime_hooks=[], excludes=['pytest', 'IPython', 'matplotlib', 'pandas', 'scipy', 'torch'],
             noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='PortraitStudio',
          icon=str(project / 'studio.ico'),
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='NextDraw Portrait Studio')
