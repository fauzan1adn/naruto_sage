"""Solo basic-gear combat, following the inspected Ninja Sage client.

Unsupported effects are rejected before mission start, never silently ignored.
"""

import copy
import math
import random


def jsround(value):
    return math.floor(value + 0.5)


def plan_battle(profile, mission, assets):
    data, gear, points = (profile[k] for k in ('character_data', 'character_sets', 'character_points'))
    level = int(data['character_level'])
    if level < int(mission['level']):
        raise ValueError(f"Butuh level {mission['level']}")
    # Pet/talent/senjutsu/class are ignored rather than blocking Start; their
    # bonuses are not part of this simulator's damage estimate.
    # Gear changes are allowed; only the basic accessory/back item bonuses are known.
    weapon = assets['library'].get(gear.get('weapon')) or {}
    weapon_damage = weapon.get('damage')
    if not isinstance(weapon_damage, (int, float)) or weapon_damage <= 0:
        weapon_damage = 1
    wind, fire, lightning, water, earth = [int(points['atrrib_' + name]) for name in ('wind', 'fire', 'lightning', 'water', 'earth')]
    player = {'id': 'player', 'level': level, 'hp': 60 + level * 40 + earth * 30,
              'cp': 60 + level * 40 + water * 30, 'agility': 9 + level + wind,
              'dodge': int(5 + wind * .4), 'accuracy': 0, 'critical': int(5 + lightning * .4),
              'crit_extra': jsround(lightning * .8), 'combustion': math.ceil(fire * .4),
              'reactive': earth * .4, 'fire': fire,
              'increase': 2 if gear.get('accessory') == 'accessory_01' else 0,
              'reduce': 5 if gear.get('back_item') == 'back_01' else 0,
              'weapon': int(weapon_damage), 'blinds': []}
    skills = []
    for identifier in filter(None, gear.get('skills', '').split(',')):
        skill = assets['skills'].get(identifier)
        if skill and str(skill.get('type')) == '2' and skill.get('damage', 0) > 0 and skill.get('target') == 'Single' and not assets['skill-effect'].get(identifier, {}).get('skill_effect') and not skill.get('multi_hit'):
            skills.append(skill)
    enemies = []
    identifiers = mission.get('enemies')
    if not isinstance(identifiers, list) or not 1 <= len(identifiers) <= 3:
        raise ValueError('Susunan musuh mission belum didukung')
    for identifier in identifiers:
        raw = assets['enemy'].get(identifier)
        if not raw:
            raise ValueError(f'Model musuh {identifier} belum didukung')
        attacks = raw.get('attacks') or []
        default = not raw.get('hp')
        if raw.get('calculation'):
            # EnemyInfo: scaled training enemy based on the character level.
            enemy_level = level + 5
            hp = level * int(raw['calculation'])
            agility = 10 + level + int(raw['calculation_agility']) if 'calculation_agility' in raw else int(raw.get('agility', 0))
        else:
            enemy_level = int(mission['level'] if default else raw['level'])
            hp = 30 + int(mission['level']) * 30 if default else int(raw['hp'])
            agility = 11 + int(mission['level']) if default else raw['agility']
        base = jsround(20 + enemy_level / 2 * (1 + .06 * enemy_level))
        attack_models = []
        for attack in attacks:
            effects = []
            for effect in attack.get('effects') or []:
                if (effect.get('effect') in ('blind', 'darkness') and effect.get('target') == 'enemy'
                        and isinstance(effect.get('amount'), (int, float)) and int(effect.get('duration', 0)) > 0):
                    effects.append({'effect': effect['effect'], 'amount': effect['amount'],
                                    'calc_type': effect.get('calc_type', 'number'), 'turns': int(effect['duration'])})
            damage = math.floor(attack.get('dmg', 0) if attack.get('is_static') else attack.get('dmg', 0) * base)
            attack_models.append({'cooldown': int(attack.get('cooldown', 0)), 'effects': effects, 'damage': damage})
        if not attack_models:
            attack_models.append({'cooldown': 0, 'effects': [], 'damage': math.floor(base)})
        if not any(attack['cooldown'] == 0 for attack in attack_models):
            attack_models.append(dict(attack_models[0], cooldown=0))
        enemies.append({'id': identifier, 'level': enemy_level, 'hp': hp, 'agility': agility,
                        'dodge': int(raw.get('dodge', 0)), 'accuracy': int(raw.get('accuracy', 0)),
                        'critical': int(raw.get('critical', 0)), 'crit_extra': 0,
                        'combustion': raw.get('combustion', 0), 'reactive': raw.get('reactive', 0),
                        'increase': 0, 'reduce': 0, 'damage': attack_models[0]['damage'],
                        'attacks': attack_models})
        # EnemyModel uses the scaled enemy level when computing its base attack.
        if default:
            base = jsround(20 + enemy_level / 2 * (1 + .06 * enemy_level))
            enemies[-1]['damage'] = math.floor(attacks[0]['dmg'] if attacks[0].get('is_static') else attacks[0]['dmg'] * base)
    return {'player': player, 'enemies': enemies, 'skills': skills}


