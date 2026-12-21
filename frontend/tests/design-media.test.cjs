const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../src/js/design-system.js'), 'utf8');

function imageWithFallback(fallback, complete = false) {
    const attributes = new Map();
    const handlers = new Map();
    const media = {
        querySelector(selector) {
            assert.equal(selector, '.ag-media__fallback');
            return {textContent: fallback};
        },
        setAttribute(name, value) { attributes.set(name, value); },
        removeAttribute(name) { attributes.delete(name); }
    };
    const image = {
        alt: 'Offer', hidden: false, complete, naturalWidth: 0,
        closest(selector) { return selector === '.ag-media' ? media : null; },
        matches(selector) { return selector === 'img[data-ag-image]'; },
        addEventListener(event, handler) { handlers.set(event, handler); }
    };
    const document = {querySelectorAll: () => [image], addEventListener() {}};
    vm.runInNewContext(source, {document, window: {}});
    return {image, attributes, handlers};
}

test('broken preview uses localized fallback text as accessible name, then clears it on a successful load', () => {
    for (const fallback of ['Photo failed to load', 'No se pudo cargar la foto']) {
        const {image, attributes, handlers} = imageWithFallback(fallback);
        handlers.get('error')();
        assert.equal(image.hidden, true);
        assert.equal(attributes.get('role'), 'img');
        assert.equal(attributes.get('aria-label'), `Offer. ${fallback}`);
        handlers.get('load')();
        assert.equal(image.hidden, false);
        assert.equal(attributes.has('role'), false);
        assert.equal(attributes.has('aria-label'), false);
    }
});

test('already-failed preview receives the same localized fallback during initialization', () => {
    const {image, attributes} = imageWithFallback('Фото не завантажилося', true);
    assert.equal(image.hidden, true);
    assert.equal(attributes.get('aria-label'), 'Offer. Фото не завантажилося');
});
