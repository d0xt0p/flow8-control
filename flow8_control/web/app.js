"use strict";
const $ = (selector) => document.querySelector(selector);
let state = null;
let selected = "main";
let layer = "main";
let activeChannel = "ch1";
let socket;
let reconnectTimer;
let serverAvailable = false;
let editingSlot = 1;
let snapshotBusy = false;
const edits = new Map();
const queued = new Map();
const outbox = new Map();
const sending = new Set();
const sendingValues = new Map();
const labels = ["MIC 1", "MIC 2", "INPUT 3", "INPUT 4", "5 / 6", "7 / 8"];
const channelRoot = $("#channelStrips");

function pressActions(button,shortAction,longAction){
  let timer=null,suppress=false,origin=null;
  const cancel=()=>{clearTimeout(timer);timer=null;};
  button.addEventListener('pointerdown',event=>{
    if(event.button!==0 || button.disabled)return;
    cancel();suppress=false;origin=[event.clientX,event.clientY];
    timer=setTimeout(()=>{timer=null;suppress=true;longAction();},650);
  });
  button.addEventListener('pointermove',event=>{
    if(origin && Math.hypot(event.clientX-origin[0],event.clientY-origin[1])>10){cancel();suppress=true;}
  });
  button.addEventListener('pointerup',()=>{cancel();origin=null;});
  for(const type of ['pointercancel','pointerleave'])button.addEventListener(type,()=>{cancel();origin=null;suppress=true;});
  button.addEventListener('click',event=>{cancel();if(!button.disabled && (event.detail===0 || !suppress))shortAction();suppress=false;});
  button.addEventListener('keydown',event=>{
    if(event.shiftKey && event.key==='Enter' && !event.repeat){event.preventDefault();cancel();longAction();}
  });
  button.addEventListener('contextmenu',event=>{event.preventDefault();cancel();if(!button.disabled && !suppress)longAction();suppress=true;});
  button.setAttribute('aria-description','Нажатие — выбрать. Удержание, правый клик или Shift+Enter — параметры.');
}

function phonesDb(raw){
  if(raw===0)return -144;
  if(raw===191)return 0;
  const x=raw/255;
  return x>=.5 ? x*40-30 : x>=.25 ? x*80-50 : x>=.0625 ? x*160-70 : x*480-90;
}
function renderPhones(){
  if(!state)return;
  const actual=state.phones,pending=edits.get('phones'),raw=pending?.value ?? actual?.raw;
  const fresh=canBleCommand() && actual?.fresh;
  $('#phonesRange').disabled=!fresh;
  if(document.activeElement!==$('#phonesRange') || !pending)$('#phonesRange').value=raw ?? 0;
  $('#phonesValue').textContent=raw==null ? 'Нет данных' : `${dbText(pending ? phonesDb(raw) : actual.db)}${raw===0 ? '' : ' dB'} · ${Math.round(raw*100/255)}%`;
  $('#phonesState').textContent=pending ? 'Задано · ждём подтверждение микшера' : state.mode==='demo' ? 'DEMO · имитация' : fresh ? 'Прочитано из микшера' : state.ble_status?.message || 'Нет свежих данных Bluetooth';
  $('#phonesPointer').setAttribute('transform',`rotate(${-135+(raw ?? 0)*270/255} 1355 563)`);
  $('#phonesPointer').style.opacity=fresh ? '1' : '.35';
  $('#phonesHit').title=`PHONES: ${fresh ? $('#phonesValue').textContent : 'нет свежих данных'}. Настроить громкость наушников`;
  $('#phonesRange').setAttribute('aria-valuetext',$('#phonesValue').textContent);
}

