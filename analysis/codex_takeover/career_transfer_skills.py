"""转职时迁移师妹合击和大轻功，按门派保留诀要、融合武学与快捷栏。"""
from career_transfer_rules import mapped_id
from native_special_jump import ROOT
from skill_book_state import SPECIAL, unlocked, validate as validate_books


def validate_skill_layouts(layouts):
    import knack_state
    import native_fusion

    if (type(layouts) is not dict or set(layouts) != {'origin', 'schools'}
            or type(layouts['origin']) is not int or layouts['origin'] not in SPECIAL
            or type(layouts['schools']) is not dict or not layouts['schools'].keys() <= set(map(str, SPECIAL))):
        raise ValueError('无效的门派武学方案记录。')
    for key, saved in layouts['schools'].items():
        if type(saved) is not dict or set(saved) != {'knack', 'fusion'}:
            raise ValueError('无效的门派诀要或文心融合方案。')
        knack_state.normalize(saved['knack'], int(key))
        fusion = saved['fusion']
        if fusion != {}:
            if type(fusion) is not dict or set(fusion) != native_fusion.SAVED_FIELDS:
                raise ValueError('门派融合方案只能保存融合选择和原武学快捷栏。')
            native_fusion.normalize(fusion, int(key))


def bind_skillbar(skillbar, state):
    from native_skillbar_store import SkillbarError, SkillbarStore

    layouts = state.cultivation.get('skill_layouts')
    root = skillbar.settings_path.parent
    # 旧版主栏没有门派字段，按首次转职前的门派归属。更早转过职的角色可能仍有
    # 其他门派的完整三栏，优先按文件内的角色、门派校验，不能用新配置覆盖旧文件。
    original = not layouts or skillbar.career == layouts['origin']
    if layouts or state.career_transfer:
        try:
            if SkillbarStore(root, skillbar.actor, skillbar.career).load() is not None:
                original = True
        except SkillbarError:
            original = False
    if not original:
        root = root / 'career_skillbars' / str(skillbar.career)
        root.mkdir(parents=True, exist_ok=True)
    skillbar.root = root
    skillbar.path = root / skillbar.path.name


def _switch_layouts(progress, source_career, target_career):
    import knack_state
    import native_fusion

    layouts = progress.get('skill_layouts', {'origin': source_career, 'schools': {}})
    schools = layouts['schools'].copy()
    if str(source_career) in schools:
        raise ValueError('原门派已有另一份武学方案，无法覆盖。')

    knack = progress['knack']
    fusion = progress['fusion']
    knack_state.normalize(knack, source_career)
    shared = {}
    local = {}
    if fusion:
        native_fusion.normalize(fusion, source_career)
        # 收藏方案、鉴定记录和修习进度随角色保留。已分离的武学也可能有原槽位备份。
        shared = {key: value for key, value in fusion.items() if key in native_fusion.OPTIONAL_FIELDS}
        if fusion['selected_serial'] or fusion['backup'] or not shared:
            local = {key: value for key, value in fusion.items() if key in native_fusion.SAVED_FIELDS}
    if knack or local:
        schools[str(source_career)] = dict(knack=knack, fusion=local)

    target = schools.pop(str(target_career), {'knack': {}, 'fusion': {}})
    next_fusion = target['fusion']
    if shared and not next_fusion:
        next_fusion = native_fusion.normalize({}, target_career)
    progress['knack'] = target['knack']
    progress['fusion'] = next_fusion | shared
    if schools or target_career != layouts['origin']:
        progress['skill_layouts'] = dict(origin=layouts['origin'], schools=schools)
    else:
        progress.pop('skill_layouts', None)


def flight_unlocks(state, career):
    # 初始角色模板只有装备、修为等基础资料，尚未加载角色存档。
    books = getattr(state, 'skill_books', {})
    dual = getattr(state, 'dual_career', {})
    secondary = dual and dual['active'] == career and career != dual['main']
    if not secondary and str(career) not in getattr(state, 'quick_events', {}).get('transfers', {}):
        return unlocked(books, career)
    validate_books(books)
    if 'career' in books and books['career'] != career:
        # 旧书没有后续新增门派的学习分支，保留原凭据并改用转职来源。
        from native_skill_books import rules
        if career in rules()[books['receipt']['template_id']]['pairs']:
            raise ValueError('《我意凌云》的学习记录与当前门派不符。')
    return ROOT, SPECIAL[career]


def _prepare_combined(skills, source_career, target_career):
    from child_combined_combat import entrances
    from child_skill_books import combined_book

    groups = combined_book()['book']['career_skills']
    source = groups[str(source_career)]
    target = mapped_id('child_skill', source, source_career, target_career)
    if target != groups[str(target_career)]:
        raise ValueError('师妹合击转职表与《怒梅·喋血》的门派不符。')

    # 转职表只给首级。合击入口表逐级记录了技能组和等级。
    levels = {rank: level for rank, group, level in entrances().values() if group == source}
    ranks = {level: rank for rank, group, level in entrances().values() if group == target}
    if source not in levels or len(levels) != len(ranks) or set(levels.values()) != ranks.keys():
        raise ValueError('《怒梅·喋血》缺少对应等级的合击技能。')
    # 离线角色可能已学会全部 14 个门派的合击组：源门派进度映射到目标门派，
    # 与同 rank 的已有条目合并去重，避免触发“多份进度”或重复 rank 校验。
    source_set = set(levels)
    merged = {}
    order = []
    for entry in skills['entries']:
        rk = entry[0]
        if rk in source_set:
            rk = ranks[levels[rk]]
        if rk not in merged:
            merged[rk] = [rk, entry[1], entry[2]]
            order.append(rk)
        else:
            old = merged[rk]
            old[1] = max(old[1], entry[1])
            old[2] = max(old[2], entry[2])
    skills['entries'] = [merged[rk] for rk in order]
    for page in skills['pages']:
        for child in page['children']:
            for slot, skill in enumerate(child['combine']):
                if skill in levels:
                    child['combine'][slot] = ranks[levels[skill]]


def prepare_skills(proposed, source_career, target_career, *, temporary=False):
    if any(type(c) is not int or c not in SPECIAL for c in (source_career, target_career)):
        raise ValueError('没有对应门派的大轻功。')
    if source_career == target_career:
        return
    books = proposed.skill_books
    passive = None
    if 'career' in books:
        from native_skill_books import rules

        try:
            flight_unlocks(proposed, source_career)
        except ValueError as error:
            raise ValueError('无法核对原门派的《我意凌云》学习记录。') from error
        passive = rules()[books['receipt']['template_id']]['pairs'].get(target_career)

    skills = proposed.children['skills']
    if skills['entries']:
        _prepare_combined(skills, source_career, target_career)
    _switch_layouts(proposed.cultivation, source_career, target_career)
    if passive is None:
        if temporary:
            return
        # 以本次转职为授予来源，补齐的任务仍由 prepare_story 计算，保留已登记的任务。
        proposed.quick_events.setdefault('groups', {})
        proposed.quick_events.setdefault('transfers', {}).setdefault(str(target_career), [])
    else:
        books['career'] = target_career
        books['unlocks'][1] = passive
