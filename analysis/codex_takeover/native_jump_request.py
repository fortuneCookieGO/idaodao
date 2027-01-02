"""Separate audited self-jump targeting from unrelated current UI selection.

Original172 union+0B and ullSelectedTargetID+53 are distinct fields. Only the
three fixed SI_SELF4/method5/range0 requests below can project effective target0.
The observed selection is retained for logs. Fixed HS method2/union3 self
directions have a separate original source gate. This grants no cast permission.
"""
import math
from native_jump import JUMP_IDS,TARGET_RAW,jump_rows,validate_jump
from native_first_jump import STAGES, producer_material

SELF_IDS=JUMP_IDS|{1105002,*STAGES}
HS_IDS=frozenset((1107001,1107002,1107003,1107004))
DIRECTION_IDS=HS_IDS|{1107005,1107006,1107007,1107008,1103200}


def project_self_jump_request(request,inner,actor,profile):
    result=dict(request);sid=result['spell_id']
    if sid==1108002:
        from native_common_skills import mount_cancel_material,MOUNT_CANCEL_POLICY
        mount_cancel_material()
        if (1108001 not in profile['skills']or int.from_bytes(inner[16:24],'big')!=actor
            or result['sequence_id']not in(0,sid)or result['interact_positions']
            or not math.isfinite(result['caster_direction'])
            or not((result['target_type']==3 and not result['target_raw'])
                or(result['target_type']==0 and result['target_raw'] in TARGET_RAW))):
            raise ValueError('Original mount cancel self request shape mismatch')
        return dict(result,selected_target_id=0,observed_selected_target_id=result['selected_target_id'],
            effective_target_policy=MOUNT_CANCEL_POLICY)
    if profile and sid in (20201907,20201692):
        from native_mount_flight import project as mount_flight_request
        return mount_flight_request(result,inner,actor,profile)
    if sid==1200000:
        from native_special_jump import project
        return project(result,inner,actor,profile)
    if sid in (1101800,1200001):
        from native_special_jump import project_alternate
        return project_alternate(result,inner,actor,profile)
    from native_career_flight import HOP,roots,project as project_flight
    if profile and (sid==HOP or sid in roots(profile['id'])):
        return project_flight(result,inner,actor,profile)
    if sid in DIRECTION_IDS:
        from native_common_skills import hs_direction_rows,material
        if sid in HS_IDS:
            if sid not in hs_direction_rows(profile):raise ValueError('Original HS-forward intrinsic anchor missing')
        else:
            if sid not in profile.get('skills',()):raise ValueError('Original learned self-direction skill required')
            selection=material()['rows'][sid]['selection']
            if (selection['identity'],selection['method'],selection['range'])!=(4,2,0):
                raise ValueError('Original direction selection changed')
        if(int.from_bytes(inner[16:24],'big')!=actor or result['sequence_id']!=0 or result['target_type']!=3
            or result['target_raw']or result['interact_positions']or not math.isfinite(result['caster_direction'])):
            raise ValueError('Unproved HS directional self request shape')
        observed=result['selected_target_id']
        if type(observed)is not int or not 0<=observed<2**64:raise ValueError('invalid selected metadata')
        result['selected_target_id']=0;result['observed_selected_target_id']=observed
        result['effective_target_policy']='source-audited-hs-direction-self-only'
        return result
    if sid not in SELF_IDS:return result
    if sid in STAGES:row=producer_material(profile,skill=sid)['row']
    elif sid in JUMP_IDS:row=next(row for row in jump_rows()if row['id']==sid)
    else:
        from native_jump_cleanup import producer_qualified
        from native_common_skills import material
        if not producer_qualified(profile):raise ValueError('unqualified original jump cleanup producer')
        row=material()['rows'][1105002]
    selection=row.get('selection',{})
    if(selection.get('identity')!=4 or selection.get('method')!=5 or selection.get('range')!=0):
        raise ValueError('native jump self selection source changed')
    observed=result['selected_target_id']
    if type(observed)is not int or not 0<=observed<2**64:raise ValueError('invalid selected metadata')
    result['selected_target_id']=0
    validate_jump(result,inner,actor)
    result['observed_selected_target_id']=observed
    result['effective_target_policy']='source-audited-native-jump-self-only'
    return result


def normalize_self_jump_request(request,inner,actor,profile):
    """Malformed/unproved forms retain old typed rejection,never raise here."""
    try:return project_self_jump_request(request,inner,actor,profile)
    except (ValueError,KeyError,TypeError,OSError):return dict(request)