function showSnapshot(slot){
  if(snapshotBusy){notify('Дождитесь ответа микшера для текущего слота.');return;}
  editingSlot=slot;
  $('#snapshotName').value=state?.snapshot_names?.[slot-1] || `Snapshot ${slot}`;
  $('#snapshotEditStatus').textContent='';renderSnapshotEditor();$('#snapshotDialog').showModal();
}
function renderSnapshotEditor(){
  const name=state?.snapshot_names?.[editingSlot-1];
  $('#snapshotTitle').textContent=`Снапшот ${String(editingSlot).padStart(2,'0')}`;
  $('#snapshotState').textContent=name ? name : state?.snapshot_names_known ? 'Пустой слот' : 'Состояние слота ещё не прочитано';
  for(const id of ['snapshotSave','snapshotRename','snapshotDelete'])$('#'+id).disabled=snapshotBusy || !canBleCommand();
  $('#snapshotRename').disabled ||= !name;
  $('#snapshotDelete').disabled ||= state?.snapshot_names_known && !name;
  $('#snapshotName').disabled=snapshotBusy;
}
async function editSnapshot(op){
  if(snapshotBusy || !canBleCommand())return;
  const input=$('#snapshotName'),name=input.value.trim();
  input.setCustomValidity(op==='snapshot_delete' || name && new TextEncoder().encode(name).length<=20 ? '' : 'Сократите название: русские буквы занимают больше места.');
  if(op!=='snapshot_delete' && !input.reportValidity())return;
  const oldName=state?.snapshot_names?.[editingSlot-1];
  if(op==='snapshot_delete' && !confirm(`Очистить снапшот ${editingSlot}${oldName ? ' «'+oldName+'»' : ''}?`))return;
  if(op==='snapshot_save' && (oldName || !state.snapshot_names_known) && !confirm(`Записать текущие настройки в слот ${editingSlot}? Предыдущее содержимое будет заменено.`))return;
  const command={op,slot:editingSlot};
  if(op!=='snapshot_delete')command.name=name;
  if(op!=='snapshot_rename')command.confirm=true;
  snapshotBusy=true;renderSnapshotEditor();$('#snapshotEditStatus').textContent='Ожидание ответа микшера…';
  try{const ok=await send(command);$('#snapshotEditStatus').textContent=ok ? state.mode==='demo' ? 'DEMO · выполнено в имитации' : 'Изменение подтверждено микшером' : 'Не подтверждено. Обновите состояние перед повтором.';}
  finally{snapshotBusy=false;renderSnapshotEditor();}
}

const portViews=[];
function initializePorts(){
  const svg=$('.hardware-art'),namespace='http://www.w3.org/2000/svg';
  for(const [target,side,x,label] of [['ch5','left',160,'5L'],['ch5','right',344,'6R'],['ch6','left',528,'7L'],['ch6','right',712,'8R']]){
    const graphic=document.createElementNS(namespace,'g');graphic.setAttribute('transform',`translate(${x} 270)`);
    graphic.setAttribute('class','port-plug');graphic.style.display='none';
    const plug=document.createElementNS(namespace,'use');plug.setAttribute('href','#plugShape');graphic.append(plug);svg.append(graphic);
    const hit=document.createElement('span');hit.className='port-hit';hit.tabIndex=0;hit.setAttribute('role','img');
    hit.style.setProperty('--x',x-43);hit.style.setProperty('--y',227);hit.style.setProperty('--w',86);hit.style.setProperty('--h',115);
    $('.mixer').append(hit);portViews.push({target,side,label,graphic,hit});
  }
}
function renderPorts(){
  const fresh=serverAvailable && state && (state.mode==='demo' || state.connection.ble && state.ble_fresh);
  for(const port of portViews){
    const connected=state?.ports?.[port.target]?.[port.side];
    port.graphic.style.display=connected===true ? '' : 'none';port.graphic.style.opacity=fresh ? '1' : '.35';
    const text=`${port.label}: ${fresh && connected!=null ? connected ? 'штекер вставлен' : 'штекер вынут' : 'нет свежих данных; показано последнее известное состояние'}`;
    port.hit.title=text;port.hit.setAttribute('aria-label',text);
  }
}

