import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

type PathologyKey = 'NOR' | 'MINF' | 'DCM';

interface DriverData {
  meta: {
    patientId: string;
    realGroup: string;
    realEF: number;
    frames: number;
    edIdx: number;
    esIdx: number;
  };
  modes: Record<
    PathologyKey,
    {
      ef: number;
      lvCurve: number[];
      volRatio: number[];
      radScale: number[];
      longScale: number[];
    }
  >;
}

const PATHOLOGY_LABELS: Record<PathologyKey, string> = {
  NOR: 'NOR 正常',
  MINF: 'MINF 心梗',
  DCM: 'DCM 扩心病',
};

const PART_STYLES: Record<
  string,
  { color: number; roughness: number; clearcoat?: number; opacity?: number; group: string }
> = {
  'ventricular-wall': { color: 0xa62630, roughness: 0.36, clearcoat: 0.35, group: 'ventricle' },
  'left-ventricle': { color: 0xe61c2e, roughness: 0.22, clearcoat: 0.5, group: 'ventricle' },
  'right-ventricle': { color: 0x2b6cb0, roughness: 0.28, clearcoat: 0.35, group: 'ventricle' },
  'left-coronary': { color: 0xef3b3b, roughness: 0.24, clearcoat: 0.55, group: 'coronary' },
  'right-coronary': { color: 0xe03131, roughness: 0.24, clearcoat: 0.55, group: 'coronary' },
  'left-atrium': { color: 0x8a2432, roughness: 0.4, clearcoat: 0.25, group: 'atrium' },
  'right-atrium': { color: 0x4a4d7c, roughness: 0.42, clearcoat: 0.25, group: 'atrium' },
  'ascending-aorta': { color: 0xc93b3b, roughness: 0.3, clearcoat: 0.4, group: 'artery' },
  'aortic-arch': { color: 0xc23838, roughness: 0.32, clearcoat: 0.35, group: 'artery' },
  'pulmonary-trunk': { color: 0x3b66a8, roughness: 0.34, clearcoat: 0.3, group: 'artery' },
  'superior-vena-cava': { color: 0x2f548c, roughness: 0.36, clearcoat: 0.25, group: 'vein' },
};

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

/** 0..1 应变值映射到蓝-青-黄-红热力图 RGB */
function strainToRgb(v: number, out: [number, number, number]) {
  const t = Math.max(0, Math.min(1, v));
  if (t < 0.33) {
    const k = t / 0.33;
    out[0] = 0.14 + 0.08 * k;
    out[1] = 0.34 + 0.48 * k;
    out[2] = 0.78 + 0.14 * k;
  } else if (t < 0.66) {
    const k = (t - 0.33) / 0.33;
    out[0] = 0.22 + 0.76 * k;
    out[1] = 0.82 + 0.04 * k;
    out[2] = 0.92 - 0.72 * k;
  } else {
    const k = (t - 0.66) / 0.34;
    out[0] = 0.98 - 0.06 * k;
    out[1] = 0.86 - 0.72 * k;
    out[2] = 0.2 - 0.08 * k;
  }
}

interface DeformableMesh {
  name: string;
  group: string;
  mesh: THREE.Mesh;
  material: THREE.MeshPhysicalMaterial;
  basePos: Float32Array;
  colorAttr?: THREE.BufferAttribute;
}

