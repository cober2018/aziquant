// 默认启用 Obsidian Slate 深色量化终端主题，支持一键切换清爽浅色主题
(function () {
  var d = 'dark';
  try {
    var saved = localStorage.getItem('zs-theme');
    if (saved === 'light' || saved === 'dark') d = saved;
  } catch (e) {}
  document.documentElement.dataset.theme = d;
})();
