# Third-party software in Inkline

The licence texts are in this folder.

## Windows app

| Software | Licence | Source |
|---|---|---|
| Qt 6.12.1, PySide6 and Shiboken 6.12.1 | LGPL-3.0 (`lgpl-3.0.txt`, with `gpl-3.0.txt`) | https://download.qt.io/official_releases/qt/ and https://code.qt.io/cgit/pyside/pyside-setup.git/ |
| zeroconf 0.154.1 | LGPL-2.1-or-later (`lgpl-2.1.txt`) | https://github.com/python-zeroconf/python-zeroconf |
| ifaddr 0.2.0 | MIT (`ifaddr-MIT.txt`) | https://github.com/pydron/ifaddr |
| tomlkit 0.15.3 | MIT (`tomlkit-MIT.txt`) | https://github.com/python-poetry/tomlkit |
| cffi 2.1.1 | MIT (`cffi-MIT.txt`) | https://github.com/python-cffi/cffi |
| websockets 17.4 | BSD-3-Clause (`websockets-BSD-3-Clause.txt`) | https://github.com/python-websockets/websockets |
| cryptography 51.0.1 | Apache-2.0 or BSD-3-Clause (`apache-2.0.txt`, `cryptography-BSD-3-Clause.txt`) | https://github.com/pyca/cryptography |
| OpenSSL 3 | Apache-2.0 (`apache-2.0.txt`) | https://github.com/openssl/openssl |
| Python 3.12 | PSF (`python-PSF.txt`) | https://www.python.org/ |
| Mesa software renderer (`opengl32sw.dll`) | MIT | https://www.mesa3d.org/ |
| PyInstaller's start program | GPL-2.0 with an exception that allows any use of the built program | https://github.com/pyinstaller/pyinstaller |

Qt, PySide6 and zeroconf are unchanged. Qt, PySide6 and Shiboken are separate files in the folder `_internal`, so you can replace them with your own builds. To change zeroconf, build the whole app from this source with `tools/build_exe.py`.

## Android app

AndroidX, Jetpack Compose, Material 3, Kotlin, kotlinx.coroutines, OkHttp and Okio: Apache-2.0 (`apache-2.0.txt`).

## Both

The fonts Inter, JetBrains Mono and Archivo: SIL Open Font License 1.1 (`fonts-OFL-1.1.txt`).
