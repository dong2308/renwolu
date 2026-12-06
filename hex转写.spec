# -*- mode: python ; coding: utf-8 -*-
# hex多房间转写 —— 多直播间实时转写命令行工具（Hex/Qwen3-ASR 引擎）

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

sherpa_binaries = collect_dynamic_libs('sherpa_onnx')
sherpa_datas = collect_data_files('sherpa_onnx')

# Silero VAD 与 ERes2Net 声纹模型
aux_datas = [
    ('models/silero-vad/silero_vad.onnx', 'models/silero-vad'),
    ('models/3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common/model.onnx',
     'models/3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common'),
]

a = Analysis(
    ['hex_live_rooms.py'],
    pathex=[],
    binaries=[('bin/ffmpeg.exe', 'bin')] + sherpa_binaries,
    datas=sherpa_datas + aux_datas,
    hiddenimports=[
        'sherpa_onnx',
        'sherpa_onnx.lib._sherpa_onnx',
        'numpy',
        'app.config',
        'app.database',
        'app.utils',
        'app.transcribe',
        'app.platforms',
        'app.platforms.douyin',
        'app.platforms.huya',
        'app.platforms.kuaishou',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='hex多房间转写',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[
        'onnxruntime.dll',
        'sherpa-onnx-c-api.dll',
        'sherpa-onnx-cxx-api.dll',
    ],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
