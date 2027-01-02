"""有鱼瞬时状态的双方owner提交屏障；不跨线程调用另一个Entry。

各owner准备自己的草稿，接收方可暂装。双方最终复核后，源owner保留
旧Entry执行唯一源writer，成功才安装源方草稿；
成功才释放任何客户端包。此前失败/断线则各owner恢复自己的原对象。
接入者必须经run_gameplay执行普通状态工作，并在角色/场景清理前close。
本方速度使用实际Roles基线，由Casts经Coordinator处理根172；FollowLink运动尚未接入。
"""
from dataclasses import dataclass,field,replace
import uuid
from fashion_youyu_effects import prepare_side,validate_effects,validate_source,validate_target_facts,_profile_hash_cached,target_reads_only_life,allows_owner_motion
from fashion_youyu_peers import FRESH_SECONDS
from native_career_speed_owner import KEY as SPEED_KEY,prepare as prepare_speed,validate as validate_speed,validate_tentative,merge_state,encode as encode_speed


@dataclass
class _Job:
    effects:object
    token:str
    deadline:float
    phase:str='preparing'
    prepared:set=field(default_factory=set)
    staged:set=field(default_factory=set)
    ready:set=field(default_factory=set)
    finished:set=field(default_factory=set)
    error:str|None=None
    speeds:dict=field(default_factory=dict)
    relation:object=None
    source_write_failed:bool=False

    @property
    def leases(self):return tuple(side.snapshot.lease for side in self.effects.sides)


@dataclass(frozen=True)
class Outcome:
    token:str
    status:str
    packets:tuple=()
    error:str|None=None
    speeds:tuple=()
    source_write_failed:bool=False


class Transactions:
    def __init__(self,peers):
        self.peers=peers;self.registry=peers.registry;self.reserved={};self.reply_busy=set();self.ordinary_depth={}
        from fashion_youyu_groups import Groups
        self.groups=Groups(self.registry)

    def owner(self,lease,entry,context,*,commit,speed_owner):
        with self.registry.lock:
            self.registry._peer(lease,owner=True)
            if entry.actor!=lease.actor:raise ValueError('Youyu transaction owner actor mismatch')
            if(speed_owner.c.active[0].entry_skills is not entry or speed_owner.mall.actor!=lease.actor
               or speed_owner.c.profile is not entry.profile):
                raise ValueError('Youyu speed owner does not own this Entry')
            return Owner(self,lease,entry,context,commit,speed_owner)

    def retire_group(self,lease,reason):
        with self.registry.lock:
            self.registry._peer(lease,owner=True)
            invalidated=self.groups.depart(lease,reason)
            for pending in tuple(self.reserved.values()):
                if pending.token in invalidated:self._abort(pending,reason)

    def _start(self,owner,effects):
        if effects.source.lease is not owner.lease:raise ValueError('Only Youyu source owner starts transaction')
        validate_effects(effects,owner.lease)
        leases=tuple(side.snapshot.lease for side in effects.sides)
        if any(lease.token in self.reserved for lease in leases):raise ValueError('Youyu participant already has a transaction')
        if any(lease.token in self.reply_busy for lease in leases):raise ValueError('Youyu participant has ordinary replies in flight')
        if any(lease.token in self.ordinary_depth for lease in leases):raise ValueError('Youyu participant is executing ordinary gameplay')
        job=_Job(effects,uuid.uuid4().hex,min(side.snapshot.observed_at+FRESH_SECONDS for side in effects.sides))
        job.relation=self.groups.reserve(effects,job.token)
        for lease in leases:self.reserved[lease.token]=job
        return job

    def _abort(self,job,reason):
        if job.phase in('committed','aborted'):return
        job.phase='aborted';job.error=str(reason)

    def _finish(self,job,lease):
        job.finished.add(lease.token)
        if self.reserved.get(lease.token)is job:self.reserved.pop(lease.token)
        for other in job.leases:
            if other.token not in self.registry.peers:
                job.finished.add(other.token)
                if self.reserved.get(other.token)is job:self.reserved.pop(other.token)
        if len(job.finished)==len(job.leases):self.groups.release(job.relation,job.token)


