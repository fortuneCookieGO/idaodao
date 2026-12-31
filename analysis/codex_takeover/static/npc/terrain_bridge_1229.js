// WeGame 2026-12-29 DX12 guarded main-thread terrain + player pose bridge.
// Runs only from the verified UISlotManager::Tick (0x016d2770) main-thread hook.
(() => {
 function validRid(value){
  return typeof value==='string'&&/^[1-9][0-9]{0,19}$/.test(value)&&
   (value.length<20||value<='18446744073709551615');
 }
 function validContext(c){
  return c&&typeof c.scene==='string'&&c.scene.length>0&&c.scene.length<=128&&
   validRid(c.actor)&&Number.isInteger(c.map_id)&&c.map_id>0&&c.map_id<2147483648&&
   (c.history_nonce===undefined||(typeof c.history_nonce==='string'&&/^[0-9a-f]{32}$/.test(c.history_nonce)));
 }
 function makePlayerSample(context,actualActor,physical,factor,layer){
  if(!validContext(context)||context.actor!==actualActor||!Array.isArray(physical)||physical.length!==3||
   physical.some(v=>typeof v!=='number'||!Number.isFinite(v)||Math.abs(v)>2147483647)||
   (factor!==1&&factor!==2)||!Number.isInteger(layer)||layer<0||layer>255)return null;
  return {kind:'npc_player_sample',scene:context.scene,actor:context.actor,map_id:context.map_id,
   position:[Math.trunc(physical[0]),Math.trunc(physical[1]),Math.trunc(physical[2]/factor),layer],
   physical_position:physical.slice(),z_factor:factor};
 }
 function freshRollOrigin(job,c){
  return validContext(c)&&job&&['scene','actor','map_id'].every(k=>job[k]===c[k])&&
   Array.isArray(job.points)&&job.points.length>0&&job.points.length<=64&&
   job.points.every(p=>p&&typeof p.key==='string'&&/^(entry-motion:[0-9]+:[0-9]+:[0-9]+|air-entry-land:[0-9]+)$/.test(p.key));
 }
 function makeFacingSample(vector,physicalVector,mode){
  const valid=v=>Array.isArray(v)&&v.length===2&&v.every(x=>typeof x==='number'&&Number.isFinite(x));
  if(!valid(vector)||!valid(physicalVector)||!Number.isInteger(mode)||mode<0||mode>2)return null;
  const length=Math.hypot(...vector);
  if(length<.5||length>1.5)return null;
  return {known:true,vector:vector.slice(),physical_vector:physicalVector.slice(),direction_mode:mode,
   unit:[vector[0]/length,vector[1]/length],getter:0x165ce40,component_getter:0x170ea80,
   reason:'wegame 12-29 actor virtual+D0 -> view virtual+230 -> physics+E0/E4',
   policy:'original-owned-actor-direction-read-only'};
 }

 const base=Process.getModuleByName('WuXia_Client_dx12.exe').base;
 const at=v=>base.add(v-0x400000);
 const signature=p=>Array.from(new Uint8Array(p.readByteArray(16))).map(v=>v.toString(16).padStart(2,'0')).join('');

 // Verified 2026-12-29 DX12 signatures
 const HEIGHT_QUERY_VA=0x0093b640;
 const HEIGHT_QUERY_SIG='56574883ec48803df4b0a80600756a48';
 const G_WORLD_VA=0x07667548;
 const G_TERRAIN_PROVIDER_VA=0x0743a6d8;
 const PLAYER_VT_VA=0x057a94a8;
 const CTRL_VT_VA=0x0566a5a8;

 const sampleGuards=[
  [0x015357b0,'4889c8488b89880500004885c9750748'], // GetPosition (sec vt+0xe8)
  [0x015f7590,'b89c00000048038100010000c3cccccc'], // ViewGetPos (view vt+0x1e8)
  [0x014e4450,'488b8110050000c3cccccccccccccccc'], // GetActorID (sec vt+0xb0)
  [0x0165a510,'8b81e4050000c3'],                   // GetLayer (sec vt+0xf0)
  [0x00d0bb30,'488d81e4050000c3']                  // GetLayerPtr (sec vt+0xf8)
 ];

 let queue=[],scene=null,height=null,context=null;
 let lastSampleTime=0,lastSampleReason=null,touchdown=null,gatherEndpoint=null;
 let sourceSequence=0,placementSequence=0,damageNumbers=[];

 function sampleReason(reason){
  if(reason!==lastSampleReason){
   lastSampleReason=reason;
   send({kind:'npc_player_sample_unavailable',reason,scene:context?.scene});
  }
 }

 function armContext(){recv('npc_scene_context',message=>{
  const incoming=message.payload;
  if(!validContext(incoming)){
   context=null;queue=[];scene=null;gatherEndpoint=null;damageNumbers=[];
   lastSampleTime=0;lastSampleReason=null;touchdown=null;sourceSequence=0;
   if(incoming!==null)send({kind:'npc_scene_context_rejected'});
  }else{
   if(!context||['scene','actor','map_id','history_nonce'].some(k=>context[k]!==incoming[k])){
    queue=[];scene=incoming.scene;gatherEndpoint=null;touchdown=null;sourceSequence=0;damageNumbers=[];
   }
   context={scene:incoming.scene,actor:incoming.actor,map_id:incoming.map_id};
   if(incoming.history_nonce!==undefined)context.history_nonce=incoming.history_nonce;
   lastSampleTime=0;lastSampleReason=null;
   send({kind:'npc_scene_context_active',...context});
  }
  armContext();
 });}
 armContext();

 function armHeight(){recv('npc_height_query',message=>{
  const job=message.payload;
  if(job&&typeof job.request_id==='string'&&Array.isArray(job.points)&&job.points.length>0&&job.points.length<=64&&queue.length<128&&
   (!context||['scene','actor','map_id'].every(k=>job[k]===context[k]))){
   if(scene!==job.scene){queue=[];scene=job.scene;gatherEndpoint=null;}
   const group=job.points.length===4&&typeof job.gather_group==='string'&&/^[0-9a-f]{16}$/.test(job.gather_group)?job.gather_group:null;
   queue.push({...job,gather_group:group,index:0,results:[]});
  }
  armHeight();
 });}
 armHeight();

 function armHeightCancel(){recv('npc_height_cancel',message=>{
  const job=message.payload;
  if(validContext(job)&&Array.isArray(job.request_ids)&&job.request_ids.length>0&&job.request_ids.length<=128&&
     job.request_ids.every(id=>typeof id==='string'&&/^[0-9a-f]{32}$/.test(id))){
   const ids=new Set(job.request_ids);
   queue=queue.filter(row=>!ids.has(row.request_id)||!['scene','actor','map_id'].every(k=>row[k]===job[k]));
  }
  armHeightCancel();
 });}
 armHeightCancel();

 function armTouchdown(){recv('npc_air_touchdown',message=>{
  const job=message.payload;
  if(context&&job&&['scene','actor','map_id'].every(k=>job[k]===context[k])&&
     [job.x,job.y,job.physical_z].every(Number.isFinite)&&[1,2].includes(job.z_factor))
   touchdown={...job,expires:Date.now()+400};
  armTouchdown();
 });}
 armTouchdown();

 function armDamageNumbers(){recv('npc_damage_numbers',message=>{
  const job=message.payload;
  if(validContext(context)&&job&&['scene','actor','map_id'].every(k=>job[k]===context[k])&&
     Array.isArray(job.hits)&&job.hits.length>0&&job.hits.length<=64&&
     job.when_native_record_missing!==true&&damageNumbers.length<128){
   damageNumbers.push(job);
  }
  armDamageNumbers();
 });}
 armDamageNumbers();

 function showDamageNumbers(job){
  const rendered=[],numbers=[];
  let failure=null;
  try{
   const world=at(G_WORLD_VA).readPointer();
   if(world.isNull())throw Error('native world not active');
   const player=world.add(0x130).readPointer();
   if(player.isNull()||!player.readPointer().equals(at(PLAYER_VT_VA))||player.add(0xfa1).readU8()!==0||
      String(player.add(0x530).readU64())!==job.actor)throw Error('native player changed');
   const root=at(0x080cd558).readPointer();
   const entry=at(0x015c5f10),lookup=at(0x004929b0);
   if(root.isNull())throw Error('native number renderer not active');
   if(signature(entry)!=='5541574156415541545657534881ec98'||
      signature(lookup)!=='4157415641554154565755534883ec28')throw Error('original number renderer unavailable');
   const manager=root.add(0x40).readPointer();
   if(manager.isNull()||manager.add(0x10).readPointer().isNull()||manager.add(0x18).readU32()===0)
    throw Error('number renderer not ready');
   const findActor=new NativeFunction(lookup,'pointer',['uint64']);
   const show=new NativeFunction(entry,'void',['pointer','uint64','uint64','int','int','pointer','pointer']);
   const text=Memory.alloc(16);text.writeByteArray(new Uint8Array(16));text.add(15).writeU8(15);
   const source=uint64(job.actor);
   for(const hit of job.hits){
    if(!hit||!Number.isInteger(hit.amount)||hit.amount<=0||!validRid(hit.target))continue;
    const target=uint64(hit.target);
    const unit=findActor(target);
    if(unit.isNull())continue;
    const caster=hit.source===undefined?source:uint64(hit.source);
    const self=hit.target===job.actor;
    const extra=Number.isInteger(hit.extra)&&hit.extra>0&&hit.extra<=hit.amount?hit.extra:0;
    const weather=Number.isInteger(hit.weather)&&hit.weather>0&&extra+hit.weather<=hit.amount?hit.weather:0;
    const main=hit.amount-extra-weather;
    const draw=(style,amount)=>{
     show(manager,caster,target,style,amount,text,ptr(0));
     numbers.push({target:hit.target,style,amount});
    };
    if(main>0){
     const style=self?(hit.critical?11:9):(hit.critical?2:1);
     draw(style,main);
    }
    if(extra>0)draw(self?30:29,extra);
    if(weather>0)draw(self?34:33,weather);
    rendered.push(hit);
   }
  }catch(error){failure=String(error);}
  if(numbers.length)send({kind:'npc_damage_numbers_dispatched',scene:job.scene,map_id:job.map_id,time_ms:Date.now(),hits:rendered,numbers});
  else if(failure)send({kind:'npc_damage_numbers_unavailable',scene:job.scene,map_id:job.map_id,time_ms:Date.now(),requested:job.hits.length,rendered:0,reason:failure});
 }

 function onFootTouchdownReady(player,control,air){
  const entry=at(0x004d3480);
  return air.flags===0x40004&&!air.forced&&!air.extra&&player.add(0x578).readPointer().isNull()&&
     player.add(0x5a8).readPointer().isNull()&&control.add(0x10).readPointer().equals(player)&&
     player.add(0x1755).readU8()===0&&control.readPointer().add(0x38).readPointer().equals(entry)&&
     signature(entry)==='564883ec20488b411080b85517000000';
 }

 function landOnFoot(job,result,player,control,air){
  const [x,y,z]=result.physical_position,delta=z-job.physical_z,entry=at(0x004d3480);
  if(result.z_factor!==job.z_factor||Math.hypot(x-job.x,y-job.y)>25||delta<-20||delta>60||
     !onFootTouchdownReady(player,control,air))return air;
  new NativeFunction(entry,'void',['pointer'])(control);
  const flags=control.add(0x18).readU32(),forced=player.add(0x175e).readU8(),extra=player.add(0x1b34).readS32();
  const value=Boolean((flags&0x40000)||forced||extra);
  send({kind:'npc_air_touchdown_result',scene:job.scene,actor:job.actor,map_id:job.map_id,flags,value});
  const resultAir={...air,flags,forced,extra,value};
  return {...resultAir,touchdown_ready:onFootTouchdownReady(player,control,resultAir)};
 }

 function samplePlayer(force=false,landing=null){
  if(!context)return;
  const now=Date.now();
  if(!force&&now>=lastSampleTime&&now-lastSampleTime<150)return;
  lastSampleTime=now;
  try{
   for(const [va,expectedBytes] of sampleGuards){
    if(!signature(at(va)).startsWith(expectedBytes))throw Error('position getter signature '+va.toString(16));
   }
   const world=at(G_WORLD_VA).readPointer();
   if(world.isNull())throw Error('world unavailable');
   const player=world.add(0x130).readPointer();
   if(player.isNull())throw Error('local player unavailable');
   if(!player.readPointer().equals(at(PLAYER_VT_VA))||player.add(0xfa1).readU8()!==0)
    throw Error('local player type/availability');
   const secondary=player.add(0x20),vt=secondary.readPointer();
   if(vt.isNull()||
      !vt.add(0xb0).readPointer().equals(at(0x014e4450))||
      !vt.add(0xe8).readPointer().equals(at(0x015357b0))||
      !vt.add(0xf0).readPointer().equals(at(0x0165a510))||
      !vt.add(0xf8).readPointer().equals(at(0x00d0bb30)))
    throw Error('local player position/RID/layer vtable');

   // 0x14e42a0(this=player+0x20) returns [this+0x510] = [player+0x530]
   const actor=String(player.add(0x530).readU64());
   if(actor!==context.actor)throw Error('local player identity changed');

   // 0x1535600(this=player+0x20) selects [player+0x5a8] || [player+0x5a0]
   let view=player.add(0x5a8).readPointer();
   if(view.isNull())view=player.add(0x5a0).readPointer();
   if(view.isNull())throw Error('physics view unavailable');
   const viewVt=view.readPointer();
   if(viewVt.isNull()||!viewVt.add(0x1e8).readPointer().equals(at(0x015f7590)))
    throw Error('physics view position vtable');
   const physics=view.add(0x100).readPointer();
   if(physics.isNull())throw Error('physics object unavailable');

   const layer=player.add(0x604).readU8();
   const p=physics.add(0x9c);
   const physical=[p.readFloat(),p.add(4).readFloat(),p.add(8).readFloat()];

   const provider=at(G_TERRAIN_PROVIDER_VA).readPointer();
   if(provider.isNull())throw Error('terrain provider unavailable');
   const flag=provider.add(0x235).readU8();
   if(flag!==0&&flag!==1)throw Error('terrain height scale flag');

   if(!at(G_WORLD_VA).readPointer().equals(world)||
      !world.add(0x130).readPointer().equals(player)||
      String(player.add(0x530).readU64())!==actor||
      player.add(0x604).readU8()!==layer)
    throw Error('local player/layer changed during sample');

   const result=makePlayerSample(context,actor,physical,flag===0?2:1,layer);
   if(!result)throw Error('physics coordinate bounds');

   // Transport mode at player+0x53c
   try{
    const mode=player.add(0x53c).readS32();
    if(mode>=0&&mode<=5){
     result.native_transport={known:true,mode,
      alternate_physics:!player.add(0x5a8).readPointer().isNull(),
      pending:0,policy:'original-owned-transport-fields-read-only'};
    }
   }catch(_){}

   // On-foot IsAir: ctrl+0x18 bit18 OR player+0x175e OR player+0x1b34
   try{
    let air={known:false,value:null,reason:'unverified on-foot Air getter'};
    if(signature(at(0x01655cb0))==='564883ec208b814c05000085c0750d48'&&
       signature(at(0x01535820))==='8b4118c3cccccccccccccccccccccccc'&&
       vt.add(0x250).readPointer().equals(at(0x01655cb0))&&
       [0,3].includes(player.add(0x56c).readS32())&&player.add(0x53c).readS32()===0){
     const control=player.add(0xeb0).readPointer();
     if(!control.isNull()&&control.readPointer().equals(at(CTRL_VT_VA))&&
        control.readPointer().add(0x360).readPointer().equals(at(0x01535820))){
      const flags=control.add(0x18).readU32(),forced=player.add(0x175e).readU8(),extra=player.add(0x1b34).readS32();
      const ownAir=Boolean((flags&0x40000)||forced||extra),linked=!player.add(0x578).readPointer().isNull();
      air={known:ownAir||!linked,value:ownAir?true:linked?null:false,flags,forced,extra,
       reason:linked&&!ownAir?'linked Air predicate not inspected':'original on-foot Air fields'};
      if(ownAir&&signature(at(0x03a1bff0))==='f30f10442428f30f118964020000f30f'&&
         control.readPointer().add(0x210).readPointer().equals(at(0x03a1bff0))){
       const mode=control.add(0x18).readU32();
       if(mode===0x40002||mode===0x40003){
        const parameters=[0x198,0x19c,0x1a0,0x264].map(offset=>control.add(offset).readFloat());
        if(parameters.every(Number.isFinite))air.motion=[mode,...parameters];
       }
      }
      air.touchdown_ready=onFootTouchdownReady(player,control,air);
      if(landing)air=landOnFoot(landing,result,player,control,air);
     }
    }
    result.native_air={...air,policy:'original-owned-air-fields-read-only'};
   }catch(_){
    result.native_air={known:false,value:null,reason:'Air getter unavailable',policy:'original-owned-air-fields-read-only'};
   }

   // Actor logical direction getter: sec_vt+0xd0 (0x165cc90) -> view_vt+0x230 (0x170e8d0) -> physics+0xe0/0xe4
   try{
    result.native_facing={known:false,reason:'unverified original actor direction getter',policy:'original-owned-actor-direction-read-only'};
    if(signature(at(0x0165ce40))==='564883ec204889d04889ca488b898805'&&
       signature(at(0x0170ea80))==='b8e000000048038100010000c3cccccc'&&
       signature(at(0x004773b0))==='488b8900010000e904000000cccccccc'&&
       vt.add(0xd0).readPointer().equals(at(0x0165ce40))&&
       viewVt.add(0x230).readPointer().equals(at(0x0170ea80))&&
       viewVt.add(0x228).readPointer().equals(at(0x004773b0))&&
       [0,1].includes(player.add(0x53c).readS32())&&[0,3].includes(player.add(0x56c).readS32())&&
       player.add(0x578).readPointer().isNull()){
     const vector=[physics.add(0xe0).readFloat(),physics.add(0xe4).readFloat()];
     const current=[physics.add(0xd8).readFloat(),physics.add(0xdc).readFloat()];
     const value=makeFacingSample(vector,current,physics.add(0x104).readS32());
     if(value&&view.add(0x100).readPointer().equals(physics)&&world.add(0x130).readPointer().equals(player)&&
        String(player.add(0x530).readU64())===actor)result.native_facing=value;
    }
   }catch(_){
    result.native_facing={known:false,reason:'direction getter unavailable',policy:'original-owned-actor-direction-read-only'};
   }

   // Guarded StatusWater (enum 24, RB-tree at player+0x16c8) & StatusBattle (enum 14, i32 at player+0xfd4 == 2)
   try{
    const ptrOK=p=>!p.isNull()&&p.compare(ptr('0x10000'))>=0&&p.compare(ptr('0x7fffffffffff'))<=0&&p.and(7).isNull();
    let water={known:false,value:null,status_enum:24,nodes:0,bytes:0,age_ms:0,reason:'water status guard mismatch'};
    if(signature(at(0x0099b4f9))==='83f8180f8583000000488b8bc8160000'){
     const tree=player.add(0x16c8).readPointer();
     if(tree.isNull()){
      water={known:true,value:false,status_enum:24,nodes:0,bytes:8,age_ms:0,reason:'original null status tree returns false'};
     }else if(ptrOK(tree)){
      const sentinel=tree.add(8);
      let cur=tree.add(0x18).readPointer(),candidate=null,nodes=0,bytes=16,ok=true,err='stable native status tree';
      let low=-2147483649,high=2147483647;
      const seen=new Set();
      while(!cur.isNull()){
       if(++nodes>64){ok=false;err='node budget';break;}
       if(!ptrOK(cur)||cur.equals(sentinel)||seen.has(cur.toString())){ok=false;err='invalid/cyclic node';break;}
       seen.add(cur.toString());
       const key=cur.add(0x20).readS32(),cnt=cur.add(0x24).readS32();
       bytes+=0x28;
       if(key<=low||key>high){ok=false;err='tree ordering';break;}
       if(key>=24){candidate={key,count:cnt};high=key;cur=cur.add(8).readPointer();}
       else{low=key;cur=cur.readPointer();}
      }
      if(ok){
       water={known:true,value:candidate!==null&&candidate.key===24&&candidate.count>0,status_enum:24,nodes,bytes,age_ms:0,reason:err};
      }else{
       water={known:false,value:null,status_enum:24,nodes,bytes,age_ms:0,reason:err};
      }
     }
    }
    let battle={known:false,value:null,actor_state:null,bytes:0,reason:'battle status guard mismatch'};
    if(signature(at(0x0099b585))==='83f80e753883bbd40f000002400f94c6'){
     const st=player.add(0xfd4).readS32();
     battle={known:true,value:st===2,actor_state:st,bytes:4,reason:'stable original battle state'};
    }
    result.native_status={water,battle};
   }catch(err){
    result.native_status={water:{known:false,value:null,status_enum:24,nodes:0,bytes:0,age_ms:0,reason:String(err).slice(0,120)}};
   }

   if(context.history_nonce!==undefined){
    if(sourceSequence>=Number.MAX_SAFE_INTEGER)throw Error('position source sequence exhausted');
    result.history_nonce=context.history_nonce;
    result.source_sequence=++sourceSequence;
   }
   if(placementSequence>=Number.MAX_SAFE_INTEGER)throw Error('placement position sequence exhausted');
   result.placement_sequence=++placementSequence;
   lastSampleReason=null;
   send(result);
   return result;
  }catch(e){sampleReason(String(e));}
 }

 globalThis.__offlineNpcTerrainPlacementContext=()=>context&&lastSampleTime>0&&lastSampleReason===null&&
  Date.now()-lastSampleTime<=400?{...context}:null;
 globalThis.__offlineNpcTerrainPlacementSample=()=>samplePlayer(true)??null;

 function runTerrainTick(){
  const landing=touchdown;touchdown=null;
  if(landing&&Date.now()<=landing.expires)samplePlayer(true,landing);
  else samplePlayer();
  if(damageNumbers.length){
   const job=damageNumbers.shift();
   showDamageNumbers(job);
  }
  if(!queue.length)return;
  if(height===null){
   if(signature(at(HEIGHT_QUERY_VA))!==HEIGHT_QUERY_SIG)return;
   height=new NativeFunction(at(HEIGHT_QUERY_VA),'uint8',['pointer','pointer','pointer','int','pointer']);
  }
  const scratch=Memory.alloc(12);
  let checks=0;
  for(let processed=0;processed<8&&queue.length;processed++){
   const job=queue[0],p=job.points[job.index],r={key:p.key,x:p.x,y:p.y,ok:false};
   const endpoint=job.gather_group&&job.index===3?
    JSON.stringify([job.scene,job.actor,job.map_id,job.gather_group,p.x,p.y,p.layer??0,job.seed_z]):null;
   const previous=endpoint!==null&&gatherEndpoint?.key===endpoint?gatherEndpoint:null;
   if(checks===4&&!previous)break;
   let reused=false;
   try{
    const provider=at(G_TERRAIN_PROVIDER_VA).readPointer();
    if(provider.isNull())throw Error('terrain provider not ready');
    const flag=provider.add(0x235).readU8(),factor=flag===0?2:1;
    if(previous&&previous.provider.equals(provider)&&previous.ground.z_factor===factor){
     Object.assign(r,previous.ground);reused=true;
    }else{
     if(checks===4)break;
     scratch.writeFloat(p.x);scratch.add(4).writeFloat(p.y);scratch.add(8).writeFloat(job.seed_z*factor);
     const ok=height(scratch,scratch.add(4),scratch.add(8),p.layer??0,ptr(0));
     const z=scratch.add(8).readFloat(),x=scratch.readFloat(),y=scratch.add(4).readFloat();
     if(ok&&Number.isFinite(z)&&Math.abs(x-p.x)<=1&&Math.abs(y-p.y)<=1){
      const wireZ=Math.trunc(z/factor);
      if(wireZ>=-2147483648&&wireZ<=2147483647){
       const ground={ok:true,physical_z:z,wire_z:wireZ,z_factor:factor};
       Object.assign(r,ground);
       if(endpoint!==null)gatherEndpoint={key:endpoint,provider,ground};
      }
     }
     if(!r.ok)r.reason='height lookup failed or adjusted XY';
    }
   }catch(e){
    if(checks===4)break;
    r.reason=String(e);
   }
   if(!reused)checks++;
   job.results.push(r);job.index++;
   if(job.index===job.points.length){
    if(freshRollOrigin(job,context))samplePlayer(true);
    send({kind:'npc_height_result',request_id:job.request_id,scene:job.scene,actor:job.actor,map_id:job.map_id,points:job.results});
    queue.shift();
   }
  }
 }

 globalThis.__offlineNpcTerrainTick=()=>{runTerrainTick();};
 send({kind:'npc_terrain_bridge_ready',build:'wegame_20261229',player_sampling:true,sample_interval_ms:150});
})();
