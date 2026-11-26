from .task_logic import matching_products, product_matches, solution_total
def verify_exact(task: dict, state: dict, errors: list[str]) -> None:
    expected = task['expected']
    if sorted(state.get('favorites', [])) != sorted(expected.get('favorites', [])):
        errors.append('favorites')
    if state.get('cart', {}) != expected.get('cart', {}):
        errors.append('cart')
    if state.get('variants', {}) != expected.get('variants', {}):
        errors.append('variants')

def verify_constraints(task: dict, state: dict, errors: list[str]) -> None:
    products = {product['id']: product for product in task['products']}
    cart = state.get('cart', {})
    if state.get('favorites', []):
        errors.append('favorites')
    if len(cart) != len(task['selection_rules']):
        errors.append('cart_item_count')
    selected_categories = []
    required_variants = {}
    for rule in task['selection_rules']:
        candidates = [product_id for product_id in cart if products.get(product_id, {}).get('category') == rule['category']]
        if len(candidates) != 1:
            errors.append('category:' + rule['category'])
            continue
        product_id = candidates[0]
        selected_categories.append(rule['category'])
        if not product_matches(products[product_id], rule):
            errors.append('predicate:' + product_id)
        elif product_id not in {product['id'] for product in matching_products(task, rule)}:
            errors.append('preference:' + product_id)
        if cart[product_id] != rule.get('quantity', 1):
            errors.append('quantity:' + product_id)
        if rule.get('required_variant'):
            required_variants[product_id] = rule['required_variant']
    if len(selected_categories) != len(set(selected_categories)):
        errors.append('duplicate_category')
    variants = state.get('variants', {})
    for product_id, value in required_variants.items():
        if variants.get(product_id) != value:
            errors.append('variant:' + product_id)
    if any((product_id not in cart for product_id in variants)):
        errors.append('orphan_variant')

def verify(task: dict, state: dict) -> dict:
    errors = []
    expected = task['expected']
    if task.get('verification_mode') == 'constraints':
        verify_constraints(task, state, errors)
    else:
        verify_exact(task, state, errors)
    for name, value in expected.get('filters', {}).items():
        if state.get('filters', {}).get(name) != value:
            errors.append('filter:' + name)
    if expected.get('sort') and state.get('sort') != expected['sort']:
        errors.append('sort')
    if expected.get('page') and state.get('page') != expected['page']:
        errors.append('page')
    if expected.get('checkout_started') is not None and state.get('checkout_started') != expected['checkout_started']:
        errors.append('checkout_started')
    observed_searches = {value.strip().casefold() for value in state.get('search_history', []) if isinstance(value, str)}
    for term in expected.get('required_search_terms', []):
        if term.casefold() not in observed_searches:
            errors.append('search_term:' + term)
    total = solution_total(task, state.get('cart', {}))
    if expected.get('budget') is not None and total > expected['budget']:
        errors.append('budget')
    return {'score': 1 if not errors else 0, 'errors': errors, 'total': total}
