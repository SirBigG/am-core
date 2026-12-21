const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../src/js/gallery.js'), 'utf8')
    .replace(/^import .*;\n/, '');

function setup() {
    let gallery;
    class SmartPhoto {
        constructor() { gallery = this; this.data = {}; this.events = new Map(); }
        _initPhoto() { this.data.hide = false; }
        hidePhoto() {
            this.hideCalls = (this.hideCalls || 0) + 1;
            this.data.hide = true;
        }
        async _loadItem(item) { item.loaded = Boolean(item.available); }
        addAppearEffect() { this.healthyAppearEffect = true; }
        async _doHideEffect(direction) { this.healthyHideDirection = direction; }
        _getElementByQuery() { return this.currentImage; }
        addTemplate(id, template) { this.template = template; }
        on(event, handler) { this.events.set(event, handler); }
    }
    const trigger = {
        getAttribute: () => 'Imagen · Oferta',
        querySelector: () => ({textContent: 'No se pudo cargar la imagen'}),
        addEventListener(event, handler) { this[event] = handler; }
    };
    vm.runInNewContext(source, {
        require: () => SmartPhoto,
        document: {querySelector: () => trigger},
        window: {addEventListener(event, callback) { callback(); }}
    });
    gallery.trigger = trigger;
    return gallery;
}

test('failed load reaches terminal fallback and closes without an image; good slide retains SmartPhoto behavior', async () => {
    const gallery = setup();
    const failed = {loaded: false, available: false};
    await gallery._loadItem(failed);
    assert.equal(failed.loaded, true);
    assert.equal(failed.failed, true);
    gallery.addAppearEffect({}, failed);
    assert.equal(gallery.data.appear, true);
    await gallery._doHideEffect('bottom');
    assert.equal(gallery.healthyHideDirection, undefined);

    const healthy = {loaded: false, available: true};
    await gallery._loadItem(healthy);
    assert.equal(healthy.loaded, true);
    assert.equal(healthy.failed, undefined);
    gallery.currentImage = {};
    gallery.addAppearEffect({querySelector: () => ({offsetWidth: 100})}, healthy);
    assert.equal(gallery.healthyAppearEffect, true);
    await gallery._doHideEffect('top');
    assert.equal(gallery.healthyHideDirection, 'top');
});

test('advert gallery adds localized system fallback only for failed slides', () => {
    const gallery = setup();
    gallery.addTemplate('gallery', '<div role="dialog"><!-- BEGIN processed:exist -->normal image<!-- END processed:exist --></div>');
    assert.match(gallery.template, /<!-- BEGIN failed:exist -->[\s\S]*class="ag-media__fallback" role="status">No se pudo cargar la imagen/);
    assert.match(gallery.template, /<!-- BEGIN processed:exist --><!-- BEGIN failed:empty -->normal image<!-- END failed:empty --><!-- END processed:exist -->/);
    assert.match(gallery.template, /aria-modal="true" aria-label="Imagen · Oferta"/);
});

test('closing a gallery prevents late initialization until an intentional reopen', () => {
    const gallery = setup();
    gallery._initPhoto(); // Initial hash-driven open has no explicit click guard yet.
    assert.equal(gallery.data.hide, false);

    gallery.hidePhoto();
    gallery._initPhoto(); // Simulate a delayed slide/neighbor callback after close.
    gallery.hidePhoto(); // Duplicate dismissal must not repeat the vendor operation.
    assert.equal(gallery.hideCalls, 1);
    assert.equal(gallery.data.hide, true);

    const firstClick = {preventDefault() { this.prevented = true; }, stopImmediatePropagation() { this.stopped = true; }};
    gallery.trigger.click(firstClick);
    assert.equal(firstClick.prevented, undefined);
    const repeatedClick = {preventDefault() { this.prevented = true; }, stopImmediatePropagation() { this.stopped = true; }};
    gallery.trigger.click(repeatedClick);
    assert.equal(repeatedClick.prevented, true);
    assert.equal(repeatedClick.stopped, true);

    gallery._initPhoto();
    assert.equal(gallery.data.hide, false);
    gallery.hidePhoto();
    gallery.events.get('close')();
    assert.equal(gallery.hideCalls, 2);
    assert.equal(gallery.data.hide, true);
    gallery.trigger.click(firstClick);
    gallery._initPhoto();
    assert.equal(gallery.data.hide, false);
});
