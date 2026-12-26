const beforeUnload = (event) => {
    event.preventDefault();
    event.returnValue = "";
};

document.querySelectorAll("form[data-planner-edit]").forEach((form) => {
    if (form.hasAttribute("data-planner-unsaved")) {
        window.addEventListener("beforeunload", beforeUnload);
        const invalid = form.querySelector('[aria-invalid="true"]:not([type="hidden"])');
        const recovery = document.querySelector("[data-zone-error-summary]");
        (invalid || recovery || form).focus();
    }
    form.addEventListener("input", () => {
        window.addEventListener("beforeunload", beforeUnload);
    });
    form.addEventListener("submit", () => {
        window.removeEventListener("beforeunload", beforeUnload);
    });
    if (form.querySelector("[data-creation-submission]")) {
        const submit = form.querySelector("button[type=submit]");
        let retryTimer;
        const enableSubmit = () => {
            clearTimeout(retryTimer);
            submit.disabled = false;
            submit.removeAttribute("aria-busy");
        };
        form.addEventListener("submit", (event) => {
            if (submit.disabled) {
                event.preventDefault();
                return;
            }
            if (event.defaultPrevented) return;
            submit.disabled = true;
            submit.setAttribute("aria-busy", "true");
            // If navigation stalls, retry the same durable intent from this page.
            retryTimer = setTimeout(enableSubmit, 15000);
        });
        window.addEventListener("pageshow", enableSubmit);
    }
});

function initializeFactFields(root) {
    root.querySelectorAll("[data-planner-fact-content] form").forEach((form) => {
        const kind = form.elements.namedItem("kind");
        const fields = form.querySelectorAll("[data-fact-kinds]");
        const update = () => fields.forEach((field) => {
            const visible = field.dataset.factKinds.split(" ").includes(kind.value);
            field.hidden = !visible;
            field.classList.toggle("d-none", !visible);
            field.querySelectorAll("input").forEach((input) => { input.disabled = !visible; });
        });
        kind.addEventListener("change", update);
        update();
    });
}

initializeFactFields(document);

