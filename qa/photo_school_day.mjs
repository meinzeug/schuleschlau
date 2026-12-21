// Local photo journeys. Flutter owns all application writes.
import assert from 'node:assert/strict';

export async function photoSchoolDay(input, ui) {
  const {login, open, reload, observe, tap, type, button, field, text, step, writes} = ui;
  const root='/api/children/'+input.child;
  const today=root+'/school-day/today';
  let page=await login(390);
  const once=suffix=>assert.equal(writes.filter(p=>p.endsWith(suffix)).length,1);
  if (input.photoDay==='upload') {
    step('capture');
    const capture=button(/^Heutige (Heftseiten|Seiten scannen)/);
    await capture.waitFor();
    const day=await observe('POST',today,()=>tap(capture,65,90),201);
    step('picker');
    const select=button('Fotos auswählen');
    await select.waitFor();
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),tap(select,65,90)]);
    const photos=[input.screens+'/artificial-day.jpg'];
    if (input.mathPhotos) photos.push(input.screens+'/second-page.jpg');
    await chooser.setFiles(photos);
    step('crop');
    const edit=page.getByRole('button',{name:'Foto 1 bearbeiten',exact:true,disabled:false});
    await edit.waitFor();
    await tap(edit,65,90);
    await tap(button('Foto übernehmen'));
    step('submit-photo');
    const path='/api/school-days/'+day.id+'/prepare';
    const [material,queued]=await Promise.all([
      observe('POST',root+'/materials',async()=>{},201),
      observe('POST',path,()=>tap(button('Fotos abgeben'),65,90),202),
    ]);
    assert.equal(queued.preparation.phase,'extract');
    assert.equal(queued.preparation.status,'processing');
    once('/auth/login'); once(today); once('/prepare');
    assert.equal(writes.filter(p=>p.endsWith('/materials')).length,photos.length);
    assert(!writes.some(p=>/\/(start|answer|confirm|preferences)$/.test(p)));
    return {day:day.id,page:material.id,first:queued.preparation.job.id};
  }

  if (input.photoDay==='math') {
    step('math-home');
    await button(/^(Jetzt lernen|Weiterlernen)$/).waitFor();
    const {day,unit,nextUnit,question}=input;
    const source='/after-school/'+input.child+'?day='+day;
    const first='/api/units/'+unit;
    async function openStep(index,id) {
      step('plan-'+index);
      const plan=await observe('GET','/api/school-days/'+day+'/study-path',()=>open(source));
      assert.equal(plan.total_questions,8);
      assert.equal(plan.ready_questions,8-index);
      assert.equal(plan.completed_questions,index);
      assert.deepEqual(plan.blocks.map(b=>b.question_count),[4,4]);
      assert.deepEqual(plan.blocks.map(b=>b.unit_id),[unit,nextUnit]);
      const block=plan.blocks[index];
      assert.equal(block.status,'ready');
      step('select-'+index);
      await tap(text('Alle Lernschritte'),60,90);
      assert.equal(plan.blocks[0].title,plan.blocks[1].title);
      const option=(n,status)=>page.getByRole('button',{name:`Schritt ${n} · ${block.title} ${status}`,exact:true});
      await option(1,index===0 ? 'Bereit' : '1 von 4 bearbeitet').waitFor();
      const current=option(index+1,'Bereit');
      await current.waitFor();
      const saved=await observe('GET','/api/units/'+id,()=>tap(current,60,90));
      assert.equal(saved.status,'not_started');
      assert.equal(saved.questions.length,4);
      assert(saved.questions.every(q=>q.attempts.length===0 && !('answer' in q)));
      await button('Einheit starten').waitFor();
      return saved;
    }

    await openStep(0,unit);
    assert.deepEqual(writes,['/api/auth/login']);
    step('math-start');
    const started=await observe('POST',first+'/start',()=>tap(button('Einheit starten')));
    step('math-introduction');
    assert.equal(started.introduction_seen,false);
    const begin=button('Erst selbst probieren');
    await begin.waitFor();
    // Read past Flutter's 900 ms autosave before taking the first action.
    await page.waitForTimeout(1200);
    assert(!writes.includes(first+'/learning-session/draft'));
    await observe('POST',first+'/learning-session/action',()=>tap(begin));
    step('fraction');
    const [n,d]=question.answer.split('/');
    await field('Zähler').waitFor();
    assert(!writes.includes(first+'/learning-session/draft'));
    await type(field('Zähler'),n,135,180);
    await type(field('Nenner'),d,135,180);
    step('math-submit');
    const saved=await observe('POST',first+'/questions/'+question.id+'/answer',()=>tap(button('Antwort prüfen')));
    assert.equal(saved.outcome,'correct');
    await text('Richtig!').waitFor();

    page=await login(1280);
    step('math-reopen');
    const resumed=await observe('GET',first,()=>tap(button('Rückmeldung ansehen'),50,90));
    assert.equal(resumed.pending_feedback.attempt_id,saved.attempt_id);
    assert.deepEqual(resumed.questions.flatMap(q=>q.attempts.map(a=>a.id)),[saved.attempt_id]);
    await text('Richtig!').waitFor();
    await button('Weiter').waitFor();
    const next=await openStep(1,nextUnit);
    assert.equal(next.practice_evidence_may_have_changed,true);
    await text(/Dein Lernstand könnte sich seit der Vorbereitung geändert haben/).waitFor();
    assert.equal(writes.filter(p=>p.endsWith('/auth/login')).length,2);
    once('/start'); once('/answer');
    assert(!writes.some(p=>/\/(prepare|today|materials|confirm|preferences|acknowledge)$/.test(p)));
    return {attempt:saved.attempt_id};
  }

  assert.equal(input.photoDay,'solve');
  const {day,unit,questions}=input;
  assert.equal(questions.length,2);
  const path='/api/units/'+unit;
  step('reopen-day');
  const read=await observe('GET','/api/school-days/'+day,()=>open('/after-school/'+input.child+'?day='+day));
  assert.equal(read.id,day);
  assert.equal(read.preparation.status,'ready');
  await button('Weiterlernen').waitFor();
  const ready=await observe('GET',path,()=>tap(button('Weiterlernen'),55,90));
  assert.equal(ready.status,'not_started');
  assert(ready.questions.every(q=>q.attempts.length===0));
  assert.equal(writes.length,1);
  step('start');
  const started=await observe('POST',path+'/start',()=>tap(button('Einheit starten')));
  if (!started.introduction_seen) await tap(button(/^(Erst selbst probieren|Weiter zu den Übungen)$/));
  const attempts=[];
  for (const [i,q] of questions.entries()) {
    step('question-'+i);
    const answer=field('Deine Antwort');
    if (i===1) {
      const bridge=button('Erklärung ansehen');
      await answer.or(bridge).first().waitFor();
      if (await bridge.isVisible()) {
        await tap(bridge);
        await tap(button('Weiter üben'));
      }
    }
    await answer.waitFor();
    const question=path+'/questions/'+q.id;
    if (i===0 && input.hint) {
      step('hint');
      await observe('POST',question+'/hint',()=>tap(button('Hilfe')));
    }
    step('type-'+i);
    await type(answer,q.answer,145,185);
    step('answer-'+i);
    const saved=await observe('POST',question+'/answer',()=>tap(button('Antwort prüfen')));
    assert.equal(saved.outcome,i===1 && input.uncertain ? 'uncertain' : 'correct');
    assert.match(saved.attempt_id,/^[a-f0-9]{32}$/);
    attempts.push(saved.attempt_id);
    step('feedback-'+i);
    const next=button(i===0 ? 'Weiter' : 'Ergebnis ansehen');
    await next.waitFor();
    const resumed=await observe('GET',path,reload);
    assert.equal(resumed.pending_feedback.attempt_id,saved.attempt_id);
    assert.deepEqual(resumed.questions.flatMap(q=>q.attempts.map(a=>a.id)),attempts);
    assert.equal(resumed.status,i===0 ? 'active' : 'completed');
    await next.waitFor();
    await observe('POST',path+'/feedback/acknowledge',()=>tap(next));
  }
  step('result');
  await text('Dein Rückblick').or(text('Runde geschafft!')).first().waitFor();
  once('/auth/login'); once('/start');
  assert.equal(writes.filter(p=>p.endsWith('/answer')).length,2);
  assert.equal(writes.filter(p=>p.endsWith('/hint')).length,Number(input.hint));
  assert(!writes.some(p=>/\/(materials|today|prepare|confirm|preferences)$/.test(p)));
  return {attempts};
}
