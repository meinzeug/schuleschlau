// Invoked only by the opt-in isolated pytest harness. No provider or worker.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {chromium} from 'playwright';
import {restrictBrowserNetwork, closeRestrictedBrowserContext} from './browser_network_guard.mjs';

const input = JSON.parse(readFileSync(0, 'utf8'));
const address = new URL(input.base);
assert.equal(address.protocol, 'http:');
assert.equal(address.hostname, '127.0.0.1');
assert(Number(address.port) >= 1024);
assert.equal(input.parent, 'parent@example.org');
assert.equal(input.parent_password, 'secure-parent-pass-123');
assert.equal(input.child_password, 'secure-child-pass-123');
const browser = await chromium.launch({headless:true, executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
let context, page, phase = 'setup', failure;
const pageErrors = [], mutations = [], serverErrors = [];
const deletionReplies = [];
async function open(path) {
  await page.goto(input.base + path, {waitUntil:'domcontentloaded', timeout:90000});
  await page.waitForSelector('flutter-view', {timeout:90000});
  await page.locator('flt-semantics-placeholder').evaluateAll(nodes => nodes.forEach(node => node.click()));
  await page.waitForTimeout(300);
}
async function tap(locator) {
  const target=locator.first();
  for (let n=0; n<40; n++) {
    const box=await target.count() ? await target.boundingBox().catch(()=>null) : null;
    const bottom = page.viewportSize().width>=720 || await page.getByRole('dialog').count() ? 20 : 95;
    if (box && box.width && box.height && box.y>=0 && box.y+box.height<page.viewportSize().height-bottom) {
      await page.mouse.click(box.x+box.width/2,box.y+box.height/2); await page.waitForTimeout(180); return;
    }
    await page.mouse.move(page.viewportSize().width/2,page.viewportSize().height/2);
    await page.mouse.wheel(0,n===0&&!box?-4000:box&&box.y<0?-300:300); await page.waitForTimeout(130);
  }
  throw new Error('Synthetic control not reachable in '+phase+': '+String(locator));
}
async function type(locator, value) {
  await tap(locator); await page.keyboard.press('Control+A');
  await page.keyboard.type(value,{delay:3}); await page.keyboard.press('Tab'); await page.waitForTimeout(200);
}
async function login(username, width, networkOptions={}) {
  context=await browser.newContext({viewport:{width,height:900}, isMobile:width===390, hasTouch:width===390, serviceWorkers:'block'});
  await restrictBrowserNetwork(context, input.base, {...networkOptions,
    observeResponse: async (request, response) => {
      if (networkOptions.observeResponse) await networkOptions.observeResponse(request, response);
      const path=new URL(request.url()).pathname;
      if (request.method()==='POST' && /\/(?:delete-preview|bulk-delete)$/.test(path)) {
        // Read the guarded route response before Chromium receives it. A route
        // change can otherwise discard Network.getResponseBody immediately.
        deletionReplies.push({path,status:response.status(),data:await response.json()});
      }
    },
  });
  page=await context.newPage(); page.on('pageerror',()=>pageErrors.push(phase));
  page.on('response',r=>{const u=new URL(r.url());if(u.origin===input.base&&u.pathname.startsWith('/api/')&&r.status()>=500)serverErrors.push(u.pathname.replace(/[a-f0-9]{32}/g,':id'));});
  await open('/login');
  await type(page.getByRole('textbox',{name:'E-Mail oder Benutzername',exact:true}),username);
  await type(page.getByLabel('Passwort',{exact:true}),username===input.parent?input.parent_password:input.child_password);
  await tap(page.getByRole('button',{name:'Anmelden',exact:true}));
  await page.waitForURL(input.base+'/app',{timeout:30000});
  page.on('request',r=>{const path=new URL(r.url()).pathname;if(path.startsWith('/api/')&&r.method()!=='GET') mutations.push({path,method:r.method()});});
}
async function api(path) {
  const response=await context.request.get(input.base+'/api'+path,{headers:{'X-Schulpilot-Request':'1'}});
  assert.equal(response.status(),200);return response.json();
}
async function album(child, subject) {
  await open(`/library/${child}`);
  await tap(page.getByRole('button',{name:/^Mathematik(?:,|\s)/s}));
  await page.getByRole('button',{name:/Seite auswählen\s+1 von/}).first().waitFor({timeout:30000});
  const result=await api(`/children/${child}/materials?subject_id=${subject}`);
  return result;
}
async function screenshot(name) { await page.screenshot({path:`${input.screens}/${name}.png`}); }
async function closeContext() {
  // Let the debug web build finish loading local fonts/assets before taking
  // the guarded context offline; aborting an in-flight fetch is still an error.
  if (page && !page.isClosed()) await page.waitForLoadState('networkidle',{timeout:15000});
  const old=context;
  context=undefined;
  await closeRestrictedBrowserContext(old);
}
async function pageAction(label) {
  if (page.viewportSize().width < 720) {
    await tap(page.getByRole('button',{name:'Seitenaktionen',exact:true}));
    return page.getByRole('menuitem',{name:label,exact:true});
  }
  return page.getByRole('button',{name:label,exact:true});
}
async function checkSchoolStages() {
  const {child,day,stages}=input.schoolStages;
  for (const id of [child,day,...stages.map(x=>x.unit)]) assert(/^[a-f0-9]{32}$/.test(id));
  assert.equal(stages.length,2);
  assert.notEqual(stages[0].unit,stages[1].unit);
  phase='school-stages';
  await login('test-child',390);
  const target='/after-school/'+child+'?day='+day;
  const path='/school-days/'+day+'/study-path';
  for (const stage of stages) {
    await open(target);
    const plan=await api(path);
    const saved=plan.blocks.find(b=>b.id===stage.block);
    assert.equal(saved.unit_id,stage.unit);
    assert.equal(saved.status,'ready');
    assert.equal(saved.question_count,5);
    await tap(page.getByText('Alle Lernschritte',{exact:true}));
    const stageButton = page.getByRole('button',{name:stage.title+' Bereit',exact:true});
    await stageButton.waitFor({timeout:30000});
    await tap(stageButton);
    await page.waitForURL(input.base+'/unit/'+stage.unit,{timeout:30000});
    await open('/unit/'+stage.unit);
    const unit=await api('/units/'+stage.unit);
    assert.equal(unit.id,stage.unit);
    assert.equal(unit.questions.length,5);
  }
  assert(!mutations.some(x=>x.path.includes('/blocks/') || x.path.endsWith('/prepare') || x.path.endsWith('/start')),
    JSON.stringify(mutations));
  assert.deepEqual(serverErrors,[]);
  assert.deepEqual(pageErrors,[]);
  process.stdout.write('Two automatically prepared school stages opened in the child browser\n');
}

async function checkSchoolStageAnswer() {
  const {child,day,stages}=input.schoolStages;
  assert.equal(stages.length,2);
  for (const id of [child,day,...stages.flatMap(x=>[x.block,x.unit])]) assert(/^[a-f0-9]{32}$/.test(id));
  assert.notEqual(stages[0].unit,stages[1].unit);
  const [first,second]=stages;
  const target='/after-school/'+child+'?day='+day;
  const planPath='/school-days/'+day+'/study-path';
  const unitPath=stage=>'/units/'+stage.unit;
  const button=name=>page.getByRole('button',{name,exact:typeof name==='string'});
  const apiMutation=(stage,suffix,method='POST')=>({path:'/api'+unitPath(stage)+suffix,method});
  const heartbeat=apiMutation(first,'/heartbeat');
  const draft=apiMutation(first,'/learning-session/draft','PUT');
  const sameMutation=(a,b)=>a.path===b.path && a.method===b.method;
  function expectMutations(from,expected,allow=[]) {
    const actual=mutations.slice(from).filter(entry=>!allow.some(item=>sameMutation(entry,item)));
    assert.deepEqual(actual,expected,phase);
  }
  const notice='Dein Lernstand könnte sich seit der Vorbereitung geändert haben. Du kannst diese Runde trotzdem machen.';
  const changedText=()=>page.getByText(notice,{exact:true}).or(page.getByLabel(notice,{exact:true}));
  function checkObservation(unit,changed) {
    assert.equal(unit.practice_evidence_may_have_changed,changed ? true : undefined);
    assert(!/automatic_evidence_observation|practice-evidence-marker/.test(JSON.stringify(unit)));
  }
  async function expectNotice(unit) {
    checkObservation(unit,true);
    const label=changedText();
    await label.waitFor({timeout:25000});
    const box=await label.boundingBox();
    const {width,height}=page.viewportSize();
    assert(box && box.width>0 && box.height>0 && box.x>=0 && box.y>=0 &&
      box.x+box.width<=width && box.y+box.height<=height,'notice must fit in the viewport');
  }
  async function openStage(stage) {
    await open(target);
    const plan=await api(planPath);
    const block=plan.blocks.find(b=>b.id===stage.block);
    assert.equal(block.unit_id,stage.unit);
    assert.equal(block.status,'ready');
    assert.equal(block.question_count,5);
    await tap(page.getByText('Alle Lernschritte',{exact:true}));
    await tap(button(stage.title+' Bereit'));
    await page.waitForURL(input.base+'/unit/'+stage.unit,{timeout:30000});
    await button('Einheit starten').waitFor({timeout:30000});
    const unit=await api(unitPath(stage));
    assert.equal(unit.id,stage.unit);
    assert.equal(unit.status,'not_started');
    assert.equal(unit.questions.length,5);
    assert(unit.questions.every(q=>q.attempts.length===0));
    return unit;
  }
  async function tapLearningControl(locator,{body=false}={}) {
    // The learning room's fixed primary action lives below notebook controls.
    // Wait for body input to clear the room's sticky header and action bar.
    const top=body ? 165 : 0;
    const bottom=body ? 675 : page.viewportSize().height-1;
    let previous=null;
    for(let i=0;i<60;i++) {
      const box=await locator.boundingBox({timeout:500}).catch(()=>null);
      const center=box && box.y+box.height/2;
      if(box?.width && box.height && center>=top && center<bottom) {
        if(previous && Math.abs(center-previous.y-previous.height/2)<1 && Math.abs(box.x-previous.x)<1) {
          if(body) await page.touchscreen.tap(box.x+box.width/2,center);
          else await page.mouse.click(box.x+box.width/2,center);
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
    throw new Error('Unreachable learning control during '+phase+': '+locator);
  }
  async function clickAndVerify(control,mutation) {
    const received=page.waitForResponse(r=>{
      const url=new URL(r.url());
      return url.origin===input.base && url.pathname===mutation.path && r.request().method()===mutation.method;
    },{timeout:30000});
    received.catch(()=>{}); // Preserve an earlier UI/tap error on rejection.
    await tapLearningControl(control);
    const response=await received;
    assert.equal(response.status(),200,mutation.path);
  }

  phase='school-stage-answer-open-first';
  await login('test-child',390);
  const firstUnit=await openStage(first);
  checkObservation(firstUnit,false);
  checkObservation(await api(unitPath(second)),false);
  assert.equal(await changedText().count(),0);
  expectMutations(0,[]);
  const question=firstUnit.questions[0];
  assert.equal(question.id,'q1');
  assert.equal(question.type,'choice');
  assert(question.options.includes('Ein Stern'));

  phase='school-stage-answer-explicit-start';
  const start=apiMutation(first,'/start');
  await clickAndVerify(button('Einheit starten'),start);
  assert.equal((await api(unitPath(first))).status,'active');
  expectMutations(0,[start],[heartbeat]);

  phase='school-stage-answer-explicit-intro';
  let cursor=mutations.length;
  const intro=button(/^(Erst selbst probieren|Weiter zu den Übungen)$/);
  await intro.waitFor({timeout:30000});
  const checksFirst=await button('Erst selbst probieren').count()===1;
  const enter=apiMutation(first,checksFirst
    ? '/learning-session/action' : '/introduction');
  await clickAndVerify(intro,enter);
  // The explicit practice action can set up its blank answer draft.
  expectMutations(cursor,[enter],[heartbeat,draft]);

  phase='school-stage-answer-save';
  cursor=mutations.length;
  await page.getByText(question.prompt,{exact:true}).first().waitFor({timeout:30000});
  const option=page.getByRole('radio',{name:'Ein Stern',exact:true});
  for(let tries=0; tries<4 && await option.getAttribute('aria-checked')!=='true'; tries++) await tapLearningControl(option,{body:true});
  assert.equal(await option.getAttribute('aria-checked'),'true');
  const answer=apiMutation(first,'/questions/'+question.id+'/answer');
  const submit=button('Antwort prüfen').and(page.locator(':not([aria-disabled="true"])'));
  await submit.waitFor({timeout:30000});
  await clickAndVerify(submit,answer);
  await page.getByText('Richtig!',{exact:true}).last().waitFor({timeout:30000});
  expectMutations(cursor,[answer],[heartbeat,draft]);
  const saved=(await api(unitPath(first))).questions.flatMap(q=>q.attempts);
  assert.equal(saved.length,1);
  assert.equal(saved[0].answer,'Ein Stern');
  assert.equal(saved[0].outcome,'correct');
  assert.equal(saved[0].assisted,false);
  assert.match(saved[0].id,/^[a-f0-9]{32}$/);

  phase='school-stage-answer-reload';
  cursor=mutations.length;
  await page.reload({waitUntil:'domcontentloaded'});
  await page.waitForSelector('flutter-view',{timeout:90000});
  await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(node=>node.click()));
  await page.getByText('Richtig!',{exact:true}).last().waitFor({timeout:30000});
  await button('Weiter').waitFor({timeout:30000});
  const reloaded=await api(unitPath(first));
  assert.equal(reloaded.status,'active');
  assert.deepEqual(reloaded.questions.flatMap(q=>q.attempts),saved);
  expectMutations(cursor,[],[heartbeat]);

  phase='school-stage-answer-open-next';
  cursor=mutations.length;
  const secondUnit=await openStage(second);
  assert.notEqual(secondUnit.questions[0].prompt,question.prompt);
  await expectNotice(secondUnit);
  const plan=await api(planPath);
  assert.equal(plan.blocks.find(b=>b.id===first.block).completed_questions,1);
  assert.equal(plan.blocks.find(b=>b.id===second.block).completed_questions,0);
  // Check a separate signed-in desktop context before starting anything.
  await closeContext();
  expectMutations(cursor,[],[heartbeat]);
  phase='school-stage-change-notice-desktop';
  cursor=mutations.length;
  await login('test-child',1280);
  const desktop=await openStage(second);
  await expectNotice(desktop);
  assert.deepEqual((await api(unitPath(first))).questions.flatMap(q=>q.attempts),saved);
  await closeContext();
  expectMutations(cursor,[]);
  assert.deepEqual(serverErrors,[]);
  assert.deepEqual(pageErrors,[]);
  process.stdout.write('One school stage answer persisted after reload; already prepared next stage opened without starting\n');
}

async function checkAutomatic() {
  const {state, child, source, job}=input.automatic;
  assert(['blocked','ready','materialized','pending','queued','running','failed'].includes(state));
  for (const id of [child,source]) assert(/^[a-f0-9]{32}$/.test(id));
  if(state==='pending') assert.equal(job,null);
  else assert(/^[a-f0-9]{32}$/.test(job));
  phase='automatic-'+state;
  await login('test-child',state==='running' ? 1280 : 390);
  const target=state==='blocked' ? '/material/'+source : '/learning-preparation/'+child+'/'+job;
  const jobPath='/api/jobs/'+job;
  const jobsRequested=[];
  page.on('request',r=>{
    const path=new URL(r.url()).pathname;
    if(path.startsWith('/api/jobs/')) jobsRequested.push([path,r.method()]);
  });
  await open('/learn/'+child+'/subject/'+input.subject_id);
  if(state==='pending') {
    const waiting=page.getByLabel(/Runde wartet auf Vorbereitung/);
    await waiting.waitFor({timeout:25000});
    await tap(waiting);
    assert.equal(page.url(),input.base+'/learn/'+child+'/subject/'+input.subject_id);
    await closeContext();
    assert.deepEqual([jobsRequested,mutations,pageErrors,serverErrors],[[],[],[],[]]);
    return;
  }
  if(state==='materialized') {
    const {unit,oldUnit}=input.automatic;
    for (const id of [unit,oldUnit]) assert(/^[a-f0-9]{32}$/.test(id));
    const actualCard=page.getByRole('button',{name:/Nenner aus dem gewählten Heftstoff.*3 Aufgaben.*Runde starten/s});
    for (let visit=0;visit<2;visit++) {
      if(visit) await open('/learn/'+child+'/subject/'+input.subject_id);
      await actualCard.waitFor({timeout:25000});
      assert.equal(await actualCard.count(),1);
      assert.equal(await page.getByRole('button',{name:/Runde vorbereiten/}).count(),0);
    }
    const receipt=await api('/jobs/'+job);
    assert.equal(receipt.status,'completed');
    assert.equal(receipt.result?.unit_id,unit);
    const prepared=await api('/units/'+unit);
    assert.equal(prepared.status,'not_started');
    assert.equal(prepared.active_seconds_approx,0);
    const previous=await api('/units/'+oldUnit);
    assert.equal(previous.status,'completed');
    assert.equal(previous.active_seconds_approx,87);
    assert.deepEqual(previous.questions.flatMap(q=>q.attempts).map(a=>a.answer),['13']);
    assert.deepEqual(mutations,[]);
    assert.deepEqual(pageErrors,[]);
    assert.deepEqual(serverErrors,[]);
    await closeContext();
    return;
  }
  const label={
    blocked:/Vorbereitung angehalten.*Heftseite ansehen/,
    ready:/Runde ist bereit/,
    queued:/Runde wartet auf Vorbereitung/,
    running:/Deine Runde entsteht/,
    failed:/Vorbereitung angehalten/,
  }[state];
  const card=page.getByRole('button',{name:label});
  await card.waitFor({timeout:25000});
  if(state==='blocked') assert.equal(await page.getByRole('button',{name:/Runde ist bereit/}).count(),0);
  const receiptPath=state==='blocked' ? '/api/materials/'+source : jobPath;
  const [receipt]=await Promise.all([
    page.waitForResponse(r=>new URL(r.url()).pathname===receiptPath&&r.request().method()==='GET',{timeout:25000}),
    tap(card),
  ]);
  assert.equal(receipt.status(),200);
  await page.waitForURL(input.base+target,{timeout:25000});
  if(['queued','running','failed'].includes(state)) {
    const details=await receipt.json();
    assert.equal(details.status,state);
    assert.equal(details.result,null);
    const heading={queued:'Deine Runde wartet.',running:'Deine Runde entsteht …',
      failed:'Diese Runde konnte nicht vorbereitet werden.'}[state];
    const title=page.getByText(heading,{exact:true}).or(page.getByLabel(heading,{exact:true}));
    await title.waitFor({timeout:25000});
    assert.equal(await page.getByRole('button',{name:'Los geht’s',exact:true}).count(),0);
    if(state==='failed') {
      assert.equal(details.notebook_retry_material_id,source);
      await open(target);
      await title.waitFor({timeout:25000});
      const [material]=await Promise.all([
        page.waitForResponse(r=>new URL(r.url()).pathname==='/api/materials/'+source&&r.request().method()==='GET'),
        tap(page.getByRole('button',{name:'Heftseite ansehen',exact:true})),
      ]);
      assert.equal(material.status(),200);
      await page.waitForURL(input.base+'/material/'+source,{timeout:25000});
      assert(jobsRequested.length>=2);
    }
    assert(jobsRequested.every(([path,method])=>path===jobPath&&method==='GET'));
  }
  if(state==='blocked') {
    assert.deepEqual(jobsRequested,[]);
    const [oldJob]=await Promise.all([
      page.waitForResponse(r=>new URL(r.url()).pathname===jobPath&&r.request().method()==='GET',{timeout:25000}),
      open('/learning-preparation/'+child+'/'+job),
    ]);
    assert.equal(oldJob.status(),200);
    const held=await oldJob.json();
    assert.equal(held.result,null);
    assert.deepEqual(held.notebook_hold,{material_id:source});
    await page.getByRole('button',{name:'Status neu laden',exact:true}).waitFor({timeout:25000});
    assert.equal(await page.getByRole('button',{name:'Los geht’s',exact:true}).count(),0);
    await tap(page.getByRole('button',{name:'Heftseite ansehen',exact:true}));
    await page.waitForURL(input.base+'/material/'+source,{timeout:25000});
  }
  await closeContext();
  assert.deepEqual(mutations,[]);
  assert.deepEqual(pageErrors,[]);
  assert.deepEqual(serverErrors,[]);
}

async function observeDeletion(action, suffix) {
  const count=deletionReplies.length;
  const [response]=await Promise.all([
    page.waitForResponse(r=>new URL(r.url()).pathname.endsWith(suffix)&&r.request().method()==='POST'),
    tap(action),
  ]);
  assert.equal(response.status(),200);
  assert.equal(deletionReplies.length,count+1);
  const stored=deletionReplies[count];
  assert.equal(stored.path,new URL(response.url()).pathname);
  assert.equal(stored.status,200);
  return stored.data;
}

async function checkNotebook() {
  phase='parent-preview';await login(input.parent,390);
  const child=input.children[0], subject=input.subject_id;
  const list=await album(child,subject);assert.equal(list.total,5);
  const deleteAction=await pageAction('Heftseite löschen');
  const data=await observeDeletion(deleteAction,'/delete-preview');
  assert.equal(data.count,1);assert.equal(data.unit_count,1);assert.equal(data.answer_count,1);
  await page.getByText('Heftseite löschen?',{exact:true}).waitFor();
  const previewText=await page.locator('flt-semantics-host').innerText();
  assert(previewText.includes('1 verknüpfte Lernrunde'));
  assert(previewText.includes('1 gespeichertem Antwortversuch'));
  await screenshot('parent-delete-preview-390');
  await tap(page.getByRole('button',{name:'Abbrechen',exact:true}));
  assert.equal((await api(`/children/${child}/materials?subject_id=${subject}`)).total,5);
  const rereadBefore=mutations.length;
  await tap(await pageAction('Mit KI neu lesen'));
  await tap(page.getByRole('button',{name:'Abbrechen',exact:true}));
  assert.equal(mutations.length,rereadBefore,'cancelled reread must not create a job');
  await closeContext();

  for (const [index,width,multiple] of [[0,390,false],[1,1280,true]]) {
    phase='child-'+width;
    await login(index?'notebook-browser-second':'test-child',width);
    const id=input.children[index], viewed=[];
    page.on('response',r=>{const path=new URL(r.url()).pathname;if(r.status()===200&&path.endsWith('/image'))viewed.push(path.split('/').at(-2));});
    const own=await album(id,subject);assert.equal(own.total,5);
    for(let n=0;n<4;n++) {
      await tap(page.getByRole('button',{name:'Nächste Seite',exact:true}));
      await page.getByRole('button',{name:new RegExp('Seite auswählen\\s+'+(n+2)+' von 5')}).first().waitFor();
    }
    for(let n=0;n<30&&!input.pages[index].every(p=>viewed.includes(p.id));n++) await page.waitForTimeout(200);
    assert(input.pages[index].every(p=>viewed.includes(p.id)),'each synthetic image must be fetched');
    await screenshot('child-album-'+width);
    const sibling=await context.request.get(input.base+'/api/materials/'+input.pages[1-index][0].id+'/image',{headers:{'X-Schulpilot-Request':'1'}});
    assert([403,404].includes(sibling.status()));
    // Confirmed pages must not offer child deletion; server checks it as well.
    if(width<720) {
      await tap(page.getByRole('button',{name:'Seitenaktionen',exact:true}));
      assert.equal(await page.getByRole('menuitem',{name:'Heftseite löschen',exact:true}).count(),0);
      await page.mouse.click(5, 5);
      await page.getByRole('menu',{name:'Popup menu'}).waitFor({state:'hidden'});
    } else {
      assert.equal(await page.getByRole('button',{name:'Heftseite löschen',exact:true}).count(),0);
    }
    const current=own.items[4];
    let requestBody;
    page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname.endsWith('/units'))requestBody=r.postDataJSON();});
    await tap(page.getByRole('button',{name:'Übungen zu dieser Heftseite erstellen',exact:true}));
    if(multiple){
      await tap(page.getByText('Weitere Heftseiten hinzufügen',{exact:true}));
      const extra=own.items.find(row=>row.id!==current.id);
      await tap(page.getByRole('checkbox',{name:new RegExp(extra.topic,'i')}));
    }
    await screenshot('child-sources-'+width);
    await tap(page.getByRole('button',{name:'Runde vorbereiten',exact:true}));
    await page.waitForURL(new RegExp('/learning-preparation/'+id+'/'),{timeout:30000});
    assert.equal(requestBody.material_id,current.id);
    assert.equal(requestBody.notebook_sources.length,multiple?2:1);
    for(const ref of requestBody.notebook_sources){const match=own.items.find(row=>row.id===ref.id);assert(match);assert.equal(ref.revision,match.revision);}
    await closeContext();
  }
  phase='child-unconfirmed-delete';await login('notebook-browser-third',390);
  const third=input.children[2];
  assert.equal((await album(third,subject)).total,1);
  const thirdDelete=await pageAction('Heftseite löschen');
  assert.equal((await observeDeletion(thirdDelete,'/delete-preview')).count,1);
  await page.getByText('Heftseite löschen?',{exact:true}).waitFor();
  const deletion=await observeDeletion(page.getByRole('button',{name:'Heftseite löschen',exact:true}),'/bulk-delete');
  assert.equal(deletion.deleted_count,1);
  const missing=await context.request.get(input.base+'/api/materials/'+input.unconfirmed_id+'/image',{headers:{'X-Schulpilot-Request':'1'}});
  assert([403,404].includes(missing.status()));

  // A separate artificial child has five photos and 42 text pages. Abort one
  // real browser request before it reaches the local server, then retry only
  // through the UI. The global network guard remains installed throughout.
  await closeContext();
  phase='many-pages-network-recovery';
  const many=input.many_child;
  let interrupted=0;
  await login('notebook-browser-many',390,{abortRequest:request=>{
    const url=new URL(request.url());
    if(!interrupted&&request.method()==='GET'&&url.pathname===`/api/children/${many}/materials`) {
      interrupted++;
      return true;
    }
    return false;
  }});
  const beforeBrowse=mutations.length, materialQueries=[];
  page.on('request',request=>{
    const url=new URL(request.url());
    if(url.origin===input.base&&url.pathname===`/api/children/${many}/materials`) materialQueries.push(url);
  });
  await open(`/library/${many}`);
  await tap(page.getByRole('button',{name:/^Mathematik(?:,|\s)/s}));
  await page.getByRole('button',{name:'Erneut laden',exact:true}).waitFor({timeout:30000});
  assert.equal(interrupted,1);
  await tap(page.getByRole('button',{name:'Erneut laden',exact:true}));
  await page.getByRole('button',{name:/Seite auswählen\s+1 von 47/}).first().waitFor({timeout:30000});
  for(let n=1;n<=20;n++) {
    await tap(page.getByRole('button',{name:'Nächste Seite',exact:true}));
    await page.getByRole('button',{name:new RegExp('Seite auswählen\\s+'+(n+1)+' von 47')}).first().waitFor({timeout:30000});
  }
  assert(materialQueries.some(url=>url.searchParams.get('page')==='2'), 'page 21 must fetch the second server page');
  await tap(page.getByRole('button',{name:'Hefteroptionen',exact:true}));
  await tap(page.getByText('Im Hefter suchen',{exact:true}));
  await type(page.getByRole('textbox',{name:'In diesem Hefter suchen'}),'Künstliche Zusatzseite 12');
  await tap(page.getByRole('button',{name:'Suchen',exact:true}));
  await page.getByRole('button',{name:/Seite auswählen\s+1 von 1/}).first().waitFor({timeout:30000});
  assert(materialQueries.some(url=>url.searchParams.get('q')==='Künstliche Zusatzseite 12'));
  const other=await context.request.get(input.base+'/api/materials/'+input.pages[0][0].id+'/image',{headers:{'X-Schulpilot-Request':'1'}});
  assert([403,404].includes(other.status()));
  assert.equal(mutations.length,beforeBrowse,'browsing, retry and search must stay read-only');
  assert.deepEqual(pageErrors,[]);
  assert.deepEqual(serverErrors,[], 'Synthetic local API 5xx');
  assert.equal(mutations.filter(x=>x.path.endsWith('/units')).length,2);
  assert.equal(mutations.filter(x=>x.path.endsWith('/delete-preview')).length,2);
  assert.equal(mutations.filter(x=>x.path.endsWith('/bulk-delete')).length,1);
  assert(!mutations.some(x=>/\/reprocess$/.test(x.path)));
  process.stdout.write('Isolated notebook browser checks passed\n');
}

try {
  if(input.schoolStages?.solve) await checkSchoolStageAnswer();
  else if(input.schoolStages) await checkSchoolStages();
  else if(input.automatic) await checkAutomatic(); else await checkNotebook();
} catch (error) {
  const semantics = await page?.locator('body').ariaSnapshot().catch(() => 'unavailable');
  process.stderr.write(`Synthetic phase ${phase}: ${(semantics ?? '').slice(0, 2500)}\n`);
  failure = error;
} finally {
  if(serverErrors.length)process.stderr.write('Synthetic API 5xx: '+JSON.stringify(serverErrors)+'\n');
  try { await closeRestrictedBrowserContext(context); } catch (error) {
    failure = failure ? new AggregateError([failure, error], 'Browser check and cleanup failed') : error;
  } finally { await browser.close(); }
}
if (failure) {
  const summarize=error=>error instanceof AggregateError
    ? `${error.message}: ${error.errors.slice(0, 5).map(summarize).join('; ')}`
    : String(error?.message ?? error).slice(0, 600);
  process.stderr.write(`Synthetic browser failure in ${phase}: ${summarize(failure)}\n`);
  process.exitCode=1;
}
