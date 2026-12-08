// Builds docs/UNILAG-Attendance-User-Guide.pdf from guide.html (needs Playwright + Chromium).
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto('file://' + path.join(__dirname, 'guide.html'), { waitUntil: 'networkidle' });
  await page.pdf({
    path: path.join(__dirname, '..', 'UNILAG-Attendance-User-Guide.pdf'),
    format: 'A4', printBackground: true, displayHeaderFooter: true,
    headerTemplate: '<div></div>',
    footerTemplate: '<div style="width:100%;font-size:8px;color:#6b7280;padding:0 16mm;display:flex;justify-content:space-between;font-family:Inter,Arial"><span>UNILAG Attendance System · User guide</span><span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>',
    margin: { top: '16mm', bottom: '18mm', left: '16mm', right: '16mm' },
  });
  await browser.close();
  console.log('PDF written');
})();