const factDialog = document.querySelector("[data-planner-fact-dialog]");
if (factDialog && window.AgroMegaUI) {
    const body = factDialog.querySelector("[data-fact-body]");
    const heading = factDialog.querySelector("h2");
    const headers = { "X-Planner-Fact-Dialog": "1" };
    let dirty = false;
    let busy = false;

    function setDirty(value) {
        dirty = value;
        if (value) window.addEventListener("beforeunload", beforeUnload);
        else window.removeEventListener("beforeunload", beforeUnload);
    }

    function canClose() {
        return !busy && (!dirty || window.confirm(factDialog.dataset.discard));
    }

    function displayFragment(html) {
        const documentFragment = new DOMParser().parseFromString(html, "text/html");
        const fragment = documentFragment.querySelector("[data-planner-fact-content]");
        if (!fragment) throw new Error("Fact form unavailable");
        heading.textContent = fragment.dataset.title;
        body.replaceChildren(fragment);
        window.AgroMegaUI.initialize(body);
        initializeFactFields(body);
    }

    document.addEventListener("click", async (event) => {
        const trigger = event.target.closest("a[data-planner-fact]");
        if (!trigger || !matchMedia("(min-width: 992px)").matches || event.button !== 0 ||
            event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.defaultPrevented) return;
        event.preventDefault();
        if (busy || factDialog.open) return;
        busy = true;
        trigger.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(trigger.href, { headers });
            if (!response.ok || response.redirected) throw new Error("Fact form unavailable");
            displayFragment(await response.text());
            window.AgroMegaUI.openDialog(factDialog, trigger);
            const first = body.querySelector("input:not([type=hidden]), select, textarea");
            first?.focus();
        } catch (error) {
            window.location.assign(trigger.href);
        } finally {
            busy = false;
            trigger.removeAttribute("aria-busy");
        }
    });

    factDialog.addEventListener("input", () => setDirty(true));
    factDialog.addEventListener("change", () => setDirty(true));
    factDialog.addEventListener("click", (event) => {
        if (busy && event.target.closest("a")) { event.preventDefault(); return; }
        if (!event.target.closest("[data-fact-close], [data-fact-cancel]")) return;
        event.preventDefault();
        if (canClose()) factDialog.close();
    });
    factDialog.addEventListener("cancel", (event) => {
        if (!canClose()) event.preventDefault();
    });
    factDialog.addEventListener("close", () => {
        setDirty(false);
        body.replaceChildren();
    });

    factDialog.addEventListener("submit", async (event) => {
        const form = event.target;
        event.preventDefault();
        if (busy) return;
        busy = true;
        const submit = form.querySelector("button[type=submit]");
        const submission = new FormData(form);
        const files = [...(form.querySelector('input[type="file"]')?.files || [])];
        const controls = [...form.querySelectorAll("button, input, select, textarea")].filter((control) => !control.disabled);
        controls.forEach((control) => { control.disabled = true; });
        submit.setAttribute("aria-busy", "true");
        body.querySelector("[data-fact-failure]")?.remove();
        try {
            const response = await fetch(form.action, { method: "POST", headers, body: submission });
            if (response.status === 422) {
                displayFragment(await response.text());
                const fileInput = body.querySelector('input[type="file"]');
                if (files.length && fileInput && typeof DataTransfer !== "undefined") {
                    const transfer = new DataTransfer();
                    files.forEach(file => transfer.items.add(file));
                    fileInput.files = transfer.files;
                }
                setDirty(true);
                const invalid = body.querySelector('[aria-invalid="true"]:not([type="hidden"])') || body.querySelector('[role="alert"]');
                if (invalid) {
                    invalid.tabIndex = invalid.tabIndex < 0 ? -1 : invalid.tabIndex;
                    invalid.focus();
                }
            } else if (response.ok && response.headers.get("content-type")?.includes("application/json")) {
                const result = await response.json();
                const target = new URL(result.redirect, window.location.href);
                setDirty(false);
                factDialog.close();
                if (target.pathname === window.location.pathname && target.search === window.location.search) {
                    window.history.replaceState(null, "", target);
                    window.location.reload();
                } else {
                    window.location.assign(target);
                }
            } else {
                throw new Error("Fact submission unavailable");
            }
        } catch (error) {
            const feedback = document.createElement("p");
            feedback.className = "ag-notice ag-notice--error";
            feedback.dataset.factFailure = "";
            feedback.setAttribute("role", "alert");
            feedback.textContent = factDialog.dataset.failure;
            body.prepend(feedback);
        } finally {
            busy = false;
            controls.forEach((control) => { control.disabled = false; });
            submit.removeAttribute("aria-busy");
        }
    });
}

const mapOverlays = [...document.querySelectorAll("[data-map-overlay]")];
for (const overlay of mapOverlays) {
    const trigger = overlay.querySelector("summary");
    const close = overlay.querySelector("[data-zone-close], [data-map-browser-close]");
    if (!trigger || !close) continue;
    close.hidden = false;

    function closeOverlay() {
        overlay.open = false;
        trigger.focus({ preventScroll: true });
    }

    close.addEventListener("click", closeOverlay);
    overlay.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !overlay.open || factDialog?.open) return;
        event.preventDefault();
        event.stopPropagation();
        closeOverlay();
    });
    overlay.addEventListener("toggle", () => {
        if (!overlay.open) return;
        for (const other of mapOverlays) {
            if (other !== overlay) other.open = false;
        }
        overlay.querySelector(".planner-map-panel").scrollTop = 0;
        if (document.activeElement === trigger) close.focus({ preventScroll: true });
    });
}

const selectedZoneTrigger = document.querySelector("[data-zone-open]");
const selectedLink = document.querySelector('[data-planner-zone][aria-current="true"]');
if (selectedZoneTrigger && selectedLink) {
    selectedLink.addEventListener("click", (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        event.preventDefault();
        const browser = selectedLink.closest("[data-map-browser]");
        if (browser?.open) {
            browser.open = false;
            selectedZoneTrigger.focus({ preventScroll: true });
        }
    });
    if (window.location.hash === "#selected-zone") {
        // Wait for the browser to finish handling the fragment navigation.
        window.addEventListener("pageshow", () => {
            window.requestAnimationFrame(() => {
                if (window.location.hash === "#selected-zone" && document.activeElement === document.body) {
                    selectedZoneTrigger.focus({ preventScroll: true });
                }
            });
        }, { once: true });
    }
}

