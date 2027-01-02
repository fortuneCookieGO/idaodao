"""双人动作原QS的Buff草稿、快照及提交前验证。

原Needs/PreCast/Logic与SkillOut沿Entry解释器，不重新编写条件表达式。
远端只消费已发布的副本；AddBuff使用该接收者已捕获serial，保留原source。
FollowLink明确输出为待提交关系，不能把behavior0的161当作已执行跟随。
"""
from dataclasses import astuple,dataclass,field,replace
from functools import lru_cache
import copy,hashlib,json,marshal,pickle,math,os
from native_entry_skills import EntrySkills,args,duration
from native_career_speed_owner import _hash
from fashion_youyu_peers import BOOK_DUETS,Buff,INVITATION_SKILLS,DIRECT_TARGET_SKILLS,JOIN,LAIYI,FRESH_SECONDS,TIE_BUFFS,PAIRED_RELEASES,sources
from fashion_youyu_protocol import SONG,FARSHORE,YAOYAN,QIANYUAN,XINYI,ZHUOXIN,XINTIAN,WANGFANHUA,WANYUE,SNOW,DUET_CHILDREN
from fashion_youyu_protocol import HUANJIAN,YONGHUAI,DUET_ROOT_BEHAVIOR_OVERRIDES
from fashion_youyu_protocol import FENGXIE,LONGQI,KOUSHU,CHAOYI,LINGZE,KUIJU,DELAYED_DUETS
from fashion_youyu_protocol import JIAOYOU,JIAOYOU_SUMMON,YESHANGHAI
from fashion_placement_bridge import TARGET_SKILLS
import fashion_xiangsi as xiangsi
import fashion_knights as knights
from fashion_sword_duet import ROOT as SWORD,target_point
from fashion_hufang import ROOT as HUFANG,cast_time_ms,includes as hufang_includes
from fashion_lieai import ROOT as LIEAI,HIT as LIEAI_HIT,MISS as LIEAI_MISS,BIAOYIXIA,BIAO_HIT,LINGRUN,RECTANGLE_HITS,includes as rectangle_includes
from literal_skill_books import native_battle
from native_follow_mode_fact import selection as follow_selection
import fashion_holding_hands as hands
import fashion_paired_flight as paired_flight
import fashion_clock_flower as clock_flower
import fashion_fish_duet as fish_duet
import fashion_jiaoyou as jiaoyou
import fashion_yeshanghai as yeshanghai
import fashion_carry as carry
import fashion_shuangfei as shuangfei
import fashion_dual_idle as dual_idle
import fashion_buxiu as buxiu
import fashion_splash as splash
import fashion_hammer as hammer
from fashion_shangwan import (ROOT as SHANGWAN, TRAIN_JOIN, TRAIN_LEAVE, TRAIN_BOARD, TRAIN_PERMIT, TRAIN_POSE,
                             TRAIN_TAIL, TRAIN_LINK, TRAIN_EFFECTS, TRAIN_GAZE)
from fashion_target_transforms import STATUSES as TRANSFORM_STATUSES, TRANSFORMS, owns_transform
from fashion_peach_skills import ANIMAL_BUFF_ROOTS
from fashion_follow_variants import BY_JOIN, BY_LEAVE, FISH, POSE_ANCHORS, RABBIT

SOLO=FISH.solo
LEAVE=FISH.leave
KAITIAN=20201304
FOLLOW_JOINS=frozenset((*BY_JOIN,TRAIN_JOIN))
FOLLOW_LEAVES=frozenset((*BY_LEAVE,TRAIN_LEAVE))
BUFFS=FISH.buffs
FOLLOW_LINKS=frozenset((FISH.link,RABBIT.link,TRAIN_LINK))
INSTANT_AREA_SKILLS=frozenset((LINGRUN,KAITIAN,buxiu.SPREAD))
DIRECTIONAL_PREVIEWS=frozenset((LINGRUN,hammer.ROOT,*splash.CHILDREN))
PREVIEW_AREA_SKILLS=INSTANT_AREA_SKILLS|{BIAOYIXIA,hammer.ROOT,*splash.CHILDREN}
AREA_SKILLS=INSTANT_AREA_SKILLS|{HUFANG,buxiu.ROOT,hammer.ROOT,*RECTANGLE_HITS}
_SEAL=object()
PERMISSION_SOURCE_SHA='5ce166300fd34f5f132061fec929a46bdb3e323b802d11f119244fbc83b25be7'


_PROFILE_PACK_CACHE={}

def _profile_pack(profile):
    """Pickle a role profile once per replaced profile object.

    The launcher's TD_DEFERRED_SAVE mode treats profiles as replaced snapshots
    (native_entry_skills uses the same identity rule for row projections). The
    full profile is ~3.8MB, so rebuilding this cache every Youyu poll cost
    ~25ms plus a 3.8MB allocation. Keep the uncached path for normal tests and
    for mutable state dictionaries.
    """
    if os.environ.get('TD_DEFERRED_SAVE')=='1':
        hit=_PROFILE_PACK_CACHE.get(id(profile))
        if hit is not None and hit[0] is profile:
            return hit[1],hit[2]
    raw=pickle.dumps(profile,protocol=5)
    sha=hashlib.sha256(raw).hexdigest()
    if os.environ.get('TD_DEFERRED_SAVE')=='1':
        if len(_PROFILE_PACK_CACHE)>=4:_PROFILE_PACK_CACHE.clear()
        _PROFILE_PACK_CACHE[id(profile)]=(profile,raw,sha)
    return raw,sha

def _profile_hash(profile):
    # 原成长profile的_rating_basis含Decimal；保留其精度，不转换为float。
    # Mutable state dictionaries must keep this uncached form.
    return hashlib.sha256(pickle.dumps(profile,protocol=5)).hexdigest()

def _profile_hash_cached(profile):
    return _profile_pack(profile)[1]


@lru_cache(maxsize=1)
def material():
    from pathlib import Path
    import json
    from literal_skill_books import material as books,buff_material
    sources();folder=Path(__file__).resolve().parent/'static/mall/fashion_resources'
    if hashlib.sha256((folder/'youyu_solo_dynamic_permission_facts_20261112.json').read_bytes()).hexdigest()!=PERMISSION_SOURCE_SHA:
        raise ValueError('Original Youyu effective permission source changed')
    data=json.loads((folder/'youyu_duet_follow_native_facts_20261112.json').read_bytes())
    actual=books()
    if actual['books'][2020049]!=data['raw_book']:raise ValueError('Original Youyu book changed')
    for sid in(SOLO,JOIN,LEAVE):
        if actual['rows'][sid]!=data['raw_skills'][str(sid)]:raise ValueError('Original Youyu skill changed')
    for bid in BUFFS:
        if buff_material()[bid]!=data['raw_buffs'][str(bid)]:raise ValueError('Original Youyu Buff changed')
    return data


