"""Isolated real browser/API queue; no real character files or live game."""
from pathlib import Path
import copy,json,subprocess,sys,tempfile,threading,time
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gm_server import GMApp,handler_class
from gm_core import CommandBus,WALLETS,WALLET_LIMITS
from gm_features import PRESETS,item_catalog
from native_mall_catalog import MallCatalog
from gift_catalog import load_catalog

HERE=Path(__file__).resolve().parents[1]
NODE='C:/Users/ADMIN/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
with tempfile.TemporaryDirectory() as temporary:
    bus=CommandBus(Path(temporary)/'commands.sqlite3');catalog=MallCatalog();items=item_catalog(catalog)
    roles=[dict(actor_id='9000001',name='GM验收角色',career='五毒',level=130),dict(actor_id='9000002',name='另一个角色',career='太白',level=110)]
    fixture=dict(online=True,gm_version=3,updated_at=time.time(),items=[],equipment=[],bag_slots=50,special_bag_slots=300,
        installed_bag_slots=10,installed_bags=[],wallets={k:'1000000' for k in WALLETS},
        powers={'0':[10390,10390],'1':[718,718],'3':[100,100],'4':[1500,3000]},
        power_labels={'0':'气血','1':'内息','3':'定力','4':'杀意'},cooldowns={},skills=[],
        attributes={'力道':300,'根骨':400,'气劲':500,'身法':600,'洞察':700},ratings={'gongli':1234,'zhanli':2345},
        vitality={'current':1234,'maximum':64000},progression=[dict(name=k,detail='已有记录') for k in ['心法','经脉','灵势','经纬','珑铸','领悟','身份']],
        presets={k:[dict(template_id=t,count=n,bound=b,name=items[str(t)]['name']) for t,n,b in rows] for k,(_,rows) in PRESETS.items()},
        preset_labels={k:v[0] for k,v in PRESETS.items()})
    app=SimpleNamespace(token='isolated-v3-ui-token',bus=bus,catalog=catalog,fixed_gifts=load_catalog()['items'],stopping=threading.Event())
    def state(actor=None):
        selected=copy.deepcopy(fixture);selected.update(next((r for r in roles if r['actor_id']==actor),roles[0]));selected['online']=selected['actor_id']=='9000001'
        return dict(roles=roles,selected=selected,game_running=True,gm_version=3,live_gm_version=3,
            active_actor='9000001',history=bus.history(),currencies=WALLETS,wallet_limits=WALLET_LIMITS,level_range=[1,200],worker_error=None)
    app.state=state;app.role=lambda actor:next((dict(r,actor_id=int(r['actor_id'])) for r in roles if r['actor_id']==str(actor)),None)
    app.find_items=lambda *args:GMApp.find_items(app,*args)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(app));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        r=subprocess.run([NODE,str(Path(__file__).with_suffix('.cjs')),f'http://127.0.0.1:{server.server_port}/'],capture_output=True,text=True,timeout=90)
        print(r.stdout);print(r.stderr)
        if r.returncode:raise SystemExit(r.returncode)
        commands=bus.history();assert len(commands)==3,commands
        assert all(r['actor']=='9000001' and r['state']=='pending' for r in commands)
        print('All browser mutations remained in isolated temporary queue; real save untouched.')
    finally:server.shutdown();server.server_close();thread.join()
