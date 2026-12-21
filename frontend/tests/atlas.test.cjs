const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../src/js/atlas.js'), 'utf8');

const flush = () => new Promise(resolve => setImmediate(resolve));
function deferred() {
    let resolve;
    const promise = new Promise(fn => { resolve = fn; });
    return {promise, resolve};
}

async function setup({mobile = false} = {}) {
    const nodes = new Map();
    const calls = [];
    let mapDelay;
    let countryStatus = 200;
    let reloads = 0;
    const document = {documentElement: {lang: 'en'}, activeElement: null};
    class Node {
        constructor(tag = 'div') {
            this.tag = tag;
            this.children = [];
            this.attributes = {};
            this.dataset = {};
            this.handlers = {};
            this.hidden = false;
            this.style = {};
            this.textContent = '';
            this.value = '';
            this.classes = new Set();
            this.classList = {
                add: name => this.classes.add(name),
                toggle: (name, state) => state ? this.classes.add(name) : this.classes.delete(name),
                remove: name => this.classes.delete(name)
            };
        }
        get options() { return this.children; }
        append(...nodes) { this.children.push(...nodes); }
        prepend(...nodes) { this.children.unshift(...nodes); }
        add(node) { this.append(node); }
        replaceChildren(...nodes) { this.children = nodes; this.value = ''; }
        addEventListener(event, handler) { this.handlers[event] = handler; }
        setAttribute(name, val) { this.attributes[name] = String(val); if (name === 'class') this.classes = new Set(val.split(' ')); }
        querySelector(tag) { return this.children.find(node => node.tag === tag); }
        querySelectorAll() { return []; }
        getBoundingClientRect() { return {width: 1000}; }
        focus() { document.activeElement = this; }
        contains(node) { return [...nodes.values()].includes(node); }
        fire(name, evt = {}) { return this.handlers[name]?.(evt); }
    }
    const option = (text, value) => ({textContent: text, value, disabled: false, remove() {}});
    function element(key) {
        if (!nodes.has(key)) nodes.set(key, new Node());
        return nodes.get(key);
    }
    const root = element('root');
    root.querySelector = selector => element(selector.match(/data-atlas-([-\w]+)/)[1]);
    root.dataset = {
        releaseId: 'v1', configUrl: '/config', geometryUrl: '/geometry', mapUrl: '/map',
        countryUrl: '/country/TERRITORY', reload: 'reload release', reloadAction: 'reload',
        retryAction: 'retry', loading: 'loading', missing: 'missing', na: 'Unsupported indicator', countryPlaceholder: 'country',
        groupReset: 'group reset', coverageLabel: 'coverage', leaders: 'leaders',
        error: 'failed', hectares: 'ha', tonnes: 't', from: 'of'
    };
    element('group').children = [option('All', 'all'), option('Cereals', 'cereals'), option('Fruit', 'fruits')];
    element('group').value = 'all';
    element('crop').children = [option('Leaders', '')];
    element('metric').children = [option('Area', 'area'), option('Production', 'production')];
    element('metric').value = 'area';
    element('filter-summary').textContent = 'Filters';
    document.querySelector = () => root;
    document.createElement = tag => new Node(tag);
    document.createElementNS = (_, tag) => new Node(tag);
    const config = {
        release: 'v1', geometry_version: 'g1', period_kind: 'calendar', first_year: 2005, last_year: 2024, base_year: 2024,
        crops: [{code: 'wheat', name: 'Wheat', group: 'cereals'}, {code: 'barley', name: 'Barley', group: 'cereals'},
            {code: 'fresh_apples', name: 'Apple', group: 'fruits'}]
    };
    const territories = [
        {id: 'NZL', name: 'New Zealand', leaders: ['wheat'], state: 'complete', value: '1', known: 1, expected: 1},
        {id: 'RUS', name: 'Russia', leaders: ['wheat'], state: 'complete', value: '2', known: 1, expected: 1, editorial: true}
    ];
    // One leader label is deliberately outside its polygon. Marker must target its own ID.
    const geometry = {version: 'g1', features: [
        {id: 'NZL', name: 'New Zealand', names: {en: 'New Zealand'}, label: [700, 300], path: 'M100,100 120,100 120,120Z'},
        {id: 'RUS', name: 'Russia', names: {en: 'Russia'}, label: [500, 300], path: 'M700,300 720,300 720,320Z'}
    ]};
    function data(query) {
        const coverage = query.get('group') === 'fruits' && query.get('metric') === 'area' ?
            {state: 'not_applicable', known: 0, expected: 0} : {state: 'applicable', known: 2, expected: 2};
        return {...Object.fromEntries(query), unit: 'ha', scale: ['10'], territories,
            coverage, year_label: query.get('year')};
    }
    vm.runInNewContext(source, {
        document,
        window: {location: {href: 'http://localhost/atlas/', reload() { reloads += 1; }},
            matchMedia: () => ({matches: mobile, addEventListener() {}})},
        URL, Intl, Number, Option: function(text, value) { return option(text, value); },
        ResizeObserver: class {observe() {}}, requestAnimationFrame(fn) {fn(); return 1;}, cancelAnimationFrame() {},
        fetch: async url => {
            calls.push(url);
            const query = url.searchParams;
            let response;
            if (url.pathname === '/config') response = config;
            if (url.pathname === '/geometry') response = geometry;
            if (url.pathname === '/map') {
                if (mapDelay) { const delay = mapDelay; mapDelay = undefined; await delay.promise; }
                response = data(query);
            }
            if (url.pathname.startsWith('/country/')) {
                if (countryStatus !== 200) return {status: countryStatus, ok: false};
                response = {...data(query), ...territories.find(row => row.id === url.pathname.split('/').pop()),
                    positions: [], history_crop: query.get('history_crop') || 'wheat', history: [],
                    history_change: null, source: {methodology: {en: 'source methodology'}}};
            }
            return {status: 200, ok: true, json: async () => response};
        }
    });
    await flush();
    return {element, calls, holdMap() {mapDelay = deferred(); return mapDelay;},
        countryStatus(code) {countryStatus = code;}, reloads: () => reloads,
        mapCalls: () => calls.filter(url => url.pathname === '/map'),
        countryCalls: () => calls.filter(url => url.pathname.startsWith('/country/'))};
}

