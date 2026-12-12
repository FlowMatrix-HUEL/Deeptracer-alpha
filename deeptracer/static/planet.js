/* DeepTracer planet — procedural canvas globe in the reference dashboard language. */
(() => {
    "use strict";

    const TAU = Math.PI * 2;

    function clamp(value, min, max) {
        return Math.min(max, Math.max(min, value));
    }

    function smoothstep(a, b, x) {
        const t = clamp((x - a) / (b - a), 0, 1);
        return t * t * (3 - 2 * t);
    }

    function mix(a, b, t) {
        return a + (b - a) * t;
    }

    class PlanetGlobe {
        constructor(canvas, options = {}) {
            this.canvas = canvas;
            this.ctx = canvas.getContext("2d", { alpha: true });
            this.options = options;
            this.reduceMotion = window.matchMedia?.(
                "(prefers-reduced-motion: reduce)",
            )?.matches;
            this.angle = 0.7;
            this.lastFrame = 0;
            this.frameGap = this.reduceMotion ? 1000 : 33;
            this.running = true;
            this.visible = true;
            this.activity = 0.5;
            this.ripples = [];
            this.particles = [];
            this.resizeObserver = null;
            this.pixelBuffer = null;
            this.boxSize = 0;
            this.center = { x: 0, y: 0, r: 0 };
            this.texture = this.buildTexture();
            this.land = this.buildLandMask();
            this.buildParticles();
            this.resize();
            this.bind();
            this.loop = this.loop.bind(this);
            this.raf = requestAnimationFrame(this.loop);
            if (document.fonts?.ready) {
                document.fonts.ready.then(() => {
                    if (!this.running) return;
                    this.texture = this.buildTexture();
                    this.texData = this.texture
                        .getContext("2d")
                        .getImageData(0, 0, this.texture.width, this.texture.height).data;
                });
            }
        }

        // ------------------------------------------------------------------
        // textures
        // ------------------------------------------------------------------

        buildTexture() {
            const width = 1024;
            const height = 512;
            const canvas = document.createElement("canvas");
            canvas.width = width;
            canvas.height = height;
            const ctx = canvas.getContext("2d");

            ctx.fillStyle = "#f7f7f5";
            ctx.fillRect(0, 0, width, height);

            // fine paper grid
            ctx.strokeStyle = "rgba(22,22,22,0.05)";
            ctx.lineWidth = 1;
            for (let x = 0; x < width; x += 32) {
                ctx.beginPath();
                ctx.moveTo(x, 0);
                ctx.lineTo(x, height);
                ctx.stroke();
            }
            for (let y = 0; y < height; y += 32) {
                ctx.beginPath();
                ctx.moveTo(0, y);
                ctx.lineTo(width, y);
                ctx.stroke();
            }

            const fillWrapped = (text, x, y, gap) => {
                ctx.fillText(text, x, y);
                ctx.fillText(text, x + gap, y);
                ctx.fillText(text, x - gap, y);
            };

            ctx.fillStyle = "#161616";
            ctx.textBaseline = "alphabetic";
            ctx.font = '800 150px "ShopifyInter", "Helvetica Neue", "Arial Narrow", sans-serif';
            ctx.save();
            ctx.translate(0, 0);
            fillWrapped("DEEPTRACER", 10, 148, 780);
            fillWrapped("DEEPTRACER", 10, 478, 780);
            ctx.restore();

            // inverted ticker band
            ctx.fillStyle = "#161616";
            ctx.fillRect(0, 198, width, 92);
            ctx.fillStyle = "#f7f7f5";
            ctx.font = '700 34px "ShopifyInter", "Helvetica Neue", sans-serif';
            fillWrapped("PYTHON · AST · TRACER · TUTOR · NETBRICK · ", -20, 256, 820);

            // accent bands
            ctx.fillStyle = "#dccbf5";
            ctx.fillRect(0, 322, width, 30);
            ctx.fillStyle = "#161616";
            ctx.font = '700 18px "ShopifyInter", "Helvetica Neue", sans-serif';
            fillWrapped(
                "LOCAL ANALYSIS · NO CLOUD REQUIRED · SOURCE FIRST · ",
                -20,
                343,
                640,
            );

            ctx.fillStyle = "#cae5d7";
            ctx.fillRect(0, 382, width, 22);
            ctx.fillStyle = "#161616";
            ctx.font = '700 13px "ShopifyInter", "Helvetica Neue", sans-serif';
            fillWrapped(
                "AST / PERFORMANCE / MEMORY / TRACER / TUTOR / NETBRICK / ",
                -10,
                398,
                560,
            );

            ctx.fillStyle = "#161616";
            ctx.font = '800 88px "ShopifyInter", "Helvetica Neue", "Arial Narrow", sans-serif';
            fillWrapped("DEEPTRACER", 8, 218, 900);

            // speckle
            ctx.fillStyle = "rgba(22,22,22,0.16)";
            for (let i = 0; i < 900; i += 1) {
                const x = Math.random() * width;
                const y = Math.random() * height;
                const size = Math.random() < 0.85 ? 1 : 2;
                ctx.fillRect(x, y, size, size);
            }

            return canvas;
        }

        buildLandMask() {
            const width = 512;
            const height = 256;
            const canvas = document.createElement("canvas");
            canvas.width = width;
            canvas.height = height;
            const ctx = canvas.getContext("2d");
            ctx.fillStyle = "#000";
            ctx.fillRect(0, 0, width, height);
            ctx.fillStyle = "#fff";

            const blob = (points) => {
                ctx.beginPath();
                points.forEach(([x, y], index) => {
                    if (index === 0) ctx.moveTo(x, y);
                    else ctx.lineTo(x, y);
                });
                ctx.closePath();
                ctx.fill();
            };

            // North America
            blob([
                [58, 40], [100, 22], [155, 28], [178, 50], [168, 80],
                [148, 96], [132, 112], [112, 128], [98, 120], [90, 96],
                [72, 82], [52, 66],
            ]);
            // Greenland
            blob([[202, 22], [232, 18], [248, 38], [240, 62], [216, 66], [198, 48]]);
            // South America
            blob([
                [146, 132], [176, 126], [196, 146], [200, 174], [186, 202],
                [172, 232], [154, 224], [146, 196], [138, 168], [136, 146],
            ]);
            // Europe
            blob([
                [250, 44], [276, 34], [302, 44], [316, 62], [304, 82],
                [282, 92], [262, 82], [248, 66],
            ]);
            // Africa
            blob([
                [266, 92], [296, 84], [322, 96], [334, 122], [326, 154],
                [308, 184], [290, 200], [278, 180], [270, 150], [260, 118],
            ]);
            // Asia
            blob([
                [310, 38], [352, 24], [402, 30], [450, 46], [472, 70],
                [458, 96], [430, 118], [396, 132], [362, 126], [338, 106],
                [322, 82],
            ]);
            // Australia
            blob([
                [422, 172], [456, 164], [482, 178], [488, 200], [466, 216],
                [438, 212], [420, 194],
            ]);
            // Madagascar / islands
            blob([[340, 150], [352, 146], [356, 164], [346, 174], [338, 164]]);

            // soften the coast a little
            const softened = document.createElement("canvas");
            softened.width = width;
            softened.height = height;
            const sctx = softened.getContext("2d");
            sctx.filter = "blur(1.6px)";
            sctx.drawImage(canvas, 0, 0);
            return softened;
        }

        buildParticles() {
            const seeds = [
                [0.16, 0.31], [0.19, 0.37], [0.22, 0.29], [0.26, 0.42],
                [0.29, 0.35], [0.34, 0.55], [0.38, 0.48], [0.42, 0.33],
                [0.45, 0.39], [0.49, 0.47], [0.53, 0.28], [0.56, 0.36],
                [0.59, 0.53], [0.62, 0.44], [0.66, 0.31], [0.69, 0.57],
                [0.72, 0.38], [0.75, 0.64], [0.78, 0.42], [0.81, 0.55],
                [0.84, 0.35], [0.87, 0.47],
            ];
            this.particles = seeds.map(([lon, lat], index) => ({
                lon: lon * TAU,
                lat: (lat - 0.5) * Math.PI,
                phase: index * 0.73,
                size: 2.5 + (index % 3) * 1.4,
            }));
        }

        // ------------------------------------------------------------------
        // sizing + loop
        // ------------------------------------------------------------------

        resize() {
            const rect = this.canvas.getBoundingClientRect();
            const width = Math.max(320, Math.floor(rect.width));
            const height = Math.max(320, Math.floor(rect.height));
            if (this.canvas.width !== width) this.canvas.width = width;
            if (this.canvas.height !== height) this.canvas.height = height;
            const size = Math.min(width, height);
            const radius = Math.floor(size * 0.47);
            const box = Math.ceil(radius * 2 + 4);
            this.center = { x: width / 2, y: height * 0.49, r: radius };
            this.boxSize = box;
            if (!this.pixelBuffer || this.pixelBuffer.width !== box) {
                const buffer = document.createElement("canvas");
                buffer.width = box;
                buffer.height = box;
                this.pixelBuffer = buffer;
                this.pixelCtx = buffer.getContext("2d");
                this.imageData = this.pixelCtx.createImageData(box, box);
                this.texData = this.texture
                    .getContext("2d")
                    .getImageData(0, 0, this.texture.width, this.texture.height).data;
                this.maskData = this.land
                    .getContext("2d")
                    .getImageData(0, 0, this.land.width, this.land.height).data;
            }
        }

        bind() {
            this.resizeObserver = new ResizeObserver(() => this.resize());
            this.resizeObserver.observe(this.canvas);
            document.addEventListener("visibilitychange", () => {
                this.visible = !document.hidden;
                this.lastFrame = 0;
            });
        }

        loop(timestamp) {
            if (!this.running) return;
            this.raf = requestAnimationFrame(this.loop);
            if (!this.visible) return;
            if (this.canvas.offsetParent === null) return;
            if (timestamp - this.lastFrame < this.frameGap) return;
            const delta = Math.min(80, timestamp - (this.lastFrame || timestamp - 16));
            this.lastFrame = timestamp;
            if (!this.reduceMotion) {
                this.angle += (0.000045 + this.activity * 0.000035) * delta;
            }
            this.draw(timestamp);
        }

        // ------------------------------------------------------------------
        // draw
        // ------------------------------------------------------------------

        draw(timestamp) {
            const ctx = this.ctx;
            const { x: cx, y: cy, r } = this.center;
            ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);

            // orbital rings behind the sphere
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(-0.28);
            ctx.setLineDash([2, 7]);
            ctx.strokeStyle = "rgba(124,92,229,0.38)";
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.ellipse(0, 0, r * 1.12, r * 0.36, 0, 0, TAU);
            ctx.stroke();
            ctx.rotate(0.55);
            ctx.strokeStyle = "rgba(224,93,70,0.3)";
            ctx.beginPath();
            ctx.ellipse(0, 0, r * 1.2, r * 0.42, 0, 0, TAU);
            ctx.stroke();
            ctx.restore();

            // halo
            const halo = ctx.createRadialGradient(cx, cy, r * 0.72, cx, cy, r * 1.34);
            halo.addColorStop(0, "rgba(124,92,229,0.12)");
            halo.addColorStop(0.58, "rgba(124,92,229,0.06)");
            halo.addColorStop(1, "rgba(124,92,229,0)");
            ctx.fillStyle = halo;
            ctx.beginPath();
            ctx.arc(cx, cy, r * 1.34, 0, TAU);
            ctx.fill();

            this.drawSphere(timestamp);
            this.drawNetwork(timestamp);
            this.drawArcs(timestamp);
            this.drawRipples(timestamp);
        }

        drawSphere(timestamp) {
            const { x: cx, y: cy, r } = this.center;
            const box = this.boxSize;
            const half = box / 2;
            const data = this.imageData.data;
            const tex = this.texData;
            const mask = this.maskData;
            const texW = this.texture.width;
            const texH = this.texture.height;
            const maskW = this.land.width;
            const maskH = this.land.height;
            const cosT = Math.cos(-0.34);
            const sinT = Math.sin(-0.34);
            const cosA = Math.cos(this.angle);
            const sinA = Math.sin(this.angle);
            const lightX = -0.44;
            const lightY = 0.58;
            const lightZ = 0.69;
            const purple = [124, 92, 229];
            const indigo = [79, 107, 224];
            const cream = [236, 231, 220];
            const bob = this.reduceMotion ? 0 : Math.sin(timestamp * 0.00055) * 2;

            data.fill(0);
            for (let py = 0; py < box; py += 1) {
                const ny0 = (py - half) / half;
                for (let px = 0; px < box; px += 1) {
                    const nx0 = (px - half) / half;
                    const d2 = nx0 * nx0 + ny0 * ny0;
                    if (d2 >= 1) continue;

                    const nz0 = Math.sqrt(1 - d2);
                    const y1 = ny0 * cosT - nz0 * sinT;
                    const z1 = ny0 * sinT + nz0 * cosT;
                    const x1 = nx0 * cosA + z1 * sinA;
                    const z2 = -nx0 * sinA + z1 * cosA;

                    const lat = Math.asin(clamp(y1, -1, 1));
                    const lon = Math.atan2(x1, z2);
                    const u = ((lon / TAU + 0.5) % 1 + 1) % 1;
                    const v = clamp(lat / Math.PI + 0.5, 0, 1);
                    const tx = Math.min(texW - 1, Math.floor(u * texW));
                    const ty = Math.min(texH - 1, Math.floor(v * texH));
                    const ti = (ty * texW + tx) * 4;
                    const mx = Math.min(maskW - 1, Math.floor(u * maskW));
                    const my = Math.min(maskH - 1, Math.floor(v * maskH));
                    const maskValue = mask[(my * maskW + mx) * 4];

                    let red = tex[ti];
                    let green = tex[ti + 1];
                    let blue = tex[ti + 2];

                    if (maskValue > 34) {
                        const landMix = smoothstep(34, 168, maskValue) * 0.55;
                        const shadeA = 0.5 + 0.5 * Math.sin(u * TAU * 5.5 + v * 9);
                        const lr = mix(indigo[0], purple[0], shadeA);
                        const lg = mix(indigo[1], purple[1], shadeA);
                        const lb = mix(indigo[2], purple[2], shadeA);
                        red = mix(red, lr, landMix);
                        green = mix(green, lg, landMix);
                        blue = mix(blue, lb, landMix);
                        if (maskValue > 120 && maskValue < 196) {
                            red = mix(red, 220, 0.28);
                            green = mix(green, 205, 0.24);
                            blue = mix(blue, 255, 0.3);
                        }
                    }

                    const diffuse = Math.max(
                        0,
                        nx0 * lightX + ny0 * lightY + nz0 * lightZ,
                    );
                    const rim = Math.pow(1 - nz0, 3.2) * 0.42;
                    const scan = py % 7 === 0 ? 0.975 : 1;
                    const shade = (0.68 + diffuse * 0.46 + rim * 0.7) * scan;
                    red = clamp(red * shade + rim * 12, 0, 255);
                    green = clamp(green * shade + rim * 11, 0, 255);
                    blue = clamp(blue * shade + rim * 18, 0, 255);

                    const distance = Math.sqrt(d2);
                    const alpha = smoothstep(1, 0.985, distance) * 255;
                    const index = (py * box + px) * 4;
                    data[index] = red;
                    data[index + 1] = green;
                    data[index + 2] = blue;
                    data[index + 3] = alpha;
                }
            }

            this.pixelCtx.putImageData(this.imageData, 0, 0);
            const ctx = this.ctx;
            ctx.drawImage(
                this.pixelBuffer,
                cx - half,
                cy + bob - half,
                box,
                box,
            );

            // rim
            ctx.strokeStyle = "rgba(23,22,26,0.55)";
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.arc(cx, cy + bob, r, 0, TAU);
            ctx.stroke();

            // highlight crescent
            const glow = ctx.createRadialGradient(
                cx - r * 0.38,
                cy - r * 0.42,
                r * 0.05,
                cx - r * 0.38,
                cy - r * 0.42,
                r * 0.95,
            );
            glow.addColorStop(0, "rgba(255,255,255,0.32)");
            glow.addColorStop(0.45, "rgba(255,255,255,0.03)");
            glow.addColorStop(1, "rgba(255,255,255,0)");
            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy + bob, r - 1, 0, TAU);
            ctx.clip();
            ctx.fillStyle = glow;
            ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
            ctx.restore();
        }

        projectParticle(particle) {
            const { x: cx, y: cy, r } = this.center;
            const cosT = Math.cos(-0.34);
            const sinT = Math.sin(-0.34);
            const cosA = Math.cos(this.angle);
            const sinA = Math.sin(this.angle);
            const cosLat = Math.cos(particle.lat);
            const sx = cosLat * Math.sin(particle.lon + this.angle * 0.35);
            const sy = Math.sin(particle.lat);
            const sz = cosLat * Math.cos(particle.lon + this.angle * 0.35);
            const y1 = sy * cosT - sz * sinT;
            const z1 = sy * sinT + sz * cosT;
            const x1 = sx * cosA + z1 * sinA;
            const z2 = -sx * sinA + z1 * cosA;
            if (z2 <= 0.06) return null;
            return {
                x: cx + x1 * r * 0.99,
                y: cy + y1 * r * 0.99,
                depth: z2,
            };
        }

        drawNetwork(timestamp) {
            const ctx = this.ctx;
            const projected = [];
            ctx.save();
            ctx.globalCompositeOperation = "lighter";
            this.particles.forEach((particle, index) => {
                const point = this.projectParticle(particle);
                if (!point) return;
                projected.push({ ...point, index });
                const flicker =
                    0.5 +
                    0.5 *
                        Math.sin(timestamp * 0.0022 + particle.phase + this.angle * 3);
                const radius =
                    (particle.size + this.activity * 1.6) *
                    (0.65 + flicker * 0.55);
                const glow = ctx.createRadialGradient(
                    point.x,
                    point.y,
                    0,
                    point.x,
                    point.y,
                    radius * 4,
                );
                glow.addColorStop(0, `rgba(210,190,255,${0.85 * point.depth})`);
                glow.addColorStop(0.35, `rgba(154,124,255,${0.32 * point.depth})`);
                glow.addColorStop(1, "rgba(124,92,229,0)");
                ctx.fillStyle = glow;
                ctx.beginPath();
                ctx.arc(point.x, point.y, radius * 4, 0, TAU);
                ctx.fill();
                ctx.fillStyle = `rgba(245,241,255,${0.8 * point.depth})`;
                ctx.beginPath();
                ctx.arc(point.x, point.y, Math.max(0.8, radius * 0.45), 0, TAU);
                ctx.fill();
            });

            // connect a few nearby visible points
            ctx.lineWidth = 0.6;
            for (let i = 0; i < projected.length; i += 1) {
                for (let j = i + 1; j < projected.length; j += 1) {
                    const a = projected[i];
                    const b = projected[j];
                    if ((a.index + b.index) % 5 !== 0) continue;
                    const dx = a.x - b.x;
                    const dy = a.y - b.y;
                    const dist = Math.hypot(dx, dy);
                    if (dist > this.center.r * 0.9) continue;
                    ctx.strokeStyle = `rgba(190,164,255,${
                        0.16 * Math.min(a.depth, b.depth)
                    })`;
                    ctx.beginPath();
                    ctx.moveTo(a.x, a.y);
                    ctx.quadraticCurveTo(
                        (a.x + b.x) / 2 + dy * 0.18,
                        (a.y + b.y) / 2 - dx * 0.18,
                        b.x,
                        b.y,
                    );
                    ctx.stroke();
                }
            }
            ctx.restore();
        }

        drawArcs(timestamp) {
            const ctx = this.ctx;
            const { x: cx, y: cy, r } = this.center;
            const arcs = [
                {
                    color: "rgba(224,93,70,0.75)",
                    points: [-0.92, -0.6, -0.2, -1.42, 0.66, -0.78],
                    phase: 0,
                },
                {
                    color: "rgba(124,92,229,0.72)",
                    points: [-0.82, -0.34, 0.15, -1.5, 0.95, -0.56],
                    phase: 1.7,
                },
                {
                    color: "rgba(79,107,224,0.65)",
                    points: [-0.98, -0.16, -0.1, -1.24, 0.86, -0.24],
                    phase: 3.1,
                },
            ];
            ctx.save();
            ctx.globalCompositeOperation = "lighter";
            arcs.forEach((arc) => {
                const [sx, sy, cxp, cyp, ex, ey] = arc.points;
                const pulse = 0.68 + Math.sin(timestamp * 0.0016 + arc.phase) * 0.2;
                ctx.strokeStyle = arc.color;
                ctx.globalAlpha = pulse;
                ctx.lineWidth = 0.9;
                ctx.beginPath();
                ctx.moveTo(cx + sx * r, cy + sy * r);
                ctx.quadraticCurveTo(cx + cxp * r, cy + cyp * r, cx + ex * r, cy + ey * r);
                ctx.stroke();

                const tx = cx + ex * r;
                const ty = cy + ey * r;
                const glow = ctx.createRadialGradient(tx, ty, 0, tx, ty, 12);
                glow.addColorStop(0, "rgba(255,255,255,0.85)");
                glow.addColorStop(0.35, arc.color);
                glow.addColorStop(1, "rgba(255,255,255,0)");
                ctx.globalAlpha = 0.55;
                ctx.fillStyle = glow;
                ctx.beginPath();
                ctx.arc(tx, ty, 12, 0, TAU);
                ctx.fill();
            });
            ctx.restore();
        }

        drawRipples(timestamp) {
            if (!this.ripples.length) return;
            const ctx = this.ctx;
            const { x: cx, y: cy, r } = this.center;
            ctx.save();
            ctx.globalCompositeOperation = "lighter";
            this.ripples = this.ripples.filter((ripple) => {
                const age = (timestamp - ripple.start) / 900;
                if (age >= 1) return false;
                const radius = r * (0.2 + age * 0.95);
                ctx.strokeStyle = `rgba(196,170,255,${0.5 * (1 - age)})`;
                ctx.lineWidth = 1.4 * (1 - age) + 0.2;
                ctx.beginPath();
                ctx.arc(cx, cy, radius, 0, TAU);
                ctx.stroke();
                return true;
            });
            ctx.restore();
        }

        // ------------------------------------------------------------------
        // public API
        // ------------------------------------------------------------------

        pulse() {
            this.ripples.push({ start: performance.now() });
        }

        setActivity(value) {
            this.activity = clamp(Number(value) || 0, 0, 1);
        }

        destroy() {
            this.running = false;
            cancelAnimationFrame(this.raf);
            this.resizeObserver?.disconnect();
        }
    }

    window.PlanetGlobe = PlanetGlobe;
})();
