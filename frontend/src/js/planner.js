const beforeUnload = (event) => {
    event.preventDefault();
    event.returnValue = "";
};

document.querySelectorAll("form[data-planner-edit]").forEach((form) => {
    form.addEventListener("input", () => {
        window.addEventListener("beforeunload", beforeUnload);
    });
    form.addEventListener("submit", () => {
        window.removeEventListener("beforeunload", beforeUnload);
    });
});

const map = document.querySelector("[data-planner-map]");
if (map) {
    const scene = JSON.parse(document.getElementById("planner-map-data").textContent);
    const canvas = map.querySelector("canvas");
    const context = canvas.getContext("2d");
    const coordinates = document.querySelector("#id_coordinates");
    const shapeInput = document.querySelector("#id_shape");
    const colors = {
        zone: ["#cfe8cd", "#478650"],
        plan: ["#fbdf93", "#90630c"],
        actual: ["#b8cdec", "#295a98"],
        draft: ["#e8c1f0", "#723882"],
    };
    let zoom = 1;
    let offsetX = 0;
    let offsetY = 0;
    let transform;
    let pointer;
    let selectable = [];
    map.hidden = false;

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
        if (!width || !height || !context) return;
        const pixelRatio = window.devicePixelRatio || 1;
        canvas.width = Math.round(width * pixelRatio);
        canvas.height = Math.round(height * pixelRatio);
        context.scale(pixelRatio, pixelRatio);
        const scale = Math.min((width - 32) / scene.width, (height - 32) / scene.height) * zoom;
        const x = (width - scene.width * scale) / 2 + offsetX;
        const y = (height - scene.height * scale) / 2 + offsetY;
        transform = { x, y, scale };
        context.fillStyle = "#fff";
        context.fillRect(x, y, scene.width * scale, scene.height * scale);
        context.strokeStyle = "#77947a";
        context.strokeRect(x, y, scene.width * scale, scene.height * scale);

        const items = [...scene.zones, ...scene.placements];
        if (coordinates && shapeInput) {
            const points = coordinates.value.trim().split("\n").map((line) => line.split(";").map(Number))
                .filter((pair) => pair.length === 2 && pair.every(Number.isFinite));
            if (points.length) items.push({ kind: "draft", shape: shapeInput.value, points });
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
        if (action === "in") zoom = Math.min(zoom * 1.5, 12);
        else if (action === "out") zoom = Math.max(zoom / 1.5, 1);
        else if (action === "reset") { zoom = 1; offsetX = 0; offsetY = 0; }
        else if (action === "left") offsetX -= 40;
        else if (action === "right") offsetX += 40;
        else if (action === "up") offsetY -= 40;
        else if (action === "down") offsetY += 40;
        if (action) redraw();
    });

    canvas.addEventListener("pointerdown", (event) => {
        if (!event.isPrimary || event.button !== 0) return;
        canvas.setPointerCapture(event.pointerId);
        pointer = { x: event.clientX, y: event.clientY, offsetX, offsetY, moved: false };
    });
    canvas.addEventListener("pointermove", (event) => {
        if (!pointer) return;
        const dx = event.clientX - pointer.x;
        const dy = event.clientY - pointer.y;
        if (Math.hypot(dx, dy) > 5) pointer.moved = true;
        if (pointer.moved) {
            offsetX = pointer.offsetX + dx;
            offsetY = pointer.offsetY + dy;
            redraw();
        }
    });
    canvas.addEventListener("pointercancel", () => { pointer = null; });
    canvas.addEventListener("pointerup", (event) => {
        const tapped = pointer && !pointer.moved;
        pointer = null;
        if (!tapped || !transform) return;
        const rect = canvas.getBoundingClientRect();
        const px = event.clientX - rect.left;
        const py = event.clientY - rect.top;
        if (coordinates && shapeInput) {
            const x = (px - transform.x) / transform.scale;
            const y = (py - transform.y) / transform.scale;
            if (x < 0 || y < 0 || x > scene.width || y > scene.height) return;
            const previous = coordinates.value.trim().split("\n").filter(Boolean);
            if (shapeInput.value === "point" || (shapeInput.value !== "polygon" && previous.length >= 2)) previous.length = 0;
            coordinates.value = [...previous, `${x.toFixed(2)}; ${y.toFixed(2)}`].join("\n");
            coordinates.dispatchEvent(new Event("input", { bubbles: true }));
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

    if (coordinates) coordinates.addEventListener("input", redraw);
    if (shapeInput) shapeInput.addEventListener("change", redraw);
    new ResizeObserver(redraw).observe(canvas);
    redraw();
}
