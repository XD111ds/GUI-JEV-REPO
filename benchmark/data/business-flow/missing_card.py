import json
import re
VERSION = 'planka-confirmed-missing-card-v1'
FIELDS = {'name', 'list', 'members', 'labels', 'due_date'}

def prove_missing_card(builder, predicate, objects, *, api_fn=None, owned_fn=None):
    if api_fn is None:
        from applications.planka.bootstrap import api as api_fn
    if owned_fn is None:
        from jev_apps.bundle import owned as owned_fn
    receipt = builder.receipt
    seed = receipt.get('task_seed', {})
    key = predicate['ref']
    if receipt.get('status') != 'ready' or not receipt.get('business') or seed.get('initial_predicates_verified') is not True or (objects != seed.get('objects')) or (predicate.get('field') not in FIELDS):
        raise RuntimeError('Missing-card proof lacks a verified task identity')
    card = str(objects['planka'][key]['id'])
    app = receipt['applications']['planka']
    board = str(app['board_id'])
    if not re.fullmatch('[0-9]+', card) or not re.fullmatch('[0-9]+', board):
        raise RuntimeError('Unexpected native card or board identifier')
    owned = {}
    for role in ['planka', 'planka-db']:
        resources = [r for r in receipt['resources'] if r['kind'] == 'container' and r['role'] == role and (not r['removed'])]
        if len(resources) != 1:
            raise RuntimeError('Missing or ambiguous owned Planka component')
        resource = resources[0]
        container = owned_fn(builder.client, resource, receipt['labels'])
        if container is None:
            raise RuntimeError('Missing owned Planka component')
        container.reload()
        if container.status != 'running':
            raise RuntimeError('Owned Planka component is not running')
        owned[role] = (resource, container)
    value = api_fn(app['api_url'], 'GET', '/api/boards/' + board, token=builder.private['planka']['operator_token'])
    if str(value.get('item', {}).get('id')) != board:
        raise RuntimeError('Authenticated Planka board identity mismatch')
    cards = value.get('included', {}).get('cards')
    if not isinstance(cards, list) or any((not isinstance(c, dict) or 'id' not in c for c in cards)):
        raise RuntimeError('Authenticated board response omitted card inventory')
    if any((str(c['id']) == card for c in cards)):
        raise RuntimeError('404 card is still present in authenticated board inventory')
    query = "SELECT json_build_object('database',current_database(),'card_exists',EXISTS(SELECT 1 FROM public.card WHERE id=" + card + "),'board_exists',EXISTS(SELECT 1 FROM public.board WHERE id=" + board + '));'
    raw = builder.execute(owned['planka-db'][1], ['timeout', '15', 'env', 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=5000', 'psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1', '-U', 'planka', '-d', 'planka', '-c', query], user='postgres')
    observed = json.loads(raw)
    if observed.get('database') != 'planka' or observed.get('card_exists') is not False or observed.get('board_exists') is not True:
        raise RuntimeError('Read-only database query did not confirm missing card')
    return {'app': 'planka', 'ref': key, 'card_id': card, 'board_id': board, 'bundle_id': receipt['bundle_id'], 'initialized_card_verified': True, 'operator_board_access_verified': True, 'board_inventory_contains_card': False, 'database_resource_id': owned['planka-db'][0]['id'], 'database': observed, 'confirmed_absent': True, 'read_only': True}

def checked_predicate(original, *, prover=prove_missing_card):
    confirmed = {}

    def predicate(builder, item, objects, odoo):
        try:
            return original(builder, item, objects, odoo)
        except RuntimeError as error:
            if item.get('app') != 'planka' or item.get('field') not in FIELDS or str(error) != 'Planka API failed with status 404':
                raise
            key = (builder.receipt['bundle_id'], item['ref'], str(objects['planka'][item['ref']]['id']))
            if key not in confirmed:
                proof = prover(builder, item, objects)
                if proof.get('confirmed_absent') is not True or proof.get('read_only') is not True:
                    raise RuntimeError('Missing card has no positive read-only proof') from error
                confirmed[key] = proof
            return False
    return predicate
