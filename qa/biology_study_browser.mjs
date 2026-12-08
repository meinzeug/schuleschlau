import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {chromium} from 'playwright';
import {closeRestrictedBrowserContext, restrictBrowserNetwork} from './browser_network_guard.mjs';

const input = JSON.parse(readFileSync(0,'utf8'));
const base = new URL(input.base);
assert(base.protocol === 'http:' && base.hostname === '127.0.0.1' && Number(base.port) >= 1024);
const browser = await chromium.launch({headless:true, executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
const context = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,serviceWorkers:'block'});
const observedPosts = new Map();
const postPath = (question, action) => `/api/units/${input.unit}/questions/${question.id}/${action}`;
const transferPath = `/api/units/${input.unit}/biology-transfer-answer`;
const bodyPaths = new Set([transferPath, ...input.questions.map(q => postPath(q, 'hint'))]);
await restrictBrowserNetwork(context,input.base,{
  async observeResponse(request, response) {
    const path = new URL(request.url()).pathname;
    if (request.method() !== 'POST' || !bodyPaths.has(path) || response.status() !== 200) return;
    // Read the same upstream body before fulfillment. Chromium can discard
    // its debugger copy while the test waits for Flutter to render or scroll.
    const queued = observedPosts.get(path) ?? [];
    queued.push(await response.json());
    observedPosts.set(path,queued);
  },
});
function takePostBody(path) {
  const queued = observedPosts.get(path);
  assert.equal(queued?.length, 1, 'Expected one observed synthetic POST response');
  observedPosts.delete(path);
  return queued[0];
}
const page = await context.newPage();
const errors = [];
const draftResponses = [];
page.on('pageerror', e => errors.push(e.name));
page.on('response', r => {
  const url = new URL(r.url());
  if (url.origin !== input.base || r.request().method() !== 'PUT' ||
      url.pathname !== `/api/units/${input.unit}/learning-session/draft`) return;
  const entry = {status:r.status()};
  try {
    const data = r.request().postDataJSON();
    entry.revision = Number.isSafeInteger(data.revision) ? data.revision : null;
    entry.question = input.questions.findIndex(q => q.id === data.question_id) + 1;
  } catch { /* do not print raw request data */ }
  draftResponses.push(entry);
  if (draftResponses.length > 10) draftResponses.shift();
  if (entry.status === 409) void r.json().then(({detail}) => {
    if (typeof detail !== 'string') return;
    if (detail.startsWith('Die Antwort wurde auf einem anderen Gerät')) entry.reason = 'revision';
    else if (detail.startsWith('Dieser Entwurf gehört nicht zur aktuellen Aufgabe')) entry.reason = 'current_question';
    else if (detail.startsWith('Die Antwort auf diese Aufgabe ist bereits abgegeben')) entry.reason = 'already_answered';
    else if (detail.startsWith('Dieser Speichervorgang gehört zu einer anderen Antwort')) entry.reason = 'request_key';
    else if (detail.startsWith('Diese Runde ist bereits beendet')) entry.reason = 'round_closed';
  }).catch(()=>{});
});
page.on('response', r => {
  const url = new URL(r.url());
  if(url.origin === input.base && url.pathname.startsWith('/api/') && r.status() >= 500) errors.push(r.status());
});
let phase = 'login';
const button = name => page.getByRole('button',{name,exact:typeof name === 'string'}).first();
const text = value => page.getByText(value,{exact:true}).first();
async function tap(locator, {body=false,safeBottom=675}={}) {
  const target=locator.first();
  const top = body ? 165 : 0;
  // ARIA exposes rows even when the sticky answer controls cover them.
  // Bring body actions clear of both overlays, then wait for scrolling to settle.
  const bottom = body ? safeBottom : page.viewportSize().height - 1;
  let previous=null;
  for(let i=0;i<60;i++){
    const box=await target.boundingBox({timeout:500}).catch(()=>null);
    const center=box && box.y+box.height/2;
    if(box?.width && box.height && center>=top && center<bottom){
      if(previous && Math.abs(center-previous.y-previous.height/2)<1 && Math.abs(box.x-previous.x)<1){
        if(body) await page.touchscreen.tap(box.x+box.width/2,center);
        else await page.mouse.click(box.x+box.width/2,center);
        await page.waitForTimeout(170);
        return;
      }
      previous=box;
    } else {
      previous=null;
      await page.mouse.move(195,425);
      await page.mouse.wheel(0,i===0&&!box?-4000:center!==null&&center<top?-190:190);
    }
    await page.waitForTimeout(120);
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
function questionPost(question, action) {
  return page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.origin === input.base &&
      url.pathname === postPath(question, action) &&
      response.request().method() === 'POST';
  }, {timeout:30000});
}
async function answer(question,option) {
  const radio=page.getByRole('radio',{name:option,exact:true});
  // Radio selection is idempotent. Verify Flutter actually applied it before
  // sending the answer: a tap during an animated scroll can miss silently.
  const submit=button('Antwort prüfen');
  for(let tries=0; tries<4 && await radio.getAttribute('aria-checked')!=='true'; tries++){
    await tap(radio,{body:true});
  }
  assert.equal(await radio.getAttribute('aria-checked'),'true','Choice was not selected');
  await submit.and(page.locator(':not([aria-disabled="true"])')).waitFor({timeout:18000});
  const sent=questionPost(question,'answer');
  await tap(submit);
  const response=await sent;
  assert.equal(response.status(),200);
}
async function hint(question, label, expected){
  const control=button(label).and(page.locator(':not([aria-disabled="true"])'));
  await control.waitFor({timeout:18000});
  const sent=questionPost(question,'hint');
  await tap(control,{body:label==='Noch ein Tipp'});
  const response=await sent;
  assert.equal(response.status(),200);
  const result=takePostBody(postPath(question,'hint'));
  assert.equal(result.hints_used,expected);
  await page.getByText(result.hint,{exact:false}).first().waitFor({timeout:18000});
  return result.hint;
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
  if(input.circuitEntry === true){
    const graphic=page.getByRole('img',{name:/Schalter ist geschlossen.*Lampe leuchtet/});
    const solutionPattern=/Schalter ist geschlossen; die Leitung ist verbunden und die Lampe leuchtet/;
    const accessibility=()=>page.locator('flt-semantics-host').ariaSnapshot();
    phase='circuit first question';
    await text(first.prompt).waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await answer(first,first.answer);
    await text('Richtig!').waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await tap(button('Weiter'));
    phase='circuit bridge explanation';
    await text('Jetzt schauen wir uns den Zusammenhang an').waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await tap(button('Erklärung ansehen'));
    await page.getByRole('alertdialog').waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await tap(button('Weiter üben'));
    phase='circuit incorrect then reload';
    await text(second.prompt).waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await answer(second,second.options.find(value=>value!==second.answer));
    await text('Noch nicht ganz').waitFor({timeout:18000});
    assert.equal(await graphic.count(),0);
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await open(unitPath);
    await text('Noch nicht ganz').waitFor({timeout:18000});
    assert.doesNotMatch(await accessibility(),solutionPattern);
    await tap(button('Noch einmal versuchen'));
    phase='circuit correct solution';
    await answer(second,second.answer);
    await text('Richtig!').waitFor({timeout:18000});
    await tap(button('Warum das stimmt'),{body:true,safeBottom:745});
    await tap(button('Lösung Schritt für Schritt ansehen'),{body:true,safeBottom:745});
    await graphic.first().waitFor({timeout:18000});
    assert.match(await accessibility(),solutionPattern);
    await screenshot('circuit-solution');
    if(input.circuitAutomaticPath){
      phase='circuit automatic round appears in the learning path';
      const next = button('Weiterlernen');
      for(let attempt=0;attempt<5;attempt++){
        await open(input.circuitAutomaticPath);
        try {
          await text('Dein nächster Schritt').waitFor({timeout:5000});
          await next.waitFor({timeout:5000});
          break;
        }catch(error){
          if(attempt===4) throw error;
        }
      }
      await tap(next);
      await page.waitForURL(url=>url.pathname.startsWith('/unit/') && !url.pathname.endsWith('/'+input.unit),{timeout:18000});
      await text('5 Aufgaben · Schritt für Schritt').waitFor({timeout:18000});
      await screenshot('circuit-automatic-ready');
      phase='circuit child chooses to start';
      await tap(button('Einheit starten'));
      await button(/^(Erst selbst probieren|Weiter zu den Übungen)$/).waitFor({timeout:18000});
    }
    assert.deepEqual(errors,[]);
  }else{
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
    const firstHint=await hint(first,'Hilfe',1);
    const secondHint=await hint(first,'Noch ein Tipp',2);
    assert.notEqual(firstHint,secondHint);
    await text('Deine Antwort zählt mit Tipp.').waitFor({timeout:18000});
    await screenshot('after-hints');
    await tap(button('Zur eigenen Eingabe'),{body:true});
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
    if (input.transfer === true) {
      phase='same-concept original question with a tip';
      const [, , third, fourth, fifth] = input.questions;
      await tap(button('Weiter'));
      await text(third.prompt).waitFor({timeout:18000});
      await answer(third,third.answer);
      await text('Richtig!').waitFor({timeout:18000});
      await tap(button('Weiter'));
      await text(fourth.prompt).waitFor({timeout:18000});
      await answer(fourth,fourth.options.find(value=>value!==fourth.answer));
      await text('Noch nicht ganz').waitFor({timeout:18000});
      await tap(button('Noch einmal versuchen'));
      await hint(fourth,'Hilfe',1);
      await tap(button('Zur eigenen Eingabe'),{body:true});
      await answer(fourth,fourth.answer);
      await text('Mit Tipp gelöst. Gut gemacht!').waitFor({timeout:18000});
      await tap(button('Weiter'));
      await text(fifth.prompt).waitFor({timeout:18000});
      await answer(fifth,fifth.answer);
      await text('Richtig!').waitFor({timeout:18000});
      await tap(button('Ergebnis ansehen'));
      phase='new light situation';
      const heading = text('Probier es in einer neuen Situation');
      const option = page.getByRole('radio',{name:'Nur bei der Pflanze im Licht.',exact:true});
      const submit = button('Folgeantwort prüfen');
      await heading.waitFor({timeout:30000});
      assert.equal(await submit.getAttribute('aria-disabled'),'true');
      await tap(option,{body:true,safeBottom:775});
      await submit.and(page.locator(':not([aria-disabled="true"])')).waitFor({timeout:18000});
      const sent=page.waitForResponse(response => response.request().method()==='POST' &&
        new URL(response.url()).pathname===transferPath,{timeout:30000});
      await tap(submit,{body:true,safeBottom:775});
      const result=await sent;
      assert.equal(result.status(),200);
      assert.equal(takePostBody(transferPath).correct,true);
      await text('Das stimmt!').waitFor({timeout:18000});
      await screenshot('transfer-saved');
      phase='reload separately stored transfer answer';
      await open(unitPath);
      await text('Deine Folgeantwort: Nur bei der Pflanze im Licht.').waitFor({timeout:30000});
      assert.equal(await submit.count(),0);
    }
    assert.deepEqual(errors,[]);
  }
} catch(error) {
  await screenshot('failure').catch(()=>{});
  console.error('Browser phase: '+phase);
  console.error('Recent synthetic draft responses: '+JSON.stringify(draftResponses));
  console.error((await page.locator('flt-semantics-host').ariaSnapshot().catch(()=>'' )).slice(0,3500));
  throw error;
} finally {
  await closeRestrictedBrowserContext(context);
  await browser.close();
}
