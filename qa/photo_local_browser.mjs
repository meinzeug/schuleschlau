// Local synthetic browser journey; no provider is called.
import assert from 'node:assert/strict';
import {access, rename, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';
import {restrictBrowserNetwork, closeRestrictedBrowserContext} from './browser_network_guard.mjs';

let input = '';
for await (const part of process.stdin) input += part;
const {base, child, photos, screens, prepare = false, processPhoto = false} = JSON.parse(input);
const origin = new URL(base);
assert.ok(typeof processPhoto === 'boolean' && (!processPhoto || prepare));
assert.ok(typeof prepare === 'boolean' && Array.isArray(photos) && photos.length === (prepare ? 1 : 2) && photos.every(value => typeof value === 'string'));
if (origin.protocol !== 'http:' || origin.hostname !== '127.0.0.1' || !origin.port || !/^[a-f0-9]{32}$/.test(child)) throw new Error('Invalid fixture');
const browser = await chromium.launch({headless:true, executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
const ctx = await browser.newContext({viewport:{width:390,height:844}, serviceWorkers:'block'});
async function expectFile(path) {
  for (let i=0;i<100;i++) {
    if (await access(path).then(()=>true,error=>{
      if (error.code === 'ENOENT') return false;
      throw error;
    })) return;
    await new Promise(resolve=>setTimeout(resolve,200));
  }
  throw new Error('Simulated test worker did not finish in time');
}
let phase = 'setup', page;
const buttonBoxes={};
try {
  const uploads = [];
  const prepared = [];
  const uploadPath = '/api/children/' + child + '/materials';
  await restrictBrowserNetwork(ctx, base, {observeResponse: async (request, response) => {
    const url = new URL(request.url());
    if (request.method() !== 'POST') return;
    if (prepare && /^\/api\/school-days\/[a-f0-9]{32}\/prepare$/.test(url.pathname)) {
      assert.equal(response.status(), 202);
      const {preparation} = await response.json();
      assert.equal(preparation.status, 'processing');
      assert.equal(preparation.phase, 'extract');
      assert.match(preparation.job.id, /^[a-f0-9]{32}$/);
      prepared.push({day: url.pathname.split('/')[3], job: preparation.job.id});
      return;
    }
    if (url.pathname !== uploadPath) return;
    assert.equal(response.status(), 201);
    const {id, revision} = await response.json();
    const day = url.searchParams.get('school_day_id');
    assert.match(id, /^[a-f0-9]{32}$/);
    assert.match(day, /^[a-f0-9]{32}$/);
    assert.ok(Number.isInteger(revision) && revision > 0);
    uploads.push({id, revision, day});
  }});
  page = await ctx.newPage();
  async function open(path) {
    await page.goto(base+path, {waitUntil:'domcontentloaded'});
    await page.waitForSelector('flutter-view');
    await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
    await page.waitForTimeout(700);
  }
  async function reveal(locator) {
    for (let i=0;i<35;i++) {
      const item=locator.first();
      const box=await item.count()?await item.boundingBox().catch(()=>null):null;
      if (box && box.y>=0 && box.y+box.height<=844) return item;
      await page.mouse.move(360,730);
      await page.mouse.wheel(0,box && box.y<0?-350:350);
      await page.waitForTimeout(100);
    }
    throw new Error('Missing visible control: '+locator.toString());
  }
  async function tap(locator) {
    const item=await reveal(locator), box=await item.boundingBox();
    await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
    await page.waitForTimeout(350);
  }
  async function type(label,text) {
    const item=await reveal(page.getByLabel(label,{exact:true}));
    await item.click();
    await page.waitForTimeout(400);
    await page.keyboard.insertText(text);
    await page.waitForTimeout(350);
    assert.equal(await item.inputValue(),text);
  }
  phase='login';
  await open('/login');
  await type('E-Mail oder Benutzername','test-child');
  await type('Passwort','secure-child-pass-123');
  const logged=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login' && r.request().method()==='POST');
  await tap(page.getByRole('button',{name:'Anmelden',exact:true}));
  assert.equal((await logged).status(),200);
  phase='blob-xhr';
  const blobRead=await page.evaluate(()=>new Promise((resolve,reject)=>{
    const url=URL.createObjectURL(new Blob(['synthetic-photo-read']));
    const request=new XMLHttpRequest();
    request.open('GET',url);
    request.onload=()=>{ URL.revokeObjectURL(url); resolve(request.responseText); };
    request.onerror=()=>{ URL.revokeObjectURL(url); reject(new Error('blob XHR blocked')); };
    request.send();
  }));
  assert.equal(blobRead,'synthetic-photo-read');
  for (const width of (prepare ? [390] : [390,1280])) {
    await page.setViewportSize({width,height:844});
    phase='photo-picker-'+width;
    await open('/after-school/'+child+'?capture=1');
    const picker=page.waitForEvent('filechooser',{timeout:30000});
    picker.catch(()=>{});
    await tap(page.getByRole('button',{name:'Fotos auswählen',exact:true}));
    await (await picker).setFiles(photos[width === 390 ? 0 : 1]);
    phase='crop-'+width;
    await tap(page.getByRole('button',{name:`Foto ${width === 390 ? 1 : 2} bearbeiten`,exact:true}));
    await page.getByRole('button',{name:'Foto übernehmen',exact:true}).waitFor({timeout:30000});
    await tap(page.getByRole('button',{name:'Foto übernehmen',exact:true}));
    await page.getByRole('button',{name:'Fotos abgeben',exact:true}).waitFor({timeout:30000});
    const submitButton=await reveal(page.getByRole('button',{name:'Fotos abgeben',exact:true}));
    const buttonBox=await submitButton.boundingBox();
    assert.ok(buttonBox && buttonBox.width >= 260 && buttonBox.width <= 640);
    buttonBoxes[String(width)]=buttonBox;
    await page.screenshot({path:screens+'/photo-cropped-'+width+'.png'});
  }
  // Save both selected photos through the actual upload path, while keeping
  // the synthetic browser fixture free of provider jobs and costs.
  if (!prepare) await ctx.route('**/api/school-days/*/prepare', route => route.fulfill({
    status:503, contentType:'application/json', body:JSON.stringify({detail:'Synthetic preparation unavailable'})
  }));
  const browserStatuses=[];
  page.on('response', r=>{
    if (r.request().method()==='POST' && new URL(r.url()).pathname===uploadPath)
      browserStatuses.push(r.status());
  });
  const prepareResponse = prepare ? page.waitForResponse(r =>
    r.request().method()==='POST' &&
    /^\/api\/school-days\/[a-f0-9]{32}\/prepare$/.test(new URL(r.url()).pathname)) : null;
  prepareResponse?.catch(()=>{});
  await tap(page.getByRole('button',{name:'Fotos abgeben',exact:true}));
  for (let i=0; i<120 && browserStatuses.length<photos.length; i++) await page.waitForTimeout(500);
  assert.deepEqual(browserStatuses,photos.map(()=>201));
  assert.equal(uploads.length,photos.length);
  assert.ok(uploads.every(receipt=>receipt.day===uploads[0].day));
  if (prepareResponse) {
    assert.equal((await prepareResponse).status(),202);
    assert.equal(prepared.length,1);
    assert.equal(prepared[0].day,uploads[0].day);
  }
  if (processPhoto) {
    phase='simulated-photo-review';
    const signal=screens+'/queued-photo.json';
    await writeFile(signal+'.tmp',JSON.stringify({upload:uploads[0],preparation:prepared[0]}),{mode:0o600});
    await rename(signal+'.tmp',signal);
    await expectFile(screens+'/photo-reviewed');
    await open('/after-school/'+child);
    const home = page.getByRole('button',{name:'Zur Startseite',exact:true});
    // A hard reload can render the canvas before Flutter's semantics toggle
    // exists. Wait for the user-facing control, not just the canvas.
    for (let i=0;i<60 && !(await home.count());i++) {
      await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
      await page.waitForTimeout(100);
    }
    await reveal(home);
    const visible = text => page.getByLabel(text).or(page.getByText(text)).or(page.getByRole('generic',{name:text}));
    await tap(visible(/Fotos ansehen/).or(page.getByRole('button',{name:/Fotos ansehen/})));
    await reveal(visible(/Diese Seite prüfen deine Eltern/));
    for (const name of ['Einheit starten','Stimmt, weiter','Text lesen lassen']) {
      assert.equal(await page.getByRole('button',{name,exact:true}).count(),0);
    }
    await page.screenshot({path:screens+'/photo-parent-review-390.png'});
  }
  console.log(JSON.stringify({passed:true,buttonBoxes,uploads,preparation:prepared[0]}));
} catch (error) {
  if (page) {
    await page.screenshot({path:screens+'/failure-'+phase+'.png'}).catch(()=>{});
    if (processPhoto && phase === 'simulated-photo-review') {
      const tree = await page.locator('body').ariaSnapshot({timeout:2000}).catch(()=> '');
      const lines = tree.split('\n').filter(line=>/Foto|Eltern|Startseite|prüf|Lernweg/i.test(line)).slice(0,20);
      await writeFile(screens+'/review-accessibility.txt',lines.join('\n'),{mode:0o600}).catch(()=>{});
    }
  }
  console.error('Failed at '+phase+': '+error.message);
  process.exitCode=1;
} finally {
  await closeRestrictedBrowserContext(ctx);
  await browser.close();
}
