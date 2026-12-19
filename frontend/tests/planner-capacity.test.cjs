const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../src/js/planner.js'), 'utf8');

function capacity(shape, points, layout, spacing) {
    const context = vm.createContext({
        document: { querySelectorAll: () => [], querySelector: () => null, getElementById: () => null,
            documentElement: { lang: 'uk' } },
        window: {}, shape, points, layout, spacing,
    });
    vm.runInContext(source, context, { timeout: 500 });
    return vm.runInContext('placementCapacity(shape, points, layout, spacing)', context, { timeout: 500 });
}

test('invalid tiny or negative spacing cannot freeze narrow placement preview', () => {
    const points = [[0, 0], [0.01, 100]];
    assert.equal(capacity('rectangle', points, 'area', [1, 1e-20]), null);
    assert.equal(capacity('rectangle', points, 'area', [1, -1]), null);
    assert.equal(capacity('rectangle', points, 'area', [1, 0.01]), 0);
});

test('grid preview keeps the server half-spacing rule', () => {
    const lShape = [[0, 0], [8, 0], [8, 2], [2, 2], [2, 4], [0, 4]];
    assert.equal(capacity('polygon', lShape, 'rows', [0.5, 1]), 40);
    assert.equal(capacity('rectangle', [[0, 0], [100, 100]], 'area', [0.01, 0.01]), null);
    assert.equal(capacity('point', [[4, 4]], 'single', [0, 0]), 1);
});
