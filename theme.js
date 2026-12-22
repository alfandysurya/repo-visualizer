// Runs before the page is drawn, so a saved choice does not flash.
{ const root = document.documentElement, key = 'repo-visualizer-theme';
  try { const saved = localStorage.getItem(key); if (saved) root.dataset.theme = saved; } catch {}
  const system = matchMedia('(prefers-color-scheme: dark)'), dark = () => (root.dataset.theme || (system.matches ? 'dark' : 'light')) === 'dark';
  addEventListener('DOMContentLoaded', () => { const b = document.getElementById('theme'), show = () => b.setAttribute('aria-checked', dark()); show();
    system.addEventListener('change', show);
    b.onclick = () => { root.dataset.theme = dark() ? 'light' : 'dark'; show(); try { localStorage.setItem(key, root.dataset.theme); } catch {} }; }); }
