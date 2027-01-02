"""Real browser -> real API validation/queue, isolated from all user save files."""
from pathlib import Path
import copy,json,subprocess,sys,tempfile,threading
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gm_server import GMApp,handler_class
from gm_core import CommandBus,WALLETS,WALLET_LIMITS
from native_mall_catalog import MallCatalog
from career_profiles import load_profiles
from gift_catalog import load_catalog

HERE=Path(__file__).resolve().parents[1]
NODE='C:/Users/ADMIN/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
with tempfile.TemporaryDirectory() as temporary:
    bus=CommandBus(Path(temporary)/'commands.sqlite3');profile=load_profiles(110)[5]
    roles=[dict(actor_id='9000001',name='GM验收角色',career='五毒',level=110),dict(actor_id='9000002',name='另一个角色',career='神威',level=1),
           dict(actor_id='9000050',name='五十格验收角色',career='五毒',level=130),dict(actor_id='9000352',name='三百五十二格验收角色',career='五毒',level=130)]
    fixture=dict(actor_id='9000001',name='GM验收角色',career='五毒',level=110,online=True,gm_version=2,updated_at=0,
        items=[dict(template_id=2220250,guid='9001001',count=4,position=0,container=2,flags=0,subtype=0,name='特制山药粥',kind='normal')],equipment=[],
        bag_slots=32,special_bag_slots=300,installed_bag_slots=10,installed_bags=[],
        wallets={k:'1000000' for k in WALLETS},powers={'0':[10390,10390],'1':[718,718],'3':[100,100],'9':[3613,3613]},
        power_labels={'0':'气血','1':'内息','3':'定力','9':'职业资源1'},cooldowns={},skills=[{'id':s,'name':profile['skill_names'].get(str(s),str(s))} for s in profile['skills']],
        presets={'medicine':[{'template_id':2220250,'count':5,'bound':0},{'template_id':2002018,'count':5,'bound':0}],
                 'starter_gear':[{'template_id':r['template_id'],'count':1,'bound':1} for r in profile['equipment']]})
    app=SimpleNamespace(token='isolated-ui-token',bus=bus,catalog=MallCatalog(),fixed_gifts=load_catalog()['items'],stopping=threading.Event())
    def state(actor=None):
        selected=copy.deepcopy(fixture);selected.update(next((r for r in roles if r['actor_id']==actor),roles[0]))
        if actor in ('9000050','9000352'):
            slots=50 if actor=='9000050' else 352;selected['bag_slots']=slots
            selected['items']=[dict(template_id=2002018,guid='9002001',count=2,position=slots-1,container=2,flags=0,name='普通区药品'),
                               dict(template_id=2220250,guid='9002002',count=4,position=slots,container=2,flags=0,name='特殊区食物')]
            selected['installed_bags']=[dict(template_id=9554009 if slots==50 else 9554077,guid=str(9003000+i),count=1,position=i,container=3,flags=1,name='十八格包' if slots==50 else '四十格包') for i in range(1 if slots==50 else 8)]
        return dict(roles=roles,selected=selected,game_running=True,gm_version=2,live_gm_version=2,active_actor='9000001',history=bus.history(),currencies=WALLETS,wallet_limits=WALLET_LIMITS,level_range=[1,200],worker_error=None)
    app.state=state;app.role=lambda actor:next((dict(r,actor_id=int(r['actor_id'])) for r in roles if r['actor_id']==str(actor)),None)
    app.find_items=lambda *args:GMApp.find_items(app,*args)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(app))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        result=subprocess.run([NODE,str(Path(__file__).with_suffix('.cjs')),f'http://127.0.0.1:{server.server_port}/'],capture_output=True,text=True,timeout=90)
        print(result.stdout);print(result.stderr)
        if result.returncode:raise SystemExit(result.returncode)
        commands=bus.history();assert len(commands)==9,[(r['command']) for r in commands]
        assert all(r['actor']=='9000001' and r['state']=='pending' for r in commands)
        print('All nine browser mutations remained in the temporary command queue. User saves untouched.')
    finally:server.shutdown();server.server_close();thread.join()
