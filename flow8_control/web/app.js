"use strict";
const $ = (selector) => document.querySelector(selector);
let state = null;
let selected = "main";
let layer = "main";
let activeChannel = "ch1";
let socket;
let reconnectTimer;
let serverAvailable = false;
const pendingQuick = new Set();
let muteTimer, longMute = false;
const edits = new Map();
const queued = new Map();
const labels = ["MIC 1", "MIC 2", "INPUT 3", "INPUT 4", "5 / 6", "7 / 8"];
const channelRoot = $("#channelStrips");

for (let i = 1; i <= 6; i++) {
  const strip = document.createElement("div");
  strip.className = "channel-strip";
  strip.dataset.target = `ch${i}`;
  strip.style.setProperty("--cx", [100,216,333,450,566,684][i-1]);
  strip.innerHTML = `<button class="channel-name" title="Параметры канала. Окно показывает уровень фейдера, не уровень сигнала."><span class="channel-label">${labels[i-1]}</span><span class="fader-value">— dB</span><span class="channel-state">ОЖИДАНИЕ</span></button><div class="fader-assembly"><div class="fader-cap"></div><input type="range" min="0" max="127" step="1" value="0" aria-label="${labels[i-1]}: уровень в MAIN" disabled></div>`;
  channelRoot.append(strip);
  strip.querySelector("button").addEventListener("click", () => showChannel(`ch${i}`));
  wireRange(strip.querySelector("input"), () => layer === "main" ? `ch${i}` : `ch${i}/send_${layer}`);
}

for (let slot = 1; slot <= 15; slot++) {
  const button = document.createElement("button");
  button.className = "snapshot-button";
  button.dataset.slot = String(slot);
  button.textContent = String(slot).padStart(2,"0");
  button.title = `Загрузить внутренний снапшот ${slot}`;
  button.setAttribute("aria-label", button.title);
  button.addEventListener("click", async () => {
    if (await send({op:"snapshot", slot})) {
      document.querySelectorAll(".snapshot-button").forEach(b => b.classList.remove("requested"));
      button.classList.add("requested");
    }
  });
  $("#snapshotBank").append(button);
}

