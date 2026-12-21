"""Conan recipe: OpenSSL for satspuddle.satspuddle_core (nanobind comes from PyPI).

CMake runs ``conan install`` on this file by itself (cmake/conan_provider.cmake), so building
the package with pip or uv needs no Conan step. Conan builds OpenSSL from source the first time
(a few minutes) and keeps it in its cache (~/.conan2) after that.

Typical usage example (from the repository root):

    uv sync          # builds the C++ core with these dependencies
    pip install .    # the same, outside uv
"""

from typing import ClassVar

from conan import ConanFile


class SatspuddleCore(ConanFile):
    name = "satspuddle_core"
    version = "0.2.0"
    settings = "os", "arch", "compiler", "build_type"
    generators = "CMakeDeps"
    requires = "openssl/3.5.10"
    default_options: ClassVar = {  # only OpenSSL's SHA-256 is used
        "openssl/*:no_apps": True,
        "openssl/*:no_autoload_config": True,
        "openssl/*:no_zlib": True,
    }
