// Run against an isolated Chroma server with CHROMA_SCANNER_SIMULATED=1.
const assert = require('node:assert/strict');
const {readFile} = require('node:fs/promises');
const {chromium} = require('playwright');
const url=process.env.CHROMA_BROWSER_URL || 'http://127.0.0.1:8001';
async function waitText(page, selector, text) {
 await page.waitForFunction(([selector,text])=>document.querySelector(selector)?.textContent.includes(text),[selector,text]);
}
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMA_BROWSER_EXECUTABLE});
 try {
  const page=await browser.newPage({acceptDownloads:true});
  const errors=[],saves=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(r.url().includes('/api/scanner/')&&r.url().endsWith('/save')) saves.push(r.url());});
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: "simulated-td1s" } }));
  await page.goto(url);
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await page.getByRole('button',{name:'Hardware',exact:true}).click();
  await page.getByText('TD1S calibration and reference checks',{exact:true}).click();
  assert.equal(await page.getByRole('link',{name:'AJAX calibration guide'}).getAttribute('href'),'https://ajax-3d.com/td1-td1s-color-calibration-guide/');
  await page.getByRole('button',{name:'Close hardware settings'}).click();
  await page.locator("#settings-close").click();
  await page.getByRole('button',{name:/^Edit slot 1,/}).click();
  const originalHex=await page.getByLabel('Hex color',{exact:true}).inputValue();
  await page.getByRole('button',{name:'Measure filament',exact:true}).click();
  await page.getByLabel('Local spool label').fill('reference browser fixture');
  await page.getByRole('button',{name:'Start capture',exact:true}).click();
  await page.locator('#scanner-review').waitFor({state:'visible'});
  await page.getByText('Reference check',{exact:true}).click();
  await page.getByRole('button',{name:'Check reference',exact:true}).click();
  await page.locator('#reference-results').waitFor({state:'visible'});
  assert.match(await page.locator('#reference-results').textContent(),/Simulation.*stable.*3 readings/);
  assert.match(await page.locator('#reference-status').textContent(),/accuracy/);
  await page.getByLabel('Reference label or source (optional)').fill('Independent reference fixture');
  assert.equal(await page.getByRole('button',{name:'Download check JSON'}).isDisabled(),true);
  await page.getByLabel('Reference hex (optional)').fill('#486989');
  await page.getByLabel('Reference TD in mm (optional)').fill('0');
  await page.getByRole('button',{name:'Check reference',exact:true}).click();
  await waitText(page,'#reference-results','Undefined for a zero reference');
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'Download check JSON'}).click();
  const report=JSON.parse(await readFile(await(await download).path(),'utf8'));
  assert.equal(report.simulated,true);
  assert.equal(report.reference.label,'Independent reference fixture');
  assert.equal(report.reference.td_mm,0);
  assert.equal(report.comparison.td_difference_percent,null);
  assert.equal(report.comparison.lab_provenance,'derived');
  assert.equal(report.samples.length,3);
  let release;
  const gate=new Promise(resolve=>{release=resolve;});
  await page.route('**/reference-check',async route=>{
   const response=await route.fetch();
   await gate;
   await route.fulfill({response});
  });
  await page.getByLabel('Reference TD in mm (optional)').fill('3');
  await page.getByRole('button',{name:'Check reference',exact:true}).click();
  await waitText(page,'#reference-status','Checking captured readings');
  await page.getByLabel('Reference TD in mm (optional)').fill('4');
  release();
  await page.waitForResponse(r=>r.url().endsWith('/reference-check'));
  assert.equal(await page.locator('#reference-results').isVisible(),false);
  assert.equal(await page.getByRole('button',{name:'Download check JSON'}).isDisabled(),true);
  await page.unroute('**/reference-check');
  // A malformed reference must not stop a fresh capture from starting.
  await page.getByLabel('Reference hex (optional)').fill('oops');
  await page.getByRole('button',{name:'Rescan',exact:true}).click();
  await page.locator('#scanner-review').waitFor({state:'visible'});
  assert.equal(await page.getByRole('button',{name:'Download check JSON'}).isDisabled(),true);
  await page.getByRole('button',{name:'Close measurement'}).click();
  assert.equal(await page.getByLabel('Hex color',{exact:true}).inputValue(),originalHex);
  assert.deepEqual(saves,[]);
  assert.deepEqual(errors,[]);
  console.log('Reference-check browser checks passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
