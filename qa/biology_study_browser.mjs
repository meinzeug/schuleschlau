import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {chromium} from 'playwright';
import {closeRestrictedBrowserContext, restrictBrowserNetwork} from './browser_network_guard.mjs';

const input = JSON.parse(readFileSync(0,'utf8'));
const base = new URL(input.base);
assert(base.protocol === 'http:' && base.hostname === '127.0.0.1' && Number(base.port) >= 1024);
const browser = await chromium.launch({headless:true, executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
const context = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
await restrictBrowserNetwork(context,input.base);
const page = await context.newPage();
const errors = [];
page.on('pageerror', e => errors.push(e.name));
page.on('response', r => {
  const url = new URL(r.url());
  if(url.origin === input.base && url.pathname.startsWith('/api/') && r.status() >= 500) errors.push(r.status());
});
let phase = 'login';
const button = name => page.getByRole('button',{name,exact:typeof name === 'string'}).first();
const text = value => page.getByText(value,{exact:true}).first();
async function tap(locator) {
  const target=locator.first();
  for(let i=0;i<32;i++){
    const box=await target.count() ? await target.boundingBox().catch(()=>null) : null;
    if(box?.width && box.height && box.y>=0 && box.y+box.height<843){
      await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
      await page.waitForTimeout(170); return;
    }
    await page.mouse.move(195,425);
    await page.mouse.wheel(0,i===0&&!box?-4000:box?.y<0?-300:300);
    await page.waitForTimeout(125);
  }
  throw Error('Control unreachable during '+phase+': '+target);
}
async function type(locator,value){
  await tap(locator);
  await page.keyboard.press('Control+A');
  await page.keyboard.type(value);
  await page.keyboard.press('Tab');
}
async function open(path){
  await page.goto(input.base+path,{waitUntil:'domcontentloaded',timeout:90000});
  await page.waitForSelector('flutter-view',{timeout:90000});
  await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(node=>node.click()));
}
async function screenshot(name){ await page.screenshot({path:input.screens+'/'+name+'.png'}); }
async function answer(question,option) {
  await tap(page.getByRole('radio',{name:option,exact:true}));
  const sent=page.waitForResponse(r=>new URL(r.url()).pathname===`/api/units/${input.unit}/questions/${question.id}/answer` && r.request().method()==='POST',{timeout:20000});
  await tap(button('Antwort prüfen'));
  const response=await sent;
  assert.equal(response.status(),200);
}
try {
  await open('/login');
  await type(page.getByRole('textbox',{name:'E-Mail oder Benutzername',exact:true}),'test-child');
  await type(page.getByLabel('Passwort',{exact:true}),'secure-child-pass-123');
  await tap(button('Anmelden'));
  await page.waitForURL(input.base+'/app',{timeout:30000});
  phase='introduction';
  const unitPath='/unit/'+input.unit;
  await open(unitPath);
  await tap(button('Einheit starten'));
  await tap(button(/^(Erst selbst probieren|Weiter zu den Übungen)$/));
  const [first,second]=input.questions;
  phase='wrong answer';
  await text(first.prompt).waitFor({timeout:18000});
  await answer(first,first.options.find(value=>value!==first.answer));
  await text('Noch nicht ganz').waitFor({timeout:18000});
  await screenshot('wrong-feedback');
  phase='reopen wrong feedback';
  await open(unitPath);
  await text('Noch nicht ganz').waitFor({timeout:18000});
  await tap(button('Noch einmal versuchen'));
  phase='two hints';
  await tap(button('Hilfe'));
  await text('Dein Tipp').waitFor({timeout:18000});
  await tap(button('Noch ein Tipp'));
  await text('Deine Antwort zählt mit Tipp.').waitFor({timeout:18000});
  await screenshot('after-hints');
  await tap(button('Zur eigenen Eingabe'));
  phase='assisted retry';
  await answer(first,first.answer);
  await text('Richtig!').waitFor({timeout:18000});
  await text('Mit Tipp gelöst. Gut gemacht!').waitFor({timeout:18000});
  await screenshot('assisted-correct');
  await tap(button('Weiter'));
  phase='independent next question';
  await text(second.prompt).waitFor({timeout:18000});
  await answer(second,second.answer);
  await text('Richtig!').waitFor({timeout:18000});
  assert.deepEqual(errors,[]);
} catch(error) {
  await screenshot('failure').catch(()=>{});
  console.error('Browser phase: '+phase);
  console.error((await page.locator('flt-semantics-host').ariaSnapshot().catch(()=>'' )).slice(0,3500));
  throw error;
} finally {
  await closeRestrictedBrowserContext(context);
  await browser.close();
}
