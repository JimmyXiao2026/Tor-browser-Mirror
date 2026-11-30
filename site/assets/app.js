/* 平台识别、复制校验值、快捷跳转 —— 全部可选，JS 关掉页面照样能下载 */

(function () {
  "use strict";

  var OS_LABEL = { windows: "Windows", macos: "macOS", linux: "Linux", android: "Android" };

  function detect() {
    var ua = navigator.userAgent || "";
    var arch = /arm64|aarch64/i.test(ua) || /Apple Silicon/i.test(ua) ? "aarch64" : "x86_64";
    if (/Android/i.test(ua)) {
      if (/armv7|arm32|ARM;/i.test(ua) || /Android [0-9.]+; (?!.*arm64)/i.test(ua)) arch = "armv7";
      return { os: "android", arch: /armv7|arm32/i.test(ua) ? "armv7" : "aarch64" };
    }
    if (/Windows NT/i.test(ua)) {
      return { os: "windows", arch: /WOW64|Win64|x64/i.test(ua) ? "x86_64" : "i686" };
    }
    if (/Mac OS X|Macintosh/i.test(ua)) return { os: "macos", arch: "universal" };
    if (/Linux|X11/i.test(ua)) return { os: "linux", arch: arch };
    return null;
  }

  function cards() {
    return Array.prototype.slice.call(document.querySelectorAll(".card"));
  }

  function pick(os, arch) {
    var matched = null;
    cards().forEach(function (card) {
      var isOs = card.dataset.os === os;
      var prefer = card.dataset.arch === arch;
      card.classList.toggle("is-recommended", isOs && prefer);
      if (isOs && prefer) matched = card;
    });
    // 没完全匹配（比如 Linux arm64 但只有 x86_64）就退回同 OS 的第一个
    if (!matched) {
      var sameOs = cards().filter(function (c) { return c.dataset.os === os; });
      sameOs.forEach(function (c, i) { c.classList.toggle("is-recommended", i === 0); });
      matched = sameOs[0];
    }
    return matched;
  }

  // 自动推荐
  var guess = detect();
  var hint = document.getElementById("pick-hint");
  if (guess) {
    var card = pick(guess.os, guess.arch);
    var chip = document.querySelector('.chip[data-target="' + guess.os + '"]');
    if (chip) chip.setAttribute("aria-pressed", "true");
    if (hint && card) {
      hint.textContent = "已按你的系统高亮 " + OS_LABEL[guess.os] + " · " + (card.dataset.arch || "");
    }
  }

  // 手动切换
  Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (chip) {
    chip.addEventListener("click", function () {
      Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (other) {
        other.setAttribute("aria-pressed", other === chip ? "true" : "false");
      });
      var os = chip.dataset.target;
      var arch = guess && guess.os === os ? guess.arch : "x86_64";
      var target = pick(os, arch);
      if (hint) hint.textContent = "正在看 " + OS_LABEL[os] + " 的安装包";
      if (target) {
        document.getElementById("downloads").scrollIntoView({ block: "start" });
      }
    });
  });

  var jump = document.getElementById("jump-downloads");
  if (jump && guess) {
    var recommended = document.querySelector(".card.is-recommended .btn");
    if (recommended) jump.setAttribute("href", recommended.getAttribute("href"));
    jump.textContent = "下载 " + OS_LABEL[guess.os] + " 版";
  }

  // 复制哈希
  Array.prototype.forEach.call(document.querySelectorAll("[data-copy]"), function (button) {
    button.addEventListener("click", function () {
      var value = button.getAttribute("data-copy");
      var done = function () {
        var old = button.textContent;
        button.textContent = "已复制";
        button.classList.add("done");
        setTimeout(function () {
          button.textContent = old;
          button.classList.remove("done");
        }, 1600);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(value).then(done, fallback);
      } else {
        fallback();
      }
      function fallback() {
        var area = document.createElement("textarea");
        area.value = value;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        try { document.execCommand("copy"); done(); } catch (e) { /* 忽略 */ }
        document.body.removeChild(area);
      }
    });
  });
  // Star / Fork 数量：匿名调 GitHub API，被限流或断网就保持占位符，不影响其它功能
  function setCount(kind, value) {
    if (typeof value !== "number") return;
    var text = value >= 1000 ? (value / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(value);
    Array.prototype.forEach.call(document.querySelectorAll('[data-count="' + kind + '"]'), function (el) {
      el.textContent = text;
      el.hidden = false;
      var row = el.closest ? el.closest(".support-count") : null;
      if (row) row.hidden = false;
    });
  }

  var statsHost = document.querySelector("[data-repo]");
  var bakedStats = window.__STATS || {};

  if (statsHost && typeof bakedStats.stars === "number") {
    // 构建时已经查好，直接用，省一次请求
    setCount("stars", bakedStats.stars);
    setCount("forks", bakedStats.forks);
  } else if (statsHost && window.fetch) {
    fetch("https://api.github.com/repos/" + statsHost.getAttribute("data-repo"), {
      headers: { Accept: "application/vnd.github+json" }
    })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (info) {
        if (!info) return;
        setCount("stars", info.stargazers_count);
        setCount("forks", info.forks_count);
      })
      .catch(function () { /* 忽略：只是少了数字 */ });
  }
})();
