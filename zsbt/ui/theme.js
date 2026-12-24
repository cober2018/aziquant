// 先定主题，避免闪一下：存过的选择优先，否则跟随系统
(function () {
  try { var t = localStorage.getItem('zs-theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch (e) {}
})();
