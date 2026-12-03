# qAPK120

Windows GUI for building Android APK files from Python projects.

[English](#english) | [Русский](#русский)

---

## English

qAPK120 is a desktop utility with a local HTML interface (pywebview) that wraps Android build tooling and turns a Python project into an APK. It supports Flet, Buildozer via WSL, and arbitrary custom build commands.

### Features

- Three build engines: **Flet**, **Buildozer (WSL)**, and **custom command**.
- Automatic Flet installation with a live log.
- Android permission toggles (internet, camera, microphone, location, media, notifications, Bluetooth, and more).
- Live build log, cancellation, build timer, and automatic APK publishing.
- Persistent configuration and per-build log files.
- Space-free build root for toolchains that break on paths containing spaces.

### Requirements

- Windows 10 or 11.
- Python 3.10+ to run from source (tested with Python 3.14).
- **Flet builds:** Flet CLI, Flutter SDK, JDK 17+, Android SDK.
- **Buildozer builds:** WSL2 with a Linux distribution, `buildozer`, JDK, and Android SDK.
- **Custom builds:** whatever your command requires.

The application can install Flet automatically. Flutter, the JDK, and the Android SDK must be installed separately; the log explains what is missing.

### Run from source

```powershell
python -m pip install -r requirements.txt
python app.py
```

Alternatively, run `run.bat`.

### Windows executable

Download `qAPK120.exe` from [Releases](../../releases) and run it. Python is not required for the executable build.

### Configuration and logs

- Config: `%APPDATA%\qAPK120\config.json`
- Logs: `%APPDATA%\qAPK120\logs`
- Build toolchain and temporary files: `%PUBLIC%\qAPK120` (the legacy `%PUBLIC%\Py2APK` directory is reused automatically if it already exists).

### Android permissions

The permissions block writes directly into the APK manifest:

- **Flet:** passed as `--android-permissions android.permission.NAME=true|false`.
- **Buildozer:** written to `android.permissions` in `buildozer.spec`.
- **Custom command:** use the `{permissions}`, `{permissions_short}`, or `{permissions_flags}` placeholders.

Disabling a permission removes it from the build. `INTERNET` is enabled by default.

### Custom command placeholders

`{slug}`, `{name}`, `{org}`, `{version}`, `{dir}`, `{file}`, `{output}`, `{flet}`, `{python}`, `{permissions}`, `{permissions_short}`, `{permissions_flags}`.

Each non-empty line is executed as a separate command.

### Build the executable

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name qAPK120 --add-data "web;web" --collect-all webview app.py
```

The result is `dist\qAPK120.exe`.

### Notes and limitations

- Flet builds target `arm64-v8a` and `x86_64` by default. The `armeabi-v7a` target is skipped because of an upstream `msgpack` wheel issue on `pypi.flet.dev`.
- Buildozer requires WSL2 and a Linux distribution; it is not available as a native Windows backend.
- Kivy projects should use the Buildozer engine. Building a Kivy source tree with Flet produces an APK that will not run as a Kivy app.
- The first Flet build is slow because Flutter and Gradle dependencies are downloaded and cached.

---

## Русский

qAPK120 — настольная утилита с локальным HTML-интерфейсом (pywebview), которая оборачивает инструменты сборки Android и превращает Python-проект в APK. Поддерживаются Flet, Buildozer через WSL и произвольные команды сборки.

### Возможности

- Три движка сборки: **Flet**, **Buildozer (WSL)** и **своя команда**.
- Автоматическая установка Flet с живым журналом.
- Переключатели разрешений Android (интернет, камера, микрофон, геолокация, медиа, уведомления, Bluetooth и другие).
- Живой журнал сборки, отмена, таймер и автоматическая публикация APK.
- Сохранение настроек и отдельных логов для каждой сборки.
- Рабочая папка без пробелов для инструментов, которые ломаются на путях с пробелами.

### Требования

- Windows 10 или 11.
- Python 3.10+ для запуска из исходников (проверено на Python 3.14).
- **Сборка Flet:** Flet CLI, Flutter SDK, JDK 17+, Android SDK.
- **Сборка Buildozer:** WSL2 с Linux-дистрибутивом, `buildozer`, JDK и Android SDK.
- **Своя команда:** всё, что требуется вашей команде.

Flet утилита может установить сама. Flutter, JDK и Android SDK нужно установить отдельно; журнал подскажет, чего не хватает.

### Запуск из исходников

```powershell
python -m pip install -r requirements.txt
python app.py
```

Либо запустите `run.bat`.

### Готовый EXE

Скачайте `qAPK120.exe` из раздела [Releases](../../releases) и запустите. Для EXE Python не нужен.

### Конфигурация и логи

- Конфиг: `%APPDATA%\qAPK120\config.json`
- Логи: `%APPDATA%\qAPK120\logs`
- Инструменты и временные файлы: `%PUBLIC%\qAPK120` (старая папка `%PUBLIC%\Py2APK` переиспользуется автоматически, если уже существует).

### Разрешения Android

Блок разрешений записывает их прямо в манифест APK:

- **Flet:** передаются как `--android-permissions android.permission.NAME=true|false`.
- **Buildozer:** записываются в `android.permissions` в `buildozer.spec`.
- **Своя команда:** используйте плейсхолдеры `{permissions}`, `{permissions_short}` или `{permissions_flags}`.

Отключённое разрешение исключается из сборки. `INTERNET` включён по умолчанию.

### Плейсхолдеры своей команды

`{slug}`, `{name}`, `{org}`, `{version}`, `{dir}`, `{file}`, `{output}`, `{flet}`, `{python}`, `{permissions}`, `{permissions_short}`, `{permissions_flags}`.

Каждая непустая строка выполняется отдельной командой.

### Сборка EXE

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name qAPK120 --add-data "web;web" --collect-all webview app.py
```

Результат: `dist\qAPK120.exe`.

### Примечания и ограничения

- Flet по умолчанию собирает под `arm64-v8a` и `x86_64`. Цель `armeabi-v7a` пропускается из-за проблемы с wheel-пакетом `msgpack` на `pypi.flet.dev`.
- Для Buildozer нужны WSL2 и Linux-дистрибутив; нативного Windows-бэкенда нет.
- Проекты на Kivy следует собирать через Buildozer. Сборка Kivy-исходников через Flet создаёт APK, который не заработает как Kivy-приложение.
- Первая сборка Flet долгая: скачиваются и кэшируются зависимости Flutter и Gradle.
