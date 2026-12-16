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
});

const selection = document.getElementById("selected-zone");
const selectedLink = document.querySelector('[data-planner-zone][aria-current="true"]');
const closeSelection = selection && selection.querySelector("[data-zone-close]");
if (closeSelection && selectedLink) {
    closeSelection.hidden = false;
    selectedLink.setAttribute("aria-controls", selection.id);
    selectedLink.setAttribute("aria-expanded", "true");
    closeSelection.addEventListener("click", () => {
        selection.hidden = true;
        selectedLink.setAttribute("aria-expanded", "false");
        selectedLink.focus();
    });
    selectedLink.addEventListener("click", (event) => {
        if (!selection.hidden || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        selection.hidden = false;
        selectedLink.setAttribute("aria-expanded", "true");
        selection.focus();
    });
}
if (selection && window.location.hash === "#selected-zone") selection.focus({ preventScroll: true });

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

const map = document.querySelector("[data-planner-map]");
const canvas = map && map.querySelector("canvas");
const context = canvas && canvas.getContext("2d");
if (context) {
    const scene = JSON.parse(document.getElementById("planner-map-data").textContent);
    const editor = zoneEditor(map, redraw);
    const colors = {
        zone: ["#cfe8cd", "#478650"],
        plan: ["#fbdf93", "#90630c"],
        actual: ["#b8cdec", "#295a98"],
        draft: ["#e8c1f0", "#723882"],
    };
    const storageKey = `agromega.planner.viewport.${map.dataset.mapKey}`;
    const defaultView = { zoom: 1, x: scene.width / 2, y: scene.height / 2 };
    const viewport = { ...defaultView };
    let transform;
    const activePointers = new Map();
    let drag;
    let selectable = [];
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
    map.hidden = false;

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
        context.fillStyle = item.kind === "plan" ? "#90630c" : "#295a98";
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
        const { width, height } = canvas.getBoundingClientRect();
        if (width <= 32 || height <= 32) return;
        const pixelRatio = window.devicePixelRatio || 1;
        canvas.width = Math.round(width * pixelRatio);
        canvas.height = Math.round(height * pixelRatio);
        context.scale(pixelRatio, pixelRatio);
        const scale = Math.min((width - 32) / scene.width, (height - 32) / scene.height) * viewport.zoom;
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
            if (draft.length) items.push({ kind: "draft", shape: editor.shape(), points: draft });
            showDraftMeasurements(map, editor.shape(), draft);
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
                context.fillStyle = "#143620";
                context.font = "600 12px system-ui";
                context.fillText(item.label, x + px * scale + 5, y + py * scale + 15);
            }
        }
        const meters = new Intl.NumberFormat(document.documentElement.lang, { maximumSignificantDigits: 2 })
            .format(80 / scale);
        map.querySelector("[data-map-scale]").textContent = `80 px ≈ ${meters} m`;
    }

    map.addEventListener("click", (event) => {
        const action = event.target.dataset.mapChange;
        if (!action || !transform) return;
        const step = 40 / transform.scale;
        if (action === "in") viewport.zoom = Math.min(viewport.zoom * 1.5, 12);
        else if (action === "out") viewport.zoom = Math.max(viewport.zoom / 1.5, 1);
        else if (action === "reset") Object.assign(viewport, defaultView);
        else if (action === "left") centerViewport(viewport.x + step, viewport.y);
        else if (action === "right") centerViewport(viewport.x - step, viewport.y);
        else if (action === "up") centerViewport(viewport.x, viewport.y + step);
        else if (action === "down") centerViewport(viewport.x, viewport.y - step);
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

    function scalePinch(before, after) {
        if (!transform || !before.distance || !after.distance) return;
        const nextZoom = clamp(viewport.zoom * after.distance / before.distance, 1, 12);
        const nextScale = transform.scale * nextZoom / viewport.zoom;
        const { left, top, width, height } = canvas.getBoundingClientRect();
        const centerX = left + width / 2;
        const centerY = top + height / 2;
        centerViewport(
            viewport.x + (before.x - centerX) / transform.scale - (after.x - centerX) / nextScale,
            viewport.y + (before.y - centerY) / transform.scale - (after.y - centerY) / nextScale,
        );
        viewport.zoom = nextZoom;
        redraw();
    }

    function mapPoint(clientX, clientY) {
        const { left, top } = canvas.getBoundingClientRect();
        const px = clientX - left;
        const py = clientY - top;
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
            scalePinch(before, pinchGeometry());
            return;
        }
        if (!drag) return;
        const dx = point.x - drag.x;
        const dy = point.y - drag.y;
        if (Math.hypot(dx, dy) > 5) drag.moved = true;
        if (!drag.moved) return;
        if (drag.handle >= 0) {
            const { x, y } = mapPoint(point.x, point.y);
            drag.preview = drag.draft.map((position, index) => index === drag.handle ? [
                clamp(x, 0, scene.width), clamp(y, 0, scene.height),
            ] : position);
        } else {
            const vertical = !drag.touch || drag.drawing ? dy : 0;
            centerViewport(drag.viewX - dx / transform.scale, drag.viewY - vertical / transform.scale);
        }
        redraw();
    });

    function stopPointer(event) {
        if (!activePointers.delete(event.pointerId)) return;
        const finished = drag;
        drag = null;
        if (finished && finished.preview) redraw();
        rememberViewport();
        return finished;
    }

    canvas.addEventListener("pointercancel", stopPointer);
    canvas.addEventListener("lostpointercapture", stopPointer);
    canvas.addEventListener("pointerup", (event) => {
        const finished = stopPointer(event);
        if (!finished || !transform) return;
        if (finished.preview) {
            editor.setPoints(finished.preview);
            return;
        }
        if (finished.moved) return;
        const { px, py, x, y } = mapPoint(event.clientX, event.clientY);
        if (editor) {
            const limit = editor.shape() === "polygon" ? 64 : 2;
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

    new ResizeObserver(redraw).observe(canvas);
    redraw();
}
