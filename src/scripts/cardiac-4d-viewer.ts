import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

type OrganKey = 'lv' | 'myo' | 'rv';
type PathologyKey = 'NOR' | 'MINF' | 'DCM';

interface Cardiac4DData {
  meta: {
    patientId: string;
    realGroup: string;
    realEF: number;
    frames: number;
    edIdx: number;
    esIdx: number;
    quantScale: number;
  };
  faces: Record<OrganKey, number[]>;
  modes: Record<
    PathologyKey,
    {
      ef: number;
      lvCurve: number[];
      frames: Record<OrganKey, number[][]>;
    }
  >;
}

const PATHOLOGY_LABELS: Record<PathologyKey, string> = {
  NOR: 'NOR 正常',
  MINF: 'MINF 心梗',
  DCM: 'DCM 扩心病',
};

function decodeFrames(rawFrames: number[][], quantScale: number): Float32Array[] {
  const inv = 1 / quantScale;
  return rawFrames.map((arr) => {
    const out = new Float32Array(arr.length);
    for (let i = 0; i < arr.length; i++) {
      out[i] = arr[i] * inv;
    }
    return out;
  });
}

function mountViewer(root: HTMLElement) {
  const src = root.dataset.modelSrc;
  const stage = root.querySelector<HTMLElement>('[data-c4d-stage]');
  const statusEl = root.querySelector<HTMLElement>('[data-c4d-status]');
  const hudTitle = root.querySelector<HTMLElement>('[data-c4d-hud-title]');
  const hudMeta = root.querySelector<HTMLElement>('[data-c4d-hud-meta]');
  const playBtn = root.querySelector<HTMLButtonElement>('[data-c4d-play]');
  const speedBtn = root.querySelector<HTMLButtonElement>('[data-c4d-speed]');
  const spinBtn = root.querySelector<HTMLButtonElement>('[data-c4d-spin]');
  const scrubber = root.querySelector<HTMLInputElement>('[data-c4d-scrubber]');
  const modeButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-c4d-mode]'));
  const organButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-c4d-organ]'));

  if (!src || !stage) return;

  let disposed = false;

  fetch(src)
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json() as Promise<Cardiac4DData>;
    })
    .then((data) => {
      if (disposed) return;
      if (statusEl) statusEl.hidden = true;
      initScene(data);
    })
    .catch(() => {
      if (statusEl) {
        statusEl.textContent =
          '未检测到 4D 模型数据包：请在 Colab 运行第四课导出 JSON 后放入 public/models/ 目录。';
        statusEl.hidden = false;
      }
    });

  function initScene(data: Cardiac4DData) {
    const width = stage!.clientWidth || 720;
    const height = stage!.clientHeight || 440;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0f1419);

    const camera = new THREE.PerspectiveCamera(36, width / height, 0.5, 1500);
    camera.up.set(0, 0, 1);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    stage!.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 55;
    controls.maxDistance = 320;
    controls.autoRotate = true;
    controls.autoRotateSpeed = 1.2;

    // 医学影棚三点布光
    scene.add(new THREE.AmbientLight(0xdbe7f5, 0.65));
    const keyLight = new THREE.DirectionalLight(0xfff1e6, 1.8);
    keyLight.position.set(90, -100, 120);
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x7cc4fa, 1.1);
    rimLight.position.set(-110, 110, 60);
    scene.add(rimLight);

    const fillLight = new THREE.DirectionalLight(0xffb4a2, 0.65);
    fillLight.position.set(0, 80, -90);
    scene.add(fillLight);

    // 预解码所有病理与器官的每帧 Float32 顶点
    const decoded: Record<PathologyKey, Record<OrganKey, Float32Array[]>> = {
      NOR: { lv: [], myo: [], rv: [] },
      MINF: { lv: [], myo: [], rv: [] },
      DCM: { lv: [], myo: [], rv: [] },
    };
    const availableModes = (Object.keys(data.modes) as PathologyKey[]).filter(
      (k) => Boolean(data.modes[k]),
    );
    for (const mode of availableModes) {
      for (const organ of ['lv', 'myo', 'rv'] as OrganKey[]) {
        decoded[mode][organ] = decodeFrames(data.modes[mode].frames[organ], data.meta.quantScale);
      }
    }

    let currentMode: PathologyKey = availableModes.includes('NOR') ? 'NOR' : availableModes[0];
    let playing = true;
    const speeds = [0.5, 1.0, 1.5];
    let speedIdx = 1;
    let phaseFloat = 0; // [0, frames)
    const baseFps = 14;

    const materials: Record<OrganKey, THREE.MeshPhysicalMaterial> = {
      lv: new THREE.MeshPhysicalMaterial({
        color: 0xe63946,
        roughness: 0.28,
        metalness: 0.02,
        clearcoat: 0.4,
        side: THREE.DoubleSide,
      }),
      myo: new THREE.MeshPhysicalMaterial({
        color: 0xf29ca3,
        roughness: 0.42,
        metalness: 0.0,
        transparent: true,
        opacity: 0.3,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
      rv: new THREE.MeshPhysicalMaterial({
        color: 0x4ea8de,
        roughness: 0.35,
        metalness: 0.0,
        transparent: true,
        opacity: 0.38,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    };

    const geometries: Record<OrganKey, THREE.BufferGeometry> = {} as Record<
      OrganKey,
      THREE.BufferGeometry
    >;
    const meshes: Record<OrganKey, THREE.Mesh> = {} as Record<OrganKey, THREE.Mesh>;

    for (const organ of ['lv', 'myo', 'rv'] as OrganKey[]) {
      const geo = new THREE.BufferGeometry();
      const firstVerts = new Float32Array(decoded[currentMode][organ][0]);
      geo.setAttribute('position', new THREE.BufferAttribute(firstVerts, 3));
      geo.setIndex(data.faces[organ]);
      geo.computeVertexNormals();
      const mesh = new THREE.Mesh(geo, materials[organ]);
      mesh.renderOrder = organ === 'lv' ? 1 : 2;
      scene.add(mesh);
      geometries[organ] = geo;
      meshes[organ] = mesh;
    }

    // 根据 3D 心脏包围盒自动居中并设定最佳镜头距离，确保完整呈现不裁边
    const box = new THREE.Box3();
    for (const organ of ['lv', 'myo', 'rv'] as OrganKey[]) {
      box.expandByObject(meshes[organ]);
    }
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const fitDist = Math.max(160, sphere.radius * 3.1);
    controls.target.copy(sphere.center);
    camera.position.set(
      sphere.center.x + fitDist * 0.72,
      sphere.center.y - fitDist * 0.62,
      sphere.center.z + fitDist * 0.34,
    );
    controls.minDistance = sphere.radius * 1.3;
    controls.maxDistance = sphere.radius * 6.5;
    controls.update();

    if (scrubber) {
      scrubber.max = String(Math.max(0, data.meta.frames - 1));
      scrubber.value = '0';
    }

    function updateHud(frameIdx: number) {
      const modeInfo = data.modes[currentMode];
      if (hudTitle) {
        hudTitle.textContent = `${data.meta.patientId} · ${PATHOLOGY_LABELS[currentMode]}`;
      }
      if (hudMeta) {
        hudMeta.textContent = `推演 EF ${modeInfo.ef.toFixed(1)}%（真实 ${data.meta.realEF.toFixed(1)}%）· 帧 ${frameIdx + 1}/${data.meta.frames}`;
      }
    }

    function applyPhase(pFloat: number) {
      const n = data.meta.frames;
      const f0 = ((Math.floor(pFloat) % n) + n) % n;
      const f1 = (f0 + 1) % n;
      const alpha = pFloat - Math.floor(pFloat);

      for (const organ of ['lv', 'myo', 'rv'] as OrganKey[]) {
        const a = decoded[currentMode][organ][f0];
        const b = decoded[currentMode][organ][f1];
        const posAttr = geometries[organ].getAttribute('position') as THREE.BufferAttribute;
        const dst = posAttr.array as Float32Array;
        const invAlpha = 1 - alpha;
        for (let i = 0; i < dst.length; i++) {
          dst[i] = a[i] * invAlpha + b[i] * alpha;
        }
        posAttr.needsUpdate = true;
        geometries[organ].computeVertexNormals();
      }
      if (scrubber) scrubber.value = String(f0);
      updateHud(f0);
    }

    // 交互绑定
    for (const btn of modeButtons) {
      const m = btn.dataset.c4dMode as PathologyKey;
      btn.setAttribute('aria-pressed', String(m === currentMode));
      btn.addEventListener('click', () => {
        if (!data.modes[m]) return;
        currentMode = m;
        for (const b of modeButtons) {
          b.setAttribute('aria-pressed', String(b.dataset.c4dMode === currentMode));
        }
        applyPhase(phaseFloat);
      });
    }

    for (const btn of organButtons) {
      const organ = btn.dataset.c4dOrgan as OrganKey;
      btn.setAttribute('aria-pressed', 'true');
      btn.addEventListener('click', () => {
        const next = !meshes[organ].visible;
        meshes[organ].visible = next;
        btn.setAttribute('aria-pressed', String(next));
      });
    }

    playBtn?.addEventListener('click', () => {
      playing = !playing;
      playBtn.textContent = playing ? '暂停' : '播放';
    });

    speedBtn?.addEventListener('click', () => {
      speedIdx = (speedIdx + 1) % speeds.length;
      speedBtn.textContent = `${speeds[speedIdx]}×`;
    });

    spinBtn?.addEventListener('click', () => {
      controls.autoRotate = !controls.autoRotate;
      spinBtn.setAttribute('aria-pressed', String(controls.autoRotate));
    });

    scrubber?.addEventListener('input', () => {
      playing = false;
      if (playBtn) playBtn.textContent = '播放';
      phaseFloat = Number(scrubber.value) || 0;
      applyPhase(phaseFloat);
    });

    const resizeObserver = new ResizeObserver(() => {
      if (!stage) return;
      const w = stage.clientWidth;
      const h = stage.clientHeight;
      if (w > 0 && h > 0) {
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
      }
    });
    resizeObserver.observe(stage!);

    applyPhase(0);
    let lastTime = performance.now();

    function animate(now: number) {
      if (disposed) return;
      requestAnimationFrame(animate);
      const dt = Math.min((now - lastTime) / 1000, 0.1);
      lastTime = now;
      if (playing) {
        phaseFloat = (phaseFloat + dt * baseFps * speeds[speedIdx]) % data.meta.frames;
        applyPhase(phaseFloat);
      }
      controls.update();
      renderer.render(scene, camera);
    }
    requestAnimationFrame(animate);
  }
}

export function initCardiac4DViewers() {
  const roots = document.querySelectorAll<HTMLElement>('[data-c4d-viewer]');
  roots.forEach((root) => {
    if (root.dataset.c4dMounted === '1') return;
    root.dataset.c4dMounted = '1';
    mountViewer(root);
  });
}

initCardiac4DViewers();