function mountViewer(root: HTMLElement) {
  const glbSrc = root.dataset.glbSrc;
  const driverSrc = root.dataset.driverSrc;
  const stage = root.querySelector<HTMLElement>('[data-c4d-stage]');
  const statusEl = root.querySelector<HTMLElement>('[data-c4d-status]');
  const hudTitle = root.querySelector<HTMLElement>('[data-c4d-hud-title]');
  const hudMeta = root.querySelector<HTMLElement>('[data-c4d-hud-meta]');
  const sparkPath = root.querySelector<SVGPathElement>('[data-c4d-spark-path]');
  const sparkDot = root.querySelector<SVGCircleElement>('[data-c4d-spark-dot]');
  const playBtn = root.querySelector<HTMLButtonElement>('[data-c4d-play]');
  const speedBtn = root.querySelector<HTMLButtonElement>('[data-c4d-speed]');
  const spinBtn = root.querySelector<HTMLButtonElement>('[data-c4d-spin]');
  const xrayBtn = root.querySelector<HTMLButtonElement>('[data-c4d-xray]');
  const heatBtn = root.querySelector<HTMLButtonElement>('[data-c4d-heat]');
  const coroBtn = root.querySelector<HTMLButtonElement>('[data-c4d-coronary]');
  const scrubber = root.querySelector<HTMLInputElement>('[data-c4d-scrubber]');
  const modeButtons = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-c4d-mode]'));

  if (!glbSrc || !driverSrc || !stage) return;

  let disposed = false;

  const loader = new GLTFLoader();
  Promise.all([
    fetch(driverSrc).then((r) => {
      if (!r.ok) throw new Error(`Driver HTTP ${r.status}`);
      return r.json() as Promise<DriverData>;
    }),
    new Promise<THREE.Group>((resolve, reject) => {
      loader.load(glbSrc, (gltf) => resolve(gltf.scene), undefined, reject);
    }),
  ])
    .then(([driver, gltfScene]) => {
      if (disposed) return;
      if (statusEl) statusEl.hidden = true;
      initScene(driver, gltfScene);
    })
    .catch((err) => {
      if (statusEl) {
        statusEl.textContent = `加载 4D 心脏模型失败：${err instanceof Error ? err.message : String(err)}`;
        statusEl.hidden = false;
      }
    });

  function initScene(driver: DriverData, gltfScene: THREE.Group) {
    const width = stage!.clientWidth || 720;
    const height = stage!.clientHeight || 460;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0c1117);

    const camera = new THREE.PerspectiveCamera(36, width / height, 0.05, 100);
    camera.position.set(0.55, 0.25, 5.6);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.22;
    stage!.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.07;
    controls.target.set(0, -0.05, 0);
    controls.minDistance = 2.6;
    controls.maxDistance = 11.0;
    controls.autoRotate = true;
    controls.autoRotateSpeed = 0.9;

    // 医学影棚四点布光，突出冠脉与心室轮廓
    scene.add(new THREE.HemisphereLight(0xf3f7ff, 0x26151c, 0.85));

    const keyLight = new THREE.DirectionalLight(0xfff2e8, 2.2);
    keyLight.position.set(4.5, 5.0, 6.0);
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x7cc4fa, 1.45);
    rimLight.position.set(-5.0, 3.5, -4.5);
    scene.add(rimLight);

    const fillLight = new THREE.DirectionalLight(0xff9e9e, 0.9);
    fillLight.position.set(-3.5, -3.5, 4.0);
    scene.add(fillLight);

    const heartRoot = new THREE.Group();
    scene.add(heartRoot);

    const parts: DeformableMesh[] = [];
    gltfScene.updateMatrixWorld(true);

    gltfScene.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const key = obj.name || 'ventricular-wall';
      const style = PART_STYLES[key] ?? {
        color: 0xa62630,
        roughness: 0.38,
        clearcoat: 0.3,
        group: 'ventricle',
      };

      // 把节点局部变换烘焙进顶点坐标，确保所有 11 个部件共享同一世界解剖坐标系
      const geo = obj.geometry.clone();
      geo.applyMatrix4(obj.matrixWorld);
      geo.computeVertexNormals();

      const posAttr = geo.getAttribute('position') as THREE.BufferAttribute;
      const basePos = new Float32Array(posAttr.array as Float32Array);

      const mat = new THREE.MeshPhysicalMaterial({
        color: style.color,
        roughness: style.roughness,
        metalness: 0.02,
        clearcoat: style.clearcoat ?? 0.3,
        clearcoatRoughness: 0.22,
        side: THREE.DoubleSide,
      });

      let colorAttr: THREE.BufferAttribute | undefined;
      if (key === 'ventricular-wall') {
        const cols = new Float32Array(posAttr.count * 3);
        cols.fill(1);
        colorAttr = new THREE.BufferAttribute(cols, 3);
        geo.setAttribute('color', colorAttr);
      }

      const mesh = new THREE.Mesh(geo, mat);
      mesh.name = key;
      mesh.renderOrder = key === 'ventricular-wall' ? 2 : 1;
      heartRoot.add(mesh);

      parts.push({ name: key, group: style.group, mesh, material: mat, basePos, colorAttr });
    });

    // 状态变量
    let currentMode: PathologyKey = 'NOR';
    let playing = true;
    const speeds = [0.5, 1.0, 1.5];
    let speedIdx = 1;
    let phaseFloat = 0;
    const baseFps = 15;
    let xrayMode = false;
    let heatMode = false;
    let showCoronary = true;

    const T = driver.meta.frames;
    if (scrubber) {
      scrubber.max = String(T - 1);
      scrubber.value = '0';
    }

    function updateSparkline(frameFloat: number) {
      if (!sparkPath || !sparkDot) return;
      const ratios = driver.modes[currentMode].volRatio;
      const w = 132;
      const h = 34;
      const pad = 4;
      const minV = 0.35;
      const maxV = 1.04;
      const pts: string[] = [];
      for (let i = 0; i < ratios.length; i++) {
        const x = pad + (i / (ratios.length - 1)) * (w - pad * 2);
        const y = h - pad - ((ratios[i] - minV) / (maxV - minV)) * (h - pad * 2);
        pts.push(`${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`);
      }
      sparkPath.setAttribute('d', pts.join(' '));

      const f0 = Math.floor(frameFloat) % T;
      const f1 = (f0 + 1) % T;
      const a = frameFloat - Math.floor(frameFloat);
      const val = ratios[f0] * (1 - a) + ratios[f1] * a;
      const cx = pad + ((frameFloat % T) / (T - 1)) * (w - pad * 2);
      const cy = h - pad - ((val - minV) / (maxV - minV)) * (h - pad * 2);
      sparkDot.setAttribute('cx', cx.toFixed(1));
      sparkDot.setAttribute('cy', cy.toFixed(1));
    }

    function updateHud(frameIdx: number) {
      const m = driver.modes[currentMode];
      if (hudTitle) {
        hudTitle.textContent = `${driver.meta.patientId} · ${PATHOLOGY_LABELS[currentMode]}`;
      }
      if (hudMeta) {
        hudMeta.textContent = `AI 推演 EF ${m.ef.toFixed(1)}%（真实 ${driver.meta.realEF.toFixed(1)}%）· 帧 ${frameIdx + 1}/${T}`;
      }
    }

    // 真实解剖心室中心（来自 BodyParts3D GLB 包围盒）
    const cxV = 0.22;
    const cyV = -0.58;
    const czV = 0.25;
    const rgbTmp: [number, number, number] = [1, 1, 1];

    function applyPhase(pFloat: number) {
      const f0 = ((Math.floor(pFloat) % T) + T) % T;
      const f1 = (f0 + 1) % T;
      const alpha = pFloat - Math.floor(pFloat);
      const modeData = driver.modes[currentMode];

      // 直接读取第三课模型预测的真实容积收缩率与径向收缩比
      const volR = modeData.volRatio[f0] * (1 - alpha) + modeData.volRatio[f1] * alpha;
      const radS = modeData.radScale[f0] * (1 - alpha) + modeData.radScale[f1] * alpha;
      // contraction in [0, ~0.6]
      const contraction = Math.max(0, 1 - volR);
      const radialShrink = Math.max(0, 1 - radS);

      // 心房反相微搏（心室舒张末期心房轻度收缩泵血）
      const phaseRad = ((pFloat % T) / T) * Math.PI * 2;
      const atrialKick = Math.max(0, Math.cos(phaseRad + 0.7)) * 0.045;
      // 主动脉收缩期弹性脉动扩张
      const arterialPulse = contraction * 0.055;
      // DCM 扩心病具有舒张期心腔扩张特征
      const dcmDilation = currentMode === 'DCM' ? 0.085 : 0.0;
      // 收缩期生理扭转角（健康心脏最明显，心梗/扩心病减弱）
      const twistPeak = currentMode === 'NOR' ? 0.12 : currentMode === 'MINF' ? 0.055 : 0.03;
      const twistAngle = contraction * twistPeak;

      for (const part of parts) {
        const posAttr = part.mesh.geometry.getAttribute('position') as THREE.BufferAttribute;
        const dst = posAttr.array as Float32Array;
        const src = part.basePos;
        const n = posAttr.count;
        const colArr = part.colorAttr ? (part.colorAttr.array as Float32Array) : null;

        for (let i = 0; i < n; i++) {
          const i3 = i * 3;
          const x = src[i3];
          const y = src[i3 + 1];
          const z = src[i3 + 2];

          let nx = x;
          let ny = y;
          let nz = z;

          if (part.group === 'ventricle' || part.group === 'coronary') {
            // 房室沟以下平滑过渡权重，保证瓣膜平面不撕裂
            const wBase = smoothstep(0.45, -0.25, y);
            // 局部心肌动力学因子（MINF 在左室前下壁心尖区呈明显运动减弱/无运动）
            let localActivity = 1.0;
            if (currentMode === 'MINF') {
              const dxInf = x - 0.55;
              const dyInf = y + 0.92;
              const dzInf = z - 0.55;
              const dist2 = dxInf * dxInf + dyInf * dyInf + dzInf * dzInf;
              const infarctMask = Math.exp(-dist2 / 0.32);
              localActivity = 1.0 - 0.85 * infarctMask;
            }

            const dx = x - cxV;
            const dy = y - cyV;
            const dz = z - czV;

            // 内收比例直接由第三课模型 radialShrink 驱动
            const squeeze = wBase * localActivity * (radialShrink * 1.05);
            const dilate = wBase * dcmDilation;
            const factorXZ = 1.0 + dilate - squeeze;
            const factorY = 1.0 + dilate * 0.5 - wBase * localActivity * (contraction * 0.14);

            // 心尖扭转（绕 Y 轴）
            const ang = twistAngle * wBase * localActivity;
            const cosA = Math.cos(ang);
            const sinA = Math.sin(ang);
            const rx = dx * factorXZ;
            const rz = dz * factorXZ;

            nx = cxV + rx * cosA - rz * sinA;
            ny = cyV + dy * factorY + wBase * contraction * 0.06;
            nz = czV + rx * sinA + rz * cosA;

            if (colArr) {
              // 应变热力图：0=静止蓝，1=强力收缩红
              const strainNorm = Math.min(1.0, (squeeze / 0.28) * 1.15);
              strainToRgb(strainNorm, rgbTmp);
              colArr[i3] = rgbTmp[0];
              colArr[i3 + 1] = rgbTmp[1];
              colArr[i3 + 2] = rgbTmp[2];
            }
          } else if (part.group === 'artery') {
            // 主动脉/肺动脉随射血期轻度弹性扩张 + 根部跟随心底微动
            const rootFollow = smoothstep(0.55, -0.1, y);
            const expand = 1.0 + arterialPulse * (1.0 - 0.4 * rootFollow);
            nx = x * expand;
            ny = y + rootFollow * contraction * 0.04;
            nz = z * expand;
          } else if (part.group === 'atrium') {
            // 心房反相搏动
            const s = 1.0 - atrialKick + contraction * 0.03;
            nx = x * s;
            ny = y * s;
            nz = z * s;
          } else {
            // 上腔静脉微弱回流脉动
            const s = 1.0 - atrialKick * 0.4;
            nx = x * s;
            nz = z * s;
          }

          dst[i3] = nx;
          dst[i3 + 1] = ny;
          dst[i3 + 2] = nz;
        }

        posAttr.needsUpdate = true;
        if (part.colorAttr && heatMode) {
          part.colorAttr.needsUpdate = true;
        }
      }

      if (scrubber) scrubber.value = String(f0);
      updateHud(f0);
      updateSparkline(pFloat);
    }

    function applyVisualToggles() {
      for (const part of parts) {
        if (part.name === 'ventricular-wall') {
          part.material.transparent = xrayMode;
          part.material.opacity = xrayMode ? 0.24 : 1.0;
          part.material.depthWrite = !xrayMode;
          part.material.vertexColors = heatMode;
          part.material.color.setHex(heatMode ? 0xffffff : PART_STYLES['ventricular-wall'].color);
          part.material.needsUpdate = true;
        } else if (part.group === 'coronary') {
          part.mesh.visible = showCoronary;
        }
      }
      applyPhase(phaseFloat);
    }

    // 绑定所有按钮交互
    for (const btn of modeButtons) {
      const m = btn.dataset.c4dMode as PathologyKey;
      btn.setAttribute('aria-pressed', String(m === currentMode));
      btn.addEventListener('click', () => {
        if (!driver.modes[m]) return;
        currentMode = m;
        for (const b of modeButtons) {
          b.setAttribute('aria-pressed', String(b.dataset.c4dMode === currentMode));
        }
        applyPhase(phaseFloat);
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

    xrayBtn?.addEventListener('click', () => {
      xrayMode = !xrayMode;
      xrayBtn.setAttribute('aria-pressed', String(xrayMode));
      applyVisualToggles();
    });

    heatBtn?.addEventListener('click', () => {
      heatMode = !heatMode;
      heatBtn.setAttribute('aria-pressed', String(heatMode));
      applyVisualToggles();
    });

    coroBtn?.addEventListener('click', () => {
      showCoronary = !showCoronary;
      coroBtn.setAttribute('aria-pressed', String(showCoronary));
      applyVisualToggles();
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

    applyVisualToggles();
    let lastTime = performance.now();

    function animate(now: number) {
      if (disposed) return;
      requestAnimationFrame(animate);
      const dt = Math.min((now - lastTime) / 1000, 0.1);
      lastTime = now;
      if (playing) {
        phaseFloat = (phaseFloat + dt * baseFps * speeds[speedIdx]) % T;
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