_BOOK_ROW_DIGESTS={
    RABBIT.join:'885960d2f80b31cf86d6575d3d870a18f2043d68327bea6d5b9dc596f70b138f',
    RABBIT.leave:'a270368d2ac5cfb4e0b3ea638cc8a48a6f7b27729c50dc41eb85d336448dfd05',
    hammer.ROOT:'f8ccc590f9ff61a2f272533a15922f8e3a556f66bf8e184ef6e0dc47661fd9cb',
    20201787:'36a66e44856efcfbf7fd43467ae6831eb624b5f85dfa16445c6df8617123271e',
    20201788:'e34dbb5512330b03de6c28849ef9ecbfa7763f792bfb28b4cbc632b675c6e80f',
    20201789:'94ba995e305592d7e63e6e3d38ff0d6889d0d93a6e2775dd1f8f5f3484a9bcc6',
    hammer.MISS:'5b11eaa6d0751dffd47102221007be6f55944e95b50329052149f7cdb886bfa1',
    HUANJIAN:'d4603bcaf82156a73abbcad095e0b1334069f73682d461215c4c5a0ea57439df',
    331019:'82514697b9e7bc8f4c27045a86f4d24402f58abbe79996cafdeae33f463593e5',
    331020:'0bd65b4e50c76b25c0ce8a4c97a85c08bece0482fbbcc5d07dfa3a3d59f66e21',
    331185:'b3e7e246291d790c9b3106198a75c6bb0c9ad2e2210a7063aabf1461224686ef',
    331186:'2e0433f6cf89482966b7ac7431c709adf4a80a5b5045691226b89dfc5e42d817',
    YONGHUAI:'55d09d7f5465527ca19bc881b557f8e7b23256dc5413d3eb6b768e586d05763e',
    331121:'0b60a2bfb6a78f607a3591fc967c35243beb61c29143d4fb07e39763b94af02a',
    331122:'375dd911c21423ab1631338929ce5eb2ebfaf748128393f3303769a566437074',
    331123:'6268e889d243f69070876421e3a38c5e81a99dd0409e533b83618a0990ea9b52',
    shuangfei.ROOT:'acf1d6b7763a364a8d69dd3e261b877611c36c0e8437f0be251ca285164fc48c',
    carry.ROOT:'52f3f037c0a6dc3cb54b47ee52da1472ec75a4136a3c10958fcecf899c41293a',
    SNOW:'90816661336aae5f44044ad675adbdd17bcf829761dbb03f8fad996ddf113a16',
    20201514:'359d06fdba7996c64f0dc860f4c84ef449dce74502f4c5d03d2848a5254e9f7a',
    20201516:'621d46841b135dfe280fd3e83ba42f3f4e34ae5a88487cfdc74769685cbbebce',
    fish_duet.ROOT:'9f23dc014b621cb802a70b8084960afee1c64a51bb9b6d091764ca44ab6f3e5f',
    20201449:'d50c369b960c7adf07f84dbbaf85e1623d187d4decbf92d251bb04c2d657af0b',
    20201451:'9660ffa92376cc9eff3dee6311c16acb82df832c76e8fe46121cc5a94a76197e',
    20201452:'733effc52d4040c9b9f91413a0c4b51760da909064ff9140e60913322c3f12ec',
    20201453:'af00fa05789f0d79e97c3f32e6e2e6f901a6b26bf9031a3baaec3f33a3232fa1',
    20201454:'60667c05772fe01f9fa0fa47f3bb3189e6f095896ee1492d664fd7ab9caf74f5',
    20201455:'c4b4230f4cb99460b292547f7e5d3cdd601e4b3117534f3a8500151de7c9bdd8',
    clock_flower.ROOT:'1e9d189a4cc20de17fba06b76dc0bd08486d2c5dac8968eb2f479ea0e7c8629a',
    hands.ROOT:'d321b28091ce97b2ce0bd2f71383a35155dcc381f47846f0677f539b69692eed',
    HUFANG:'521fb572f053261867e14b1e204bbb01d54bda932e3d6dc3949efcd0df343e35',
    LIEAI:'f9cbe944186a1609063d83b3300236f670e44f693c287c5883792d72c001d087',
    LIEAI_HIT:'e0b1267dc79aa18ab8f0416ff29079104594cf56e9231cb5e7c75f27b568b1e7',
    LIEAI_MISS:'4261d671acf2b8a95bf5fea9460f44460aca4c6bf741c65b07871ef1a31130af',
    BIAOYIXIA:'4f7b2ec6723b49cd8c28b592c947841c218e7cf3585b5f62521636bc3eb3d3a7',
    BIAO_HIT:'f9ffffe9496dbd3dbec4f22ef25fe128e864a5a9539e05b4182de3b3334efa59',
    KAITIAN:'3ad4195c019f0c97e87e12c6efc919174fc1dc6a0ad2689a1de05b03a35ab3f7',
    LINGRUN:'d0e87fda48f3faa167798afba906bbfef31c3df25bf5eeae6cb704a64e3c069e',
    20201827:'61b8a52f913045ac4a6798d25ac0c512d4b4efc103f99e0c3fa68f7b310fce07',
    20201828:'e52162dcb685780c1c15ad23d85c94cd7f444726af94eee9af4a758d324d88ed',
    20201829:'320a9c98fe5c94aa4bad8b0d740261a0361a8cefad305a546c116567a3c230d0',
    20201830:'84a75eccbcc6a4b31619ff13eed95b9cc22459d26a6d77fddf75f3cee487bc7b',
    buxiu.ROOT:'725943ca2c0c5634411852f73a5a8ceed3279d4a50bcb98bcfdfdbf369c25e34',
    buxiu.SPREAD:'957893f93d2cfd49e3bc167c0d9960a1e6164ea7721d37e2b809aba7b53a0534',
    LAIYI:'93bdd5e11ca10ca468bf5d489423def739f87c2a4a7bfa08138c5772277312ba',
    SWORD:'29cfde29684d5cda1cce0bb7171c0c16eaf9792e9709105c8dfb755adb3e132f',
    SONG:'84583c350a467ef8721e94de3eeae97082847ca8da4d1b30402b77a61e2a1f26',
    20201219:'85afc02d75c2788c79f52728f343f0351a9d472c4b55448589c5b6c270d09843',
    20201220:'dc3a5d579f3a90b77ec419711f297a4bdaaf47a67515b9a0f6f244a3c672d879',
    FARSHORE:'45e3b472ee41704bf9d09d0224ac45c4287e6de9e44316e7fbc4b8d8cfe8e120',
    20200905:'93cd8612bcf9b7c36887a019ea73024bacfbf6d99bb8b26f0b5b1ffdd3a50746',
    20200906:'4be74990c17b3f0c2364e254d384ad236ce1b720d73c4b70fa5cf906652c8da2',
    20200907:'162d2b5258783f09a4b5c1104703312694043e4bab8f9d3546ddc3a2ffcc6029',
    YAOYAN:'21b279600ecd977212cfedd8296361e4c804ee3ffe2de3819e23f423a8f5a2b6',
    QIANYUAN:'e2b0011be0067d2de3da53242101810f3dad7861510de11edb804ea4994825a2',
    XINYI:'59616cbd24d4df97a69dd3528d0ca7cba747af6d1ef2cc7572af26a0e37cd751',
    20162752:'7f9a5bf924854237e29e9648357a0d220b7d09e9386213558c8baccaa4f7027b',
    20162753:'857126fabd339f59d9026f9d4af3989af32ffb9a0457e857cd5580f8db6dcfbb',
    ZHUOXIN:'1314a4a330aac1873ad15ec81c02eae7e671cb67268525a4e396f17a57bde9e2',
    20162757:'09492d6570503ea0615b4dff33d3a2e0c3f7566f9aaaae323aad7c2c3c3f09c0',
    20162758:'46fb934c75b34d42457b6fdb15d37ddc696228b491a5303d48f78117c825d21c',
    20162759:'e05f26b3fa0ef58e04de2971000b180317dbc0238b9f1695c1779cdcae2a5995',
    20162760:'727c7ba086facedee2d6514ec1545966967aada4621bb716742d77d99e2f5787',
    20162761:'ac76aefb4b54f8798d27bc29e4a5c06e261af82755f31d587a4c21daa025be96',
    20162762:'c36c3adf04a83149ccfdad9137d722103f053e2f11c5ebdff6f7f516d537db30',
    20162763:'3e4ea4f6e4dd6f160ba46cd9beff679c932d1a95842bb8b26d685b0258b33b86',
    20162764:'f5256c887c45f6314d19a384e6bac0e810006c25ebbd86d5feefcdf674891bb3',
    20162765:'43f1e482335e13fc44ecdef9a02982f2369d4a5286c4ff40986962c0ef9f17ba',
    XINTIAN:'f953466caaa385f05cc62b63a3961502997c4132bbfb9dc30108472b4f1af352',
    20200882:'9b661f58042f01301ca2e552a6e684e70babbf7a957acf8be882119d1f97dc89',
    20200883:'73b895ee987f72f8e7827bb5c0b3bfb588613553b98c295cd638098fd7c29759',
    20200884:'6e57c252889a29ba73ac4a8af39f9020ba6943456436b3e50f11b634f568fed5',
    20200885:'e3eb6020d2f5a7a0f10189dade8b1ce6d89f1beb92721775008fbb317b4f3c12',
    20200888:'cb14b103ceb2e735edc7666cc4a81f7057fe5198d3c8c7c3ded09998e43cda56',
    20200889:'b8bb4e326429b9653795037b142ffb7aa50312cef050ef059483ad6c2b6eeb43',
    WANGFANHUA:'5e3e3ff0eef5088c0b21fd575193998fd808ed341b2af50b58406153c238a8ee',
    20201678:'2e55aeb118d065a66657f8810e92e6aebe2eb4e2d7b0bbb680d2c2d18188f928',
    20201679:'462b33b6c38dc5d6fe1175d2c8519692476e527b32d1fec6884e95346582b0e2',
    20201680:'4252574cbf56bcba7cfd7cb20f0aa3d20e40c6012bb47075c176eaf8d2cad799',
    20201681:'8209539fe3464cab9e051b7dc5e92570281bb2d7cac9892eff9431e5c39909b6',
    20201682:'9641b4eb17bea6f55a34a0e7d4da4b441fb15e82e01e2e2b8d96718a353abcd2',
    20201683:'9e448a354cb7182bb52b30a195222bb9216004642a41f27958805be38a61b3f3',
    20201684:'54917999345660b1644e429a84a3c9a883ec93fe95c2c8991d305d43eff712c9',
    20201685:'7f76c67413910778a3f36d71add639d80138040ee377ab384efeb176a0489d2a',
    20201686:'e7b90ef80f991842a72a41236289cd1ae2010b0b34a4c954336926fde138e736',
    FENGXIE:'d1303e75fe7625ea893a8389f3e99de3df42021b9e8c023fb35400825534b4ff',
    20201737:'0acf1a3d085964d4f8c1eb75bbe38893497fa77e53971c623ade0e3356206a11',
    20201738:'69580ab67007026d31f8842316628e790d424b23ad5518e7f0159b39ac6f691c',
    20201739:'41d4d1ce27e3208b7f6519801c9f04e85e05ba3979d73b78f0ca63bee0c9e802',
    20201740:'faf37ea139bc8f4ffe2960a486cc40e8fe97ee775c6d80d07c24d4ceefd994d6',
    20201741:'a9323302bc7186650be300769c981013f47b0a628b90757958d67d751439f859',
    20201742:'6af2d450d6135fb78be844a3fec0edbe459321dbd6deac29cc21fe314db73873',
    20201743:'73b3f117c1370b997ad005db94c95b05dffce091d36ba0d40dbae6c1d1d353c9',
    20201744:'bfa52bef670fc9ae00699cc486d4a43945ed0d54b361c01389b2e0aa4be4fc92',
    20201745:'4a64f4d7b6c9a300ddea560aa5df49b9a7b8d38cf8e45ff28c7a3da50ac5d263',
    YESHANGHAI:'a04b31bdd8762c165c8937cbc3ffcc2cf6019a761bf81e4e65c8a6a63fec209b',
    20201749:'a34ecb3c07419c921302924c8ef6d9972e57c3162625cdd00ec114a65725d50f',
    20201750:'e56d96b7f2006d1e5c46c466099fe268201c86953d350ddbe9d0de5ccef89726',
    20201751:'3973500856e12493786bd703c0d55eea062ef71686944195c73ce55cb944bd42',
    20201752:'410b8a5f7b375955c346020dd662899c276db3f9a968aa4a4c1da94c781e3fa0',
    20201753:'6824171bbe4f32cc891003c042d53c50de1d0fc9cfc73065a179da640e16b070',
    20201754:'c82f4f325eaf6c0d9ad3d4146188b47ee39c9db2ab0d012dd700668c6e8f06a0',
    20201755:'4e3a1034377a2712269fa7cb22e423992525ae1ce0b3b5482d861ea06dc6e62e',
    20201756:'7dc2fd1cb954d33d67aa55dee7dbbfe9d528a835da47116952ad6b5305f56251',
    20201757:'8016585c828bb00be04520c5f412553854e7f011bddad7e49338cbbddbb43b18',
    JIAOYOU:'ff1d7e86321fe8a197f74c2351db60f92d30e5d687878b98bf5718165c89640f',
    20201804:'326df4d5ea1328f87275f6d9dbda91eedced56f45bafa2af1df762afc400592d',
    20201805:'f6e83f4e0e1c6e98288bb6191cb27c79d91653c7971ebc36015982ba7e85c2e5',
    20201806:'fd374ff6a5d3716fed300512784308134014ba8cd717469d773ebcf3afc2ba90',
    20201807:'f8eb8c55112b0240fca6a30b5ae8dce7ef0528deb64c3a448621b4748a630a4a',
    20201808:'e28ffcf92d8c3f9438105356f42e22f81ae97e7cb3c32d27ed56689a7cb91402',
    20201809:'44ffd8015ce3f7f35feb78211b0bd9fd45b4e38a7628221b68b31d3d0eeb0551',
    20201810:'efcbcefc7bc644799d9892825be017fec1887b09ceff0e9d312e1e27e60c82d4',
    20201811:'6b6ceb4a6572d0c83e0112ae70778ad1eba0150bcdb4489504fb8cca4a8f7d6b',
    20201812:'5851215e971aeeed8df7feb82cf94ef3dd79f345095612ee82c177a3093150dd',
    JIAOYOU_SUMMON:'204d11bcad778022efc5dec379a5420bb8afae20f2c70b9458c45eb5134f13f1',
    WANYUE:'aae3b25b69876dcd5b9e3bddb4434940a350c10b6dc4fe2b796b746c6eeac220',
    20201817:'c02d70d7a69fc9becb4191f075e7b138fc0ca7b21b7100e795dd196c6e6df06a',
    20201818:'9b344868d17874f87427c2be19e12b4214c06647beb1b6eada6f4606f51c93f6',
    20201819:'2402788b07eb972d3997c527d88729be8c9009867b8272ecc0e87d1bd13a8242',
    20201820:'1cfa0ef0ba7894778fceee1db3319c77a667b448ac4ef01b74e4200d42830521',
    20201821:'814f7125e1c5ff91f057177a50369c628656a1e9006bf20b1dd90e91f8e00aeb',
    20201822:'46717b80ce377f9f06188d29df8da679aaedd84a6476ac57b2ed5b5cb0d40e18',
    20201823:'8d18b2f60d201fa6a865facab215fa54b418d84dc15511abfd07e5590bef0dd8',
    20201824:'50bb95560dfdd2e34ca2ae49fd1dd239aca01dda28d6d3c4de502ec874de8213',
    20201825:'0a0278a3f6ef730b6ef85327e90bff409c353e10a9a93a934cb16b8be6cbaf47',
    LONGQI:'0e3a82f0b111cbce78aff889b01cee5c2a35512faa1841b2a940b2958e382a89',
    20201864:'dc368eb7be7a38cb6df5b6f5806e9b73f45efbe30d7b93e139bd06b99a8d2c0c',
    20201865:'4476a6e7fb5ffdd539bb8bb7ccefd024332d46e32099b8b6901ca1066f94bafd',
    20201866:'d56518bdc2db452e495b3acb8973b66ba42071223e8ff7c945b04177be1eb6be',
    20201867:'276997cdba5dc44bfa7af828e99f3be6c3889768f2da6e3a88e1750a61a92336',
    20201868:'359bbb1022dbe96b719e06cb2bfb36e2f957122ef608eb81a3c6b4ff6e2b22f1',
    20201869:'12e1163b3fa2402a638041eaa5e66c19ad49742b67ebab270ef6684b2e896687',
    20201870:'cd1c2c36f31c4fadf693abba4a289a39ca81895047b4c6fcd5c0b1cdfa44737b',
    20201871:'af234601173b9d3dd5fd5d455bf7d742cbb3c1c9b9c72a08dfcda2d3c75fa508',
    20201872:'f9f5fb7514b728b2bc1a3b2da0febbaeedcf57e868d97093186ed3f467ce2c58',
    KOUSHU:'08585265055102dcab74dfd74c0f434c1848e6233d8b08e1bb42fcfbed8bd4ca',
    20201935:'2e89a578124f50944d91083d953c1d3ac4bf2248a9ba78c318708d2330e6d305',
    20201936:'0c7188260eee01e8a5a4e23d11b16e5a6827dfddeaa878dda0fc167e6f1c6796',
    20201937:'c664712207e650e0c426dd9314aa88c221879ce1e091127c3f74e4ca8bf90444',
    20201938:'49937a2d7a901cac09952581a3192491bdbe0e4cf3dd4e23616a6f58e23bcd93',
    20201939:'2cd9c0cf1d0637198c6bec10aa06b5353d2dcd96fd3791962ec2d8ba5c512af7',
    20201940:'afd21281dda6c67e8ec3e64f8116b23b0822220230ea0551b8c0c77d156feb8a',
    20201941:'ed0de115d8ac4160fc1514a3d466d3b119a48fc8d02cb741f160646302bd1996',
    20201942:'81a8d21278a0af68dc8f96ff1bfeb603dea830a3bf1ee3134a3e8fd64cd5d213',
    20201943:'d5d1c7fbaf5d7e092e356de4b5bcf32e1a387e1e04c49b314affcce0632ade03',
    CHAOYI:'383c2c52ca723d854d2e5d099c042c91a10d6c56ffe312148100e67d3be038c9',
    20201986:'de868233bdbf3133ebda927485d1cdc6220e8cd49c22ce56d34126c7aa56bd8b',
    20201987:'9077433b8fa8c080123cc94002ac62fb2b8259edc88ec8909aaf1ff67b696bf0',
    20201988:'e729b04072617f8d04bc730f5ea0e0fcfa1c3ebba6863fef934afc7bee596662',
    20201989:'32a0c32a42a197d85df450cac50d35ac0d117e5b1c5b00a8b2f4ce988ec5405d',
    20201990:'f4688928141527d42574fb3bdee4aa38ff0381a7f640a8ac9b3fd7ad016bc6f1',
    20201991:'3217ef66b60e123d2bb1f52c8420ea1f1f8070fbee8ddbfedd732f7a44b6397b',
    20201992:'e2d9e53de41219c37890da06e88e926d183032f8759df67d7f1c3b97dd4fb434',
    20201993:'085c92779aa0c5b4098228fee6c643b8bb3c8c3bb77b4bb79a876985d638134c',
    20201994:'267bae248796df661aa546def9b2cf6a5c10cbd658bc168e445882e3b3dbc9df',
    LINGZE:'161a73e043df9074c57019b9470d02d24d2c66d24f59e73dc009c61c9e900e23',
    20202032:'21064b826589e952da824f78a77064abc4c42861d4d1e0631b75179f1e055c11',
    20202033:'41c8972ce9ad060523d4fedd135a6e91ba958a8c354a963fb918ec6941b49650',
    20202034:'75d2168a830b4e704533b8bc14f8c992ee3c274f4ddf9d284255522d64f5ffd7',
    20202035:'3f8a3ba8e90d2fed4a39d919ee45b4d037f920741fa41b4d0d6a7d93708243fd',
    20202036:'8f4bc0bb8db58fa9a870eadcb48e0797c4a267e387e7f65cdcf05d26e2650a3a',
    20202037:'549ebe51d3dca5be50bd606c93c4996a7d71d7c8a91ff29dab47bd73779de4bb',
    20202038:'9d1b0764e99cf92dc931049b27725548aaf0f0305ecb8e9640d2e86b6d9544e7',
    20202039:'a008e237c09130a761eb0bdae5be1eca944d84e70e683cddc2b33dfc4708218c',
    20202040:'0230e7d57af539b75e281064f10085bd3476c30955fc0a9f7a8d0c7d3ff6d1d0',
    KUIJU:'e4f7989403467f7e035e61bb7af5b48101963e8313d811d075cffe300b1cb01b',
    20202070:'52799e9c188e276868c9f1730b0152866f4882d71381103e6a2051e6aa998d8d',
    20202071:'bc20844d509a38417bac2f04e6021b26674717503d71f2ca70877b0bfbdd9964',
    20202072:'7c4c0bd960fcbf35fd3681495c3ef2754241083b7aa166ca352c3b8fc7f86833',
    20202073:'e9abc0956e1c1e2d550e0c94a9da52123ac6768d6d931fb283d52e229c5ac371',
    20202074:'94d8e7e75ed8c6fa0337d59e5be1cbdade21cb8b63324346aa0ad757e768ed8c',
    20202075:'b22d78390016e791ec4df2dd2519f46906da279f8586b9f28b1e43edad44449a',
    20202076:'be8eadfbebeb0d4e83160cd4081a2a90fa9ba5adcf2ff70e7b03b45328aaff39',
    20202077:'8d1d85752a19335077078e08bb6f3f02fd1d6a4e5ecda4362a188ba31295e21b',
    20202078:'8e880ce0384db4192a20c561ef703957065e9ccab9df8be9ccd0984fe1b0328e',
}
HEADWEAR_DUETS=DELAYED_DUETS|frozenset((SWORD,SONG,FARSHORE,YAOYAN,QIANYUAN,XINYI,ZHUOXIN,XINTIAN,WANGFANHUA,hands.ROOT,
                         clock_flower.ROOT,fish_duet.ROOT,carry.ROOT,shuangfei.ROOT,HUANJIAN,YONGHUAI,knights.FLOWERS))