initializePorts();
wireRange($('#phonesRange'),()=> 'phones');
for(const [id,op] of [['snapshotSave','snapshot_save'],['snapshotRename','snapshot_rename'],['snapshotDelete','snapshot_delete']])$('#'+id).addEventListener('click',()=>editSnapshot(op));
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});

for (let i = 1; i <= 6; i++) {
  const strip = document.createElement("div");
  strip.className = "channel-strip";
  strip.dataset.target = `ch${i}`;
  strip.style.setProperty("--cx", [100,216,333,450,566,684][i-1]);
  strip.innerHTML = `<button class="channel-name" title="Нажать: выбрать канал. Удерживать или Shift+Enter: параметры."><span class="channel-label">${labels[i-1]}</span><span class="fader-value">— dB</span><span class="channel-state">ОЖИДАНИЕ</span></button><div class="fader-assembly"><div class="fader-cap"></div><input type="range" min="0" max="127" step="1" value="0" aria-label="${labels[i-1]}: уровень в MAIN" disabled></div>`;
  channelRoot.append(strip);
  pressActions(strip.querySelector("button"),()=>{activeChannel=`ch${i}`;renderLevels();},()=>showChannel(`ch${i}`));
  wireRange(strip.querySelector("input"), () => layer === "main" ? `ch${i}` : `ch${i}/send_${layer}`);
}

