from __future__ import annotations
import json
import os
import threading
from pathlib import Path
from flask import Flask, Response, jsonify, request
TASK_PATH = Path(os.environ.get('SHOP_TASK', '/opt/shop/task.json'))
STATE_PATH = Path(os.environ.get('SHOP_STATE', '/opt/shop/share/shop_state.json'))
TASK = json.loads(TASK_PATH.read_text())
app = Flask(__name__)
lock = threading.Lock()

def fresh() -> dict:
    state = json.loads(json.dumps(TASK.get('initial_state', {})))
    defaults = {'favorites': [], 'cart': {}, 'variants': {}, 'page': 'home', 'filters': {}, 'sort': 'featured', 'search': '', 'search_history': [], 'checkout_started': False, 'events': []}
    for key, value in defaults.items():
        state.setdefault(key, value)
    return state

def read_state() -> dict:
    if not STATE_PATH.exists():
        return fresh()
    state = json.loads(STATE_PATH.read_text())
    state.setdefault('search', '')
    state.setdefault('search_history', [])
    return state

def write_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    temporary.replace(STATE_PATH)
write_state(fresh())

@app.get('/')
def index() -> Response:
    return Response(HTML, mimetype='text/html')

@app.get('/api/task')
def task() -> Response:
    return jsonify(TASK)

@app.get('/api/state')
def state() -> Response:
    return jsonify(read_state())

@app.post('/api/action')
def action() -> Response:
    payload = request.get_json(force=True)
    kind = payload['kind']
    with lock:
        state = read_state()
        if kind == 'favorite':
            product_id = payload['product']
            if product_id in state['favorites']:
                state['favorites'].remove(product_id)
            else:
                state['favorites'].append(product_id)
        elif kind == 'cart_add':
            product_id = payload['product']
            state['cart'][product_id] = state['cart'].get(product_id, 0) + 1
        elif kind == 'cart_remove':
            product_id = payload['product']
            state['cart'][product_id] = max(0, state['cart'].get(product_id, 0) - 1)
            if state['cart'][product_id] == 0:
                state['cart'].pop(product_id, None)
                state['variants'].pop(product_id, None)
        elif kind == 'variant':
            state['variants'][payload['product']] = payload['value']
        elif kind == 'page':
            state['page'] = payload['value']
        elif kind == 'filter':
            state['filters'][payload['name']] = payload['value']
        elif kind == 'sort':
            state['sort'] = payload['value']
        elif kind == 'search':
            value = payload.get('value', '').strip()
            state['search'] = value
            if value:
                state['search_history'].append(value)
        elif kind == 'search_clear':
            state['search'] = ''
        elif kind == 'checkout':
            state['checkout_started'] = True
            state['page'] = 'checkout'
        else:
            return (jsonify({'error': 'unsupported action'}), 400)
        state['events'].append(payload)
        write_state(state)
    return jsonify(state)
