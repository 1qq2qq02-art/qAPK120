(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));

  const BACKEND_HINTS = {
    flet:
      "Соберёт APK через Flet (Flutter). Если Flet не установлен, утилита установит его автоматически. Для сборки нужны Flutter SDK и JDK 17+ — Flet подскажет в журнале.",
    buildozer:
      "Сборка в WSL через Buildozer. Нужны WSL2 + Ubuntu, buildozer, JDK и Android SDK. Лучше всего подходит для приложений на Kivy / KivyMD.",
    custom:
      "Любая команда. Плейсхолдеры: {slug} {name} {org} {version} {dir} {file} {output} {permissions} {permissions_short} {permissions_flags}. Каждая строка — отдельная команда.",
  };

  const PERMISSIONS = [
    { id: "android.permission.INTERNET", label: "Интернет", hint: "Сетевые запросы, API, загрузка данных.", default: true },
    { id: "android.permission.ACCESS_NETWORK_STATE", label: "Состояние сети", hint: "Проверка наличия подключения." },
    { id: "android.permission.CAMERA", label: "Камера", hint: "Фото и видео со встроенной камеры." },
    { id: "android.permission.RECORD_AUDIO", label: "Микрофон", hint: "Запись звука." },
    { id: "android.permission.ACCESS_FINE_LOCATION", label: "Точная геолокация", hint: "GPS и точное местоположение." },
    { id: "android.permission.ACCESS_COARSE_LOCATION", label: "Примерная геолокация", hint: "Приблизительное местоположение." },
    { id: "android.permission.READ_MEDIA_IMAGES", label: "Фото и изображения", hint: "Доступ к галерее (Android 13+)." },
    { id: "android.permission.READ_MEDIA_VIDEO", label: "Видео", hint: "Доступ к видео (Android 13+)." },
    { id: "android.permission.READ_MEDIA_AUDIO", label: "Аудиофайлы", hint: "Доступ к музыке и звукам (Android 13+)." },
    { id: "android.permission.READ_EXTERNAL_STORAGE", label: "Чтение файлов", hint: "Старое хранилище (Android 12 и ниже)." },
    { id: "android.permission.WRITE_EXTERNAL_STORAGE", label: "Запись файлов", hint: "Старое хранилище (Android 12 и ниже)." },
    { id: "android.permission.POST_NOTIFICATIONS", label: "Уведомления", hint: "Показ push-уведомлений." },
    { id: "android.permission.VIBRATE", label: "Вибрация", hint: "Вибрация устройства." },
    { id: "android.permission.WAKE_LOCK", label: "Не давать экрану спать", hint: "Удержание экрана включённым." },
    { id: "android.permission.BLUETOOTH_CONNECT", label: "Bluetooth", hint: "Подключение к Bluetooth-устройствам." },
    { id: "android.permission.FOREGROUND_SERVICE", label: "Фоновый сервис", hint: "Длительная работа в фоне." },
  ];

  const state = {
    config: {},
    env: null,
    running: false,
    startedAt: 0,
    timer: null,
    logLines: [],
    apkPath: null,
    sourceType: "file",
    booted: false,
    bound: false,
    probing: false,
    installThenBuild: false,
  };

  let saveTimer = null;
  let toastTimer = null;

  /* ------------------------------------------------------------- helpers */

  function val(id) {
    const element = document.getElementById(id);
    return element ? element.value.trim() : "";
  }

  function api(name, ...args) {
    if (!window.pywebview || !window.pywebview.api) {
      return Promise.reject(new Error("Мост pywebview ещё не готов"));
    }
    return window.pywebview.api[name](...args);
  }

  function plural(count, one, few, many) {
    const mod10 = count % 10;
    const mod100 = count % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return few;
    return many;
  }

  function formatSize(bytes) {
    const size = Number(bytes) || 0;
    if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} МБ`;
    if (size >= 1024) return `${Math.round(size / 1024)} КБ`;
    return `${size} Б`;
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function nowTime() {
    const date = new Date();
    return [date.getHours(), date.getMinutes(), date.getSeconds()]
      .map((part) => String(part).padStart(2, "0"))
      .join(":");
  }

  function toast(text, isError) {
    const element = $("#toast");
    if (!element) return;
    element.textContent = text;
    element.classList.toggle("error", Boolean(isError));
    element.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => element.classList.remove("show"), 3400);
  }

  /* --------------------------------------------------------------- config */

  function renderPermissions() {
    const container = $("#permissions");
    if (!container || container.childElementCount) return;
    PERMISSIONS.forEach((permission) => {
      const label = document.createElement("label");
      label.className = "check perm";
      label.title = permission.hint || permission.id;
      const input = document.createElement("input");
      input.type = "checkbox";
      input.dataset.permission = permission.id;
      input.checked = Boolean(permission.default);
      const body = document.createElement("span");
      body.className = "perm-body";
      const name = document.createElement("span");
      name.className = "perm-name";
      name.textContent = permission.label;
      const code = document.createElement("span");
      code.className = "perm-id";
      code.textContent = permission.id.split(".").pop();
      body.append(name, code);
      label.append(input, body);
      container.appendChild(label);
    });
  }

  function collectPermissions() {
    const base =
      state.config.permissions && typeof state.config.permissions === "object"
        ? state.config.permissions
        : {};
    const result = { ...base };
    $$("#permissions input[data-permission]").forEach((input) => {
      result[input.dataset.permission] = input.checked;
    });
    return result;
  }

  function applyPermissions(permissions) {
    const map = permissions && typeof permissions === "object" ? permissions : {};
    $$("#permissions input[data-permission]").forEach((input) => {
      const id = input.dataset.permission;
      if (Object.prototype.hasOwnProperty.call(map, id)) {
        input.checked = Boolean(map[id]);
        return;
      }
      const spec = PERMISSIONS.find((permission) => permission.id === id);
      input.checked = Boolean(spec && spec.default);
    });
  }

  function collect() {
    return {
      source: val("source"),
      source_type: state.sourceType,
      output: val("output"),
      name: val("name"),
      package: val("package"),
      version: val("version"),
      backend: val("backend"),
      distro: val("distro"),
      mode: val("mode"),
      custom_cmd: $("#custom_cmd").value.trim(),
      extra_args: val("extra_args"),
      permissions: collectPermissions(),
      open_after: $("#open_after").checked,
      autoscroll: $("#autoscroll").checked,
    };
  }

  function scheduleSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      api("save_config", collect()).catch(() => {});
    }, 450);
  }

  function applyConfig(config) {
    $("#source").value = config.source || "";
    $("#output").value = config.output || "";
    $("#name").value = config.name || "";
    $("#package").value = config.package || "";
    $("#version").value = config.version || "";
    $("#backend").value = config.backend || "flet";
    $("#mode").value = config.mode === "release" ? "release" : "debug";
    $("#custom_cmd").value = config.custom_cmd || "";
    $("#extra_args").value = config.extra_args || "";
    renderPermissions();
    applyPermissions(config.permissions);
    $("#open_after").checked = Boolean(config.open_after);
    $("#autoscroll").checked = config.autoscroll !== false;
    setSourceType(config.source_type === "folder" ? "folder" : "file");
  }

  function setSourceType(type) {
    state.sourceType = type === "folder" ? "folder" : "file";
    $$("#source-type button").forEach((button) => {
      button.classList.toggle("active", button.dataset.type === state.sourceType);
    });
    const source = $("#source");
    source.placeholder =
      state.sourceType === "folder" ? "C:\\project" : "C:\\project\\main.py";
    $("#source-hint").textContent =
      state.sourceType === "folder"
        ? "Вся папка проекта: main.py, ассеты, requirements.txt."
        : "Один файл: в сборку попадут main.py, остальные .py из папки и assets/static/images.";
  }

  function applyBackendUI() {
    const backend = val("backend");
    $("#distro-row").hidden = backend !== "buildozer";
    $("#custom-row").hidden = backend !== "custom";
    $("#mode").closest(".field").hidden = backend !== "buildozer";
    $("#extra_args").closest(".field").hidden = backend !== "flet";
    $("#backend-hint").textContent = BACKEND_HINTS[backend] || "";
    $("#backend-badge").textContent =
      backend === "flet" ? "Flet" : backend === "buildozer" ? "Buildozer" : "Custom";
    if (backend === "buildozer") probeBuildozer();
  }

  /* ---------------------------------------------------------------- tools */

  function addChip(text) {
    const element = document.createElement("span");
    element.className = "chip";
    element.textContent = text;
    $("#env-chips").appendChild(element);
  }

  function renderEnv(env) {
    const container = $("#env-chips");
    container.innerHTML = "";
    if (!env) return;
    if (env.os) addChip(env.os);
    if (env.python) addChip(`Python ${env.python}`);
  }

  function setTool(name, ok, detail) {
    const row = document.querySelector(`.tool[data-tool="${name}"]`);
    if (!row) return;
    row.classList.remove("ok", "bad", "pending");
    if (ok === true) row.classList.add("ok");
    else if (ok === false) row.classList.add("bad");
    else row.classList.add("pending");
    const detailNode = row.querySelector(".tool-detail");
    if (detailNode) detailNode.textContent = detail || "—";
    if (detailNode) detailNode.title = detail || "";
  }

  function populateDistros(distros, selected) {
    const select = $("#distro");
    select.innerHTML = "";
    const list = Array.isArray(distros) ? distros : [];
    if (!list.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "WSL не найден";
      select.appendChild(option);
      select.disabled = true;
      return;
    }
    select.disabled = false;
    list.forEach((distro) => {
      const option = document.createElement("option");
      option.value = distro;
      option.textContent = distro;
      select.appendChild(option);
    });
    if (selected && list.includes(selected)) select.value = selected;
  }

  function renderTools(env, selectedDistro) {
    const tools = (env && env.tools) || {};
    const flet = tools.flet || {};
    const java = tools.java || {};
    const wsl = tools.wsl || {};
    setTool("flet", Boolean(flet.ok), flet.detail);
    const installButton = $("#install-flet");
    if (installButton) installButton.hidden = Boolean(flet.ok);
    setTool("java", Boolean(java.ok), java.detail);
    setTool("wsl", Boolean(wsl.ok), wsl.detail);
    if (!wsl.ok) {
      setTool("buildozer", false, "нужен WSL");
    } else {
      setTool("buildozer", null, "нажмите «проверить»");
    }
    populateDistros(wsl.distros || [], selectedDistro);
  }

  async function probeBuildozer(force) {
    if (state.probing) return;
    if (!state.env || !state.env.tools || !state.env.tools.wsl || !state.env.tools.wsl.ok) {
      setTool("buildozer", false, "нужен WSL");
      return;
    }
    state.probing = true;
    setTool("buildozer", null, "проверка…");
    try {
      const result = await api("probe_buildozer", val("distro"));
      setTool("buildozer", Boolean(result.ok), result.detail || (result.ok ? "готов" : "не найден"));
    } catch (error) {
      setTool("buildozer", false, "ошибка проверки");
    } finally {
      state.probing = false;
    }
  }

  async function refreshTools() {
    const button = $("#refresh-tools");
    button.disabled = true;
    try {
      const env = await api("refresh_env");
      state.env = env;
      renderEnv(env);
      renderTools(env, $("#distro").value || state.config.distro);
      if (val("backend") === "buildozer") await probeBuildozer(true);
      toast("Окружение проверено");
    } catch (error) {
      toast("Не удалось проверить окружение", true);
    } finally {
      button.disabled = false;
    }
  }

  /* ------------------------------------------------------------------ log */

  function addLog(text, kind, timestamp) {
    const log = $("#log");
    if (!log) return;
    const empty = $("#log-empty");
    if (empty) empty.hidden = true;

    const line = document.createElement("div");
    line.className = `log-line l-${kind || "info"}`;

    const ts = document.createElement("span");
    ts.className = "ts";
    ts.textContent = timestamp || nowTime();

    const body = document.createElement("span");
    body.className = "txt";
    body.textContent = text;

    line.append(ts, body);
    log.appendChild(line);

    state.logLines.push(text);
    const limit = 6000;
    while (state.logLines.length > limit) {
      state.logLines.shift();
      const first = log.querySelector(".log-line");
      if (first) first.remove();
    }

    const count = state.logLines.length;
    $("#log-count").textContent = `${count} ${plural(count, "строка", "строки", "строк")}`;

    if ($("#autoscroll").checked) log.scrollTop = log.scrollHeight;
  }

  function clearLog() {
    const log = $("#log");
    log.querySelectorAll(".log-line").forEach((node) => node.remove());
    state.logLines = [];
    const empty = $("#log-empty");
    if (empty) empty.hidden = false;
    $("#log-count").textContent = "0 строк";
  }

  async function copyLog() {
    const text = state.logLines.join("\n");
    if (!text) {
      toast("Журнал пуст");
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      toast("Журнал скопирован");
    } catch (error) {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        toast("Журнал скопирован");
      } catch (inner) {
        toast("Не удалось скопировать", true);
      }
      area.remove();
    }
  }

  /* --------------------------------------------------------------- status */

  function setStatus(name, text) {
    const status = $("#status");
    status.dataset.state = name;
    $("#status-text").textContent = text || "Готов";
  }

  function setFoot(text) {
    const foot = $("#foot-text");
    if (foot) foot.textContent = text || "Готов к работе";
  }

  function updateElapsed() {
    if (!state.startedAt) return;
    const seconds = (Date.now() - state.startedAt) / 1000;
    $("#elapsed").textContent = formatDuration(seconds);
  }

  function setRunning(running) {
    state.running = running;
    $("#build").disabled = running;
    $("#cancel").disabled = !running;
    $("#install-flet").disabled = running;
    $("#console").classList.toggle("busy", running);
    if (running) {
      state.startedAt = Date.now();
      $("#elapsed").hidden = false;
      updateElapsed();
      clearInterval(state.timer);
      state.timer = setInterval(updateElapsed, 500);
      setStatus("running", "Сборка…");
      setFoot("Идёт сборка…");
    } else {
      clearInterval(state.timer);
      state.timer = null;
    }
  }

  function clearResult() {
    state.apkPath = null;
    $("#result").hidden = true;
  }

  function onStatus(data) {
    if (!data) return;
    if (data.state === "running") {
      setStatus("running", data.text || "Сборка…");
      setFoot(data.text || "Идёт сборка…");
      return;
    }
    if (data.state === "cancelling") {
      setStatus("cancelling", data.text || "Остановка…");
      setFoot(data.text || "Остановка…");
      return;
    }
    setRunning(false);
    if (typeof data.elapsed === "number") {
      $("#elapsed").textContent = formatDuration(data.elapsed);
    }
    if (data.state === "success") {
      setStatus("success", data.text || "Готово");
      setFoot(data.text || "Сборка завершена");
    } else if (data.state === "error") {
      setStatus("error", data.text || "Ошибка");
      setFoot(data.text || "Ошибка сборки");
    } else if (data.state === "cancelled") {
      setStatus("cancelled", data.text || "Отменено");
      setFoot("Сборка отменена");
    }
  }

  function onApk(data) {
    if (!data) return;
    state.apkPath = data.path;
    $("#result").hidden = false;
    $("#result-name").textContent = data.name || "app.apk";
    $("#result-meta").textContent = `${formatSize(data.size)} · ${data.path}`;
    $("#result-meta").title = data.path || "";
    setFoot(`APK: ${data.path}`);
  }

  function onInstall(data) {
    if (!data) return;
    if (data.state === "running") {
      setStatus("running", data.text || "Установка Flet…");
      setFoot(data.text || "Установка Flet…");
      return;
    }
    setRunning(false);
    if (data.state === "success") {
      if (data.env) {
        state.env = data.env;
        renderEnv(data.env);
        renderTools(data.env, val("distro") || state.config.distro);
      }
      setStatus("success", data.text || "Flet установлен");
      setFoot("Flet установлен");
      addLog("Flet установлен — можно собирать APK.", "ok");
      toast("Flet установлен");
      const proceed = state.installThenBuild;
      state.installThenBuild = false;
      if (proceed) setTimeout(startBuild, 400);
    } else if (data.state === "error") {
      state.installThenBuild = false;
      setStatus("error", data.text || "Ошибка установки");
      setFoot("Не удалось установить Flet");
      toast(data.text || "Не удалось установить Flet", true);
    } else if (data.state === "cancelled") {
      state.installThenBuild = false;
      setStatus("cancelled", data.text || "Установка отменена");
      setFoot("Установка отменена");
    }
  }

  /* --------------------------------------------------------------- actions */

  async function startBuild() {
    if (state.running) return;
    const config = collect();
    if (!config.source) {
      toast("Сначала выберите Python-файл или папку", true);
      $("#source").focus();
      return;
    }
    if (
      config.backend === "flet" &&
      state.env &&
      state.env.tools &&
      state.env.tools.flet &&
      state.env.tools.flet.ok === false
    ) {
      installFlet(true);
      return;
    }
    clearResult();
    setRunning(true);
    if (state.logLines.length) addLog("────────────────────────────", "info");
    addLog("Запуск сборки…", "cmd");
    try {
      const result = await api("start_build", config);
      if (!result.ok) {
        setRunning(false);
        setStatus("error", "Ошибка");
        addLog(result.error || "Не удалось начать сборку", "err");
        toast(result.error || "Не удалось начать сборку", true);
      } else {
        api("save_config", config).catch(() => {});
      }
    } catch (error) {
      setRunning(false);
      setStatus("error", "Ошибка");
      addLog(String((error && error.message) || error), "err");
      toast("Не удалось запустить сборку", true);
    }
  }

  async function cancelBuild() {
    try {
      const result = await api("cancel_build");
      if (!result.ok) toast(result.error || "Нет активной задачи", true);
    } catch (error) {
      toast("Не удалось отменить задачу", true);
    }
  }

  async function installFlet(thenBuild) {
    if (state.running) return;
    state.installThenBuild = Boolean(thenBuild);
    clearResult();
    setRunning(true);
    setStatus("running", "Установка Flet…");
    setFoot("Установка Flet через pip…");
    addLog("Устанавливаю Flet через pip…", "cmd");
    try {
      const result = await api("install_flet");
      if (!result.ok) {
        state.installThenBuild = false;
        setRunning(false);
        setStatus("error", "Ошибка установки");
        setFoot("Не удалось установить Flet");
        addLog(result.error || "Не удалось установить Flet", "err");
        toast(result.error || "Не удалось установить Flet", true);
      }
    } catch (error) {
      state.installThenBuild = false;
      setRunning(false);
      setStatus("error", "Ошибка установки");
      addLog(String((error && error.message) || error), "err");
      toast("Не удалось установить Flet", true);
    }
  }

  async function browseSource() {
    try {
      const path = await api("pick_source", state.sourceType);
      if (path) {
        $("#source").value = path;
        scheduleSave();
      }
    } catch (error) {
      toast("Не удалось открыть диалог", true);
    }
  }

  async function browseOutput() {
    try {
      const path = await api("pick_output");
      if (path) {
        $("#output").value = path;
        scheduleSave();
      }
    } catch (error) {
      toast("Не удалось открыть диалог", true);
    }
  }

  async function openOutput() {
    const path = val("output");
    if (!path) {
      toast("Папка для APK не задана", true);
      return;
    }
    try {
      const result = await api("open_path", path);
      if (!result.ok) toast(result.error || "Не удалось открыть папку", true);
    } catch (error) {
      toast("Не удалось открыть папку", true);
    }
  }

  async function revealApk() {
    if (!state.apkPath) {
      toast("APK ещё не собран", true);
      return;
    }
    try {
      const result = await api("open_path", state.apkPath);
      if (!result.ok) toast(result.error || "Не удалось открыть APK", true);
    } catch (error) {
      toast("Не удалось открыть APK", true);
    }
  }

  /* ----------------------------------------------------------------- bind */

  function bind() {
    if (state.bound) return;
    state.bound = true;

    renderPermissions();
    const setAllPermissions = (checked) => {
      $$("#permissions input[data-permission]").forEach((input) => {
        input.checked = checked;
      });
      scheduleSave();
    };
    $("#perm-all").addEventListener("click", () => setAllPermissions(true));
    $("#perm-none").addEventListener("click", () => setAllPermissions(false));

    $$("#source-type button").forEach((button) => {
      button.addEventListener("click", () => {
        setSourceType(button.dataset.type);
        scheduleSave();
      });
    });

    $("#browse-source").addEventListener("click", browseSource);
    $("#browse-output").addEventListener("click", browseOutput);
    $("#open-output").addEventListener("click", openOutput);
    $("#reveal-apk").addEventListener("click", revealApk);
    $("#build").addEventListener("click", startBuild);
    $("#cancel").addEventListener("click", cancelBuild);
    $("#install-flet").addEventListener("click", () => installFlet(false));
    $("#copy-log").addEventListener("click", copyLog);
    $("#clear-log").addEventListener("click", clearLog);
    $("#refresh-tools").addEventListener("click", refreshTools);

    $("#backend").addEventListener("change", () => {
      applyBackendUI();
      scheduleSave();
    });

    $("#distro").addEventListener("change", () => {
      scheduleSave();
      if (val("backend") === "buildozer") probeBuildozer();
    });

    $("#form").addEventListener("input", scheduleSave);
    $("#form").addEventListener("change", scheduleSave);

    $("#autoscroll").addEventListener("change", () => {
      if ($("#autoscroll").checked) {
        const log = $("#log");
        log.scrollTop = log.scrollHeight;
      }
    });

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        startBuild();
      }
    });
  }

  /* ----------------------------------------------------------------- boot */

  function waitForBridge() {
    return new Promise((resolve) => {
      if (window.pywebview && window.pywebview.api) {
        resolve(true);
        return;
      }
      let tries = 0;
      const timer = setInterval(() => {
        if (window.pywebview && window.pywebview.api) {
          clearInterval(timer);
          resolve(true);
        } else if (++tries > 200) {
          clearInterval(timer);
          resolve(false);
        }
      }, 50);
    });
  }

  async function boot() {
    if (state.booted) return;
    state.booted = true;
    try {
      const response = await api("boot");
      state.config = response.config || {};
      state.env = response.env || {};
      applyConfig(state.config);
      renderEnv(state.env);
      renderTools(state.env, state.config.distro);
      applyBackendUI();
    } catch (error) {
      addLog(`Ошибка инициализации: ${(error && error.message) || error}`, "err");
      toast("Не удалось подключиться к Python", true);
    }
  }

  window.qAPK120 = {
    _event(event) {
      const payload = event || {};
      const data = payload.data;
      switch (payload.event) {
        case "log":
          if (data) addLog(data.t, data.k, data.ts);
          break;
        case "status":
          onStatus(data);
          break;
        case "apk":
          onApk(data);
          break;
        case "install":
          onInstall(data);
          break;
        case "done":
          setRunning(false);
          break;
        default:
          break;
      }
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    bind();
    waitForBridge().then((ready) => {
      if (ready) boot();
      else addLog("pywebview не инициализировался", "err");
    });
  });

  window.addEventListener("pywebviewready", () => {
    if (!state.booted) boot();
  });
})();
