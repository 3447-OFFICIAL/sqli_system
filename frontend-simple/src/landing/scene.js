// An original "inline appliance": six plates that stack into one unit and come apart as the page scrolls.
import * as THREE from 'three';

export const LAYERS = 6;
const ACCENT = 0xffb547;

function screenTexture() {
  const c = document.createElement('canvas');
  c.width = 512; c.height = 640;
  const g = c.getContext('2d');
  g.fillStyle = '#050505'; g.fillRect(0, 0, 512, 640);
  g.strokeStyle = '#ffb547'; g.lineWidth = 18; g.lineJoin = 'miter';
  g.beginPath(); // shield
  g.moveTo(256, 130); g.lineTo(390, 185); g.lineTo(390, 320); g.quadraticCurveTo(370, 430, 256, 500);
  g.quadraticCurveTo(142, 430, 122, 320); g.lineTo(122, 185); g.closePath(); g.stroke();
  g.fillStyle = '#ffb547'; g.font = 'bold 120px monospace'; g.textAlign = 'center'; g.fillText("';", 256, 350);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function slab(w, h, d, material, r = 0.16) {
  const s = new THREE.Shape();
  const x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y);
  s.lineTo(x + w - r, y); s.quadraticCurveTo(x + w, y, x + w, y + r);
  s.lineTo(x + w, y + h - r); s.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  s.lineTo(x + r, y + h); s.quadraticCurveTo(x, y + h, x, y + h - r);
  s.lineTo(x, y + r); s.quadraticCurveTo(x, y, x + r, y);
  const geo = new THREE.ExtrudeGeometry(s, { depth: d, bevelThickness: 0.025, bevelSize: 0.025, bevelSegments: 2 });
  geo.translate(0, 0, -d / 2);
  return new THREE.Mesh(geo, material);
}

function build() {
  const shell = new THREE.MeshStandardMaterial({ color: 0x3a3c40, metalness: 0.65, roughness: 0.42 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x151618, metalness: 0.5, roughness: 0.55 });
  const board = new THREE.MeshStandardMaterial({ color: 0x1d2a24, metalness: 0.3, roughness: 0.6 });
  const accent = new THREE.MeshStandardMaterial({ color: ACCENT, emissive: ACCENT, emissiveIntensity: 0.45 });
  const unit = new THREE.Group();

  const layers = Array.from({ length: LAYERS }, (_, i) => {
    const layer = new THREE.Group();
    const outer = i === 0 || i === LAYERS - 1;
    layer.add(slab(2.2, 3.1, outer ? 0.16 : 0.07, outer ? shell : board));
    if (!outer) {
      // parts on each board, laid out differently per layer
      for (let k = 0; k < 9; k++) {
        const chip = new THREE.Mesh(new THREE.BoxGeometry(0.18 + ((k * i) % 3) * 0.12, 0.16 + (k % 2) * 0.14, 0.07), dark);
        chip.position.set(((k * 7 + i * 3) % 9 - 4) * 0.2, ((k * 5 + i) % 11 - 5) * 0.23, 0.08);
        layer.add(chip);
      }
      const trace = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.03, 0.02), accent);
      trace.position.set(0, -1.25 + i * 0.1, 0.06);
      layer.add(trace);
    }
    unit.add(layer);
    return layer;
  });

  const front = layers[0];
  const screen = new THREE.Mesh(new THREE.PlaneGeometry(1.86, 2.2),
    new THREE.MeshBasicMaterial({ map: screenTexture(), toneMapped: false }));
  screen.position.set(0, 0.3, 0.115);
  const button = new THREE.Mesh(new THREE.CylinderGeometry(0.19, 0.19, 0.09, 40), accent);
  button.rotation.x = Math.PI / 2;
  button.position.set(-0.65, -1.15, 0.13);
  const small = new THREE.Mesh(new THREE.TorusGeometry(0.11, 0.03, 12, 32), shell);
  small.position.set(0.7, -1.15, 0.13);
  front.add(screen, button, small);
  const strip = new THREE.Mesh(new THREE.BoxGeometry(0.05, 1.4, 0.09), accent);
  strip.position.set(1.13, 0.2, 0);
  front.add(strip);
  return { unit, layers };
}

/** Draws into `canvas`; `pose()` returns {x, y, rx, ry, rz, scale, explode} for the current scroll position. */
export function startScene(canvas, pose, calm) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  camera.position.z = 11;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x101010, 1.6));
  const key = new THREE.DirectionalLight(0xffffff, 2.6);
  key.position.set(4, 5, 6);
  const rim = new THREE.DirectionalLight(ACCENT, 2.2);
  rim.position.set(-6, -2, -3);
  scene.add(key, rim);
  const { unit, layers } = build();
  scene.add(unit);

  const resize = () => {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(window.innerWidth, window.innerHeight, false);
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
  };
  resize();
  window.addEventListener('resize', resize);

  const now = { ...pose() };
  let frame = requestAnimationFrame(function draw(time) {
    const to = pose();
    for (const k in to) now[k] += (to[k] - now[k]) * (calm ? 1 : 0.09);
    const sway = calm ? 0 : Math.sin(time / 1600);
    // half the visible width at z = 0, so x is a share of the screen on any aspect ratio
    const half = Math.tan(THREE.MathUtils.degToRad(16)) * camera.position.z * camera.aspect;
    unit.position.set(now.x * half, now.y + sway * 0.05, 0);
    unit.rotation.set(now.rx + sway * 0.03, now.ry + sway * 0.08, now.rz);
    unit.scale.setScalar(now.scale);
    layers.forEach((layer, i) => { layer.position.z = ((LAYERS - 1) / 2 - i) * (0.11 + now.explode * 0.62); });
    renderer.render(scene, camera);
    frame = requestAnimationFrame(draw);
  });

  return () => {
    cancelAnimationFrame(frame);
    window.removeEventListener('resize', resize);
    scene.traverse((o) => {
      o.geometry?.dispose();
      o.material?.map?.dispose();
      o.material?.dispose();
    });
    renderer.dispose();
  };
}