const metricFormat = new Intl.NumberFormat(document.documentElement.lang, { maximumFractionDigits: 2 });
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function showDraftMeasurements(map, shape, points) {
    const size = map.querySelector("[data-zone-size]");
    const area = map.querySelector("[data-zone-area]");
    const edges = map.querySelector("[data-zone-edges]");
    size.hidden = area.hidden = edges.hidden = true;
    if (points.length < 2) return;

    const [[ax, ay], [bx, by]] = points;
    const distance = ([x1, y1], [x2, y2]) => Math.hypot(x1 - x2, y1 - y2);
    const unit = size.lastElementChild.dataset.unit;
    let surface;
    if (shape === "rectangle" && points.length === 2 && bx > ax && by > ay) {
        size.lastElementChild.textContent = `${metricFormat.format(bx - ax)} × ${metricFormat.format(by - ay)} ${unit}`;
        size.hidden = false;
        surface = (bx - ax) * (by - ay);
    } else if (shape === "circle" && points.length === 2) {
        const radius = distance(points[0], points[1]);
        size.lastElementChild.textContent = `⌀ ${metricFormat.format(2 * radius)} ${unit}`;
        size.hidden = false;
        surface = Math.PI * radius ** 2;
    } else if (shape === "polygon" && points.length >= 3) {
        let twiceArea = 0;
        const lengths = points.map((a, index) => {
            const b = points[(index + 1) % points.length];
            twiceArea += a[0] * b[1] - a[1] * b[0];
            return metricFormat.format(distance(a, b));
        });
        const values = edges.querySelector("p");
        values.textContent = lengths.map((length) => `${length} ${values.dataset.unit}`).join(" · ");
        edges.hidden = false;
        surface = Math.abs(twiceArea) / 2;
    }
    if (surface > 0) {
        const value = area.lastElementChild;
        value.textContent = `${metricFormat.format(surface)} ${value.dataset.unit}`;
        area.hidden = false;
    }
}

function zoneEditor(map, redraw) {
    const toggle = map.querySelector("[data-zone-draw]");
    if (!toggle) return null;
    const coordinates = document.querySelector("#id_coordinates");
    const shape = document.querySelector("#id_shape");
    const clear = map.querySelector("[data-zone-clear]");
    const undo = map.querySelector("[data-zone-undo]");
    let undoValue = null;

    function syncButtons() {
        clear.disabled = !coordinates.value;
        undo.disabled = undoValue === null;
    }

    function write(value, remember) {
        if (value === coordinates.value) return;
        const previous = coordinates.value;
        coordinates.value = value;
        coordinates.dispatchEvent(new Event("input", { bubbles: true }));
        undoValue = remember ? previous : null;
        syncButtons();
    }

    function points() {
        if (!coordinates.value.trim()) return [];
        const rows = coordinates.value.trim().split("\n");
        const number = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
        const parsed = rows.map((row) => row.split(";").map((part) => part.trim()));
        const valid = rows.length <= 64 && parsed.every((pair) => pair.length === 2 && pair.every((part) => {
            const value = Number(part);
            return number.test(part) && value >= 0 && value <= 5000 &&
                Math.abs(value * 100 - Math.round(value * 100)) < 1e-8;
        }));
        return valid ? parsed.map((pair) => pair.map(Number)) : null;
    }

    toggle.addEventListener("click", () => {
        const active = map.toggleAttribute("data-zone-drawing");
        toggle.setAttribute("aria-pressed", String(active));
        toggle.classList.toggle("active", active);
        redraw();
    });
    clear.addEventListener("click", () => {
        write("", true);
        undo.focus();
    });
    undo.addEventListener("click", () => {
        if (undoValue === null) return;
        write(undoValue, false);
        toggle.focus();
    });
    coordinates.addEventListener("input", () => {
        undoValue = null;
        syncButtons();
        redraw();
    });
    shape.addEventListener("change", redraw);
    syncButtons();

    return {
        drawing: () => map.hasAttribute("data-zone-drawing"),
        points,
        shape: () => shape.value,
        setPoints: (draft) => write(draft.map(([x, y]) => `${x.toFixed(2)}; ${y.toFixed(2)}`).join("\n"), true),
    };
}

