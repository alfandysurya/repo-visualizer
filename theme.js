// Runs before the page is drawn, so a saved choice does not flash. Light unless the user chose dark.
{ const root = document.documentElement, key = 'repo-visualizer-theme', dark = () => root.dataset.theme === 'dark';
  try { const saved = localStorage.getItem(key); if (saved) root.dataset.theme = saved; } catch {}
  addEventListener('DOMContentLoaded', () => { const b = document.getElementById('theme'), show = () => b.setAttribute('aria-checked', dark()); show();
    b.onclick = () => { root.dataset.theme = dark() ? 'light' : 'dark'; show(); try { localStorage.setItem(key, root.dataset.theme); } catch {} }; }); }
