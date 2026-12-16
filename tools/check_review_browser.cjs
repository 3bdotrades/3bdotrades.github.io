// No network traffic. Serve the local Pages files through Playwright's routing layer.
const { chromium } = require('playwright');
const path = require('node:path');
const assert = require('node:assert/strict');
const site = path.resolve(__dirname,'..');
const example = {
  v:1, '5ers': {n:1,t:'2026-12-15T01:30:00.000Z',by:'tester01',five:{v:4, cap:[5,5],
    acc:{'25':['E:-45.75:2'],'50':['F:315.25:5:0']},cr:40,ready:['50|0'],review:true,missingCash:1,
    j:['2026-11-17 b50 1 80','2026-12-02 p 0 500.25','2026-12-03 h 0 90']}}};
(async()=>{
  const browser = await chromium.launch({headless:true,executablePath:process.env.TEST_CHROME||undefined});
  try{
    for (const width of [1280,390]){
      const page=await browser.newPage({viewport:{width,height:900},serviceWorkers:'block'});
      const errors=[];
      page.on('pageerror', e=>{console.error(e.message);errors.push(e.message);});
      let noData=false;
      await page.route('**/*', async route=>{
        const u=new URL(route.request().url());
        if(route.request().method()!=='GET'){errors.push('Unexpected write');return route.abort();}
        if(u.hostname==='3bdotrades.github.io'){
          const file=u.pathname==='/'?'index.html':u.pathname.slice(1);
          if(!/^(?:index\.html|perps\.html|review\.(?:css|js)|data\/review-[a-z-]+\.json)$/.test(file))return route.abort();
          if(noData && file==='data/review-five.json')return route.fulfill({status:503});
          return route.fulfill({path:path.join(site,file)});
        }
        if(u.pathname.endsWith('/shared.json'))return route.fulfill({json:example,headers:{'Access-Control-Allow-Origin':'*'}});
        return route.fulfill({body:'',headers:{'Access-Control-Allow-Origin':'*'}});
      });
      page.setDefaultTimeout(4500);
      for(const [url,key] of [['/?fleet=5ers','five'],['/perps.html','perps'],['/?fleet=5ers&p=1','five']]){
        await page.goto('https://3bdotrades.github.io'+url);
        const data=require(path.join(site,'data/review-'+key+'.json'));
        const fmt=v=>Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
        const root=page.locator('#review');
        await root.locator('.stats').waitFor();
        const card=root.locator('.stats');
        assert.ok(await card.evaluate(e=>e.firstElementChild.offsetWidth>140),'narrow report card');
        for (const r of [data,data.stress]){
          if (r===data.stress) await root.getByRole('button',{name:'Stress test'}).click();
          const text=await card.innerText();
          for(const v of [r.bootstrap.meanFullPace,r.bootstrap.p99CashPeak,r.bootstrap.meanPace]) assert.ok(text.includes(fmt(v)),text);
          const visible=await root.innerText();
          for(const v of [r.historical.net,r.coin.meanFullPace,r.coin.meanPace,r.coin.minNet,r.coin.maxCashPeak,r.bootstrap.minFullPace]) assert.ok(visible.includes(fmt(v)),String(v));
          assert.equal(await page.locator('a[href*="combined"]').count(),0);
          assert.ok(!(await root.innerText()).match(/NaN|undefined|Infinity/));
          await root.locator('input').press('Home');
          assert.ok((await root.locator('.readout').innerText()).includes(fmt(r.historical.dailyNet[0])));
          for(const s of await root.locator('summary').all())await s.click();
          assert.ok(!(await root.innerText()).match(/NaN|undefined|Infinity/));
          if(key==='perps'){
            const expanded=await root.innerText();
            assert.doesNotMatch(expanded,/tradeify|four firms|48 opening evaluations/i);
            assert.match(expanded,/38 opening evaluations/);
            for(const f of Object.values(data.firms)) assert.ok(expanded.includes(f.name));
            for(const obj of [r.bootstrap,r.coin]){
              for(const v of [obj.p99CashPeak,obj.maxCashPeak,obj.meanNet,obj.minNet,obj.minPace,obj.worst21All])
                assert.ok(visible.includes(fmt(v)),String(v));
            }
            assert.equal(await root.locator('a[download]').count(),2);
          }
          assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+url+' '+width);
        }
        await root.getByRole('button',{name:'Baseline'}).click();
        if(url==='/'+ '?fleet=5ers'){
          const one=page.frameLocator('#pf1'), two=page.frameLocator('#pf2');
          await one.getByText(/Payout eligible/).waitFor();
          assert.equal(await one.locator('#f-net').innerText(),'$420.25');
          assert.equal(await one.locator('#f-paid').innerText(),'$80.00');
          if (process.env.REVIEW_PREVIEW) await one.locator('main').screenshot({path:path.join(process.env.REVIEW_PREVIEW,'profile-'+width+'.png')});
          assert.equal(await one.locator('#t-need').innerText(),'$460.80');
          assert.ok((await one.locator('#skip').innerText()).includes('excluded'));
          assert.ok((await one.locator('#accs').innerText()).includes('45.75'));
          assert.ok((await two.locator('#skip').innerText()).includes('No profile'));
          assert.equal(await one.locator('.stats').count(),0);
        }
        assert.deepEqual(errors,[]);
        await page.evaluate(()=>scrollTo(0,0));
        if(process.env.REVIEW_PREVIEW && !url.includes('&p'))await page.screenshot({path:path.join(process.env.REVIEW_PREVIEW,key+'-'+width+'.png')});
        console.log('PASS',width,url);
      }
      noData=true;
      await page.goto('https://3bdotrades.github.io/?fleet=5ers');
      await page.locator('#review[role=alert]').waitFor();
      assert.equal(await page.locator('#review .number').count(),0);
      await page.close();
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
