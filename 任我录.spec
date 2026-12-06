# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

sherpa_binaries = collect_dynamic_libs('sherpa_onnx')
sherpa_datas = collect_data_files('sherpa_onnx')

# ASR 必需文件（SenseVoice 离线模型，VAD 按句切分，自带标点）
ASR_ROOT = 'models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
asr_files = [
    f'{ASR_ROOT}/model.int8.onnx',
    f'{ASR_ROOT}/tokens.txt',
]

# Silero VAD（按句切分）与 ERes2Net 声纹（锁定主播人声）
VAD_ROOT = 'models/silero-vad'
SV_ROOT = 'models/3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common'
aux_files = [
    f'{VAD_ROOT}/silero_vad.onnx',
    f'{SV_ROOT}/model.onnx',
]

model_datas = [(src, '/'.join(src.split('/')[:2])) for src in asr_files + aux_files]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[('bin/ffmpeg.exe', 'bin')] + sherpa_binaries,
    datas=sherpa_datas + model_datas,
    hiddenimports=[
        'sherpa_onnx',
        'sherpa_onnx.lib._sherpa_onnx',
        'numpy',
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
    name='任我录',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[
        'onnxruntime.dll',
        'sherpa-onnx-c-api.dll',
        'sherpa-onnx-cxx-api.dll',
    ],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/app.ico'],
)
