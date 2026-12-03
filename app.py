from __future__ import annotations

import copy
import importlib.util
import json
import locale
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

try:
    import webview
except ImportError:
    print("Не найден pywebview. Установите его командой:")
    print("    python -m pip install pywebview")
    sys.exit(1)


APP_TITLE = "qAPK120"
if getattr(sys, "frozen", False):
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    APP_DIR = Path(__file__).resolve().parent
WEB_INDEX = APP_DIR / "web" / "index.html"
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "qAPK120"
LEGACY_DATA_DIR = DATA_DIR.parent / "Py2APK"
CONFIG_FILE = DATA_DIR / "config.json"
LOG_DIR = DATA_DIR / "logs"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Flet/Dart build hooks break when a path contains spaces. Keep the whole
# toolchain (Flutter, JDK, Android SDK, pub cache, temp dirs) in a space-free
# location instead of the user profile (which here contains a space).
if os.name == "nt":
    _public = Path(os.environ.get("PUBLIC") or r"C:\Users\Public")
    BUILD_ROOT = _public / "qAPK120"
    LEGACY_BUILD_ROOT = _public / "Py2APK"
    if LEGACY_BUILD_ROOT.exists() and not BUILD_ROOT.exists():
        BUILD_ROOT = LEGACY_BUILD_ROOT
else:
    BUILD_ROOT = Path(tempfile.gettempdir()) / "qapk120"
BUILD_HOME = BUILD_ROOT / "home"
BUILD_WORK = BUILD_ROOT / "work"
BUILD_TMP = BUILD_ROOT / "tmp"
BUILD_PUB_CACHE = BUILD_ROOT / "pub-cache"

DEFAULT_CONFIG = {
    "source": "",
    "source_type": "file",
    "output": str(Path.home() / "qAPK120-builds"),
    "name": "MyApp",
    "package": "com.example.myapp",
    "version": "1.0.0",
    "backend": "flet",
    "distro": "",
    "mode": "debug",
    "permissions": {"android.permission.INTERNET": True},
    "custom_cmd": (
        "\"{flet}\" build apk --project {slug} --bundle-id {org} --product {name} "
        "--arch arm64-v8a x86_64 "
        "--build-version {version} --yes --no-rich-output -v"
    ),
    "extra_args": "",
    "open_after": True,
    "autoscroll": True,
}

OLD_FLET_DEFAULT = (
    "\"{flet}\" build apk --project {slug} --org {org} "
    "--build-version {version} --yes --no-rich-output -v"
)
PREV_FLET_DEFAULT = (
    "\"{flet}\" build apk --project {slug} --bundle-id {org} --product {name} "
    "--build-version {version} --yes --no-rich-output -v"
)
FLET_ARCH = ("arm64-v8a", "x86_64")

def decode_bytes(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8", "utf-16-le", locale.getpreferredencoding(False), "latin-1"):
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if "\x00" not in text:
            return text
    return data.decode("utf-8", "replace")


def split_args(text: str) -> list[str]:
    return [m.group(1) if m.group(1) is not None else m.group(2)
            for m in re.finditer(r'"([^"]*)"|(\S+)', text or "")]


def bash_quote(value: str) -> str:
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def win_to_wsl(path: Path) -> str:
    path = Path(path).resolve()
    if os.name != "nt":
        return str(path)
    drive = path.drive.rstrip(":").lower()
    rest = "/".join(path.parts[1:])
    return f"/mnt/{drive}/{rest}"


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}


