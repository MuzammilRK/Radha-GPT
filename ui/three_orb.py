"""A real 3D core for the interface, rendered with Three.js in a sandboxed frame.

The orb reflects the run state: violet while idle, cyan while working, amber
while waiting on a human, red on failure. It is decorative only — the same
state is always written in text next to it — and it respects reduced motion.
If the CDN is unreachable the CSS halo underneath stays visible, so the page
never shows an empty box.
"""

from __future__ import annotations

import json

import streamlit.components.v1 as components

STATES = {
    "idle": ("#7c5cff", "#22d3ee", 0.5),
    "listening": ("#22d3ee", "#7c5cff", 1.4),
    "thinking": ("#a855f7", "#22d3ee", 1.8),
    "speaking": ("#ff5ca8", "#7c5cff", 1.2),
    "approval": ("#fbbf24", "#ff5ca8", 0.9),
    "error": ("#f87171", "#fbbf24", 0.7),
}


def render(
    state: str = "idle",
    height: int = 300,
    *,
    label: str = "RADHA core",
    audio_b64: str | None = None,
    satellites: list[str] | None = None,
) -> None:
    """Draw the core. Pass ``audio_b64`` (an MP3 reply) to make it react to the voice."""
    primary, secondary, speed = STATES.get(state, STATES["idle"])
    config = json.dumps(
        {"primary": primary, "secondary": secondary, "speed": speed, "label": label,
         "satellites": list(satellites or [])}
    )
    audio = json.dumps(audio_b64 or "")
    html = """
<!doctype html>
<html><head><meta charset="utf-8"/>
<style>
  html,body{margin:0;height:100%;background:transparent;overflow:hidden;font-family:Inter,sans-serif}
  #stage{position:relative;width:100%;height:100%;min-height:180px;display:grid;place-items:center}
  #halo{position:absolute;width:62%;aspect-ratio:1;border-radius:50%;
        background:radial-gradient(circle at 50% 45%, rgba(124,92,255,.45), rgba(34,211,238,.12) 55%, transparent 70%);
        filter:blur(18px);animation:breathe 6s ease-in-out infinite}
  @keyframes breathe{0%,100%{transform:scale(.94);opacity:.75}50%{transform:scale(1.06);opacity:1}}
  #fallback{position:absolute;width:52%;aspect-ratio:1;border-radius:50%;
        background:conic-gradient(from 0deg,#7c5cff,#22d3ee,#ff5ca8,#7c5cff);
        filter:blur(14px);opacity:.35;animation:spin 16s linear infinite}
  @keyframes spin{to{transform:rotate(360deg)}}
  canvas{position:relative;z-index:2;display:block}
  #tag{position:absolute;bottom:6px;left:50%;transform:translateX(-50%);
       font:600 9px/1 'JetBrains Mono',monospace;letter-spacing:.28em;text-transform:uppercase;
       color:rgba(232,235,255,.55);z-index:3;white-space:nowrap}
  @media (prefers-reduced-motion: reduce){#halo,#fallback{animation:none}}
</style></head>
<body>
<div id="stage"><div id="halo"></div><div id="fallback"></div>
<canvas id="orb"></canvas><div id="tag">LABEL</div></div>
<script type="importmap">{"imports":{"three":"https://unpkg.com/three@0.161.0/build/three.module.js"}}</script>
<script type="module">
const CONFIG = CONFIG_JSON;
const AUDIO = AUDIO_B64;
const stage = document.getElementById('stage');
const canvas = document.getElementById('orb');
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
try {
  const THREE = await import('three');
  const renderer = new THREE.WebGLRenderer({canvas, alpha:true, antialias:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
  camera.position.set(0, 0, 6.2);

  const group = new THREE.Group();
  scene.add(group);

  const primary = new THREE.Color(CONFIG.primary);
  const secondary = new THREE.Color(CONFIG.secondary);

  // Core shell: a faceted sphere that catches the light.
  const core = new THREE.Mesh(
    new THREE.IcosahedronGeometry(1.42, 2),
    new THREE.MeshBasicMaterial({color: primary, transparent:true, opacity:0.10})
  );
  group.add(core);

  // Wireframe cage.
  const cage = new THREE.LineSegments(
    new THREE.WireframeGeometry(new THREE.IcosahedronGeometry(1.62, 2)),
    new THREE.LineBasicMaterial({color: primary, transparent:true, opacity:0.55})
  );
  group.add(cage);

  // Inner nucleus with additive glow.
  const nucleus = new THREE.Mesh(
    new THREE.IcosahedronGeometry(0.52, 3),
    new THREE.MeshBasicMaterial({color: secondary, transparent:true, opacity:0.55, blending:THREE.AdditiveBlending})
  );
  group.add(nucleus);

  // Particle halo.
  const count = 900;
  const positions = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const r = 2.05 + Math.random() * 0.85;
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos(2 * Math.random() - 1);
    positions[i*3] = r * Math.sin(phi) * Math.cos(theta);
    positions[i*3+1] = r * Math.sin(phi) * Math.sin(theta);
    positions[i*3+2] = r * Math.cos(phi);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  const particles = new THREE.Points(geometry, new THREE.PointsMaterial({
    color: secondary, size:0.026, transparent:true, opacity:0.75, blending:THREE.AdditiveBlending, depthWrite:false
  }));
  group.add(particles);

  // Orbital rings for depth.
  const ringMaterial = new THREE.MeshBasicMaterial({color: primary, transparent:true, opacity:0.35, side:THREE.DoubleSide});
  const ringA = new THREE.Mesh(new THREE.TorusGeometry(2.15, 0.006, 8, 160), ringMaterial);
  ringA.rotation.x = Math.PI / 2.6;
  group.add(ringA);
  const ringB = new THREE.Mesh(new THREE.TorusGeometry(2.5, 0.004, 8, 160), ringMaterial.clone());
  ringB.rotation.x = Math.PI / 1.7; ringB.rotation.y = 0.6;
  group.add(ringB);

  // Agent satellites orbiting the core.
  const satellites = CONFIG.satellites || [];
  const satGroup = new THREE.Group();
  group.add(satGroup);
  function makeLabel(text) {
    const c = document.createElement('canvas');
    c.width = 256; c.height = 64;
    const ctx = c.getContext('2d');
    ctx.font = 'bold 26px Inter, sans-serif';
    ctx.fillStyle = '#e8ebff';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 128, 32);
    const tex = new THREE.CanvasTexture(c);
    const mat = new THREE.SpriteMaterial({map: tex, transparent: true, depthWrite: false});
    const spr = new THREE.Sprite(mat);
    spr.scale.set(1.6, 0.4, 1);
    return spr;
  }
  satellites.forEach((name, i) => {
    const angle = (i / Math.max(1, satellites.length)) * Math.PI * 2;
    const radius = 3.0;
    const node = new THREE.Mesh(
      new THREE.SphereGeometry(0.16, 16, 16),
      new THREE.MeshBasicMaterial({color: secondary, transparent: true, opacity: 0.9})
    );
    node.position.set(Math.cos(angle) * radius, 0, Math.sin(angle) * radius);
    satGroup.add(node);
    const lbl = makeLabel(name);
    lbl.position.copy(node.position);
    lbl.position.y += 0.35;
    satGroup.add(lbl);
  });

  let pointer = {x:0, y:0};
  let dragging = false;
  let boost = 0;
  stage.addEventListener('pointerdown', (e) => { dragging = true; boost = 1; });
  stage.addEventListener('pointerup', () => { dragging = false; });
  stage.addEventListener('pointermove', (e) => {
    const rect = stage.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    pointer.y = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    if (dragging) { group.rotation.y += (e.movementX || 0) * 0.01; group.rotation.x += (e.movementY || 0) * 0.01; }
  });
  stage.addEventListener('pointerleave', () => { pointer.x = 0; pointer.y = 0; dragging = false; });
  stage.addEventListener('touchmove', (e) => {
    if (!e.touches.length) return;
    const rect = stage.getBoundingClientRect();
    const touch = e.touches[0];
    pointer.x = ((touch.clientX - rect.left) / rect.width - 0.5) * 2;
    pointer.y = ((touch.clientY - rect.top) / rect.height - 0.5) * 2;
  }, {passive:true});

  function resize() {
    const w = stage.clientWidth, h = stage.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  resize();
  window.addEventListener('resize', resize);

  const clock = new THREE.Clock();
  const speed = reduced ? 0.15 : CONFIG.speed;
  // The orb no longer plays audio itself; the page owns speech playback so a
  // reply is never spoken twice.
  let energy = 0;
  function frame() {
    const t = clock.getElapsedTime();
    group.rotation.y += 0.0022 * speed;
    group.rotation.x = 0.18 + Math.sin(t * 0.35) * 0.05;
    boost *= 0.92;
    const pulse = 1 + Math.sin(t * (1.1 * speed)) * 0.035 + energy * 0.22 + boost * 0.18;
    cage.scale.setScalar(pulse);
    core.scale.setScalar(1 + Math.sin(t * 0.8 * speed) * 0.02);
    nucleus.scale.setScalar(1 + Math.sin(t * 2.1 * speed) * 0.12 + energy * 0.5);
    particles.rotation.y -= 0.0009 * speed;
    satGroup.rotation.y += 0.0015 * speed;
    particles.rotation.z += 0.0004 * speed;
    ringA.rotation.z = t * 0.12 * speed;
    ringB.rotation.z = -t * 0.09 * speed;
    group.rotation.y += (pointer.x * 0.002 - group.rotation.y % 0.0001) * 0;
    camera.position.x += (pointer.x * 0.55 - camera.position.x) * 0.05;
    camera.position.y += (-pointer.y * 0.4 - camera.position.y) * 0.05;
    camera.lookAt(0, 0, 0);
    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }
  frame();
} catch (error) {
  // CDN blocked or WebGL unavailable: keep the CSS halo, hide the canvas.
  canvas.style.display = 'none';
}
</script>
</body></html>
"""
    html = (
        html.replace("CONFIG_JSON", config)
        .replace("AUDIO_B64", audio)
        .replace("LABEL", label)
    )
    components.html(html, height=height, scrolling=False)
