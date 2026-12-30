"""Actor composition contract shared by character kits and the studio."""

STATIC_CANVAS = (1536, 1024)


def standing_ground_ids(composition):
    """A standing character's ordinary ground plane does not define its artwork."""
    continuity = composition.get('continuity', {})
    if continuity.get('start') != 'standing' or continuity.get('end') != 'standing':
        return set()
    backgrounds = {row['id'] for row in composition.get('external_assets', [])
                   if row.get('category') == 'background'}
    return {row['assetId'] for row in composition.get('interactions', [])
            if row['assetId'] in backgrounds and row.get('owner') == 'scene'
            and row.get('relation') == 'support'
            and row.get('start') == 0 and row.get('end') == 1}


def actor_contract(composition):
    """Compare what is baked into the actor, rather than all scene prose.

    Scene-only objects and a standing actor's ground plane do not change the
    actor pixels. Keep held props, posture and physical supports in the contract.
    Action and continuity instructions are matched by _choose.
    """
    if not composition:
        return None
    if composition.get('version') != 2:
        return composition
    if composition.get('static_composite'):
        return {'static_composite': composition['static_composite'],
                'included_assets': composition.get('included_assets', []),
                'interactions': sorted((item for item in composition.get('interactions', [])
                                        if item['owner'] == 'actor'), key=lambda item: item['assetId']),
                'posture': composition.get('continuity', {}).get('start')}
    continuity = composition.get('continuity', {})
    standing = continuity.get('start') == continuity.get('end') == 'standing'
    ground = standing_ground_ids(composition)
    interactions = [row for row in composition.get('interactions', [])
                    if row['assetId'] not in ground
                    and not (row.get('owner') == 'scene' and row.get('relation') == 'independent')]
    contact_ids = {row['assetId'] for row in interactions}
    contract = {'included_assets': composition.get('included_assets', []),
                'interactions': interactions,
                'external_assets': [row for row in composition.get('external_assets', [])
                                    if row['id'] in contact_ids],
                'support_references': [row for row in composition.get('support_references', [])
                                       if contact_ids.intersection(row.get('assetIds') or [row['assetId']])],
                'continuity': {key: continuity.get(key) for key in ('start', 'end')}}
    # A standalone kit has no scene contract; semantic selection must still
    # confirm it contains no extra scenery/props and performs this exact action.
    if composition.get('shot'):
        contract['shot'] = composition['shot']
        contract['continuity'] = continuity
        return contract
    if standing and not any(contract[key] for key in (
            'included_assets', 'interactions', 'external_assets', 'support_references')):
        return None
    return contract