def find_flet_cli() -> str | None:
    candidates: list[str] = []
    found = shutil.which("flet")
    if found:
        candidates.append(found)
    try:
        import sysconfig

        scripts = sysconfig.get_path("scripts")
        if scripts:
            candidates.append(str(Path(scripts) / ("flet.exe" if os.name == "nt" else "flet")))
    except Exception:
        pass
    if os.name == "nt":
        candidates.append(str(Path(sys.executable).parent / "Scripts" / "flet.exe"))
    else:
        candidates.append(str(Path(sys.executable).parent / "flet"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def slugify(value: str) -> str:
    value = (value or "").strip().lower()
    value = value.translate(str.maketrans(_TRANSLIT))
    value = re.sub(r"[^\w]+", "_", value, flags=re.UNICODE)
    value = re.sub(r"_+", "_", value).strip("_")
    if not value:
        return "app"
    if value[0].isdigit():
        value = "app_" + value
    return value


def permission_map(config: dict) -> dict[str, bool]:
    raw = config.get("permissions")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, bool] = {}
    for name, value in raw.items():
        name = str(name).strip()
        if name:
            result[name] = bool(value)
    return result


def enabled_permissions(config: dict) -> list[str]:
    return [name for name, enabled in permission_map(config).items() if enabled]


def permission_cli_flags(config: dict) -> list[str]:
    return [
        f"{name}={'true' if enabled else 'false'}"
        for name, enabled in permission_map(config).items()
    ]


def format_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} ч {minutes} мин"
    if minutes:
        return f"{minutes} мин {seconds} с"
    return f"{seconds} с"


def format_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} МБ"
    if size >= 1024:
        return f"{size / 1024:.0f} КБ"
    return f"{size} Б"


def migrate_legacy_data() -> None:
    if CONFIG_FILE.exists():
        return
    legacy_config = LEGACY_DATA_DIR / "config.json"
    if not legacy_config.is_file():
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_config, CONFIG_FILE)
    except OSError:
        pass


def read_config() -> dict:
    migrate_legacy_data()
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["output"] = str(Path.home() / "qAPK120-builds")
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if isinstance(raw, dict):
        for key, default in config.items():
            if key in raw and isinstance(raw[key], type(default)):
                config[key] = raw[key]
    return config