function placementCapacity(shape, points, layout, spacing) {
    const epsilon = 1e-8;
    const valid = shape === "point" ? points.length === 1 : shape === "polygon" ? points.length >= 3 : points.length === 2;
    if (!valid || layout === "free" || !layout) return null;
    if (shape === "rectangle" && (points[0][0] >= points[1][0] || points[0][1] >= points[1][1])) return null;
    if (shape === "circle" && Math.hypot(points[1][0] - points[0][0], points[1][1] - points[0][1]) <= epsilon) return null;
    if (shape === "point" && layout !== "single") return null;
    if (layout === "single") return 1;
    const [stepX, stepY] = spacing;
    const validSpacing = (step) => Number.isFinite(step) && step >= 0.01 && step <= 9999.99 &&
        Math.abs(step * 100 - Math.round(step * 100)) < epsilon;
    if (!validSpacing(stepX) || !validSpacing(stepY)) return null;

    const xs = points.map(([x]) => x);
    const ys = points.map(([, y]) => y);
    const radius = shape === "circle" ? Math.hypot(xs[1] - xs[0], ys[1] - ys[0]) : 0;
    const left = radius ? xs[0] - radius : Math.min(...xs);
    const right = radius ? xs[0] + radius : Math.max(...xs);
    const top = radius ? ys[0] - radius : Math.min(...ys);
    const bottom = radius ? ys[0] + radius : Math.max(...ys);
    const columns = Math.floor((right - left) / stepX + 0.5 + epsilon);
    const rows = Math.floor((bottom - top) / stepY + 0.5 + epsilon);
    if (!Number.isSafeInteger(columns) || !Number.isSafeInteger(rows)) return null;
    if (!columns || !rows) return 0;
    if (columns * rows > 100000) return null;

    const contains = (x, y) => {
        if (shape === "circle") return Math.hypot(x - xs[0], y - ys[0]) <= radius + epsilon;
        if (shape === "rectangle") return x <= right + epsilon && y <= bottom + epsilon;
        let inside = false;
        for (let index = 0; index < points.length; index += 1) {
            const [ax, ay] = points[index];
            const [bx, by] = points[(index + 1) % points.length];
            const cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
            if (Math.abs(cross) < epsilon && x >= Math.min(ax, bx) - epsilon && x <= Math.max(ax, bx) + epsilon &&
                y >= Math.min(ay, by) - epsilon && y <= Math.max(ay, by) + epsilon) return true;
            if ((ay > y) !== (by > y) && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside;
        }
        return inside;
    };
    let capacity = 0;
    for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
            if (contains(left + (column + 0.5) * stepX, top + (row + 0.5) * stepY)) capacity += 1;
        }
    }
    return capacity;
}

