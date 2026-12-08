// Synthetic browser fixture only. Every browser request stays on loopback.
import assert from 'node:assert/strict';
import {access, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';
import {restrictBrowserNetwork, closeRestrictedBrowserContext} from './browser_network_guard.mjs';

let input = '';
for await (const part of process.stdin) input += part;
const {base, child, material, analysis, screens} = JSON.parse(input);
const origin = new URL(base);
assert.ok(origin.protocol === 'http:' && origin.hostname === '127.0.0.1' && origin.port);
assert.ok([child, material, analysis].every(id => /^[a-f0-9]{32}$/.test(id)));
const browser = await chromium.launch({headless:true, executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
const ctx = await browser.newContext({viewport:{width:390,height:844},serviceWorkers:'block'});
let page, phase='setup', submits=0;
try {
  await restrictBrowserNetwork(ctx,base);
  page=await ctx.newPage();
  const endpoint='/api/children/'+child+'/tutor/questions';
  const submitted=r=>new URL(r.url()).pathname===endpoint && r.method()==='POST';
  page.on('request',r=>{if(submitted(r)) submits++;});
  const button=name=>page.getByRole('button',{name,exact:true});
  async function open(path,ready) {
    await page.goto(base+path,{waitUntil:'domcontentloaded'});
    await page.waitForSelector('flutter-view');
    for(let i=0;i<60 && !(await ready.count());i++) {
      await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(node=>node.click()));
      await page.waitForTimeout(100);
    }
    await ready.waitFor({state:'visible',timeout:20000});
  }
  async function reveal(locator) {
    for(let i=0;i<35;i++) {
      const box=await locator.count()?await locator.boundingBox().catch(()=>null):null;
      if(box && box.y>=0 && box.y+box.height<844) return box;
      await page.mouse.move(350,620);
      await page.mouse.wheel(0,box&&box.y<0?-280:280);
      await page.waitForTimeout(120);
    }
    throw new Error('Control not visible: '+locator.toString());
  }
  async function tap(locator) {
    const b=await reveal(locator);
    await page.mouse.click(b.x+b.width/2,b.y+b.height/2);
    await page.waitForTimeout(250);
  }
  async function type(name,value) {
    const field=page.getByLabel(name,{exact:true});
    await tap(field);
    await page.keyboard.insertText(value);
    assert.equal(await field.inputValue(),value);
  }
  phase='login';
  await open('/login',button('Anmelden'));
  await type('E-Mail oder Benutzername','test-child');
  await type('Passwort','secure-child-pass-123');
  const login=page.waitForURL(base+'/app',{timeout:30000});
  login.catch(()=>{});
  await tap(button('Anmelden'));
  await login;
  phase='clarification';
  const path='/homework/'+child+'/'+material;
  await open(path,page.getByText('Ich brauche noch eine Angabe',{exact:true}));
  assert.equal(submits,0);
  await type('Deine Antwort','Die erste Zeile');
  const receipt=page.waitForResponse(r=>submitted(r.request()),{timeout:30000});
  receipt.catch(()=>{});
  await tap(button('Antwort senden'));
  const r=await receipt;
  assert.equal(r.status(),202);
  const sent=r.request().postDataJSON();
  assert.equal(sent.material_id,material);
  assert.equal(sent.question,'Die erste Zeile');
  assert.equal(sent.homework.action,'clarify');
  assert.equal(sent.homework.analysis_id,analysis);
  phase='pending-notice';
  // Flutter can duplicate a live region's text in an announcement node.
  // Check the rendered notice rather than the browser's announcement copy.
  await page.getByText('Schulbuddy schaut sich deine Antwort an …',{exact:true})
    .and(page.locator(':not(flt-announcement-polite, flt-announcement-assertive)'))
    .waitFor({state:'visible',timeout:15000});
  assert.equal(submits,1);
  phase='result';
  await writeFile(screens+'/answer-submitted','',{mode:0o600});
  for(let i=0;i<200;i++) {
    if(await access(screens+'/answer-ready').then(()=>true,error=>{
      if(error.code==='ENOENT') return false;
      throw error;
    })) break;
    await new Promise(resolve=>setTimeout(resolve,150));
  }
  await access(screens+'/answer-ready');
  const task=page.getByText('Rechteckfläche',{exact:true}).first();
  await task.waitFor({state:'visible',timeout:30000});
  phase='reload';
  await open(path,task);
  assert.equal(await page.getByText('Ich brauche noch eine Angabe',{exact:true}).count(),0);
  assert.equal(submits,1,'Reload must not submit another clarification');
  console.log(JSON.stringify({passed:true}));
} catch(error) {
  if(page) await page.screenshot({path:screens+'/failure-'+phase+'.png'}).catch(()=>{});
  console.error('Failed at '+phase+': '+error.message);
  process.exitCode=1;
} finally {
  await closeRestrictedBrowserContext(ctx);
  await browser.close();
}