for (let slot = 1; slot <= 15; slot++) {
  const button = document.createElement("button");
  button.className = "snapshot-button";
  button.dataset.slot = String(slot);
  button.textContent = String(slot).padStart(2,"0");
  button.title = `Загрузить внутренний снапшот ${slot}`;
  button.setAttribute("aria-label", button.title);
  pressActions(button, async () => {
    if(state?.snapshot_names_known && !state.snapshot_names[slot-1]){notify('Слот пуст. Удерживайте кнопку, чтобы сохранить настройки.');return;}
    if (await send({op:"snapshot", slot})) {
      document.querySelectorAll(".snapshot-button").forEach(b => b.classList.remove("requested"));
      button.classList.add("requested");
    }
  },()=>showSnapshot(slot));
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
    const bleCommand=command.op==='phones' || command.op.startsWith('snapshot_');
    if (command.op !== "sync" && !(bleCommand ? canBleCommand() : canCommand(!(command.op === "all_mute" || command.op === "mute" && command.value)))) {
      throw new Error("Команда недоступна: проверьте подключение и свежесть состояния");
    }
    commandStatus("Отправка: " + commandLabel(command));
    const response = await fetch("api/command", {method:"POST", signal:abort.signal, headers:{"Content-Type":"application/json"}, body:JSON.stringify(command)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Команда отклонена");
    commandStatus(state?.mode === "demo" ? "DEMO · команда выполнена в имитации" : (result.confirmed ? "Подтверждено: " : "Отправлено: ") + commandLabel(command));
    if (!silent) notify(state?.mode === "demo" ? "DEMO: изменена имитация. Микшер не управляется." : result.confirmed ? "Микшер подтвердил изменение" : "Команда отправлена · ждём подтверждение состояния");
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
function canBleCommand(){return Boolean(serverAvailable && state && (state.mode==='demo' || state.connection.ble && state.ble_fresh));}
function rangeCommand(key,value){
  if(key==='phones')return {op:'phones',value};
  const [target,parameter]=key.split('/');
  return parameter || ["fx1","fx2"].includes(target) ? {op:"parameter",target,parameter:parameter || "level",value} : {op:"level",target,value};
}
async function pumpRange(key){
  if(sending.has(key) || !outbox.has(key) || !serverAvailable)return;
  const value=outbox.get(key);outbox.delete(key);sending.add(key);sendingValues.set(key,value);
  try{if(!await send(rangeCommand(key,value),true)){edits.delete(key);renderLevels();renderPhones();}}
  finally{sending.delete(key);sendingValues.delete(key);if(outbox.has(key))pumpRange(key);}
}
function scheduleRange(key,value,flush=false){
  clearTimeout(queued.get(key));
  if(sendingValues.get(key)===value){outbox.delete(key);queued.delete(key);return;}
  outbox.set(key,value);
  if(flush){queued.delete(key);pumpRange(key);}
  else queued.set(key,setTimeout(()=>{queued.delete(key);pumpRange(key);},90));
}
function pendingEdit(key,value){
  const pending={value,at:Date.now(),sync:key==='phones' ? state?.phones?.at : state?.last_sync};
  edits.set(key,pending);
  setTimeout(()=>{
    if(edits.get(key)===pending){edits.delete(key);notify("Микшер не подтвердил заданное значение. Показано прочитанное состояние.",true);renderLevels();renderPhones();}
  },12000);
}
function wireRange(input, target) {
  let editedKey=null;
  input.addEventListener("input",()=>{
    if(input.disabled || !(target()==='phones' ? canBleCommand() : canCommand(true)))return;
    const key=target(),value=Number(input.value);editedKey=key;
    pendingEdit(key,value);scheduleRange(key,value);
    renderLevels();renderPhones();
  });
  input.addEventListener("change",()=>{
    if(input.disabled || !(target()==='phones' ? canBleCommand() : canCommand(true)))return;
    const key=editedKey || target(),value=edits.get(key)?.value ?? Number(input.value);editedKey=null;
    scheduleRange(key,value,true);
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
  $("#selectedMidi").textContent=`Фейдеры: ${layer.toUpperCase()}`;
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
  document.querySelectorAll("[data-bus],[data-fx]").forEach(button=>{
    const active=(button.dataset.bus || button.dataset.fx)===layer;
    button.classList.toggle("selected",active);
    if(button.tagName==='BUTTON')button.setAttribute('aria-pressed',String(active));
  });
  $('#usbButton').setAttribute('aria-pressed',String(selected==='usb'));
}
function render(newState) {
  if(newState.type==='meters'){if(state){state.meters=newState.meters;renderMeter();}return;}
  newState={...newState,catalog:newState.catalog ?? state?.catalog ?? {}};
  if(state && state.mode!==newState.mode){for(const timer of queued.values())clearTimeout(timer);queued.clear();outbox.clear();edits.clear();}
  state=newState;
  // Only an actual newly received dump clears pending level requests.
  for (const [key,pending] of edits) {
    const [target,parameter="level"]=key.split('/');
    const actual=target==='phones' ? newState.phones?.raw : parameter==="level" ? newState.levels[target]?.cc ?? newState.parameters?.[target]?.level?.midi : newState.parameters?.[target]?.[parameter]?.midi;
    if((target==='phones' ? newState.phones?.at!==pending.sync : newState.last_sync!==pending.sync) && actual===pending.value)edits.delete(key);
  }
  const demo=state.mode==="demo";
  $("#demoNotice").classList.toggle("hidden",!demo);
  $("#feedbackNote").textContent=demo ? "DEMO: уровни и индикаторы имитируются." : "Показаны значения, полученные от микшера.";
  $("#snapshotDescription").textContent=demo ? "Имитация слотов · 1–15" : "Внутренние слоты микшера · 1–15";
  $("#offlineNotice").classList.toggle("hidden",state.fresh);
  $("#offlineNotice").textContent=state.error ? `Нет свежих данных: ${state.error}. Повторное подключение выполняется автоматически; старые значения не подтверждают текущее состояние.` : "Нет свежих данных. Показано последнее известное состояние; управление временно ограничено.";
  $("#modeBadge").textContent=demo ? "ДЕМОРЕЖИМ" : "FLOW 8 · USB + BLE";
  $("#modeBadge").classList.toggle("demo",demo);
  for(const [id,key] of [["usbStatus","usb"],["bleStatus","ble"],["mqttStatus","mqtt"]]) {
    $("#"+id).classList.toggle("online",!demo && state.connection[key]);
    $("#"+id).classList.toggle("demo",demo);
    $("#"+id).title=demo ? "Имитация: физическое подключение не используется" : key==='ble' ? state.ble_status?.message || 'Нет соединения' : state.connection[key] ? "Подключено" : "Не подключено";
  }
  document.querySelectorAll(".snapshot-button").forEach(b=>b.disabled=!canCommand() && !canBleCommand());
  $('#allMute').disabled=!canCommand();
  document.querySelectorAll("#channelActions button").forEach(b=>b.disabled=!canCommand());
  for(const button of document.querySelectorAll('.snapshot-button')){
    const slot=Number(button.dataset.slot),name=state.snapshot_names?.[slot-1];
    button.title=`Снапшот ${slot}${name ? ": "+name : ""}. Нажатие: загрузить. Удержание или Shift+Enter: редактировать.`;
    button.classList.toggle('empty',state.snapshot_names_known && !name);
    button.classList.toggle('loaded',state.last_loaded_slot===slot);
    button.setAttribute('aria-label',button.title);
  }
  if($("#channelDialog").open)updateParameterControls();
  const last=state.commands[0];
  const lastSnapshot=state.commands.find(command=>command.op==="snapshot");
  document.querySelectorAll(".snapshot-button").forEach(button=>button.classList.toggle("requested",Number(button.dataset.slot)===lastSnapshot?.slot));
  const prefix=demo ? "DEMO-запрос" : "Последняя команда";
  const slotNote=state.last_loaded_slot==null ? '' : ` Последним загружен слот ${state.last_loaded_slot}.`;
  $("#lastCommand").textContent = !last ? (demo ? "DEMO: запросов ещё нет. Микшер не управляется." : "Команд в этой сессии ещё нет."+slotNote) : last.op==="snapshot" ? `${prefix}: загрузить снапшот ${last.slot}.${demo ? ' Результат имитируется.' : slotNote}` : `${prefix}: ${commandLabel(last)}.`;
  $("#artAppLed").setAttribute("fill", demo ? "#c8a665" : state.connection.ble ? "#6ddce4" : "#617579");
  renderLevels();
  renderMeter();
  renderMuteControls();
  renderPhones();renderPorts();
  if($('#snapshotDialog').open)renderSnapshotEditor();
  renderAge();
}
function commandLabel(command) {
  if(command.op==='phones')return 'PHONES: громкость наушников';
  if(command.op.startsWith('snapshot_'))return `Снапшот ${command.slot}: ${{snapshot_save:'сохранить текущие настройки',snapshot_rename:'переименовать',snapshot_delete:'очистить'}[command.op]}`;
  const target=state?.levels[command.target]?.name || command.target?.toUpperCase() || "";
  if(command.op==="parameter"){
    const item=state.catalog?.[command.target]?.[command.parameter];
    return `${target}: ${item?.label || command.parameter} → ${item ? requestedParameter(item,command.value,command.parameter) : command.value}`;
  }
  return ({level:`${target} → ${dbText(ccDb(command.value))}`,mute:`${target}: Mute ${command.value ? "вкл." : "выкл."}`,solo:`${target}: Solo ${command.value ? "вкл." : "выкл."}`,phantom:`${target}: +48 V ${command.value ? "вкл." : "выкл."}`,all_mute:"заглушить все входы и FX",input_mute_group:command.value ? "ALL: заглушить входы" : "ALL: вернуть прежние Mute",clear_solo:"снять Solo со всех входов",sync:"прочитать состояние",tap:"TAP tempo",fx_mute:`FX Mute ${command.value ? "вкл." : "выкл."}`})[command.op] || command.op;
}
function renderAge() {
  if(!state?.last_sync) return;
  const seconds=Math.max(0,Math.floor(Date.now()/1000-state.last_sync));
  $("#syncAge").textContent=state.mode==="demo" ? "Имитация состояния" : `Состояние: ${seconds} с назад`;
}
setInterval(renderAge,1000);
function parameterText(item,entry,parameter=''){
  if(!entry)return "Нет данных";
  if(item.kind==="switch")return entry.value ? "ВКЛ" : "ВЫКЛ";
  if((parameter==='level' || parameter.startsWith('send_')) && entry.midi===0)return "OFF";
  return `${typeof entry.value==='number' ? entry.value.toFixed(item.unit==='Hz' ? 0 : 2).replace('.',',') : entry.value}${item.unit ? " "+item.unit : ""}`;
}
function requestedParameter(item,value,parameter){
  const level=parameter==='level' || parameter.startsWith('send_');
  const physical=item.kind==='switch' ? value : level ? ccDb(value) : item.physical ? item.physical[0]+(item.physical[1]-item.physical[0])*value/item.max : value;
  return parameterText(item,{midi:value,value:physical},parameter);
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
      input.addEventListener('input',()=>{output.textContent=`ЗАДАНО · ${requestedParameter(item,Number(input.value),parameter)}`;});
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
    output.textContent=!state.fresh ? 'Нет свежих данных' : parameterText(item,entry,parameter);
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
for(const button of document.querySelectorAll('button[data-fx],button[data-bus]')){
  const target=button.dataset.fx || button.dataset.bus;
  pressActions(button,()=>{selected=target;layer=target;renderLevels();},()=>showChannel(target));
}
$('#tap').addEventListener('click',()=>send({op:'tap'},true));
$('#meterHit').addEventListener('click',()=>{renderMeter();$('#meterDialog').showModal();});
pressActions($('#usbButton'),()=>{selected='usb';renderLevels();},()=>showChannel('usb'));

async function toggleInputMute(){await send({op:'input_mute_group',value:!state?.mute_groups?.inputs_restore_available});}
async function toggleFxMute(){await send({op:'fx_mute',value:state?.mute_groups?.fx_requested!==true});}
pressActions($('#allMute'),toggleFxMute,toggleInputMute);
$('#phonesHit').addEventListener('click',()=>{renderPhones();$('#phonesDialog').showModal();});
function renderMuteControls(){
  const active=Boolean(state?.mute_groups?.inputs_restore_available),fx=state?.mute_groups?.fx_requested;
  const text=`Коротко: FX Mute (${fx==null ? 'не запрашивался' : 'последняя команда '+(fx ? 'ВКЛ' : 'ВЫКЛ')}; статус FX не считывается). Долго или Shift+Enter: ${active ? 'вернуть прежние Mute входов' : 'заглушить все входы'}.`;
  $('#allMute').title=text;$('#allMute').setAttribute('aria-label',text);
  const all=state?.fresh && ['ch1','ch2','ch3','ch4','ch5','ch6','usb'].every(t=>state.parameters?.[t]?.mute?.value===true);
  $('#muteFace').setAttribute('fill',all ? '#b74438' : fx===true ? '#c79a45' : '#232c30');
  $('#muteFace').setAttribute('stroke',all ? '#ffd1bd' : fx===true ? '#f6d794' : '#c4c9cb');
  $('#allMute').classList.toggle('fx-requested',!all && fx===true);
  $('#allMute').setAttribute('aria-pressed',String(Boolean(all || fx===true)));
}

$("#sync").addEventListener("click",()=>send({op:"sync"}));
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
  queued.clear();outbox.clear();edits.clear();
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
  $('#meterHit').title=status;
  $('#meterHit').setAttribute('aria-label',status+'. Показать подробности индикаторов');
  $('#meterDetails').textContent=status+(usable ? ` · L ${meters.left_db} dB · R ${meters.right_db} dB` : '');
}