const map = document.querySelector("[data-planner-map]");
const canvas = map && map.querySelector("canvas");
const context = canvas && canvas.getContext("2d");
if (context) {
    let scene = JSON.parse(document.getElementById("planner-map-data").textContent);
    const editor = zoneEditor(map, redraw);
    const placementForm = document.querySelector("[data-placement-editor]");
    const capacityOutput = document.querySelector("[data-placement-capacity]");
    const previewErrors = document.querySelector("[data-placement-preview-errors]");
    const colors = {
        zone: ["#cfe8cd", "#478650"],
        plan: ["#fbdf93", "#90630c"],
        actual: ["#b8cdec", "#295a98"],
        draft: ["#e8c1f0", "#723882"],
    };
    let storageKey = `agromega.planner.viewport.${map.dataset.mapKey}`;
    let defaultView = { zoom: 1, x: (scene?.width || 0) / 2, y: (scene?.height || 0) / 2 };
    const viewport = { ...defaultView };
    let transform;
    const activePointers = new Map();
    let drag;
    let selectable = [];
    function restoreViewport() {
        Object.assign(viewport, defaultView);
        try {
            const stored = JSON.parse(window.sessionStorage.getItem(storageKey));
            if (stored && [stored.zoom, stored.x, stored.y].every(Number.isFinite)) {
                viewport.zoom = clamp(stored.zoom, 1, 12);
                viewport.x = clamp(stored.x, 0, scene.width);
                viewport.y = clamp(stored.y, 0, scene.height);
            }
        } catch (error) {
            // The map still works when browser storage is disabled.
        }
    }
    if (scene) restoreViewport();
    map.hidden = !scene;

    function rememberViewport() {
        try {
            window.sessionStorage.setItem(storageKey, JSON.stringify(viewport));
        } catch (error) {
            // The current view remains usable without storage.
        }
    }

    function centerViewport(x, y) {
        viewport.x = clamp(x, 0, scene.width);
        viewport.y = clamp(y, 0, scene.height);
    }

    function pathFor(item, scale, x, y) {
        const path = new Path2D();
        const points = item.points.map(([px, py]) => [x + px * scale, y + py * scale]);
        const [[ax, ay], second] = points;
        if (!second) {
            path.arc(ax, ay, 4, 0, Math.PI * 2);
        } else if (item.shape === "circle") {
            path.arc(ax, ay, Math.hypot(second[0] - ax, second[1] - ay), 0, Math.PI * 2);
        } else if (item.shape === "rectangle") {
            path.rect(ax, ay, second[0] - ax, second[1] - ay);
        } else {
            path.moveTo(ax, ay);
            points.slice(1).forEach(([px, py]) => path.lineTo(px, py));
            if (points.length > 2) path.closePath();
        }
        return path;
    }

    function drawSpacing(item, path, transform, left, top) {
        if (!item.spacing || !["rows", "area"].includes(item.layout)) return;
        const { scale, x, y } = transform;
        const [stepX, stepY] = item.spacing.map((spacing) => spacing * scale);
        if (!stepX || !stepY || stepX < 4 || stepY < 4) return;
        const xs = item.points.map(([pointX]) => x + pointX * scale);
        const ys = item.points.map(([, pointY]) => y + pointY * scale);
        const radius = item.shape === "circle" ? Math.hypot(xs[1] - xs[0], ys[1] - ys[0]) : 0;
        const x1 = radius ? xs[0] - radius : Math.min(...xs);
        const x2 = radius ? xs[0] + radius : Math.max(...xs);
        const y1 = radius ? ys[0] - radius : Math.min(...ys);
        const y2 = radius ? ys[0] + radius : Math.max(...ys);
        const count = Math.floor((x2 - x1) / stepX + .5) * Math.floor((y2 - y1) / stepY + .5);
        if (count > 1500) return;
        context.save();
        context.clip(path);
        context.fillStyle = colors[item.kind][1];
        for (let py = y1 + stepY / 2; py <= y2; py += stepY) {
            for (let px = x1 + stepX / 2; px <= x2; px += stepX) {
                if (px >= 0 && px <= left && py >= 0 && py <= top) {
                    context.beginPath();
                    context.arc(px, py, 1.5, 0, Math.PI * 2);
                    context.fill();
                }
            }
        }
        context.restore();
    }

    function redraw() {
        if (!scene || map.hidden) return;
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        if (width <= 32 || height <= 32) return;
        const pixelRatio = window.devicePixelRatio || 1;
        canvas.width = Math.round(width * pixelRatio);
        canvas.height = Math.round(height * pixelRatio);
        context.scale(pixelRatio, pixelRatio);
        const scale = Math.min((width - 32) / scene.width, (height - 32) / scene.height) * viewport.zoom;
        map.toggleAttribute("data-map-zoomed", viewport.zoom > 1);
        const x = width / 2 - viewport.x * scale;
        const y = height / 2 - viewport.y * scale;
        transform = { x, y, scale };
        context.fillStyle = "#fff";
        context.fillRect(x, y, scene.width * scale, scene.height * scale);
        context.strokeStyle = "#77947a";
        context.strokeRect(x, y, scene.width * scale, scene.height * scale);

        const items = [...scene.zones, ...scene.placements];
        const draft = editor ? (drag && drag.preview) || editor.points() || [] : [];
        if (editor) {
            if (draft.length) {
                const item = { kind: "draft", shape: editor.shape(), points: draft };
                if (placementForm) {
                    item.layout = placementForm.elements.layout.value;
                    item.spacing = [Number(placementForm.elements.spacing_x.value), Number(placementForm.elements.spacing_y.value)];
                }
                items.push(item);
            }
            showDraftMeasurements(map, editor.shape(), draft);
            if (placementForm) updatePlacementCapacity(draft);
        }
        if (editor && editor.drawing()) {
            context.setLineDash([]);
            context.lineWidth = 2;
            context.strokeStyle = colors.draft[1];
            context.fillStyle = "#fff";
            draft.forEach(([px, py]) => {
                context.beginPath();
                context.arc(x + px * scale, y + py * scale, 6, 0, Math.PI * 2);
                context.fill();
                context.stroke();
            });
        }
        selectable = [];
        const labels = [];
        for (const item of items) {
            const path = pathFor(item, scale, x, y);
            const [fill, stroke] = colors[item.kind];
            context.globalAlpha = 0.62;
            context.fillStyle = fill;
            context.fill(path);
            context.globalAlpha = 1;
            context.strokeStyle = stroke;
            context.lineWidth = item.selected ? 4 : 2;
            context.setLineDash(item.kind === "plan" ? [5, 3] : []);
            context.stroke(path);
            drawSpacing(item, path, transform, width, height);
            if (item.kind === "zone") selectable.push(item);
            if (item.label) {
                const [px, py] = item.points[0];
                labels.push({ text: item.label, x: x + px * scale + 5, y: y + py * scale + 15, selected: item.selected });
            }
        }
        // Full names remain available in the zone and placement lists. Keep the
        // canvas labels readable without changing any geometry or hit areas.
        const labelBoxes = [];
        context.fillStyle = "#143620";
        context.font = "600 12px system-ui";
        for (const label of labels.sort((a, b) => Number(Boolean(b.selected)) - Number(Boolean(a.selected)))) {
            if (label.x < 0 || label.y < 14 || label.y > height) continue;
            const available = Math.min(160, width - label.x - 4);
            if (available < 24) continue;
            let text = label.text;
            while (text.length > 1 && context.measureText(text).width > available) {
                text = text.endsWith("…") ? text.slice(0, -2) + "…" : text.slice(0, -1) + "…";
            }
            const box = { left: label.x, right: label.x + context.measureText(text).width, top: label.y - 14, bottom: label.y + 2 };
            if (labelBoxes.some(previous => box.left < previous.right && box.right > previous.left &&
                box.top < previous.bottom && box.bottom > previous.top)) continue;
            context.fillText(text, label.x, label.y);
            labelBoxes.push(box);
        }
        const meters = new Intl.NumberFormat(document.documentElement.lang, { maximumSignificantDigits: 2 })
            .format(80 / scale);
        map.querySelector("[data-map-scale]").textContent = `80 px ≈ ${meters} m`;
    }

    map.addEventListener("click", (event) => {
        const action = event.target.dataset.mapChange;
        if (!action || !transform) return;
        if (action === "in") viewport.zoom = Math.min(viewport.zoom * 1.5, 12);
        else if (action === "out") viewport.zoom = Math.max(viewport.zoom / 1.5, 1);
        else if (action === "reset") Object.assign(viewport, defaultView);
        else return;
        redraw();
        rememberViewport();
    });

    function pinchGeometry() {
        const [first, second] = activePointers.values();
        return {
            x: (first.x + second.x) / 2,
            y: (first.y + second.y) / 2,
            distance: Math.hypot(first.x - second.x, first.y - second.y),
        };
    }

    function scaleViewport(before, after, multiplier) {
        if (!transform || !Number.isFinite(multiplier) || multiplier <= 0) return;
        const nextZoom = clamp(viewport.zoom * multiplier, 1, 12);
        const nextScale = transform.scale * nextZoom / viewport.zoom;
        const { left, top } = canvas.getBoundingClientRect();
        const centerX = left + canvas.clientLeft + canvas.clientWidth / 2;
        const centerY = top + canvas.clientTop + canvas.clientHeight / 2;
        centerViewport(
            viewport.x + (before.x - centerX) / transform.scale - (after.x - centerX) / nextScale,
            viewport.y + (before.y - centerY) / transform.scale - (after.y - centerY) / nextScale,
        );
        viewport.zoom = nextZoom;
        redraw();
    }

    canvas.addEventListener("wheel", (event) => {
        if (!transform || !event.deltaY || activePointers.size) return;
        event.preventDefault();
        const unit = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16 :
            event.deltaMode === WheelEvent.DOM_DELTA_PAGE ? canvas.clientHeight : 1;
        const change = Math.exp(-clamp(event.deltaY * unit, -480, 480) * 0.0025);
        const pointer = { x: event.clientX, y: event.clientY };
        scaleViewport(pointer, pointer, change);
        rememberViewport();
    }, { passive: false });

    function mapPoint(clientX, clientY) {
        const { left, top } = canvas.getBoundingClientRect();
        const px = clientX - left - canvas.clientLeft;
        const py = clientY - top - canvas.clientTop;
        return { px, py, x: (px - transform.x) / transform.scale, y: (py - transform.y) / transform.scale };
    }

    canvas.addEventListener("pointerdown", (event) => {
        if (!transform || event.button !== 0 || activePointers.size >= 2) return;
        if (!activePointers.size && !event.isPrimary) return;
        const touch = event.pointerType === "touch";
        if (activePointers.size && (!touch || !activePointers.values().next().value.touch)) return;
        const point = { x: event.clientX, y: event.clientY, touch };
        canvas.setPointerCapture(event.pointerId);
        activePointers.set(event.pointerId, point);
        if (activePointers.size === 2) {
            drag = null;
            redraw();
            return;
        }
        const drawing = editor && editor.drawing();
        const draft = drawing ? editor.points() : null;
        const { x, y } = mapPoint(point.x, point.y);
        let nearest = 14 / transform.scale;
        let handle = -1;
        if (draft) draft.forEach(([dx, dy], index) => {
            const distance = Math.hypot(x - dx, y - dy);
            if (distance < nearest) {
                nearest = distance;
                handle = index;
            }
        });
        drag = { ...point, viewX: viewport.x, viewY: viewport.y, drawing, moved: false, draft, handle };
    });

    canvas.addEventListener("pointermove", (event) => {
        const point = activePointers.get(event.pointerId);
        if (!point) return;
        const before = activePointers.size === 2 ? pinchGeometry() : null;
        point.x = event.clientX;
        point.y = event.clientY;
        if (before) {
            const after = pinchGeometry();
            if (before.distance && after.distance) scaleViewport(before, after, after.distance / before.distance);
            return;
        }
        moveDrag(point.x, point.y);
    });

    function moveDrag(clientX, clientY) {
        if (!drag) return;
        const dx = clientX - drag.x;
        const dy = clientY - drag.y;
        if (Math.hypot(dx, dy) > 5) drag.moved = true;
        if (!drag.moved) return;
        if (drag.handle >= 0) {
            const { x, y } = mapPoint(clientX, clientY);
            drag.preview = drag.draft.map((position, index) => index === drag.handle ? [
                clamp(x, 0, scene.width), clamp(y, 0, scene.height),
            ] : position);
        } else {
            const vertical = !drag.touch || drag.drawing || viewport.zoom > 1 || canvas.closest(".planner-map-stage") ? dy : 0;
            centerViewport(drag.viewX - dx / transform.scale, drag.viewY - vertical / transform.scale);
        }
        redraw();
    }

    function stopPointer(event) {
        if (!activePointers.delete(event.pointerId)) return;
        const finished = drag;
        drag = null;
        if (event.type === "pointerup" && !finished && activePointers.size === 1) {
            // A finger remaining after pinch starts a continuation from the
            // new viewport. Its eventual release is never treated as a tap.
            const point = activePointers.values().next().value;
            drag = {
                ...point, viewX: viewport.x, viewY: viewport.y, drawing: editor && editor.drawing(),
                moved: true, draft: null, handle: -1,
            };
        }
        if (finished && finished.preview) redraw();
        rememberViewport();
        return finished;
    }

    canvas.addEventListener("pointercancel", stopPointer);
    canvas.addEventListener("lostpointercapture", stopPointer);
    canvas.addEventListener("pointerup", (event) => {
        if (activePointers.has(event.pointerId) && activePointers.size === 1 && transform) {
            moveDrag(event.clientX, event.clientY);
        }
        const finished = stopPointer(event);
        if (!finished || !transform) return;
        if (finished.preview) {
            editor.setPoints(finished.preview);
            return;
        }
        if (finished.moved) return;
        const { px, py, x, y } = mapPoint(event.clientX, event.clientY);
        if (editor) {
            const limit = editor.shape() === "polygon" ? 64 : editor.shape() === "point" ? 1 : 2;
            if (finished.draft && finished.handle < 0 && finished.draft.length < limit &&
                x >= 0 && y >= 0 && x <= scene.width && y <= scene.height) {
                editor.setPoints([...finished.draft, [x, y]]);
            }
            return;
        }
        context.save();
        context.resetTransform();
        const picked = [...selectable].reverse().find((zone) =>
            context.isPointInPath(pathFor(zone, transform.scale, transform.x, transform.y), px, py)
        );
        context.restore();
        if (picked) document.querySelector(`[data-planner-zone="${picked.id}"]`).click();
    });

    let lastCapacityInput;
    function updatePlacementCapacity(points) {
        const layout = placementForm.elements.layout.value;
        const spacing = [Number(placementForm.elements.spacing_x.value), Number(placementForm.elements.spacing_y.value)];
        const signature = JSON.stringify([editor.shape(), points, layout, spacing]);
        if (signature === lastCapacityInput) return;
        lastCapacityInput = signature;
        const capacity = placementCapacity(editor.shape(), points, layout, spacing);
        capacityOutput.textContent = capacity === null ? capacityOutput.dataset.unknown : metricFormat.format(capacity);
    }

    if (placementForm) {
        const sceneStatus = document.querySelector("[data-placement-scene-status]");
        const submit = placementForm.querySelector("button[type=submit]");
        let previewTimer;
        let pendingPreview;
        let awaitingScene = false;
        const selectedPlot = () => placementForm.elements.plot.value;
        const sceneMatches = () => scene && selectedPlot() === map.dataset.mapKey.split(":").pop();
        const showSceneStatus = (message) => {
            sceneStatus.hidden = !message;
            sceneStatus.textContent = message || "";
        };
        const setScenePending = (pending) => {
            awaitingScene = pending;
            submit.disabled = pending;
            if (pending) submit.setAttribute("aria-busy", "true");
            else submit.removeAttribute("aria-busy");
        };
        const updatePreview = () => {
            clearTimeout(previewTimer);
            pendingPreview?.abort();
            if (!sceneMatches()) {
                map.hidden = true;
                transform = null;
                drag = null;
                activePointers.clear();
                lastCapacityInput = undefined;
                capacityOutput.textContent = capacityOutput.dataset.unknown;
                previewErrors.hidden = true;
                if (!selectedPlot()) {
                    setScenePending(false);
                    showSceneStatus(sceneStatus.dataset.empty);
                    return;
                }
                setScenePending(true);
                showSceneStatus(sceneStatus.dataset.loading);
            } else {
                map.hidden = false;
                setScenePending(false);
                showSceneStatus("");
            }
            previewTimer = setTimeout(async () => {
                const controller = new AbortController();
                pendingPreview = controller;
                try {
                    const body = new FormData(placementForm);
                    body.set("preview", "placement");
                    const response = await fetch(window.location.href, { method: "POST", body, signal: controller.signal });
                    if (!response.ok) throw new Error("Preview unavailable");
                    const result = await response.json();
                    if (controller.signal.aborted) return;
                    if (result.scene && result.map_key.split(":").pop() === selectedPlot()) {
                        scene = result.scene;
                        if (result.map_key !== map.dataset.mapKey) {
                            map.dataset.mapKey = result.map_key;
                            storageKey = `agromega.planner.viewport.${result.map_key}`;
                            defaultView = { zoom: 1, x: scene.width / 2, y: scene.height / 2 };
                            restoreViewport();
                        }
                        map.hidden = false;
                        setScenePending(false);
                        showSceneStatus("");
                        redraw();
                    } else {
                        scene = null;
                        map.hidden = true;
                        transform = null;
                        drag = null;
                        activePointers.clear();
                        lastCapacityInput = undefined;
                        capacityOutput.textContent = capacityOutput.dataset.unknown;
                        setScenePending(false);
                        showSceneStatus(sceneStatus.dataset.unavailable);
                    }
                    if (result.capacity !== null) capacityOutput.textContent = metricFormat.format(result.capacity);
                    const errors = Object.values(result.errors).flat().map((error) => error.message);
                    previewErrors.textContent = errors.join(" ");
                    previewErrors.hidden = !errors.length || !placementForm.elements.coordinates.value.trim();
                } catch (error) {
                    if (controller.signal.aborted) return;
                    if (awaitingScene) {
                        setScenePending(false);
                        showSceneStatus(sceneStatus.dataset.unavailable);
                    }
                    previewErrors.textContent = previewErrors.dataset.unavailable;
                    previewErrors.hidden = false;
                }
            }, 200);
        };
        placementForm.addEventListener("input", () => { updatePreview(); redraw(); });
        placementForm.addEventListener("change", () => { updatePreview(); redraw(); });
        placementForm.addEventListener("submit", (event) => {
            if (awaitingScene) { event.preventDefault(); event.stopImmediatePropagation(); }
        }, { capture: true });
        if (!scene || placementForm.elements.coordinates.value.trim()) updatePreview();
    }

    new ResizeObserver(redraw).observe(canvas);
    window.addEventListener("resize", redraw);
    function observeResolution() {
        const resolution = matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
        resolution.addEventListener("change", () => {
            redraw();
            observeResolution();
        }, { once: true });
    }
    observeResolution();
    redraw();
}