def skill_row(skill):
    if skill in dual_idle.SKILLS|dual_idle.CHILDREN:return dual_idle.row(skill)
    if skill==hands.RELEASE:return copy.deepcopy(hands.release_row())
    if skill==carry.RELEASE:return copy.deepcopy(carry.material()['release_row'])
    if skill==knights.FLOWERS:return copy.deepcopy(knights.flowers_row())
    if skill==xiangsi.TRANSFER:return copy.deepcopy(xiangsi.original()['actions'][str(skill)]['row'])
    if skill in (TRAIN_JOIN,TRAIN_LEAVE):
        from literal_skill_books import material as books
        return copy.deepcopy(books()['rows'][skill])
    if skill not in _BOOK_ROW_DIGESTS:return copy.deepcopy(material()['raw_skills'][str(skill)])
    from literal_skill_books import material as books
    row=books()['rows'][skill]
    raw=json.dumps(row,sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(raw).hexdigest()!=_BOOK_ROW_DIGESTS[skill]:
        raise ValueError('Original duet skill row changed')
    row=copy.deepcopy(row)
    if skill==RABBIT.leave:
        # 原SkillLogical_Fashion记录1214994的m_nCategoryArray。
        row['additional_categories']=[49]
    return row


@dataclass(frozen=True)
class Snapshot:
    seal:object
    service:object
    lease:object
    entry_id:int
    generation:int
    cancellation:int
    serial:int
    _profile_bytes:bytes=field(repr=False)
    profile_sha:str
    effective:tuple
    entry_scope:tuple|None
    before:dict|None
    state:dict
    context:dict
    view_key:tuple
    observed_at:float
    signature:str

    @property
    def profile(self):
        cache=vars(self)
        profile=cache.get('_decoded_profile')
        if profile is None:
            profile=cache.setdefault('_decoded_profile',pickle.loads(self._profile_bytes))
        return profile


@lru_cache(maxsize=32)
def _snapshot_signature(contents):
    return _hash(marshal.loads(contents))


def _snapshot_hash_with_profile_sha(s,profile_sha):
    fields=(id(s.service),s.lease.actor,s.lease.token,s.lease.owner_thread,s.entry_id,s.generation,
            s.cancellation,s.serial,profile_sha,s.profile_sha,s.effective,s.entry_scope,
            s.before,s.state,s.context,repr(s.view_key),s.observed_at)
    # Re-encode the current contents on each check so in-place changes miss the cache.
    return _snapshot_signature(marshal.dumps(fields,2))


def _snapshot_hash(s):
    profile=vars(s).get('_decoded_profile')
    profile_sha=hashlib.sha256(s._profile_bytes).hexdigest() if profile is None else _profile_hash(profile)
    return _snapshot_hash_with_profile_sha(s,profile_sha)


def _rows(state,actor):return state.get('buffs',{}).get(str(actor),{})


def _view_buffs(state,actor):
    from native_buff_protocol import build_buff_add
    from fashion_star_stack import MEMBER as STAR_MEMBER, JOIN as STAR_JOIN, BASE_STATUSES as STAR_STATUSES
    from fashion_self_pose_visibility import visible_pose
    import fashion_sheyue as cannon
    import fashion_wenxin as wenxin
    buffs=[]
    flight=state.get('status',{}).get(paired_flight.CHECKPOINT)
    for row in _rows(state,actor).values():
        packet=None;anchor=row.get('literal_book_anchor',0)
        pose=anchor in POSE_ANCHORS.get(row['id'],())
        tie=row['id']in TIE_BUFFS and anchor==QIANYUAN
        link=row.get(hands.LINK) or row.get(carry.LINK)
        flight_link=paired_flight.visible_link(flight,actor,row)
        train=(row['id'] in TRAIN_EFFECTS and anchor==row.get('literal_book_source')==TRAIN_JOIN or
               row['id'] in (TRAIN_POSE,TRAIN_TAIL) and anchor==SHANGWAN and row.get('literal_book_source')==TRAIN_BOARD
               and row['source']==actor)
        animal_root=ANIMAL_BUFF_ROOTS.get(row['id'])
        animal=(animal_root is not None and row['source']==actor
                and anchor==row.get('literal_book_source')==animal_root)
        transform=owns_transform(row) or animal
        immortal=buxiu.owns_buff(row)
        star=row['id']==STAR_MEMBER and anchor==row.get('literal_book_source')==STAR_JOIN
        self_pose=None
        producer=row.get('literal_book_source')
        cannon_seat = (anchor == cannon.ROOT and row['source'] >> 48 == 2
                       and producer is not None and cannon.SEAT_CASTS.get(row['id']) == producer)
        wenxin_seat = (anchor == wenxin.ROOT and row['source'] >> 48 == 2
                       and producer is not None and wenxin.SEAT_CASTS.get(row['id']) == producer)
        if row['source']==actor and producer is not None:
            self_pose=visible_pose(row['id'],anchor,producer=producer)
        statuses=(hands.STATUSES if hands.LINK in row else carry.STATUSES if carry.LINK in row
                  else TRANSFORM_STATUSES if transform else buxiu.STATUSES if immortal and row['id'] in buxiu.FORMS
                  else TRAIN_GAZE if train and row['id']==1007 else STAR_STATUSES if star else ())
        lifetime = buxiu.DURATION_MS if immortal else 0
        if cannon_seat:
            statuses, lifetime = cannon.seat_recipe(row['id'])
        if wenxin_seat:
            statuses, lifetime = wenxin.seat_recipe(row['id'])
        if self_pose is not None:
            statuses, lifetimes = self_pose
            lifetime = int(row['original_lifetime_literal'])
            if lifetime not in lifetimes:
                raise ValueError('Actual cosmetic pose lifetime differs from original')
        if flight_link is not None:
            anchor=flight['root']
        if row.get('native') and (pose or tie or link or flight_link or train or transform or immortal or star
                                  or cannon_seat or wenxin_seat or self_pose is not None):
            packet=bytes.fromhex(row['literal_native_add'])
            if packet!=build_buff_add(actor,row['id'],row['source'],row['serial'],lifetime,
                                      statuses=statuses,run_forever=lifetime==0):
                raise ValueError('Actual Youyu native Buff wire differs from original pose')
        binding=link[:2] if link else row['tie_source'] if tie else flight_link
        if not isinstance(row.get('source'),int) or row['source']<=0 or not isinstance(row.get('serial'),int) or row['serial']<=0 or not isinstance(row.get('until'),(int,float)) or row['until']!=row['until'] or row['until']<=0:
            continue
        buffs.append(Buff(row['id'],row['source'],row['serial'],anchor,row['until'],packet,
                          binding,flight['flight'] if flight_link else None))
    return tuple(sorted(buffs,key=lambda row:row.id))


def permissions(entry,state):
    """从角色技能、源绑定临时学习和木飞虹穿戴授权生成有效技能表。"""
    from fashion_temporary_skills import grants
    learned={row['skill_id']for row in entry.profile['skill_entries']}|grants(entry,state).keys()
    if (xiangsi.ROOT in entry.profile.get('_literal_book_skills',())
        and xiangsi.permit(state,entry.actor,xiangsi.PERMITS[1],entry.clock()) is not None):
        learned.add(xiangsi.TRANSFER)
    permit=_rows(state,entry.actor).get(str(TRAIN_PERMIT))
    if (permit is not None and permit['until']>entry.clock() and permit['source']==entry.actor
        and permit.get('literal_book_anchor')==permit.get('literal_book_source')==SHANGWAN
        and SHANGWAN in entry.profile.get('_literal_book_skills',())
        and 5559 in entry.profile.get('_literal_fashion_equipped',())):
        learned.update((TRAIN_JOIN,TRAIN_LEAVE))
    return frozenset(learned)


def capture(service,lease,entry,context,*,battlefield=None):
    """必须在实际socket owner执行；不读其他Entry或其他角色的TerrainBridge。"""
    from family_league import CombatSide
    from family_manor_battle import CombatSide as ManorSide

    material()
    with service.registry.lock:
        view=service._view(lease,owner=True)
        scope=tuple(context['scope'])
        expected=scope
        if isinstance(battlefield, (CombatSide, ManorSide)):
            expected=(*scope[:3],battlefield.instance)
        elif battlefield is not None:
            from family_xiaoye import instance_id
            expected=(*scope[:3],instance_id(*battlefield[:2]))
        if(type(entry)is not EntrySkills or entry.actor!=lease.actor or id(entry)!=view.generation
           or expected!=view.scope or entry.scope not in(None,scope)):
            raise ValueError('Actual Youyu owner Entry/view/context required')
        state=entry.fresh_state(scope)
        if(permissions(entry,state)!=view.learned
           or tuple(context['position'])!=view.physical or tuple(context['wire_position'])!=view.position
           or tuple(context['powers'][0])!=dict(view.powers)[0]):
            raise ValueError('Actual Youyu owner Entry/view/context required')
        if _view_buffs(state,entry.actor)!=tuple(sorted(view.buffs,key=lambda row:row.id)):
            raise ValueError('Youyu published Buffs changed before owner capture')
        profile,profile_sha=_profile_pack(entry.profile)
        snapshot=Snapshot(_SEAL,service,lease,id(entry),entry.generation,entry.cancellation_serial,entry.serial,
            profile,profile_sha,tuple(sorted(view.learned)),entry.scope,copy.deepcopy(entry.state),state,
            {key:copy.deepcopy(context[key])for key in('scope','position','wire_position','powers','battle',
                'native_status','native_grounded','native_height','original_native_is_air','equipment',
                'original_native_facing_radians','native_position_sequence','original_native_follow_mode',
                'original_paired_flight_idle','native_move_link_free')if key in context},
            view.key(lease),service.registry.clock(),'')
        if isinstance(battlefield, CombatSide):
            snapshot.context['league_pvp']=(battlefield.instance,battlefield.week,battlefield.pair,battlefield.side,
                                            battlefield.alliance,battlefield.round_no,battlefield.playoff)
        elif isinstance(battlefield, ManorSide):
            snapshot.context['manor_pvp']=(battlefield.day,battlefield.site,battlefield.pair,battlefield.side)
            if battlefield.raid:
                snapshot.context['manor_pvp'] += (True,)
        elif battlefield is not None:
            snapshot.context['xiaoye_pvp']=tuple(battlefield)
        from native_player_combat_wuji import airborne
        floating=airborne(entry,state,scope,snapshot.observed_at)
        if floating is not None:snapshot.context['player_knockup']=floating
        from native_player_combat_control import _immune_lease,superarmor
        # 选敌和核对已学武功只需这三项。effective 还含临时授权，不能代替门派技能表。
        snapshot.context['player_skill_profile']=dict(id=entry.profile['id'],
            _description_semantics_enabled=entry.profile.get('_description_semantics_enabled'),
            skills=tuple(entry.profile['skills']))
        snapshot.context['player_super_armor']=superarmor(entry,state,scope,snapshot.observed_at)
        snapshot.context['player_control_immune']=_immune_lease(entry,state,scope,snapshot.observed_at)
        return replace(snapshot,signature=_snapshot_hash_with_profile_sha(snapshot,snapshot.profile_sha))


def _check(snapshot):
    if(type(snapshot)is not Snapshot or snapshot.seal is not _SEAL or snapshot.signature!=_snapshot_hash(snapshot)):
        raise ValueError('Sealed Youyu owner snapshot required')
    view=snapshot.service._view(snapshot.lease)
    if(view.key(snapshot.lease)!=snapshot.view_key or view.physical!=tuple(snapshot.context['position'])
       or view.position!=tuple(snapshot.context['wire_position'])
       or _view_buffs(snapshot.state,snapshot.lease.actor)!=tuple(sorted(view.buffs,key=lambda row:row.id))
       or not 0<=snapshot.service.registry.clock()-snapshot.observed_at<=FRESH_SECONDS):
        raise ValueError('Youyu owner snapshot retired')


def validate_owner(snapshot,entry,context,*,allow_motion=False,life_only=False):
    with snapshot.service.registry.lock:
        snapshot.service.registry._peer(snapshot.lease,owner=True);_check(snapshot)
        powers=context['powers'];previous=snapshot.context['powers']
        unchanged_powers=powers[0]==previous[0] if life_only else powers==previous
        if(id(entry)!=snapshot.entry_id or entry.actor!=snapshot.lease.actor
           or entry.scope!=snapshot.entry_scope
           or entry.generation!=snapshot.generation or entry.cancellation_serial!=snapshot.cancellation
           or entry.serial!=snapshot.serial or entry.state!=snapshot.before
           or _profile_hash_cached(entry.profile)!=snapshot.profile_sha
           or tuple(context['scope'])!=tuple(snapshot.context['scope'])
           or(not allow_motion and(tuple(context['position'])!=tuple(snapshot.context['position'])
                                   or tuple(context['wire_position'])!=tuple(snapshot.context['wire_position'])))
           or follow_selection(context)!=follow_selection(snapshot.context)
           or not unchanged_powers):
            raise ValueError('Youyu owner changed before effects commit')
        return True


@dataclass(frozen=True)
class Side:
    snapshot:Snapshot
    state:dict
    serial:int
    packets:tuple


@dataclass(frozen=True)
class Effects:
    seal:object
    skill:int
    source:Snapshot
    target:Snapshot|None
    approval:object
    sides:tuple
    shared_packets:tuple
    follow:tuple
    common:dict
    signature:str
    relation:tuple=()
    continuation:'DelayedChild|None'=None


@dataclass(frozen=True)
class DelayedChild:
    parent:Effects
    generation:int
    cancellation:int
    due:float
    default:bytes
    flow:int
    direction:float
    opened_targets:tuple|None=None


def _effects_hash(value):
    common={k:v for k,v in value.common.items()if k not in ('packets','prop','summon')}
    if 'prop' in value.common:
        prop=value.common['prop']
        common['prop']=(prop.actor,prop.anchor,prop.seconds,
                        prop.spawn.hex(),tuple((add.hex(),remove.hex())for add,remove in prop.effects),prop.leave.hex())
    if 'summon' in value.common:
        common['summon']=astuple(value.common['summon'])
    return _hash((value.skill,value.source.signature,None if value.target is None else value.target.signature,
                  id(value.approval),[(s.snapshot.signature,s.state,s.serial,tuple(p.hex()for p in s.packets))for s in value.sides],
                  tuple(p.hex()for p in value.shared_packets),value.follow,common,
                  tuple(p.hex()for p in value.common['packets']),value.relation,id(value.continuation)))


def _worker(snapshot,now):
    # 只持副本，没有远端controller/callback/Store/terrain/socket引用。
    worker=EntrySkills(snapshot.lease.actor,copy.deepcopy(snapshot.profile),clock=lambda:now)
    worker.serial=snapshot.serial
    return worker


def _cast_context(source,target,skill,context,placement,*,position_skill=None):
    current=dict(copy.deepcopy(context),literal_book_root=skill,
        target=target.lease.actor if target is not None else source.lease.actor,target_is_player=True,distance=0)
    if skill in RECTANGLE_HITS or skill in (LINGRUN,buxiu.ROOT,hammer.ROOT):
        current['battle']=native_battle(context)
    if skill==buxiu.SPREAD:current['literal_book_root']=buxiu.ROOT
    if skill==xiangsi.TRANSFER:
        current.update(literal_book_root=xiangsi.ROOT,battle=native_battle(context))
    if target is not None:
        current['target_powers']=copy.deepcopy(target.context['powers'])
        # 原双人邀请恢复检查1A75970..1A759B1使用物理XY。
        axes=2 if skill in BOOK_DUETS or skill in splash.ROOT_BY_CHILD else 3
        current['distance']=math.dist(current['position'][:axes],target.context['position'][:axes])
        if skill in hammer.CHILDREN and (current['position'][3]!=target.context['position'][3]
                                       or not current['powers'][0][0] or not current['target_powers'][0][0]):
            raise ValueError('Original hammer requires living actors on the same layer')
        if skill in splash.ROOT_BY_CHILD:
            from world_mob_targeting import decode_geometry
            geometry=decode_geometry(skill_row(skill)['raw_hex'])
            point=target.context['position']
            if current['position'][3]!=point[3] or abs(current['position'][2]-point[2])>geometry['height']:
                raise ValueError('target_out_of_range')
            current['owned_duet_target']=dict(battle=native_battle(target.context))
        if skill==TRAIN_JOIN:
            source_rows=_rows(source.state,source.lease.actor)
            target_rows=_rows(target.state,target.lease.actor)
            now=source.service.registry.clock()
            source_alt='2102170' in source_rows and source_rows['2102170']['until']>now
            target_alt=any(key in target_rows and target_rows[key]['until']>now for key in ('2102170','2102174'))
            current['train_range_bonus']=3000*(int(source_alt)+int(target_alt))
        if skill in BOOK_DUETS|dual_idle.SKILLS|{SNOW,paired_flight.ORDINARY_ENTRY}:
            if not current['powers'][0][0] or not current['target_powers'][0][0]:
                raise ValueError('Original duet requires both actors alive')
            current['battle']=native_battle(context)
            current['owned_duet_target']=dict(gender=target.profile['_role_gender'],career=target.profile['id'])
            if skill in (LAIYI,paired_flight.ORDINARY_ENTRY):
                current['owned_duet_target']['battle']=native_battle(target.context)
            if skill==paired_flight.ORDINARY_ENTRY:
                current['literal_book_root']=paired_flight.ENABLE
                current['owned_duet_target']['original_paired_flight_idle']=target.context.get('original_paired_flight_idle')
                current['owned_duet_target']['native_move_link_free']=target.context.get('native_move_link_free')
        if skill in TRANSFORMS:
            if not current['powers'][0][0] or not current['target_powers'][0][0]:
                raise ValueError('原变身动作要求双方存活')
            current['owned_duet_target']=dict(battle=native_battle(target.context))
        if skill in HEADWEAR_DUETS|dual_idle.SKILLS|{paired_flight.ORDINARY_ENTRY}:
            current['owned_duet_target']['heads']=target.context['equipment']['heads']
        position_skill=skill if position_skill is None else position_skill
        if position_skill in TARGET_SKILLS:
            actor,map_id,scene,_=context['scope']
            if (placement is None or placement['known'] is not True
                or placement['skill_id']!=position_skill or placement['target_actor']!=str(target.lease.actor)
                or (placement['actor'],placement['map_id'],placement['scene'])!=(str(actor),map_id,scene)
                or placement['position']!=target_point(target.context)
                or context['native_position_sequence']<placement['sample_sequence']):
                raise ValueError('Duet placement no longer matches the selected player')
            current['duet_cylinder_skill']=position_skill
            current['duet_cylinder_ok']=placement['cylinder_ok']
    return current


def _common_quote(entry,row,state,prior,context,serial):
    worker=copy.copy(entry);worker.serial=serial;state=copy.deepcopy(state);packets=[]
    from native_common_skills import apply_skill_out
    apply_skill_out(worker,row,state,context,packets,prior_state=prior,recipient=entry)
    return state,worker.serial,tuple(packets)


def _check_range(entry,row,context):
    if row['id']==TRAIN_JOIN:
        if not 0<=context['distance']<=row['selection']['distanceMax']+context['train_range_bonus']:
            raise ValueError('target_out_of_range')
    elif row['id'] in _BOOK_ROW_DIGESTS or row['id'] in dual_idle.SKILLS|dual_idle.CHILDREN|{knights.FLOWERS,xiangsi.TRANSFER}:
        selector=row['selection']
        limit=selector['distanceMax']
        if limit and not selector['distanceMin']<=context['distance']<=limit:
            raise ValueError('target_out_of_range')
    else:
        reason=entry.range_reason(row['id'],row,context)
        if reason is not None:raise ValueError(reason)


def dual_idle_distance(source,target,skill):
    _check(target)
    source.service._pair(source.lease,target.lease,skill)
    now=source.service.registry.clock()
    entry=_worker(source,now)
    state=copy.deepcopy(source.state)
    state['buffs'][str(target.lease.actor)]=copy.deepcopy(_rows(target.state,target.lease.actor))
    context=_cast_context(source,target,skill,source.context,None)
    dual_idle.route(entry,skill_row(skill),state,context,position=False)
    return context['distance']


def allows_owner_motion(value):
    return (value.skill in FOLLOW_LEAVES or value.skill in PAIRED_RELEASES
            or value.skill==paired_flight.CANCEL
            or value.skill in paired_flight.ENTRIES and
            (value.common['callback'] is not None or value.common['stage'] in (1200034,paired_flight.ORDINARY_SLIDE)))


def validate_source(value,entry,context):
    """本方原生事实若改变，重算纯common草稿，比较效果而非继承无关状态门禁。"""
    # 退组按已绑定的Buff实例清理；跟随中的坐标变化仍须通过原common重算。
    area=value.skill in AREA_SKILLS and value.continuation is not None
    validate_owner(value.source,entry,context,allow_motion=allows_owner_motion(value),
                   life_only=area or value.skill in (BIAOYIXIA,LINGRUN,buxiu.ROOT,buxiu.SPREAD,hammer.ROOT,paired_flight.CANCEL))
    if value.skill == paired_flight.CANCEL:
        return
    if value.skill in paired_flight.ENTRIES:
        validate_target_facts(value.skill, value.source, context, recipient=False, stage=value.common['stage'])
        return
    if (value.skill==KAITIAN and context.get('original_native_facing_radians')
        !=value.source.context['original_native_facing_radians']):
        raise ValueError('开天施放朝向已改变')
    if area:
        if value.skill in RECTANGLE_HITS:
            entry.check(skill_row(value.skill),value.source.state,_cast_context(value.source,None,value.skill,context,None))
        return
    if value.skill==buxiu.SPREAD and not buxiu.active_form(value.source.state,entry.actor,entry.clock()):
        raise ValueError('不朽变身状态已结束')
    if value.skill==xiangsi.TRANSFER:
        xiangsi.transfer_tree(value.source)
    common=value.common
    script=value.skill if value.continuation is None else value.continuation.parent.common['child']
    current=_cast_context(value.source,None if value.skill in PAIRED_RELEASES else value.target,
                          value.skill,context,common['placement'],position_skill=dual_idle.ROUTERS.get(script,script))
    row=dict(skill_row(script),literal_book_source=True)
    _check_range(entry,row,current)
    if value.skill in dual_idle.SKILLS:
        path,override=dual_idle.route(entry,row,common['prior'],current,position=True)
        if tuple(action['id'] for action in path)!=common['idle_route'] or override!=common['behavior_override']:
            raise ValueError('并蒂的参与角色或体型分支已改变')
    elif (value.skill in BOOK_DUETS|RECTANGLE_HITS.keys()|PAIRED_RELEASES.keys()|DIRECT_TARGET_SKILLS|{LINGRUN,buxiu.ROOT,hammer.ROOT}
        and _check_cast(entry,row,common['prior'],current)!=common['behavior_override']):
        raise ValueError('Original duet behavior changed before commit')
    after,serial,packets=_common_quote(entry,row,common['input'],common['prior'],current,common['serial_before'])
    if after!=common['state']or serial!=common['serial_after']or packets!=common['packets']:
        raise ValueError('Youyu original common SkillOut changed before commit')


def _check_cast(entry,row,state,context,*,position=True):
    if row['id']==buxiu.SPREAD:return None  # 原限制逐目标执行
    if row['id'] in (LINGRUN,hammer.ROOT):
        # 目标限制在选区内逐人检查。没有命中时，只检查施放者战斗状态。
        if context['battle']:raise ValueError('original_NeedsStatusFunc_blocked')
        return None
    entry.check(row,state,context)
    override=None
    for callback in (('SelectPositionFunc','PreCastFunc') if position else ('PreCastFunc',)):
        if row['id'] in RECTANGLE_HITS and callback=='PreCastFunc':continue
        for frame in row['functions'][callback]['frames']:
            if not entry.condition(frame['conditions'],state,context):continue
            for op in frame['operations']:
                if op['operation_name']=='BlockEvent':
                    raise ValueError('original_cosmetic_'+callback+'_blocked')
                if op['operation_name']=='ChangeSkillBehavior':
                    behavior,stage=args(op)
                    if stage!='ST_DEFAULT' or override is not None:
                        raise ValueError('Original duet selected an unexpected behavior phase')
                    override=int(behavior)
    return override


def _held_workers(source, target):
    now = source.service.registry.clock()
    workers = {side.lease.actor: _worker(side, now) for side in (source, target)}

    def add_buff(current, actor, buff, milliseconds, packets, **arguments):
        recipient = workers[actor]
        serial = recipient.serial
        EntrySkills.add_buff(recipient, current, actor, buff, milliseconds, packets, **arguments)
        if recipient.serial == serial:
            raise ValueError('Original paired flight Buff application was blocked')

    workers[source.lease.actor].add_buff = add_buff
    return workers


def _held_step(state, workers, context, actor, skill, rows, *, first, rise, slide):
    from literal_skill_books import before_cast, outgoing
    from static.mall.fashion_resources.parse_skill_logical_source import entry_row

    worker = workers[actor]
    fields = rows[str(skill)]['fields']
    row = entry_row(fields)
    limit = row['selection']['distanceMax']
    if limit and context['distance'] > limit:
        raise ValueError('target_out_of_range')
    local = dict(context, powers=dict(context['powers']))
    if skill == slide:
        local.update(target=worker.actor, distance=0)
    _check_cast(worker, row, state, local)
    if skill == first:
        before_cast(worker, row, state, local)
    # 1200032由已授权的入口派发。400699对该子段执行原清理回调。
    before = copy.deepcopy(state)
    packets = []
    callbacks = []
    motion = []
    restore_delay = []

    def on_cast(values):
        caster, recipient, child, delay, _ = values
        callbacks.append((caster, recipient, int(child), int(delay)))

    def on_operation(name, values):
        if name in ('Soar', 'Slide', 'InterruptSkill'):
            motion.append((name, tuple(values)))
        elif name == 'ResetPowerRestore':
            restore_delay.append(int(values[2]))

    if skill == rise and skill != paired_flight.ORDINARY_RISE:
        # 本段通用轻功Buff使用通用状态语义，保留原11052层数。
        row.update(literal_book_source=False, common_source=True)
    _, costs = worker.operations(row, 'CostExtraFunc', state, local, packets, on_operation=on_operation)
    worker.operations(row, 'LogicFunc', state, local, packets, on_cast=on_cast, on_operation=on_operation)
    outgoing(worker, row, state, local, packets, before)
    for _, _, child, delay in callbacks:
        if not delay:
            callback = entry_row(rows[str(child)]['fields'])
            worker.operations(callback, 'LogicFunc', state, local, packets)
    sides = tuple((actor, copy.deepcopy(_rows(state, actor)), w.serial) for actor, w in workers.items())
    return dict(skill=skill, hold_ms=int(fields['m_fCastGroupParam']),
                buffs=sides, packets=tuple(packets),
                callbacks=tuple(call for call in callbacks if call[-1]), motion=tuple(motion),
                costs=costs, mana_restore_delay_ms=max(restore_delay, default=0))


def quote_held_takeoff(source, target, *, entry):
    """按当前两端状态编排原四段轻功。提交前仍需逐段复核实际状态。"""
    from literal_skill_books import before_cast
    from static.mall.fashion_resources.parse_skill_logical_source import entry_row

    service = source.service
    with service.registry.lock:
        if target.service is not service:
            raise ValueError('Original paired flight requires two owners in the same scene')
        validate_owner(source, entry, source.context)
        _check(target)
        service._pair(source.lease, target.lease, paired_flight.HELD_ENTRY)
        now = service.registry.clock()
        own = hands.member(source.state, source.lease.actor)
        peer = hands.member(target.state, target.lease.actor)
        if (own is None or own['id'] != paired_flight.HELD_SOURCE or peer is None
                or min(own['until'], peer['until']) <= now
                or not hands.matches(own[hands.LINK], target.lease, target.entry_id, target.context['scope'],
                                     peer['id'], peer['serial'])
                or not hands.matches(peer[hands.LINK], source.lease, source.entry_id, source.context['scope'],
                                     own['id'], own['serial'])):
            raise ValueError('Original paired flight requires the current reciprocal holding hands instances')

        state = copy.deepcopy(source.state)
        state['buffs'][str(target.lease.actor)] = copy.deepcopy(_rows(target.state, target.lease.actor))
        mode = _rows(state, source.lease.actor)[str(paired_flight.MODE)]
        context = _cast_context(source, target, hands.ROOT, source.context, None)
        context['owned_duet_target']['battle'] = native_battle(target.context)
        workers = _held_workers(source, target)
        worker = workers[source.lease.actor]

        # 普通大轻功的本地资格补偿不会发给客户端。原1200030阻断的11007须是实际状态。
        source_buffs = _rows(state, worker.actor)
        ready = source_buffs.get('11007')
        if ready and not ready['native'] and ready['serial'] == state['status'].get('common_readiness_serial'):
            del source_buffs['11007']
            del state['status']['common_readiness_serial']

        rows = paired_flight.original()['rows']
        parent = rows[str(paired_flight.HELD_ENTRY)]['fields']
        first, bind, rise, slide = parent['m_kSubSkillsArray']
        start = entry_row(parent)
        _check_cast(worker, start, state, context)
        before_cast(worker, start, state, context)

        stages = tuple(_held_step(state, workers, context, worker.actor, skill, rows,
                                  first=first, rise=rise, slide=slide)
                       for skill in (first, bind, rise, slide))
        return dict(pair=(own[hands.LINK], peer[hands.LINK]), mode_serial=mode['serial'], stages=tuple(stages))


def quote_held_phase(source, target, *, entry, flight, phase, callback=None, root=paired_flight.HELD_ENTRY):
    """从双方最新快照生成一次可提交的原子段。"""
    from native_basic_attacks import interrupt
    from native_dungeon_packets import build_unit_powers
    from literal_skill_books import before_cast
    from static.mall.fashion_resources.parse_skill_logical_source import entry_row

    service = source.service
    actor, passenger = source.lease.actor, target.lease.actor
    with service.registry.lock:
        if target.service is not service:
            raise ValueError('Original paired flight requires two owners in the same scene')
        validate_owner(source, entry, source.context)
        _check(target)
        snapshots = (source, target)
        keys = tuple((s.lease.token, s.entry_id, s.context['scope'], s.generation, s.cancellation) for s in snapshots)
        view, other = (service._view(s.lease) for s in snapshots)
        if not service._visible(view, other):
            raise ValueError('Original paired flight partner no longer visible')
        rows = paired_flight.original()['rows']
        held = root == paired_flight.HELD_ENTRY
        parent = rows[str(root)]['fields']
        stages = parent['m_kSubSkillsArray']
        first, rise, slide = stages[0], stages[-2], stages[-1]
        context_root = hands.ROOT if held else root
        skill = callback if callback is not None else stages[phase]
        now = service.registry.clock()
        stamps = [s.state['status'].get(paired_flight.CHECKPOINT) for s in snapshots]
        caster = actor
        if phase == 0:
            if any(stamps):
                raise ValueError('Original paired flight is already active')
            if held:
                plan = quote_held_takeoff(source, target, entry=entry)
                step, mode_serial = plan['stages'][0], plan['mode_serial']
            else:
                service._pair(source.lease, target.lease, paired_flight.ENABLE)
                state = copy.deepcopy(source.state)
                state['buffs'][str(passenger)] = copy.deepcopy(_rows(target.state, passenger))
                active = _rows(state, actor)
                if not paired_flight.enabled(actor, active, source.effective, now):
                    raise ValueError('Original paired flight mode unavailable')
                mode_serial = active[str(paired_flight.MODE)]['serial']
                ready = active.get('11007')
                if ready and not ready['native'] and ready['serial'] == state['status'].get('common_readiness_serial'):
                    del active['11007']
                context = _cast_context(source, target, root, source.context, None)
                worker = _held_workers(source, target)
                row = entry_row(parent)
                _check_cast(worker[actor], row, state, context)
                before_cast(worker[actor], row, state, context)
                step = _held_step(state, worker, context, actor, skill, rows, first=first, rise=rise, slide=slide)
        else:
            if not all(stamps) or stamps[0] != stamps[1]:
                raise ValueError('Original paired flight checkpoint is missing')
            stamp = stamps[0]
            if (stamp['flight'], stamp['phase'], stamp['participants'], stamp['root']) != (flight, phase, keys, root):
                raise ValueError('Original paired flight checkpoint has changed')
            due = stamp['due'] if callback is None else next(
                (at for _, child, at in stamp['callbacks'] if child == callback), None)
            if due is None or now < due:
                raise ValueError('Original paired flight phase is not due')
            for snapshot, required in zip(snapshots, stamp['anchors'], strict=True):
                current = _rows(snapshot.state, snapshot.lease.actor)
                for bid, serial in required:
                    row = current.get(bid)
                    if row is None or row['serial'] != serial or row['until'] <= now:
                        raise ValueError('Original paired flight status instance retired')
            mode_serial = stamp['mode']
            if held and phase < 3 and callback is None:
                mode = _rows(source.state, actor).get(str(paired_flight.MODE))
                if mode is None or mode['serial'] != mode_serial or mode['until'] <= now:
                    raise ValueError('Original paired flight mode retired')
            state = copy.deepcopy(source.state)
            state['buffs'][str(passenger)] = copy.deepcopy(_rows(target.state, passenger))
            if callback is None:
                context = _cast_context(source, target, context_root, source.context, None)
                context['owned_duet_target']['battle'] = native_battle(target.context)
            else:
                caster, _, _ = next(call for call in stamp['callbacks'] if call[1] == callback)
                owner = source if caster == actor else target
                context = dict(owner.context, target=caster, distance=0,
                               literal_book_root=hands.ROOT if held else paired_flight.ENABLE)
            workers = _held_workers(source, target)
            step = _held_step(state, workers, context, caster, skill, rows,
                              first=first, rise=rise, slide=slide)

        sides = []
        anchor_ids = (('400699', '18095'), ('18094',)) if held and phase == 0 else (('18090',), ('18091',))
        anchors = tuple(tuple((bid, buffs[bid]['serial']) for bid in needed)
                        for (_, buffs, _), needed in zip(step['buffs'], anchor_ids, strict=True))
        if callback is None:
            record = dict(flight=flight, phase=phase+1, root=root, mode=mode_serial, participants=keys, anchors=anchors,
                          due=now+step['hold_ms']/1000, callbacks=stamp['callbacks'] if phase else ())
        else:
            record = dict(stamp, callbacks=tuple(call for call in stamp['callbacks'] if call[1] != callback))
        if skill == slide and callback is None:
            record['slide_sample'] = source.context['native_position_sequence']
        owned = []
        for index, (snapshot, (rid, buffs, serial)) in enumerate(zip(snapshots, step['buffs'], strict=True)):
            after = copy.deepcopy(snapshot.state)
            after['buffs'][str(rid)] = buffs
            if rid == caster and ('InterruptSkill', ('EventSource',)) in step['motion']:
                interrupt(after)
            after['version'] += 1
            after['status'][paired_flight.CHECKPOINT] = record
            prior = _rows(snapshot.state, rid)
            instances = set(stamps[index]['owned'][index]) if phase else set(anchors[index])
            owned.append(tuple((bid, row['serial']) for bid, row in buffs.items()
                               if (bid, row['serial']) in instances or row['id'] in paired_flight.TAKEOFF_BUFFS
                               and (bid not in prior or row['serial'] != prior[bid]['serial'])))
            feedback = ()
            if snapshot is source:
                if '11007' not in buffs or skill == rise:
                    after['status'].pop('common_readiness_serial', None)
                if step['costs']:
                    feedback = (build_unit_powers(actor, powers=step['costs']),)
            sides.append(Side(snapshot, after, serial, feedback))
        record['owned'] = tuple(owned)
        common = dict(packets=(), held_flight=flight, stage=skill, callback=callback, costs=step['costs'],
                      callbacks=step['callbacks'], motion=step['motion'],
                      hold_ms=step['hold_ms'], restore_ms=step['mana_restore_delay_ms'])
        value = Effects(_SEAL, root, source, target, None, tuple(sides),
                        step['packets'], (), common, '')
        return replace(value, signature=_effects_hash(value))


def quote_held_cancel(passenger, leader, *, entry, binding):
    """原乘客自用取消。收势演员来自18091施加者和已提交的飞行记录。"""
    from literal_skill_books import before_cast
    from native_common_skills import _event_predicate
    from static.mall.fashion_resources.parse_skill_logical_source import entry_row

    service = passenger.service
    actor = passenger.lease.actor
    with service.registry.lock:
        if leader.service is not service:
            raise ValueError('Original paired flight leader scope changed')
        validate_owner(passenger, entry, passenger.context, allow_motion=True, life_only=True)
        _check(leader)
        if not passenger.context['powers'][0][0] or not leader.context['powers'][0][0]:
            raise ValueError('Original paired flight cancellation requires living participants')
        now = service.registry.clock()
        if paired_flight.cancel_key(passenger.state, actor, now) != binding:
            raise ValueError('Original passenger flight link retired')
        stamp = passenger.state['status'][paired_flight.CHECKPOINT]
        keys = tuple((s.lease.token, s.entry_id, s.context['scope'], s.generation, s.cancellation)
                     for s in (leader, passenger))
        if keys != stamp['participants'] or leader.state['status'].get(paired_flight.CHECKPOINT) != stamp:
            raise ValueError('Original paired flight cancellation partner changed')
        active_leader = _rows(leader.state, leader.lease.actor)
        for bid, serial in stamp['anchors'][0]:
            row = active_leader.get(bid)
            if row is None or row['serial'] != serial or row['until'] <= now:
                raise ValueError('Original leader flight link retired')

        rows = paired_flight.original()['rows']
        row = entry_row(rows[str(paired_flight.CANCEL)]['fields'])
        state = copy.deepcopy(passenger.state)
        context = dict(passenger.context, target=actor, literal_book_root=hands.ROOT)
        worker = _worker(passenger, now)
        _check_cast(worker, row, state, context)
        before_cast(worker, row, state, context)
        frames = paired_flight.buff_definitions()[paired_flight.PASSENGER_LINK]['functions']['SkillOutFunc']['frames']
        hook, = (args(op) for frame in frames if _event_predicate(worker, frame['conditions'], row, state, context)
                 for op in frame['operations'] if op['operation_name'] == 'CastSkill')
        caster, recipient, recovery, delay, _ = hook
        if (caster, recipient, delay) != ('DecoratorSource', 'DecoratorSource', '0'):
            raise ValueError('Original linked flight recovery route changed')
        actions = {op['operation_name']: args(op) for frame in rows[recovery]['fields']['LogicFunc']['frames']
                   for op in frame['operations']}
        caster, recipient, fall, delay, _ = actions['CastSkill']
        if (caster, recipient, delay) != ('EventSource', 'EventSource', '0'):
            raise ValueError('Original linked flight slide route changed')
        slide, = (tuple(args(op)) for frame in rows[fall]['fields']['LogicFunc']['frames']
                  for op in frame['operations'] if op['operation_name'] == 'Slide')

        packets = []
        worker.operations(row, 'LogicFunc', state, context, packets)
        packets.extend(paired_flight.clear_owned(state, actor, 1))
        leader_after = copy.deepcopy(leader.state)
        packets.extend(paired_flight.clear_owned(leader_after, leader.lease.actor, 0))
        sides = (Side(passenger, state, passenger.serial, ()), Side(leader, leader_after, leader.serial, ()))
        common = dict(packets=(), recovery=(int(recovery), int(fall), int(actions['Soar'][1]), slide))
        value = Effects(_SEAL, paired_flight.CANCEL, passenger, leader, None, sides, tuple(packets), (), common, '')
        return replace(value, signature=_effects_hash(value))


def quote(source,target=None,*,skill=JOIN,entry,placement=None,continuation=None,preview=(),direction=None):
    """脚本草稿，不付款、不消耗同意、不install；common中断/速度/172仍由完整事务负责。"""
    service=source.service
    with service.registry.lock:
        service.registry._peer(source.lease,owner=True);_check(source)
        if skill in INVITATION_SKILLS:
            if target is None or target.service is not service or target.lease.actor==source.lease.actor:
                raise ValueError('Original Youyu join needs another actual owner')
            _check(target)
            if continuation is None:
                approval=service.approval(source.lease,target.lease.actor,skill=skill)
            else:
                parent=continuation.parent
                if (skill not in DELAYED_DUETS or parent.skill!=skill or entry.clock()<continuation.due
                    or (source.generation,source.cancellation)!=(continuation.generation,continuation.cancellation)
                    or any(new.lease is not old.lease or new.entry_id!=old.entry_id
                           or new.context['scope']!=old.context['scope']
                           for new,old in ((source,parent.source),(target,parent.target)))):
                    raise ValueError('Original delayed duet owners changed')
                approval=None
            snapshots=(source,target)
        elif skill in DIRECT_TARGET_SKILLS and target is not None and target.service is service and continuation is None:
            _check(target)
            service._pair(source.lease,target.lease,skill)
            if skill==xiangsi.TRANSFER:tree=xiangsi.transfer_tree(source)
            if skill==TRAIN_JOIN and any(not (fact:=follow_selection(side.context)) or not fact[1] for side in (source,target)):
                raise ValueError('木飞虹双方需要已确认的跟随模式')
            approval=None;snapshots=(source,target)
        elif skill in PAIRED_RELEASES and target is not None and continuation is None:
            _check(target)
            paired=PAIRED_RELEASES[skill]
            own=paired.member(source.state,source.lease.actor)
            other=paired.member(target.state,target.lease.actor)
            if (own is None or other is None
                or not hands.matches(own[paired.LINK],target.lease,target.entry_id,target.context['scope'],other['id'],other['serial'])
                or not hands.matches(other[paired.LINK],source.lease,source.entry_id,source.context['scope'],own['id'],own['serial'])):
                raise ValueError('Original reciprocal paired Buff instance unavailable')
            if skill==carry.RELEASE and own['id'] not in carry.CARRIERS:
                raise ValueError('Original carry release belongs to the carrier')
            approval=None;snapshots=(source,target)
        elif skill in AREA_SKILLS|FOLLOW_LEAVES and target is None and continuation is None:
            if skill in INSTANT_AREA_SKILLS|{hammer.ROOT} and preview!=area_targets(source,preview,direction,skill=skill,entry=entry):
                raise ValueError('原范围目标已改变')
            approval=None;snapshots=(source,*preview) if skill in PREVIEW_AREA_SKILLS else (source,)
            for candidate in snapshots[1:]:_check(candidate)
        else:raise ValueError('Exact original Youyu join/leave required')
        if skill not in source.effective:raise ValueError('Original Youyu skill not effectively learned')
        validate_owner(source,entry,source.context)
        now=service.registry.clock();workers={s.lease.actor:_worker(s,now)for s in snapshots}
        worker=workers[source.lease.actor];state=copy.deepcopy(source.state);packets=[]
        for candidate in snapshots[1:]:
            state['buffs'][str(candidate.lease.actor)]=copy.deepcopy(_rows(candidate.state,candidate.lease.actor))
        from native_basic_attacks import interrupt
        interrupt(state);prior=copy.deepcopy(state)
        script=skill if continuation is None else continuation.parent.common['child']
        context=_cast_context(source,None if skill in PAIRED_RELEASES else target,skill,source.context,placement,
                             position_skill=dual_idle.ROUTERS.get(script,script))
        row=dict(skill_row(script),literal_book_source=True)
        _check_range(entry,row,context)
        # 原Entry先检查PreCast阻断；401513不能在四个AddBuff后才失败并泄漏。
        override=_check_cast(worker,row,state,context)
        from literal_skill_books import before_cast,outgoing
        before_cast(worker,row,state,context)
        follow=[];created={}
        def add_buff(current,actor,buff,milliseconds,out,**arguments):
            recipient=workers[actor]
            is_tie=skill==QIANYUAN and buff in TIE_BUFFS
            if is_tie:
                # 两个挂点使用同一原Buff组，先移除旧实例，再安装本次挂点。
                from native_buff_protocol import build_buff_remove
                active=_rows(current,actor)
                other,=TIE_BUFFS-{buff}
                old=active.pop(str(other),None)
                if old is not None and old['native']:
                    out.append(build_buff_remove(actor,other,old['serial']))
            previous=recipient.serial
            EntrySkills.add_buff(recipient,current,actor,buff,milliseconds,out,**arguments)
            if skill in BOOK_DUETS|DIRECT_TARGET_SKILLS|{RABBIT.join} and recipient.serial==previous:
                raise ValueError('Original duet Buff application was blocked')
            if is_tie:
                _rows(current,actor)[str(buff)]['tie_source']=(source.lease.token,source.context['scope'])
            from fashion_speed_skills import YOUYU_SPEED_SOURCES
            if YOUYU_SPEED_SOURCES.get(buff)==splash.ROOT_BY_CHILD.get(skill,skill) and recipient.serial!=previous:
                created[(actor,buff)]=current['buffs'][str(actor)][str(buff)]
            if buff in FOLLOW_LINKS:
                actual=current['buffs'][str(actor)][str(buff)]
                follow.append((actual['source'],actor,actual['serial']))
        worker.add_buff=add_buff
        respawns=[];prop_casts=[]
        child=None;delay=cast_time_ms() if skill==HUFANG else duration(row)[1] if skill in RECTANGLE_HITS else 0

        def dispatch_child(values):
            nonlocal child,delay
            sid=int(values[2])
            expected_delay='100' if skill in DELAYED_DUETS else '0'
            if (child is not None or sid not in DUET_CHILDREN[skill] or values[:2]!=['EventSource','EventTarget']
                or values[3:]!=[expected_delay,'0']):
                raise ValueError('Original duet requires one child on the accepted target')
            child=sid;delay=int(values[3])
            if delay:return
            child_row=dict(skill_row(sid),literal_book_source=True)
            _check_range(worker,child_row,context)
            if child_row['costMP']!=0 or _check_cast(worker,child_row,state,context) is not None:
                raise ValueError('Original duet child entry changed')
            for callback in ('PreCastFunc','LogicFunc'):
                casts,costs=worker.operations(child_row,callback,state,context,packets,
                    on_respawn=respawns.append if skill==fish_duet.ROOT else None)
                if casts or costs:raise ValueError('Original duet child Buff-only script changed')

        callbacks=('PreCastFunc','LogicFunc')
        if skill in dual_idle.SKILLS:
            path,override=dual_idle.route(worker,row,state,context,position=True)
            child=path[-1]['id']
            for index,action in enumerate(path):
                casts=[]
                for callback in callbacks:
                    called,costs=worker.operations(action,callback,state,context,packets)
                    if costs:raise ValueError('并蒂原表演分支产生了额外消耗')
                    casts.extend(called)
                if casts!=[following['id'] for following in path[index+1:index+2]]:
                    raise ValueError('并蒂原表演的子动作派发已改变')
            callbacks=()
        for callback in callbacks:
            if skill==hammer.ROOT:
                # 目标限制已在原矩形内逐人判断，空挥没有 EventTarget。
                if callback=='LogicFunc':
                    branch_context=dict(context,target=snapshots[1].lease.actor if len(snapshots)>1 else None)
                    casts,costs=worker.operations(row,callback,state,branch_context,packets)
                    child,=casts
                    if (costs or child not in (hammer.CHILDREN if preview else {hammer.MISS})
                        or branch_context['literal_logic_casts']!=[(child,100)]):
                        raise ValueError('Original hammer chose an unexpected branch')
                    delay=100
                continue
            if skill in hammer.CHILDREN and callback=='LogicFunc':
                child=skill;delay=duration(row)[1]
                continue
            if skill in INSTANT_AREA_SKILLS and callback=='LogicFunc':
                for candidate in snapshots[1:]:
                    target_context=buxiu.target_context(candidate) if skill==buxiu.SPREAD else dict(target=candidate.lease.actor)
                    casts,costs=worker.operations(row,callback,state,dict(context,**target_context),packets)
                    if casts or costs:raise ValueError('Original instant area effect script changed')
                continue
            if skill==buxiu.ROOT and callback=='LogicFunc':
                casts,costs=worker.operations(row,callback,state,context,packets)
                if costs or casts!=[buxiu.SPREAD] or context['literal_logic_casts']!=[(buxiu.SPREAD,100)]:
                    raise ValueError('Original Buxiu spread action changed')
                (child,delay),=context['literal_logic_casts']
                continue
            if (skill in AREA_SKILLS and callback=='LogicFunc') or skill in RECTANGLE_HITS:continue
            if continuation is None and skill in DUET_CHILDREN:
                casts,costs=worker.operations(row,callback,state,context,packets,on_cast=dispatch_child)
                if costs or casts and casts!=[child]:raise ValueError('Original duet child selection changed')
            else:
                casts,costs=worker.operations(row,callback,state,context,packets,
                    on_cast=prop_casts.append if skill==JIAOYOU and continuation is not None and callback=='LogicFunc' else None,
                    on_respawn=respawns.append if skill in (clock_flower.ROOT,YESHANGHAI) else None)
                if costs or (casts and (skill!=JIAOYOU or casts!=[JIAOYOU_SUMMON])):
                    raise ValueError('Original duet Buff-only script changed')
        if (continuation is None and skill in DUET_CHILDREN and child is None
            and not (skill in DUET_ROOT_BEHAVIOR_OVERRIDES and override is not None)):
            raise ValueError('Original duet child selection unavailable')
        outgoing(worker,row,state,context,packets,prior)
        if skill==hands.ROOT:
            first=_rows(state,source.lease.actor)['400699']
            second,=(r for r in _rows(state,target.lease.actor).values()if r['id'] in {400700,400708})
            hands.bind(first,second,source,target)
        elif skill==carry.ROOT:
            carry.bind(state,source,target)
        elif skill==shuangfei.ROOT:
            shuangfei.bind(state,source,target)
        elif skill==xiangsi.TRANSFER:
            _rows(state,target.lease.actor)[str(xiangsi.PERMITS[0])][xiangsi.TREE_BINDING]=tree
        elif skill in PAIRED_RELEASES:
            if str(own['id']) in _rows(state,source.lease.actor):
                raise ValueError('Original release did not remove the source Buff')
            # Original SkillOut clears only the matching ID on DecoratorSource.
            from native_buff_protocol import build_buff_remove
            peer_rows=_rows(state,target.lease.actor)
            del peer_rows[str(other['id'])]
            packets.append(build_buff_remove(target.lease.actor,other['id'],other['serial']))
            gate=peer_rows.get(str(carry.GATE))
            if skill==carry.RELEASE and gate is not None and carry.gate_matches(gate,other):
                del peer_rows[str(carry.GATE)]
                packets.append(build_buff_remove(target.lease.actor,carry.GATE,gate['serial']))
        common_input=copy.deepcopy(state);serial_before=workers[source.lease.actor].serial
        state,serial_after,common_packets=_common_quote(entry,row,state,prior,context,serial_before)
        workers[source.lease.actor].serial=serial_after;packets.extend(common_packets)
        common=dict(input=common_input,prior=prior,serial_before=serial_before,
            placement=copy.deepcopy(placement),behavior_override=override,child=child,child_delay=delay,
            state=copy.deepcopy(state),serial_after=serial_after,packets=common_packets)
        if skill in dual_idle.SKILLS:common['idle_route']=tuple(action['id'] for action in path)
        if skill in DIRECTIONAL_PREVIEWS:common['area_direction']=direction
        if skill==JIAOYOU and continuation is not None:
            common['summon']=jiaoyou.summon(prop_casts,skill_row(JIAOYOU_SUMMON))
        if skill==YESHANGHAI and continuation is not None:
            recipe,=respawns
            common['summon']=yeshanghai.summon(recipe)
        if skill in (clock_flower.ROOT,fish_duet.ROOT):
            recipe,=respawns
            factory=clock_flower.wheel if skill==clock_flower.ROOT else fish_duet.prop
            common['prop']=factory(recipe,source,target)
        sides=[]
        for snapshot in snapshots:
            actor=snapshot.lease.actor;after=copy.deepcopy(state if snapshot is source else snapshot.state)
            if snapshot is source:
                for candidate in snapshots[1:]:
                    peer=str(candidate.lease.actor)
                    if peer in snapshot.state['buffs']:after['buffs'][peer]=copy.deepcopy(snapshot.state['buffs'][peer])
                    else:after['buffs'].pop(peer,None)
            after['buffs'][str(actor)]=copy.deepcopy(_rows(state,actor));after['version']=snapshot.state['version']+1
            buffs=(buff for (recipient,_),buff in created.items() if recipient==actor)
            _record_speed_causes(after,snapshot,source,splash.ROOT_BY_CHILD.get(skill,skill),buffs)
            from fashion_temporary_skills import changes
            owned=tuple(p for p in packets if int.from_bytes(p[12:20],'big')==actor)
            owned+=tuple(changes(workers[actor],snapshot.state,after))
            sides.append(Side(snapshot,after,workers[actor].serial,owned))
        shared=tuple(packets)
        if 'prop' in common:
            shared+=common['prop'].packets
        value=Effects(_SEAL,skill,source,target,approval,tuple(sides),shared,tuple(follow),common,'',
            continuation=continuation)
        return replace(value,signature=_effects_hash(value))


def _record_speed_causes(state,snapshot,source,skill,buffs):
    from fashion_speed_skills import YOUYU_CAUSES

    own=_rows(state,snapshot.lease.actor)
    causes={bid:cause for bid,cause in state['status'].get(YOUYU_CAUSES,{}).items()
            if cause['buff']==own.get(bid)}
    for buff in buffs:
        bid=str(buff['id'])
        if own.get(bid)==buff:
            causes[bid]=dict(entry=snapshot.entry_id,scope=snapshot.context['scope'],
                skill=skill,creator=source.lease.actor,creator_lease=source.lease.token,
                source_snapshot=source.signature,buff=copy.deepcopy(buff))
    if causes:state['status'][YOUYU_CAUSES]=causes
    else:state['status'].pop(YOUYU_CAUSES,None)


def area_targets(source,candidates,direction,*,skill,entry):
    registry=source.service.registry;now=registry.clock();origin=source.context['position']
    scope=source.context['scope']
    if skill in (buxiu.ROOT,buxiu.SPREAD):
        from native_career_area_owner import inside_shape
        from world_mob_targeting import decode_geometry
        row=skill_row(buxiu.SPREAD)
        geometry=dict(decode_geometry(row['raw_hex']),shape='circle')

        def includes(origin,heading,point):
            return origin[3]==point[3] and inside_shape(geometry,origin,heading,point)

    elif skill in (KAITIAN,hammer.ROOT):
        from native_career_area_owner import inside_shape
        from world_mob_targeting import decode_geometry
        if skill==KAITIAN:
            direction=source.context.get('original_native_facing_radians')
            if direction is None:raise ValueError('开天需要角色当前朝向')
        geometry=dict(decode_geometry(skill_row(skill)['raw_hex']),shape='sector' if skill==KAITIAN else 'rectangle')

        def includes(origin,heading,point):
            return (origin[3]==point[3] and inside_shape(geometry,origin,heading,point)
                    and (skill!=KAITIAN or math.dist(origin[:3],point[:3])<=geometry['range']))
    else:
        includes=hufang_includes if skill==HUFANG else lambda *coords:rectangle_includes(skill,*coords)
    targets=(target for target in candidates
        if target.lease is not source.lease and source.service.source_active((target.lease.token,target.context['scope']))
        and 0<=now-target.observed_at<=FRESH_SECONDS
        and (target.context['scope'][1],target.context['scope'][3])==(scope[1],scope[3])
        and target.context['powers'][0][0]>0 and includes(origin,direction,target.context['position']))
    if skill in (buxiu.ROOT,buxiu.SPREAD):
        def can_transform(target):
            if target.context['native_status'].get('battle',{}).get('known') is not True:return False
            context=dict(buxiu.target_context(target),literal_book_root=buxiu.ROOT)
            return (not any(entry.condition(frame['conditions'],target.state,context)
                            for frame in row['functions']['NeedsStatusFunc']['frames'])
                    and any(entry.condition(frame['conditions'],target.state,context)
                            for frame in row['functions']['LogicFunc']['frames']))

        targets=filter(can_transform,targets)
    elif skill in splash.CHILDREN:
        row=skill_row(skill)
        child=skill_row(splash.CHILDREN[skill])
        frames=row['functions']['PreCastFunc']['frames']+child['functions']['PreCastFunc']['frames']

        def can_splash(target):
            if target.context['native_status'].get('battle',{}).get('known') is not True:return False
            current=dict(target=target.lease.actor,owned_duet_target=dict(battle=native_battle(target.context)))
            return (not any(entry.condition(frame['conditions'],target.state,current)for frame in frames)
                    and any(entry.condition(frame['conditions'],target.state,current)
                            for frame in child['functions']['LogicFunc']['frames']))

        targets=filter(can_splash,targets)
    elif skill in RECTANGLE_HITS or skill in (LINGRUN,hammer.ROOT):
        row=skill_row(skill)
        frames=row['functions']['PreCastFunc']['frames']
        if skill==BIAOYIXIA:frames+=skill_row(BIAO_HIT)['functions']['PreCastFunc']['frames']
        if skill in (LINGRUN,hammer.ROOT):
            frames=frames+row['functions']['NeedsStatusFunc']['frames']
            source_battle=native_battle(source.context)

        def can_target(target):
            context={'target':target.lease.actor}
            if skill==LINGRUN:context['battle']=source_battle
            if skill==BIAOYIXIA:
                battle=target.context.get('native_status',{}).get('battle',{})
                if battle.get('known') is not True:return False
                context['battle']=battle['value']
            return not any(entry.condition(frame['conditions'],target.state,context)for frame in frames)

        targets=filter(can_target,targets)
    return tuple(sorted(targets,key=lambda snapshot:snapshot.lease.actor))


def hammer_targets(source,candidates,continuation):
    """蓄力只绑定起手命中的角色，已开始蓄力时沿用当时的参与者。"""
    originals=continuation.opened_targets
    if originals is None:originals=tuple(side.snapshot for side in continuation.parent.sides[1:])
    registry=source.service.registry;now=registry.clock();origin=source.context['position']
    reach=skill_row(continuation.parent.common['child'])['selection']['distanceMax']
    targets=[]
    for old in originals:
        target=candidates.get(old.lease.token)
        if (target is not None and target.lease is old.lease and target.entry_id==old.entry_id
            and target.context['scope']==old.context['scope']
            and source.service.source_active((target.lease.token,target.context['scope']))
            and 0<=now-target.observed_at<=FRESH_SECONDS and target.context['powers'][0][0]):
            point=target.context['position']
            if origin[3]==point[3] and math.dist(origin[:3],point[:3])<=reach:targets.append(target)
    return tuple(targets)


def quote_area(source,targets,*,entry,continuation):
    """引导结束后用每个持有者的快照各自执行原结算脚本。"""
    service=source.service;parent=continuation.parent;skill=parent.skill
    with service.registry.lock:
        service.registry._peer(source.lease,owner=True);_check(source)
        hammer_cast=skill in hammer.ROUTES
        if ((skill not in AREA_SKILLS and not hammer_cast) or source.lease is not parent.source.lease
            or source.entry_id!=parent.source.entry_id or source.context['scope']!=parent.source.context['scope']
            or entry.clock()<continuation.due or not source.context['powers'][0][0]
            or (source.generation,source.cancellation)!=(continuation.generation,continuation.cancellation)):
            raise ValueError('Original area cast owners or selection changed')
        selected=(hammer_targets(source,{t.lease.token:t for t in targets},continuation) if hammer_cast else
                  area_targets(source,targets,continuation.direction,skill=skill,entry=entry))
        if targets!=selected:raise ValueError('Original area cast owners or selection changed')
        validate_owner(source,entry,source.context,life_only=True)
        row=dict(skill_row(skill),literal_book_source=True)
        now=service.registry.clock();worker=_worker(source,now);sides=[];shared=[]
        branch=None
        if hammer_cast:
            branch=parent.common['child']
            row=dict(skill_row(branch),literal_book_source=True)
            source_frames=[]
            target_frames=[] if continuation.opened_targets is None else row['functions']['LogicFunc']['frames']
        elif skill==HUFANG:
            own,other=row['functions']['LogicFunc']['frames']
            source_frames,target_frames=[own],[other]
        elif skill==buxiu.ROOT:
            if not buxiu.active_form(source.state,entry.actor,now):
                raise ValueError('不朽变身状态已结束')
            branch=buxiu.SPREAD
            row=dict(skill_row(branch),literal_book_source=True)
            source_frames=[];target_frames=row['functions']['LogicFunc']['frames']
        else:
            context=_cast_context(source,None,skill,source.context,None)
            worker.check(row,source.state,context)
            context['target']=targets[0].lease.actor if targets else None
            casts,costs=worker.operations(row,'LogicFunc',source.state,context,[])
            expected=[RECTANGLE_HITS[skill]] if targets else [LIEAI_MISS] if skill==LIEAI else []
            if costs or casts!=expected:raise ValueError('Original rectangle chose an unexpected branch')
            if skill in splash.CHILDREN and casts and context['literal_logic_casts']!=[(casts[0],0)]:
                raise ValueError('Original Splash branch delay changed')
            if casts:branch,=casts
            row=dict(skill_row(branch),literal_book_source=True) if branch is not None else row
            target_frames=row['functions']['LogicFunc']['frames'] if branch is not None else []
            source_frames=[] if targets else target_frames
        for snapshot in (source,*targets):
            _check(snapshot)
            recipient=_worker(snapshot,now) if snapshot is not source else worker
            actor=snapshot.lease.actor;state=copy.deepcopy(snapshot.state);packets=[]
            if recipient is not worker:worker.add_buff=recipient.add_buff
            event=dict(row,functions={'LogicFunc':{'frames':source_frames if snapshot is source else target_frames}})
            context=dict(target=actor,literal_book_root=skill)
            if skill==buxiu.ROOT and snapshot is not source:context.update(buxiu.target_context(snapshot))
            casts,costs=worker.operations(event,'LogicFunc',state,context,packets)
            if casts or costs:raise ValueError('Original area script changed')
            state['version']+=1
            if skill in splash.CHILDREN and snapshot is not source:
                previous=_rows(snapshot.state,actor)
                buffs=(buff for bid,buff in _rows(state,actor).items()
                       if splash.SPEED_ROOTS.get(buff['id'])==skill and previous.get(bid)!=buff)
                _record_speed_causes(state,snapshot,source,skill,buffs)
            if hammer_cast or skill in (HUFANG,buxiu.ROOT) or skill in splash.CHILDREN:shared.extend(packets)
            if skill==buxiu.ROOT:
                from fashion_temporary_skills import changes
                packets.extend(changes(recipient,snapshot.state,state))
            sides.append(Side(snapshot,state,recipient.serial,tuple(packets)))
        value=Effects(_SEAL,hammer.ROOT if hammer_cast else skill,source,None,None,tuple(sides),tuple(shared),(),dict(packets=(),branch=branch),'',
            continuation=continuation)
        return replace(value,signature=_effects_hash(value))


def validate_effects(value,lease):
    if(type(value)is not Effects or value.seal is not _SEAL or value.signature!=_effects_hash(value)):
        raise ValueError('Sealed original Youyu effects required')
    with value.source.service.registry.lock:
        snapshots=tuple(side.snapshot for side in value.sides)
        if(len({s.lease.token for s in snapshots})!=len(snapshots)
           or not snapshots or snapshots[0]is not value.source):raise ValueError('Youyu participant snapshots changed')
        if value.relation:
            kind=value.relation[0]
            if(value.skill not in FOLLOW_LEAVES or value.target is not None
               or not (kind=='tail_leave' and len(snapshots)==2
                       or kind=='middle_leave' and value.skill in BY_LEAVE and len(snapshots)==3)
               or tuple(s.lease.token for s in snapshots[1:])!=value.relation[4:]):
                raise ValueError('Follow leave compensation participants changed')
        elif value.skill not in PREVIEW_AREA_SKILLS and (value.skill not in AREA_SKILLS or value.continuation is None):
            expected=(value.source,)if value.target is None else(value.source,value.target)
            if len(snapshots)!=len(expected)or any(a is not b for a,b in zip(snapshots,expected)):
                raise ValueError('Original Youyu participants changed')
        if not any(snapshot.lease is lease for snapshot in snapshots):raise ValueError('Youyu effects do not belong to this owner')
        value.source.service.registry._peer(lease,owner=True)
        for snapshot in snapshots:_check(snapshot)
        if value.skill in INVITATION_SKILLS and value.continuation is None:
            value.source.service.validate_approval(lease,value.approval)
        elif value.skill in DIRECT_TARGET_SKILLS:
            value.source.service._pair(value.source.lease,value.target.lease,value.skill)
            if value.skill==xiangsi.TRANSFER:xiangsi.transfer_tree(value.source)
    return True


def target_reads_only_life(value):
    # 原目标脚本依赖存活、位置及Buff，未读取接收方的怒气等资源。
    return (value.skill in PREVIEW_AREA_SKILLS or value.skill in (SWORD,WANGFANHUA,hands.ROOT,carry.ROOT,clock_flower.ROOT,
                            fish_duet.ROOT,SNOW,shuangfei.ROOT,TRAIN_JOIN,TRAIN_LEAVE,knights.FLOWERS,xiangsi.TRANSFER,
                            *paired_flight.ENTRIES,paired_flight.CANCEL)
            or value.skill in DELAYED_DUETS|dual_idle.SKILLS or value.skill in TRANSFORMS or value.skill in splash.ROOT_BY_CHILD
            or value.skill in hammer.CHILDREN or value.skill in PAIRED_RELEASES
            or value.skill in AREA_SKILLS and value.continuation is not None)


def prepare_side(value,lease,entry,context):
    """各owner验证完整同意/草稿与自己的真实Entry，再取独立的本方草稿。"""
    with value.source.service.registry.lock:
        validate_effects(value,lease)
        side=next(side for side in value.sides if side.snapshot.lease is lease)
        if lease is value.source.lease:validate_source(value,entry,context)
        else:
            validate_owner(side.snapshot,entry,context,allow_motion=allows_owner_motion(value),
                life_only=target_reads_only_life(value))
            validate_target_facts(value.skill,side.snapshot,context,stage=value.common.get('stage'))
        if value.skill==LIEAI and value.continuation is not None:
            # 401805含本地天气表现，随原状态仅交付给持有者。
            return replace(side,state=copy.deepcopy(side.state))
        # 每个客户端都要看见双方Buff；临时学习/遗忘只发给自己的角色。
        private=tuple(p for p in side.packets if int.from_bytes(p[4:8],'big')not in(0x161,0x162))
        return replace(side,state=copy.deepcopy(side.state),packets=value.shared_packets+private)


def validate_target_facts(skill,snapshot,context,*,recipient=True,stage=None):
    ordinary_open=skill==paired_flight.ORDINARY_ENTRY and stage==paired_flight.ORDINARY_RISE
    reads_battle=(skill in (LAIYI,BIAOYIXIA) or skill==paired_flight.HELD_ENTRY and recipient
                  or ordinary_open and recipient
                  or skill in (knights.FLOWERS,xiangsi.TRANSFER) and not recipient
                  or recipient and (skill in TRANSFORMS or skill in splash.CHILDREN or skill in splash.ROOT_BY_CHILD
                                    or skill in (buxiu.ROOT,buxiu.SPREAD)))
    if reads_battle and native_battle(context)!=native_battle(snapshot.context):
        raise ValueError('Original duet target battle status changed before commit')
    if (skill in HEADWEAR_DUETS|dual_idle.SKILLS|{paired_flight.HELD_ENTRY} or ordinary_open) and context['equipment']['heads']!=snapshot.context['equipment']['heads']:
        raise ValueError('Duet target headwear changed before commit')
    if ordinary_open and (context.get('native_move_link_free') is not True
                          or recipient and context.get('original_paired_flight_idle') is not True):
        raise ValueError('Original paired flight movement link or idle state changed before commit')
