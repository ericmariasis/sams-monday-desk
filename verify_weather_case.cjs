// Read-only check of the private Workbench saved mapping. No wizard deployment or changes.
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright');
(async()=>{
  const origin=new URL(process.argv[2]), out=process.argv[3];
  if (!['127.0.0.1','localhost'].includes(origin.hostname)) throw Error('Use the local verifier Workbench.');
  const browser=await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || undefined});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    await page.goto(new URL('/workbench?view=data-integration',origin).href);
    await page.locator('.job-item-name').filter({hasText:'KCXY outdoor humidity'}).click();
    await page.getByRole('heading',{name:'KCXY outdoor humidity'}).waitFor();
    await page.getByText('Holiday.HumidityReading',{exact:true}).waitFor();
    const mappings=page.locator('table.mapping-table');
    for(const [key,target] of [['warehouse','Warehouse'],['stationId','Station'],['observedAtUTC','ObservedAt'],['relativeHumidityPct','RelativeHumidity']]) {
      const row=mappings.locator('tbody tr').filter({has:page.getByText(key,{exact:true})});
      const cells=await row.first().locator('td').allInnerTexts();
      assert.ok(cells.includes(key)&&cells.includes(target), 'Missing mapping '+key+' to '+target);
    }
    await mappings.scrollIntoViewIfNeeded();
    if(out) await page.screenshot({path:path.join(out,'live-workbench-weather-case.png')});
    console.log('Verified the saved KCXY field mapping in the Workbench browser, from CSV columns to the four native properties.');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
