// Небольшие улучшения интерфейса. Без внешних библиотек.
(function () {
  // 1. Строки таблиц целиком кликабельны (data-href)
  document.addEventListener("click", function (e) {
    var row = e.target.closest("tr[data-href]");
    if (!row || e.target.closest("a, button, input, select, textarea, form")) return;
    window.location = row.getAttribute("data-href");
  });

  // 2. Сообщения об успехе исчезают сами через 6 секунд
  setTimeout(function () {
    document.querySelectorAll(".flash-success, .flash-info").forEach(function (el) {
      el.style.transition = "opacity .4s"; el.style.opacity = "0";
      setTimeout(function () { el.remove(); }, 400);
    });
  }, 6000);

  // 3. Демо-учётные записи на странице входа: клик подставляет логин
  document.querySelectorAll("[data-demo-login]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var u = document.getElementById("username"), p = document.getElementById("password");
      if (u) u.value = btn.getAttribute("data-demo-login");
      if (p) { p.value = btn.getAttribute("data-demo-pw") || ""; p.focus(); }
    });
  });

  // 4. Счётчик уведомлений обновляется без перезагрузки (раз в минуту)
  var badge = document.getElementById("bell-count");
  if (badge) {
    setInterval(function () {
      fetch("/api/notifications/unread", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data) return;
          badge.textContent = data.count;
          badge.hidden = data.count === 0;
        })
        .catch(function () { /* сервер недоступен — попробуем позже */ });
    }, 60000);
  }
})();
