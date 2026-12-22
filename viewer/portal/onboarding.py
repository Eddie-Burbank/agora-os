import html
import json
import re
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from portal.config import PROFILE_DIR

NODE_SETUP_PATH = PROFILE_DIR / "node_setup.json"
AGORA_ROOT = Path.home() / "Agora"

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_PENDING_SITE_OPTS: tuple[str, str, str] | None = None

NODE_TEMPLATES: dict[str, dict] = {
    "universal": {
        "name": "Universal Client",
        "tagline": "Balanced personal desktop node for browsing, sharing, and P2P mail.",
        "node_online": True,
        "chat_online": True,
        "files_preview": [
            "~/Agora/about/index.html  (personal bio card + mail link)",
            "~/Agora/public/README.txt  (drop public files here)",
        ],
    },
    "share_host": {
        "name": "Dedicated Share Host",
        "tagline": "File & media library node with a public folder and a view-only vault.",
        "node_online": True,
        "chat_online": False,
        "files_preview": [
            "~/Agora/shares/README.txt  (downloadable public shares)",
            "~/Agora/vault/.agora-meta.json  (downloadable: false)",
            "~/Agora/vault/README.txt  (view-only showcase folder)",
        ],
    },
    "web_store": {
        "name": "Web Store",
        "tagline": "Live SQLite storefront with product photos, atomic stock, signed orders & orders@ mail.",
        "node_online": True,
        "chat_online": True,
        "files_preview": [
            "~/Agora/{slug}/.agora-site.json  (products + orders schema)",
            "~/Agora/{slug}/index.html  (live dark storefront + Merchant Admin)",
        ],
    },
    "community_forum": {
        "name": "Community Forum",
        "tagline": "Host-anchored P2P forum with Ed25519 posts, image attachments & inline mod tools.",
        "node_online": True,
        "chat_online": True,
        "files_preview": [
            "~/Agora/{slug}/.agora-site.json  (threads + replies schema)",
            "~/Agora/{slug}/index.html  (dark message board + Host Moderation)",
        ],
    },
    "private_client": {
        "name": "Private Client",
        "tagline": "Browse-only stealth posture — sharing and incoming comms turned off.",
        "node_online": False,
        "chat_online": False,
        "files_preview": [
            "(No folders or files created)",
        ],
    },
}

