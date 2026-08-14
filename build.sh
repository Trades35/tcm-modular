#!/bin/bash
# TCM V2 — Complete Build Script
# This script builds a standalone executable with all modules included.

set -e  # Exit on error

echo "🧹 Cleaning old builds..."
rm -rf build/ dist/ *.spec

echo "📦 Installing/updating PyInstaller..."
pip install --upgrade pyinstaller

echo "📄 Creating spec file..."

cat > TCM-V2.spec << 'EOF'
# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# ── Collect all modules and sub-modules ──────────────────────────
module_imports = collect_submodules('modules')

# ── Collect all data files from modules ──────────────────────────
# This includes any non-Python files in the modules folder
module_datas = collect_data_files('modules')

# ── Analysis ──────────────────────────────────────────────────────
a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        # Copy the entire modules folder as data
        ('modules', 'modules'),
    ],
    hiddenimports=[
        # Core Qt
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
        'PySide6.QtNetwork',
        
        # PIL
        'PIL',
        'PIL.Image',
        'PIL.ImageQt',
        'PIL.ImageFilter',
        'PIL.ImageDraw',
        
        # Tumblr
        'pytumblr',
        'requests_oauthlib',
        
        # Google Gemini
        'google.genai',
        
        # Utilities
        'pytz',
        'requests',
        'oauthlib',
        
        # All modules (including sub-modules)
        'modules',
        'modules.archiver',
        'modules.archiver.database',
        'modules.archiver.service',
        'modules.archiver.ui',
        'modules.archiver.worker',
        'modules.automator',
        'modules.automator.ui',
        'modules.automator.worker',
        'modules.debug',
        'modules.debug.database',
        'modules.debug.service',
        'modules.debug.ui',
        'modules.publisher',
        'modules.publisher.database',
        'modules.publisher.service',
        'modules.publisher.ui',
        'modules.publisher.worker',
        'modules.publisher.npf',
        'modules.publisher.npf.builder',
        'modules.publisher.npf.types',
        'modules.settings',
        'modules.settings.service',
        'modules.settings.ui',
        'modules.settings.worker',
        
        # Archiver sub-modules
        'modules.archiver.submodules',
        'modules.archiver.submodules.gallery',
        'modules.archiver.submodules.gallery.ui',
        'modules.archiver.submodules.log',
        'modules.archiver.submodules.log.ui',
        'modules.archiver.submodules.stats',
        'modules.archiver.submodules.stats.ui',
        'modules.archiver.submodules.text',
        'modules.archiver.submodules.text.ui',
        'modules.archiver.submodules.videos',
        'modules.archiver.submodules.videos.ui',
        
        # Automator sub-modules
        'modules.automator.submodules',
        'modules.automator.submodules.gallery',
        'modules.automator.submodules.gallery.ui',
        'modules.automator.submodules.log',
        'modules.automator.submodules.log.ui',
        
        # Publisher sub-modules (if any)
        'modules.publisher.submodules',
        
        # Scraper (future)
        'modules.scraper',
        
        # Debug database
        'sqlite3',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

# ── PYZ ───────────────────────────────────────────────────────────
pyz = PYZ(a.pure)

# ── EXE ───────────────────────────────────────────────────────────
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='TCM-V2',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # ← No terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# ── COFFEE BREAK ──────────────────────────────────────────────────
print("☕ Build complete! Enjoy your TCM V2.")
EOF

echo "🏗️ Building TCM V2 with spec file..."
pyinstaller TCM-V2.spec --clean

echo "✅ Build complete!"
echo "📁 Executable: ./dist/TCM-V2"
echo ""
echo "📊 File size: $(du -h dist/TCM-V2 | cut -f1)"
echo ""
echo "▶️  Run it: ./dist/TCM-V2"