test('configuration and geometry are pinned, marker binds exact country and Russia has no marker', async () => {
    const page = await setup();
    assert.equal(page.calls.find(url => url.pathname === '/config').searchParams.get('release'), 'v1');
    assert.equal(page.calls.find(url => url.pathname === '/geometry').searchParams.get('release'), 'v1');
    const markers = page.element('markers').children;
    assert.deepEqual(markers.map(marker => marker.dataset.country), ['NZL']);
    markers[0].fire('click');
    await flush();
    assert.equal(page.countryCalls().at(-1).pathname, '/country/NZL');
});

test('delayed map retains applied country context while slider input is staged', async () => {
    const page = await setup();
    page.element('country').value = 'NZL';
    page.element('country').fire('change');
    await flush();
    const wait = page.holdMap();
    page.element('year').value = '2020';
    page.element('year').fire('change');
    assert.equal(page.element('year-range').attributes['aria-valuetext'], '2020');
    page.element('year-range').value = '2010';
    page.element('year-range').fire('input');
    wait.resolve();
    await flush();
    assert.equal(page.countryCalls().at(-1).searchParams.get('year'), '2020');
    assert.equal(page.element('range-year').textContent, '2010');
    page.element('year-range').fire('change');
    await flush();
    assert.equal(page.mapCalls().at(-1).searchParams.get('year'), '2010');
    assert.equal(page.countryCalls().at(-1).searchParams.get('year'), '2010');
});

test('mobile draft applies or cancels dependent filters as one context', async () => {
    const page = await setup({mobile: true});
    page.element('group').value = 'fruits';
    page.element('group').fire('change');
    page.element('crop').value = 'fresh_apples';
    page.element('crop').fire('change');
    assert.equal(page.mapCalls().length, 1);
    page.element('cancel').fire('click');
    assert.equal(page.element('group').value, 'all');
    assert.equal(page.element('crop').value, '');
    assert.equal(page.mapCalls().length, 1);
    page.element('group').value = 'fruits';
    page.element('group').fire('change');
    page.element('crop').value = 'fresh_apples';
    page.element('crop').fire('change');
    page.element('metric').value = 'production';
    page.element('metric').fire('change');
    page.element('apply').fire('click');
    await flush();
    assert.equal(page.mapCalls().length, 2);
    const query = page.mapCalls().at(-1).searchParams;
    assert.equal(query.get('group'), 'fruits');
    assert.equal(query.get('crop'), 'fresh_apples');
    assert.equal(query.get('metric'), 'production');
});

test('local country error preserves the map; stale country response invalidates it and reloads', async () => {
    const page = await setup();
    page.countryStatus(500);
    page.element('country').value = 'NZL';
    page.element('country').fire('change');
    await flush();
    assert.equal(page.element('layout').hidden, false);
    assert.equal(page.element('country-retry').hidden, false);
    page.countryStatus(409);
    page.element('country-retry').fire('click');
    await flush();
    assert.equal(page.element('layout').hidden, true);
    assert.equal(page.element('retry').textContent, 'reload');
    page.element('retry').fire('click');
    assert.equal(page.reloads(), 1);
    assert.equal(page.mapCalls().length, 1);
});

test('empty country search has an announced no-results state', async () => {
    const page = await setup();
    page.element('search').value = 'not a country';
    page.element('search').fire('input');
    assert.equal(page.element('country').disabled, true);
    assert.equal(page.element('no-results').hidden, false);
});

test('unsupported group/metric has no misleading geographic fraction', async () => {
    const page = await setup();
    assert.equal(page.element('coverage-note').hidden, false);
    page.element('group').value = 'fruits';
    page.element('group').fire('change');
    await flush();
    assert.equal(page.element('coverage').textContent, 'Unsupported indicator');
    assert.equal(page.element('coverage-note').hidden, true);
    page.element('metric').value = 'production';
    page.element('metric').fire('change');
    await flush();
    assert.equal(page.element('coverage').textContent, 'coverage: 2 of 2');
    assert.equal(page.element('coverage-note').hidden, false);
});
