// Offline browser check. Run with node verify_golden_callback.cjs demo/Golden-Oven.html ./output/callback
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs/promises');
const {pathToFileURL} = require('node:url');

async function main(){
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || undefined});
  const out = path.resolve(process.argv[3] || 'output/callback');
  const url = pathToFileURL(path.resolve(process.argv[2] || 'demo/Golden-Oven.html'));
  await fs.mkdir(out,{recursive:true});
  try {
    for(const width of [390,1280,320]){
      const context=await browser.newContext({viewport:{width,height:844},offline:true,reducedMotion:'reduce',locale:'en-US'});
      const page=await context.newPage(), errors=[];
      page.on('pageerror',e=>errors.push(e.message));
      page.setDefaultTimeout(20000);
      await page.goto(url.href);
      const el=s=>page.locator(s);
      const fit=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Horizontal overflow at '+width);
      for(const predict of [15,14]){
        await el('[data-vote="'+(predict===15?13:12)+'"]').press('Enter');
        assert.equal(await el('#callbackQuestion').isVisible(),false);
        if(predict===15){
          await el('#proposed').fill('14');
          await el('#proposed').press('Enter');
        }else await el('#reveal').press('Enter');
        await el('#callbackQuestion').waitFor();
        assert.match(await el('#callbackQuestion').innerText(),/Would you take 15/);
        assert.equal(await el('#callbackResult').isVisible(),false);
        assert.equal(await el('#requestScript').isVisible(),false);
        assert.equal(await el('#minimumAdvice').isVisible(),false);
        assert.equal(await el('#callbackTable tbody tr').count(),0);
        await fit();
        if(predict===15)await el('#callbackQuestion').screenshot({path:path.join(out,width+'-choose.png')});
        await el(predict===15?'#take15':'#keep14').press('Enter');
        await el('#verdict').waitFor();
        assert.equal(await el('#verdict:focus').count(),1);
        assert.match(await el('#prediction').innerText(),new RegExp('chose '+predict,'i'));
        const compare=el('#callbackTable');
        for(const [key,a,b] of [['7bf2','Ready','Ready'],['1a39','Ready','Short'],['4408','Short','Ready'],['a534','Short','Ready'],['All stores','154/200','155/200']]){
          assert.deepEqual(await compare.locator('tr').filter({hasText:key}).locator('td').allTextContents(),[a,b]);
        }
        assert.match(await el('#proof14').innerText(),/431.*only 14.*153.*Lakeview/);
        assert.equal(await el('#requestScript').isVisible(),true);
        assert.match(await el('#save').getAttribute('href'),/^blob:/);
        await fit();
        if(predict===15)await el('#callbackResult').screenshot({path:path.join(out,width+'-result.png')});
        await el('#reset').press('Enter');
        assert.equal(await el('#solution').isVisible(),false);
        assert.equal(await el('#callbackTable tbody tr').count(),0);
        assert.equal(await el('#save').getAttribute('href'),null);
      }
      assert.deepEqual(errors,[]);
      await context.close();
      console.log('PASS',width,'px · keyboard, submitted and revealed quantities, both answers, 4 dated rows, 154/155, PDF link, reset');
    }
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
