// The path of a query through the system, as six plates. Both home page 3D scenes use it.
// Y is up, the screen's top edge is -Z, and the sizes match what the scenes' cameras were tuned for.
import * as THREE from "three";

const WIDTH = 0.062;
const DEPTH = 0.09;
const PLATE = 0.0025;
const GREEN = 0x4ade9a;
const RED = 0xff4d5e;

const solid = (color, glow = 0) =>
  new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: glow, roughness: 0.45, metalness: 0.4 });

function add(group, geometry, material, x, y, z) {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.position.set(x, y, z);
  group.add(mesh);
  return mesh;
}

const box = (group, w, h, d, material, x, z) =>
  add(group, new THREE.BoxGeometry(w, h, d), material, x, PLATE / 2 + h / 2, z);

function plateGeometry() {
  const x = WIDTH / 2;
  const z = DEPTH / 2;
  const r = 0.006;
  const shape = new THREE.Shape();
  shape.moveTo(-x + r, -z);
  shape.lineTo(x - r, -z);
  shape.quadraticCurveTo(x, -z, x, -z + r);
  shape.lineTo(x, z - r);
  shape.quadraticCurveTo(x, z, x - r, z);
  shape.lineTo(-x + r, z);
  shape.quadraticCurveTo(-x, z, -x, z - r);
  shape.lineTo(-x, -z + r);
  shape.quadraticCurveTo(-x, -z, -x + r, -z);
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: PLATE, bevelEnabled: false });
  return geometry.rotateX(-Math.PI / 2).translate(0, -PLATE / 2, 0);
}

function layer(name, y, detail) {
  const group = new THREE.Group();
  group.name = name;
  group.position.y = y;
  // matte, or the hero's lamps turn it flat grey
  const finish = new THREE.MeshStandardMaterial({ color: 0x0b0e11, roughness: 0.9, metalness: 0.1 });
  const plate = add(group, plateGeometry(), finish, 0, 0, 0);
  plate.userData.keepFinish = true;
  plate.add(new THREE.LineSegments(
    new THREE.EdgesGeometry(plate.geometry, 30),
    new THREE.LineBasicMaterial({ color: GREEN, transparent: true, opacity: 0.6 }),
  ));
  detail(group);
  return group;
}

// what the operator sees: statements with their verdicts
function logTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 640;
  const paint = canvas.getContext("2d");
  paint.fillStyle = "#04080a";
  paint.fillRect(0, 0, 512, 640);
  paint.font = "bold 30px monospace";
  paint.fillStyle = "#4ade9a";
  paint.fillText("DECISION LOG", 32, 56);
  paint.font = "24px monospace";
  [
    ["SELECT name FROM users", false],
    ["UPDATE cart SET qty=2", false],
    ["' OR 1=1 --", true],
    ["SELECT * FROM orders", false],
    ["1 UNION SELECT pass", true],
    ["INSERT INTO visits", false],
  ].forEach(([statement, blocked], row) => {
    const y = 130 + row * 84;
    paint.fillStyle = blocked ? "#ff4d5e" : "#4ade9a";
    paint.fillText(blocked ? "BLOCKED" : "ALLOWED", 32, y);
    paint.fillStyle = "#c8d1d9";
    paint.fillText(statement, 32, y + 32);
  });
  const texture = new THREE.CanvasTexture(canvas);
  texture.flipY = false; // the same as the hero's video, which shares this screen
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

export function buildInspectionStack() {
  const stack = new THREE.Group();
  const step = 0.0048;
  const top = 0.039;

  stack.add(
    layer("console", top, (group) => {
      const face = new THREE.PlaneGeometry(0.052, 0.065).rotateX(-Math.PI / 2);
      face.attributes.uv.array.forEach((value, i, uv) => { if (i % 2) uv[i] = 1 - value; });
      const screen = add(
        group,
        face,
        new THREE.MeshBasicMaterial({ map: logTexture(), toneMapped: false }),
        0, PLATE / 2 + 0.0002, -0.006,
      );
      screen.name = "screen";
      [[GREEN, -0.018], [RED, 0.018]].forEach(([color, x]) =>
        add(group, new THREE.CylinderGeometry(0.004, 0.004, 0.0012, 24), solid(color, 0.6), x, PLATE / 2 + 0.0006, 0.035),
      );
    }),

    layer("modes", top - step, (group) => {
      // two switches: observe (green) and block (red)
      [[GREEN, -0.02, 0.008], [RED, 0.012, -0.008]].forEach(([color, z, knob]) => {
        box(group, 0.036, 0.0008, 0.016, solid(0x2b333c), 0, z);
        add(group, new THREE.CylinderGeometry(0.006, 0.006, 0.0018, 24), solid(color, 0.7), knob, PLATE / 2 + 0.0015, z);
      });
    }),

    layer("proxy", top - 2 * step, (group) => {
      // statements queueing through a gate; one of them is not let through
      [-0.018, 0, 0.018].forEach((x, lane) => {
        box(group, 0.0012, 0.0004, 0.07, solid(0x3a444f), x, 0);
        [-0.028, -0.014, 0.018, 0.03].forEach((z, i) => {
          const attack = lane === 1 && i === 2;
          box(group, 0.008, 0.0018, 0.007, solid(attack ? RED : GREEN, 0.5), x, z);
        });
      });
      box(group, 0.056, 0.002, 0.004, solid(0x9aa6b2), 0, 0.002);
    }),

    layer("model", top - 3 * step, (group) => {
      // the classifier: three columns of nodes, fully joined
      const columns = [3, 4, 2].map((count, c) =>
        Array.from({ length: count }, (_, i) =>
          new THREE.Vector3((c - 1) * 0.021, PLATE / 2 + 0.0012, (i - (count - 1) / 2) * 0.018)));
      const joins = [];
      columns.slice(1).forEach((column, c) =>
        column.forEach((to) => columns[c].forEach((from) => joins.push(from, to))));
      group.add(new THREE.LineSegments(
        new THREE.BufferGeometry().setFromPoints(joins),
        new THREE.LineBasicMaterial({ color: GREEN, transparent: true, opacity: 0.55 }),
      ));
      columns.flat().forEach((at) =>
        add(group, new THREE.SphereGeometry(0.0028, 16, 12), solid(GREEN, 0.7), at.x, at.y, at.z));
    }),

    layer("allowlist", top - 4 * step, (group) => {
      // known query shapes are lit, unknown ones are dark
      for (let row = 0; row < 6; row += 1) {
        for (let col = 0; col < 4; col += 1) {
          const known = (row * 3 + col * 5) % 7 !== 0;
          box(group, 0.01, 0.0012, 0.01, solid(known ? GREEN : 0x39424c, known ? 0.35 : 0),
            (col - 1.5) * 0.013, (row - 2.5) * 0.013);
        }
      }
    }),

    layer("log", top - 5 * step, (group) => {
      // a database: discs on top of each other
      [0, 1, 2].forEach((i) =>
        add(group, new THREE.CylinderGeometry(0.022, 0.022, 0.0011, 40), solid(i === 2 ? GREEN : 0x56636f, i === 2 ? 0.35 : 0),
          0, PLATE / 2 + 0.0007 + i * 0.0015, 0));
    }),
  );
  return stack;
}
