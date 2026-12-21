// One part of the opt-in artificial month. Flutter owns all application writes.
import assert from 'node:assert/strict';

export async function photoSchoolDay(input, ui) {
  const {login, open, reload, observe, tap, type, button, field, text, step, writes} = ui;
  const root='/api/children/'+input.child;
  const today=root+'/school-day/today';
  const page=await login(390);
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
    await chooser.setFiles(input.screens+'/artificial-day.jpg');
    step('crop');
    await tap(button('Foto 1 bearbeiten'),65,90);
    await tap(button('Foto übernehmen'));
    step('submit-photo');
    const path='/api/school-days/'+day.id+'/prepare';
    const [material,queued]=await Promise.all([
      observe('POST',root+'/materials',async()=>{},201),
      observe('POST',path,()=>tap(button('Fotos abgeben'),65,90),202),
    ]);
    assert.equal(queued.preparation.phase,'extract');
    assert.equal(queued.preparation.status,'processing');
    once('/auth/login'); once(today); once('/materials'); once('/prepare');
    assert(!writes.some(p=>/\/(start|answer|confirm|preferences)$/.test(p)));
    return {day:day.id,page:material.id,first:queued.preparation.job.id};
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
