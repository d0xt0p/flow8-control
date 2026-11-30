"""Build a self-contained, offline DEMO. Does not load any hardware drivers."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "flow8_control"))
from backend.model import State
from backend.protocol import cc_to_db

state = State(demo=True)
values = (103, 0, 88, 84, 96, 92, 100, 107, 99, 86)
state.update({key: {"cc": value, "db": round(cc_to_db(value), 2)}
              for key, value in zip(state.levels, values)})
state.init_demo()
shim = r"""
// Standalone DEMO only. This file cannot connect to USB, Bluetooth or MQTT.
const demoState = __STATE__;
demoState.last_sync = Date.now()/1000;
function demoSet(target,parameter,value){
  const item=demoState.catalog[target][parameter];
  const physical=parameter==='level' || parameter.startsWith('send_') ? value===0 ? -144 : -70+(value-1)*80/126 : item.physical ? item.physical[0]+(item.physical[1]-item.physical[0])*value/item.max : value;
  demoState.parameters[target][parameter]={value:typeof physical==='number' ? Math.round(physical*100)/100 : physical,midi:value,source:'demo',confidence:'demo'};
  if(parameter==='level' && demoState.levels[target])Object.assign(demoState.levels[target],{cc:value,db:Math.round(physical*100)/100});
}
window.fetch = async (url, options={}) => {
  if (String(url).includes('api/command')) {
    const command = JSON.parse(options.body);
    if(command.op==='parameter'){
      if(command.parameter==='phantom')demoSet(command.target,'mute',true);
      demoSet(command.target,command.parameter,command.value);
    }
    if(command.op==='phones')demoState.phones={raw:command.value,db:phonesDb(command.value),at:Date.now()/1000,fresh:true};
    if(command.op==='snapshot_save' || command.op==='snapshot_rename')demoState.snapshot_names[command.slot-1]=command.name || demoState.snapshot_names[command.slot-1] || `Snapshot ${command.slot}`;
    if(command.op==='snapshot_delete')demoState.snapshot_names[command.slot-1]=null;
    if(command.op==='fx_mute')demoState.mute_groups.fx_requested=command.value;
    if(command.op==='input_mute_group'){
      const targets=['ch1','ch2','ch3','ch4','ch5','ch6','usb'];
      if(command.value){
        if(!demoState._muteRestore)demoState._muteRestore=Object.fromEntries(targets.map(t=>[t,demoState.parameters[t].mute.value]));
        for(const t of targets)demoSet(t,'mute',true);
      }else if(demoState._muteRestore){for(const [t,v] of Object.entries(demoState._muteRestore))demoSet(t,'mute',v);delete demoState._muteRestore;}
      demoState.mute_groups.inputs_restore_available=Boolean(demoState._muteRestore);
    }
    if(['mute','solo','phantom'].includes(command.op)){if(command.op==='phantom')demoSet(command.target,'mute',true);demoSet(command.target,command.op,command.value);}
    if (command.op === 'level') {
      demoSet(command.target,'level',command.value);
      const level = demoState.levels[command.target];
      level.cc = command.value;
      level.db = command.value === 0 ? -144 : Math.round((-70+(command.value-1)*80/126)*100)/100;
    }
    if (command.op === 'snapshot') {
      demoState.last_loaded_slot=command.slot;
      delete demoState._muteRestore;demoState.mute_groups.inputs_restore_available=false;
      let i=0;
      for(const [key,level] of Object.entries(demoState.levels)) {
        level.cc=Math.max(0,108-command.slot*3-i++*4);
        demoSet(key,'level',level.cc);
        level.db=level.cc===0 ? -144 : Math.round((-70+(level.cc-1)*80/126)*100)/100;
      }
    }
    demoState.commands.unshift({...command,at:Date.now()/1000});
    demoState.commands=demoState.commands.slice(0,12);
    demoState.last_sync=Math.max(Date.now()/1000,demoState.last_sync+.001);
    demoState.revision++;
    return {ok:true,json:async()=>({accepted:true,simulated:true,confirmed:false})};
  }
  return {ok:true,json:async()=>structuredClone(demoState)};
};
window.WebSocket = class {
  constructor() {
    this.revision=-1;
    this.timer=setInterval(()=>{
      if(this.onmessage && this.revision!==demoState.revision){this.onmessage({data:JSON.stringify(demoState)});this.revision=demoState.revision;}
    },250);
  }
  close() { clearInterval(this.timer); if(this.onclose) this.onclose(); }
};
""".replace("__STATE__", json.dumps(state.view(), ensure_ascii=False))
web = ROOT / "flow8_control" / "web"
html = (web / "index.html").read_text(encoding="utf-8")
html = html.replace('<link rel="stylesheet" href="assets/style.css">',
                    "<style>" + (web / "style.css").read_text(encoding="utf-8") + "</style>")
html = html.replace('<script src="assets/app.js" defer></script>', "")
html = html.replace("</body>", "<script>" + shim + "</script><script>" +
                    (web / "app.js").read_text(encoding="utf-8") + "</script></body>")
html = html.replace('href="./"', 'href="#"')
destination = ROOT / "preview.html"
destination.write_text(html, encoding="utf-8")
print(destination)