function dbText(db) {
  if (db === null || db === undefined) return "—";
  return db < -70 ? "OFF" : db.toFixed(1).replace(".", ",");
}
function estimatedDb(cc) { return cc === 0 ? "OFF" : ( -70 + (cc - 1) * 80 / 126 ).toFixed(1).replace(".", ","); }
function notify(text, error=false) {
  const toast = $("#toast");
  toast.textContent = text;
  toast.classList.remove("hidden");
  toast.classList.toggle("error",error);
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => toast.classList.add("hidden"), 3600);
}
async function send(command, silent=false) {
  const abort = new AbortController();
  const timeout = setTimeout(()=>abort.abort(),15000);
  try {
    if (command.op !== "sync" && !canCommand(!(command.op === "all_mute" || command.op === "mute" && command.value))) {
      throw new Error("Команда недоступна: проверьте подключение и свежесть состояния");
    }
    commandStatus("Отправка: " + commandLabel(command));
    const response = await fetch("api/command", {method:"POST", signal:abort.signal, headers:{"Content-Type":"application/json"}, body:JSON.stringify(command)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Команда отклонена");
    commandStatus(state?.mode === "demo" ? "DEMO · команда выполнена в имитации" : "Отправлено: " + commandLabel(command) + ". Ожидаем чтение состояния.");
    if (!silent) notify(state?.mode === "demo" ? "DEMO: изменена имитация. Микшер не управляется." : "Команда отправлена · ждём подтверждение состояния");
    return true;
  } catch (error) {
    const message=error.name==='AbortError' ? 'Нет ответа за 15 с. Результат неизвестен; прочитайте состояние перед повтором.' : error.message;
    commandStatus(message,true);notify(message, true);
    return false;
  } finally { clearTimeout(timeout); }
}
function commandStatus(text,error=false){$("#commandStatus").textContent=text;$("#commandStatus").classList.toggle("error",error);}
function canCommand(needsFeedback=true) {
  return Boolean(serverAvailable && state && (state.mode === "demo" || state.connection.usb) && (!needsFeedback || state.fresh));
}
function rangeCommand(key,value){
  const [target,parameter]=key.split('/');
  return parameter || ["fx1","fx2"].includes(target) ? {op:"parameter",target,parameter:parameter || "level",value} : {op:"level",target,value};
}
function pendingEdit(key,value){
  const pending={value,at:Date.now(),sync:state?.last_sync};
  edits.set(key,pending);
  setTimeout(()=>{
    if(edits.get(key)===pending){edits.delete(key);notify("Микшер не подтвердил заданное значение. Показано прочитанное состояние.",true);renderLevels();}
  },6000);
}
function wireRange(input, target) {
  let editedKey=null;
  input.addEventListener("input",()=>{
    if(input.disabled || !canCommand(true))return;
    const key=target(),value=Number(input.value);editedKey=key;
    pendingEdit(key,value);clearTimeout(queued.get(key));
    queued.set(key,setTimeout(()=>{queued.delete(key);send(rangeCommand(key,value),true).then(ok=>{if(!ok){edits.delete(key);renderLevels();}});},90));
    renderLevels();
  });
  input.addEventListener("change",()=>{
    if(input.disabled || !canCommand(true))return;
    const key=editedKey || target(),value=edits.get(key)?.value ?? Number(input.value);editedKey=null;
    clearTimeout(queued.get(key));queued.delete(key);
    send(rangeCommand(key,value),true).then(ok=>{if(!ok){edits.delete(key);renderLevels();}});
  });
}
function stripLevel(index){
  const target=`ch${index}`;
  if(layer==="main")return {key:target,level:state.levels[target]};
  const key=target+"/send_"+layer,entry=state.parameters?.[target]?.["send_"+layer];
  return {key,level:{name:state.levels[target].name,cc:entry?.midi ?? null,db:entry?.value ?? null}};
}
wireRange($("#masterRange"), () => selected);

function renderLevels() {
  if (!state) return;
  for (let i=1;i<=6;i++) {
    const strip=channelRoot.children[i-1];
    const {key,level}=stripLevel(i),pending=edits.get(key);
    strip.querySelector("input").disabled = !canCommand(true);
    strip.querySelector(".channel-label").textContent=level.name;
    strip.querySelector("input").setAttribute("aria-label",`${level.name}: ${layer.toUpperCase()}`);
    if (document.activeElement !== strip.querySelector("input") || !pending) strip.querySelector("input").value = pending?.value ?? level.cc ?? 0;
    strip.querySelector(".fader-value").textContent = (pending ? estimatedDb(pending.value) : dbText(level.db)) + ((pending ? pending.value === 0 : level.db == null || level.db < -70) ? "" : " dB");
    strip.classList.toggle("pending", Boolean(pending));
    strip.classList.toggle("unknown", level.db === null);
    strip.classList.toggle("stale", !state.fresh);
    const status = pending ? "ЗАДАНО" : !state.fresh ? "НЕТ СВЯЗИ" : level.db == null ? "НЕТ ДАННЫХ" : state.mode === "demo" ? "DEMO" : layer.toUpperCase();
    strip.querySelector(".channel-state").textContent = status;
    strip.querySelector("button").setAttribute("aria-label", `${level.name}: ${strip.querySelector(".fader-value").textContent}, ${status}. Параметры канала`);
    const shownDb = pending ? ccDb(pending.value) : level.db;
    strip.querySelector(".fader-cap").style.setProperty("--position", `${dbPosition(shownDb)}%`);
    strip.classList.toggle("active", activeChannel === `ch${i}`);
  }
  const level=state.levels[selected] || {name:selected.toUpperCase(),cc:state.parameters?.[selected]?.level?.midi ?? null,db:state.parameters?.[selected]?.level?.value ?? null}, pending=edits.get(selected);
  const value=pending?.value ?? level.cc ?? 0;
  $("#selectedName").textContent=level.name+(selected==="usb" ? "" : " OUT");
  $("#selectedDb").textContent=pending ? estimatedDb(value) : dbText(level.db);
  $("#selectedMidi").textContent=`MIDI ${pending?.value ?? level.cc ?? "—"}`;
  $("#confirmation").textContent=pending ? "ЗАДАНО · ЖДЁМ ОТВЕТ" : !state.fresh ? "НЕТ СВЕЖИХ ДАННЫХ" : level.db == null ? "НЕТ ДАННЫХ" : state.mode === "demo" ? "DEMO · ИМИТАЦИЯ" : "ПРОЧИТАНО ИЗ МИКШЕРА";
  $("#lcdState").textContent=state.mode==="demo" ? "DEMO" : state.fresh ? "LIVE STATE" : "OFFLINE";
  const range=$("#masterRange");
  range.disabled=!canCommand(true);
  range.setAttribute("aria-label",`Уровень ${level.name}`);
  range.setAttribute("aria-valuetext",`${pending ? estimatedDb(value) : dbText(level.db)} dB, ${pending ? "команда ожидает подтверждения" : !state.fresh ? "нет свежих данных" : level.db == null ? "нет данных" : state.mode === "demo" ? "имитация" : "прочитано"}`);
  if (document.activeElement!==range || !pending) range.value=value;
  document.querySelectorAll(".ring-segment").forEach(segment=>{
    segment.setAttribute("fill", Number(segment.dataset.step) <= value/127*36 ? "#75df9e" : "#495b52");
  });
  $("#encoderPointer").setAttribute("transform", `rotate(${-135+value/127*270} 1270 955)`);
  $("#usbValue").textContent=dbText(state.levels.usb.db)+(state.levels.usb.db!=null && state.levels.usb.db>=-70 ? " dB" : "");
  document.querySelectorAll(".bus,.art-bus").forEach(button=>button.classList.toggle("selected",button.dataset.bus===selected));
}
function render(newState) {
  if(state && state.mode!==newState.mode){for(const timer of queued.values())clearTimeout(timer);queued.clear();edits.clear();}
  state=newState;
  // Only an actual newly received dump clears pending level requests.
  for (const [key,pending] of edits) {
    const [target,parameter="level"]=key.split('/');
    const actual=parameter==="level" ? newState.levels[target]?.cc ?? newState.parameters?.[target]?.level?.midi : newState.parameters?.[target]?.[parameter]?.midi;
    if(newState.last_sync!==pending.sync && actual===pending.value)edits.delete(key);
  }
  const demo=state.mode==="demo";
  $("#demoNotice").classList.toggle("hidden",!demo);
  $("#feedbackNote").textContent=demo ? "DEMO: уровни и индикаторы имитируются. USB, Bluetooth и MQTT не используются." : "Показаны прочитанные значения. Поля карты протокола, ещё не проверенные на устройстве, отмечены в параметрах.";
  $("#snapshotDescription").textContent=demo ? "Имитация слотов · 1–15" : "Внутренние слоты микшера · 1–15";
  $("#offlineNotice").classList.toggle("hidden",state.fresh);
  $("#offlineNotice").textContent=state.error ? `Нет свежих данных: ${state.error}. Повторное подключение выполняется автоматически; старые значения не подтверждают текущее состояние.` : "Нет свежих данных. Показано последнее известное состояние; управление временно ограничено.";
  $("#modeBadge").textContent=demo ? "ДЕМОРЕЖИМ" : "FLOW 8 · USB + BLE";
  $("#modeBadge").classList.toggle("demo",demo);
  for(const [id,key] of [["usbStatus","usb"],["bleStatus","ble"],["mqttStatus","mqtt"]]) {
    $("#"+id).classList.toggle("online",!demo && state.connection[key]);
    $("#"+id).classList.toggle("demo",demo);
    $("#"+id).title=demo ? "Имитация: физическое подключение не используется" : state.connection[key] ? "Подключено" : "Не подключено";
  }
  document.querySelectorAll(".snapshot-button, #allMute").forEach(b=>b.disabled=!canCommand());
  document.querySelectorAll("#channelActions button").forEach(b=>b.disabled=!canCommand());
  for(const button of document.querySelectorAll('.snapshot-button')){
    const slot=Number(button.dataset.slot),name=state.snapshot_names?.[slot-1];
    button.title=`Загрузить внутренний снапшот ${slot}${name ? ": "+name : ""}`;
  }
  if($("#channelDialog").open)updateParameterControls();
  const last=state.commands[0];
  const lastSnapshot=state.commands.find(command=>command.op==="snapshot");
  document.querySelectorAll(".snapshot-button").forEach(button=>button.classList.toggle("requested",Number(button.dataset.slot)===lastSnapshot?.slot));
  const prefix=demo ? "DEMO-запрос" : "Последняя команда";
  $("#lastCommand").textContent = !last ? (demo ? "DEMO: запросов ещё нет. Микшер не управляется." : "Команд в этой сессии ещё нет. Текущий слот не считывается.") : last.op==="snapshot" ? `${prefix}: загрузить снапшот ${last.slot}. ${demo ? "Результат имитируется." : "Текущий слот не считывается."}` : `${prefix}: ${commandLabel(last)}. ${demo ? "Микшер не управляется." : "Уровни подтверждаются отдельным дампом."}`;
  document.querySelectorAll(".art-bus").forEach(group=>group.classList.toggle("selected",group.dataset.bus===selected));
  $("#artAppLed").setAttribute("fill", demo ? "#c8a665" : state.connection.ble ? "#6ddce4" : "#617579");
  renderLevels();
  renderMeter();
  renderQuickControls();
  renderAge();
}
function commandLabel(command) {
  const target=state?.levels[command.target]?.name || command.target?.toUpperCase() || "";
  if(command.op==="parameter")return `${target}: ${state.catalog?.[command.target]?.[command.parameter]?.label || command.parameter} → ${command.value}`;
  return ({level:`${target} → MIDI ${command.value}`,mute:`${target}: Mute ${command.value ? "вкл." : "выкл."}`,solo:`${target}: Solo ${command.value ? "вкл." : "выкл."}`,phantom:`${target}: +48 V ${command.value ? "вкл." : "выкл."}`,all_mute:"заглушить все входы и FX",input_mute_group:command.value ? "ALL: заглушить входы" : "ALL: вернуть прежние Mute",clear_solo:"снять Solo со всех входов",sync:"прочитать состояние",tap:"TAP tempo",fx_mute:`FX Mute ${command.value ? "вкл." : "выкл."}`})[command.op] || command.op;
}
function renderAge() {
  if(!state?.last_sync) return;
  const seconds=Math.max(0,Math.floor(Date.now()/1000-state.last_sync));
  $("#syncAge").textContent=state.mode==="demo" ? "Имитация состояния" : `Состояние: ${seconds} с назад`;
}
setInterval(renderAge,1000);
function parameterText(item,entry){
  if(!entry)return "Нет данных";
  if(item.kind==="switch")return entry.value ? "ВКЛ" : "ВЫКЛ";
  if((item.controller===7 || item.controller>=14) && entry.midi===0)return "OFF";
  return `${typeof entry.value==='number' ? entry.value.toFixed(item.unit==='Hz' ? 0 : 2).replace('.',',') : entry.value}${item.unit ? " "+item.unit : ""}`;
}
function makeParameterControls(target){
  const root=$("#advancedControls");root.replaceChildren();$("#channelActions").replaceChildren();
  const items=state?.catalog?.[target] || {};
  const groups=new Map();
  for(const [parameter,item] of Object.entries(items)){
    if(!groups.has(item.group)){
      const group=document.createElement('section');group.className='parameter-group';
      const title=document.createElement('h3');title.textContent=item.group;group.append(title);root.append(group);groups.set(item.group,group);
    }
    const row=document.createElement('div');row.className='parameter-row';row.dataset.parameter=parameter;
    const label=document.createElement('label');label.textContent=item.label;row.append(label);
    const output=document.createElement('output');
    if(item.kind==='switch'){
      const actions=document.createElement('div');actions.className='switch-actions';
      for(const value of [true,false]){
        const button=document.createElement('button');button.dataset.value=String(value);
        button.textContent=parameter==='mute' ? value ? 'Заглушить' : 'Включить звук' : value ? 'Включить' : 'Выключить';
        button.addEventListener('click',async()=>{output.textContent='ЗАДАНО · ждём чтение';await send({op:'parameter',target,parameter,value});});
        actions.append(button);
      }
      row.append(actions);
    }else{
      let input;
      if(item.kind==='select'){
        input=document.createElement('select');
        for(let value=item.min;value<=item.max;value++){
          const option=document.createElement('option');option.value=value;option.textContent=`Preset ${value}`;input.append(option);
        }
      }else{
        input=document.createElement('input');input.type='range';input.min=item.min;input.max=item.max;input.step=1;
      }
      const id=`control-${target}-${parameter}`;input.id=id;label.htmlFor=id;
      input.setAttribute('aria-label',item.label);
      input.addEventListener('input',()=>{output.textContent=`ЗАДАНО · MIDI ${input.value}`;});
      input.addEventListener('change',async()=>{await send({op:'parameter',target,parameter,value:Number(input.value)},true);});
      row.append(input);
    }
    row.append(output);groups.get(item.group).append(row);
  }
}
function updateParameterControls(){
  const target=activeChannel;
  for(const row of document.querySelectorAll('#advancedControls .parameter-row')){
    const parameter=row.dataset.parameter,item=state.catalog?.[target]?.[parameter];if(!item)continue;
    const entry=state.parameters?.[target]?.[parameter],output=row.querySelector('output');
    output.textContent=!state.fresh ? 'Нет свежих данных' : parameterText(item,entry);
    output.classList.toggle('unknown',!entry || !state.fresh);
    output.title=entry?.confidence==='research' ? 'Прочитано по исследовательской карте. Проверка соответствия на устройстве ещё не завершена.' : state.mode==='demo' ? 'Имитация' : 'Прочитано из микшера';
    for(const control of row.querySelectorAll('input,select,button')){
      control.disabled=!canCommand(true) || (parameter==='phantom' && !entry);
      if(control.tagName==='BUTTON')control.classList.toggle('selected',Boolean(entry && entry.value=== (control.dataset.value==='true')));
      else if(document.activeElement!==control)control.value=entry?.midi ?? item.min;
    }
  }
  $('#parameterNote').textContent=state.mode==='demo' ? 'DEMO: все значения и команды имитируются. Микшер не управляется.' : 'Прочитанные значения. Неизвестные поля показаны как «Нет данных»; исследовательские карты ещё требуют аппаратной проверки.';
}
function selectParameterTarget(target){
  activeChannel=target;$('#parameterTarget').value=target;
  $('#dialogTitle').textContent=state?.levels[target]?.name || target.toUpperCase();
  makeParameterControls(target);updateParameterControls();
  $('#phantomNote').classList.toggle('hidden',!['ch1','ch2'].includes(target));renderLevels();
}
function showChannel(key){
  const selector=$('#parameterTarget');selector.replaceChildren();
  for(const target of Object.keys(state?.catalog || {})){
    const option=document.createElement('option');option.value=target;option.textContent=state.levels[target]?.name || target.toUpperCase();selector.append(option);
  }
  selectParameterTarget(key);$('#channelDialog').showModal();
}
$('#parameterTarget').addEventListener('change',event=>selectParameterTarget(event.target.value));
$('#outputMenu').addEventListener('click',()=>showChannel(selected==='usb' ? 'main' : selected));
$('#layerSelect').addEventListener('change',event=>{layer=event.target.value;renderLevels();});
for(const button of document.querySelectorAll('[data-fx]'))button.addEventListener('click',()=>{selected=button.dataset.fx;layer=selected;$('#layerSelect').value=layer;renderLevels();showChannel(selected);});
$('#tap').addEventListener('click',()=>send({op:'tap'},true));
for(const id of ['metersMenu','meterHit'])$('#'+id).addEventListener('click',()=>{renderMeter();$('#meterDialog').showModal();});
document.querySelectorAll(".bus").forEach(button=>button.addEventListener("click",()=>{selected=button.dataset.bus;renderLevels();}));
$("#usbButton").addEventListener("click",()=>{selected="usb";renderLevels();});

async function toggleInputMute(){await send({op:'input_mute_group',value:!state?.mute_groups?.inputs_restore_available});}
async function toggleFxMute(){await send({op:'fx_mute',value:state?.mute_groups?.fx_requested!==true});}
const muteButton=$('#allMute');
muteButton.addEventListener('pointerdown',event=>{if(event.button!==0)return;longMute=false;clearTimeout(muteTimer);muteTimer=setTimeout(()=>{longMute=true;toggleInputMute();},700);});
muteButton.addEventListener('pointerup',()=>{clearTimeout(muteTimer);});
for(const event of ['pointercancel','pointerleave'])muteButton.addEventListener(event,()=>{clearTimeout(muteTimer);longMute=true;});
muteButton.addEventListener('click',event=>{clearTimeout(muteTimer);if(event.detail===0 || !longMute)toggleFxMute();longMute=false;});
muteButton.addEventListener('contextmenu',event=>event.preventDefault());
$('#inputMuteToggle').addEventListener('click',toggleInputMute);
$('#fxMuteOff').addEventListener('click',()=>send({op:'fx_mute',value:false}));
$('#phonesHit').addEventListener('click',()=>$('#phonesDialog').showModal());
for(const i of [1,2])for(const parameter of ['mute','phantom']){
  const id=`#quick${parameter==='mute' ? 'Mute' : 'Phantom'}${i}`,key=`ch${i}/${parameter}`;
  $(id).addEventListener('click',async()=>{
    const entry=state?.parameters?.['ch'+i]?.[parameter];if(!entry || !canCommand())return;
    pendingQuick.add(key);renderQuickControls();
    try{await send({op:parameter,target:'ch'+i,value:!entry.value});}finally{pendingQuick.delete(key);renderQuickControls();}
  });
}
function renderQuickControls(){
  for(const i of [1,2])for(const parameter of ['mute','phantom']){
    const button=$(`#quick${parameter==='mute' ? 'Mute' : 'Phantom'}${i}`),entry=state?.parameters?.['ch'+i]?.[parameter],key=`ch${i}/${parameter}`;
    button.disabled=!canCommand() || !entry || pendingQuick.has(key);
    button.setAttribute('aria-pressed',String(Boolean(state?.fresh && entry?.value)));
    button.textContent=`${parameter==='mute' ? 'Mute' : '+48 V'} CH${i}: ${pendingQuick.has(key) ? 'ожидание' : !state?.fresh || !entry ? 'нет данных' : entry.value ? 'ВКЛ' : 'ВЫКЛ'}`;
    button.title=parameter==='phantom' ? 'Изменить питание микрофона. Сначала подтверждается Mute; канал остаётся заглушённым.' : 'Изменить только заглушение, без переключения питания.';
  }
  $('#inputMuteToggle').disabled=!canCommand();$('#fxMuteOff').disabled=!canCommand();
  $('#inputMuteToggle').textContent=state?.mute_groups?.inputs_restore_available ? 'ALL · вернуть прежние Mute' : 'ALL · заглушить входы';
  const fx=state?.mute_groups?.fx_requested;
  $('#muteStatus').textContent=`FX Mute: ${fx==null ? 'не запрашивался' : fx ? 'отправлено ВКЛ' : 'отправлено ВЫКЛ'} · статус FX Mute из микшера не считывается`;
}

$("#sync").addEventListener("click",()=>send({op:"sync"}));
$("#channelMenu").addEventListener("click",()=>showChannel(activeChannel));
$("#snapshotsJump").addEventListener("click",()=>$("#snapshotPanel").scrollIntoView({behavior:"smooth",block:"center"}));
$("#channelDialog").addEventListener("click",event=>{if(event.target===$("#channelDialog")) $("#channelDialog").close();});

async function connect() {
  try {
    const response=await fetch("api/state",{cache:"no-store"});
    if(!response.ok) throw new Error("Сервер недоступен");
    const initialState=await response.json();
    serverAvailable=true;
    render(initialState);
    const url=new URL("api/ws",location.href);url.protocol=location.protocol==="https:" ? "wss:" : "ws:";
    socket=new WebSocket(url);
    socket.onmessage=event=>{try{render(JSON.parse(event.data));}catch(error){socket.close();}};
    socket.onclose=()=>{markOffline();scheduleReconnect();};
    socket.onerror=()=>socket.close();
  } catch(error) {
    markOffline();
    $("#syncAge").textContent="Нет связи с сервером";
    $("#offlineNotice").classList.remove("hidden");scheduleReconnect();
  }
}
function markOffline(){
  serverAvailable=false;
  for(const timer of queued.values())clearTimeout(timer);
  queued.clear();edits.clear();
  if(state){state.fresh=false;state.connection={usb:false,ble:false,mqtt:false};render(state);}
}
function scheduleReconnect(){clearTimeout(reconnectTimer);reconnectTimer=setTimeout(connect,2500);}
connect();

// Printed fader scale follows the physical panel's taper. Keyboard values remain
// standard MIDI 0..127; pointer positions are translated through the same taper.
function ccDb(value){return value===0 ? -144 : -70+(value-1)*80/126;}
const taper=[[10,5.6],[0,27.8],[-10,50],[-30,72.2],[-70,94]];
function dbPosition(db){
  if(db===null || db<=-70)return 94;
  if(db>=10)return 5.6;
  for(let i=1;i<taper.length;i++){
    const [high,a]=taper[i-1], [low,b]=taper[i];
    if(db>=low)return a+(high-db)/(high-low)*(b-a);
  }
  return 94;
}
function positionCc(percent){
  if(percent>=94)return 0;
  if(percent<=5.6)return 127;
  for(let i=1;i<taper.length;i++){
    const [high,a]=taper[i-1], [low,b]=taper[i];
    if(percent<=b){const db=high-(percent-a)/(b-a)*(high-low);return Math.max(1,Math.min(127,1+Math.round((db+70)*126/80)));}
  }
  return 0;
}
for(const input of document.querySelectorAll(".fader-assembly input")){
  let dragging=false;
  const update=event=>{
    const box=input.getBoundingClientRect();
    input.value=positionCc((event.clientY-box.top)/box.height*100);
    input.dispatchEvent(new Event("input",{bubbles:true}));
  };
  input.addEventListener("pointerdown",event=>{
    if(input.disabled)return;
    event.preventDefault();input.focus();dragging=true;
    input.setPointerCapture(event.pointerId);update(event);
  });
  input.addEventListener("pointermove",event=>{if(dragging && !input.disabled)update(event);});
  input.addEventListener("pointerup",event=>{
    if(!dragging)return;
    dragging=false;
    if(input.disabled)return;
    update(event);
    input.dispatchEvent(new Event("change",{bubbles:true}));
  });
  input.addEventListener("pointercancel",()=>{
    if(!dragging)return;
    dragging=false;
    input.dispatchEvent(new Event("change",{bubbles:true}));
  });
}
function renderMeter(){
  const demo=state?.mode==='demo',meters=state?.meters;
  const usable=Boolean(meters?.fresh && meters.calibrated && state?.fresh);
  const thresholds=[0,-3,-6,-12,-18,-30,-54,-70];
  for(let i=0;i<8;i++)for(const side of ['L','R']){
    const db=side==='L' ? meters?.left_db : meters?.right_db;
    const clip=side==='L' ? meters?.clip_left : meters?.clip_right;
    const active=demo ? i >= (side==='L' ? 3 : 2) : usable && (i===0 ? clip===true : db!=null && db>=thresholds[i]);
    const color=i<2 ? '#e09e6f' : i<4 ? '#e6cf8f' : '#77d8a1';
    $(`#meter-${i}-${side}`).setAttribute('fill',active ? color : '#333e40');
  }
  const solos=['ch1','ch2','ch3','ch4','ch5','ch6','usb'].map(target=>state?.parameters?.[target]?.solo?.value);
  const solo=state?.fresh && solos.every(value=>typeof value==='boolean') ? solos.some(Boolean) : null;
  $('#soloLed').setAttribute('fill',demo ? '#d5a15f' : solo===true ? '#d5a15f' : '#465052');
  const flags=[];
  for(let i=1;i<=2;i++){
    const value=state?.fresh ? state?.parameters?.['ch'+i]?.phantom?.value : null;
    $('#phantomLed'+i)?.setAttribute('fill',value===true ? '#e0a56f' : '#333e40');
    flags.push(`+48 V CH${i}: ${value==null ? 'нет данных' : value ? 'вкл.' : 'выкл.'}`);
  }
  $('#meterFlags').textContent=`SOLO: ${solo==null ? 'нет данных' : solo ? 'вкл.' : 'выкл.'}. `+flags.join(' · ');
  const status=demo ? 'DEMO · индикаторы имитируются' : usable ? 'Сигнальные индикаторы LIVE' : meters?.fresh ? 'Поток индикаторов получен · шкала не проверена' : 'Индикаторы: нет свежих данных';
  $('#meterStatus').textContent=status;
  $('#meterDetails').textContent=status+(usable ? ` · L ${meters.left_db} dB · R ${meters.right_db} dB` : '');
}
