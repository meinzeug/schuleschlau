// Local synthetic browser journey; no provider is called.
import assert from 'node:assert/strict';
import {access, readFile, rename, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';
import {restrictBrowserNetwork, closeRestrictedBrowserContext} from './browser_network_guard.mjs';

let input = '';
for await (const part of process.stdin) input += part;
const {base, child, photos, screens, prepare = false, processPhoto = false, readyMixed = false, solveMixed = false, notebookSubject = null, browserParent = false, staleSource = false, recoveryExistingDay = null, previewDraftReturn = false, automaticDouble = false, secondFails = false, pendingReopen = false, privatePilot = false} = JSON.parse(input);
assert.ok(typeof privatePilot === 'boolean' && (!privatePilot || (automaticDouble && !solveMixed && !secondFails && !pendingReopen)));
const origin = new URL(base);
assert.ok(typeof automaticDouble === 'boolean' && (!automaticDouble || (processPhoto && !readyMixed)));
assert.ok(typeof secondFails === 'boolean' && (!secondFails || (automaticDouble && !solveMixed)));
assert.ok(typeof pendingReopen === 'boolean' && (!pendingReopen || (automaticDouble && !solveMixed)));
let resumedPending = false;
assert.ok(typeof readyMixed === 'boolean' && (!readyMixed || processPhoto));
assert.ok(typeof browserParent === 'boolean' && (!browserParent || readyMixed));
assert.ok(typeof solveMixed === 'boolean' && (!solveMixed || readyMixed || automaticDouble));
assert.ok(typeof processPhoto === 'boolean' && (!processPhoto || prepare));
assert.ok(notebookSubject === null || (processPhoto && /^[a-f0-9]{32}$/.test(notebookSubject)));
assert.ok(recoveryExistingDay === null || typeof recoveryExistingDay === 'boolean');
const recovery = recoveryExistingDay !== null;
assert.ok(!recovery || (!prepare && !processPhoto && notebookSubject === null));
assert.ok(typeof previewDraftReturn === 'boolean' && (!previewDraftReturn || (!prepare && !recovery)));
assert.ok(typeof prepare === 'boolean' && Array.isArray(photos) && photos.length === (recovery ? 0 : prepare ? 1 : 2) && photos.every(value => typeof value === 'string'));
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
let phase = 'setup', page, readyUnit, reopenedAttempt;
let startRequests=0, confirmRequests=0;
const mixedPackages=[];
const mixedAnswers = new Map();
const mixedAnswerPaths = new Set();
const buttonBoxes={};
const subjectPath='/api/children/'+child+'/subjects';
const dayPath='/api/children/'+child+'/school-day/today';
let recoveryArmed=false, abortedReads=0;
const recoveryWrites=[];
let previewOpenCheck=false, previewWriteCount=0;

try {
  const uploads = [];
  const prepared = [];
  async function reopenFirstAnswer(width,answerPath,attempt) {
    await page.close();
    page=await ctx.newPage();
    await page.setViewportSize({width,height:844});
    const path='/api/units/'+readyUnit;
    const opened=page.waitForResponse(r=>r.request().method()==='GET' && new URL(r.url()).pathname===path);
    opened.catch(()=>{});
    await open('/unit/'+readyUnit);
    const reopened=await (await opened).json();
    assert.match(attempt,/^[a-f0-9]{32}$/);
    assert.equal(reopened.pending_feedback.attempt_id,attempt);
    assert.deepEqual(reopened.questions.flatMap(q=>q.attempts.map(a=>a.id)),[attempt]);
    await reveal(page.getByText('Richtig!',{exact:true}));
    await reveal(page.getByRole('button',{name:'Weiter',exact:true}));
    assert.equal(mixedAnswers.get(answerPath).length,1);
    return reopened.pending_feedback.attempt_id;
  }
  async function answerPrivateRound(initial) {
    const unit = await (await initial).json();
    assert.equal(unit.status,'not_started');
    assert.equal(unit.questions.length,5);
    assert.ok(unit.questions.every(q=>!('answer' in q) && !('accepted' in q) && !q.attempts.length));
    const button = name => page.getByRole('button',{name,exact:typeof name==='string'});
    const path = '/api/units/'+readyUnit;
    const answerPath = path+'/questions/'+unit.questions[0].id+'/answer';
    mixedAnswerPaths.add(answerPath);
    phase='private-round-start';
    await tap(button('Einheit starten'));
    await tap(button(/^(Erst selbst probieren|Weiter zu den Übungen)$/));
    phase='private-round-answer';
    await reveal(page.getByText(/Wie viele dieser Teile ergeben ein Ganzes/));
    await type('Deine Antwort','4');
    const sent=page.waitForResponse(r=>r.request().method()==='POST'
      && new URL(r.url()).pathname===answerPath);
    sent.catch(()=>{});
    await tap(button('Antwort prüfen'));
    assert.equal((await sent).status(),200);
    const [saved]=mixedAnswers.get(answerPath);
    assert.equal(saved.answer,'4');
    assert.equal(saved.result.outcome,'correct');
    assert.match(saved.result.attempt_id,/^[a-f0-9]{32}$/);
    await reveal(page.getByText('Richtig!',{exact:true}));
    phase='private-round-reopen';
    for (const width of [390,1280]) {
      await reopenFirstAnswer(width,answerPath,saved.result.attempt_id);
      await page.screenshot({path:screens+'/private-round-reopened-'+width+'.png'});
    }
  }
  async function solveReadyMixed() {
    const [prior, practice] = JSON.parse(await readFile(screens+'/mixed-test-tasks.json','utf8'));
    assert.equal(practice.answer,'2 1/4');
    const button = name => page.getByRole('button',{name,exact:typeof name==='string'});
    const text = value => page.getByText(value,{exact:false}).or(page.getByLabel(value,{exact:false}));
    const quarter = page.getByRole('img',{name:/^1 Viertel: 1 von 4 Teilen markiert\.$/i});
    const hasNoSolution = async () => assert.equal(await quarter.count(),0);
    const feedbackReason = 'Der Wert stimmt. Schreibe ihn als ganze Zahl und einen Bruchteil kleiner als eins.';
    async function sendAnswer(question,value) {
      const path='/api/units/'+readyUnit+'/questions/'+question.id+'/answer';
      const index=mixedAnswers.get(path)?.length ?? 0;
      mixedAnswerPaths.add(path);
      const sent=page.waitForResponse(r=>r.request().method()==='POST'
        && new URL(r.url()).pathname===path,{timeout:30000});
      sent.catch(()=>{});
      await tap(button('Antwort prüfen'));
      assert.equal((await sent).status(),200);
      const receipt=mixedAnswers.get(path)?.[index];
      assert.ok(receipt,'Missing answer receipt');
      assert.equal(mixedAnswers.get(path).length,index+1);
      assert.equal(receipt.answer,value);
      return receipt.result;
    }
    phase='mixed-answer-start';
    await tap(button('Einheit starten'));
    await tap(button(/^(Erst selbst probieren|Weiter zu den Übungen)$/));
    const [numerator,denominator]=prior.answer.split('/');
    await type('Zähler',numerator);
    await type('Nenner',denominator);
    const priorResult=await sendAnswer(prior,prior.answer);
    assert.equal(priorResult.outcome,'correct');
    if (staleSource) {
      phase='mixed-answer-reopen-corrected-source';
      await reveal(page.getByText('Richtig!',{exact:true}));
      const path='/api/units/'+readyUnit+'/questions/'+prior.id+'/answer';
      reopenedAttempt=await reopenFirstAnswer(1280,path,priorResult.attempt_id);
      return;
    }
    await tap(button('Weiter'));
    phase='mixed-answer-transition';
    const bridge=button('Erklärung ansehen');
    const mixedInput=page.getByRole('textbox',{name:'Deine Antwort',exact:true});
    await mixedInput.or(bridge).first().waitFor({state:'visible',timeout:30000});
    if(await bridge.isVisible()) {
      await tap(bridge);
      await tap(button('Weiter üben'));
    }
    phase='mixed-answer-format';
    await reveal(mixedInput);
    await hasNoSolution();
    assert.equal(await mixedInput.count(),1,'Expected one plain mixed-number field');
    assert.equal(await page.getByRole('textbox',{name:'Zähler',exact:true}).count(),0);
    // Keep the clean question separately from the free-form typed value and the solution.
    const prompt = text(/Schreibe 9(?: durch |\s*\/\s*)4 als gemischte Zahl/);
    await reveal(prompt);
    const initialTree = await page.locator('body').ariaSnapshot({timeout:5000});
    assert.doesNotMatch(initialTree, /2 und 1 durch 4|2 1\/4|1 Viertel: 1 von 4 Teilen markiert/);
    await page.screenshot({path:screens+'/mixed-prompt-390.png'});
    await type('Deine Antwort','9/4');
    let result=await sendAnswer(practice,'9/4');
    assert.equal(result.outcome,'incorrect');
    assert.deepEqual(result.evaluation.dimensions,{content:'correct',form:'incorrect'});
    assert.equal(result.evaluation.reason,feedbackReason);
    await reveal(text(feedbackReason));
    await hasNoSolution();
    phase='mixed-answer-retry';
    await open('/unit/'+readyUnit);
    await reveal(text(feedbackReason));
    await hasNoSolution();
    await tap(button('Noch einmal versuchen'));
    await type('Deine Antwort','2 1/4');
    result=await sendAnswer(practice,'2 1/4');
    assert.equal(result.outcome,'correct');
    assert.equal(result.assisted,true);
    assert.ok(result.evaluation.support_reasons.includes('another_attempt'));
    assert.deepEqual(result.evaluation.dimensions,{content:'correct',form:'correct'});
    phase='mixed-answer-graphic';
    await tapAboveFooter(button('Warum das stimmt'));
    const explanationResponse=page.waitForResponse(r=>r.request().method()==='POST'
      && new URL(r.url()).pathname==='/api/units/'+readyUnit+'/explanation',{timeout:15000});
    explanationResponse.catch(()=>{});
    await tapAboveFooter(button('Lösung Schritt für Schritt ansehen'));
    const shown=await explanationResponse;
    assert.equal(shown.status(),200);
    assert.equal(shown.request().postDataJSON().question_id,practice.id);
    await page.getByText('Kurz erklärt',{exact:true}).waitFor({timeout:10000});
    await reveal(quarter,{explanation:true});
    assert.equal(await page.getByRole('img',{name:/^Ein Ganzes: 4 von 4 Teilen markiert\.$/i}).count(),2);
    await page.screenshot({path:screens+'/mixed-solution-390.png'});
  }
  const uploadPath = '/api/children/' + child + '/materials';
  await restrictBrowserNetwork(ctx, base, {abortRequest: request => {
    const path=new URL(request.url()).pathname, method=request.method();
    if (previewOpenCheck && path.startsWith('/api/') && !['GET','HEAD','OPTIONS'].includes(method)) {
      previewWriteCount++;
      return true;
    }
    if (!recoveryArmed) return false;
    if (method === 'GET' && path === subjectPath) { abortedReads++; return true; }
    if (!path.startsWith('/api/') || ['GET','HEAD','OPTIONS'].includes(method)) return false;
    recoveryWrites.push([method,path]);
    // Do not allow unintended writes to reach even the synthetic API.
    return !(method === 'POST' && path === dayPath && !recoveryExistingDay && recoveryWrites.length === 1);
  }, observeResponse: async (request, response) => {
    const url = new URL(request.url());
    if (request.method() === 'PUT' && /^\/api\/materials\/[a-f0-9]{32}\/confirm$/.test(url.pathname)) confirmRequests++;
    if (request.method() !== 'POST') return;
    if (/^\/api\/units\/[a-f0-9]{32}\/start$/.test(url.pathname)) startRequests++;
    if (mixedAnswerPaths.has(url.pathname)) {
      assert.equal(response.status(),200);
      const receipts = mixedAnswers.get(url.pathname) ?? [];
      receipts.push({answer:request.postDataJSON().answer, result:await response.json()});
      mixedAnswers.set(url.pathname,receipts);
      return;
    }
    if (prepare && /^\/api\/school-days\/[a-f0-9]{32}\/prepare$/.test(url.pathname)) {
      assert.equal(response.status(), 202);
      const {preparation} = await response.json();
      if (privatePilot) {
        assert.equal(preparation.status,'blocked');
        assert.equal(preparation.error_code,'access_changed');
        assert.equal(preparation.retry_blocker.code,'access_changed');
        assert.equal(preparation.can_retry,false);
        assert.equal(preparation.job,null);
        prepared.push({day:url.pathname.split('/')[3]});
        return;
      }
      assert.equal(preparation.status, 'processing');
      assert.match(preparation.job.id, /^[a-f0-9]{32}$/);
      if (readyMixed && preparation.phase === 'package') {
        mixedPackages.push({day: url.pathname.split('/')[3], job: preparation.job.id});
        return;
      }
      assert.equal(preparation.phase, 'extract');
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
  async function reveal(locator, {explanation = false} = {}) {
    const top=explanation ? 72 : 0;
    const bottom=explanation ? 755 : 844;
    for (let i=0;i<35;i++) {
      const item=locator.first();
      const box=await item.count()?await item.boundingBox().catch(()=>null):null;
      if (box && box.y>=top && box.y+box.height<=bottom) return item;
      // The explanation has its own scroller. Keep the pointer inside its
      // content rather than over the scrollbar or the fixed footer.
      await page.mouse.move(explanation ? 205 : 360,explanation ? 620 : 730);
      const step=explanation ? 220 : 350;
      await page.mouse.wheel(0,box && box.y<top?-step:step);
      await page.waitForTimeout(100);
    }
    throw new Error('Missing visible control: '+locator.toString());
  }
  async function tap(locator) {
    const item=await reveal(locator), box=await item.boundingBox();
    await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
    await page.waitForTimeout(350);
  }
  // The learning screen has a sticky continuation footer over the scroll
  // area. A semantics box can be in the viewport but covered by that footer.
  async function tapAboveFooter(locator) {
    let lastCenter;
    for(let i=0;i<45;i++) {
      const item=locator.first();
      const bounds=()=>item.count().then(n=>n?item.boundingBox().catch(()=>null):null);
      const box=await bounds();
      // The tap centre, not the edges of a tall tile, must clear both bars.
      const centre=box?box.y+box.height/2:null;
      const continuation=await page.getByRole('button',{name:'Ergebnis ansehen',exact:true})
        .first().boundingBox({timeout:400}).catch(()=>null);
      const bottom=Math.min(750,(continuation?.y ?? 783)-18);
      lastCenter=centre;
      if(centre!==null && centre>=182 && centre<=bottom) {
        await page.waitForTimeout(140);
        const stable=await bounds();
        const y=stable?stable.y+stable.height/2:null;
        if(y!==null && y>=182 && y<=bottom && Math.abs(y-centre)<2) {
          await page.mouse.click(stable.x+stable.width/2,y);
          return;
        }
      } else {
        await page.mouse.move(360,665);
        await page.mouse.wheel(0,centre!==null && centre<182?-240:240);
      }
      await page.waitForTimeout(115);
    }
    throw new Error('Control did not settle clear of the learning footer: '+locator.toString()+' (last centre '+lastCenter+')');
  }
  async function type(label,text) {
    const item=await reveal(page.getByLabel(label,{exact:true}));
    await item.click();
    await page.waitForTimeout(400);
    await page.keyboard.insertText(text);
    await page.waitForTimeout(350);
    assert.equal(await item.inputValue(),text);
  }
  async function reviewAsParent(upload) {
    const childPage=page;
    const parentContext=await browser.newContext({viewport:{width:390,height:844},serviceWorkers:'block'});
    const receipts={previews:[], confirms:[]};
    const endpoint='/api/materials/'+upload.id;
    try {
      await restrictBrowserNetwork(parentContext,base,{observeResponse:async (request,response)=>{
        const path=new URL(request.url()).pathname;
        if (path===endpoint+'/task-preview' && request.method()==='POST') {
          assert.equal(response.status(),200);
          receipts.previews.push(await response.json());
        }
        if (path===endpoint+'/confirm' && request.method()==='PUT') {
          assert.equal(response.status(),200);
          receipts.confirms.push({sent:request.postDataJSON(),saved:await response.json()});
        }
      }});
      page=await parentContext.newPage();
      phase='parent-photo-login';
      await open('/login');
      await type('E-Mail oder Benutzername','parent@example.org');
      await type('Passwort','secure-parent-pass-123');
      const authenticated=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login' && r.request().method()==='POST');
      authenticated.catch(()=>{});
      await tap(page.getByRole('button',{name:'Anmelden',exact:true}));
      assert.equal((await authenticated).status(),200);
      await page.waitForURL(base+'/app');
      phase='parent-photo-revision';
      await open('/material/'+upload.id);
      const approve=page.getByRole('button',{name:'Stimmt, weiter',exact:true});
      for (let i=0;i<60 && !(await approve.count());i++) {
        await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
        await page.waitForTimeout(100);
      }
      const preview=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint+'/task-preview' && r.request().method()==='POST');
      preview.catch(()=>{});
      const confirmation=page.waitForResponse(r=>new URL(r.url()).pathname===endpoint+'/confirm' && r.request().method()==='PUT');
      confirmation.catch(()=>{});
      await tap(approve);
      assert.equal((await preview).status(),200);
      assert.equal(receipts.previews.length,1);
      const proposal=receipts.previews[0];
      assert.ok(Array.isArray(proposal.items) && Array.isArray(proposal.duplicates));
      assert.ok(proposal.items.every(item=>item.classification!=='homework'));
      if (proposal.items.length || proposal.duplicates.length) {
        assert.equal(receipts.confirms.length,0);
        await tap(page.getByRole('button',{name:proposal.items.length ? 'Auswahl übernehmen' : 'Seite bewusst behalten',exact:true}));
      }
      assert.equal((await confirmation).status(),200);
      assert.equal(receipts.confirms.length,1);
      const {sent,saved}=receipts.confirms[0];
      assert.equal(sent.revision,upload.revision);
      assert.equal(sent.uncertainties_resolved,true);
      assert.ok((sent.task_decisions??[]).every(row=>row.classification!=='homework'));
      assert.equal(saved.confirmed,true);
      assert.equal(saved.revision,upload.revision+1);
      assert.deepEqual(saved.homework,[]);
    } catch (error) {
      await page.screenshot({path:screens+'/parent-review-failure.png'}).catch(()=>{});
      throw error;
    } finally {
      page=childPage;
      await closeRestrictedBrowserContext(parentContext);
    }
  }
  phase='login';
  await open('/login');
  await type('E-Mail oder Benutzername','test-child');
  await type('Passwort','secure-child-pass-123');
  const logged=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/auth/login' && r.request().method()==='POST');
  await tap(page.getByRole('button',{name:'Anmelden',exact:true}));
  assert.equal((await logged).status(),200);
  if (recovery) {
    await page.waitForURL(base+'/app');
    phase='notebook-transport-recovery';
    recoveryArmed=true;
    await open('/library/'+child);
    const retry=page.getByRole('button',{name:'Erneut laden',exact:true});
    const shortcut=page.getByRole('button',{name:'Zu den heutigen Heftfotos',exact:true});
    await retry.waitFor({state:'visible',timeout:15000});
    assert.ok(abortedReads >= 1);
    assert.deepEqual(recoveryWrites,[]);
    const captureUrl=page.waitForURL(url=>url.origin===origin.origin
      && url.pathname==='/after-school/'+child && url.searchParams.get('capture')==='1');
    captureUrl.catch(()=>{});
    await tap(shortcut);
    await captureUrl;
    for (let i=0;i<60;i++) {
      if (await page.getByRole('button',{name:'Fotos auswählen',exact:true}).isVisible()) break;
      await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
      await page.waitForTimeout(100);
    }
    await page.getByRole('button',{name:'Fotos auswählen',exact:true}).waitFor({state:'visible',timeout:15000});
    assert.deepEqual(recoveryWrites,recoveryExistingDay?[]:[['POST',dayPath]]);
    console.log(JSON.stringify({passed:true,abortedReads,dayCreates:recoveryWrites.length}));
  } else {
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
    if (notebookSubject) {
      phase='notebook-photo-entry';
      await open('/library/'+child+'/subject/'+notebookSubject);
      const notebookAdd=page.getByRole('button',{name:'Heftfoto hinzufügen',exact:true})
        .or(page.getByRole('button',{name:'Erstes Heftfoto hinzufügen',exact:true}));
      for (let i=0;i<60 && !(await notebookAdd.count());i++) {
        await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
        await page.waitForTimeout(100);
      }
      assert.equal(new URL(page.url()).pathname,'/library/'+child+'/subject/'+notebookSubject);
      const captureUrl=page.waitForURL(url=>url.origin===origin.origin
        && url.pathname==='/after-school/'+child
        && url.searchParams.get('capture')==='1'
        && url.searchParams.get('subject')===notebookSubject);
      captureUrl.catch(()=>{});
      await tap(notebookAdd);
      await captureUrl;
      phase='notebook-file-picker';
    } else {
      await open('/after-school/'+child+'?capture=1');
    }
    const selectPhotos=page.getByRole('button',{name:'Fotos auswählen',exact:true});
    // The test route can be visible while the school day is still loading.
    // Wait for the actual control before starting the file chooser deadline;
    // do not refresh, replay the click or repeat any API request.
    await selectPhotos.waitFor({timeout:20000});
    const picker=page.waitForEvent('filechooser',{timeout:30000});
    picker.catch(()=>{});
    await tap(selectPhotos);
    await (await picker).setFiles(photos[width === 390 ? 0 : 1]);
    phase='crop-'+width;
    // The local draft can appear while Flutter is still saving it. Wait for
    // the enabled control before scrolling or sending a single pointer click.
    const editPhoto=page.getByRole('button',{name:`Foto ${width === 390 ? 1 : 2} bearbeiten`,exact:true,disabled:false});
    await editPhoto.waitFor({state:'visible',timeout:20000});
    await tap(editPhoto);
    await page.getByRole('button',{name:'Foto übernehmen',exact:true}).waitFor({timeout:30000});
    await tap(page.getByRole('button',{name:'Foto übernehmen',exact:true}));
    await page.getByRole('button',{name:'Fotos abgeben',exact:true}).waitFor({timeout:30000});
    const submitButton=await reveal(page.getByRole('button',{name:'Fotos abgeben',exact:true}));
    const buttonBox=await submitButton.boundingBox();
    assert.ok(buttonBox && buttonBox.width >= 260 && buttonBox.width <= 640);
    buttonBoxes[String(width)]=buttonBox;
    await page.screenshot({path:screens+'/photo-cropped-'+width+'.png'});
  }
  if (previewDraftReturn) {
    phase='return-from-local-photo-preview-390';
    await page.setViewportSize({width:390,height:844});
    const button = name => page.getByRole('button',{name,exact:true});
    const photo1 = button('Foto 1 ansehen');
    const photo2 = button('Foto 2 ansehen');
    const close = button('Zurück zu deinen Fotos');
    await photo1.waitFor({state:'visible',timeout:20000});
    const before = page.url();
    assert.equal(uploads.length,0);
    previewOpenCheck=true;
    await tap(photo1);
    await close.waitFor({state:'visible',timeout:20000});
    await tap(close);
    await close.waitFor({state:'hidden',timeout:20000});
    await reveal(photo1);
    // Flutter reports controls outside a horizontal viewport only once visible;
    // scroll the filmstrip, not the entire page, to find the second photo.
    const firstBox=await photo1.boundingBox();
    assert.ok(firstBox);
    await page.mouse.move(firstBox.x+firstBox.width/2,firstBox.y+firstBox.height/2);
    await page.mouse.wheel(250,0);
    await photo2.waitFor({state:'visible',timeout:20000});
    assert.equal(page.url(),before);
    assert.equal(uploads.length,0);
    assert.equal(previewWriteCount,0);
    previewOpenCheck=false;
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
    if (pendingReopen) {
      phase='automatic-double-photo-pending-reopen';
      const dayUrl='/after-school/'+child+'?day='+uploads[0].day;
      const assertPending = async () => {
        const label = text => page.getByLabel(text).or(page.getByText(text));
        const reading = label(/Wir lesen deine Heftseiten/);
        for (let i=0;i<60 && !(await reading.count());i++) {
          await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
          await page.waitForTimeout(100);
        }
        await reveal(label(/Fotos abgegeben/));
        await reveal(reading);
        await reveal(label(/Du kannst die App schließen und später weitermachen/));
        assert.equal(await page.getByRole('button',{name:'Einheit starten',exact:true}).count(),0);
        assert.equal(uploads.length,1);
        assert.equal(prepared.length,1);
        assert.equal(startRequests,0);
      };
      // Keep the first job queued until both browser checks have completed.
      await open(dayUrl);
      await assertPending();
      await page.close();
      page=await ctx.newPage();
      await open(dayUrl);
      await assertPending();
      resumedPending=true;
    }
    if (privatePilot) {
      const notice = /Diese Vorbereitung ist für dein Konto gerade nicht freigeschaltet/;
      await reveal(page.getByLabel(notice).or(page.getByText(notice)));
      assert.equal(await page.getByRole('button',{name:/Lesen fortsetzen|Erneut vorbereiten/}).count(),0);
    }
    if (pendingReopen || privatePilot) {
      // No page can poll the API while the server processes the upload.
      await page.close();
      assert.equal(ctx.pages().length,0);
    }
    const signal=screens+'/queued-photo.json';
    await writeFile(signal+'.tmp',JSON.stringify({upload:uploads[0],preparation:prepared[0]}),{mode:0o600});
    await rename(signal+'.tmp',signal);
    await expectFile(screens+'/photo-reviewed');
    if (pendingReopen || privatePilot) page=await ctx.newPage();
    if (secondFails) {
      phase='automatic-double-photo-failed';
      await open('/material/'+uploads[0].id);
      const next = /Mach ein neues Foto oder bitte bei Bedarf um Hilfe/;
      const message = page.getByLabel(next).or(page.getByText(next));
      for (let i=0;i<60 && !(await message.count());i++) {
        await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
        await page.waitForTimeout(100);
      }
      await reveal(message);
      const obsolete = /Diese Seite prüfen deine Eltern/;
      assert.equal(await page.getByLabel(obsolete).or(page.getByText(obsolete)).count(),0);
      for (const name of ['Einheit starten','Jetzt lernen','Stimmt, weiter']) {
        assert.equal(await page.getByRole('button',{name,exact:true}).count(),0);
      }
      assert.equal(confirmRequests,0);
      assert.equal(startRequests,0);
      await page.screenshot({path:screens+'/double-photo-failed-390.png'});
      phase='automatic-double-photo-failed-day';
      // The failed check belongs to the submitted day, even after midnight.
      const submittedDay=uploads[0].day;
      const [savedDay]=await Promise.all([
        page.waitForResponse(r=>r.request().method()==='GET' &&
          new URL(r.url()).pathname==='/api/school-days/'+submittedDay),
        open('/after-school/'+child+'?day='+submittedDay),
      ]);
      assert.equal(savedDay.status(),200);
      assert.equal((await savedDay.json()).id,submittedDay);
      const savedWithFailedCheck = /Dein Foto ist gespeichert. Die automatische Prüfung ist fehlgeschlagen/;
      const dayNotice = page.getByLabel(savedWithFailedCheck).or(page.getByText(savedWithFailedCheck));
      for (let i=0;i<60 && !(await dayNotice.count());i++) {
        await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
        await page.waitForTimeout(100);
      }
      await reveal(dayNotice);
      for (const name of ['Lernweg planen','Einheit starten','Jetzt lernen']) {
        assert.equal(await page.getByRole('button',{name,exact:true}).count(),0);
      }
      assert.equal(confirmRequests,0);
      assert.equal(startRequests,0);
      assert.equal(prepared.length,1);
      await page.screenshot({path:screens+'/double-photo-failed-day-390.png'});
    } else if (automaticDouble) {
      phase='automatic-double-photo-ready';
      await expectFile(screens+'/mixed-ready-id');
      readyUnit=(await readFile(screens+'/mixed-ready-id','utf8')).trim();
      assert.match(readyUnit,/^[a-f0-9]{32}$/);
      await open('/after-school/'+child+'?day='+uploads[0].day);
      const initial = privatePilot && page.waitForResponse(r=>r.request().method()==='GET'
        && new URL(r.url()).pathname==='/api/units/'+readyUnit);
      if (initial) initial.catch(()=>{});
      await tap(page.getByRole('button',{name:'Weiterlernen',exact:true}));
      await page.waitForURL(base+'/unit/'+readyUnit,{timeout:30000});
      await reveal(page.getByRole('button',{name:'Einheit starten',exact:true}));
      assert.equal(confirmRequests,0);
      assert.equal(startRequests,0);
      assert.equal(prepared.length,1);
      await page.screenshot({path:screens+'/double-photo-ready-390.png'});
      if (pendingReopen) {
        const started = page.waitForResponse(r=>r.request().method()==='POST'
          && new URL(r.url()).pathname==='/api/units/'+readyUnit+'/start');
        started.catch(()=>{});
        await tap(page.getByRole('button',{name:'Einheit starten',exact:true}));
        assert.equal((await started).status(),200);
        assert.equal(startRequests,1);
      }
      if (privatePilot) await answerPrivateRound(initial);
      if (solveMixed) await solveReadyMixed();
    } else {
    const uploadedDay = '/after-school/' + child + '?day=' + uploads[0].day;
    await open(uploadedDay);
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
    if (readyMixed) {
      if (browserParent) await reviewAsParent(uploads[0]);
      phase='mixed-package-request';
      await writeFile(screens+'/review-seen','',{mode:0o600});
      await expectFile(screens+'/photo-confirmed');
      // Continue this upload's day, not the current day after a midnight rollover.
      await open(uploadedDay);
      const response=page.waitForResponse(r=>r.request().method()==='POST'
        && new URL(r.url()).pathname==='/api/school-days/'+uploads[0].day+'/prepare');
      response.catch(()=>{});
      await tap(page.getByRole('button',{name:/Im Hintergrund vorbereiten$/}));
      assert.equal((await response).status(),202);
      assert.equal(mixedPackages.length,1);
      const queued=screens+'/queued-mixed-package.json';
      await writeFile(queued+'.tmp',JSON.stringify(mixedPackages[0]),{mode:0o600});
      await rename(queued+'.tmp',queued);
      if (staleSource) {
        phase='mixed-source-changed';
        await expectFile(screens+'/mixed-stale-ready');
        await open('/after-school/'+child+'?day='+uploads[0].day);
        await reveal(visible(/Eine Heftseite wurde geändert/));
        await reveal(visible(/Deine gespeicherten Runden bleiben erhalten/));
        const retry=page.getByRole('button',{name:/Mit den aktuellen Seiten neu vorbereiten/});
        await reveal(retry);
        assert.equal(mixedPackages.length,1);
        assert.equal(await page.getByRole('button',{name:'Einheit starten',exact:true}).count(),0);
        const retried=page.waitForResponse(r=>r.request().method()==='POST'
          && new URL(r.url()).pathname==='/api/school-days/'+uploads[0].day+'/prepare');
        retried.catch(()=>{});
        await tap(retry);
        assert.equal((await retried).status(),202);
        assert.equal(mixedPackages.length,2);
        assert.equal(startRequests,0);
        const retryPath=screens+'/queued-mixed-retry.json';
        await writeFile(retryPath+'.tmp',JSON.stringify(mixedPackages[1]),{mode:0o600});
        await rename(retryPath+'.tmp',retryPath);
      }
      phase='mixed-package-ready';
      await expectFile(screens+'/mixed-ready-id');
      readyUnit=(await readFile(screens+'/mixed-ready-id','utf8')).trim();
      assert.match(readyUnit,/^[a-f0-9]{32}$/);
      await open('/after-school/'+child+'?day='+uploads[0].day);
      await tap(page.getByRole('button',{name:'Weiterlernen',exact:true}));
      await page.waitForURL(base+'/unit/'+readyUnit,{timeout:30000});
      await reveal(page.getByRole('button',{name:'Einheit starten',exact:true}));
      assert.equal(startRequests,0);
      await page.screenshot({path:screens+'/mixed-package-ready-390.png'});
      if (solveMixed || staleSource) await solveReadyMixed();
    }
    }
  }
  console.log(JSON.stringify({passed:true,buttonBoxes,uploads,preparation:prepared[0],readyUnit,
    packages:mixedPackages,reopenedAttempt,
    confirmRequests,startRequests,resumedPending,submitRequests:prepared.length}));
  }
} catch (error) {
  if (page && !page.isClosed() && !phase.endsWith('login')) {
    await page.screenshot({path:screens+'/failure-'+phase+'.png'}).catch(()=>{});
    if (processPhoto && (phase === 'simulated-photo-review' || phase.startsWith('photo-picker-') || phase.startsWith('mixed-package-') || phase.startsWith('mixed-answer-') || phase.startsWith('automatic-double-') || phase==='mixed-source-changed')) {
      const tree = await page.locator('body').ariaSnapshot({timeout:2000}).catch(()=> '');
      const lines = tree.split('\n').filter(line=>/Viertel|Ganzes|markiert|Lösung|Antwort|Kurz erklärt|Bitte warten|Weiter|Erklärung|Foto|Eltern|Startseite|prüf|Lernweg|starten|Etappe|vorbereiten/i.test(line)).slice(0,45);
      await writeFile(screens+'/review-accessibility.txt',lines.join('\n'),{mode:0o600}).catch(()=>{});
    }
  }
  const line=error.stack?.match(/photo_local_browser\.mjs:(\d+):/)?.[1] ?? '0';
  console.error(`photo: ${phase} at ${line}`);
  process.exitCode=1;
} finally {
  try {
    await closeRestrictedBrowserContext(ctx);
  } catch {
    console.error('photo: network-guard at 0');
    process.exitCode=1;
  } finally {
    await browser.close();
  }
}
