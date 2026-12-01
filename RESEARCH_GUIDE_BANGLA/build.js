// Assemble parts/*.html into build/guide.html and render the PDF with headless Chromium
// (Chromium shapes Bengali conjuncts correctly). Run: node build.js
const fs = require('fs'), path = require('path');
const { chromium } = require('playwright');
(async () => {
  const dir = __dirname;
  const parts = fs.readdirSync(path.join(dir, 'parts')).filter(f => f.endsWith('.html')).sort();
  const html = parts.map(f => fs.readFileSync(path.join(dir, 'parts', f), 'utf8')).join('');
  fs.mkdirSync(path.join(dir, 'build'), { recursive: true });
  const out = path.join(dir, 'build', 'guide.html');
  fs.writeFileSync(out, html);
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.goto('file://' + out, { waitUntil: 'networkidle' });
  await p.evaluate(() => document.fonts.ready);
  await p.pdf({ path: path.join(dir, 'Research_Guide_Bangla.pdf'), format: 'A4', printBackground: true,
    displayHeaderFooter: true, headerTemplate: '<span></span>',
    footerTemplate: '<div style="width:100%;font-size:8px;color:#888;text-align:center;font-family:sans-serif"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: { top: '16mm', bottom: '18mm', left: '16mm', right: '16mm' } });
  await b.close();
  console.log('ok');
})();