def write_config(config: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(CONFIG_FILE)


class BuildError(Exception):
    pass


class Cancelled(Exception):
    pass


class Api:
    def __init__(self) -> None:
        self._window = None
        self.config = self._normalize_config(read_config())
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._installing = False
        self._cancel = threading.Event()
        self._log_fh = None
        self._apk_path: str | None = None
        self._started_at = 0.0
        self._running_cfg: dict = {}
        self._temp_dirs: list[Path] = []
        self._build_env: dict[str, str] = {}

    # ------------------------------------------------------------------ bridge

    def _emit(self, event: str, data=None) -> None:
        if not self._window:
            return
        payload = json.dumps({"event": event, "data": data}, ensure_ascii=True)
        try:
            self._window.evaluate_js(f"window.qAPK120 && window.qAPK120._event({payload});")
        except Exception:
            pass

    def _log(self, line: str, kind: str | None = None) -> None:
        line = str(line).replace("\x00", "").rstrip()
        if not line.strip():
            return
        if len(line) > 4000:
            line = line[:4000] + " …"
        kind = kind or self._classify(line)
        stamp = time.strftime("%H:%M:%S")
        self._emit("log", {"t": line, "k": kind, "ts": stamp})
        if self._log_fh:
            try:
                self._log_fh.write(f"[{stamp}] {line}\n")
                self._log_fh.flush()
            except OSError:
                pass

    @staticmethod
    def _classify(line: str) -> str:
        low = line.lower()
        if line.startswith("> "):
            return "cmd"
        if any(word in low for word in ("traceback", "error", "exception", "failed", "failure", "fatal")):
            return "err"
        if "warning" in low or "warn:" in low:
            return "warn"
        if any(word in low for word in ("build successful", "build succeeded", "successfully", "apk готов", "apk:")):
            return "ok"
        return "info"

    # -------------------------------------------------------------------- boot

    def boot(self) -> dict:
        return {"config": self.config, "env": self._env_info()}

    def save_config(self, config: dict) -> dict:
        try:
            self.config = self._normalize_config(config)
            write_config(self.config)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------ dialogs

    def pick_source(self, kind: str) -> str:
        if not self._window:
            return ""
        if kind == "folder":
            result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=("Python (*.py)", "Все файлы (*.*)"),
            )
        return result[0] if result else ""

    def pick_output(self) -> str:
        if not self._window:
            return ""
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return result[0] if result else ""

    def open_path(self, path: str) -> dict:
        try:
            target = Path(path)
            if not target.exists():
                return {"ok": False, "error": "Путь не существует"}
            if target.is_file():
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(target))
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------ probes

    def probe_buildozer(self, distro: str = "") -> dict:
        distros = self._wsl_distros()
        if not distros:
            return {"ok": False, "detail": "WSL не найден"}
        name = distro or distros[0]
        if name not in distros:
            return {"ok": False, "detail": f"Дистрибутив «{name}» не найден"}
        inner = (
            "command -v buildozer >/dev/null 2>&1 && "
            "buildozer --version 2>/dev/null | head -n 1 || echo __MISSING__"
        )
        code, output = self._capture(
            ["wsl.exe", "-d", name, "--", "bash", "-lc", inner], timeout=30
        )
        output = output.strip()
        if "__MISSING__" in output or not output:
            return {"ok": False, "detail": f"buildozer не установлен в {name}"}
        return {"ok": True, "detail": output.splitlines()[0][:90], "distro": name}

    def refresh_env(self) -> dict:
        return self._env_info()

    def _env_info(self) -> dict:
        tools: dict[str, dict] = {}

        flet_cli = find_flet_cli()
        flet_ok = flet_cli is not None or importlib.util.find_spec("flet") is not None
        tools["flet"] = {
            "ok": flet_ok,
            "detail": flet_cli or ("модуль установлен" if flet_ok else "не установлен"),
        }

        java = shutil.which("java")
        if java:
            _, output = self._capture(["java", "-version"], timeout=10)
            line = next((ln for ln in output.splitlines() if ln.strip()), "java")
            tools["java"] = {"ok": True, "detail": line.strip()[:90]}
        else:
            tools["java"] = {"ok": False, "detail": "JDK не найден"}

        flutter = shutil.which("flutter")
        if not flutter:
            local = Path.home() / "flutter" / "bin" / "flutter.bat"
            if local.exists():
                flutter = str(local)
        tools["flutter"] = {
            "ok": bool(flutter),
            "detail": flutter or "Flutter SDK не найден",
        }

        distros = self._wsl_distros()
        tools["wsl"] = {
            "ok": bool(distros),
            "detail": ", ".join(distros) if distros else "WSL не найден",
            "distros": distros,
        }

        return {
            "os": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "tools": tools,
            "data_dir": str(DATA_DIR),
        }

    def _wsl_distros(self) -> list[str]:
        try:
            proc = subprocess.run(
                ["wsl.exe", "-l", "-q"],
                capture_output=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        text = decode_bytes(proc.stdout) or decode_bytes(proc.stderr)
        names = []
        for line in text.replace("\x00", "").splitlines():
            line = line.strip().strip("\ufeff")
            if not line:
                continue
            if "Windows Subsystem" in line or "используется" in line.lower():
                continue
            names.append(line)
        return list(dict.fromkeys(names))

    def _capture(self, argv, timeout: int = 10, shell: bool = False):
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                timeout=timeout,
                shell=shell,
                creationflags=CREATE_NO_WINDOW,
            )
            return proc.returncode, decode_bytes(proc.stdout) + decode_bytes(proc.stderr)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return -1, str(exc)

    # ------------------------------------------------------------------- build

    def start_build(self, config: dict) -> dict:
        if self._running:
            return {"ok": False, "error": "Сборка уже идёт"}
        if self._installing:
            return {"ok": False, "error": "Сначала дождитесь установки Flet"}
        config = self._normalize_config(config)
        error = self._validate(config)
        if error:
            return {"ok": False, "error": error}
        self.config = config
        try:
            write_config(config)
        except OSError:
            pass
        self._cancel.clear()
        self._apk_path = None
        self._running = True
        self._running_cfg = config
        self._started_at = time.time()
        self._thread = threading.Thread(target=self._build_worker, args=(config,), daemon=True)
        self._thread.start()
        return {"ok": True}

    def cancel_build(self) -> dict:
        if not (self._running or self._installing):
            return {"ok": False, "error": "Нет активной задачи"}
        self._cancel.set()
        self._log("Останавливаю задачу…", "warn")
        self._emit("status", {"state": "cancelling", "text": "Останавливаю…"})
        threading.Thread(target=self._terminate_process, daemon=True).start()
        return {"ok": True}

    def install_flet(self) -> dict:
        if self._running or self._installing:
            return {"ok": False, "error": "Дождитесь завершения текущей операции"}
        self._installing = True
        self._cancel.clear()
        self._started_at = time.time()
        self._running_cfg = {"backend": "pip"}
        self._thread = threading.Thread(target=self._install_worker, daemon=True)
        self._thread.start()
        return {"ok": True}

    def _install_worker(self) -> None:
        started = time.time()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOG_DIR / f"install-{datetime.now():%Y%m%d-%H%M%S}.log"
        try:
            self._log_fh = open(log_path, "w", encoding="utf-8", errors="replace")
        except OSError:
            self._log_fh = None

        try:
            self._emit("install", {"state": "running", "text": "Установка Flet…"})
            self._log("Установка Flet через pip…", "info")
            argv = [sys.executable, "-m", "pip", "install", "--upgrade", "flet"]
            self._log("> " + subprocess.list2cmdline(argv), "cmd")
            code = self._run_command(argv, APP_DIR, False)
            if self._cancel.is_set():
                raise Cancelled()
            if code != 0:
                raise BuildError(f"pip завершился с кодом {code}. Подробности в журнале.")
            importlib.invalidate_caches()
            found = find_flet_cli() is not None or importlib.util.find_spec("flet") is not None
            if found:
                self._log("Flet успешно установлен.", "ok")
                self._emit("install", {
                    "state": "success",
                    "ok": True,
                    "text": "Flet установлен",
                    "env": self._env_info(),
                })
            else:
                self._log("pip завершился, но модуль flet не найден.", "warn")
                self._emit("install", {
                    "state": "error",
                    "ok": False,
                    "text": "Flet не найден после установки",
                })
        except Cancelled:
            self._log("Установка отменена.", "warn")
            self._emit("install", {"state": "cancelled", "text": "Установка отменена"})
        except BuildError as exc:
            self._log(str(exc), "err")
            self._emit("install", {"state": "error", "text": "Ошибка установки"})
        except Exception as exc:
            self._log(f"Непредвиденная ошибка: {exc}", "err")
            if self._log_fh:
                try:
                    self._log_fh.write(traceback.format_exc())
                except OSError:
                    pass
            self._emit("install", {"state": "error", "text": "Ошибка установки"})
        finally:
            if self._log_fh:
                try:
                    self._log_fh.close()
                except OSError:
                    pass
            self._log_fh = None
            self._installing = False
            with self._lock:
                self._proc = None
            self._emit("done", {"elapsed": time.time() - started})

    def _normalize_config(self, config: dict) -> dict:
        result = copy.deepcopy(DEFAULT_CONFIG)
        for key, default in DEFAULT_CONFIG.items():
            if key in (config or {}):
                value = config[key]
                if isinstance(default, bool):
                    result[key] = bool(value)
                elif isinstance(default, dict):
                    if isinstance(value, dict):
                        result[key] = {
                            str(name).strip(): bool(enabled)
                            for name, enabled in value.items()
                            if str(name).strip()
                        }
                    else:
                        result[key] = copy.deepcopy(default)
                else:
                    result[key] = str(value if value is not None else "").strip()
        if result["source_type"] not in ("file", "folder"):
            result["source_type"] = "file"
        if result["backend"] not in ("flet", "buildozer", "custom"):
            result["backend"] = "flet"
        result["mode"] = "release" if result["mode"] == "release" else "debug"
        if not result["output"]:
            result["output"] = str(Path.home() / "qAPK120-builds")
        if not result["package"]:
            result["package"] = "com.example." + slugify(result["name"])
        if not result["custom_cmd"]:
            result["custom_cmd"] = DEFAULT_CONFIG["custom_cmd"]
        elif result["custom_cmd"].strip() in (OLD_FLET_DEFAULT, PREV_FLET_DEFAULT):
            result["custom_cmd"] = DEFAULT_CONFIG["custom_cmd"]
        elif result["custom_cmd"].strip().startswith("python -m flet "):
            old_default = (
                "python -m flet build apk --project {slug} --org {org} "
                "--build-version {version} -v"
            )
            if result["custom_cmd"].strip() == old_default:
                result["custom_cmd"] = DEFAULT_CONFIG["custom_cmd"]
            else:
                result["custom_cmd"] = result["custom_cmd"].replace(
                    "python -m flet", "\"{flet}\""
                )
        return result

    def _validate(self, config: dict) -> str | None:
        source = Path(config["source"]).expanduser()
        if not config["source"]:
            return "Выберите Python-файл или папку проекта."
        if not source.exists():
            return f"Источник не найден: {source}"
        if config["source_type"] == "folder" and not source.is_dir():
            return "Выбранный путь не является папкой."
        if config["source_type"] == "file" and not source.is_file():
            return "Выбранный путь не является файлом."
        if not config["name"]:
            return "Укажите название приложения."
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+", config["package"]):
            return "Package должен иметь вид com.example.app (латиница, точки, без пробелов)."
        if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._+\-]*", config["version"]):
            return "Некорректная версия. Пример: 1.0.0"
        if config["backend"] == "flet":
            if find_flet_cli() is None and importlib.util.find_spec("flet") is None:
                return "Flet не установлен. Нажмите «Установить» в блоке «Окружение»."
        elif config["backend"] == "buildozer":
            if not config["distro"]:
                return "Выберите WSL-дистрибутив (нужен установленный WSL2)."
        elif config["backend"] == "custom":
            if not config["custom_cmd"].strip():
                return "Введите команду сборки."
        return None

    def _build_worker(self, config: dict) -> None:
        started = time.time()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOG_DIR / f"build-{datetime.now():%Y%m%d-%H%M%S}.log"
        try:
            self._log_fh = open(log_path, "w", encoding="utf-8", errors="replace")
        except OSError:
            self._log_fh = None

        try:
            self._emit("status", {"state": "running", "text": "Подготовка проекта"})
            self._log(f"qAPK120 — {config['name']} {config['version']}", "info")
            self._log(f"Движок: {config['backend']} · источник: {config['source']}", "info")

            self._build_env = self._prepare_build_env()
            build_dir = self._prepare_source(config)
            self._log(f"Рабочая папка: {build_dir}", "info")
            Path(config["output"]).mkdir(parents=True, exist_ok=True)

            commands = self._build_commands(config, build_dir)
            for argv, use_shell, display in commands:
                if self._cancel.is_set():
                    raise Cancelled()
                self._log("> " + display, "cmd")
                self._emit("status", {"state": "running", "text": display[:90]})
                code = self._run_command(argv, build_dir, use_shell)
                if self._cancel.is_set():
                    raise Cancelled()
                if code != 0:
                    raise BuildError(f"Команда завершилась с кодом {code}. Подробности в журнале.")

            apk = self._find_apk(build_dir, config, started)
            if apk:
                published = self._publish_apk(apk, config)
                self._apk_path = str(published)
                size = published.stat().st_size
                self._log(f"APK готов: {published} ({format_size(size)})", "ok")
                self._emit("apk", {"path": str(published), "size": size, "name": published.name})
            else:
                self._log("Сборка завершилась, но APK не найден. Проверьте журнал.", "warn")

            elapsed = time.time() - started
            self._emit("status", {
                "state": "success",
                "text": f"Готово за {format_duration(elapsed)}",
                "elapsed": elapsed,
            })
            if config["open_after"] and self._apk_path:
                self.open_path(self._apk_path)
        except Cancelled:
            self._log("Сборка отменена.", "warn")
            self._emit("status", {"state": "cancelled", "text": "Отменено"})
        except BuildError as exc:
            self._log(str(exc), "err")
            self._emit("status", {"state": "error", "text": "Ошибка сборки"})
        except Exception as exc:
            self._log(f"Непредвиденная ошибка: {exc}", "err")
            if self._log_fh:
                try:
                    self._log_fh.write(traceback.format_exc())
                except OSError:
                    pass
            self._emit("status", {"state": "error", "text": "Ошибка"})
        finally:
            if self._log_fh:
                try:
                    self._log_fh.close()
                except OSError:
                    pass
            self._log_fh = None
            self._running = False
            with self._lock:
                self._proc = None
            self._emit("done", {"elapsed": time.time() - started})

    def _prepare_build_env(self) -> dict[str, str]:
        if os.name != "nt":
            return {}
        try:
            for folder in (BUILD_ROOT, BUILD_HOME, BUILD_WORK, BUILD_TMP, BUILD_PUB_CACHE):
                folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._log(f"Не удалось создать папку сборки без пробелов: {exc}", "warn")
            return {}

        old_home = Path.home()
        moves = [
            (old_home / "flutter", BUILD_HOME / "flutter"),
            (old_home / "java", BUILD_HOME / "java"),
            (old_home / "Android", BUILD_HOME / "Android"),
            (old_home / ".flet", BUILD_HOME / ".flet"),
            (old_home / ".gradle", BUILD_HOME / ".gradle"),
            (Path(os.environ.get("LOCALAPPDATA") or old_home) / "Pub" / "Cache", BUILD_PUB_CACHE),
        ]
        for src, dst in moves:
            if not src.exists() or dst.exists():
                continue
            self._log(f"Переношу {src.name} в путь без пробелов: {dst}", "info")
            try:
                shutil.move(str(src), str(dst))
            except (OSError, shutil.Error) as exc:
                self._log(f"Не удалось перенести {src.name}: {exc}", "warn")

        env = {
            "USERPROFILE": str(BUILD_HOME),
            "HOME": str(BUILD_HOME),
            "PUB_CACHE": str(BUILD_PUB_CACHE),
            "TEMP": str(BUILD_TMP),
            "TMP": str(BUILD_TMP),
            "GRADLE_USER_HOME": str(BUILD_HOME / ".gradle"),
        }

        jdk_root = BUILD_HOME / "java"
        if jdk_root.is_dir():
            for candidate in sorted(jdk_root.iterdir()):
                if (candidate / "bin" / "java.exe").is_file():
                    env["JAVA_HOME"] = str(candidate)
                    break

        android_sdk = BUILD_HOME / "Android" / "sdk"
        if android_sdk.is_dir():
            env["ANDROID_HOME"] = str(android_sdk)
            env["ANDROID_SDK_ROOT"] = str(android_sdk)

        return env

    def _prepare_source(self, config: dict) -> Path:
        source = Path(config["source"]).expanduser()
        if config["source_type"] == "folder" or source.is_dir():
            if not source.is_dir():
                raise BuildError(f"Папка не найдена: {source}")
            return source

        try:
            BUILD_WORK.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix="build-", dir=str(BUILD_WORK)))
        except OSError:
            staging = Path(tempfile.mkdtemp(prefix="qapk120_"))
        self._temp_dirs.append(staging)
        shutil.copy2(source, staging / "main.py")
        for extra in source.parent.glob("*.py"):
            if extra.name != "main.py":
                shutil.copy2(extra, staging / extra.name)
        requirements = source.parent / "requirements.txt"
        if requirements.is_file():
            shutil.copy2(requirements, staging / "requirements.txt")
        for folder in ("assets", "static", "images"):
            asset_dir = source.parent / folder
            if asset_dir.is_dir():
                shutil.copytree(asset_dir, staging / folder)
        self._log(
            "Один файл: в сборку попали main.py, остальные .py из папки и assets/static/images.",
            "info",
        )
        return staging

    def _build_commands(self, config: dict, build_dir: Path):
        slug = slugify(config["name"])
        backend = config["backend"]

        if backend == "flet":
            flet_cli = find_flet_cli()
            if flet_cli:
                argv = [flet_cli]
            elif importlib.util.find_spec("flet") is not None:
                argv = [
                    sys.executable, "-c",
                    "import sys; sys.argv[0]='flet'; from flet.cli import main; main()",
                ]
            else:
                raise BuildError("Flet не установлен.")
            extra = split_args(config["extra_args"])
            if any(arg == "--arch" or arg.startswith("--arch=") for arg in extra):
                arch_args: list[str] = []
            else:
                arch_args = ["--arch", *FLET_ARCH]
            perm_flags = permission_cli_flags(config)
            if any(
                arg == "--android-permissions"
                or arg.startswith("--android-permissions=")
                for arg in extra
            ):
                perm_args: list[str] = []
            elif perm_flags:
                perm_args = ["--android-permissions", *perm_flags]
            else:
                perm_args = []
            argv += [
                "build", "apk",
                "--project", slug,
                "--bundle-id", config["package"],
                "--product", config["name"],
                *arch_args,
                *perm_args,
                "--build-version", config["version"],
                "--yes",
                "--no-rich-output",
                "-v",
            ]
            argv += extra
            return [(argv, False, subprocess.list2cmdline(argv))]

        if backend == "buildozer":
            spec = build_dir / "buildozer.spec"
            if not spec.exists():
                spec.write_text(self._render_spec(config, build_dir), encoding="utf-8")
                self._log("Создан buildozer.spec", "info")
            wsl_dir = win_to_wsl(build_dir)
            target = "release" if config["mode"] == "release" else "debug"
            inner = f"cd {bash_quote(wsl_dir)} && buildozer android {target} 2>&1"
            argv = ["wsl.exe"]
            if config["distro"]:
                argv += ["-d", config["distro"]]
            argv += ["--", "bash", "-lc", inner]
            display = f'wsl -d {config["distro"]} -- bash -lc "{inner}"'
            if target == "release":
                self._log("Release-сборка Buildozer требует настроенный ключ подписи.", "warn")
            return [(argv, False, display)]

        placeholders = {
            "{slug}": slug,
            "{name}": config["name"],
            "{org}": config["package"],
            "{version}": config["version"],
            "{dir}": str(build_dir),
            "{file}": config["source"] if config["source_type"] == "file" else "",
            "{output}": config["output"],
            "{flet}": find_flet_cli() or "flet",
            "{python}": sys.executable,
            "{permissions}": ",".join(enabled_permissions(config)),
            "{permissions_short}": ",".join(
                name.rsplit(".", 1)[-1] for name in enabled_permissions(config)
            ),
            "{permissions_flags}": " ".join(permission_cli_flags(config)),
        }
        commands = []
        for line in config["custom_cmd"].splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for token, value in placeholders.items():
                line = line.replace(token, value)
            commands.append((line, True, line))
        if not commands:
            raise BuildError("Команда сборки пуста.")
        return commands

    def _render_spec(self, config: dict, build_dir: Path) -> str:
        requirements = ["python3", "kivy"]
        req_file = build_dir / "requirements.txt"
        if req_file.is_file():
            for line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.split("#", 1)[0].strip()
                if line:
                    requirements.append(line)
        requirements = list(dict.fromkeys(requirements))
        slug = slugify(config["name"])
        domain, _, leaf = config["package"].rpartition(".")
        package_name = leaf or slug
        package_domain = domain or "com.example"
        permissions = [name.rsplit(".", 1)[-1] for name in enabled_permissions(config)]
        permission_line = f"android.permissions = {','.join(permissions)}\n"
        return (
            "[app]\n"
            f"title = {config['name']}\n"
            f"package.name = {package_name}\n"
            f"package.domain = {package_domain}\n"
            "source.dir = .\n"
            "source.include_exts = py,png,jpg,jpeg,kv,atlas,json,ttf,otf,wav,ogg,mp3,webp\n"
            f"version = {config['version']}\n"
            f"requirements = {','.join(requirements)}\n"
            "orientation = portrait\n"
            "fullscreen = 0\n"
            f"{permission_line}"
            "android.api = 34\n"
            "android.minapi = 24\n"
            "android.archs = arm64-v8a, armeabi-v7a\n"
            "android.allow_backup = True\n"
            "android.accept_sdk_license = True\n"
            "\n"
            "[buildozer]\n"
            "log_level = 2\n"
            "warn_on_root = 1\n"
        )

    def _run_command(self, argv, cwd: Path, use_shell: bool) -> int:
        env = os.environ.copy()
        env.update(self._build_env)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            shell=use_shell,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        with self._lock:
            self._proc = proc
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    if self._cancel.is_set():
                        break
                    for piece in raw.rstrip("\n").split("\r"):
                        if piece.strip():
                            self._log(piece)
        finally:
            code = proc.wait()
            with self._lock:
                self._proc = None
        return code

    def _terminate_process(self) -> None:
        with self._lock:
            proc = self._proc
        if not proc:
            return
        config = self._running_cfg or {}
        if config.get("backend") == "buildozer" and config.get("distro"):
            try:
                subprocess.run(
                    ["wsl.exe", "-d", config["distro"], "-e", "pkill", "-INT", "-f", "buildozer"],
                    capture_output=True,
                    timeout=15,
                    creationflags=CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=15,
                    creationflags=CREATE_NO_WINDOW,
                )
            else:
                proc.terminate()
        except (OSError, subprocess.TimeoutExpired):
            pass

    def _find_apk(self, build_dir: Path, config: dict, since: float) -> Path | None:
        roots = [Path(build_dir), Path(config["output"])]
        skip = {".git", "node_modules", "__pycache__", "venv", ".venv", ".dart_tool", ".buildozer"}
        hits: list[Path] = []
        for root in roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip]
                for filename in filenames:
                    if not filename.lower().endswith(".apk"):
                        continue
                    path = Path(dirpath) / filename
                    try:
                        modified = path.stat().st_mtime
                    except OSError:
                        continue
                    if modified >= since - 10:
                        hits.append(path)
        if not hits:
            return None
        if config["mode"] == "release":
            release = [p for p in hits if "release" in str(p).lower() and "unsigned" not in p.name.lower()]
            if release:
                hits = release
        return max(hits, key=lambda p: p.stat().st_mtime)

    def _publish_apk(self, apk: Path, config: dict) -> Path:
        output = Path(config["output"])
        output.mkdir(parents=True, exist_ok=True)
        destination = output / f"{slugify(config['name'])}-{config['version']}.apk"
        if apk.resolve() != destination.resolve():
            shutil.copy2(apk, destination)
            return destination
        return apk

    def _on_closed(self) -> None:
        if self._running:
            self._cancel.set()
            self._terminate_process()
        for directory in self._temp_dirs:
            shutil.rmtree(directory, ignore_errors=True)


def main() -> None:
    if not WEB_INDEX.exists():
        print(f"Не найден интерфейс: {WEB_INDEX}")
        sys.exit(1)

    api = Api()
    window = webview.create_window(
        APP_TITLE,
        url=str(WEB_INDEX),
        js_api=api,
        width=1180,
        height=780,
        min_size=(940, 640),
        background_color="#0a0e13",
        text_select=True,
    )
    api._window = window
    window.events.closed += api._on_closed
    webview.start(debug=os.environ.get("QAPK120_DEBUG") == "1")


if __name__ == "__main__":
    main()
