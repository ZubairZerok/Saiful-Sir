// Builds the Bangla stress-test report PDF into PAPER_1_FINAL/docs/. Run: node build_stress.js
const fs = require('fs'), path = require('path');
const { chromium } = require('playwright');
(async () => {
  const dir = __dirname;
  const parts = fs.readdirSync(path.join(dir, 'stress_parts')).filter(f => f.endsWith('.html')).sort();
  const html = parts.map(f => fs.readFileSync(path.join(dir, 'stress_parts', f), 'utf8')).join('');
  fs.mkdirSync(path.join(dir, 'build'), { recursive: true });
  const out = path.join(dir, 'build', 'stress.html');
  fs.writeFileSync(out, html);
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file://' + out, { waitUntil: 'networkidle' }); await p.evaluate(() => document.fonts.ready);
  await p.pdf({ path: path.join(dir, '..', 'PAPER_1_FINAL', 'docs', 'STRESS_TEST_REPORT_BANGLA.pdf'), format: 'A4', printBackground: true,
    displayHeaderFooter: true, headerTemplate: '<span></span>',
    footerTemplate: '<div style="width:100%;font-size:8px;color:#888;text-align:center;font-family:sans-serif"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: { top: '16mm', bottom: '18mm', left: '15mm', right: '15mm' } });
  await b.close(); console.log('ok');
})();
