// Local-only browser test. The payment event comes from the isolated Python test.
import assert from 'node:assert/strict';
import {writeFile,access,rename} from 'node:fs/promises';
import {chromium} from 'playwright';
import {restrictBrowserNetwork,closeRestrictedBrowserContext} from './browser_network_guard.mjs';
let input='';for await(const part of process.stdin) input+=part;
const {origin,evidence}=JSON.parse(input); const url=new URL(origin);
assert.equal(url.hostname,'127.0.0.1');assert.equal(url.protocol,'http:');assert.ok(url.port);
const browser=await chromium.launch({headless:true,executablePath:'/opt/google/chrome/chrome',args:['--no-sandbox','--disable-background-networking','--disable-sync']});
const ctx=await browser.newContext({viewport:{width:1280,height:960},serviceWorkers:'block'});
await restrictBrowserNetwork(ctx,origin);
const page=await ctx.newPage();
async function open(path){
 await page.goto(origin+path,{waitUntil:'domcontentloaded'});
 await page.waitForSelector('flutter-view');
 await page.locator('flt-semantics-placeholder').evaluateAll(nodes=>nodes.forEach(n=>n.click()));
 await page.waitForTimeout(600);
}
async function tap(l){
 for(let i=0;i<32;i++){
   const b=await l.first().boundingBox({timeout:400}).catch(()=>null);
   if(b && b.y>=0&&b.y+b.height<=960){await page.mouse.click(b.x+b.width/2,b.y+b.height/2);await page.waitForTimeout(280);return;}
   await page.mouse.move(900,760);
   await page.mouse.wheel(0,b&&b.y<0?-410:410);await page.waitForTimeout(80);
 }
 throw Error('Control not visible: '+l);
}
async function type(label,value){
 const l=page.getByRole('textbox',{name:label,exact:true});
 await tap(l);await page.keyboard.type(value);
}
async function screen(name){await page.screenshot({path:evidence+'/'+name+'.png'});}
try {
 await open('/login');
 await type('E-Mail oder Benutzername','parent@example.org');
 await type('Passwort','secure-parent-pass-123');
 const login=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/auth/login');
 await tap(page.getByRole('button',{name:'Anmelden',exact:true}));
 assert.equal((await login).status(),200);
 await page.waitForTimeout(1000);
 await open('/bestellen/start');
 const terms=page.getByRole('checkbox',{name:/Ich akzeptiere die Vertragsbedingungen/});
 const early=page.getByRole('checkbox',{name:/Ich möchte vor Ablauf/});
 const submit=page.getByRole('button',{name:'Zahlungspflichtig bestellen',exact:true});
 await page.getByRole('banner',{name:/Gesamtpreis: 9,90/}).waitFor({state:'attached',timeout:15000});
 await tap(early);await tap(terms);
 const req=page.waitForResponse(r=>r.request().method()==='POST'&&/^\/api\/families\/[^/]+\/orders$/.test(new URL(r.url()).pathname));
 await tap(submit);
 const result=await req;
 assert.equal(result.status(),201);
 const payload=await result.json();
 assert.ok(payload.id);
 await writeFile(evidence+'/browser-order.tmp', JSON.stringify({id:payload.id}));
 await rename(evidence+'/browser-order.tmp', evidence+'/browser-order.json');
 await screen('order-pending');
 for(let i=0;i<120;i++){
    if(await access(evidence+'/confirmed-play-money').then(()=>true,()=>false))break;
    await page.waitForTimeout(250);
 }
 await access(evidence+'/confirmed-play-money');
 await open('/bestellungen');
 let persisted='';
 for(let i=0;i<30;i++){
   persisted=await page.locator('body').ariaSnapshot();
   if(/Zahlung geprüft · freigeschaltet|Bezahlter Tarif aktiv/i.test(persisted))break;
   await page.waitForTimeout(300);
 }
 assert.match(persisted,/Zahlung geprüft · freigeschaltet|Bezahlter Tarif aktiv/i);
 await screen('order-confirmed');
 await writeFile(evidence+'/browser-paid-ok','ok');
} catch(error){console.error(String(error));console.error((await page.locator('body').ariaSnapshot().catch(()=>'' )).slice(0,14000));throw error;}
finally {await closeRestrictedBrowserContext(ctx);await browser.close();}
