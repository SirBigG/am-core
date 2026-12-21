const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../src/js/planner.js'), 'utf8');

// Execute the real browser event handlers with a minimal rectangular map
// and inspect the same persisted viewport used when returning to the map.
function mapHarness({ stage = true, pixelRatio = 1 } = {}) {
    const subscriptions = {};
    const mapSubscriptions = {};
    const attributes = new Set();
    const selected = [];
    const storage = new Map();
    const bounds = { left: 30, top: 60, width: 402, height: 302 };
    const zones = [
        { id: 1, shape: 'rectangle', points: [[35, 35], [45, 45]], kind: 'zone' },
        { id: 2, shape: 'rectangle', points: [[55, 55], [65, 65]], kind: 'zone' },
    ];
    const scene = { width: 100, height: 100, zones, placements: [] };
    const drawingContext = {
        scale() {}, fillRect() {}, strokeRect() {}, fill() {}, stroke() {},
        setLineDash() {}, save() {}, restore() {}, resetTransform() {},
        isPointInPath(item, x, y) {
            return x >= item.x && y >= item.y && x <= item.x + item.width && y <= item.y + item.height;
        },
    };
    const canvas = {
        clientLeft: 1, clientTop: 1, clientWidth: 400, clientHeight: 300,
        getContext: () => drawingContext,
        getBoundingClientRect: () => bounds,
        closest: () => stage,
        setPointerCapture() {},
        addEventListener(type, handler) { subscriptions[type] = handler; },
    };
    const scale = {};
    const map = {
        dataset: { mapKey: 'fixture' },
        querySelector(selector) {
            if (selector === 'canvas') return canvas;
            if (selector === '[data-map-scale]') return scale;
            return null;
        },
        toggleAttribute(name, state) {
            if (state) attributes.add(name);
            else attributes.delete(name);
        },
        addEventListener(type, handler) { mapSubscriptions[type] = handler; },
    };
    const document = {
        querySelectorAll: () => [],
        getElementById: (id) => id === 'planner-map-data' ? { textContent: JSON.stringify(scene) } : null,
        querySelector(selector) {
            if (selector === '[data-planner-map]') return map;
            const zoneId = selector.match(/^\[data-planner-zone="(\d+)"\]$/);
            if (zoneId) return { click: () => selected.push(Number(zoneId[1])) };
            return null;
        },
        documentElement: { lang: 'uk' },
    };
    const window = {
        devicePixelRatio: pixelRatio,
        sessionStorage: {
            getItem: key => storage.get(key) || null,
            setItem: (key, value) => storage.set(key, value),
        },
        addEventListener() {},
    };
    class RectanglePath {
        rect(x, y, width, height) { Object.assign(this, { x, y, width, height }); }
    }
    const context = vm.createContext({
        document, window,
        Path2D: RectanglePath,
        ResizeObserver: class { observe() {} },
        matchMedia: () => ({ addEventListener() {} }),
    });
    vm.runInContext(source, context);

    function view() {
        return JSON.parse(storage.get('agromega.planner.viewport.fixture'));
    }
    function control(action) {
        mapSubscriptions.click({ target: { dataset: { mapChange: action } } });
    }
    function pointer(type, x, y, id = 1, pointerType = 'mouse') {
        subscriptions[type]({
            type, pointerId: id, pointerType, isPrimary: id === 1,
            button: 0, clientX: x, clientY: y,
        });
    }
    function project(x, y) {
        const current = view();
        const factor = Math.min((canvas.clientWidth - 32) / scene.width, (canvas.clientHeight - 32) / scene.height) * current.zoom;
        return [
            bounds.left + canvas.clientLeft + canvas.clientWidth / 2 + (x - current.x) * factor,
            bounds.top + canvas.clientTop + canvas.clientHeight / 2 + (y - current.y) * factor,
        ];
    }
    return { selected, attributes, control, view, pointer, project };
}

for (const pointerType of ['mouse', 'touch']) {
    test(`${pointerType} drag pans the zoomed map in both axes without selecting a zone; tap still selects`, () => {
        const map = mapHarness({ pixelRatio: 2 });
        map.control('in');
        map.control('in');
        const initial = map.view();
        const [x, y] = map.project(40, 40);
        map.pointer('pointerdown', x, y, 1, pointerType);
        map.pointer('pointermove', x + 24, y + 18, 1, pointerType);
        map.pointer('pointerup', x + 24, y + 18, 1, pointerType);
        const moved = map.view();
        assert.ok(moved.x < initial.x && moved.y < initial.y);
        assert.equal(moved.zoom, initial.zoom);
        assert.deepEqual(map.selected, []);

        map.pointer('pointerdown', x + 24, y + 18, 1, pointerType);
        map.pointer('pointermove', x, y, 1, pointerType);
        map.pointer('pointerup', x, y, 1, pointerType);
        assert.deepEqual(map.view(), initial);
        assert.deepEqual(map.selected, []);

        const [tapX, tapY] = map.project(60, 60);
        map.pointer('pointerdown', tapX, tapY, 1, pointerType);
        map.pointer('pointerup', tapX, tapY, 1, pointerType);
        assert.deepEqual(map.selected, [2]);
    });
}

test('a zoomed standalone map permits vertical touch panning and reset restores page-scroll mode', () => {
    const map = mapHarness({ stage: false });
    map.control('in');
    assert.ok(map.attributes.has('data-map-zoomed'));
    const initial = map.view();
    const [x, y] = map.project(40, 40);
    map.pointer('pointerdown', x, y, 1, 'touch');
    // The final pointer can reach a different position without a pointermove.
    map.pointer('pointerup', x, y + 30, 1, 'touch');
    assert.ok(map.view().y < initial.y);
    assert.deepEqual(map.selected, []);
    map.control('reset');
    assert.deepEqual(map.view(), { zoom: 1, x: 50, y: 50 });
    assert.ok(!map.attributes.has('data-map-zoomed'));
});

test('one finger can continue panning after a pinch without a false selection', () => {
    const map = mapHarness();
    map.control('reset');
    const [x, y] = map.project(40, 40);
    map.pointer('pointerdown', x, y, 1, 'touch');
    map.pointer('pointerdown', x + 20, y, 2, 'touch');
    map.pointer('pointermove', x + 65, y, 2, 'touch');
    map.pointer('pointerup', x + 65, y, 2, 'touch');
    const pinched = map.view();
    assert.ok(pinched.zoom > 1);
    map.pointer('pointermove', x + 12, y + 16, 1, 'touch');
    map.pointer('pointerup', x + 12, y + 16, 1, 'touch');
    assert.ok(map.view().x < pinched.x && map.view().y < pinched.y);
    assert.deepEqual(map.selected, []);
});