class Owner:
    def __init__(self,manager,lease,entry,context,commit,speed_owner):
        self.manager=manager;self.lease=lease;self.entry=entry;self.context=context;self.commit=commit
        self.speed_owner=speed_owner;self.projection=None
        self.active=None;self.side=None;self.before=None;self.installed=None

    def _own(self):return self.manager.registry._peer(self.lease,owner=True)

    @property
    def blocked(self):
        with self.manager.registry.lock:
            self._own()
            return self.active is not None or self.lease.token in self.manager.reserved

    def _begin_gameplay(self):
        """调用方持Registry短锁，将准入检查与普通执行占用原子化。"""
        self._own()
        if self.blocked:raise ValueError('Youyu owner state is reserved')
        depth=self.manager.ordinary_depth;token=self.lease.token
        depth[token]=depth.get(token,0)+1

    def _end_gameplay(self):
        # 回调可以合法关闭角色；只解除旧token占用，不重新要求lease存活。
        depth=self.manager.ordinary_depth;token=self.lease.token
        depth[token]-=1
        if depth[token]==0:del depth[token]

    def run_gameplay(self,callback,*args,**kwargs):
        """暂装期间不运行普通更新；各socket的Entry/Store计算不占共享长锁。"""
        with self.manager.registry.lock:
            self._begin_gameplay()
        try:return callback(*args,**kwargs)
        finally:
            with self.manager.registry.lock:self._end_gameplay()

    def start(self,effects):
        with self.manager.registry.lock:
            self._own()
            if self.active is not None:raise ValueError('Youyu owner already preparing')
            # 首次源方准备失败不能留一个占用双方的空job。
            self._prepare(effects)
            self.active=self.manager._start(self,effects)
            return self.active.token

    def _live(self,job):
        if self.manager.registry.clock()>=job.deadline:raise ValueError('Youyu preparation expired')
        for lease in job.leases:self.manager.registry._peer(lease)
        validate_effects(job.effects,self.lease)

    def _state_installed(self):
        snapshot=self.side.snapshot;e=self.entry
        if(e.state is not self.installed or e.state!=self.side.state or e.serial!=self.side.serial
           or e.scope!=snapshot.context['scope']or e.generation!=snapshot.generation
           or e.cancellation_serial!=snapshot.cancellation or _profile_hash_cached(e.profile)!=snapshot.profile_sha):
            raise ValueError('Youyu owner changed while state reserved')

    def _unchanged_install(self,*,skill,recipient,life_only=False,allow_motion=False,stage=None):
        self._state_installed();context=self.context()
        from native_follow_mode_fact import selection as follow_selection
        if follow_selection(context)!=follow_selection(self.side.snapshot.context):
            raise ValueError('Youyu native follow dispatcher changed while state reserved')
        previous=self.side.snapshot.context
        keys=('scope',)if allow_motion else('scope','position','wire_position')
        powers=context['powers'];before=previous['powers']
        unchanged_powers=powers[0]==before[0] if life_only else powers==before
        if not unchanged_powers or any(context[key]!=previous[key]for key in keys):
            raise ValueError('Youyu owner context changed while state reserved')
        validate_target_facts(skill,self.side.snapshot,context,recipient=recipient,stage=stage)

    def _current(self,job):
        if job.effects.source.lease is self.lease and self.installed is None:
            validate_source(job.effects,self.entry,self.context())
            if self.projection is not None:validate_speed(self.projection)
        else:
            self._unchanged_install(skill=job.effects.skill,recipient=self.lease is not job.effects.source.lease,
                life_only=target_reads_only_life(job.effects),allow_motion=allows_owner_motion(job.effects),
                stage=job.effects.common.get('stage'))
            if self.projection is not None:validate_tentative(self.projection)

    def _prepare(self,effects):
        context=self.context();side=prepare_side(effects,self.lease,self.entry,context)
        projection=prepare_speed(self.speed_owner,self.entry,side.state,context)
        from fashion_speed_skills import sources as speed_sources
        if projection is None and(speed_sources(self.entry,side.state,scope=context['scope'])
            or(self.entry.state or{}).get('status',{}).get(SPEED_KEY,{}).get('literal_buffs')):
            raise ValueError('Current role Youyu speed transaction unavailable')
        if projection is not None:
            validate_speed(projection)
            side=replace(side,state=merge_state(projection,side.state),packets=side.packets+projection.packets)
        return side,projection

    def _install(self):
        self.entry.state=self.side.state;self.entry.serial=self.side.serial
        self.entry.scope=self.side.snapshot.context['scope'];self.installed=self.entry.state

    def _rollback(self):
        if self.installed is None:return
        self._state_installed()
        self.entry.state,self.entry.serial,self.entry.scope=self.before
        self.installed=None

    def _clear(self,job):
        self.manager._finish(job,self.lease)
        self.active=None;self.side=None;self.before=None;self.installed=None;self.projection=None

    def poll(self):
        with self.manager.registry.lock:
            self._own();job=self.active or self.manager.reserved.get(self.lease.token)
            if job is None:return None
            self.active=job
            if job.phase not in('committed','aborted'):
                try:
                    self._live(job)
                    if job.phase=='preparing'and self.lease.token not in job.prepared:
                        self.side,self.projection=self._prepare(job.effects)
                        self.before=(self.entry.state,self.entry.serial,self.entry.scope)
                        job.prepared.add(self.lease.token)
                        if len(job.prepared)==len(job.leases):job.phase='installing'
                    elif job.phase=='installing'and self.lease.token not in job.staged:
                        # 在每个实际owner再次读自己的Entry；不是依赖源方的远端副本。
                        self.side,self.projection=self._prepare(job.effects)
                        if job.effects.source.lease is not self.lease:self._install()
                        job.staged.add(self.lease.token)
                        if len(job.staged)==len(job.leases):job.phase='validating'
                    elif job.phase in('validating','writing'):
                        # 目标owner也参与最终复核；源方不能代读目标的实时上下文。
                        self._current(job)
                        if job.phase=='validating':
                            job.ready.add(self.lease.token)
                            if len(job.ready)==len(job.leases):job.phase='writing'
                        elif job.effects.source.lease is self.lease:
                            # 验证在唯一源writer前线性化；成功后不因I/O耗时重判时钟。
                            self.manager.groups.validate(job.relation,job.effects,job.token)
                            if job.effects.approval is None:
                                try:
                                    self.commit(job.effects)
                                except OSError:
                                    job.source_write_failed=True
                                    raise
                            else:self.manager.peers.commit_approval(self.lease,job.effects.approval,lambda:self.commit(job.effects))
                            self._install();self.manager.groups.apply(job.relation);job.phase='committed'
                except (ValueError,OSError)as error:self.manager._abort(job,error)
            if self.projection is not None:
                job.speeds[self.lease.token]=encode_speed(self.projection.baseline,self.lease.actor,*self.projection.effective)
            if job.phase=='aborted':
                self._rollback();result=Outcome(job.token,'aborted',error=job.error,
                                                source_write_failed=job.source_write_failed)
                self._clear(job);return result
            if job.phase=='committed':
                # 已接受的磁盘提交不重新判位置时效；作用域/Entry身份仍须原绑定。
                self._state_installed()
                result=Outcome(job.token,'committed',self.side.packets,speeds=tuple(job.speeds.values()))
                self._clear(job);return result
            return Outcome(job.token,'pending')

    def close(self,reason='Youyu owner disconnected'):
        """调用方必须在旧Entry/场景清理之前执行；已提交组清理由关系层负责。"""
        with self.manager.registry.lock:
            self._own()
            self.manager.retire_group(self.lease,reason)
            job=self.active or self.manager.reserved.get(self.lease.token)
            if job is None:return
            self.active=job
            if job.phase!='committed':
                self.manager._abort(job,reason);self._rollback()
            self._clear(job)
