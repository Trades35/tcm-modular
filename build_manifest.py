"""
Build manifest for TCM Modular.
List all modules that should be included in the PyInstaller build.
"""

# Core modules (always included)
CORE_MODULES = [
    "core",
    "core.app",
    "core.config",
    "core.database",
    "core.events",
    "core.theme",
]

# Feature modules (include in production builds)
PRODUCTION_MODULES = [
    "modules",
    "modules.settings",
    "modules.settings.service",
    "modules.settings.ui",
    "modules.archiver",
    "modules.archiver.service",
    "modules.archiver.worker",
    "modules.archiver.ui",
    "modules.publisher",
    "modules.publisher.service",
    "modules.publisher.worker",
    "modules.publisher.ui",
]

# Debug modules (excluded from production builds)
DEBUG_MODULES = [
    "modules.debug",
    "modules.debug.service",
    "modules.debug.ui",
]

# Third-party hidden imports
THIRD_PARTY = [
    "pytumblr",
    "google.genai",
    "PIL",
    "PIL.Image",
    "requests",
    "pytz",
    "icrawler",
]

def get_all_modules(include_debug=False):
    """Get the full list of modules for PyInstaller."""
    modules = CORE_MODULES + PRODUCTION_MODULES + THIRD_PARTY
    if include_debug:
        modules += DEBUG_MODULES
    return modules

def get_build_command(include_debug=False):
    """Generate the PyInstaller command."""
    modules = get_all_modules(include_debug)
    hidden_imports = " ".join(f'--hidden-import {m}' for m in modules)
    return hidden_imports