HTML = '<!doctype html><html><head><meta charset="utf-8"><title>Northstar Supply</title><style>\n*{box-sizing:border-box}body{margin:0;font-family:Arial,sans-serif;background:#f4f6f8;color:#17202a}header{height:78px;background:#17324d;color:white;display:flex;align-items:center;padding:0 28px;gap:12px}header h1{font-size:23px;width:245px;margin:0}.searchbox{display:flex;align-items:center;gap:7px;width:620px}.searchbox input{height:42px;flex:1;border:2px solid #98b8d2;border-radius:8px;padding:0 12px;font-size:17px}.searchbox button{height:42px;border:1px solid #9bb1c5;background:#f4f8fb;color:#17324d;border-radius:8px;padding:0 15px;font-weight:700}.nav{margin-left:auto;display:flex;gap:10px}.topbtn{border:1px solid #9bb1c5;background:#244b70;color:white;border-radius:8px;padding:12px 16px;font-weight:700}.wrap{display:flex;min-height:1000px}.side{width:300px;background:white;padding:24px;border-right:1px solid #dce2e8}.side h3{margin:20px 0 9px}.side button,.side label{width:100%;display:block;margin:7px 0;padding:11px;border:1px solid #cbd5df;background:#fff;border-radius:7px;text-align:left}.side button.active{background:#dceeff;border-color:#4489c7}.main{flex:1;padding:24px 30px}.crumb{font-size:14px;color:#66788a;margin-bottom:12px}.titleline{display:flex;align-items:center;gap:18px}.titleline h2{margin-right:auto}.sort{padding:10px 16px;border-radius:7px;font-size:15px}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}.card{background:white;border:1px solid #d8e0e7;border-radius:12px;padding:16px;min-height:270px;position:relative}.card h3{margin:8px 0}.sku{color:#708090;font-size:13px}.price{font-size:25px;font-weight:bold;margin:12px 0}.badge{display:inline-block;background:#edf3f8;margin:3px;padding:5px 8px;border-radius:12px;font-size:12px}.actions{display:flex;gap:8px;position:absolute;bottom:15px;left:16px;right:16px}.actions button{flex:1;padding:10px;border-radius:7px;border:1px solid #789;background:white}.actions .primary{background:#1769aa;color:white}.fav{position:absolute;right:14px;top:12px;border:0;background:#fff;font-size:25px}.empty{padding:60px;text-align:center}.modal{position:fixed;inset:0;background:#0008;display:flex;align-items:center;justify-content:center}.panel{width:760px;background:white;border-radius:14px;padding:28px}.panel .close{float:right;font-size:24px}.specs{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:20px 0}.specs div{padding:12px;background:#f0f4f7}.cartrow{background:white;margin:12px 0;padding:18px;border-radius:10px;display:flex;align-items:center;gap:20px;height:120px}.cartrow .info{width:560px}.qty{margin-left:auto}.qty button{width:42px;height:38px}.qty span{display:inline-block;width:42px;text-align:center;font-size:19px}.variant{padding:9px;width:190px}.summary{background:white;padding:20px;border-radius:10px;margin-top:20px;text-align:right}.checkout{padding:12px 25px;background:#1b7c4d;color:white;border:0;border-radius:8px;font-size:17px}.notice{background:#fff3cd;border:1px solid #ffe08a;padding:12px;border-radius:8px;margin-bottom:14px}\n</style></head><body><header><h1>Northstar Supply</h1><div class=searchbox><input id=searchInput aria-label="Product search" placeholder="Paste a term from Shopping List"><button onclick="doSearch()">Search</button><button onclick="clearSearch()">Clear</button></div><div class=nav><button class=topbtn onclick="goHome()">Catalog</button><button class=topbtn onclick="showFav()">Favorites <span id=favCount>0</span></button><button class=topbtn onclick="showCart()">Cart <span id=cartCount>0</span></button></div></header><div id=app></div><script>\nlet TASK,STATE,category=\'All\',showFavorites=false,detail=null,filters={rating:0,price:9999,stock:false},sort=\'featured\';\nasync function boot(){TASK=await(await fetch(\'/api/task\')).json();STATE=await(await fetch(\'/api/state\')).json();filters={rating:STATE.filters.rating||0,price:STATE.filters.price||9999,stock:STATE.filters.stock||false};sort=STATE.sort||\'featured\';document.getElementById(\'searchInput\').value=STATE.search||\'\';render()}\nasync function act(payload){STATE=await(await fetch(\'/api/action\',{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},body:JSON.stringify(payload)})).json();render()}\nfunction doSearch(){category=\'All\';showFavorites=false;detail=null;act({kind:\'search\',value:document.getElementById(\'searchInput\').value})}\nfunction clearSearch(){document.getElementById(\'searchInput\').value=\'\';category=\'All\';showFavorites=false;detail=null;act({kind:\'search_clear\'})}\nfunction products(){let term=(STATE.search||\'\').toLowerCase();let a=TASK.products.filter(p=>(category===\'All\'||p.category===category)&&p.rating>=filters.rating&&p.price<=filters.price&&(!filters.stock||p.stock>0)&&(!term||[p.name,p.category,p.compatibility,p.spec,p.warranty,p.description].join(\' \').toLowerCase().includes(term)));if(showFavorites)a=a.filter(p=>STATE.favorites.includes(p.id));if(sort===\'price_asc\')a.sort((x,y)=>x.price-y.price);if(sort===\'price_desc\')a.sort((x,y)=>y.price-x.price);if(sort===\'rating_desc\')a.sort((x,y)=>y.rating-x.rating);return a}\nfunction sidebar(){return `<aside class=side><h3>Departments</h3>${[\'All\',...TASK.categories].map(c=>`<button class="${category===c?\'active\':\'\'}" onclick="category=\'${c}\';showFavorites=false;render()">${c}</button>`).join(\'\')}<h3>Rating</h3>${[0,4,4.5,4.7].map(v=>`<button class="${filters.rating===v?\'active\':\'\'}" onclick="filters.rating=${v};act({kind:\'filter\',name:\'rating\',value:${v}})">${v?v+\'★ & up\':\'Any rating\'}</button>`).join(\'\')}<h3>Maximum price</h3>${TASK.price_filters.map(v=>`<button class="${filters.price===v?\'active\':\'\'}" onclick="filters.price=${v};act({kind:\'filter\',name:\'price\',value:${v}})">$${v} or less</button>`).join(\'\')}<h3>Availability</h3><label><input type=checkbox ${filters.stock?\'checked\':\'\'} onchange="filters.stock=this.checked;act({kind:\'filter\',name:\'stock\',value:this.checked})"> In stock only</label></aside>`}\nfunction card(p){return `<div class=card><button class=fav onclick="act({kind:\'favorite\',product:\'${p.id}\'})">${STATE.favorites.includes(p.id)?\'♥\':\'♡\'}</button><div class=sku>${p.sku}</div><h3>${p.name}</h3><div class=price>$${p.price}</div><span class=badge>${p.rating}★</span><span class=badge>${p.stock>0?p.stock+\' in stock\':\'Out of stock\'}</span><span class=badge>${p.delivery}</span><div class=actions><button onclick="detail=\'${p.id}\';render()">View details</button><button class=primary onclick="addProduct(\'${p.id}\')">Add to cart</button></div></div>`}\nfunction catalog(){let ps=products();return `<div class=wrap>${sidebar()}<main class=main><div class=crumb>Catalog / ${showFavorites?\'Favorites\':category}${STATE.search?\' / Search: \'+STATE.search:\'\'}</div><div class=titleline><h2>${showFavorites?\'Saved products\':category===\'All\'?\'All products\':category}</h2><span>${ps.length} products</span><select class=sort onchange="sort=this.value;act({kind:\'sort\',value:this.value})"><option value=featured ${sort===\'featured\'?\'selected\':\'\'}>Featured</option><option value=price_asc ${sort===\'price_asc\'?\'selected\':\'\'}>Price: low to high</option><option value=price_desc ${sort===\'price_desc\'?\'selected\':\'\'}>Price: high to low</option><option value=rating_desc ${sort===\'rating_desc\'?\'selected\':\'\'}>Rating: high to low</option></select></div><div class=grid>${ps.map(card).join(\'\')||\'<div class=empty>No matching products</div>\'}</div></main></div>${detail?detailModal():\'\'}`}\nfunction detailModal(){let p=TASK.products.find(x=>x.id===detail);return `<div class=modal><div class=panel><button class=close onclick="detail=null;render()">×</button><div class=sku>${p.sku}</div><h2>${p.name}</h2><div class=price>$${p.price}</div><div class=notice>${p.description}</div><div class=specs><div><b>Rating</b><br>${p.rating} stars</div><div><b>Inventory</b><br>${p.stock} units</div><div><b>Compatibility</b><br>${p.compatibility}</div><div><b>Delivery</b><br>${p.delivery}</div><div><b>Specification</b><br>${p.spec}</div><div><b>Warranty</b><br>${p.warranty}</div></div><button class=checkout onclick="addProduct(\'${p.id}\')">Add to cart</button></div></div>`}\nfunction addProduct(id){act({kind:\'cart_add\',product:id})}function showFav(){showFavorites=true;category=\'All\';detail=null;act({kind:\'page\',value:\'favorites\'})}function goHome(){showFavorites=false;detail=null;act({kind:\'page\',value:\'catalog\'})}function showCart(){detail=null;act({kind:\'page\',value:\'cart\'})}\nfunction cart(){let ids=Object.keys(STATE.cart);let total=ids.reduce((sum,id)=>sum+TASK.products.find(p=>p.id===id).price*STATE.cart[id],0);return `<main class=main><div class=crumb>Catalog / Cart</div><h2>Shopping cart</h2>${ids.map(id=>{let p=TASK.products.find(x=>x.id===id);return `<div class=cartrow><div class=info><div class=sku>${p.sku}</div><h3>${p.name}</h3><b>$${p.price}</b></div>${p.variants&&p.variants.length?`<select class=variant onchange="act({kind:\'variant\',product:\'${id}\',value:this.value})"><option value="">Choose option</option>${p.variants.map(v=>`<option ${STATE.variants[id]===v?\'selected\':\'\'}>${v}</option>`).join(\'\')}</select>`:\'\'}<div class=qty><button onclick="act({kind:\'cart_remove\',product:\'${id}\'})">−</button><span>${STATE.cart[id]}</span><button onclick="act({kind:\'cart_add\',product:\'${id}\'})">+</button></div></div>`}).join(\'\')||\'<div class=empty>Your cart is empty</div>\'}<div class=summary><h2>Total: $${total}</h2><button class=checkout onclick="act({kind:\'checkout\'})">Proceed to checkout</button></div></main>`}\nfunction render(){document.getElementById(\'favCount\').textContent=STATE.favorites.length;document.getElementById(\'cartCount\').textContent=Object.values(STATE.cart).reduce((a,b)=>a+b,0);document.getElementById(\'searchInput\').value=STATE.search||\'\';document.getElementById(\'app\').innerHTML=STATE.page===\'cart\'?cart():STATE.page===\'checkout\'?\'<main class=main><h2>Checkout started</h2></main>\':catalog()}\nboot();</script></body></html>'
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=7777, threaded=True)
