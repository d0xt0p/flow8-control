const path = require('node:path');
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
const moduleRoot = process.env.NODE_REPL_NODE_MODULE_DIRS;
const {chromium} = require(moduleRoot ? path.join(moduleRoot, 'playwright') : 'playwright');

(async()=>{
  const root=path.resolve(__dirname,'..'),output=path.join(root,'artifacts');
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH ||
    (process.platform==='win32' ? 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe' : undefined),headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1180}}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(process.env.FLOW8_TEST_URL || pathToFileURL(path.join(root,'preview.html')).href);
    // Every mutation is DEMO-only; this is not a hardware test.
    await page.waitForFunction(()=>document.querySelector('#modeBadge').textContent==='ДЕМОРЕЖИМ');
    assert.equal(await page.locator('.channel-strip').count(),6);
    assert.equal(await page.locator('.snapshot-button').count(),15);
    assert.equal(await page.locator('#layerSelect,#snapshotsJump,#channelMenu,#outputMenu,#metersMenu,.quick-controls').count(),0);
    await page.locator('button[data-bus="mon1"]').click();
    await page.waitForFunction(()=>document.querySelector('#selectedName').textContent==='MON 1 OUT');
    await page.locator('#masterRange').fill('80');
    await page.locator('#masterRange').dispatchEvent('change');
    await page.waitForFunction(()=>state.levels.mon1.cc===80 && !edits.has('mon1'));
    await page.locator('.fader-assembly input').first().fill('42');
    await page.locator('.fader-assembly input').first().dispatchEvent('change');
    await page.waitForFunction(()=>state.parameters.ch1.send_mon1.midi===42);
    await page.locator('button[data-bus="main"]').click();
    await page.locator('.channel-name').first().click();
    assert.equal(await page.locator('#channelDialog').evaluate(d=>d.open),false,'short press must only select');
    await page.locator('.channel-name').first().press('Shift+Enter');
    await page.locator('#channelDialog').waitFor({state:'visible'});
    await page.locator('.parameter-row[data-parameter="phantom"]').getByRole('button',{name:'Включить',exact:true}).click();
    await page.waitForFunction(()=>state.parameters.ch1.phantom.value && state.parameters.ch1.mute.value);
    await page.locator('#channelDialog .dialog-close').click();
    await page.locator('button[data-fx="fx1"]').press('Shift+Enter');
    await page.locator('#control-fx1-preset').selectOption('16');
    await page.waitForFunction(()=>state.parameters.fx1.preset.midi===16);
    await page.locator('#channelDialog .dialog-close').click();
    const initialMute=await page.evaluate(()=>state.parameters.ch1.mute.value);
    await page.locator('#allMute').click();
    await page.waitForFunction(()=>state.mute_groups.fx_requested===true);
    assert.equal(await page.locator('#muteFace').getAttribute('fill'),'#c79a45');
    await page.locator('#allMute').click();
    await page.waitForFunction(()=>state.mute_groups.fx_requested===false);
    await page.locator('#allMute').dispatchEvent('pointerdown',{button:0,clientX:10,clientY:10});
    await page.waitForTimeout(750);
    await page.locator('#allMute').dispatchEvent('pointerup',{button:0});
    await page.locator('#allMute').dispatchEvent('click',{detail:1});
    await page.waitForFunction(()=>state.mute_groups.inputs_restore_available && state.parameters.usb.mute.value);
    assert.equal(await page.locator('#muteFace').getAttribute('fill'),'#b74438');
    assert.equal(await page.evaluate(()=>state.mute_groups.fx_requested),false,'long press must suppress FX toggle');
    await page.locator('#allMute').press('Shift+Enter');
    await page.waitForFunction(v=>!state.mute_groups.inputs_restore_available && state.parameters.ch1.mute.value===v,initialMute);
    await page.locator('#phonesHit').click();
    await page.locator('#phonesRange').fill('180');
    await page.locator('#phonesRange').dispatchEvent('change');
    await page.waitForFunction(()=>state.phones.raw===180 && !edits.has('phones'));
    assert.match(await page.locator('#phonesValue').textContent(),/dB/);
    await page.locator('#phonesDialog .dialog-close').click();
    const before=await page.evaluate(()=>state.commands.filter(c=>c.op==='snapshot').length);
    await page.locator('.snapshot-button[data-slot="15"]').press('Shift+Enter');
    assert.equal(await page.evaluate(()=>state.commands.filter(c=>c.op==='snapshot').length),before,'editor must not recall');
    await page.locator('#snapshotName').fill('Release test');
    page.once('dialog',d=>d.accept());
    await page.locator('#snapshotSave').click();
    await page.waitForFunction(()=>state.snapshot_names[14]==='Release test' && !snapshotBusy);
    await page.locator('#snapshotName').fill('Renamed');
    await page.locator('#snapshotRename').click();
    await page.waitForFunction(()=>state.snapshot_names[14]==='Renamed' && !snapshotBusy);
    page.once('dialog',d=>d.accept());
    await page.locator('#snapshotDelete').click();
    await page.waitForFunction(()=>state.snapshot_names[14]===null && !snapshotBusy);
    await page.locator('#snapshotDialog .dialog-close').click();
    for(const slot of [3,4]){
      await page.locator(`.snapshot-button[data-slot="${slot}"]`).click();
      await page.waitForFunction(n=>state.commands[0].op==='snapshot' && state.commands[0].slot===n,slot);
    }
    assert.equal(await page.locator('.port-hit').count(),4);
    await page.locator('button[data-bus="main"]').click();
    for(const width of [1440,600,390]){
      await page.setViewportSize({width,height:1180});
      await page.locator('.fader-assembly input').first().fill('127');
      await page.locator('.fader-assembly input').first().dispatchEvent('change');
      await page.waitForFunction(()=>state.levels.ch1.cc===127);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`horizontal overflow at ${width}`);
      const gaps=await page.locator('.channel-strip').evaluateAll(rows=>rows.map(row=>row.querySelector('.fader-cap').getBoundingClientRect().top-row.querySelector('.channel-name').getBoundingClientRect().bottom));
      assert(gaps.every(g=>g>0),`fader overlap at ${width}: ${gaps}`);
      await page.screenshot({path:path.join(output,`release-${width}.png`),fullPage:true});
    }
    if(process.env.FLOW8_TEST_URL){
      await page.setViewportSize({width:1440,height:1180});
      await page.locator('.channel-name').first().press('Shift+Enter');
      await page.route('**/api/state',r=>r.abort());
      let posts=0;page.on('request',r=>{if(r.method()==='POST')posts++;});
      await page.evaluate(()=>{
        const input=document.querySelector('.fader-assembly input');input.value=50;
        input.dispatchEvent(new Event('input',{bubbles:true}));socket.close();
      });
      await page.waitForFunction(()=>document.querySelector('#masterRange').disabled);
      await page.waitForTimeout(150);
      assert.equal(posts,0,'queued slider must be cancelled after socket loss');
      assert.equal(await page.locator('#advancedControls button:enabled').count(),0);
      assert.equal(await page.locator('.snapshot-button:enabled').count(),0);
      await page.unroute('**/api/state');
      await page.waitForFunction(()=>!document.querySelector('#masterRange').disabled);
      await page.locator('#channelDialog .dialog-close').click();
    }
    assert.deepEqual(errors,[]);
    console.log('PASS: navigation, long press, Mute restoration/colours, PHONES, snapshot editing, responsive layout, disconnect guards');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
