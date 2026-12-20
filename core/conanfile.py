"""Conan recipe: gets the C++ dependencies and builds btc.satspuddle_core with CMake.

Typical usage example (from core/):

    uv run conan build . -pr:a ./conan.profile --build=missing
"""

from typing import ClassVar

from conan import ConanFile
from conan.tools.cmake import CMake, CMakeToolchain


class SatspuddleCore(ConanFile):
    name = "satspuddle_core"
    version = "0.1.0"
    settings = "os", "arch", "compiler", "build_type"
    generators = "CMakeDeps"
    requires = "nanobind/3.1.0", "openssl/3.5.10"
    default_options: ClassVar = {  # only OpenSSL's SHA-256 is used
        "openssl/*:no_apps": True,
        "openssl/*:no_autoload_config": True,
        "openssl/*:no_zlib": True,
    }

    def layout(self):
        self.folders.build = "build"
        self.folders.generators = "build/conan"

    def generate(self):
        toolchain = CMakeToolchain(self)
        toolchain.user_presets_path = False  # no CMakeUserPresets.json next to the sources
        toolchain.generate()

    def build(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()
