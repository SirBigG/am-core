(() => {
    const root = document.querySelector('[data-atlas]');
    if (!root) return;
    const q = key => root.querySelector('[data-atlas-' + key + ']');
    const controls = {
        group: q('group'), crop: q('crop'), metric: q('metric'), year: q('year'),
        country: q('country'), search: q('search'), range: q('year-range')
    };
    const status = q('status');
    const svg = q('svg');
    const paths = new Map();
    const features = new Map();
    const cropNames = new Map();
    const cropSymbols = {
        wheat: '🌾', barley: '🌾', maize: '🌽', rye: '🌾', oats: '🌾', millet: '🌾', sorghum: '🌾',
        peanut: '🥜', soybean: '🫘', sunflower_seed: '🌻', rapeseed: '🌼', fresh_apples: '🍎',
        fresh_table_grapes: '🍇', fresh_pears: '🍐', fresh_cherries: '🍒'
    };
    const number = new Intl.NumberFormat(document.documentElement.lang || 'uk', { maximumFractionDigits: 3 });
    const axisNumber = new Intl.NumberFormat(document.documentElement.lang || 'uk', {
        notation: 'compact', maximumFractionDigits: 1
    });
    const ns = 'http://www.w3.org/2000/svg';
    const groupLabels = new Map(Array.from(controls.group.options, item => [item.value, item.textContent]));
    const metricLabels = new Map(Array.from(controls.metric.options, item => [item.value, item.textContent]));
    const leaderLabel = controls.crop.options[0].textContent;
    const filterLabel = q('filter-summary').textContent;
    const mobile = window.matchMedia('(max-width: 780px)');
    let configuration;
    let initialized = false;
    let appliedContext;
    let renderedContext;
    let renderedMap;
    let reloadNeeded = false;
    let countryRetry;
    let historyChoice = '';
    let markerFrame;
    let rows = new Map();
    let selection = '';
    let requestId = 0;
    let countryRequest = 0;
    let scale = 1;
    let box = [0, 0, 1000, 500];
    let drag = null;
    let wasDragged = false;

    const label = key => root.dataset[key] || key;
    const unitLabel = unit => unit === 'ha' ? label('hectares') : label('tonnes');
    const value = (raw, unit) => raw === null || raw === undefined ?
        label('missing') : number.format(Number(raw)) + ' ' + unitLabel(unit);
    const option = (raw, text) => new Option(text, raw);
    const stateLabel = state => label({ not_applicable: 'na' }[state] || state);
    const yearLabel = year => configuration.period_kind === 'marketing' ?
        year + '/' + String((Number(year) + 1) % 100).padStart(2, '0') : String(year);
    const featureName = feature => feature.names[document.documentElement.lang] || feature.names.uk || feature.name;

    async function fetchJSON(url, params) {
        const address = new URL(url, window.location.href);
        if (params) Object.entries(params).forEach(([key, val]) => address.searchParams.set(key, val));
        const response = await fetch(address, { headers: { Accept: 'application/json' } });
        if (response.status === 409 || response.status === 503) throw new Error('release_changed');
        if (!response.ok) throw new Error('request_failed');
        return response.json();
    }

    function setStatus(message, failed = false) {
        status.hidden = !message;
        status.textContent = message || '';
        status.classList.toggle('ag-notice--error', failed);
        status.classList.toggle('ag-notice--info', !failed);
        q('retry').hidden = !failed;
        q('retry').textContent = label(reloadNeeded ? 'reloadAction' : 'retryAction');
    }

    function setFilterDisabled(disabled) {
        [controls.group, controls.crop, controls.metric, controls.year, controls.range, q('apply'), q('cancel'), q('reset-filters')]
            .forEach(element => { element.disabled = disabled; });
    }

    function invalidateRelease() {
        reloadNeeded = true;
        requestId += 1;
        countryRequest += 1;
        renderedContext = null;
        renderedMap = null;
        const focusWasInside = root.contains(document.activeElement);
        q('layout').hidden = true;
        q('layout').setAttribute('aria-busy', 'false');
        q('detail').hidden = true;
        setFilterDisabled(true);
        setStatus(label('reload'), true);
        if (focusWasInside) q('retry').focus();
    }

    function reportError(error) {
        if (error.message === 'release_changed') invalidateRelease();
        else setStatus(label('error'), true);
    }

    function controlContext() {
        return {
            release: root.dataset.releaseId, group: controls.group.value, crop: controls.crop.value,
            metric: controls.metric.value, year: controls.year.value
        };
    }

    function updateCrops(previous = controls.crop.value, explain = true) {
        const matching = configuration.crops.filter(crop => controls.group.value === 'all' || crop.group === controls.group.value);
        controls.crop.replaceChildren(option('', leaderLabel), ...matching.map(crop => option(crop.code, crop.name)));
        controls.crop.value = matching.some(crop => crop.code === previous) ? previous : '';
        q('filter-message').hidden = !explain || !previous || Boolean(controls.crop.value);
        q('filter-message').textContent = q('filter-message').hidden ? '' : label('groupReset');
    }

    function updateRange(year) {
        controls.range.value = year;
        controls.range.setAttribute('aria-valuetext', yearLabel(year));
        q('range-year').textContent = yearLabel(year);
    }

    function syncControls(context) {
        controls.group.value = context.group;
        updateCrops(context.crop, false);
        controls.metric.value = context.metric;
        controls.year.value = context.year;
        updateRange(context.year);
    }

    function contextDescription(context) {
        const crop = context.crop ? cropNames.get(context.crop) : label('leaders');
        return [crop, groupLabels.get(context.group), metricLabels.get(context.metric), yearLabel(context.year)].join(' · ');
    }

    function commit(context) {
        if (reloadNeeded) return;
        appliedContext = { ...context };
        q('filter-summary').textContent = filterLabel + ' · ' + contextDescription(appliedContext);
        refresh();
    }

    function renderGeometry(geometry) {
        if (geometry.version !== configuration.geometry_version) throw new Error('release_changed');
        geometry.features.forEach(feature => {
            features.set(feature.id, feature);
            const path = document.createElementNS(ns, 'path');
            path.setAttribute('d', feature.path);
            path.setAttribute('fill-rule', 'evenodd');
            path.classList.add('atlas-territory');
            path.dataset.country = feature.id;
            const title = document.createElementNS(ns, 'title');
            title.textContent = featureName(feature);
            path.append(title);
            path.addEventListener('click', () => { if (!wasDragged) selectCountry(feature.id, true); });
            paths.set(feature.id, path);
            q('paths').append(path);
        });
    }

    function populateCountries() {
        const needle = controls.search.value.toLocaleLowerCase().trim();
        const entries = Array.from(rows.values()).sort((a, b) => a.name.localeCompare(b.name));
        const matching = entries.filter(row => {
            const feature = features.get(row.id);
            const names = [row.name, row.id, feature?.name, ...Object.values(feature?.names || {})];
            return names.some(name => String(name || '').toLocaleLowerCase().includes(needle));
        });
        const placeholder = option('', label('countryPlaceholder'));
        placeholder.disabled = true;
        controls.country.replaceChildren(placeholder, ...matching.map(row => option(row.id, row.name)));
        controls.country.value = matching.some(row => row.id === selection) ? selection : '';
        controls.country.disabled = !matching.length;
        q('no-results').hidden = Boolean(matching.length);
    }

    function swatch(legend, css, text) {
        const item = document.createElement('span');
        item.className = 'atlas-legend-item';
        const square = document.createElement('span');
        square.className = 'atlas-swatch ' + css;
        square.setAttribute('aria-hidden', 'true');
        const caption = document.createElement('span');
        caption.textContent = text;
        item.append(square, caption);
        legend.append(item);
    }

    function renderLegend(data) {
        const legend = q('legend');
        legend.replaceChildren();
        if (data.crop) {
            data.scale.forEach((upper, index) => {
                const lower = index ? number.format(Number(data.scale[index - 1])) : '0';
                swatch(legend, 'atlas-class-' + (index + 1),
                    lower + ' < … ≤ ' + number.format(Number(upper)) + ' ' + unitLabel(data.unit));
            });
        } else {
            const winners = new Set(data.territories.flatMap(row => row.leaders || []));
            configuration.crops.filter(crop => winners.has(crop.code)).forEach(crop => {
                const index = configuration.crops.indexOf(crop) % 15 + 1;
                swatch(legend, 'atlas-crop-' + index, (cropSymbols[crop.code] || '') + ' ' + crop.name);
            });
            swatch(legend, 'atlas-state-partial', label('partial'));
            swatch(legend, 'atlas-state-tie', label('leaderTie'));
        }
        swatch(legend, 'atlas-state-zero', label('zero'));
        swatch(legend, 'atlas-state-missing', label('missing'));
        swatch(legend, 'atlas-state-not_applicable', label('na'));
        swatch(legend, 'atlas-state-editorial', label('russia'));
    }

    function renderMap(data) {
        renderedMap = data;
        rows = new Map(data.territories.map(row => [row.id, row]));
        q('markers').replaceChildren();
        paths.forEach((path, id) => {
            const row = rows.get(id);
            const country = features.get(id);
            path.setAttribute('class', 'atlas-territory');
            if (!row) {
                path.classList.add('atlas-state-missing');
                if (id === 'RUS') path.classList.add('atlas-state-editorial');
                path.querySelector('title').textContent = featureName(country) + ' · ' + label('missing')
                    + (id === 'RUS' ? ' · ' + label('russia') : '');
                return;
            }
            const color = data.crop ? (row.class ? 'atlas-class-' + row.class : '') :
                (row.leaders?.length === 1 ?
                    'atlas-crop-' + (configuration.crops.findIndex(crop => crop.code === row.leaders[0]) % 15 + 1) : '');
            path.classList.add('atlas-state-' + row.state);
            if (row.editorial) path.classList.add('atlas-state-editorial');
            else if (color) path.classList.add(color);
            else if (!data.crop && row.leaders?.length > 1) path.classList.add('atlas-state-tie');
            if (id === selection) path.classList.add('atlas-selected');
            const leaders = (row.leaders || []).map(code => cropNames.get(code)).join(', ');
            const tooltip = [row.name, stateLabel(row.state)];
            if (leaders) tooltip.push(leaders);
            tooltip.push(value(row.value, data.unit), row.known + ' ' + label('from') + ' ' + row.expected);
            if (row.editorial) tooltip.push(label('russia'));
            path.querySelector('title').textContent = tooltip.join(' · ');
        });
        q('map-title').textContent = contextDescription(data) + ' · ' + unitLabel(data.unit);
        const applicable = data.coverage.state !== 'not_applicable';
        q('coverage').textContent = applicable ?
            label('coverageLabel') + ': ' + data.coverage.known + ' ' + label('from') + ' ' + data.coverage.expected : label('na');
        q('coverage-note').hidden = !applicable;
        renderLegend(data);
        populateCountries();
    }

    function updateMarkers() {
        const markers = q('markers');
        markers.replaceChildren();
        if (!renderedMap || renderedMap.crop || reloadNeeded) return;
        const width = svg.getBoundingClientRect().width;
        if (!width) return;
        const ratio = width / box[2];
        const occupied = [];
        const candidates = Array.from(rows.values())
            .filter(row => !row.editorial && row.leaders?.length && features.get(row.id)?.label);
        candidates.sort((a, b) => Number(b.id === selection) - Number(a.id === selection) || a.id.localeCompare(b.id));
        for (const row of candidates) {
            const [x, y] = features.get(row.id).label;
            const screenX = (x - box[0]) * ratio;
            const screenY = (y - box[1]) * ratio;
            if (screenX < 0 || screenX > width || screenY < 0 || screenY > box[3] * ratio) continue;
            if (occupied.some(point => Math.abs(point.x - screenX) < 30 && Math.abs(point.y - screenY) < 20)) continue;
            occupied.push({ x: screenX, y: screenY });
            const marker = document.createElementNS(ns, 'text');
            marker.setAttribute('x', x);
            marker.setAttribute('y', y);
            marker.setAttribute('class', 'atlas-crop-marker');
            marker.style.fontSize = (14 / ratio) + 'px';
            marker.dataset.country = row.id;
            marker.setAttribute('text-anchor', 'middle');
            marker.textContent = row.leaders.length > 1 ? row.leaders.length + '+' : (cropSymbols[row.leaders[0]] || '●');
            const title = document.createElementNS(ns, 'title');
            title.textContent = paths.get(row.id).querySelector('title').textContent;
            marker.append(title);
            marker.addEventListener('click', () => { if (!wasDragged) selectCountry(row.id, true); });
            markers.append(marker);
        }
    }

    function scheduleMarkers() {
        if (markerFrame !== undefined) cancelAnimationFrame(markerFrame);
        markerFrame = requestAnimationFrame(() => { markerFrame = undefined; updateMarkers(); });
    }

    async function refresh() {
        const requested = appliedContext;
        if (!requested || reloadNeeded) return;
        const current = ++requestId;
        countryRequest += 1;
        renderedContext = null;
        renderedMap = null;
        setStatus(label('loading'));
        q('layout').setAttribute('aria-busy', 'true');
        q('layout').hidden = true;
        try {
            const data = await fetchJSON(root.dataset.mapUrl, requested);
            if (current !== requestId) return;
            renderedContext = requested;
            renderMap(data);
            q('layout').classList.toggle('atlas-layout--detail', Boolean(selection && rows.has(selection)));
            q('layout').hidden = false;
            q('layout').setAttribute('aria-busy', 'false');
            setStatus('');
            scheduleMarkers();
            if (selection && rows.has(selection)) await selectCountry(selection, false, historyChoice);
            else closeCountry(false);
        } catch (error) {
            if (error.message === 'release_changed') invalidateRelease();
            else if (current === requestId) {
                q('layout').setAttribute('aria-busy', 'false');
                reportError(error);
            }
        }
    }

    function addRow(table, first, second, note = '', detailUrl = '') {
        const row = document.createElement('tr');
        const name = document.createElement('th');
        name.scope = 'row';
        if (detailUrl) {
            const link = document.createElement('a');
            link.href = detailUrl;
            link.textContent = first;
            name.append(link);
        } else name.textContent = first;
        const amount = document.createElement('td');
        amount.textContent = second;
        if (note) {
            const extra = document.createElement('div');
            extra.className = 'ag-caption';
            extra.textContent = note;
            amount.append(extra);
        }
        row.append(name, amount);
        table.append(row);
        return row;
    }

    function renderChart(history, unit, selectedYear) {
        const chart = q('chart');
        chart.replaceChildren();
        const known = history.filter(item => item.value !== null);
        q('chart-viewport').hidden = !known.length;
        if (!known.length) return;
        const max = Math.max(1, ...known.map(item => Number(item.value)));
        const x = index => 90 + index * 375 / Math.max(1, history.length - 1);
        const y = raw => 210 - Number(raw) * 190 / max;
        function element(type, attributes, text = '') {
            const item = document.createElementNS(ns, type);
            Object.entries(attributes).forEach(([key, val]) => item.setAttribute(key, val));
            if (text) item.textContent = text;
            chart.append(item);
            return item;
        }
        [0, max / 2, max].forEach(tick => {
            element('line', { x1: 90, x2: 465, y1: y(tick), y2: y(tick), class: 'ag-price-chart__grid' });
            element('text', { x: 86, y: y(tick) + 4, 'text-anchor': 'end', class: 'ag-price-chart__axis' }, axisNumber.format(tick));
        });
        const selectedIndex = history.findIndex(item => String(item.year) === String(selectedYear));
        if (selectedIndex >= 0) {
            element('line', { x1: x(selectedIndex), x2: x(selectedIndex), y1: 20, y2: 210, class: 'atlas-chart-selected-year' });
        }
        let segment = [];
        const flush = () => {
            if (segment.length > 1) element('polyline', { points: segment.join(' '), class: 'ag-price-chart__low' });
            segment = [];
        };
        history.forEach((item, index) => {
            if (item.value === null) { flush(); return; }
            const px = x(index), py = y(item.value);
            segment.push(px + ',' + py);
            const dot = element('circle', {
                cx: px, cy: py, r: index === selectedIndex ? 5 : 3, class: 'ag-price-chart__point'
            });
            const title = document.createElementNS(ns, 'title');
            title.textContent = item.year_label + ': ' + value(item.value, unit);
            dot.append(title);
        });
        flush();
        if (history.length) {
            element('text', { x: 90, y: 233, class: 'ag-price-chart__axis' }, history[0].year_label);
            element('text', { x: 465, y: 233, class: 'ag-price-chart__axis', 'text-anchor': 'end' }, history[history.length - 1].year_label);
        }
        chart.setAttribute('aria-label', q('history-title').textContent);
    }

    function provenance(item) {
        const original = item.original_value;
        const unit = item.original_unit;
        const revision = item.metadata?.revision_year && item.metadata?.revision_month;
        return [item.flag,
            original !== null && original !== undefined && original !== '' && unit ?
                label('original') + ': ' + original + ' ' + unit : '',
            revision ? label('revised') + ': ' + item.metadata.revision_year + '-' + item.metadata.revision_month : ''
        ].filter(Boolean).join(' · ');
    }

    function countryStatus(message, failed = false) {
        const notice = q('country-status');
        notice.textContent = message || '';
        notice.hidden = !message;
        notice.classList.toggle('ag-notice--error', failed);
        notice.classList.toggle('ag-notice--info', !failed);
        q('country-retry').hidden = !failed;
    }

    function closeCountry(focus = true) {
        selection = '';
        historyChoice = '';
        countryRetry = undefined;
        countryRequest += 1;
        q('detail').hidden = true;
        q('layout').classList.remove('atlas-layout--detail');
        q('country-content').hidden = true;
        q('detail').setAttribute('aria-busy', 'false');
        q('empty').hidden = false;
        paths.forEach(path => path.classList.remove('atlas-selected'));
        controls.country.value = '';
        scheduleMarkers();
        if (focus) controls.search.focus();
    }

    async function selectCountry(id, moveFocus, historyCrop = '', historyOnly = false) {
        if (!rows.has(id) || !renderedContext || reloadNeeded) return;
        const requested = renderedContext;
        const allowed = configuration.crops.filter(crop => requested.group === 'all' || crop.group === requested.group);
        const historyOptions = requested.crop ? allowed.filter(crop => crop.code === requested.crop) : allowed;
        if (selection !== id) historyCrop = '';
        historyCrop = historyOptions.some(crop => crop.code === historyCrop) ? historyCrop : '';
        selection = id;
        historyChoice = historyCrop;
        countryRetry = () => selectCountry(id, false, historyCrop, historyOnly);
        const current = ++countryRequest;
        paths.forEach((path, key) => path.classList.toggle('atlas-selected', key === id));
        if (Array.from(controls.country.options).some(item => item.value === id)) controls.country.value = id;
        q('empty').hidden = true;
        q('detail').hidden = false;
        q('layout').classList.add('atlas-layout--detail');
        q('country-name').textContent = rows.get(id).name + ' · ' + yearLabel(requested.year);
        q('country-context').textContent = contextDescription(requested);
        if (historyOnly) q('history-content').hidden = true;
        else q('country-content').hidden = true;
        q('detail').setAttribute('aria-busy', 'true');
        countryStatus(label('loading'));
        scheduleMarkers();
        if (moveFocus) q('country-name').focus({ preventScroll: !mobile.matches });
        try {
            const data = await fetchJSON(root.dataset.countryUrl.replace('TERRITORY', encodeURIComponent(id)),
                { ...requested, history_crop: historyCrop });
            if (current !== countryRequest || renderedContext !== requested) return;
            q('country-name').textContent = data.name + ' · ' + data.year_label;
            q('country-context').textContent = contextDescription(requested) + ' · ' + unitLabel(data.unit);
            q('country-state').textContent = stateLabel(data.state) + ' · ' + data.known + ' ' + label('from') + ' ' + data.expected;
            q('editorial').hidden = !data.editorial;
            const ranking = q('ranking');
            ranking.replaceChildren();
            data.positions.forEach(item => addRow(ranking, item.rank + '. ' + item.name,
                value(item.value, data.unit), provenance(item), item.catalog_url));
            if (!data.positions.length) addRow(ranking, stateLabel(data.state), value(data.value, data.unit));
            q('tie-note').hidden = data.positions.length <= 5;
            q('tie-note').textContent = q('tie-note').hidden ? '' : label('tieNote');
            if (!historyOnly) q('history-crop').replaceChildren(...historyOptions.map(crop => option(crop.code, crop.name)));
            q('history-crop').value = data.history_crop;
            if (!data.history_crop) q('history-crop').selectedIndex = -1;
            q('history').replaceChildren();
            data.history.forEach(item => {
                const row = addRow(q('history'), item.year_label, value(item.value, data.unit), provenance(item));
                if (String(item.year) === String(requested.year)) row.setAttribute('aria-current', 'true');
            });
            q('history-title').textContent = data.history_crop ?
                [cropNames.get(data.history_crop), data.name, metricLabels.get(requested.metric), unitLabel(data.unit)].join(' · ') : '';
            q('history-none').hidden = data.history.some(item => item.value !== null);
            q('history-table').hidden = !data.history.length;
            renderChart(data.history, data.unit, requested.year);
            const change = data.history_change;
            const changeLine = q('history-change');
            changeLine.hidden = !change;
            if (change) {
                const percent = change.percent === null ? label('zeroBaseline') : number.format(Number(change.percent)) + '%';
                changeLine.textContent = label('changeLabel') + ' (' + change.from + ' → ' + change.to + '): ' +
                    (change.state === 'missing' ? label('changeMissing') : value(change.absolute, data.unit) + ' · ' + percent);
            }
            q('territory-note').textContent = data.territory_note || '';
            q('methodology').textContent = data.source.methodology[document.documentElement.lang] || data.source.methodology.uk || '';
            q('country-content').hidden = false;
            q('history-content').hidden = false;
            q('detail').setAttribute('aria-busy', 'false');
            countryStatus('');
        } catch (error) {
            if (error.message === 'release_changed') { invalidateRelease(); return; }
            if (current !== countryRequest || renderedContext !== requested) return;
            q('detail').setAttribute('aria-busy', 'false');
            countryStatus(label('error'), true);
        }
    }

    function updateBox() {
        box[0] = Math.max(0, Math.min(1000 - box[2], box[0]));
        box[1] = Math.max(0, Math.min(500 - box[3], box[1]));
        svg.setAttribute('viewBox', box.join(' '));
        scheduleMarkers();
    }

    function zoom(factor) {
        const next = Math.max(1, Math.min(8, scale * factor));
        const cx = box[0] + box[2] / 2, cy = box[1] + box[3] / 2;
        scale = next;
        box = [cx - 500 / scale, cy - 250 / scale, 1000 / scale, 500 / scale];
        updateBox();
    }
    function resetZoom() { scale = 1; box = [0, 0, 1000, 500]; updateBox(); }

    function bind() {
        function filterChange() {
            if (!mobile.matches) {
                updateRange(controls.year.value);
                commit(controlContext());
            }
        }
        controls.group.addEventListener('change', () => { updateCrops(); filterChange(); });
        [controls.crop, controls.metric, controls.year].forEach(input => input.addEventListener('change', filterChange));
        controls.range.addEventListener('input', () => {
            const year = controls.range.value;
            controls.range.setAttribute('aria-valuetext', yearLabel(year));
            q('range-year').textContent = yearLabel(year);
        });
        controls.range.addEventListener('change', () => {
            controls.year.value = controls.range.value;
            commit({ ...appliedContext, year: controls.range.value });
        });
        q('apply').addEventListener('click', () => {
            updateRange(controls.year.value);
            commit(controlContext());
            q('filter-disclosure').open = false;
            q('filter-summary').focus();
        });
        q('cancel').addEventListener('click', () => {
            syncControls(appliedContext);
            q('filter-disclosure').open = false;
            q('filter-summary').focus();
        });
        q('filter-disclosure').addEventListener('toggle', () => {
            if (mobile.matches && !q('filter-disclosure').open) {
                const draft = controlContext();
                if (Object.keys(appliedContext).some(key => draft[key] !== appliedContext[key])) syncControls(appliedContext);
            }
        });
        q('reset-filters').addEventListener('click', () => {
            syncControls({ group: 'all', crop: '', metric: 'area', year: String(configuration.base_year) });
            historyChoice = '';
            commit(controlContext());
        });
        controls.search.addEventListener('input', populateCountries);
        controls.country.addEventListener('change', () => selectCountry(controls.country.value, true));
        q('history-crop').addEventListener('change', () => selectCountry(selection, false, q('history-crop').value, true));
        q('close').addEventListener('click', () => closeCountry());
        q('country-retry').addEventListener('click', () => countryRetry?.());
        new ResizeObserver(scheduleMarkers).observe(svg);
        root.querySelectorAll('[data-atlas-zoom]').forEach(button => button.addEventListener('click', () => {
            if (button.dataset.atlasZoom === 'reset') resetZoom();
            else zoom(button.dataset.atlasZoom === 'in' ? 1.5 : 1 / 1.5);
        }));
        svg.addEventListener('pointerdown', event => {
            drag = { x: event.clientX, y: event.clientY, box: [...box], id: event.pointerId };
            wasDragged = false;
        });
        svg.addEventListener('pointermove', event => {
            if (!drag || drag.id !== event.pointerId) return;
            const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
            if (Math.abs(dx) + Math.abs(dy) < 5 && !wasDragged) return;
            if (!wasDragged) svg.setPointerCapture?.(event.pointerId);
            wasDragged = true;
            const ratio = box[2] / svg.getBoundingClientRect().width;
            box[0] = drag.box[0] - dx * ratio;
            box[1] = drag.box[1] - dy * ratio;
            updateBox();
        });
        ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(event => svg.addEventListener(event, () => { drag = null; }));
        svg.addEventListener('wheel', event => {
            event.preventDefault();
            zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15);
        }, { passive: false });
    }

    async function initialize() {
        setFilterDisabled(true);
        try {
            configuration = await fetchJSON(root.dataset.configUrl, { release: root.dataset.releaseId });
            if (configuration.release !== root.dataset.releaseId) throw new Error('release_changed');
            configuration.crops.forEach(crop => cropNames.set(crop.code, crop.name));
            Array.from(controls.group.options)
                .filter(item => item.value !== 'all' && !configuration.crops.some(crop => crop.group === item.value))
                .forEach(item => item.remove());
            for (let year = configuration.first_year; year <= configuration.last_year; year += 1) {
                controls.year.add(option(year, yearLabel(year)));
            }
            controls.year.value = configuration.base_year;
            Object.assign(controls.range, { min: configuration.first_year, max: configuration.last_year });
            updateRange(configuration.base_year);
            updateCrops();
            q('filter-disclosure').open = !mobile.matches;
            appliedContext = controlContext();
            mobile.addEventListener('change', event => {
                syncControls(appliedContext);
                q('filter-disclosure').open = !event.matches;
            });
            const geometry = await fetchJSON(root.dataset.geometryUrl, { release: root.dataset.releaseId });
            renderGeometry(geometry);
            bind();
            initialized = true;
            setFilterDisabled(false);
            commit(appliedContext);
        } catch (error) { reportError(error); }
    }
    q('retry').addEventListener('click', () => {
        if (!reloadNeeded && initialized) refresh();
        else window.location.reload();
    });
    initialize();
})();
