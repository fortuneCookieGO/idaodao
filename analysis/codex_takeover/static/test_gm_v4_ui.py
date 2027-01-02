"""Current GM page against an isolated API and queue; no user saves."""
import copy
from contextlib import nullcontext
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gm_core import CommandBus,WALLETS,WALLET_LIMITS
from gm_features import supplement
from gm_catalog import EFFECT_FILTERS
from gm_server import GMApp,handler_class
from gift_catalog import load_catalog
from native_mall_catalog import MallCatalog
from native_purchase_store import State

NODE='C:/Users/ADMIN/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
with tempfile.TemporaryDirectory() as temporary:
    catalog=MallCatalog();bus=CommandBus(Path(temporary)/'commands.sqlite3')
    roles=[dict(actor_id='9000001',name='GM更新验收',career='五毒',level=150)]
    fixture=dict(roles[0],online=True,gm_version=4,items=[],equipment=[],
        bag_slots=32,special_bag_slots=300,installed_bag_slots=10,installed_bags=[],
        wallets={k:'0' for k in WALLETS},powers={'0':[100,100],'1':[100,100],'3':[100,100]},
        power_labels={},cooldowns={},skills=[],presets={})
    saved=State([],{},{},{},{})
    saved.social.update(alliance_id=6,divination=6,applications=[dict(family_id=123,reason='',created_at=1)])
    saved.actor_activity.update(day=1,level=150,active=233,daily=89,updated_at=1)
    saved.force_calendar.update(day=1,level=150,tasks={'1':dict(period=1,expires=2)})
    saved.force_completion.update(day=1,level=150,rounds=2,finished={'2':dict()})
    saved.children['children'].append({})
    saved.partners['owned']['1']=dict(level=1,exp=0,adv_level=1,adv_progress=0,friendly=0,advanced=0,last_dispatch=0)
    saved.partners['battle_array'][0]=1
    saved.travel['yulingong']=dict(stamina=87,stamina_at=1,cleared_nodes=[101,102])
    extra=supplement(SimpleNamespace(catalog=catalog,store=SimpleNamespace(state=saved)),
        roles[0],dict(primary=[1,2,3,4,5]))
    fixture.update(extra)
    app=SimpleNamespace(token='isolated-v4-ui',bus=bus,catalog=catalog,
        fixed_gifts=load_catalog()['items'],stopping=threading.Event())
    def state(actor=None):
        return dict(roles=roles,selected=copy.deepcopy(fixture),game_running=True,
            gm_version=4,live_gm_version=4,active_actor='9000001',history=bus.history(),
            currencies=WALLETS,wallet_limits=WALLET_LIMITS,effect_filters=EFFECT_FILTERS,worker_error=None)
    app.state=state
    app.role=lambda actor:dict(roles[0],actor_id=9000001) if str(actor)=='9000001' else None
    app.find_items=lambda *args:GMApp.find_items(app,*args)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_class(app))
    lock_patch=patch('gm_server.offline_lock',lambda root:nullcontext(True));lock_patch.start()
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        result=subprocess.run([NODE,str(Path(__file__).with_suffix('.cjs')),
            f'http://127.0.0.1:{server.server_port}/'],capture_output=True,text=True,timeout=90)
        print(result.stdout);print(result.stderr)
        if result.returncode:raise SystemExit(result.returncode)
        rows=bus.history()
        assert len(rows)==8 and all(row['state']=='pending' for row in rows),rows
        print('All eight commands remained in the temporary queue; no user save access.')
    finally:server.shutdown();server.server_close();thread.join();lock_patch.stop()
