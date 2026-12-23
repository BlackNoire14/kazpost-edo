// Обновление счётчика уведомлений без перезагрузки страницы (раз в минуту).
(function () {
  var badge = document.getElementById("bell-count");
  if (!badge) return;
  function refresh() {
    fetch("/api/notifications/unread", { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data) return;
        badge.textContent = data.count;
        badge.hidden = data.count === 0;
      })
      .catch(function () { /* сервер недоступен — попробуем позже */ });
  }
  setInterval(refresh, 60000);
})();
