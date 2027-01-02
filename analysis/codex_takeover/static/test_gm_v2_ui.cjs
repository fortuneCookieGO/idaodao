const {chromium}=require('C:/Users/ADMIN/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const assert=require('node:assert/strict'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1080}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(process.argv[2]);await page.waitForFunction(()=>document.querySelector('#character-title').textContent==='GM验收角色');
  assert.match(await page.locator('#dingli-metric').innerText(),/100 \/ 100/);
  async function postClick(selector){const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/command')&&r.request().method()==='POST'),page.locator(selector).click()]);assert.equal(r.status(),200);return r.request().postDataJSON()}
  async function choose(tid,count,bound){await page.locator('#query').fill(tid);await page.locator('#search').click();await page.waitForFunction(tid=>document.querySelector('#catalog').textContent.includes(tid),tid);await page.locator('#catalog tr').first().click();await page.locator('#count').fill(count);await page.locator('#bound').selectOption(bound)}
  await choose('2220250','12','1');await page.locator('#add-cart').click();
  await choose('2002018','3','0');await page.locator('#add-cart').click();
  const batch=await postClick('#send-batch');assert.deepEqual(batch.command,{action:'grant_batch',items:[{template_id:2220250,count:12,bound:1},{template_id:2002018,count:3,bound:0}]});
  await page.locator('[data-tab="tools"]').click();assert.equal(await page.locator('#currency option').count(),10);
  await page.locator('#currency').selectOption('silver');await page.locator('#amount').fill('7');assert.equal((await postClick('#send-wallet')).command.currency,'silver');
  await page.locator('#currency').selectOption('tiankui');assert.equal((await postClick('#send-wallet')).command.currency,'tiankui');
  for(const id of ['restore-dingli','restore-career','restore-all','resync-skills'])await postClick('#'+id);
  await page.locator('#level-input').fill('150');assert.equal((await postClick('#set-level')).command.level,150);
  await page.waitForFunction(()=>document.querySelector('#level-pending').textContent.includes('150'));
  assert.ok(await page.locator('#set-level').isDisabled());
  await page.screenshot({path:path.join(__dirname,'gm_v2_tools_preview.png'),fullPage:true});
  await page.locator('[data-tab="bag"]').click();assert.equal(await page.locator('#bag-grid .slot').count(),32);await postClick('#sort-bag');
  await page.locator('[data-tab="tools"]').click();await page.locator('#preset-medicine').click();assert.match(await page.locator('#cart-count').innerText(),/2\/20/);
  await page.locator('#roles [data-actor="9000002"]').click();await page.waitForFunction(()=>document.querySelector('#character-title').textContent==='另一个角色');assert.match(await page.locator('#cart-count').innerText(),/0\/20/);
  await page.locator('#roles [data-actor="9000001"]').click();await page.waitForFunction(()=>document.querySelector('#character-title').textContent==='GM验收角色');assert.match(await page.locator('#cart-count').innerText(),/2\/20/);
  await page.locator('#query').fill('2220165');await page.locator('#support').selectOption('gift');await page.locator('#search').click();
  await page.waitForFunction(()=>document.querySelector('#catalog').textContent.includes('2220165')&&document.querySelector('#catalog').textContent.includes('离线等概率'));
  for(const [tid,label] of [['45110005','自选礼包可开'],['45110104','随机礼包可开']]){
   await page.locator('#query').fill(tid);await page.locator('#search').click();
   await page.waitForFunction(([tid,label])=>document.querySelector('#catalog').textContent.includes(tid)&&document.querySelector('#catalog').textContent.includes(label),[tid,label]);
  }
  assert.match(await page.locator('#catalog .badge.good').getAttribute('title'),/保留固定奖励、额外奖励与抽取次数/);
  await page.locator('[data-tab="bag"]').click();
  for(const [actorId,slots,installed] of [['9000050',50,1],['9000352',352,8]]){
   await page.locator(`#roles [data-actor="${actorId}"]`).click();
   await page.waitForFunction(n=>document.querySelectorAll('#bag-grid .slot').length===n,slots);
   assert.equal(await page.locator('#bag-grid .filled').count(),1);
   assert.equal(await page.locator('#special-bag-grid .filled').count(),1);
   assert.equal(await page.locator('#installed-bag-grid .slot').count(),10);
   assert.equal(await page.locator('#installed-bag-grid .filled').count(),installed);
   assert.match(await page.locator('#bag-metric').innerText(),new RegExp(`1\\s*/ ${slots} 格`));
   assert.match(await page.locator('#special-bag-grid').innerText(),/特殊区食物/);
   assert.doesNotMatch(await page.locator('#bag-grid').innerText(),/特殊区食物/);
   assert.match(await page.locator('#bag-layout-info').innerText(),/食物与作物区 1\/300/);
  }
  await page.locator('#roles [data-actor="9000001"]').click();await page.waitForFunction(()=>document.querySelectorAll('#bag-grid .slot').length===32);
  await page.locator('[data-tab="grant"]').click();
  await page.screenshot({path:path.join(__dirname,'gm_v2_grant_preview.png'),fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.setViewportSize({width:760,height:1080});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);console.log('GM v2 browser: original queued tools, distinct gift modes, 32/50/352 ordinary grids, separate special/installed regions and responsive layout passed.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