_STORE_HTML_TMPL = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; }
  body { background:#121212; color:#e0e0e0; font-family:sans-serif; padding:22px; max-width:980px; margin:0 auto; }
  h1 { color:#35a854; margin:0 0 4px 0; font-size:24px; }
  h2 { color:#35a854; font-size:14px; text-transform:uppercase; letter-spacing:1px; margin:22px 0 10px 0; }
  .sub { color:#888; font-family:monospace; font-size:12px; margin-bottom:14px; }
  .topbar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;
            border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:16px; }
  .pill { display:inline-block; padding:3px 8px; background:#1a1a1a; border:1px solid #2e2e2e;
          font-family:monospace; font-size:11px; color:#b0b0b0; }
  .pill.owner { border-color:#35a854; color:#35a854; }
  .badge { display:inline-block; padding:1px 6px; font-family:monospace; font-size:10px;
           border:1px solid #666; color:#bbb; margin-left:6px; }
  .badge.hid { border-color:#a94442; color:#f2a6a6; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:14px; }
  .card { background:#1a1a1a; border:1px solid #2e2e2e; padding:14px; display:flex; flex-direction:column; gap:8px; }
  .card.is-hidden { opacity:0.65; border-style:dashed; border-color:#8b2c2c; }
  .card h3 { margin:0; font-size:16px; color:#f0f0f0; }
  .prod-img { width:100%; height:190px; object-fit:cover; background:#0d0d0d; border:1px solid #262626; cursor:zoom-in; }
  .desc { color:#b0b0b0; font-size:12px; line-height:1.45; margin:0; white-space:pre-wrap; }
  .meta { display:flex; justify-content:space-between; font-family:monospace; font-size:12px; }
  .price { color:#35a854; font-weight:bold; }
  .stock { color:#aaa; }
  .stock.out { color:#d9534f; }
  .panel { background:#161616; border:1px solid #2e2e2e; padding:14px; margin-top:14px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  input, textarea, select {
    background:#101010; color:#e0e0e0; border:1px solid #333; padding:7px 9px; font-size:12px; font-family:inherit;
  }
  input[type="file"] { padding:4px 6px; font-size:11px; }
  input:focus, textarea:focus, select:focus { outline:none; border-color:#35a854; }
  button, a.btn {
    background:#222; color:#e0e0e0; border:1px solid #35a854; padding:6px 11px; font-size:12px;
    cursor:pointer; text-decoration:none; display:inline-block;
  }
  button:hover, a.btn:hover { background:#2b593f; color:#fff; }
  button.sec { border-color:#444; color:#ccc; }
  button.sec:hover { background:#2a2a2a; }
  button.danger { border-color:#8b2c2c; color:#f2a6a6; }
  button.danger:hover { background:#5a1d1d; color:#fff; }
  button:disabled { opacity:0.45; cursor:not-allowed; }
  .upload-prev { display:none; align-items:center; gap:10px; margin-top:8px; padding:8px; background:#111; border:1px solid #2b2b2b; }
  .upload-prev img { max-height:72px; max-width:110px; border:1px solid #333; }
  .order-item { background:#1a1a1a; border:1px solid #2b2b2b; padding:10px 12px; margin-bottom:8px; font-size:12px; }
  .note { color:#35a854; font-family:monospace; font-size:11px; margin-top:4px; }
  .msg { padding:8px 10px; margin:10px 0; font-size:12px; font-family:monospace; border:1px solid #35a854; background:#16241b; display:none; }
  .msg.err { border-color:#a94442; background:#2a1414; color:#f5b5b5; }
  .footer { margin-top:26px; padding-top:12px; border-top:1px solid #2e2e2e; font-size:12px; color:#888; }
  .modal { display:none; position:fixed; inset:0; background:rgba(0,0,0,0.9); z-index:999;
           align-items:center; justify-content:center; padding:24px; cursor:zoom-out; }
  .modal img { max-width:94vw; max-height:90vh; border:1px solid #35a854; background:#000; }
</style>
</head>
<body>
  <div class="topbar">
    <div>
      <h1 id="site-title">__SHOP_NAME__</h1>
      <div class="sub">__MAIL_ADDR__ &middot; Sovereign P2P Storefront (SQLite + Ed25519)</div>
    </div>
    <div class="row">
      <span id="id-pill" class="pill">Connecting...</span>
      <button id="btn-policy" class="sec" style="display:none;" onclick="togglePolicy()">Policy</button>
      <button class="sec" onclick="refreshAll()">Refresh</button>
    </div>
  </div>

  <div id="flash" class="msg"></div>

  <div id="policy-panel" class="panel" style="display:none;margin-top:0;margin-bottom:14px;">
    <h2 style="margin-top:0;">Store Access Policy</h2>
    <div class="row">
      <label style="font-size:12px;">Catalog Read:
        <select id="pol-read">
          <option value="public">Public</option>
          <option value="contacts_only">Contacts Only</option>
        </select>
      </label>
      <label style="font-size:12px;">Who Can Order:
        <select id="pol-write">
          <option value="signed_peers">Any Signed Peer</option>
          <option value="contacts_only">Contacts Only</option>
        </select>
      </label>
      <label style="font-size:12px;">Order Cooldown (s):
        <input id="pol-rate" type="number" min="0" max="86400" style="width:74px;">
      </label>
      <label style="font-size:12px;"><input id="pol-hide-blk" type="checkbox"> Hide blocked</label>
      <button onclick="savePolicy()">Save Policy</button>
      <button class="sec" onclick="togglePolicy(false)">Close</button>
    </div>
  </div>

  <div id="admin-panel" class="panel" style="display:none;">
    <div class="row" style="justify-content:space-between;margin-bottom:8px;">
      <h2 style="margin:0;">Merchant Admin</h2>
      <label style="font-size:11px;color:#aaa;"><input id="chk-show-hidden" type="checkbox" onchange="refreshAll()"> Show hidden items</label>
    </div>
    <div class="row" style="margin-bottom:8px;">
      <input id="p-name" placeholder="Product name" style="flex:2;min-width:160px;">
      <input id="p-price" placeholder="Price (e.g. $25 AUD)" style="flex:1;min-width:110px;">
      <input id="p-stock" type="number" min="0" max="9999" value="5" style="width:85px;" title="Stock">
    </div>
    <div class="row" style="margin-bottom:8px;">
      <input id="p-desc" placeholder="Short description..." style="flex:1;min-width:220px;">
    </div>
    <div class="row">
      <label style="font-size:11px;color:#aaa;">Photo (optional, auto-compressed &amp; EXIF-stripped):
        <input id="p-img-file" type="file" accept="image/*" onchange="onProductImagePicked(this)">
      </label>
      <button onclick="addProduct()">+ Add Product</button>
      <button class="sec" onclick="seedExamples()">Seed Example Items</button>
    </div>
    <div id="p-img-prev" class="upload-prev">
      <img id="p-img-thumb" alt="preview">
      <span id="p-img-meta" style="font-family:monospace;font-size:11px;color:#35a854;"></span>
      <button class="sec" onclick="clearProductImage()">Remove Photo</button>
    </div>
  </div>

  <div id="block-drawer" class="panel" style="display:none;border-color:#8b2c2c;">
    <h2 style="margin-top:0;color:#f2a6a6;">Block Buyer: <span id="blk-label"></span></h2>
    <div class="row">
      <select id="blk-scope">
        <option value="comms">Block Comms (orders/mail/chat)</option>
        <option value="all">Full Block (hide &amp; drop)</option>
      </select>
      <input id="blk-reason" placeholder="Reason (optional)" style="flex:1;min-width:180px;">
      <button class="danger" onclick="confirmBlockBuyer()">Confirm Block</button>
      <button class="sec" onclick="closeBlockDrawer()">Cancel</button>
    </div>
  </div>

  <h2>Catalog</h2>
  <div id="catalog" class="grid"></div>

  <div id="checkout-panel" class="panel" style="display:none;">
    <h2 style="margin-top:0;">Place Signed Order: <span id="co-title"></span></h2>
    <div class="row" style="margin-bottom:8px;">
      <label style="font-size:12px;">Qty:
        <input id="co-qty" type="number" min="1" max="50" value="1" style="width:70px;margin-left:4px;">
      </label>
      <input id="co-delivery" placeholder="Shipping / pickup / contact details..." style="flex:1;min-width:220px;">
    </div>
    <div class="row">
      <input id="co-note" placeholder="Optional note for merchant (size, color, etc.)" style="flex:1;min-width:220px;">
      <button onclick="submitOrder()">Sign &amp; Submit Order</button>
      <button class="sec" onclick="closeCheckout()">Cancel</button>
    </div>
  </div>

  <h2 id="orders-heading">Your Orders</h2>
  <div id="orders-list"></div>

  <div class="footer">
    Questions? <a style="color:#35a854;" href="agora://mail/__MAIL_TARGET__/support">Message support@</a>
    &nbsp;|&nbsp; Signed orders decrement stock atomically and notify the merchant's <code style="color:#e0e0e0;">orders@</code> inbox.
  </div>

  <div id="img-modal" class="modal" onclick="closeModal()">
    <img id="img-modal-pic" alt="full preview">
  </div>

  <script>
    const SAFE_IMG_RE = /^data:image\/(webp|jpeg|png);base64,[A-Za-z0-9+/=]+$/;
    let STATE = { info: null, me: null, products: [], orders: [], selectedProduct: null, productImage: '', blockTarget: '' };

    function showFlash(text, isErr) {
      const el = document.getElementById('flash');
      el.textContent = text;
      el.className = 'msg' + (isErr ? ' err' : '');
      el.style.display = 'block';
      clearTimeout(showFlash._t);
      showFlash._t = setTimeout(() => { el.style.display = 'none'; }, 5000);
    }

    function openModal(src) {
      if (!SAFE_IMG_RE.test(src || '')) return;
      document.getElementById('img-modal-pic').src = src;
      document.getElementById('img-modal').style.display = 'flex';
    }
    function closeModal() {
      document.getElementById('img-modal').style.display = 'none';
      document.getElementById('img-modal-pic').src = '';
    }
    window.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

    function togglePolicy(force) {
      const el = document.getElementById('policy-panel');
      const show = typeof force === 'boolean' ? force : (el.style.display === 'none');
      el.style.display = show ? 'block' : 'none';
      if (show && STATE.info && STATE.info.collections) {
        const pc = STATE.info.collections.products || {};
        const oc = STATE.info.collections.orders || {};
        document.getElementById('pol-read').value = pc.read || 'public';
        document.getElementById('pol-write').value = oc.write || 'signed_peers';
        document.getElementById('pol-rate').value = oc.rate_limit_sec != null ? oc.rate_limit_sec : 5;
        document.getElementById('pol-hide-blk').checked = STATE.info.hide_blocked !== false;
      }
    }

    async function savePolicy() {
      const r = await agora.policy({
        hide_blocked: document.getElementById('pol-hide-blk').checked,
        collections: {
          products: { read: document.getElementById('pol-read').value },
          orders: {
            write: document.getElementById('pol-write').value,
            rate_limit_sec: parseInt(document.getElementById('pol-rate').value || '5', 10),
          },
        },
      });
      if (!r.ok) return showFlash(r.error || 'Could not update policy', true);
      STATE.info = r;
      togglePolicy(false);
      showFlash('Store policy saved.');
    }

    function openBlockDrawer(authorId, label) {
      STATE.blockTarget = authorId;
      document.getElementById('blk-label').textContent = label || authorId.slice(0, 12);
      document.getElementById('blk-reason').value = '';
      document.getElementById('block-drawer').style.display = 'block';
      document.getElementById('block-drawer').scrollIntoView({ behavior: 'smooth' });
    }
    function closeBlockDrawer() {
      STATE.blockTarget = '';
      document.getElementById('block-drawer').style.display = 'none';
    }
    async function confirmBlockBuyer() {
      if (!STATE.blockTarget) return;
      const r = await agora.blockAuthor(
        STATE.blockTarget,
        document.getElementById('blk-scope').value,
        document.getElementById('blk-reason').value.trim(),
        'none'
      );
      if (!r.ok) return showFlash(r.error || 'Block failed', true);
      closeBlockDrawer();
      showFlash('Buyer added to blocklist.');
      refreshAll();
    }

    async function onProductImagePicked(input) {
      const file = input.files && input.files[0];
      if (!file) { clearProductImage(); return; }
      try {
        const dataUrl = await agora.compressImage(file, { maxDim: 900, maxChars: 195000 });
        STATE.productImage = dataUrl;
        const kb = Math.round((dataUrl.length * 0.75) / 1024);
        document.getElementById('p-img-thumb').src = dataUrl;
        document.getElementById('p-img-meta').textContent = 'Ready (~' + kb + ' KB, EXIF stripped)';
        document.getElementById('p-img-prev').style.display = 'flex';
      } catch (err) {
        clearProductImage();
        showFlash(err.message || 'Could not process image', true);
      }
    }

    function clearProductImage() {
      STATE.productImage = '';
      document.getElementById('p-img-file').value = '';
      document.getElementById('p-img-thumb').src = '';
      document.getElementById('p-img-prev').style.display = 'none';
    }

    async function refreshAll() {
      if (!window.agora) {
        showFlash('Agora site bridge unavailable (open via Agora Portal).', true);
        return;
      }
      const [me, info] = await Promise.all([agora.me(), agora.info()]);
      if (!info.ok) {
        showFlash(info.error || 'Failed to load site info', true);
        return;
      }
      STATE.me = me;
      STATE.info = info;
      if (info.name) {
        document.getElementById('site-title').textContent = info.name;
        document.title = info.name;
      }

      const pill = document.getElementById('id-pill');
      const shortId = (me.endpoint_id || '').slice(0, 8);
      pill.textContent = info.is_owner
        ? 'MERCHANT ADMIN (' + (me.username || 'host') + '@' + shortId + ')'
        : 'Signed as ' + (me.username || 'peer') + '@' + shortId;
      pill.className = 'pill' + (info.is_owner ? ' owner' : '');

      document.getElementById('admin-panel').style.display = info.is_owner ? 'block' : 'none';
      document.getElementById('btn-policy').style.display = info.is_owner ? 'inline-block' : 'none';
      document.getElementById('orders-heading').textContent = info.is_owner
        ? 'Incoming Customer Orders (Merchant View)'
        : 'Your Signed Orders';

      const showHidden = info.is_owner && document.getElementById('chk-show-hidden').checked;
      const [pRes, oRes] = await Promise.all([
        agora.query('products', { order: 'desc', limit: 100, status: showHidden ? 'all' : '' }),
        agora.query('orders', { order: 'desc', limit: 100 }),
      ]);
      STATE.products = pRes.ok ? (pRes.records || []) : [];
      STATE.orders = oRes.ok ? (oRes.records || []) : [];
      renderCatalog();
      renderOrders();
    }

    function renderCatalog() {
      const host = document.getElementById('catalog');
      host.innerHTML = '';
      if (!STATE.products.length) {
        const empty = document.createElement('div');
        empty.className = 'panel';
        empty.style.color = '#888';
        empty.textContent = STATE.info && STATE.info.is_owner
          ? 'No products yet. Use Merchant Admin above or click "Seed Example Items".'
          : 'This storefront has no listed items yet.';
        host.appendChild(empty);
        return;
      }
      const isOwner = Boolean(STATE.info && STATE.info.is_owner);
      for (const rec of STATE.products) {
        const d = rec.data || {};
        const stock = Number(d.stock || 0);
        const card = document.createElement('div');
        card.className = 'card' + (rec.status === 'hidden' ? ' is-hidden' : '');

        if (typeof d.image === 'string' && SAFE_IMG_RE.test(d.image)) {
          const im = document.createElement('img');
          im.className = 'prod-img';
          im.src = d.image;
          im.alt = d.name || 'Product photo';
          im.onclick = () => openModal(d.image);
          card.appendChild(im);
        }

        const bodyWrap = document.createElement('div');
        bodyWrap.innerHTML =
          '<h3>' + agora.escapeHtml(d.name) +
          (rec.status === 'hidden' ? '<span class="badge hid">HIDDEN</span>' : '') + '</h3>' +
          '<p class="desc">' + agora.escapeHtml(d.description || '') + '</p>' +
          '<div class="meta" style="margin-top:8px;">' +
            '<span class="price">' + agora.escapeHtml(d.price) + '</span>' +
            '<span class="stock ' + (stock <= 0 ? 'out' : '') + '">' +
              (stock > 0 ? 'Stock: ' + stock : 'SOLD OUT') +
            '</span>' +
          '</div>';
        card.appendChild(bodyWrap);

        const actions = document.createElement('div');
        actions.className = 'row';
        const btnOrder = document.createElement('button');
        btnOrder.textContent = rec.status === 'hidden' ? 'Unlisted' : (stock > 0 ? 'Order Now' : 'Sold Out');
        btnOrder.disabled = stock <= 0 || rec.status === 'hidden';
        btnOrder.onclick = () => openCheckout(rec);
        actions.appendChild(btnOrder);

        if (isOwner) {
          const btnPlus = document.createElement('button');
          btnPlus.className = 'sec';
          btnPlus.textContent = '+5 Stock';
          btnPlus.onclick = async () => {
            const r = await agora.moderate('products', rec.id, 'update_data', {
              data_patch: { stock: stock + 5, status: 'In Stock' },
            });
            if (!r.ok) return showFlash(r.error || 'Restock failed', true);
            showFlash('Restocked ' + d.name);
            refreshAll();
          };
          const btnVis = document.createElement('button');
          btnVis.className = 'sec';
          btnVis.textContent = rec.status === 'hidden' ? 'Restore' : 'Hide';
          btnVis.onclick = async () => {
            const r = await agora.moderate('products', rec.id, rec.status === 'hidden' ? 'restore' : 'hide');
            if (!r.ok) return showFlash(r.error || 'Update failed', true);
            refreshAll();
          };
          const btnDel = document.createElement('button');
          btnDel.className = 'danger';
          btnDel.textContent = 'Delete';
          btnDel.onclick = async () => {
            const r = await agora.moderate('products', rec.id, 'delete');
            if (!r.ok) return showFlash(r.error || 'Delete failed', true);
            showFlash('Removed ' + d.name);
            refreshAll();
          };
          actions.append(btnPlus, btnVis, btnDel);
        }
        card.appendChild(actions);
        host.appendChild(card);
      }
    }

    function openCheckout(rec) {
      STATE.selectedProduct = rec;
      const d = rec.data || {};
      document.getElementById('co-title').textContent = d.name + ' (' + d.price + ')';
      const qtyEl = document.getElementById('co-qty');
      qtyEl.value = 1;
      qtyEl.max = Math.max(1, Number(d.stock || 1));
      document.getElementById('co-delivery').value = '';
      document.getElementById('co-note').value = '';
      document.getElementById('checkout-panel').style.display = 'block';
      document.getElementById('checkout-panel').scrollIntoView({ behavior: 'smooth' });
    }

    function closeCheckout() {
      STATE.selectedProduct = null;
      document.getElementById('checkout-panel').style.display = 'none';
    }

    async function submitOrder() {
      if (!STATE.selectedProduct) return;
      const rec = STATE.selectedProduct;
      const qty = parseInt(document.getElementById('co-qty').value || '1', 10);
      const delivery = document.getElementById('co-delivery').value.trim();
      const note = document.getElementById('co-note').value.trim();
      if (!delivery) {
        showFlash('Please enter shipping, pickup, or contact details.', true);
        return;
      }
      const res = await agora.submit('orders', {
        product_id: rec.id,
        product_name: (rec.data || {}).name || 'Item',
        qty: qty,
        delivery: delivery,
        note: note,
      });
      if (!res.ok) {
        showFlash(res.error || 'Order failed', true);
        return;
      }
      closeCheckout();
      showFlash('Order #' + res.record.id.slice(0, 8) + ' signed and sent to merchant!');
      refreshAll();
    }

    function renderOrders() {
      const host = document.getElementById('orders-list');
      host.innerHTML = '';
      if (!STATE.orders.length) {
        host.innerHTML = '<div style="color:#777;font-size:12px;">No orders yet.</div>';
        return;
      }
      const isOwner = Boolean(STATE.info && STATE.info.is_owner);
      const myId = (STATE.me && STATE.me.endpoint_id) || '';
      for (const ord of STATE.orders) {
        const d = ord.data || {};
        const box = document.createElement('div');
        box.className = 'order-item';
        const buyer = (ord.author_handle || 'peer') + '@' + (ord.author_id || '').slice(0, 8);
        box.innerHTML =
          '<div class="row" style="justify-content:space-between;">' +
            '<strong>#' + agora.escapeHtml(ord.id.slice(0, 8)) + ' &mdash; ' +
              agora.escapeHtml(d.product_name || d.product_id) + ' &times; ' + agora.escapeHtml(d.qty) + '</strong>' +
            '<span style="color:#888;font-family:monospace;">' + agora.escapeHtml(agora.formatTime(ord.created_at)) + '</span>' +
          '</div>' +
          '<div style="color:#bbb;margin-top:4px;">Buyer: <code>' + agora.escapeHtml(buyer) + '</code>' +
            (ord.author_blocked ? '<span class="badge hid">BLOCKED</span>' : '') + ' &middot; ' +
            'Delivery: ' + agora.escapeHtml(d.delivery || '') +
            (d.note ? ' &middot; Note: ' + agora.escapeHtml(d.note) : '') +
          '</div>' +
          (ord.host_note ? '<div class="note">Merchant status: ' + agora.escapeHtml(ord.host_note) + '</div>' : '');

        if (isOwner) {
          const bar = document.createElement('div');
          bar.className = 'row';
          bar.style.marginTop = '8px';
          for (const st of ['Confirmed', 'Shipped / Ready', 'Completed']) {
            const b = document.createElement('button');
            b.className = 'sec';
            b.textContent = st;
            b.onclick = async () => {
              const r = await agora.moderate('orders', ord.id, 'set_note', { host_note: st });
              if (!r.ok) return showFlash(r.error || 'Update failed', true);
              refreshAll();
            };
            bar.appendChild(b);
          }
          if (ord.author_ticket) {
            const mailLink = document.createElement('a');
            mailLink.className = 'btn';
            mailLink.href = 'agora://mail/' + encodeURIComponent(ord.author_ticket) + '/main';
            mailLink.textContent = 'Message Buyer';
            bar.appendChild(mailLink);
          }
          if (ord.author_id && ord.author_id !== myId && !ord.author_blocked) {
            const bb = document.createElement('button');
            bb.className = 'danger';
            bb.textContent = 'Block Buyer';
            bb.onclick = () => openBlockDrawer(ord.author_id, buyer);
            bar.appendChild(bb);
          }
          box.appendChild(bar);
        }
        host.appendChild(box);
      }
    }

    async function addProduct() {
      const name = document.getElementById('p-name').value.trim();
      const price = document.getElementById('p-price').value.trim();
      const stock = parseInt(document.getElementById('p-stock').value || '1', 10);
      const description = document.getElementById('p-desc').value.trim();
      if (!name || !price) {
        showFlash('Product name and price are required.', true);
        return;
      }
      const res = await agora.submit('products', {
        name, price, stock, status: stock > 0 ? 'In Stock' : 'Sold Out', description,
        image: STATE.productImage || '',
      });
      if (!res.ok) return showFlash(res.error || 'Could not add product', true);
      document.getElementById('p-name').value = '';
      document.getElementById('p-price').value = '';
      document.getElementById('p-desc').value = '';
      clearProductImage();
      showFlash('Added ' + name);
      refreshAll();
    }

    async function seedExamples() {
      const samples = [
        { name: 'Limited Flash Print Pack', price: '$25 AUD', stock: 10, status: 'In Stock',
          description: 'Signed cardstock print set shipped direct from this Agora node.', image: '' },
        { name: 'Custom Commission Slot', price: '$80 AUD', stock: 3, status: 'In Stock',
          description: 'One-off custom piece. Include project notes in the checkout box.', image: '' },
      ];
      for (const s of samples) { await agora.submit('products', s); }
      showFlash('Seeded example products.');
      refreshAll();
    }

    window.addEventListener('DOMContentLoaded', refreshAll);
  </script>
</body>
</html>
"""

_FORUM_HTML_TMPL = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; }
  body { background:#121212; color:#e0e0e0; font-family:sans-serif; padding:22px; max-width:980px; margin:0 auto; }
  h1 { color:#35a854; margin:0 0 4px 0; font-size:24px; }
  h2 { color:#35a854; font-size:15px; margin:0 0 10px 0; }
  .sub { color:#888; font-family:monospace; font-size:12px; }
  .topbar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;
            border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:14px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  .pill { display:inline-block; padding:3px 8px; background:#1a1a1a; border:1px solid #2e2e2e;
          font-family:monospace; font-size:11px; color:#b0b0b0; }
  .pill.owner { border-color:#35a854; color:#35a854; }
  .badge { display:inline-block; padding:1px 6px; font-family:monospace; font-size:10px;
           border:1px solid #35a854; color:#35a854; margin-right:5px; }
  .badge.lock { border-color:#d4a017; color:#d4a017; }
  .badge.pend { border-color:#3b82f6; color:#7fb3ff; }
  .badge.flag { border-color:#e06c3a; color:#ffb08a; }
  .badge.hid { border-color:#a94442; color:#f2a6a6; }
  .badge.board { border-color:#444; color:#bbb; }
  .tabs { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:14px; }
  .tab { background:#181818; color:#bbb; border:1px solid #2e2e2e; padding:5px 10px; font-size:12px; cursor:pointer; }
  .tab.active { border-color:#35a854; color:#35a854; background:#19251d; }
  .tab.warn { border-color:#6e4326; color:#ffb08a; }
  .panel { background:#171717; border:1px solid #2e2e2e; padding:14px; margin-bottom:14px; }
  .thread-row { background:#191919; border:1px solid #2b2b2b; padding:12px 14px; margin-bottom:8px; cursor:pointer; }
  .thread-row:hover { border-color:#35a854; }
  .thread-title { font-size:15px; font-weight:bold; color:#f0f0f0; margin-bottom:4px; }
  .thread-meta { font-size:11px; color:#888; font-family:monospace; }
  .post-card { background:#181818; border:1px solid #2c2c2c; padding:14px; margin-bottom:10px; }
  .post-card.is-hidden { border-style:dashed; border-color:#8b2c2c; opacity:0.72; }
  .post-head { display:flex; justify-content:space-between; font-family:monospace; font-size:11px;
               color:#999; border-bottom:1px solid #262626; padding-bottom:6px; margin-bottom:10px; }
  .post-author { color:#35a854; font-weight:bold; }
  .post-body { white-space:pre-wrap; line-height:1.5; font-size:13px; color:#e6e6e6; word-break:break-word; }
  .post-img { display:block; margin-top:12px; max-width:100%; max-height:420px; border:1px solid #2f2f2f;
              background:#0b0b0b; cursor:zoom-in; }
  .log-row { font-family:monospace; font-size:11px; color:#bbb; padding:6px 8px;
             border-bottom:1px solid #242424; display:flex; justify-content:space-between; gap:12px; }
  .upload-prev { display:none; align-items:center; gap:10px; margin-top:8px; padding:8px; background:#111; border:1px solid #2b2b2b; }
  .upload-prev img { max-height:72px; max-width:110px; border:1px solid #333; }
  input, textarea, select {
    background:#101010; color:#e0e0e0; border:1px solid #333; padding:7px 9px; font-size:12px; font-family:inherit; width:100%;
  }
  input[type="file"], input[type="checkbox"] { width:auto; padding:4px 6px; font-size:11px; }
  input:focus, textarea:focus, select:focus { outline:none; border-color:#35a854; }
  button, a.btn {
    background:#222; color:#e0e0e0; border:1px solid #35a854; padding:6px 11px; font-size:12px;
    cursor:pointer; text-decoration:none; display:inline-block;
  }
  button:hover, a.btn:hover { background:#2b593f; color:#fff; }
  button.sec { border-color:#444; color:#ccc; }
  button.sec:hover { background:#2a2a2a; }
  button.danger { border-color:#8b2c2c; color:#f2a6a6; }
  button.danger:hover { background:#5a1d1d; color:#fff; }
  .msg { padding:8px 10px; margin:10px 0; font-size:12px; font-family:monospace; border:1px solid #35a854; background:#16241b; display:none; }
  .msg.err { border-color:#a94442; background:#2a1414; color:#f5b5b5; }
  .modal { display:none; position:fixed; inset:0; background:rgba(0,0,0,0.9); z-index:999;
           align-items:center; justify-content:center; padding:24px; cursor:zoom-out; }
  .modal img { max-width:94vw; max-height:90vh; border:1px solid #35a854; background:#000; }
</style>
</head>
<body>
  <div class="topbar">
    <div>
      <h1 id="site-title">__FORUM_NAME__</h1>
      <div class="sub">__MAIL_ADDR__ &middot; Host-Anchored P2P Forum (Passwordless Ed25519 Identity)</div>
    </div>
    <div class="row">
      <span id="id-pill" class="pill">Connecting...</span>
      <button id="btn-policy" class="sec" style="display:none;" onclick="togglePolicy()">Policy</button>
      <button onclick="toggleNewThread()">+ New Thread</button>
      <button class="sec" onclick="refreshCurrent()">Refresh</button>
    </div>
  </div>

  <div id="flash" class="msg"></div>

  <div id="policy-panel" class="panel" style="display:none;">
    <h2>Forum Moderation Policy</h2>
    <div class="row" style="margin-bottom:8px;">
      <label style="font-size:12px;">New Posts:
        <select id="pol-mod" style="width:auto;">
          <option value="open">Open (publish immediately)</option>
          <option value="pre_moderated">Pre-Moderated (queue for approval)</option>
        </select>
      </label>
      <label style="font-size:12px;">Read:
        <select id="pol-read" style="width:auto;">
          <option value="public">Public</option>
          <option value="contacts_only">Contacts Only</option>
        </select>
      </label>
      <label style="font-size:12px;">Write:
        <select id="pol-write" style="width:auto;">
          <option value="signed_peers">Any Signed Peer</option>
          <option value="contacts_only">Contacts Only</option>
        </select>
      </label>
    </div>
    <div class="row">
      <label style="font-size:12px;">Thread cooldown (s):
        <input id="pol-trate" type="number" min="0" max="86400" style="width:70px;">
      </label>
      <label style="font-size:12px;">Reply cooldown (s):
        <input id="pol-rrate" type="number" min="0" max="86400" style="width:70px;">
      </label>
      <label style="font-size:12px;"><input id="pol-hide-blk" type="checkbox"> Hide blocked authors from visitors</label>
      <button onclick="savePolicy()">Save Policy</button>
      <button class="sec" onclick="togglePolicy(false)">Close</button>
    </div>
  </div>

  <div id="flag-drawer" class="panel" style="display:none;border-color:#e06c3a;">
    <h2 style="color:#ffb08a;">Flag Post for Host Review: <span id="flag-label"></span></h2>
    <div class="row">
      <input id="flag-reason" placeholder="Reason (spam, harassment, off-topic, etc.)..." style="flex:1;min-width:220px;">
      <button onclick="submitFlag()">Submit Report</button>
      <button class="sec" onclick="closeFlagDrawer()">Cancel</button>
    </div>
  </div>

  <div id="block-drawer" class="panel" style="display:none;border-color:#8b2c2c;">
    <h2 style="color:#f2a6a6;">Block Author: <span id="blk-label"></span></h2>
    <div class="row" style="margin-bottom:8px;">
      <select id="blk-scope" style="width:auto;">
        <option value="comms">Block Comms (sites/mail/chat)</option>
        <option value="all">Full Block (drop all connections)</option>
      </select>
      <input id="blk-reason" placeholder="Mod note / reason (optional)..." style="flex:1;min-width:200px;">
    </div>
    <div class="row">
      <button class="danger" onclick="confirmBlock('hide_author')">Block &amp; Hide All Posts</button>
      <button class="danger" onclick="confirmBlock('purge_author')">Block &amp; Purge All Posts</button>
      <button class="sec" onclick="closeBlockDrawer()">Cancel</button>
    </div>
  </div>

  <div id="composer" class="panel" style="display:none;">
    <h2>Start a New Thread</h2>
    <div class="row" style="margin-bottom:8px;">
      <select id="t-board" style="width:150px;">
        <option value="General">General</option>
        <option value="Tech">Tech</option>
        <option value="Releases">Releases</option>
        <option value="Off-Topic">Off-Topic</option>
      </select>
      <input id="t-title" placeholder="Thread title..." style="flex:1;min-width:220px;">
    </div>
    <textarea id="t-body" rows="4" placeholder="Write your post (plain text, signed with your Agora node key)..."></textarea>
    <div class="row" style="margin-top:8px;">
      <label style="font-size:11px;color:#aaa;">Attach image:
        <input id="t-img-file" type="file" accept="image/*" onchange="onImagePicked('thread', this)">
      </label>
      <button onclick="createThread()">Sign &amp; Post Thread</button>
      <button class="sec" onclick="toggleNewThread(false)">Cancel</button>
    </div>
    <div id="t-img-prev" class="upload-prev">
      <img id="t-img-thumb" alt="preview">
      <span id="t-img-meta" style="font-family:monospace;font-size:11px;color:#35a854;"></span>
      <button class="sec" onclick="clearPickedImage('thread')">Remove</button>
    </div>
  </div>

  <div id="list-view">
    <div id="board-tabs" class="tabs"></div>
    <div id="threads-list"></div>
  </div>

  <div id="thread-view" style="display:none;">
    <div class="row" style="margin-bottom:12px;">
      <button class="sec" onclick="backToList()">&larr; All Threads</button>
      <div id="thread-mod-bar" class="row"></div>
    </div>
    <div id="thread-op"></div>
    <h2 style="margin:14px 0 8px 0;font-size:13px;text-transform:uppercase;letter-spacing:1px;">Replies</h2>
    <div id="replies-list"></div>
    <div id="reply-box" class="panel">
      <textarea id="r-body" rows="3" placeholder="Write a signed reply..."></textarea>
      <div class="row" style="margin-top:8px;">
        <label style="font-size:11px;color:#aaa;">Attach image:
          <input id="r-img-file" type="file" accept="image/*" onchange="onImagePicked('reply', this)">
        </label>
        <button onclick="postReply()">Sign &amp; Post Reply</button>
      </div>
      <div id="r-img-prev" class="upload-prev">
        <img id="r-img-thumb" alt="preview">
        <span id="r-img-meta" style="font-family:monospace;font-size:11px;color:#35a854;"></span>
        <button class="sec" onclick="clearPickedImage('reply')">Remove</button>
      </div>
    </div>
  </div>

  <div id="img-modal" class="modal" onclick="closeModal()">
    <img id="img-modal-pic" alt="full preview">
  </div>

  <script>
    const SAFE_IMG_RE = /^data:image\/(webp|jpeg|png);base64,[A-Za-z0-9+/=]+$/;
    const BOARDS = ['All', 'General', 'Tech', 'Releases', 'Off-Topic'];
    let STATE = {
      info: null, me: null, board: 'All', modTab: '', activeThread: null,
      threadImage: '', replyImage: '', flagTarget: null, blockTarget: null,
    };

    function showFlash(text, isErr) {
      const el = document.getElementById('flash');
      el.textContent = text;
      el.className = 'msg' + (isErr ? ' err' : '');
      el.style.display = 'block';
      clearTimeout(showFlash._t);
      showFlash._t = setTimeout(() => { el.style.display = 'none'; }, 5000);
    }

    function openModal(src) {
      if (!SAFE_IMG_RE.test(src || '')) return;
      document.getElementById('img-modal-pic').src = src;
      document.getElementById('img-modal').style.display = 'flex';
    }
    function closeModal() {
      document.getElementById('img-modal').style.display = 'none';
      document.getElementById('img-modal-pic').src = '';
    }
    window.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

    function togglePolicy(force) {
      const el = document.getElementById('policy-panel');
      const show = typeof force === 'boolean' ? force : (el.style.display === 'none');
      el.style.display = show ? 'block' : 'none';
      if (show && STATE.info && STATE.info.collections) {
        const tc = STATE.info.collections.threads || {};
        const rc = STATE.info.collections.replies || {};
        document.getElementById('pol-mod').value = tc.moderation || 'open';
        document.getElementById('pol-read').value = tc.read || 'public';
        document.getElementById('pol-write').value = tc.write || 'signed_peers';
        document.getElementById('pol-trate').value = tc.rate_limit_sec != null ? tc.rate_limit_sec : 10;
        document.getElementById('pol-rrate').value = rc.rate_limit_sec != null ? rc.rate_limit_sec : 5;
        document.getElementById('pol-hide-blk').checked = STATE.info.hide_blocked !== false;
      }
    }

    async function savePolicy() {
      const mod = document.getElementById('pol-mod').value;
      const read = document.getElementById('pol-read').value;
      const write = document.getElementById('pol-write').value;
      const r = await agora.policy({
        hide_blocked: document.getElementById('pol-hide-blk').checked,
        collections: {
          threads: {
            moderation: mod, read, write,
            rate_limit_sec: parseInt(document.getElementById('pol-trate').value || '10', 10),
          },
          replies: {
            moderation: mod, read, write,
            rate_limit_sec: parseInt(document.getElementById('pol-rrate').value || '5', 10),
          },
        },
      });
      if (!r.ok) return showFlash(r.error || 'Could not save policy', true);
      STATE.info = r;
      togglePolicy(false);
      renderBoardTabs();
      showFlash('Moderation policy updated.');
    }

    function openFlagDrawer(collection, recordId, label) {
      STATE.flagTarget = { collection, recordId };
      document.getElementById('flag-label').textContent = label || recordId.slice(0, 8);
      document.getElementById('flag-reason').value = '';
      document.getElementById('flag-drawer').style.display = 'block';
      document.getElementById('flag-reason').focus();
    }
    function closeFlagDrawer() {
      STATE.flagTarget = null;
      document.getElementById('flag-drawer').style.display = 'none';
    }
    async function submitFlag() {
      if (!STATE.flagTarget) return;
      const reason = document.getElementById('flag-reason').value.trim();
      const r = await agora.flag(STATE.flagTarget.collection, STATE.flagTarget.recordId, reason);
      if (!r.ok) return showFlash(r.error || 'Report failed', true);
      closeFlagDrawer();
      showFlash(r.already_flagged ? 'You already reported this post.' : 'Report sent to host moderation queue.');
    }

    function openBlockDrawer(authorId, label) {
      STATE.blockTarget = authorId;
      document.getElementById('blk-label').textContent = label || authorId.slice(0, 12);
      document.getElementById('blk-reason').value = '';
      document.getElementById('block-drawer').style.display = 'block';
      document.getElementById('block-drawer').scrollIntoView({ behavior: 'smooth' });
    }
    function closeBlockDrawer() {
      STATE.blockTarget = null;
      document.getElementById('block-drawer').style.display = 'none';
    }
    async function confirmBlock(siteAction) {
      if (!STATE.blockTarget) return;
      const r = await agora.blockAuthor(
        STATE.blockTarget,
        document.getElementById('blk-scope').value,
        document.getElementById('blk-reason').value.trim(),
        siteAction
      );
      if (!r.ok) return showFlash(r.error || 'Block failed', true);
      const cnt = (r.site_result && r.site_result.affected) || 0;
      closeBlockDrawer();
      showFlash('Author blocked (' + siteAction.replace('_', ' ') + ': ' + cnt + ' record(s)).');
      backToList();
    }

    async function onImagePicked(kind, input) {
      const file = input.files && input.files[0];
      if (!file) { clearPickedImage(kind); return; }
      const pfx = kind === 'thread' ? 't' : 'r';
      try {
        const dataUrl = await agora.compressImage(file, { maxDim: 900, maxChars: 195000 });
        if (kind === 'thread') STATE.threadImage = dataUrl;
        else STATE.replyImage = dataUrl;
        const kb = Math.round((dataUrl.length * 0.75) / 1024);
        document.getElementById(pfx + '-img-thumb').src = dataUrl;
        document.getElementById(pfx + '-img-meta').textContent = 'Ready (~' + kb + ' KB, EXIF stripped)';
        document.getElementById(pfx + '-img-prev').style.display = 'flex';
      } catch (err) {
        clearPickedImage(kind);
        showFlash(err.message || 'Could not process image', true);
      }
    }

    function clearPickedImage(kind) {
      const pfx = kind === 'thread' ? 't' : 'r';
      if (kind === 'thread') STATE.threadImage = '';
      else STATE.replyImage = '';
      document.getElementById(pfx + '-img-file').value = '';
      document.getElementById(pfx + '-img-thumb').src = '';
      document.getElementById(pfx + '-img-prev').style.display = 'none';
    }

    function toggleNewThread(force) {
      const box = document.getElementById('composer');
      const show = typeof force === 'boolean' ? force : (box.style.display === 'none');
      box.style.display = show ? 'block' : 'none';
      if (show) document.getElementById('t-title').focus();
    }

    async function init() {
      if (!window.agora) {
        showFlash('Agora site bridge unavailable (open via Agora Portal).', true);
        return;
      }
      const [me, info] = await Promise.all([agora.me(), agora.info()]);
      if (!info.ok) return showFlash(info.error || 'Could not load forum info', true);
      STATE.me = me;
      STATE.info = info;
      if (info.name) {
        document.getElementById('site-title').textContent = info.name;
        document.title = info.name;
      }

      const pill = document.getElementById('id-pill');
      const sid = (me.endpoint_id || '').slice(0, 8);
      pill.textContent = info.is_owner
        ? 'HOST MOD (' + (me.username || 'host') + '@' + sid + ')'
        : (me.username || 'peer') + '@' + sid;
      pill.className = 'pill' + (info.is_owner ? ' owner' : '');
      document.getElementById('btn-policy').style.display = info.is_owner ? 'inline-block' : 'none';

      renderBoardTabs();
      await loadListView();
    }

    function renderBoardTabs() {
      const bar = document.getElementById('board-tabs');
      bar.innerHTML = '';
      for (const b of BOARDS) {
        const btn = document.createElement('button');
        btn.className = 'tab' + (!STATE.modTab && STATE.board === b ? ' active' : '');
        btn.textContent = b;
        btn.onclick = () => { STATE.board = b; STATE.modTab = ''; renderBoardTabs(); loadListView(); };
        bar.appendChild(btn);
      }
      if (STATE.info && STATE.info.is_owner) {
        const tCounts = ((STATE.info.collections || {}).threads || {}).counts || {};
        const pendCnt = Number(tCounts.pending || 0);
        const flagCnt = Number(STATE.info.open_flags || 0);
        const hidCnt = Number(STATE.info.hidden_count || 0);
        const modTabs = [
          ['pending', 'Mod Queue' + (pendCnt ? ' (' + pendCnt + ')' : ''), false],
          ['flagged', 'Flagged' + (flagCnt ? ' (' + flagCnt + ')' : ''), flagCnt > 0],
          ['hidden', 'Hidden' + (hidCnt ? ' (' + hidCnt + ')' : ''), false],
          ['log', 'Mod Log', false],
        ];
        for (const [key, label, warn] of modTabs) {
          const btn = document.createElement('button');
          btn.className = 'tab' + (warn ? ' warn' : '') + (STATE.modTab === key ? ' active' : '');
          btn.textContent = label;
          btn.onclick = () => { STATE.modTab = key; renderBoardTabs(); loadListView(); };
          bar.appendChild(btn);
        }
      }
    }

    async function refreshCurrent() {
      const info = await agora.info();
      if (info.ok) STATE.info = info;
      renderBoardTabs();
      if (STATE.activeThread) {
        await openThread(STATE.activeThread.id);
      } else {
        await loadListView();
      }
    }

    async function loadListView() {
      const host = document.getElementById('threads-list');
      host.innerHTML = '';

      if (STATE.modTab === 'log') {
        const res = await agora.modLog(100);
        if (!res.ok) return showFlash(res.error || 'Failed to load mod log', true);
        const entries = res.entries || [];
        if (!entries.length) {
          host.innerHTML = '<div class="panel" style="color:#888;">No moderation actions logged yet.</div>';
          return;
        }
        const wrap = document.createElement('div');
        wrap.className = 'panel';
        for (const e of entries) {
          const row = document.createElement('div');
          row.className = 'log-row';
          row.innerHTML =
            '<span><strong style="color:#35a854;">' + agora.escapeHtml(e.action) + '</strong> ' +
            agora.escapeHtml(e.collection) + ':' + agora.escapeHtml((e.target_id || '').slice(0, 12)) +
            (e.detail ? ' &mdash; ' + agora.escapeHtml(e.detail) : '') + '</span>' +
            '<span style="color:#777;">' + agora.escapeHtml(agora.formatTime(e.created_at)) + '</span>';
          wrap.appendChild(row);
        }
        host.appendChild(wrap);
        return;
      }

      if (STATE.modTab === 'flagged') {
        const res = await agora.flags('', 'open');
        if (!res.ok) return showFlash(res.error || 'Failed to load flags', true);
        const flags = res.flags || [];
        if (!flags.length) {
          host.innerHTML = '<div class="panel" style="color:#888;">No open flags. Board is clean.</div>';
          return;
        }
        for (const f of flags) {
          const card = document.createElement('div');
          card.className = 'post-card';
          card.innerHTML =
            '<div class="post-head"><span><span class="badge flag">FLAG</span>' +
              agora.escapeHtml(f.collection) + ' #' + agora.escapeHtml((f.record_id || '').slice(0, 8)) +
              ' (' + agora.escapeHtml(f.record_status) + ')</span>' +
              '<span>' + agora.escapeHtml(agora.formatTime(f.created_at)) + '</span></div>' +
            '<div class="post-body"><strong>Reason:</strong> ' + agora.escapeHtml(f.reason) +
              '\n<strong>Flagged by:</strong> ' + agora.escapeHtml((f.reporter_handle || 'peer') + '@' + (f.reporter_id || '').slice(0, 8)) +
              '\n<strong>Target author:</strong> ' + agora.escapeHtml((f.target_author_handle || 'peer') + '@' + (f.target_author_id || '').slice(0, 8)) + '</div>';
          const bar = document.createElement('div');
          bar.className = 'row';
          bar.style.marginTop = '8px';
          if (f.collection === 'threads') {
            const vo = document.createElement('button');
            vo.className = 'sec';
            vo.textContent = 'Open Thread';
            vo.onclick = () => openThread(f.record_id);
            bar.appendChild(vo);
          }
          const bDis = document.createElement('button');
          bDis.className = 'sec';
          bDis.textContent = 'Dismiss';
          bDis.onclick = async () => { await agora.moderate(f.collection, f.record_id, 'dismiss_flags'); refreshCurrent(); };
          const bHide = document.createElement('button');
          bHide.className = 'danger';
          bHide.textContent = 'Hide Post';
          bHide.onclick = async () => { await agora.moderate(f.collection, f.record_id, 'hide'); refreshCurrent(); };
          bar.append(bDis, bHide);
          if (f.target_author_id) {
            const bBlk = document.createElement('button');
            bBlk.className = 'danger';
            bBlk.textContent = 'Block Author';
            bBlk.onclick = () => openBlockDrawer(f.target_author_id, (f.target_author_handle || 'peer') + '@' + f.target_author_id.slice(0, 8));
            bar.appendChild(bBlk);
          }
          card.appendChild(bar);
          host.appendChild(card);
        }
        return;
      }

      const opts = { order: 'desc', limit: 100 };
      if (!STATE.modTab && STATE.board !== 'All') opts.filters = { board: STATE.board };
      if (STATE.modTab === 'pending') opts.status = 'pending';
      if (STATE.modTab === 'hidden') opts.status = 'hidden';

      const res = await agora.query('threads', opts);
      if (!res.ok) return showFlash(res.error || 'Failed to load threads', true);
      const rows = res.records || [];
      if (!rows.length) {
        host.innerHTML = '<div class="panel" style="color:#888;">No threads here yet.</div>';
        return;
      }
      for (const t of rows) {
        const d = t.data || {};
        const el = document.createElement('div');
        el.className = 'thread-row';
        el.onclick = () => openThread(t.id);
        let badges = '<span class="badge board">' + agora.escapeHtml(d.board || 'General') + '</span>';
        if (t.pinned) badges += '<span class="badge">PINNED</span>';
        if (t.locked) badges += '<span class="badge lock">LOCKED</span>';
        if (t.status === 'pending') badges += '<span class="badge pend">PENDING</span>';
        if (t.status === 'hidden') badges += '<span class="badge hid">HIDDEN</span>';
        if (Number(t.flag_count || 0) > 0) badges += '<span class="badge flag">FLAGGED (' + Number(t.flag_count) + ')</span>';
        if (t.author_blocked) badges += '<span class="badge hid">BLOCKED</span>';
        if (typeof d.image === 'string' && SAFE_IMG_RE.test(d.image)) badges += '<span class="badge board">IMG</span>';
        const author = (t.author_handle || 'peer') + '@' + (t.author_id || '').slice(0, 8);
        el.innerHTML =
          '<div class="thread-title">' + badges + agora.escapeHtml(d.title) + '</div>' +
          '<div class="thread-meta">by ' + agora.escapeHtml(author) +
          ' &middot; ' + agora.escapeHtml(agora.formatTime(t.created_at)) +
          ' &middot; ' + Number(t.reply_count || 0) + ' repl' + (Number(t.reply_count || 0) === 1 ? 'y' : 'ies') + '</div>';
        host.appendChild(el);
      }
    }

    async function createThread() {
      const board = document.getElementById('t-board').value;
      const title = document.getElementById('t-title').value.trim();
      const body = document.getElementById('t-body').value.trim();
      if (!title || !body) return showFlash('Title and post body are required.', true);
      const res = await agora.submit('threads', { board, title, body, image: STATE.threadImage || '' });
      if (!res.ok) return showFlash(res.error || 'Post failed', true);
      document.getElementById('t-title').value = '';
      document.getElementById('t-body').value = '';
      clearPickedImage('thread');
      toggleNewThread(false);
      showFlash(res.record.status === 'pending' ? 'Submitted for host moderation.' : 'Thread posted!');
      await refreshCurrent();
    }

    function backToList() {
      STATE.activeThread = null;
      clearPickedImage('reply');
      closeFlagDrawer();
      document.getElementById('thread-view').style.display = 'none';
      document.getElementById('list-view').style.display = 'block';
      refreshCurrent();
    }

    async function openThread(threadId) {
      const isOwner = Boolean(STATE.info && STATE.info.is_owner);
      const [tRes, rRes] = await Promise.all([
        agora.query('threads', { record_id: threadId, status: isOwner ? 'all' : '' }),
        agora.query('replies', { parent_id: threadId, order: 'asc', limit: 200, status: isOwner ? 'all' : '' }),
      ]);
      if (!tRes.ok || !(tRes.records || []).length) {
        showFlash('Thread not found.', true);
        backToList();
        return;
      }
      const thread = tRes.records[0];
      STATE.activeThread = thread;
      document.getElementById('list-view').style.display = 'none';
      document.getElementById('composer').style.display = 'none';
      document.getElementById('thread-view').style.display = 'block';

      const myId = (STATE.me && STATE.me.endpoint_id) || '';
      const opAuthor = (thread.author_handle || 'peer') + '@' + (thread.author_id || '').slice(0, 8);

      const modBar = document.getElementById('thread-mod-bar');
      modBar.innerHTML = '';
      const mkBtn = (label, fn, cls) => {
        const b = document.createElement('button');
        b.className = cls || 'sec';
        b.textContent = label;
        b.onclick = fn;
        return b;
      };
      if (isOwner) {
        const modAct = (act) => async () => {
          const r = await agora.moderate('threads', thread.id, act);
          if (!r.ok) return showFlash(r.error || 'Action failed', true);
          if (act === 'delete') return backToList();
          refreshCurrent();
        };
        if (thread.status === 'pending') modBar.appendChild(mkBtn('Approve', modAct('approve')));
        if (thread.status === 'hidden') modBar.appendChild(mkBtn('Restore', modAct('restore')));
        else modBar.appendChild(mkBtn('Hide', modAct('hide')));
        if (Number(thread.flag_count || 0) > 0) modBar.appendChild(mkBtn('Dismiss Flags', modAct('dismiss_flags')));
        modBar.appendChild(mkBtn(thread.pinned ? 'Unpin' : 'Pin', modAct(thread.pinned ? 'unpin' : 'pin')));
        modBar.appendChild(mkBtn(thread.locked ? 'Unlock' : 'Lock', modAct(thread.locked ? 'unlock' : 'lock')));
        if (thread.author_id && thread.author_id !== myId) {
          modBar.appendChild(mkBtn('Block Author', () => openBlockDrawer(thread.author_id, opAuthor), 'danger'));
        }
        modBar.appendChild(mkBtn('Delete Thread', modAct('delete'), 'danger'));
      } else {
        if (thread.author_id === myId && !thread.locked) {
          modBar.appendChild(mkBtn('Delete My Thread', async () => {
            const r = await agora.delete('threads', thread.id);
            if (!r.ok) return showFlash(r.error || 'Delete failed', true);
            backToList();
          }, 'danger'));
        } else {
          modBar.appendChild(mkBtn('Flag Thread', () => openFlagDrawer('threads', thread.id, opAuthor)));
        }
      }

      const d = thread.data || {};
      let badges = '<span class="badge board">' + agora.escapeHtml(d.board || 'General') + '</span>';
      if (thread.pinned) badges += '<span class="badge">PINNED</span>';
      if (thread.locked) badges += '<span class="badge lock">LOCKED</span>';
      if (thread.status === 'pending') badges += '<span class="badge pend">PENDING</span>';
      if (thread.status === 'hidden') badges += '<span class="badge hid">HIDDEN</span>';
      if (Number(thread.flag_count || 0) > 0) badges += '<span class="badge flag">FLAGGED (' + Number(thread.flag_count) + ')</span>';
      if (thread.author_blocked) badges += '<span class="badge hid">BLOCKED</span>';

      const opHost = document.getElementById('thread-op');
      opHost.innerHTML = '';
      const opCard = document.createElement('div');
      opCard.className = 'post-card' + (thread.status === 'hidden' ? ' is-hidden' : '');
      opCard.innerHTML =
        '<h2 style="font-size:18px;margin-bottom:8px;">' + badges + agora.escapeHtml(d.title) + '</h2>' +
        '<div class="post-head"><span class="post-author">' + agora.escapeHtml(opAuthor) + '</span>' +
        '<span>' + agora.escapeHtml(agora.formatTime(thread.created_at)) + '</span></div>' +
        '<div class="post-body">' + agora.escapeHtml(d.body) + '</div>';
      if (typeof d.image === 'string' && SAFE_IMG_RE.test(d.image)) {
        const im = document.createElement('img');
        im.className = 'post-img';
        im.src = d.image;
        im.alt = 'Attached image';
        im.onclick = () => openModal(d.image);
        opCard.appendChild(im);
      }
      opHost.appendChild(opCard);

      const rHost = document.getElementById('replies-list');
      rHost.innerHTML = '';
      const replies = rRes.ok ? (rRes.records || []) : [];
      if (!replies.length) {
        rHost.innerHTML = '<div style="color:#777;font-size:12px;margin-bottom:12px;">No replies yet.</div>';
      }
      for (const rep of replies) {
        const rd = rep.data || {};
        const card = document.createElement('div');
        card.className = 'post-card' + (rep.status === 'hidden' ? ' is-hidden' : '');
        const auth = (rep.author_handle || 'peer') + '@' + (rep.author_id || '').slice(0, 8);
        let rBadges = '';
        if (rep.status === 'pending') rBadges += ' <span class="badge pend">PENDING</span>';
        if (rep.status === 'hidden') rBadges += ' <span class="badge hid">HIDDEN</span>';
        if (Number(rep.flag_count || 0) > 0) rBadges += ' <span class="badge flag">FLAGGED (' + Number(rep.flag_count) + ')</span>';
        if (rep.author_blocked) rBadges += ' <span class="badge hid">BLOCKED</span>';

        card.innerHTML =
          '<div class="post-head"><span class="post-author">' + agora.escapeHtml(auth) + rBadges + '</span>' +
          '<span>' + agora.escapeHtml(agora.formatTime(rep.created_at)) + '</span></div>' +
          '<div class="post-body">' + agora.escapeHtml(rd.body || '') + '</div>';
        if (typeof rd.image === 'string' && SAFE_IMG_RE.test(rd.image)) {
          const im = document.createElement('img');
          im.className = 'post-img';
          im.src = rd.image;
          im.alt = 'Attached image';
          im.onclick = () => openModal(rd.image);
          card.appendChild(im);
        }

        const rActions = document.createElement('div');
        rActions.className = 'row';
        rActions.style.marginTop = '8px';
        if (isOwner) {
          if (rep.status === 'pending') rActions.appendChild(mkBtn('Approve', async () => { await agora.moderate('replies', rep.id, 'approve'); refreshCurrent(); }));
          if (rep.status === 'hidden') rActions.appendChild(mkBtn('Restore', async () => { await agora.moderate('replies', rep.id, 'restore'); refreshCurrent(); }));
          else rActions.appendChild(mkBtn('Hide', async () => { await agora.moderate('replies', rep.id, 'hide'); refreshCurrent(); }));
          if (Number(rep.flag_count || 0) > 0) rActions.appendChild(mkBtn('Dismiss Flags', async () => { await agora.moderate('replies', rep.id, 'dismiss_flags'); refreshCurrent(); }));
          if (rep.author_id && rep.author_id !== myId) {
            rActions.appendChild(mkBtn('Block Author', () => openBlockDrawer(rep.author_id, auth), 'danger'));
          }
          rActions.appendChild(mkBtn('Delete', async () => { await agora.moderate('replies', rep.id, 'delete'); refreshCurrent(); }, 'danger'));
        } else {
          if (rep.author_id === myId && !thread.locked) {
            rActions.appendChild(mkBtn('Delete', async () => { await agora.delete('replies', rep.id); refreshCurrent(); }, 'danger'));
          } else {
            rActions.appendChild(mkBtn('Flag', () => openFlagDrawer('replies', rep.id, auth)));
          }
        }
        if (rep.author_ticket && rep.author_id !== myId) {
          const ml = document.createElement('a');
          ml.className = 'btn';
          ml.href = 'agora://mail/' + encodeURIComponent(rep.author_ticket) + '/main';
          ml.textContent = 'Mail Author';
          rActions.appendChild(ml);
        }
        if (rActions.children.length) card.appendChild(rActions);
        rHost.appendChild(card);
      }

      document.getElementById('reply-box').style.display = (thread.locked && !isOwner) ? 'none' : 'block';
    }

    async function postReply() {
      if (!STATE.activeThread) return;
      const body = document.getElementById('r-body').value.trim();
      if (!body) return showFlash('Reply cannot be empty.', true);
      const res = await agora.submit('replies', {
        thread_id: STATE.activeThread.id,
        body,
        image: STATE.replyImage || '',
      });
      if (!res.ok) return showFlash(res.error || 'Reply failed', true);
      document.getElementById('r-body').value = '';
      clearPickedImage('reply');
      showFlash(res.record.status === 'pending' ? 'Reply queued for moderation.' : 'Reply posted!');
      await refreshCurrent();
    }

    window.addEventListener('DOMContentLoaded', init);
  </script>
</body>
</html>
"""


def slugify_site_folder(raw: str, fallback: str) -> str:
    cleaned = _SLUG_CLEAN_RE.sub("-", (raw or "").strip().lower()).strip("-")
    cleaned = cleaned[:40].strip("-")
    return cleaned or fallback


def load_node_setup() -> dict:
    defaults = {
        "show_welcome_on_startup": True,
        "template_id": "universal",
        "template_applied": False,
    }
    if not NODE_SETUP_PATH.exists():
        return defaults
    try:
        raw = json.loads(NODE_SETUP_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            defaults.update({k: raw[k] for k in defaults if k in raw})
    except Exception:
        pass
    if defaults["template_id"] not in NODE_TEMPLATES:
        defaults["template_id"] = "universal"
    return defaults


def save_node_setup(setup: dict) -> None:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    NODE_SETUP_PATH.write_text(json.dumps(setup, indent=2), encoding="utf-8")


def template_display_name(template_id: str) -> str:
    return NODE_TEMPLATES.get(template_id, NODE_TEMPLATES["universal"])["name"]


def _write_file(
    rel_path: str,
    content: str,
    overwrite: bool,
    created: list[str],
    skipped: list[str],
) -> None:
    dest = AGORA_ROOT / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not overwrite:
        skipped.append(rel_path)
        return
    dest.write_text(content, encoding="utf-8")
    created.append(rel_path)


def _mail_target(ticket: str, mail_address: str, username: str) -> str:
    return ticket.strip() or mail_address.strip() or username.strip()


def _build_root_index_html(
    template_id: str,
    username: str,
    mail_address: str,
    ticket: str,
    site_name: str = "",
    site_slug: str = "",
) -> str:
    safe_user = html.escape(username or "citizen")
    safe_addr = html.escape(mail_address or username or "citizen")
    t_name = html.escape(template_display_name(template_id))
    safe_target = html.escape(_mail_target(ticket, mail_address, username))

    if template_id == "share_host":
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/shares/README.txt'>shares/</a> — public downloadable archive</p>"
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/vault/README.txt'>vault/</a> — view-only showcase (.agora-meta.json)</p>"
        )
    elif template_id == "web_store":
        slug = html.escape(site_slug or "my-store")
        label = html.escape(site_name or f"{username or 'Agora'} Shop")
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/{slug}/index.html'>Open {label} ([SITE] {slug})</a></p>"
            f"<p><a style='color:#35a854;' href='agora://mail/{safe_target}/orders'>Message orders@</a> &nbsp;|&nbsp; "
            f"<a style='color:#35a854;' href='agora://mail/{safe_target}/support'>Message support@</a></p>"
        )
    elif template_id == "community_forum":
        slug = html.escape(site_slug or "my-forum")
        label = html.escape(site_name or f"{username or 'Agora'} Forum")
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/{slug}/index.html'>Open {label} ([SITE] {slug})</a></p>"
            f"<p><a style='color:#35a854;' href='agora://mail/{safe_target}/main'>Message Host</a></p>"
        )
    else:
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/about/index.html'>About this node</a> &nbsp;|&nbsp; "
            f"<a style='color:#35a854;' href='agora://mail/{safe_target}/main'>Send P2P Mail</a></p>"
        )

    return (
        "<!doctype html>\n"
        "<html lang='en'><head><meta charset='utf-8'>"
        f"<title>{safe_user} — Agora Node</title></head>\n"
        "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:28px;max-width:720px;'>\n"
        f"<h1 style='color:#35a854;margin-bottom:4px;'>{safe_user}</h1>\n"
        f"<p style='color:#888888;font-family:monospace;margin-top:0;'>{safe_addr} &middot; {t_name}</p>\n"
        "<hr style='border:0;border-top:1px solid #2e2e2e;margin:18px 0;'>\n"
        f"{links}\n"
        "</body></html>\n"
    )


def _build_store_manifest(site_name: str) -> dict:
    return {
        "version": 1,
        "template": "web_store",
        "name": site_name,
        "description": "Direct P2P merchant storefront backed by local SQLite.",
        "max_db_mb": 100,
        "collections": {
            "products": {
                "read": "public",
                "write": "owner_only",
                "moderation": "open",
                "fields": {
                    "name": {"type": "string", "required": True, "max_len": 120},
                    "price": {"type": "string", "required": True, "max_len": 40},
                    "stock": {"type": "int", "required": True, "min": 0, "max": 99999},
                    "status": {"type": "string", "default": "In Stock", "max_len": 32},
                    "description": {"type": "string", "default": "", "max_len": 2000},
                    "image": {"type": "image", "default": "", "max_len": 210000},
                },
            },
            "orders": {
                "read": "owner_or_author",
                "write": "signed_peers",
                "moderation": "open",
                "rate_limit_sec": 5,
                "notify_mailbox": "orders",
                "stock_collection": "products",
                "stock_item_field": "product_id",
                "stock_qty_field": "qty",
                "fields": {
                    "product_id": {"type": "string", "required": True, "max_len": 64},
                    "product_name": {"type": "string", "required": True, "max_len": 120},
                    "qty": {"type": "int", "required": True, "min": 1, "max": 100},
                    "delivery": {"type": "string", "required": True, "max_len": 500},
                    "note": {"type": "string", "default": "", "max_len": 1000},
                },
            },
        },
    }


def _build_store_html(site_name: str, mail_address: str, ticket: str, username: str) -> str:
    safe_name = html.escape(site_name)
    safe_addr = html.escape(mail_address or username or "merchant")
    safe_target = html.escape(_mail_target(ticket, mail_address, username))
    return (
        _STORE_HTML_TMPL
        .replace("__TITLE__", safe_name)
        .replace("__SHOP_NAME__", safe_name)
        .replace("__MAIL_ADDR__", safe_addr)
        .replace("__MAIL_TARGET__", safe_target)
    )


def _build_forum_manifest(site_name: str) -> dict:
    return {
        "version": 1,
        "template": "community_forum",
        "name": site_name,
        "description": "Host-anchored decentralized message board.",
        "max_db_mb": 100,
        "collections": {
            "threads": {
                "read": "public",
                "write": "signed_peers",
                "moderation": "open",
                "rate_limit_sec": 10,
                "max_rows": 25000,
                "fields": {
                    "board": {
                        "type": "string",
                        "default": "General",
                        "choices": ["General", "Tech", "Releases", "Off-Topic"],
                    },
                    "title": {"type": "string", "required": True, "max_len": 160},
                    "body": {"type": "string", "required": True, "max_len": 12000},
                    "image": {"type": "image", "default": "", "max_len": 210000},
                },
            },
            "replies": {
                "read": "public",
                "write": "signed_peers",
                "moderation": "open",
                "rate_limit_sec": 5,
                "max_rows": 100000,
                "parent_collection": "threads",
                "parent_field": "thread_id",
                "fields": {
                    "thread_id": {"type": "string", "required": True, "max_len": 64},
                    "body": {"type": "string", "required": True, "max_len": 8000},
                    "image": {"type": "image", "default": "", "max_len": 210000},
                },
            },
        },
    }


def _build_forum_html(site_name: str, mail_address: str, username: str) -> str:
    safe_name = html.escape(site_name)
    safe_addr = html.escape(mail_address or username or "host")
    return (
        _FORUM_HTML_TMPL
        .replace("__TITLE__", safe_name)
        .replace("__FORUM_NAME__", safe_name)
        .replace("__MAIL_ADDR__", safe_addr)
    )


def apply_node_template(
    template_id: str,
    username: str,
    mail_address: str,
    ticket: str,
    create_root_index: bool = False,
    overwrite: bool = False,
    site_name: str = "",
    site_slug: str = "",
) -> tuple[list[str], list[str], tuple[bool, bool]]:
    global _PENDING_SITE_OPTS
    if template_id not in NODE_TEMPLATES:
        raise ValueError(f"Unknown template: {template_id}")

    if not site_name and not site_slug and _PENDING_SITE_OPTS and _PENDING_SITE_OPTS[0] == template_id:
        _, site_name, site_slug = _PENDING_SITE_OPTS
    _PENDING_SITE_OPTS = None

    tmpl = NODE_TEMPLATES[template_id]
    AGORA_ROOT.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    final_name = ""
    final_slug = ""

    if template_id == "universal":
        safe_user = html.escape(username or "citizen")
        safe_addr = html.escape(mail_address or username or "citizen")
        safe_target = html.escape(_mail_target(ticket, mail_address, username))
        _write_file(
            "about/index.html",
            "<!doctype html>\n<html><head><meta charset='utf-8'><title>About</title></head>\n"
            "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>\n"
            f"<h2 style='color:#35a854;'>{safe_user}</h2>\n"
            f"<p style='color:#888;font-family:monospace;'>{safe_addr}</p>\n"
            "<p>Personal Agora node. Edit <code>~/Agora/about/index.html</code> to customize this page.</p>\n"
            f"<p><a style='color:#35a854;' href='agora://mail/{safe_target}/main'>Send a signed P2P message</a></p>\n"
            "</body></html>\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "public/README.txt",
            "Public Agora Folder\n"
            "-------------------\n"
            "Files placed here are indexed into FTS5 and downloadable by peers.\n"
            "Add a .agora-meta.json file with {\"downloadable\": false} to mark a folder view-only.\n",
            overwrite,
            created,
            skipped,
        )

    elif template_id == "share_host":
        _write_file(
            "shares/README.txt",
            "Dedicated Share Host — Public Archive\n"
            "-------------------------------------\n"
            "Drop documents, images, PDFs, audio, or video files in this folder.\n"
            "Peers can browse this tree directly and stream or download files over QUIC.\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "vault/.agora-meta.json",
            json.dumps({"downloadable": False}, indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "vault/README.txt",
            "View-Only Vault\n"
            "---------------\n"
            "This folder includes .agora-meta.json (downloadable: false).\n"
            "Visitors can read or stream items here inside Agora Portal without Download controls.\n",
            overwrite,
            created,
            skipped,
        )

    elif template_id == "web_store":
        final_name = (site_name or "").strip()[:80] or f"{username or 'Agora'} Shop"
        final_slug = slugify_site_folder(site_slug or site_name, "my-store")
        _write_file(
            f"{final_slug}/.agora-site.json",
            json.dumps(_build_store_manifest(final_name), indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            f"{final_slug}/index.html",
            _build_store_html(final_name, mail_address, ticket, username),
            overwrite,
            created,
            skipped,
        )

    elif template_id == "community_forum":
        final_name = (site_name or "").strip()[:80] or f"{username or 'Agora'} Forum"
        final_slug = slugify_site_folder(site_slug or site_name, "my-forum")
        _write_file(
            f"{final_slug}/.agora-site.json",
            json.dumps(_build_forum_manifest(final_name), indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            f"{final_slug}/index.html",
            _build_forum_html(final_name, mail_address, username),
            overwrite,
            created,
            skipped,
        )

    if create_root_index and template_id != "private_client":
        _write_file(
            "index.html",
            _build_root_index_html(template_id, username, mail_address, ticket, final_name, final_slug),
            overwrite,
            created,
            skipped,
        )

    return created, skipped, (bool(tmpl["node_online"]), bool(tmpl["chat_online"]))


class NodeTemplateDialog(QDialog):
    """Lets users pick a node role preset, customize site name/folder, and scaffold ~/Agora."""

    def __init__(self, current_template_id: str = "universal", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora Node Templates")
        self.resize(700, 660)
        self._selected_id = current_template_id if current_template_id in NODE_TEMPLATES else "universal"
        self._cards: dict[str, QFrame] = {}
        self._radios: dict[str, QRadioButton] = {}
        self._slug_edited = False

        layout = QVBoxLayout(self)

        title = QLabel("CHOOSE NODE TEMPLATE")
        title.setObjectName("sectionHeader")
        layout.addWidget(title)

        sub = QLabel(
            "Templates configure your Sharing / Comms presence posture and optionally scaffold "
            "starter folders in ~/Agora. Existing files are kept safe unless overwrite is checked."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#999999;font-size:12px;")
        layout.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(10)
        self._btn_group = QButtonGroup(self)

        for idx, (tid, meta) in enumerate(NODE_TEMPLATES.items()):
            card = QFrame()
            card.setObjectName("templateCard")
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(10, 10, 10, 10)

            rb = QRadioButton(meta["name"])
            rb.setStyleSheet("font-weight:bold;color:#e0e0e0;border:none;")
            rb.toggled.connect(lambda checked, key=tid: checked and self._select(key))
            self._btn_group.addButton(rb)
            self._radios[tid] = rb
            self._cards[tid] = card

            tag = QLabel(meta["tagline"])
            tag.setWordWrap(True)
            tag.setStyleSheet("color:#b0b0b0;font-size:11px;border:none;")

            n_txt = "ON" if meta["node_online"] else "OFF"
            c_txt = "ACCEPTING" if meta["chat_online"] else "DND"
            posture = QLabel(f"Sharing: {n_txt}   |   Comms: {c_txt}")
            posture.setStyleSheet("color:#35a854;font-family:monospace;font-size:11px;border:none;")

            c_layout.addWidget(rb)
            c_layout.addWidget(tag, 1)
            c_layout.addWidget(posture)
            grid.addWidget(card, idx // 2, idx % 2)

        layout.addLayout(grid)

        # Custom Site Name & Folder Slug (for Web Store / Community Forum)
        self.site_opts_box = QFrame()
        self.site_opts_box.setStyleSheet("background-color:#181818;border:1px solid #2e2e2e;")
        so_layout = QGridLayout(self.site_opts_box)
        so_layout.setContentsMargins(10, 8, 10, 8)
        so_layout.setSpacing(8)

        lbl_sn = QLabel("Site Name:")
        lbl_sn.setStyleSheet("color:#e0e0e0;border:none;")
        self.site_name_input = QLineEdit()
        self.site_name_input.setMaxLength(80)
        self.site_name_input.textChanged.connect(self._on_site_name_changed)

        lbl_sf = QLabel("Folder:")
        lbl_sf.setStyleSheet("color:#e0e0e0;border:none;")
        self.site_slug_input = QLineEdit()
        self.site_slug_input.setMaxLength(40)
        self.site_slug_input.textEdited.connect(self._on_slug_edited)
        self.site_slug_input.textChanged.connect(lambda _t: self._update_preview())

        so_layout.addWidget(lbl_sn, 0, 0)
        so_layout.addWidget(self.site_name_input, 0, 1)
        so_layout.addWidget(lbl_sf, 0, 2)
        so_layout.addWidget(self.site_slug_input, 0, 3)
        so_layout.setColumnStretch(1, 2)
        so_layout.setColumnStretch(3, 1)
        layout.addWidget(self.site_opts_box)

        lbl_prev = QLabel("TEMPLATE PREVIEW")
        lbl_prev.setObjectName("sectionHeader")
        layout.addWidget(lbl_prev)

        self.preview_box = QTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMaximumHeight(115)
        layout.addWidget(self.preview_box)

        self.chk_root_index = QCheckBox(
            "Create root ~/Agora/index.html (unchecked keeps missing-index directory listing active)"
        )
        self.chk_overwrite = QCheckBox("Overwrite existing starter files if they already exist")
        layout.addWidget(self.chk_root_index)
        layout.addWidget(self.chk_overwrite)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton("Apply Template")
        self.btn_apply.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(self.btn_apply)
        layout.addLayout(btns)

        self._radios[self._selected_id].setChecked(True)
        self._select(self._selected_id)

    def _default_slug_for(self, tid: str) -> str:
        return "my-store" if tid == "web_store" else "my-forum"

    def _on_site_name_changed(self, text: str):
        if not self._slug_edited:
            fallback = self._default_slug_for(self._selected_id)
            slug = slugify_site_folder(text, fallback) if text.strip() else ""
            self.site_slug_input.blockSignals(True)
            self.site_slug_input.setText(slug)
            self.site_slug_input.blockSignals(False)
        self._update_preview()

    def _on_slug_edited(self, text: str):
        self._slug_edited = bool(text.strip())

    def _effective_slug(self) -> str:
        fallback = self._default_slug_for(self._selected_id)
        return slugify_site_folder(self.site_slug_input.text() or self.site_name_input.text(), fallback)

    def _select(self, tid: str):
        self._selected_id = tid
        for key, card in self._cards.items():
            card.setProperty("selected", key == tid)
            card.style().unpolish(card)
            card.style().polish(card)

        is_site_app = tid in ("web_store", "community_forum")
        self.site_opts_box.setVisible(is_site_app)
        if tid == "web_store":
            self.site_name_input.setPlaceholderText("e.g. Camelot Rose Prints (blank = default)")
            self.site_slug_input.setPlaceholderText("my-store")
        elif tid == "community_forum":
            self.site_name_input.setPlaceholderText("e.g. Adelaide Underground Board (blank = default)")
            self.site_slug_input.setPlaceholderText("my-forum")

        is_priv = tid == "private_client"
        self.chk_root_index.setEnabled(not is_priv)
        self.chk_overwrite.setEnabled(not is_priv)
        if is_priv:
            self.chk_root_index.setChecked(False)
            self.chk_overwrite.setChecked(False)

        self._update_preview()

    def _update_preview(self):
        tid = self._selected_id
        meta = NODE_TEMPLATES[tid]
        n_txt = "ONLINE" if meta["node_online"] else "OFFLINE"
        c_txt = "ACCEPTING" if meta["chat_online"] else "DND"
        slug = self._effective_slug()
        lines = [
            f"Role:     {meta['name']}",
            f"Presence: Node Sharing = {n_txt}   |   Chat / Comms = {c_txt}",
            "Files:",
        ]
        for entry in meta["files_preview"]:
            lines.append(f"  - {entry.replace('{slug}', slug)}")
        if tid in ("web_store", "community_forum"):
            custom_title = self.site_name_input.text().strip()
            if custom_title:
                lines.insert(1, f"Title:    {custom_title}")
            lines.append("")
            lines.append(
                "Backed by Agora Site Data Engine (/var/lib/agora/sites/*.db) with Ed25519 signatures & EXIF-stripped image uploads."
            )
        self.preview_box.setPlainText("\n".join(lines))

    def accept(self):
        global _PENDING_SITE_OPTS
        if self._selected_id in ("web_store", "community_forum"):
            _PENDING_SITE_OPTS = (
                self._selected_id,
                self.site_name_input.text().strip(),
                self.site_slug_input.text().strip(),
            )
        else:
            _PENDING_SITE_OPTS = None
        super().accept()

    def site_options(self) -> tuple[str, str]:
        return (self.site_name_input.text().strip(), self.site_slug_input.text().strip())

    def result_options(self) -> tuple[str, bool, bool]:
        return (
            self._selected_id,
            self.chk_root_index.isChecked(),
            self.chk_overwrite.isChecked(),
        )


class WelcomeDialog(QDialog):
    """Non-modal Mint/Parrot-style Getting Started guide for Agora Portal."""

    action_requested = pyqtSignal(str)
    startup_toggled = pyqtSignal(bool)

    def __init__(self, show_on_startup: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Agora")
        self.resize(780, 600)
        self.setMinimumSize(700, 560)

        layout = QVBoxLayout(self)

        banner = QFrame()
        banner.setStyleSheet("background-color:#181818;border:1px solid #2e2e2e;padding:10px;")
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(12, 10, 12, 10)
        h_title = QLabel("Welcome to Agora OS")
        h_title.setStyleSheet("font-size:20px;font-weight:bold;color:#35a854;border:none;")
        h_sub = QLabel("Your desktop, your data, no data centres. All peer traffic stays inside agora-ns over encrypted QUIC.")
        h_sub.setWordWrap(True)
        h_sub.setStyleSheet("color:#b0b0b0;font-size:12px;border:none;")
        self.identity_lbl = QLabel("Identity: loading...")
        self.identity_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.identity_lbl.setStyleSheet("color:#e0e0e0;font-family:monospace;font-size:11px;border:none;margin-top:4px;")
        b_layout.addWidget(h_title)
        b_layout.addWidget(h_sub)
        b_layout.addWidget(self.identity_lbl)
        layout.addWidget(banner)

        tabs = QTabWidget()

        steps_tab = QWidget()
        steps_grid = QGridLayout(steps_tab)
        steps_grid.setSpacing(10)
        steps_grid.setContentsMargins(12, 14, 12, 14)

        actions = [
            ("1. Edit Profile & Avatar", "Set your handle, bio, and avatar published to peers.", "edit_profile"),
            ("2. Choose Node Template", "Universal, Share Host, Web Store, Community Forum, or Private.", "templates"),
            ("3. Copy Ticket & Mail", "Share your EndpointTicket so friends can pair with you.", "copy_ticket"),
            ("4. Add a Contact / Peer", "Paste a friend's ticket, fetch their profile, and assign a petname.", "add_contact"),
            ("5. Open ~/Agora Folder", "Drop sites, PDFs, audio, or video files into your shared folder.", "open_folder"),
            ("6. Reindex Local Files", "Refresh SQLite FTS5 after adding or editing files in ~/Agora.", "reindex"),
        ]
        for idx, (label, desc, key) in enumerate(actions):
            box = QFrame()
            box.setStyleSheet("background-color:#1a1a1a;border:1px solid #2e2e2e;")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(10, 10, 10, 10)
            bl.setSpacing(6)
            btn = QPushButton(label)
            btn.clicked.connect(lambda _c=False, k=key: self.action_requested.emit(k))
            d_lbl = QLabel(desc)
            d_lbl.setWordWrap(True)
            d_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            d_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
            d_lbl.setMinimumHeight(36)
            d_lbl.setStyleSheet("color:#999999;font-size:11px;border:none;")
            bl.addWidget(btn)
            bl.addWidget(d_lbl, 1)
            steps_grid.addWidget(box, idx // 2, idx % 2)
        for row in range(3):
            steps_grid.setRowMinimumHeight(row, 96)

        tabs.addTab(steps_tab, "First Steps")

        guide_tab = QWidget()
        g_layout = QVBoxLayout(guide_tab)
        guide_box = QTextEdit()
        guide_box.setReadOnly(True)
        guide_box.setHtml(
            "<div style='color:#e0e0e0;font-family:sans-serif;line-height:1.5;'>"
            "<h3 style='color:#35a854;margin-top:4px;'>Agora:// Links &amp; Petnames</h3>"
            "<p>Save a friend's ticket once in <b>Contacts &amp; Blocks</b> and assign a petname "
            "(for example <code>nodeb</code>). Visit them directly with <code>nodeb/my-forum/index.html</code> "
            "or browse their entire shared tree under the left-pane <b>Peer</b> tab.</p>"
            "<h3 style='color:#35a854;'>Live Forums &amp; Web Stores</h3>"
            "<p>Any <code>[SITE]</code> folder with collections in <code>.agora-site.json</code> gets an isolated "
            "SQLite backend, EXIF-stripped image attachments, and passwordless Ed25519 submissions — no accounts or cloud servers.</p>"
            "<h3 style='color:#35a854;'>Signed P2P Mail &amp; Mailboxes</h3>"
            "<p>Messages are Ed25519-signed dead-drops delivered over QUIC. Storefront orders automatically notify "
            "your <code>orders@</code> mailbox. Offline/DND peers stay queued and auto-retry every 60 seconds.</p>"
            "<h3 style='color:#35a854;'>Network Isolation</h3>"
            "<p>All peer networking runs inside the isolated <code>agora-ns</code> namespace via "
            "<code>agora-daemon</code>; the Portal desktop itself never touches the open internet directly.</p>"
            "</div>"
        )
        g_layout.addWidget(guide_box)
        tabs.addTab(guide_tab, "Quick Guide")

        layout.addWidget(tabs, 1)

        footer = QHBoxLayout()
        self.chk_startup = QCheckBox("Show this dialog at startup")
        self.chk_startup.setChecked(show_on_startup)
        self.chk_startup.toggled.connect(self.startup_toggled.emit)
        btn_tmpl = QPushButton("Node Templates...")
        btn_tmpl.clicked.connect(lambda: self.action_requested.emit("templates"))
        btn_close = QPushButton("Start Using Agora")
        btn_close.clicked.connect(self.close)
        footer.addWidget(self.chk_startup)
        footer.addStretch()
        footer.addWidget(btn_tmpl)
        footer.addWidget(btn_close)
        layout.addLayout(footer)

    def update_identity(self, username: str, mail_address: str, template_name: str):
        addr = mail_address or username or "loading..."
        self.identity_lbl.setText(f"Identity: {addr}   |   Template: {template_name}")
