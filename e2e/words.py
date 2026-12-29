"""The words on a page as they were written. Headings are put in capitals by the style sheet, and a browser's inner text copies that.
Use: page.locator("#app").evaluate(WRITTEN)"""
WRITTEN = """e => { const s = document.createElement('style'); s.textContent = '* { text-transform: none !important }';
  document.head.append(s); const t = e.innerText; s.remove(); return t; }"""