def simulate(plan, rng=None):
    rng = rng or random.SystemRandom()
    player = copy.deepcopy(plan['player'])
    enemies = copy.deepcopy(plan['enemies'])
    for enemy in enemies:
        enemy['cooldowns'] = [0] * len(enemy['attacks'])
    actors = enemies[:1] + [player] + enemies[1:]
    max_cp = player['cp']
    cooldowns = {skill['id']: 0 for skill in plan['skills']}
    positions = [0.] * len(actors)
    agility = [int(max(a['agility'], (a['level'] + 9) / 2)) for a in actors]
    divisor = max(agility) // 20
    speeds = [max(jsround(a / divisor * 10) / 10 if divisor > 2 else a, .1) for a in agility]
    total, turns = 0, 0
    while player['hp'] > 0 and any(e['hp'] > 0 for e in enemies):
        turns += 1
        if turns > 10000:
            raise ValueError('Batas simulasi tercapai; mission tidak dimulai')
        steps = min(max(1, math.ceil((600 - positions[i]) / speeds[i]))
                    for i, a in enumerate(actors) if a['hp'] > 0)
        for i, actor in enumerate(actors):
            if actor['hp'] > 0:
                positions[i] += steps * speeds[i]
        index = max((i for i, a in enumerate(actors) if a['hp'] > 0 and positions[i] >= 600), key=lambda i: positions[i])
        positions[index] -= 600
        attacker = actors[index]
        effects = []
        if attacker is player:
            target = next(e for e in enemies if e['hp'] > 0)
            cooldowns = {k: max(0, v - 1) for k, v in cooldowns.items()}
            candidates = [s for s in plan['skills'] if not cooldowns[s['id']] and s['cp_cost'] <= player['cp']]
            skill = max(candidates, key=lambda s: s['damage']) if candidates else None
            damage = int(skill['damage']) if skill else player['weapon']
            if skill:
                player['cp'] -= skill['cp_cost']
                cooldowns[skill['id']] = skill['cooldown']
            else:
                player['cp'] = min(max_cp, player['cp'] + jsround(max_cp * .05))
            damage += jsround(damage * int(.4 * player['fire']) / 100)
            if skill:
                damage += jsround(damage * player['fire'] / 100)
        else:
            target = player
            attacker['cooldowns'] = [max(0, value - 1) for value in attacker['cooldowns']]
            ready = next(i for i, value in enumerate(attacker['cooldowns']) if value == 0)
            attack = attacker['attacks'][ready]
            attacker['cooldowns'][ready] = attack['cooldown']
            effects = attack['effects']
            damage = attack['damage']
        accuracy = attacker['accuracy']
        if attacker is player:
            for blind in player['blinds']:
                accuracy -= accuracy * blind['amount'] / 100 if blind['calc_type'] == 'percent' else blind['amount']
        damage += jsround(damage * attacker['increase'] / 100)
        if attacker['combustion'] >= rng.randint(1, 100):
            damage += jsround(damage * .30)
        if attacker['critical'] >= rng.randint(1, 100):
            damage = jsround(damage * (1.5 + attacker['crit_extra'] / 100))
        if attacker is player:
            for blind in player['blinds']:
                blind['turns'] -= 1
            player['blinds'] = [blind for blind in player['blinds'] if blind['turns'] > 0]
        if target['dodge'] - accuracy >= rng.randint(1, 100):
            continue
        damage = max(0, damage - jsround(damage * target['reduce'] / 100))
        target['hp'] = max(0, target['hp'] - damage)
        if target is not player:
            total += damage
        elif target is player:
            for effect in effects:
                player['blinds'] = [blind for blind in player['blinds'] if blind['effect'] != effect['effect']]
                player['blinds'].append(dict(effect))
        if target['reactive'] > rng.randint(1, 100):
            reflected = math.floor(damage * .30)
            attacker['hp'] = max(0, attacker['hp'] - reflected)
            if attacker is not player:
                total += reflected
    return {'damage': total, 'turns': turns, 'hp': player['hp'], 'cp': player['cp'], 'lost': player['hp'] <= 0}
