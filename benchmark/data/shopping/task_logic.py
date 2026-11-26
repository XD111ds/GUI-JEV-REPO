DELIVERY_DAYS = {'Same day': 0, '1 business day': 1, '2 business days': 2, '3 business days': 3}

def product_matches(product: dict, rule: dict) -> bool:
    if product.get('category') != rule.get('category'):
        return False
    if product.get('rating', 0) < rule.get('min_rating', 0):
        return False
    if rule.get('max_price') is not None and product.get('price', float('inf')) > rule['max_price']:
        return False
    required_stock = rule.get('min_stock', rule.get('quantity', 1))
    if product.get('stock', 0) < required_stock:
        return False
    if rule.get('max_delivery_days') is not None and DELIVERY_DAYS.get(product.get('delivery'), 99) > rule['max_delivery_days']:
        return False
    for field in ('compatibility', 'spec', 'warranty'):
        if rule.get(field) is not None and product.get(field) != rule[field]:
            return False
    if rule.get('required_variant') is not None and rule['required_variant'] not in product.get('variants', []):
        return False
    return True

def matching_products(task: dict, rule: dict) -> list[dict]:
    products = [product for product in task['products'] if product_matches(product, rule)]
    preference = rule.get('preference')
    if not preference or not products:
        return products
    if preference == 'lowest_price':
        best = min((product['price'] for product in products))
        return [product for product in products if product['price'] == best]
    if preference == 'highest_rating':
        best = max((product['rating'] for product in products))
        return [product for product in products if product['rating'] == best]
    if preference == 'fastest_delivery':
        best = min((DELIVERY_DAYS[product['delivery']] for product in products))
        return [product for product in products if DELIVERY_DAYS[product['delivery']] == best]
    if preference == 'highest_stock':
        best = max((product['stock'] for product in products))
        return [product for product in products if product['stock'] == best]
    if preference == 'longest_warranty':
        years = lambda product: int(product['warranty'].split()[0])
        best = max((years(product) for product in products))
        return [product for product in products if years(product) == best]
    raise ValueError('unknown preference: ' + preference)

def solution_total(task: dict, cart: dict[str, int]) -> int:
    products = {product['id']: product for product in task['products']}
    return sum((products[product_id]['price'] * quantity for product_id, quantity in cart.items()))
