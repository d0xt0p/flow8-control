const path = require('node:path');
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
const moduleRoot = process.env.NODE_REPL_NODE_MODULE_DIRS;
const {chromium} = require(moduleRoot ? path.join(moduleRoot, 'playwright') : 'playwright');

(async()=>{
  const root=path.resolve(__dirname,'..');
  const output=path.join(root,'artifacts');fs.mkdirSync(output,{recursive:true});
  const executablePath=process.env.PLAYWRIGHT_EXECUTABLE_PATH || (process.platform==='win32' ? 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe' : undefined);
  const browser=await chromium.launch({executablePath,headless:true});
  try {
  const page=await browser.newPage({viewport:{width:1440,height:1180},deviceScaleFactor:1});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto(process.env.FLOW8_TEST_URL || pathToFileURL(path.join(root,'preview.html')).href);
  await page.waitForFunction(()=>document.querySelector('#modeBadge').textContent==='ДЕМОРЕЖИМ');
  assert.equal(await page.locator('.channel-strip').count(),6);
  assert.equal(await page.locator('.snapshot-button').count(),15);
  assert.match(await page.locator('#demoNotice').textContent(),/Реальная громкость.*не меняются/);
  assert.match(await page.locator('#feedbackNote').textContent(),/имитируются/);
  await page.locator('button[data-bus="mon1"]').click();
  assert.equal(await page.locator('#selectedName').textContent(),'MON 1 OUT');
  await page.locator('#masterRange').fill('80');
  await page.locator('#masterRange').dispatchEvent('change');
  await page.waitForFunction(()=>document.querySelector('#selectedMidi').textContent==='MIDI 80' && document.querySelector('#confirmation').textContent==='DEMO · ИМИТАЦИЯ');
  await page.getByRole('button',{name:'Загрузить внутренний снапшот 3',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#lastCommand').textContent.includes('снапшот 3'));
  const reset=await page.evaluate(()=>{
    const original=state;
    render({...state,commands:[]});
    const result={requested:document.querySelectorAll('.snapshot-button.requested').length,
      history:document.querySelector('#lastCommand').textContent};
    render({...state,mode:'hardware'});
    result.hardwareNote=document.querySelector('#feedbackNote').textContent;
    render(original);
    return result;
  });
  assert.equal(reset.requested,0,'new session must clear the previous snapshot request');
  assert.match(reset.history,/запросов ещё нет/);
  assert.match(reset.hardwareNote,/Показаны прочитанные значения/);
  // Repeated MUTE presses must work in both directions; long ALL preserves prior channel mutes.
  await page.locator('#allMute').click();
  await page.waitForFunction(()=>state.mute_groups.fx_requested===true);
  await page.locator('#allMute').click();
  await page.waitForFunction(()=>state.mute_groups.fx_requested===false);
  const originalMute=await page.evaluate(()=>state.parameters.ch1.mute.value);
  await page.locator('#allMute').dispatchEvent('pointerdown',{button:0});
  await page.waitForTimeout(800);
  await page.locator('#allMute').dispatchEvent('pointerup',{button:0});
  await page.locator('#allMute').dispatchEvent('click',{detail:1});
  await page.waitForFunction(()=>state.mute_groups.inputs_restore_available && state.parameters.usb.mute.value);
  await page.locator('#inputMuteToggle').click();
  await page.waitForFunction(v=>!state.mute_groups.inputs_restore_available && state.parameters.ch1.mute.value===v,originalMute);
  await page.locator('#phonesHit').click();
  assert.match(await page.locator('#phonesDialog').textContent(),/не реализована/);
  await page.locator('#phonesDialog .dialog-close').click();
  const originalPhantom=await page.evaluate(()=>state.parameters.ch2.phantom.value);
  await page.locator('#quickPhantom2').click();
  await page.waitForFunction(v=>state.parameters.ch2.phantom.value!==v && state.parameters.ch2.mute.value,originalPhantom);
  await page.locator('.channel-name').first().click();
  await page.locator('.parameter-row[data-parameter="phantom"]').getByRole('button',{name:'Включить',exact:true}).click();
  await page.locator('#channelDialog .dialog-close').click();
  await page.locator('#layerSelect').selectOption('mon1');
  assert.equal(await page.locator('.fader-assembly input').first().inputValue(),String(await page.evaluate(()=>state.parameters.ch1.send_mon1.midi)));
  await page.locator('.fader-assembly input').first().fill('42');
  await page.locator('.fader-assembly input').first().dispatchEvent('change');
  await page.waitForFunction(()=>state.parameters.ch1.send_mon1.midi===42);
  await page.locator('#layerSelect').selectOption('main');
  await page.locator('[data-fx="fx1"]').click();
  await page.locator('#control-fx1-preset').selectOption('16');
  await page.waitForFunction(()=>state.parameters.fx1.preset.midi===16);
  await page.locator('.dialog-close').first().click();
  await page.locator('#layerSelect').selectOption('main');
  await page.locator('button[data-bus="main"]').click();
  await page.waitForTimeout(500);
  await page.screenshot({path:path.join(output,'flow8-desktop.png'),fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.waitForTimeout(200);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'page must not overflow horizontally');
  await page.screenshot({path:path.join(output,'flow8-mobile.png'),fullPage:true});
  // The full physical travel must remain available at every viewport width.
  for (const width of [1440,600,390]) {
    await page.setViewportSize({width,height:1180});
    await page.evaluate(()=>{
      for(const input of document.querySelectorAll('.fader-assembly input')) {
        input.value=127;
        input.dispatchEvent(new Event('input',{bubbles:true}));
        input.dispatchEvent(new Event('change',{bubbles:true}));
      }
    });
    await page.waitForTimeout(350);
    const gaps=await page.locator('.channel-strip').evaluateAll(strips=>strips.map(strip=>{
      const cap=strip.querySelector('.fader-cap').getBoundingClientRect();
      const info=strip.querySelector('.channel-name').getBoundingClientRect();
      return cap.top-info.bottom;
    }));
    assert(gaps.every(gap=>gap>0),`faders overlap readouts at ${width}px: ${gaps}`);
    console.log(`PASS: ${width}px minimum fader gap ${Math.min(...gaps).toFixed(2)}px`);
  }
  if(process.env.FLOW8_TEST_URL) {
    // Hold reconnect long enough to verify an already-open dialog and a
    // cancelled pointer cannot submit commands after a lost socket.
    await page.setViewportSize({width:1440,height:1180});
    // Repeated MUTE presses must work in both directions; long ALL preserves prior channel mutes.
  await page.locator('#allMute').click();
  await page.waitForFunction(()=>state.mute_groups.fx_requested===true);
  await page.locator('#allMute').click();
  await page.waitForFunction(()=>state.mute_groups.fx_requested===false);
  const originalMute=await page.evaluate(()=>state.parameters.ch1.mute.value);
  await page.locator('#allMute').dispatchEvent('pointerdown',{button:0});
  await page.waitForTimeout(800);
  await page.locator('#allMute').dispatchEvent('pointerup',{button:0});
  await page.locator('#allMute').dispatchEvent('click',{detail:1});
  await page.waitForFunction(()=>state.mute_groups.inputs_restore_available && state.parameters.usb.mute.value);
  await page.locator('#inputMuteToggle').click();
  await page.waitForFunction(v=>!state.mute_groups.inputs_restore_available && state.parameters.ch1.mute.value===v,originalMute);
  await page.locator('#phonesHit').click();
  assert.match(await page.locator('#phonesDialog').textContent(),/не реализована/);
  await page.locator('#phonesDialog .dialog-close').click();
  const originalPhantom=await page.evaluate(()=>state.parameters.ch2.phantom.value);
  await page.locator('#quickPhantom2').click();
  await page.waitForFunction(v=>state.parameters.ch2.phantom.value!==v && state.parameters.ch2.mute.value,originalPhantom);
  await page.locator('.channel-name').first().click();
    await page.route('**/api/state',route=>route.abort());
    let posts=0;
    page.on('request',request=>{if(request.method()==='POST')posts++;});
    await page.evaluate(()=>{
      const input=document.querySelector('.fader-assembly input');
      input.value=50;input.dispatchEvent(new Event('input',{bubbles:true}));
      socket.close();
    });
    await page.waitForFunction(()=>document.querySelector('#masterRange').disabled);
    await page.evaluate(()=>{
      const input=document.querySelector('.fader-assembly input');
      input.dispatchEvent(new Event('change',{bubbles:true}));
    });
    await page.waitForTimeout(250);
    assert.equal(posts,0,'queued level must not escape after socket close');
    assert.equal(await page.locator('#advancedControls button:enabled').count(),0);
    assert.equal(await page.locator('.snapshot-button:enabled').count(),0);
    await page.unroute('**/api/state');
    await page.waitForFunction(()=>!document.querySelector('#masterRange').disabled);
    assert.equal(await page.locator('#advancedControls button:enabled').count(),6);
    await page.locator('#channelDialog .dialog-close').click();
    console.log('PASS: lost socket cancels queued commands and disables open dialog; reconnect restores control');
  }
  assert.deepEqual(errors,[]);
  console.log('PASS: 6 faders, 15 snapshots, bus selection, level feedback, phantom command, mobile viewport; no browser errors');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});

