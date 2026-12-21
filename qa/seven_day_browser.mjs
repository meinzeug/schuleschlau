// Only the pytest-created family and local web build. All writes come from Flutter.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {chromium} from 'playwright';
import {closeRestrictedBrowserContext, restrictBrowserNetwork} from './browser_network_guard.mjs';

const input = JSON.parse(readFileSync(0, 'utf8'));
const origin = new URL(input.base);
assert.equal(origin.origin, input.base);
assert.equal(origin.protocol, 'http:');
assert.equal(origin.hostname, '127.0.0.1');
assert(Number(origin.port) >= 1024);
assert.match(input.child, /^[a-f0-9]{32}$/);
const root = '/api/children/' + input.child;
const browser = await chromium.launch({executablePath:'/opt/google/chrome/chrome', headless:true});
const writes = [], errors = [];
let context, page, phase, mobile;
const button = name => page.getByRole('button', {name, exact:true}).first();
const text = name => page.getByText(name, {exact:true}).first();
const field = name => page.getByRole('textbox', {name, exact:true}).first();

async function open(path) {
  await page.goto(input.base + path, {waitUntil:'domcontentloaded'});
  await semantics();
}
async function semantics() {
  await page.waitForSelector('flutter-view');
  await page.locator('flt-semantics-placeholder').evaluateAll(nodes => nodes.forEach(n => n.click()));
}

async function tap(control, top=0, bottom=0) {
  const {width, height} = page.viewportSize();
  await control.waitFor({state:'attached',timeout:2000}).catch(()=>{});
  let last;
  for (let i=0; i<55; i++) {
    const box = await control.count() ? await control.boundingBox({timeout:400}).catch(() => null) : null;
    const y = box && box.y + box.height/2;
    if (box?.width && box.height && y > top && y < height-bottom) {
      const x = box.x + box.width/2;
      if (last && Math.abs(y-last.y)<1 && Math.abs(x-last.x)<1) {
        if (mobile) await page.touchscreen.tap(x,y);
        else await page.mouse.click(x,y);
        await page.waitForTimeout(170);
        return;
      }
      last = {x,y};
    } else {
      last = null;
      await page.mouse.move(width/2, height/2);
      await page.mouse.wheel(0, i===0 && !box ? -4000 : box && y<top ? -220 : 220);
    }
    await page.waitForTimeout(120);
  }
  throw Error('unreachable');
}

async function type(control, value, top=0, bottom=0) {
  await tap(control, top, bottom);
  await page.keyboard.press('Control+A');
  await page.keyboard.type(value, {delay:4});
  if (phase!=='login') assert(await control.inputValue() === value);
  await page.keyboard.press('Tab');
  await page.waitForTimeout(150);
}

async function observe(method, path, action, status=200) {
  const waiting = page.waitForResponse(r => r.request().method() === method &&
    new URL(r.url()).pathname === path);
  waiting.catch(() => {});
  await action();
  const response = await waiting;
  assert.equal(response.status(), status);
  return response.json();
}

async function login(width) {
  if (context) await closeRestrictedBrowserContext(context);
  mobile = width < 720;
  context = await browser.newContext({viewport:{width,height:900}, isMobile:mobile, hasTouch:mobile, serviceWorkers:'block'});
  await restrictBrowserNetwork(context, input.base);
  page = await context.newPage();
  page.on('pageerror', () => errors.push(phase));
  page.on('request', r => {
    const path = new URL(r.url()).pathname;
    if (path.startsWith('/api/') && r.method()!=='GET') writes.push(path);
  });
  page.on('response', r => {
    const path = new URL(r.url()).pathname;
    if (!path.startsWith('/api/')) return;
    if (phase==='login' && path==='/api/auth/me' && r.status()===401) return;
    if (r.status()>=400) errors.push([phase, r.status()]);
  });
  phase = 'login';
  await open('/login');
  await field('E-Mail oder Benutzername').waitFor();
  await type(field('E-Mail oder Benutzername'), input.setup ? 'parent@example.org' : 'test-child');
  await type(page.getByLabel('Passwort', {exact:true}), input.password);
  const account = await observe('POST', '/api/auth/login', () => tap(button('Anmelden')));
  assert.equal(account.user.role, input.setup ? 'parent' : 'child');
  if (!input.setup) assert.equal(account.user.child_id, input.child);
  assert(!('token' in account));
  await page.waitForURL(input.base+'/app');
}

