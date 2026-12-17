// SPDX-License-Identifier: AGPL-3.0-or-later
// MedSecurityManager 共通スクリプト（外部通信なし）
document.addEventListener("DOMContentLoaded", function () {
  // CSRF トークンを HTMX のリクエストに付与
  var tok = document.querySelector('meta[name="csrf-token"]');
  document.body.addEventListener("htmx:configRequest", function (e) {
    if (tok) e.detail.headers["X-CSRF-Token"] = tok.content;
  });
  // スマホ用サイドバー
  var btn = document.getElementById("navToggle"), side = document.getElementById("side");
  if (btn && side) {
    btn.addEventListener("click", function (e) { side.classList.toggle("open"); e.stopPropagation(); });
    document.addEventListener("click", function (e) { if (!side.contains(e.target)) side.classList.remove("open"); });
  }
  // 削除などの確認
  document.body.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });
});