async function setup() {
  await login(390);
  phase = 'preferences';
  await observe('GET',root+'/learning-plan', () => open('/parent-plan/' + input.child + '?ansicht=week'));
  await button('Seitenoptionen').waitFor();
  await page.waitForTimeout(500);
  await tap(button('Seitenoptionen'));
  await text('Vorgaben & Kalender').waitFor();
  await tap(text('Vorgaben & Kalender'));
  await button('Lernvorgaben anpassen').waitFor();
  await tap(button('Lernvorgaben anpassen'));
  await text('Lernziele & Plan').waitFor();
  for (const [label, value] of [['Mindestziel pro Tag','5'], ['Mindestziel pro Woche','35'], ['Rundendauer','5']]) {
    phase = label;
    await type(field(label),value,95,115);
  }
  if (input.mathPhotos) {
    phase = 'subject-list';
    const subjects = await observe('GET',root+'/subjects',()=>tap(button(/Anzahl je Fach/).or(text('Anzahl je Fach')).first(),95,115));
    assert.deepEqual(subjects.items.filter(s=>s.selected && s.active).map(s=>s.title),['Mathematik']);
    phase = 'math-count';
    await tap(button(/Automatisch/).or(text('Automatisch')).first(),95,115);
    const choice = '4 Aufgaben';
    await tap(page.getByRole('menuitem',{name:choice}).or(page.getByRole('option',{name:choice})).or(text(choice)).last());
    await tap(button(/Anzahl je Fach/).or(text('Anzahl je Fach')).first(),95,115);
  }
  for (const label of ['Sa','So']) {
    phase = label;
    await tap(page.getByLabel(label,{exact:true}).or(text(label)).first(),95,115);
  }
  phase = 'reminders';
  for (const name of [/Lernerinnerung in der App/, /Push am Kindergerät erlauben/]) {
    const toggle = page.getByRole('switch',{name});
    await tap(toggle,95,115);
  }
  phase = 'save';
  await observe('PUT',root+'/preferences', () => tap(button('Speichern')));
  assert.equal(writes.filter(p => p.endsWith('/preferences')).length,1);
  return {saved:true};
}

async function journey() {
  const width = input.offset%2 ? 1280 : 390;
  await login(width);
  phase = 'check-in';
  const skip = button('Heute keine neuen Seiten');
  await skip.waitFor();
  const checked = await observe('POST',root+'/day-check-in', () => tap(skip,65,90));
  assert.deepEqual(checked, {date:input.date, status:'skipped'});

  // Enter the empty photo area explicitly, then reload it without a second creation.
  phase = 'school-day';
  const photos = button(/^Heutige Heftseiten/);
  await photos.waitFor();
  const today = root+'/school-day/today';
  const day = await observe('POST',today, () => tap(photos,65,90),201);
  const read = await observe('GET',today, reload);
  assert.equal(read.date, input.date);
  assert.equal(read.day.id, day.id);

  phase = 'plan';
  const home = await observe('GET',root+'/overview', () => open('/app'));
  assert.equal(home.plan.date,input.date);
  assert(home.plan.planned_minutes<=5);
  assert.equal(home.daily_capture.day_id,day.id);
  assert.equal(home.daily_capture.status,'skipped');
  const planned = home.plan.today.filter(item => item.kind==='unit');
  assert.equal(planned.length,1);
  const unit = planned[0].id;
  const questions = input.units[unit];
  assert.equal(questions.length,2);
  const path = '/api/units/'+unit;
  phase = 'start';
  const learn = button(/^(Jetzt lernen|Weiterlernen)$/);
  await learn.waitFor();
  const started = await observe('POST',path+'/start', () => tap(learn,50,90));
  await page.waitForURL(input.base+'/unit/'+unit);
  phase = 'introduction';
  const intro = button(/^(Erst selbst probieren|Weiter zu den Übungen)$/);
  if (!started.introduction_seen) {
    await intro.waitFor();
    await tap(intro);
  }

  const attempts = [];
  for (const [index,question] of questions.entries()) {
    phase = 'question-'+index;
    if (question.type==='choice') {
      const choice = question.options.indexOf(question.answer);
      assert(choice>=0);
      const option = page.getByRole('radio').nth(choice);
      await option.waitFor();
      await tap(option,155,200);
      await page.getByRole('radio',{checked:true}).waitFor();
    } else if (question.answer.includes('/')) {
      const [numerator,denominator] = question.answer.split('/');
      await field('Zähler').waitFor();
      await type(field('Zähler'),numerator,135,180);
      await type(field('Nenner'),denominator,135,180);
    } else {
      await field('Deine Antwort').waitFor();
      await type(field('Deine Antwort'),question.answer,135,180);
    }
    phase = 'check-'+index;
    const submit = button('Antwort prüfen').and(page.locator(':not([aria-disabled="true"])'));
    await submit.waitFor();
    const saved = await observe('POST',path+'/questions/'+question.id+'/answer', () => tap(submit));
    assert.equal(saved.outcome,'correct');
    assert.match(saved.attempt_id,/^[a-f0-9]{32}$/);
    attempts.push(saved.attempt_id);
    await text('Richtig!').waitFor();

    phase = 'resume-'+index;
    let resumed;
    if (index===0) {
      // No cookies, session storage or application state cross this boundary.
      await login(mobile ? 1280 : 390);
      phase = 'resume-first-feedback';
      const resume = button('Rückmeldung ansehen');
      await resume.waitFor();
      resumed = await observe('GET',path, () => tap(resume,50,90));
    } else {
      resumed = await observe('GET',path,reload);
    }
    assert.equal(resumed.status,index===0 ? 'active' : 'completed');
    assert.equal(resumed.pending_feedback.attempt_id,saved.attempt_id);
    assert.deepEqual(resumed.questions.flatMap(q=>q.attempts.map(a=>a.id)),attempts);
    await text('Richtig!').waitFor();
    const next = button(index===0 ? 'Weiter' : 'Ergebnis ansehen');
    await next.waitFor();
    await observe('POST',path+'/feedback/acknowledge', () => tap(next));
  }
  phase = 'results';
  await text('Dein Rückblick').or(text('Runde geschafft!')).first().waitFor();
  assert.equal(writes.filter(p => p.endsWith('/auth/login')).length,2);
  assert.equal(writes.filter(p => p.endsWith('/start')).length,1);
  assert.equal(writes.filter(p => p.endsWith('/answer')).length,2);
  assert.equal(writes.filter(p => p===today).length,1);
  assert.equal(writes.filter(p => p.endsWith('/day-check-in')).length,1);
  assert.equal(writes.filter(p => p.endsWith('/preferences')).length,0);
  return {day:day.id,unit,attempts};
}

async function reload() {
  await page.reload({waitUntil:'domcontentloaded'});
  await semantics();
}

async function resumePhoto() {
  assert.match(input.resumePhoto, /^[a-f0-9]{32}$/);
  assert([1, 2].includes(input.reads));
  await login(input.reads===1 ? 390 : 1280);
  const day = '/api/school-days/'+input.resumePhoto;
  // Flutter announces the entire action panel, including its heading.
  const control = page.getByRole('button', {name:input.reads===1 ? /Lesen fortsetzen/ : /Erneut vorbereiten/});
  phase = 'resume photo';
  for (const action of [() => open('/after-school/'+input.child+'?day='+input.resumePhoto), reload]) {
    const saved = await observe('GET', day, action);
    assert.equal(saved.id, input.resumePhoto);
    assert.equal(saved.preparation.status, 'blocked');
    assert.equal(saved.preparation.error_code, 'access_changed');
    assert.equal(saved.preparation.can_retry, true);
    assert.equal(saved.preparation.retry_kind, input.reads===1 ? 'extract' : 'package');
    assert.equal(saved.preparation.retry_blocker, null);
    await control.waitFor({timeout:15000});
    const hint = input.reads===1 ? /Die Prüfung deines Fotos steht noch aus/ : /Du kannst jetzt die Aufgaben vorbereiten/;
    await page.getByRole('button', {name:hint}).waitFor();
    assert.deepEqual(writes, ['/api/auth/login']);
  }
  phase = 'continue photo';
  const next = await observe('POST', day+'/prepare', () => tap(control, 40, 90), 202);
  assert.equal(next.preparation.status, 'processing');
  assert.equal(next.preparation.phase, input.reads===1 ? 'material_check' : 'package');
  assert.deepEqual(writes, ['/api/auth/login',day+'/prepare']);
  return {resumed:next.preparation.job.id};
}

try {
  const receipt = input.photoDay ? await (await import('./photo_school_day.mjs')).photoSchoolDay(input, {
    login: async width=>{ await login(width); return page; },
    step: value=>{ phase=value; }, open, reload, observe, tap, type, button, field, text, writes,
  }) : input.resumePhoto ? await resumePhoto() : input.setup ? await setup() : await journey();
  assert.equal(errors.length,0);
  process.stdout.write(JSON.stringify(receipt));
} catch (error) {
  if (page && phase !== 'login')
    await page.screenshot({path:input.screens+'/synthetic-week.png'}).catch(()=>{});
  const line = error.stack?.match(/(?:seven_day_browser|photo_school_day)\.mjs:(\d+):/)?.[1] ?? '0';
  console.error(`week: ${phase} at ${line}`);
  process.exitCode = 1;
} finally {
  try {
    await closeRestrictedBrowserContext(context);
  } catch {
    // Playwright transport errors may include the whole request.
    console.error('week: network guard at 0');
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
}
